"""Nutzungs-Messung: eine JSONL-Zeile pro Scout-Tool-Aufruf.

Ohne diese Zahlen ist „wird kaum benutzt" Bauchgefühl. Die Datei ist append-only,
eine Zeile pro Aufruf, kein Locking nötig (Zeilen < 4 KiB, ``O_APPEND`` ist atomar).

Pfad: ``<hermes-home>/logs/plugin-usage.jsonl`` — ``HERMES_HOME`` gewinnt
(gleiches Muster wie :mod:`code_intel.bughunt._compat.paths`), umstellbar über
``PLUGIN_USAGE_LOG`` (Tests schreiben in ein tmp-Verzeichnis). Auswertung::

    python3 -c "import json,collections,sys; \\
      c=collections.Counter((json.loads(l)['tool'], json.loads(l)['op']) \\
      for l in open('/home/jo/.hermes/logs/plugin-usage.jsonl')); print(c.most_common(20))"
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG_ENV = "PLUGIN_USAGE_LOG"

# Dispatcher-Namen (Namespace-Modus) und deren Legacy-Präfixe (SCOUT_NAMESPACES=0).
# Achtung: die Legacy-Namen heißen ``bug_hunt_*`` (mit Unterstrich), nicht ``bughunt_*``.
_DOMAINS = ("bughunt",)
_LEGACY_PREFIXES = ("bug_hunt_",)


def _default_log() -> Path:
    """``<hermes-home>/logs/plugin-usage.jsonl``.

    C-11: Vorher ein bei Import eingefrorenes ``~/.hermes``. Ein fremdes
    ``HERMES_HOME`` (Profil, Test, Unterprozess) schrieb damit weiter in den
    Default-Store — das Log war fuer das laufende Profil unsichtbar. Der
    Pfad wird deshalb zur Laufzeit aus :mod:`code_intel.bughunt._compat.paths` abgeleitet,
    das ``HERMES_HOME`` bereits respektiert.
    """
    from code_intel.bughunt._compat.paths import _hermes_home

    return _hermes_home() / "logs" / "plugin-usage.jsonl"


def log_path() -> Path:
    """Ziel-Datei; ``PLUGIN_USAGE_LOG`` gewinnt (Tests, Umzüge)."""
    raw = os.environ.get(LOG_ENV, "").strip()
    return Path(raw) if raw else _default_log()


def is_scout_tool(name: str) -> bool:
    """True für den bughunt-Dispatcher und seine 14 Legacy-Einzelnamen."""
    return name in _DOMAINS or name.startswith(_LEGACY_PREFIXES)


def _normalize_op(op: str) -> str | None:
    """Kurzname, klein geschrieben — wie der Namespace-Dispatcher ihn aufloest.

    C-13: ``namespaces.build_handler`` akzeptiert ``by_full`` *und*
    ``by_short``; ``bug_hunt_scan`` und ``scan`` landen auf demselben Handler.
    Das Usage-Log zaehlte sie als zwei Ops und war damit fuer die Auswertung
    unbrauchbar. Gross-/Kleinschreibung und Leerraum fallen hier ebenfalls weg
    (``" BUG_HUNT_Scan "`` → ``"scan"``).
    """
    value = op.strip().lower()
    if not value:
        return None
    for prefix in _LEGACY_PREFIXES:
        if value.startswith(prefix) and len(value) > len(prefix):
            return value[len(prefix):]
    return value


#: ``status``-Werte, die keinen Fehler bedeuten (Host-Vertrag, wie code_intel).
_OK_STATUS = frozenset({"ok", "success", "completed", "succeeded", ""})


def _is_error(kwargs: dict[str, Any]) -> bool:
    """Fehlerflag aus dem Host-Vertrag ableiten.

    Der Host liefert ``status`` (``ok``/``error``) plus ``error_type`` und
    ``error_message`` — kein ``error``/``is_error``. Vorher stand deshalb in
    jeder Zeile ``error=false``; die Auswertung hielt gescheiterte Aufrufe
    fuer Erfolge (uebernommen aus code_intel/usage.py).
    """
    for key in ("is_error", "error"):
        value = kwargs.get(key)
        if value is None:
            continue
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() not in _OK_STATUS
    status = kwargs.get("status")
    if isinstance(status, str):
        return status.strip().lower() not in _OK_STATUS
    return bool(kwargs.get("error_type") or kwargs.get("error_message"))


def _op_of(kwargs: dict[str, Any]) -> str | None:
    """``op`` aus den Tool-Argumenten, egal ob dict oder JSON-String.

    R5-06: Der Host uebergibt die Tool-Argumente als ``args``; die früheren
    Schlüssel ``arguments``/``tool_args`` kannte er nicht. Jede Messzeile hatte
    deshalb ``op: null``. ``args`` wird zuerst gelesen, die alten Namen bleiben
    als Fallback für Fremd-Aufrufer. Der Wert wird normalisiert (C-13).
    """
    args: Any = (kwargs.get("args") or kwargs.get("arguments")
                 or kwargs.get("tool_args") or {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None
    if isinstance(args, dict):
        op = args.get("op")
        return _normalize_op(op) if isinstance(op, str) else None
    return None


def on_post_tool_call(**kwargs: Any) -> None:
    """Schreibt eine Messzeile für jeden Scout-Aufruf; bricht nie einen Turn."""
    name = str(kwargs.get("tool_name") or "")
    if not is_scout_tool(name):
        return
    try:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "plugin": "code_intel",
            "tool": name,
            "op": _op_of(kwargs),
            "session_id": kwargs.get("session_id"),
            "error": _is_error(kwargs),
            "status": kwargs.get("status") if isinstance(kwargs.get("status"), str) else None,
        }
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 — Messung darf nie einen Turn brechen
        pass
