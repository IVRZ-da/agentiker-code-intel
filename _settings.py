"""Einstellungen fuer code_intel: Registry + Resolver.

Quelle in dieser Reihenfolge (erste gesetzte gewinnt):

1. Umgebungsvariable (``spec["env"]``) — gewinnt bewusst, damit Tests,
   CLI-Overrides und der Prozess-Startwert (``.env``) immer Vorrang haben.
2. ``plugins.entries.agentiker-code-intel.settings.<key>`` in
   ``$HERMES_HOME/config.yaml`` — der Betriebsmodus, live aenderbar (die
   Datei wird per mtime/size gecacht und bei Aenderung neu gelesen).
3. Default aus der Registry (identisch mit dem ``config_schema`` in
   ``plugin.yaml``, das Hermes fuer seinen Settings-Hub liest).

Die Datei wird direkt mit ``yaml.safe_load`` gelesen und NICHT ueber
``hermes_cli.config``: der Import klappt nur, wenn die hermes-agent-Wurzel im
``sys.path`` liegt (Gateway ja, Test-/CLI-Prozess aus dem Repo nein) und
wuerde das Plugin an Hermes-Interna koppeln. Der Resolver darf nie werfen —
jeder Fehler faellt auf den Default zurueck.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

PLUGIN_ID = "agentiker-code-intel"

#: Sentinel fuer "Wert nicht verwertbar" (nicht mit None verwechseln:
#: backup_dir=None ist ein gueltiger Wert und bedeutet "Default-Pfad").
_UNSET = object()

SETTINGS: dict[str, dict[str, Any]] = {
    "grep_guard": {
        "env": "CODE_INTEL_GREP_GUARD",
        "type": "bool",
        "default": True,
        "live": True,
        "label": "terminal-Guard",
        "description": (
            "Blockt `terminal | grep` auf Source-Code und verweist auf code_search. "
            "Master-Schalter: aus = read_file- und search_files-Guard sind mit aus."
        ),
    },
    "read_file_guard": {
        "env": "CODE_INTEL_READ_FILE_GUARD",
        "type": "bool",
        "default": True,
        "live": True,
        "label": "read_file-Guard",
        "description": (
            "Blockt Voll-Reads von Source-Dateien ueber 120 Zeilen ohne offset/limit "
            "und liefert die Uebersicht gleich mit."
        ),
    },
    "search_files_guard": {
        "env": "CODE_INTEL_SEARCH_FILES_GUARD",
        "type": "bool",
        "default": True,
        "live": True,
        "label": "search_files-Guard",
        "description": (
            "Blockt die Suche nach einem nackten Bezeichner auf Source-Pfaden "
            "(Regex-Suchen bleiben frei) und liefert code_search-Treffer mit."
        ),
    },
    "policy_enforce": {
        "env": "CODE_INTEL_POLICY",
        "type": "bool",
        "default": True,
        "live": True,
        "label": "Policy-Middleware",
        "description": (
            "Ersetzt read_file/search_files auf Source-Code durch code_search "
            "(Ergebnis statt Block) und liefert im terminal-Guard Treffer mit. "
            "Aus = Policy-Middleware (inkl. execute_code-Gate) aus."
        ),
    },
    "transform_enabled": {
        "env": "CODE_INTEL_TRANSFORM",
        "type": "bool",
        "default": True,
        "live": True,
        "label": "Auto-Begleiter",
        "description": (
            "Haengt an das Ergebnis von patch/write_file auf Source-Dateien "
            "Zusatzinfos an (Diagnostics, unused_finder, Nudge), bevor es ins "
            "Modell geht. Aus = transform_tool_result-Hook bleibt stumm."
        ),
    },
    "eager_tools": {
        "env": "CODE_INTEL_EAGER_TOOLS",
        "type": "str",
        "default": "",
        "live": False,
        "label": "Eager-Tools",
        "description": (
            "Komma-Liste der code_intel-Tools, die direkt im Tool-Set stehen (eager) statt "
            "hinter tool_search. Default: code_search, code_symbols, code_overview, "
            "code_diagnostics (Namespace-Modus: die 8 Dispatcher). Leer/ungueltig = Default. "
            "Wirkt nach Neustart des Gateways."
        ),
    },
    "ticket_ttl_min": {
        "env": "CODE_INTEL_TICKET_TTL_MIN",
        "type": "str",
        "default": "60",
        "live": True,
        "label": "Ticket-TTL (Minuten)",
        "description": (
            "Gueltigkeit eines code_intel-Tickets in Minuten (als Text, Default 60): "
            "nach code_search/code_lsp auf eine Datei sind Shell-Zeilenbereichs-"
            "Reads (head/tail/sed -n) auf diese Datei so lange erlaubt; read_file-"
            "Zeilenbereiche sind ohnehin ohne Ticket frei. Unlesbarer Wert = 60."
        ),
    },
    "log_level": {
        "env": "CODE_INTEL_LOG_LEVEL",
        "type": "str",
        "default": "WARNING",
        "live": False,
        "choices": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        "label": "Log-Level",
        "description": (
            "Log-Level des Plugins. Der Logger wird beim Import erzeugt — "
            "Aenderung wirkt erst nach Neustart von Gateway/Dashboard."
        ),
    },
    "backup_dir": {
        "env": "CODE_INTEL_BACKUP_DIR",
        "type": "str",
        "default": None,
        "live": True,
        "label": "Backup-Verzeichnis",
        "description": (
            "Zielverzeichnis fuer Backups vor Refactorings. Leer = "
            "~/.hermes/cache/scratch/code_intel_backups."
        ),
    },
    "project_default_path": {
        "env": "CODE_INTEL_PROJECT_DEFAULT_PATH",
        "type": "bool",
        "default": False,
        "live": True,
        "label": "Aktives Projekt als Default-Pfad",
        "description": (
            "Fehlt einem code_*-Aufruf das path-Argument, wird der Ordner des "
            "aktiven Hermes-Projekts (projects.db) verwendet statt des Prozess-cwd. "
            "Aus = Prozess-cwd wie bisher."
        ),
    },
    "project_context_line": {
        "env": "CODE_INTEL_PROJECT_CONTEXT_LINE",
        "type": "bool",
        "default": False,
        "live": True,
        "label": "Projekt-Kontextzeile (pre_llm_call)",
        "description": (
            "Haengt an den pre_llm_call-Kontext eine Kurzzeile mit aktivem Projekt "
            "und Index-Status (Nicht-Subagenten). Aus = keine Zeile."
        ),
    },
}

#: (Pfad, mtime_ns, ctime_ns, ino, size) -> settings-Dict aus config.yaml.
_CONFIG_CACHE: dict[str, tuple[tuple[int, int, int, int], dict[str, Any]]] = {}


def config_path() -> Path:
    """``$HERMES_HOME/config.yaml`` (Default ``~/.hermes``).

    ``HERMES_HOME`` wird gestrippt und expandiert (``~``); ein leerer/blanker Wert
    faellt auf ``~/.hermes`` zurueck statt auf ein Verzeichnis relativ zum CWD.
    """
    raw = (os.environ.get("HERMES_HOME") or "").strip()
    if raw:
        return Path(raw).expanduser() / "config.yaml"
    return Path.home() / ".hermes" / "config.yaml"


def _config_settings() -> dict[str, Any]:
    """Settings-Teilbaum aus config.yaml, gecacht auf (mtime_ns, ctime_ns, ino, size).

    ctime/ino zusaetzlich zu mtime/size: rsync -t oder ``touch -r`` stellen die
    mtime wieder her, ctime aendert sich trotzdem.
    Wirft nie: fehlende Datei, kaputtes YAML oder fremde Struktur -> ``{}``.
    """
    path = config_path()
    try:
        st = path.stat()
    except OSError:
        return {}
    key = (st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_size)
    cached = _CONFIG_CACHE.get(str(path))
    if cached is not None and cached[0] == key:
        return cached[1]
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        entries = (data.get("plugins") or {}).get("entries") or {}
        entry = entries.get(PLUGIN_ID) or {}
        settings = entry.get("settings") if isinstance(entry, dict) else None
        result = dict(settings) if isinstance(settings, dict) else {}
    except Exception:  # noqa: BLE001 — Resolver darf nie werfen
        result = {}
    _CONFIG_CACHE[str(path)] = (key, result)
    return result


def reset_cache() -> None:
    """Cache leeren (Tests, oder nach einem Schreibvorgang im selben Prozess)."""
    _CONFIG_CACHE.clear()


def _coerce_bool(raw: Any) -> Any:
    """Legacy-Semantik der Guards: nur 0/false/off/no ist aus."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() not in ("0", "false", "off", "no")
    if isinstance(raw, (int, float)):
        return bool(raw)
    return _UNSET


