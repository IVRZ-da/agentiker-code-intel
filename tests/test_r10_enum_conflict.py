"""R10-B10: Enum-Konflikte beim Gruppen-Merge erkennen.

Vorher vereinigte ``_param_meta`` Enums nur fuer die handgepflegte Whitelist
``_ENUM_CONFLICT_FIELDS``. Der naechste Konflikt kam still als falsches Enum an:
der Merge behielt das Enum des Feldes mit der laengeren Beschreibung, die
anderen Werte wurden abgelehnt (exakt der Fehler R9-03, nur unbemerkt).
"""

from __future__ import annotations

import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


def _spec(props: dict) -> dict:
    return {"schema": {"parameters": {"properties": props}}}


def test_conflicting_enums_are_united():
    from code_intel import namespaces as ns

    catalog = {
        "code_a": _spec({"mode": {
            "type": "string", "enum": ["fast", "safe"],
            "description": "Choose the run mode for this operation.",
        }}),
        "code_b": _spec({"mode": {
            "type": "string", "enum": ["dry", "wet"],
            "description": "Mode of the write.",
        }}),
    }

    meta = ns._param_meta(catalog, ["a", "b"])

    assert meta["mode"]["enum"] == ["fast", "safe", "dry", "wet"], meta["mode"]
    assert "|" in meta["mode"]["description"]


def test_identical_enums_keep_their_description():
    from code_intel import namespaces as ns

    catalog = {
        "code_a": _spec({"fmt": {
            "type": "string", "enum": ["json", "text"],
            "description": "Output format for the report.",
        }}),
        "code_b": _spec({"fmt": {
            "type": "string", "enum": ["json", "text"],
            "description": "Output format for the table.",
        }}),
    }

    meta = ns._param_meta(catalog, ["a", "b"])

    assert meta["fmt"]["enum"] == ["json", "text"]
    assert "|" not in meta["fmt"]["description"], meta["fmt"]["description"]


def test_enum_on_one_side_follows_the_longer_description():
    """Dokumentiert die Grenze: ein einseitiges Enum weicht der laengeren
    Beschreibung. Die Loesung ist, das Enum in **beiden** Op-Schemas zu
    deklarieren (so bei ``kind`` in 0.6.63 geschehen) — nicht, es zu erfinden.

    Der Merge darf hier nicht raten: ein Enum aus Op A auf Op B zu uebertragen
    wuerde gueltige Werte von B ablehnen.
    """
    from code_intel import namespaces as ns

    catalog = {
        "code_a": _spec({"kind": {
            "type": "string", "enum": ["class", "function"],
            "description": "Symbol kind filter.",
        }}),
        "code_b": _spec({"kind": {
            "type": "string",
            "description": "Filter by symbol kind, a much longer text that wins the merge.",
        }}),
    }

    meta = ns._param_meta(catalog, ["a", "b"])

    assert "enum" not in meta["kind"], meta["kind"]
    assert "longer text" in meta["kind"]["description"]


def test_kind_has_its_enum_in_the_real_catalog():
    """Die echte Gruppe deklariert es beidseitig — deshalb bleibt es hier."""
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    spec = next(s for s in ns.build_tool_specs(catalog) if s["name"] == "code_meta")
    kind = spec["schema"]["parameters"]["properties"]["kind"]

    assert "enum" in kind, kind
    assert "interface" in kind["enum"]


def test_direction_still_united_in_the_real_catalog():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    spec = next(s for s in ns.build_tool_specs(catalog) if s["name"] == "code_graph")
    direction = spec["schema"]["parameters"]["properties"]["direction"]

    for value in ("LR", "TD", "incoming", "outgoing", "both"):
        assert value in direction["enum"], (value, direction["enum"])
