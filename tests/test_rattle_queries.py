"""Rattle-Queries an Grammatik 0.1.7: let_expression, ghost, Fields, Variants."""

from __future__ import annotations

import importlib.metadata as metadata
from pathlib import Path

import pytest

SAMPLE = """pub struct S { pub a: u8, b: u8 }
pub enum E { A, B(u8) }
pub union U { u: u8 }
pub const C: u8 = 1;
static S2: u8 = 0;
pub type Alias = u8;
ghost G = { 0 };
pub fn f(x: u8) -> u8 { x }
fn g(y: u8) -> u8 {
    let a = (let Some(x) = y == y);
    let b = 1;
    b
}
pub trait T {
    type Assoc;
    fn sig(&self) -> u8;
}
macro_rules! m { ($e:expr) => { $e }; }
"""


def _capture(query_text: str, capture: str = "name") -> list[str]:
    from tree_sitter import Query, QueryCursor

    from code_intel.tools.base import _get_language, _get_parser

    lang = _get_language("rattle")
    parser = _get_parser("rattle")
    assert lang is not None
    assert parser is not None
    source = SAMPLE.encode("utf-8")
    tree = parser.parse(source)
    assert tree is not None
    assert not tree.root_node.has_error
    query = Query(lang, query_text)
    cursor = QueryCursor(query)
    texts: list[str] = []
    for _pattern_index, captures in cursor.matches(tree.root_node):
        for node in captures.get(capture, []):
            texts.append(source[node.start_byte : node.end_byte].decode("utf-8", errors="replace"))
    return texts


def test_grammar_017_installed() -> None:
    version = metadata.version("tree-sitter-rattle")
    major, minor, patch = (int(p) for p in version.split(".")[:3])
    assert (major, minor, patch) >= (0, 1, 7), version


def test_search_extractor_lets_and_definitions_presets() -> None:
    from code_intel.tools.search_extractor import _resolve_preset

    lets_query = _resolve_preset("lets", "rattle")
    assert lets_query
    assert "let_expression" in lets_query
    lets = _capture(lets_query, capture="let")
    assert any(t.startswith("let Some(x)") for t in lets), lets
    assert any(t.startswith("let a") for t in lets), lets
    assert any(t.startswith("let b") for t in lets), lets
    assert len(lets) == 3, lets

    defs_query = _resolve_preset("definitions", "rattle")
    assert defs_query
    assert defs_query == _resolve_preset("defs", "rattle")
    names = set(_capture(defs_query))
    expected = {
        "f", "g", "sig", "S", "E", "U", "T", "C", "S2", "Alias", "G",
        "A", "B", "Assoc", "a", "b", "u", "m",
    }
    assert expected <= names, expected - names


def test_symbol_queries_rattle_include_017_kinds() -> None:
    from code_intel.tools.symbol_queries import _SYMBOL_QUERIES

    names = set(_capture(_SYMBOL_QUERIES["rattle"]))
    expected = {"G", "C", "S2", "Alias", "Assoc", "sig", "A", "B", "a", "b", "u"}
    assert expected <= names, expected - names


def test_unused_fallback_and_extraction_queries(tmp_path: Path) -> None:
    from code_intel.tools.unused import (
        _DEFINITION_NODE_TYPES,
        _FALLBACK_QUERIES,
        _extract_functions_from_file,
    )

    names = set(_capture(_FALLBACK_QUERIES["rattle"]))
    expected = {"G", "C", "S2", "Alias", "Assoc", "sig", "A", "B", "a", "b", "u"}
    assert expected <= names, expected - names
    assert {"ghost_item", "enum_variant", "field_declaration", "associated_type"} <= _DEFINITION_NODE_TYPES

    src = tmp_path / "sample.rt"
    src.write_text(SAMPLE, encoding="utf-8")
    file_functions, all_texts, _limit = _extract_functions_from_file(
        str(src), {}, 100, str(src)
    )
    extracted = {name for entries in file_functions.values() for name, _line in entries}
    assert expected <= extracted, expected - extracted
    assert str(src) in all_texts


def test_impact_functions_query_uses_017_definitions(tmp_path: Path) -> None:
    from code_intel.tools.impact import _find_functions_in_file

    src = tmp_path / "sample.rt"
    src.write_text(SAMPLE, encoding="utf-8")
    found = _find_functions_in_file(str(src))
    names = {entry["name"] for entry in found}
    expected = {"f", "g", "sig", "G", "C", "S2", "Alias", "A", "B", "Assoc", "a", "b"}
    assert expected <= names, expected - names
