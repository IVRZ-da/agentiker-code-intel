"""Zentrale Groessengrenzen fuer Datei- und Scan-Operationen.

Die AST-Werkzeuge lasen Dateien ohne ``st_size``-Pruefung komplett ein. Eine
30-MB-Datei belegte 1,86 GB RSS, weil der Baum zusaetzlich im Speicher liegt;
bei 500 MB stirbt der Hermes-Prozess (Bughunt-Runde 7, R7-08).

Die Grenze ist bewusst grosszuegig: Sie soll generierten/minifizierten Code
abfangen, nicht normale Quelldateien.
"""

import json
from pathlib import Path

#: Dateien darueber werden uebersprungen (5 MB).
MAX_FILE_BYTES = 5 * 1024 * 1024

#: Obergrenze einer Tool-Antwort (8 KB). Gemessen 2026-11-30: code_search
#: lieferte im Mittel 12.745 Zeichen, im Maximum 85.355 (Panel-Box) — das
#: 139-fache des Medians (612). Die unkalkulierbare Groesse war ein Hauptgrund,
#: warum der Agent stattdessen ``terminal | grep`` benutzte.
MAX_OUTPUT_BYTES = 8 * 1024

#: Schluessel, deren Listen gekuerzt werden duerfen (Ergebnis-Container).
_LIST_KEYS = (
    "items", "results", "matches", "symbols", "edges", "files", "nodes",
    "callers", "callees", "entries", "data", "ops", "findings", "tests",
)


def is_too_large(path, limit: int = MAX_FILE_BYTES) -> bool:
    """True, wenn *path* groesser als *limit* ist oder sich nicht staten laesst."""
    try:
        return Path(path).stat().st_size > limit
    except OSError:
        return True


def _cut(text: str, limit: int, hint: str) -> str:
    marker = f"\n… truncated ({len(text) - limit} chars). {hint}".rstrip()
    return text[:limit] + marker


def cap_output(
    text,
    limit: int = MAX_OUTPUT_BYTES,
    hint: str = "",
    max_items: int | None = None,
) -> str:
    """Begrenzt eine Tool-Antwort auf *limit* Bytes, ohne JSON zu zerstoeren.

    JSON-Antworten behalten ihre Struktur: Listen werden gekuerzt und mit einem
    ``truncated``-Feld ergaenzt (``dropped``, ``of``, ``hint``), statt mitten im
    String abzuschneiden. ``max_items`` setzt zusaetzlich die op-eigene
    Item-Zusage aus ``op=help`` durch (R8-05) — auch dann, wenn die Antwort
    klein genug waere.
    """
    if not isinstance(text, str):
        return text

    small = len(text.encode("utf-8")) <= limit
    if small and max_items is None:
        return text

    hint = hint or "Narrow the query (path=, depth=, limit=) instead of widening."

    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return text if small else _cut(text, limit, hint)

    if isinstance(data, dict):
        for key in _LIST_KEYS:
            value = data.get(key)
            if not isinstance(value, list) or not value:
                continue
            original = len(value)
            keep = original if max_items is None else min(original, max_items)
            while keep > 0:
                trial = dict(data)
                trial[key] = value[:keep]
                if keep < original:
                    trial["truncated"] = {
                        "dropped": original - keep,
                        "of": original,
                        "hint": hint,
                    }
                rendered = json.dumps(trial, ensure_ascii=False)
                if len(rendered.encode("utf-8")) <= limit:
                    return rendered
                keep //= 2
        if small:
            # max_items war gesetzt, aber es gibt keine kuerzbare Liste.
            return text
        meta = {
            "truncated": True,
            "bytes": len(text.encode("utf-8")),
            "hint": hint,
            "keys": sorted(data)[:20],
        }
        return json.dumps(meta, ensure_ascii=False)[:limit]

    return text if small else _cut(text, limit, hint)