def _coerce_str(raw: Any, choices: list[str] | None = None, *, allow_none: bool = False) -> Any:
    """String-Wert. ``None``/leer ist nur erlaubt, wo der Default ``None`` ist
    (backup_dir = Default-Pfad). Bei ``log_level`` ist null ein ungueltiger Wert und
    faellt auf den Default zurueck statt die Oberflaeche mit value=null zu fuellen."""
    if raw is None:
        return None if allow_none else _UNSET
    if not isinstance(raw, str):
        return _UNSET
    value = raw.strip()
    if not value:
        return None if allow_none else _UNSET
    if choices is not None:
        value = value.upper()
        return value if value in choices else _UNSET
    return os.path.expanduser(value) if allow_none else value


def _coerce(spec: dict[str, Any], raw: Any) -> Any:
    if spec["type"] == "bool":
        return _coerce_bool(raw)
    return _coerce_str(raw, spec.get("choices"), allow_none=spec.get("default") is None)


def _env_value(spec: dict[str, Any]) -> Any:
    """Rohwert der Umgebungsvariablen; ``_UNSET`` wenn nicht gesetzt/leer."""
    raw = os.environ.get(spec["env"])
    if raw is None or str(raw).strip() == "":
        return _UNSET
    return raw


def setting_source(key: str) -> str:
    """Woher der wirksame Wert kommt: ``env`` | ``config`` | ``default``."""
    spec = _spec(key)
    if _coerce(spec, _env_value(spec)) is not _UNSET:
        return "env"
    cfg = _config_settings()
    if key in cfg and _coerce(spec, cfg[key]) is not _UNSET:
        return "config"
    return "default"


