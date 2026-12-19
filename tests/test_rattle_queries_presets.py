"""Rattle-Queries in code_intel: eigene Symbol-Queries und Presets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_rattle", reason="tree-sitter-rattle not installed")

from code_intel.tools.base import _get_language  # noqa: E402
from code_intel.tools.search_extractor import (  # noqa: E402
    _CODE_SEARCH_PRESETS,
    _resolve_preset,
    code_search_tool,
)
from code_intel.tools.symbol_queries import _SYMBOL_QUERIES  # noqa: E402
from code_intel.tools.symbols import extract_symbols  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "rattle_sample.rt"


def test_rattle_symbol_queries_are_dedicated() -> None:
    assert "rattle" in _SYMBOL_QUERIES
    assert _SYMBOL_QUERIES["rattle"].strip() != _SYMBOL_QUERIES["rust"].strip()
    assert "Rattle" in _SYMBOL_QUERIES["rattle"]


def test_rattle_symbol_query_compiles_and_extracts_symbols() -> None:
    lang = _get_language("rattle")
    assert lang is not None
    import tree_sitter

    tree_sitter.Query(lang, _SYMBOL_QUERIES["rattle"])
    symbols = extract_symbols(FIXTURE.read_bytes(), "rattle")
    names = {s["name"] for s in symbols}
    assert {"Even", "max", "scaled"} <= names, names
    # Vertragsklauseln sind keine Symbole.
    assert not ({"requires", "ensures", "ghost", "limit"} & names), names


def test_rattle_presets_compile() -> None:
    lang = _get_language("rattle")
    assert lang is not None
    import tree_sitter

    for preset in ("contracts", "ghost", "prove", "lets", "assignments"):
        assert preset in _CODE_SEARCH_PRESETS, preset
        query = _resolve_preset(preset, "rattle")
        assert query, preset
        tree_sitter.Query(lang, query)


def test_rattle_presets_find_constructs(tmp_path) -> None:
    def count(path: Path, preset: str) -> dict:
        result = json.loads(code_search_tool(str(path), preset=preset))
        assert result["language"] == "rattle", result
        return result

    assert count(FIXTURE, "contracts")["match_count"] == 5
    assert count(FIXTURE, "ghost")["match_count"] >= 1
    assert count(FIXTURE, "prove")["match_count"] == 1
    assert count(FIXTURE, "lets")["match_count"] == 1

    assign = tmp_path / "assign.rt"
    assign.write_text(
        "fn f(x: u8) -> u8 {\n    let mut y = x;\n    y = 2;\n    y\n}\n",
        encoding="utf-8",
    )
    assert count(assign, "assignments")["match_count"] == 3  # lhs/rhs/assign


def test_rust_lets_and_assignments_presets_compile() -> None:
    lang = _get_language("rust")
    assert lang is not None
    import tree_sitter

    for preset in ("lets", "assignments"):
        query = _resolve_preset(preset, "rust")
        assert query, preset
        tree_sitter.Query(lang, query)
