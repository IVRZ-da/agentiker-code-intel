"""Dashboard-Backend fuer den Tab "Code Intel".

Vom Hermes-Dashboard unter ``/api/plugins/agentiker-code-intel/`` gemountet
(dashboard/manifest.json -> ``api``). Laeuft im Dashboard-Prozess; Schreiben geht
ausschliesslich ueber ``hermes_cli.plugins_state.save_plugin_setting`` — derselbe
Writer wie ``ctx.set_config`` (Lock, managed-install-Schutz). Fehlt das Modul,
antwortet PUT mit 503 statt mit einem zweiten YAML-Writer.

Routen:
  GET  /status    Settings (Wert + Quelle env|config|default), Read-only-Status, Usage-Kurzstatistik
  GET  /usage     ?days=1..90: per_day, by_tool, by_op, errors_by_tool_op, guard_by_tool, sessions, error_rate
  GET  /events    letzte 20 Guard-Eingriffe und Fehler (neueste zuerst)
  GET  /health    Betriebsstatus: Index-/Cache-Verzeichnisse, LSP-Prozesse, bughunt-Tickets,
                  Neustart-Bedarf (Gateway-Start vs. Plugin-mtime), Log-Pfad
  PUT  /settings  {"values": {key: wert, ...}} — Whitelist + Typpruefung, schreibt in
                  plugins.entries.agentiker-code-intel.settings.<key>
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

PLUGIN_ID = "agentiker-code-intel"
PLUGIN_DIR = Path(__file__).resolve().parent.parent
USAGE_DAYS = 7
_USAGE_MAX_BYTES = 5 * 1024 * 1024

router = APIRouter()
logger = logging.getLogger(__name__)


def _load_module(filename: str, module_name: str) -> Any:
    """Plugin-Modul per Pfad laden — das Plugin-Verzeichnis liegt nicht im sys.path
    des Dashboard-Prozesses (Loader laedt Plugins unter eigenem Spec)."""
    path = PLUGIN_DIR / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{filename} nicht ladbar: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_settings = _load_module("_settings.py", "code_intel_settings")
_profiles = _load_module("_profiles.py", "code_intel_profiles")
_projects_bridge = _load_module("projects_bridge.py", "code_intel_projects_bridge")
_projects_status = _load_module("projects_status.py", "code_intel_projects_status")
_projects_discover = _load_module("projects_discover.py", "code_intel_projects_discover")
_projects_cleanup = _load_module("projects_cleanup.py", "code_intel_projects_cleanup")


class SettingsUpdate(BaseModel):
    values: dict[str, Any]


def _version() -> str:
    try:
        return (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _env_flag_enabled(name: str, default: str = "1") -> bool:
    raw = os.environ.get(name, default).strip().lower()
    return raw not in ("0", "false", "no", "off", "legacy")


def _readonly_status() -> dict[str, Any]:
    """Schalter, die einen Neustart brauchen und deshalb nur angezeigt werden."""
    return {
        "namespaces": _env_flag_enabled("CODE_INTEL_NAMESPACES"),
        # effektives Profil (unbekannter/leerer Wert -> "all"), nicht der rohe Env-Text
        "tool_profile": _profiles.get_active_profile(),
    }


def _usage_path() -> Path:
    return Path(os.environ.get("PLUGIN_USAGE_LOG") or (Path.home() / ".hermes" / "logs" / "plugin-usage.jsonl"))


_USAGE_LOCK = threading.RLock()
_AGG: dict[str, Any] = {"key": None, "agg": None, "offset": 0, "size": -1, "mtime": -1}


def _parse_ts(raw: Any) -> float | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        from datetime import datetime

        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _new_day() -> dict[str, Any]:
    return {
        "calls": 0, "errors": 0, "guard": 0,
        "tools": {}, "ops": {}, "guard_tools": {}, "err_pairs": {}, "sessions": set(),
    }


def _new_state() -> dict[str, Any]:
    return {"days": {}, "guards": [], "errors": []}


def _bump(mapping: dict[str, int], key: str, amount: int = 1) -> None:
    mapping[key] = mapping.get(key, 0) + amount


def _append_event(bucket: list[dict[str, Any]], rec: dict[str, Any], kind: str, tool: str, op: str) -> None:
    bucket.append({
        "ts": rec.get("ts"), "tool": tool, "op": op, "kind": kind,
        "session_id": str(rec.get("session_id") or ""),
    })
    if len(bucket) > 50:
        del bucket[:-50]


def _feed(state: dict[str, Any], rec: dict[str, Any]) -> None:
    """Eine usage-Zeile einordnen. Event-Zeilen (event=..., kein tool) und fremde
    Plugins zaehlen nicht; leere Tool-Namen landen in keinem by_tool."""
    if rec.get("plugin") != "code_intel":
        return
    tool = str(rec.get("tool") or "")
    if rec.get("event") or not tool:
        return
    ts = _parse_ts(rec.get("ts"))
    if ts is None:
        return
    day_key = datetime.fromtimestamp(ts, timezone.utc).date().isoformat()
    d = state["days"].get(day_key)
    if d is None:
        d = state["days"][day_key] = _new_day()
    op = str(rec.get("op") or "")
    if rec.get("origin") == "guard":
        d["guard"] += 1
        _bump(d["guard_tools"], tool)
        _append_event(state["guards"], rec, "guard", tool, op)
        return
    d["calls"] += 1
    _bump(d["tools"], tool)
    if op:
        _bump(d["ops"], op)
    sid = rec.get("session_id")
    if isinstance(sid, str) and sid:
        d["sessions"].add(sid)
    if rec.get("error"):
        d["errors"] += 1
        _bump(d["err_pairs"], tool + "|" + op)
        _append_event(state["errors"], rec, "error", tool, op)


def _usage_state() -> dict[str, Any]:
    """Aggregat ueber plugin-usage.jsonl, inkrementell (Offset + Groesse) und gecacht.
    Bei Wachstum werden nur die neuen Zeilen gelesen; unvollstaendige letzte Zeilen
    bleiben fuer den naechsten Aufruf liegen. > 5 MB wird nur der Tail gelesen. Wirft nie."""
    path = _usage_path()
    try:
        st = path.stat()
    except OSError:
        return {"available": False, "path": str(path)}
    key = (str(path), st.st_ino)
    with _USAGE_LOCK:
        cached = _AGG
        if (cached["key"] == key and cached["agg"] is not None and cached["size"] == st.st_size
                and cached["mtime"] == st.st_mtime_ns):
            return {"available": True, "state": cached["agg"]}
        state = cached["agg"] if (cached["key"] == key and cached["agg"] is not None) else None
        offset = cached["offset"] if state is not None else 0
        # Rotation (kleiner geworden) oder Neuschreiben bei gleicher Groesse (mtime anders): neu
        if state is None or st.st_size < offset or (st.st_size == cached["size"] and st.st_mtime_ns != cached["mtime"]):
            state = _new_state()
            offset = 0
        try:
            with path.open("rb") as fh:
                tail_start = st.st_size - _USAGE_MAX_BYTES
                if st.st_size > _USAGE_MAX_BYTES and offset < tail_start:
                    # Zeilen ausserhalb des Tail-Fensters fallen raus -> neu aggregieren
                    state = _new_state()
                    fh.seek(tail_start)
                    fh.readline()  # angeschnittene erste Zeile verwerfen
                    offset = fh.tell()
                else:
                    fh.seek(offset)
                for raw in fh:
                    if not raw.endswith(b"\n"):
                        break  # unvollstaendige letzte Zeile: beim naechsten Mal
                    offset = fh.tell()
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(rec, dict):
                        _feed(state, rec)
        except OSError as exc:
            # evtl. halb mutiertes Aggregat verwerfen, sonst zaehlt der naechste Lauf doppelt
            _AGG.update({"key": None, "agg": None, "offset": 0, "size": -1, "mtime": -1})
            return {"available": False, "path": str(path), "error": str(exc)}
        _AGG.update({"key": key, "agg": state, "offset": offset, "size": st.st_size, "mtime": st.st_mtime_ns})
        return {"available": True, "state": state}


def _usage_report(days: int = USAGE_DAYS) -> dict[str, Any]:
    """Nutzung der letzten days Tage (Tages-Buckets, inkl. heute). Wirft nie.
    Laeuft unter _USAGE_LOCK, damit der gecachte State nicht waehrend der Iteration
    von einem parallelen Request mutiert wird."""
    with _USAGE_LOCK:
        res = _usage_state()
        base: dict[str, Any] = {"available": bool(res.get("available")), "days": days, "now": int(time.time())}
        if not res.get("available"):
            base["path"] = res.get("path")
            if res.get("error"):
                base["error"] = res["error"]
            return base
        state = res["state"]
        today = datetime.now(timezone.utc).date()
        start = today - timedelta(days=days - 1)
        calls = errors = guard = 0
        by_tool: dict[str, int] = {}
        by_op: dict[str, int] = {}
        guard_by_tool: dict[str, int] = {}
        err_pairs: dict[str, int] = {}
        sessions: set[str] = set()
        per_day: list[dict[str, Any]] = []
        for i in range(days):
            k = (start + timedelta(days=i)).isoformat()
            d = state["days"].get(k)
            if d is None:
                per_day.append({"date": k, "calls": 0, "errors": 0, "guard": 0})
                continue
            per_day.append({"date": k, "calls": d["calls"], "errors": d["errors"], "guard": d["guard"]})
            calls += d["calls"]
            errors += d["errors"]
            guard += d["guard"]
            for kk, v in d["tools"].items():
                _bump(by_tool, kk, v)
            for kk, v in d["ops"].items():
                _bump(by_op, kk, v)
            for kk, v in d["guard_tools"].items():
                _bump(guard_by_tool, kk, v)
            for kk, v in d["err_pairs"].items():
                _bump(err_pairs, kk, v)
            sessions |= d["sessions"]
        errors_by_tool_op = []
        for pk, v in sorted(err_pairs.items(), key=lambda kv: (-kv[1], kv[0])):
            tool, _, op = pk.partition("|")
            errors_by_tool_op.append({"tool": tool, "op": op, "count": v})
        by_tool_sorted = dict(sorted(by_tool.items(), key=lambda kv: (-kv[1], kv[0])))
        base.update({
            "calls": calls,
            "guard_served": guard,
            "errors": errors,
            "sessions": len(sessions),
            "error_rate": round(errors / calls, 4) if calls else 0.0,
            "by_tool": by_tool_sorted,
            "by_op": dict(sorted(by_op.items(), key=lambda kv: (-kv[1], kv[0]))),
            "guard_by_tool": dict(sorted(guard_by_tool.items(), key=lambda kv: (-kv[1], kv[0]))),
            "errors_by_tool_op": errors_by_tool_op,
            "per_day": per_day,
            "top_tools": dict(list(by_tool_sorted.items())[:8]),
        })
        return base


def _usage_snapshot(days: int = USAGE_DAYS) -> dict[str, Any]:
    """Kurzstatistik fuer /status (gleiche Quelle wie /usage)."""
    return _usage_report(days)


def _save_setting(key: str, value: Any) -> None:
    """Ein Setting schreiben (einziger Schreibpfad; Tests ersetzen diese Funktion)."""
    from hermes_cli.plugins_state import save_plugin_setting

    save_plugin_setting(PLUGIN_ID, (key,), value)
    _settings.reset_cache()


@router.get("/status")
def get_status() -> dict[str, Any]:
    """Synchroner Handler: FastAPI fuehrt ihn im Threadpool aus. Das Datei-I/O
    (config.yaml, bis 5 MB usage.jsonl) wuerde als ``async def`` die Event-Loop
    des Prozesses blockieren."""
    return {
        "plugin": PLUGIN_ID,
        "version": _version(),
        "settings": _settings.describe(),
        "readonly": _readonly_status(),
        "usage": _usage_snapshot(),
        "now": int(time.time()),
    }


@router.get("/usage")
def get_usage(days: int = USAGE_DAYS) -> dict[str, Any]:
    """Nutzung der letzten N Tage (per_day, by_tool, by_op, errors_by_tool_op,
    guard_by_tool, sessions, error_rate). days ausserhalb 1..90 -> 400."""
    if days < 1 or days > 90:
        raise HTTPException(status_code=400, detail="days muss zwischen 1 und 90 liegen")
    return _usage_report(days)


@router.get("/events")
def get_events() -> dict[str, Any]:
    """Letzte 20 Guard-Eingriffe und Fehler (neueste zuerst) mit ts, tool, op."""
    with _USAGE_LOCK:
        res = _usage_state()
        if not res.get("available"):
            return {"available": False, "path": res.get("path"), "guards": [], "errors": [],
                    "now": int(time.time())}
        state = res["state"]
        return {
            "available": True,
            "guards": list(reversed(state["guards"][-20:])),
            "errors": list(reversed(state["errors"][-20:])),
            "now": int(time.time()),
        }

@router.put("/settings")
def put_settings(body: SettingsUpdate) -> dict[str, Any]:
    """Whitelist + Typpruefung VOR dem ersten Schreiben (Validierungsfehler = nichts
    geschrieben). Schreibfehler koennen teilweise sein: die Antwort nennt die bereits
    geschriebenen Keys in ``written``."""
    if not body.values:
        raise HTTPException(status_code=400, detail="values ist leer")
    validated: dict[str, Any] = {}
    for key, raw in body.values.items():
        try:
            validated[key] = _settings.validate(key, raw)
        except KeyError:
            raise HTTPException(status_code=400, detail=f"Unbekannte Einstellung: {key}") from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    written: list[str] = []
    for key, value in validated.items():
        try:
            _save_setting(key, value)
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"hermes_cli.plugins_state nicht verfuegbar: {exc}; geschrieben: {written}",
            ) from None
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=f"{exc}; geschrieben: {written}") from None
        except Exception as exc:  # noqa: BLE001 — Fehlertext an die Oberflaeche
            raise HTTPException(status_code=500, detail=f"{key}: {exc}; geschrieben: {written}") from None
        written.append(key)
    return {"ok": True, "written": written, "settings": _settings.describe()}


# --- /health (P2) ----------------------------------------------------------

_HEALTH_INDEX_DIRS = ("callgraph", "search", "code_graph", "cache")
_HEALTH_FILES = ("hooks.py", "__init__.py")
_HEALTH_TICKETS_TTL = 60.0
_HEALTH_TICKETS_CACHE: dict[str, Any] = {"key": None, "at": 0.0, "value": None}
_HEALTH_TICKETS_LOCK = threading.Lock()
# bughunt-Status, die als erledigt gelten (alles andere zaehlt als offen)
_TICKET_CLOSED = ("fixed", "verified", "false_positive", "wont_fix", "closed")


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def _health_data_root() -> Path:
    """<hermes-home>/plugin-data/agentiker-code-intel (gleiche Quelle wie _paths)."""
    home = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    return Path(home) / "plugin-data" / PLUGIN_ID


def _dir_stats(path: Path) -> dict[str, Any]:
    files = 0
    total = 0
    newest: float | None = None
    exists = path.is_dir()
    if exists:
        try:
            for p in path.rglob("*"):
                try:
                    if not p.is_file():
                        continue
                    st = p.stat()
                except OSError:
                    continue
                files += 1
                total += st.st_size
                if newest is None or st.st_mtime > newest:
                    newest = st.st_mtime
        except OSError:
            pass
    return {"exists": exists, "files": files, "bytes": total, "newest_mtime": _iso(newest)}


def _health_index(root: Path) -> dict[str, Any]:
    dirs: dict[str, Any] = {}
    total_files = 0
    total_bytes = 0
    for name in _HEALTH_INDEX_DIRS:
        stats = _dir_stats(root / name)
        dirs[name] = stats
        total_files += stats["files"]
        total_bytes += stats["bytes"]
    return {"available": root.is_dir(), "root": str(root), "dirs": dirs,
            "total_files": total_files, "total_bytes": total_bytes}


def _process_cmdlines() -> list[str]:
    """cmdline aller laufenden Prozesse (Linux /proc); Fehler -> leere Liste."""
    out: list[str] = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return out
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if raw:
            out.append(raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip())
    return out


def _lsp_commands() -> list[str]:
    """Server-Kommandos aus lsp/bridge/server.py (_LANGUAGE_SERVERS) — Datei lesen
    statt Modul importieren: ein Import des Plugin-Pakets wuerde dessen Registrierung
    im Dashboard-Prozess ausfuehren."""
    src = (PLUGIN_DIR / "lsp" / "bridge" / "server.py").read_text(encoding="utf-8")
    return sorted(set(re.findall(r'"command":\s*"([^"]+)"', src)))


def _health_lsp() -> dict[str, Any]:
    try:
        commands = _lsp_commands()
        cmdlines = _process_cmdlines()
        rows = []
        for cmd in commands:
            running = sum(1 for line in cmdlines if _matches_command(line, cmd))
            try:
                installed = shutil.which(cmd) is not None
            except Exception:  # noqa: BLE001
                installed = False
            rows.append({"command": cmd, "installed": installed, "running": running})
        return {"available": True, "servers": rows, "active": sum(r["running"] for r in rows)}
    except Exception as exc:  # noqa: BLE001 — /health wirft nie
        return {"available": False, "servers": [], "active": 0,
                "reason": f"{type(exc).__name__}: {exc}"}


def _matches_command(line: str, cmd: str) -> bool:
    """True, wenn ein Token der Kommandozeile genau *cmd* ist oder als Basename
    endet — kein Substring-Match (kurze Namen wie 'ccls'/'antt' waeren sonst
    in Pfaden/Argumenten faelschlich gefunden)."""
    for tok in line.split():
        if tok == cmd or Path(tok).name == cmd:
            return True
    return False


def _health_tickets(root: Path) -> dict[str, Any]:
    sessions_dir = root / "bughunt" / "sessions"
    key = str(sessions_dir)
    now = time.time()
    with _HEALTH_TICKETS_LOCK:
        cached = _HEALTH_TICKETS_CACHE
        if cached["key"] == key and cached["value"] is not None \
                and now - cached["at"] < _HEALTH_TICKETS_TTL:
            return dict(cached["value"])
    out: dict[str, Any] = {"available": False, "sessions": 0, "open_sessions": 0,
                           "findings": 0, "open_findings": 0}
    if not sessions_dir.is_dir():
        out["reason"] = "kein bughunt/sessions-Verzeichnis"
        return out
    sessions = open_sessions = findings = open_findings = 0
    for path in sorted(sessions_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        sessions += 1
        if str(data.get("status") or "").lower() not in _TICKET_CLOSED:
            open_sessions += 1
        items = data.get("findings")
        if not isinstance(items, list):
            continue
        for finding in items:
            if not isinstance(finding, dict):
                continue
            findings += 1
            if str(finding.get("status") or "open").lower() not in _TICKET_CLOSED:
                open_findings += 1
    out.update({"available": True, "sessions": sessions, "open_sessions": open_sessions,
                "findings": findings, "open_findings": open_findings})
    with _HEALTH_TICKETS_LOCK:
        _HEALTH_TICKETS_CACHE.update({"key": key, "at": now, "value": dict(out)})
    return out


def _gateway_start_time() -> float | None:
    """Startzeit des Gateway-Prozesses als Unix-Zeit; None wenn systemctl nichts liefert."""
    result = subprocess.run(
        ["systemctl", "--user", "--timestamp=unix", "show", "-p", "ActiveEnterTimestamp",
         "--value", "hermes-gateway"],
        capture_output=True, text=True, timeout=3, check=False,
    )
    raw = (result.stdout or "").strip().lstrip("@")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _health_restart(plugin_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"available": False, "restart_pending": None, "gateway_started": None,
                           "plugin_newest": None, "newest_file": None, "reason": None}
    try:
        newest_ts: float | None = None
        newest_file: str | None = None
        for name in _HEALTH_FILES:
            try:
                ts = (plugin_dir / name).stat().st_mtime
            except OSError:
                continue
            if newest_ts is None or ts > newest_ts:
                newest_ts = ts
                newest_file = name
        if newest_ts is None:
            out["reason"] = "Plugin-Dateien hooks.py/__init__.py nicht gefunden"
            return out
        out["plugin_newest"] = _iso(newest_ts)
        out["newest_file"] = newest_file
        try:
            started = _gateway_start_time()
        except Exception as exc:  # noqa: BLE001
            out["reason"] = f"systemctl: {type(exc).__name__}: {exc}"
            return out
        if started is None:
            out["reason"] = "systemctl lieferte keine Startzeit"
            return out
        out["gateway_started"] = _iso(started)
        out["restart_pending"] = bool(started < newest_ts)
        out["available"] = True
    except Exception as exc:  # noqa: BLE001 — /health wirft nie
        out["reason"] = f"{type(exc).__name__}: {exc}"
    return out


def _health_logs() -> dict[str, Any]:
    home = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))
    path = home / "logs" / "agent.log"
    return {"path": str(path), "exists": path.is_file(),
            "hint": "journalctl --user -u hermes-gateway -n 200"}


def _health_safe(fn: Any, *args: Any) -> Any:
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 — /health wirft nie
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


@router.get("/health")
def get_health() -> dict[str, Any]:
    """Betriebsstatus: Index-/Cache-Verzeichnisse, LSP-Prozesse, bughunt-Tickets,
    Neustart-Bedarf (Gateway-Start vs. mtime von hooks.py/__init__.py) und Log-Pfad.
    Wirft nie: jeder Block meldet Fehler als available:false + reason."""
    root = _health_data_root()
    return {
        "available": True,
        "at": _iso(time.time()),
        "index": _health_safe(_health_index, root),
        "lsp": _health_safe(_health_lsp),
        "tickets": _health_safe(_health_tickets, root),
        "restart": _health_safe(_health_restart, PLUGIN_DIR),
        "logs": _health_safe(_health_logs),
        "now": int(time.time()),
    }


# --- /projects (Projektverwaltung, t04) --------------------------------------


def _project_summary(status: dict[str, Any]) -> dict[str, Any]:
    """Kompakte Listenzeile (gleiche Felder wie tools/projects_tool._summarize)."""
    git = status.get("git") or {}
    return {
        "id": status.get("id"),
        "slug": status.get("slug"),
        "name": status.get("name"),
        "active": bool(status.get("active")),
        "archived": bool(status.get("archived")),
        "path": status.get("primary_path"),
        "folders": status.get("folders") or [],
        "version": (status.get("version") or {}).get("value"),
        "branch": git.get("branch"),
        "dirty": git.get("dirty"),
        "languages": (status.get("stack") or {}).get("languages") or [],
        "index_mb": status.get("cache_mb"),
        "plans_open": (status.get("plans") or {}).get("open"),
        "findings_open": (status.get("bughunt") or {}).get("open_findings"),
    }


def _safe_projects_status() -> dict[str, Any]:
    """build_projects_status mit Isolation: ein kaputtes Projekt bricht die Liste nicht."""
    try:
        return _projects_status.build_projects_status()
    except Exception as exc:  # noqa: BLE001 — Fallback auf Einzelabfragen
        logger.warning("projects_status gesamt fehlgeschlagen: %s", exc)
    try:
        projects = _projects_bridge.list_projects(include_archived=False)
        active_id = _projects_bridge.get_active_id()
    except Exception as exc:  # noqa: BLE001 — Register nicht lesbar
        logger.warning("projects_bridge nicht lesbar: %s", exc)
        return {"projects": [], "active_slug": None, "count": 0}
    statuses: list[dict[str, Any]] = []
    active_slug = None
    for project in projects:
        try:
            status = _projects_status.project_status(project, active_id=active_id)
        except Exception as exc:  # noqa: BLE001 — einzelnes Projekt ueberspringen
            logger.warning("Projektstatus %s fehlgeschlagen: %s", project.get("slug"), exc)
            continue
        statuses.append(status)
        if status.get("active"):
            active_slug = status.get("slug")
    return {"projects": statuses, "active_slug": active_slug, "count": len(statuses)}


@router.get("/projects")
def get_projects() -> dict[str, Any]:
    """Projektliste: kompakte Uebersicht je Projekt, active_slug, Plugin-Version."""
    result = _safe_projects_status()
    projects = result.get("projects") or []
    return {
        "count": len(projects),
        "active_slug": result.get("active_slug"),
        "version": _version(),
        "generated_at": result.get("generated_at"),
        "projects": [_project_summary(status) for status in projects],
    }


@router.get("/projects/discover")
def discover_projects(roots: str = "") -> dict[str, Any]:
    """Registrierungs-Vorschlaege (read-only): Git-Repos/Marker unter den Roots."""
    root_list = [part.strip() for part in str(roots or "").split(",") if part.strip()][:5] or None
    try:
        result = _projects_discover.discover_projects(root_list, bridge=_projects_bridge)
    except Exception as exc:  # noqa: BLE001 — Diagnose statt 500
        logger.warning("discover fehlgeschlagen: %s", exc)
        return {"count": 0, "truncated": False, "candidates": [], "error": str(exc)}
    result["error"] = None
    return result


@router.get("/projects/{slug}")
def get_project(slug: str) -> dict[str, Any]:
    """Status-Detail eines Projekts (Slug oder id); 404 wenn unbekannt."""
    token = str(slug or "").strip()
    try:
        project = _projects_bridge.get_project(token) if token else None
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Projektregister nicht lesbar: {exc}") from None
    if project is None:
        raise HTTPException(status_code=404, detail=f"Projekt nicht gefunden: {token}")
    try:
        active_id = _projects_bridge.get_active_id()
        status = _projects_status.project_status(project, active_id=active_id)
        backend = _projects_bridge.backend_info().get("backend")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Projektstatus fehlgeschlagen: {exc}") from None
    return {"project": status, "backend": backend, "version": _version()}


class ProjectCreate(BaseModel):
    name: str
    path: str | None = None
    description: str | None = None


def _bridge_error_status(exc: Exception) -> int:
    code = str(getattr(exc, "code", "") or "")
    return {"invalid": 400, "conflict": 409, "not_found": 404, "unavailable": 503}.get(code, 500)


def _bridge_error_text(exc: Exception) -> str:
    return str(getattr(exc, "message", None) or exc)


@router.post("/projects")
def create_project(body: ProjectCreate) -> dict[str, Any]:
    """Projekt anlegen (Name + Ordnerpfad); 400 ungueltig, 409 Duplikat."""
    name = str(body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Projektname darf nicht leer sein")
    folders = [body.path] if body.path else None
    try:
        record = _projects_bridge.create_project(name, folders, description=body.description)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=_bridge_error_status(exc), detail=_bridge_error_text(exc)) from None
    return {"ok": True, "project": record}


@router.post("/projects/{slug}/use")
def use_project(slug: str) -> dict[str, Any]:
    """Projekt aktiv setzen (active_id); 404 unbekannt."""
    try:
        record = _projects_bridge.use_project(slug)
        active_id = _projects_bridge.get_active_id()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=_bridge_error_status(exc), detail=_bridge_error_text(exc)) from None
    return {"ok": True, "project": record, "active_id": active_id}


class ProjectCleanup(BaseModel):
    dry_run: bool = True


@router.post("/projects/cleanup")
def cleanup_projects(body: ProjectCleanup | None = None) -> dict[str, Any]:
    """Cache-Cleanup: Default nur Vorschau (dry_run=true), loescht nur mit dry_run=false."""
    dry = True if body is None else bool(body.dry_run)
    try:
        result = _projects_cleanup.cleanup_cache(dry_run=dry, bridge=_projects_bridge)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Cleanup fehlgeschlagen: {exc}") from None
    return result