def _spec(key: str) -> dict[str, Any]:
    try:
        return SETTINGS[key]
    except KeyError:
        raise KeyError(f"Unbekannte code_intel-Einstellung: {key!r}") from None


def get_setting(key: str) -> Any:
    """Wirksamer Wert: env > config.yaml > Default (siehe Modul-Docstring)."""
    spec = _spec(key)
    env_value = _coerce(spec, _env_value(spec))
    if env_value is not _UNSET:
        return env_value
    cfg = _config_settings()
    if key in cfg:
        cfg_value = _coerce(spec, cfg[key])
        if cfg_value is not _UNSET:
            return cfg_value
    return spec["default"]


def describe() -> dict[str, dict[str, Any]]:
    """Alles, was eine Einstellungs-Seite braucht (Wert, Quelle, Metadaten)."""
    out: dict[str, dict[str, Any]] = {}
    for key, spec in SETTINGS.items():
        out[key] = {
            "value": get_setting(key),
            "source": setting_source(key),
            "type": spec["type"],
            "default": spec["default"],
            "live": spec["live"],
            "label": spec["label"],
            "description": spec["description"],
            "env": spec["env"],
            **({"choices": spec["choices"]} if "choices" in spec else {}),
        }
    return out


_BOOL_TRUE = frozenset({"1", "true", "on", "yes"})
_BOOL_FALSE = frozenset({"0", "false", "off", "no"})


def _validate_backup_dir(value: Any) -> Any:
    """Pfad normalisieren und pruefen: expanduser, absolut, keine Steuerzeichen."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("backup_dir: Wert muss ein Pfad-String sein")
    raw = value.strip()
    if not raw:
        return None
    if any(ch == "\x00" or ord(ch) < 32 for ch in raw):
        raise ValueError("backup_dir: Steuerzeichen sind nicht erlaubt")
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise ValueError("backup_dir: Pfad muss absolut sein (oder mit ~ beginnen)")
    return os.path.normpath(path)


def validate(key: str, value: Any) -> Any:
    """Strikte Typpruefung fuer einen Schreibvorgang; wirft ``ValueError`` bei Murks.

    Bewusst strenger als ``_coerce`` (das fuer env/config die Legacy-Semantik
    braucht): ein Schreibvorgang ueber die API darf nicht aus "nein" oder "flase"
    still ein ``True`` machen.
    """
    spec = _spec(key)
    if spec["type"] == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        if isinstance(value, str):
            low = value.strip().lower()
            if low in _BOOL_TRUE:
                return True
            if low in _BOOL_FALSE:
                return False
        raise ValueError(f"{key}: Wert {value!r} ist kein Bool (true/false, 1/0, on/off, yes/no)")
    if key == "backup_dir":
        return _validate_backup_dir(value)
    coerced = _coerce(spec, value)
    if coerced is _UNSET:
        raise ValueError(f"{key}: Wert {value!r} passt nicht zum Typ {spec['type']}")
    return coerced


def schema() -> dict[str, dict[str, Any]]:
    """``config_schema``-Abbild fuer plugin.yaml (Typ, Default, Beschreibung)."""
    out: dict[str, dict[str, Any]] = {}
    for key, spec in SETTINGS.items():
        entry: dict[str, Any] = {
            "type": spec["type"],
            "description": spec["description"],
        }
        if spec["default"] is not None:
            entry["default"] = spec["default"]
        out[key] = entry
    return out
