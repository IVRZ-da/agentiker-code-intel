"""Query-Smoke-Gate (Bughunt R39, Lehre 1).

Eine tote tree-sitter-Query ist stumm: `except` um `Query(...)` schluckt den
QueryError, der Op liefert 0 Treffer und sieht wie ein leeres Projekt aus. In
R38 wurde das fuer `type_hierarchy` punktuell gefixt — dieselbe Klasse steckte
danach noch in `search_by_error`, `_import_graph` und `search_extractor`.

Dieser Test kompiliert **jedes** Query-Literal des Repos gegen seine
installierte Grammatik. Er sammelt selbst aus den Modulen, damit eine neue
Query ohne Grammatik-Check hier auftaucht.
"""
from __future__ import annotations

import importlib

import pytest

pytest.importorskip("tree_sitter")

from tree_sitter import Language, Query  # noqa: E402

# Module, die Query-Literale halten. Neue Query-Module hier eintragen.
# R40-C09: diese Liste enthielt drei Module, die der Sammler nie erfassen kann,
# weil sie ihre Queries erst zur Laufzeit bauen (siehe _DYNAMIC_QUERY_MODULES).
# Sie zaehlten nur zur Schwelle und verdeckten damit den Ausfall echter Module.
_QUERY_MODULES = [
    "code_intel.tools.search_by_error",
    "code_intel.tools.type_hierarchy",
    "code_intel.tools.unused",
    "code_intel.tools.duplicates_extractor",
    "code_intel._import_graph",
]

# R40-C11: Module mit Queries, die erst im Aufruf entstehen (Builder/Format).
# Ein statisches Sammel-Gate erreicht sie nicht — sie brauchen Verhaltenstests.
# R40-C09: hier standen zusaetzlich "code_intel.tools.imports" und
# "code_intel.tools.call_graph" — beide Module existieren nicht; sie fuellten
# nur die Schwelle.
_DYNAMIC_QUERY_MODULES = [
    "code_intel.tools.search_extractor",
]


def _grammar(lang_key: str):
    """Grammatik-Objekt fuer einen Sprach-Key oder None."""
    key = (lang_key or "").lower().replace("-", "_")
    try:
        if key in ("python", "py"):
            import tree_sitter_python as g
            return Language(g.language())
        if key == "typescript":
            import tree_sitter_typescript as g
            return Language(g.language_typescript())
        if key == "tsx":
            import tree_sitter_typescript as g
            return Language(g.language_tsx())
        if key in ("javascript", "js", "jsx"):
            import tree_sitter_javascript as g
            return Language(g.language())
        if key == "rust":
            import tree_sitter_rust as g
            return Language(g.language())
        if key == "rattle":
            import tree_sitter_rattle as g
            return Language(g.language())
        if key == "go":
            import tree_sitter_go as g
            return Language(g.language())
        if key == "java":
            import tree_sitter_java as g
            return Language(g.language())
    except Exception:  # noqa: BLE001 — Grammatik nicht installiert
        return None
    return None


def _looks_like_query(value: str) -> bool:
    return "(" in value and "@" in value and len(value) < 4000


def _collect(module_name: str) -> list[tuple[str, str, str]]:
    """(Quelle, Sprach-Key, Query) aus einem Modul ziehen."""
    try:
        mod = importlib.import_module(module_name)
    except Exception:  # noqa: BLE001 — Modul nicht ladbar: nicht Aufgabe dieses Tests
        return []
    found: list[tuple[str, str, str]] = []
    for attr in dir(mod):
        if attr.startswith("__"):
            continue
        value = getattr(mod, attr, None)
        if isinstance(value, str) and _looks_like_query(value):
            lang = ("typescript" if "TS" in attr.upper()
                    else "javascript" if "_JS" in attr.upper()
                    else "python" if "PY" in attr.upper()
                    else "")
            found.append((f"{module_name}.{attr}", lang, value))
        elif isinstance(value, dict):
            if not value or not all(isinstance(v, str) for v in value.values()):
                continue
            if not any(_looks_like_query(v) for v in value.values()):
                continue
            for lang, query in value.items():
                if _looks_like_query(query):
                    found.append((f"{module_name}.{attr}[{lang}]", str(lang), query))
    return found


def _all_queries() -> list[tuple[str, str, str]]:
    collected: list[tuple[str, str, str]] = []
    for mod in _QUERY_MODULES:
        collected.extend(_collect(mod))
    return collected


def test_query_smoke_covers_the_repo():
    queries = _all_queries()
    # R40-C09: 45 ist der Ist-Stand. Die alte Schwelle 30/45 liess den Ausfall
    # eines ganzen Moduls (z.B. _import_graph mit 7 Queries) gruen durch.
    assert len(queries) >= 45, f"nur {len(queries)} Queries gefunden — Sammler pruefen"


def test_jedes_statische_query_modul_liefert_queries():
    """Ein gelistetes Modul muss tatsaechlich Queries beisteuern (R40-C09)."""
    empty = [mod for mod in _QUERY_MODULES if not _collect(mod)]
    assert not empty, f"Module ohne gefundene Query: {empty}"


def test_dynamische_query_module_sind_ladbar():
    """R40-C11: das statische Gate erreicht sie nicht — mindestens ladbar."""
    for mod in _DYNAMIC_QUERY_MODULES:
        importlib.import_module(mod)


def test_every_query_compiles_for_its_grammar():
    dead = []
    checked = 0
    for source, lang, query in _all_queries():
        grammars = []
        if lang:
            g = _grammar(lang)
            if g is not None:
                grammars.append((lang, g))
        if not grammars:
            # Ohne Sprachangabe: es genuegt, wenn irgendeine Grammatik sie kennt.
            for cand in ("python", "typescript", "tsx", "javascript", "rust", "rattle", "go", "java"):
                g = _grammar(cand)
                if g is not None:
                    grammars.append((cand, g))
        ok = False
        last_error = ""
        for cand, grammar in grammars:
            try:
                Query(grammar, query)
                ok = True
                break
            except Exception as exc:  # noqa: BLE001 — genau dieser Fall ist der Befund
                last_error = f"{cand}: {exc}"
        checked += 1
        if not ok:
            dead.append(f"{source} ({last_error})")
    assert checked >= 30, f"nur {checked} Queries geprueft"
    assert not dead, "unmoegliche Queries:\n  " + "\n  ".join(dead)
