"""Dashboard-Backend fuer den Tab "Code Intel".

Vom Hermes-Dashboard unter ``/api/plugins/agentiker-code-intel/`` gemountet
(dashboard/manifest.json -> ``api``). Laeuft im Dashboard-Prozess; Schreiben geht
ausschliesslich ueber ``hermes_cli.plugins_state.save_plugin_setting`` — derselbe
Writer wie ``ctx.set_config`` (Lock, managed-install-Schutz). Fehlt das Modul,
antwortet PUT mit 503 statt mit einem zweiten YAML-Writer.

Routen:
  GET  /status    Settings (Wert + Quelle env|config|default), Read-only-Status, Usage-Kurzstatistik
  PUT  /settings  {"values": {key: wert, ...}} — Whitelist + Typpruefung, schreibt in
                  plugins.entries.agentiker-code-intel.settings.<key>
"""

from __future__ import annotations

import importlib.util
import json
import os
import time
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


_USAGE_CACHE: dict[str, Any] = {"entry": None}


def _parse_ts(raw: Any) -> float | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        from datetime import datetime

        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _usage_snapshot(days: int = USAGE_DAYS) -> dict[str, Any]:
    """Kurzstatistik aus plugin-usage.jsonl (gecacht auf mtime/size). Zaehlt nur
    plugin == code_intel (Firecrawl-Zeilen im selben Log bleiben aussen vor). Wirft nie."""
    path = _usage_path()
    try:
        st = path.stat()
    except OSError:
        return {"available": False, "path": str(path)}
    key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, days)
    entry = _USAGE_CACHE.get("entry")
    if entry is not None and entry[0] == key:
        return entry[1]
    cutoff = time.time() - days * 86400
    calls = 0
    guard = 0
    errors = 0
    by_tool: dict[str, int] = {}
    try:
        with path.open("rb") as fh:
            if st.st_size > _USAGE_MAX_BYTES:
                fh.seek(st.st_size - _USAGE_MAX_BYTES)
                fh.readline()  # angeschnittene erste Zeile verwerfen
            for raw in fh:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                ts = _parse_ts(rec.get("ts"))
                if ts is None or ts < cutoff:
                    continue
                if rec.get("plugin") != "code_intel":
                    continue
                tool = str(rec.get("tool") or "")
                if rec.get("origin") == "guard":
                    guard += 1
                    continue
                calls += 1
                if rec.get("error"):
                    errors += 1
                by_tool[tool] = by_tool.get(tool, 0) + 1
        value = {
            "available": True,
            "days": days,
            "calls": calls,
            "guard_served": guard,
            "errors": errors,
            "top_tools": dict(sorted(by_tool.items(), key=lambda kv: kv[1], reverse=True)[:8]),
        }
    except OSError as exc:
        value = {"available": False, "path": str(path), "error": str(exc)}
    _USAGE_CACHE["entry"] = (key, value)
    return value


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
