"""Shared rich-based output formatting for scout plugin.

Mirrors the _fmt.py pattern from all 3 source plugins (analysis, bughunt, deep-research).
Single source of truth — replaces 3 duplicates.
"""

from __future__ import annotations

import json
from typing import Any


def fmt_ok(data: dict[str, Any] | str, message: str | None = None) -> str:
    """Success response with green status.

    R8-04: ``ok`` traegt das Werkzeug-Verdikt, damit ein Datenstatus im
    Nutzlast-Dict (``{"status": "failed"}`` bei ``research_save``) nicht mehr
    die Huelle ueberschreibt und die Antwort als Werkzeugfehler erscheint.
    """
    if isinstance(data, str):
        return json.dumps({"status": "ok", "ok": True, "message": data}, ensure_ascii=False)
    result: dict[str, Any] = {"status": "ok", "ok": True}
    if message:
        result["message"] = message
    if isinstance(data, dict):
        result.update(data)
        # Auch wenn die Nutzlast "status" traegt: das Verdikt bleibt True.
        result["ok"] = data.get("ok", True) if isinstance(data.get("ok"), bool) else True
    return json.dumps(result, ensure_ascii=False, default=str)

def fmt_err(message: str, details: dict[str, Any] | None = None) -> str:
    """Error response with red status.

    R7-21: Der Dispatcher liefert eigene Vertragsfehler als ``error``
    (``namespaces._error``), Handler-Fehler kamen aber nur als ``message``.
    Ein Konsument, der ``error`` liest, sah bei jedem ``research_*``-Fehler
    einen leeren String. Beide Schluessel tragen jetzt denselben Text.
    """
    result: dict[str, Any] = {"status": "error", "ok": False, "message": message, "error": message}
    if details:
        result["details"] = details
    return json.dumps(result, ensure_ascii=False, default=str)

def fmt_partial(message: str, data: dict[str, Any] | None = None) -> str:
    """Teilerfolg in einer gemeinsamen Form (R3, 0.6.33).

    Vorher drückte jede Stelle einen Teilerfolg anders aus: bughunt-Scan
    ``status="skipped:..."``, Analyse-Report ohne Feld, recherche
    ``status="partial"``, Memory-Persist nur ein Debug-Log. Hier gibt es
    **eine** Huelle.

    Die bestehenden Schluessel ``status``/``ok``/``message`` bleiben erhalten
    (heutige Leser brechen nicht) — ``ok`` ist ``True``, weil das Werkzeug
    gelaufen ist; der Teilerfolg steht in ``status``. ``reason`` ist neu und
    traegt denselben Text wie ``message``: ein Leser, der nur den Grund will,
    muss nicht die Meldung parsen. ``data`` wird zuletzt gemischt, damit
    Aufrufer Zusatzfelder (``written``/``failed``, ``gaps`` …) anhaengen
    koennen, ohne die Huelle nachzubauen.
    """
    result: dict[str, Any] = {
        "status": "partial",
        "ok": True,
        "message": message,
        "reason": message,
    }
    if isinstance(data, dict):
        result.update(data)
    return json.dumps(result, ensure_ascii=False, default=str)

def fmt_warn(message: str, details: dict[str, Any] | None = None) -> str:
    """Warning response with yellow status."""
    result: dict[str, Any] = {"status": "warning", "message": message}
    if details:
        result["details"] = details
    return json.dumps(result, ensure_ascii=False, default=str)

def fmt_info(message: str, data: dict[str, Any] | None = None) -> str:
    """Informational response."""
    result: dict[str, Any] = {"status": "info", "message": message}
    if data:
        result["data"] = data
    return json.dumps(result, ensure_ascii=False, default=str)

def fmt_table(headers: list[str], rows: list[list[str]], title: str | None = None) -> str:
    """Format as table (simple pipe-delimited for LLM consumption)."""
    parts: list[str] = []
    if title:
        parts.append(title)
    parts.append(" | ".join(headers))
    parts.append(" | ".join("-" * len(h) for h in headers))
    for row in rows:
        parts.append(" | ".join(row))
    return "\n".join(parts)

def fmt_code(code: str, language: str = "", **kwargs) -> str:
    """Format as code block. Ignores extra kwargs for backward compatibility."""
    lang = f"{language}" if language else ""
    return f"```{lang}\n{code}\n```"

def fmt_markdown(text: str) -> str:
    """Ensure text is valid markdown."""
    return text.strip()

def fmt_json(data: Any) -> str:
    """Pretty-print JSON data."""
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


# ---------------------------------------------------------------------------
# response_format: concise | detailed
# ---------------------------------------------------------------------------
#
# Anthropic misst ~1/3 der Tokens bei "concise" ohne Entscheidungsverlust. Die
# Verdichtung passiert zentral (siehe plugin._wrap_response_format), damit
# jeder Handler sie umsonst bekommt und kein Tool eine eigene Variante baut.

CONCISE_LIST_LIMIT = 5
CONCISE_STRING_LIMIT = 240

#: Nutzlast-Felder: die Antwort IST dieser String — kuerzen zerstoert das
#: Artefakt (B4: `report(format=markdown)` schrumpfte 309 auf 240 Zeichen,
#: `research_export.content` ebenso, obwohl der Vertrag zum Speichern einlaedt).
_PAYLOAD_KEYS = frozenset({
    "report", "content", "diagram", "markdown", "fix_prompt", "prompt",
})


def condense(value: Any, *, list_limit: int = CONCISE_LIST_LIMIT,
             string_limit: int = CONCISE_STRING_LIMIT,
             _key: str | None = None) -> Any:
    """Verdichtet eine verschachtelte Struktur fuer ``concise``.

    Listen werden gekuerzt (Rest als ``..._truncated`` vermerkt), lange Strings
    abgeschnitten — ausser es ist ein Nutzlast-Feld (:data:`_PAYLOAD_KEYS`).
    Skalare bleiben unveraendert; Aggregate wie ``count`` muessen stimmen.
    """
    if isinstance(value, str):
        if _key in _PAYLOAD_KEYS or len(value) <= string_limit:
            return value
        return value[: string_limit - 1] + "\u2026"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, list) and len(item) > list_limit and key not in _PAYLOAD_KEYS:
                out[key] = [condense(v, list_limit=list_limit,
                                     string_limit=string_limit, _key=key)
                            for v in item[:list_limit]]
                out[f"{key}_truncated"] = len(item) - list_limit
            else:
                out[key] = condense(item, list_limit=list_limit,
                                    string_limit=string_limit, _key=key)
        return out
    if isinstance(value, list):
        items = value if _key in _PAYLOAD_KEYS else value[:list_limit]
        return [condense(v, list_limit=list_limit,
                         string_limit=string_limit, _key=_key)
                for v in items]
    return value


def condense_json(payload: str, **kwargs: Any) -> str:
    """Wendet :func:`condense` auf einen JSON-String an.

    Nicht-JSON-Ausgaben (Tabellen, Markdown) werden unveraendert
    zurueckgegeben — dort gibt es keine Felder zu verdichten.
    """
    if not isinstance(payload, str):
        return payload
    stripped = payload.strip()
    if not stripped.startswith(("{", "[")):
        return payload
    try:
        data = json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return payload
    return json.dumps(condense(data, **kwargs), ensure_ascii=False, default=str)


def wants_concise(args: dict | None) -> bool:
    """True, wenn der Aufrufer ``response_format="concise"`` gesetzt hat."""
    if not isinstance(args, dict):
        return False
    return str(args.get("response_format", "detailed")).lower() == "concise"
