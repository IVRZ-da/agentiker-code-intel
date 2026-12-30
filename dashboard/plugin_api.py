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
  PUT  /settings  {"values": {key: wert, ...}} — Whitelist + Typpruefung, schreibt in
                  plugins.entries.agentiker-code-intel.settings.<key>
"""

from __future__ import annotations

import importlib.util
import json
import os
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
