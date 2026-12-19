"""Rattle (.rt) integration: extension maps, language loading, query keys."""

from pathlib import Path

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")
pytest.importorskip("tree_sitter_rattle", reason="tree-sitter-rattle not installed")

from tree_sitter import Parser, Query  # noqa: E402

from code_intel import _import_graph  # noqa: E402
from code_intel.code_tools import _EXT_TO_LANG, _get_language, detect_language  # noqa: E402
from code_intel.tools import base as base_mod  # noqa: E402
from code_intel.tools import language as lang_mod  # noqa: E402
from code_intel.tools.complexity import _FUNCTION_QUERIES  # noqa: E402
from code_intel.tools.search_by_error import _ERROR_LANG_ALIASES, _ERROR_QUERIES  # noqa: E402
from code_intel.tools.search_extractor import _CODE_SEARCH_PRESETS  # noqa: E402
from code_intel.tools.symbol_queries import _SYMBOL_QUERIES  # noqa: E402
from code_intel.tools.unused import _FALLBACK_QUERIES, _IMPORT_QUERIES  # noqa: E402
from code_intel.tools.impact import _IMPACT_SCAN_EXTS  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "rattle_sample.rt"


def test_ext_maps_cover_rt():
    for mapping in (
        lang_mod._EXT_TO_LANG,
        base_mod._EXT_TO_LANG,
        _EXT_TO_LANG,
        _import_graph._EXT_TO_LANG,
    ):
        assert mapping.get(".rt") == "rattle"


def test_detect_language_rt(tmp_path):
    p = tmp_path / "x.rt"
    p.write_text("fn f() {}\n")
    assert detect_language(str(p)) == "rattle"
    assert detect_language(str(p), explicit_lang="rattle") == "rattle"


def test_language_init_loads_rattle():
    lang = _get_language("rattle")
    assert lang is not None, "rattle grammar not loaded by _init_languages"
    parser = Parser(lang)
    src = FIXTURE.read_bytes()
    tree = parser.parse(src)
    assert not tree.root_node.has_error
    fns = [n for n in tree.root_node.children if n.type == "function_item"]
    assert len(fns) == 2
    for fn in fns:
        text = src[fn.start_byte:fn.end_byte].decode("utf-8")
        assert text.rstrip().endswith("}")
    assert b"requires" in src[fns[0].start_byte:fns[0].end_byte]


def test_rattle_queries_compile():
    lang = _get_language("rattle")
    assert lang is not None
    queries = {
        "symbols": _SYMBOL_QUERIES["rattle"],
        "unused_import": _IMPORT_QUERIES["rattle"],
        "fallback_fn": _FALLBACK_QUERIES["rattle"],
        "search_by_error": _ERROR_QUERIES["rattle"],
        "fn_complexity": _FUNCTION_QUERIES["rattle"],
        "import_graph": _import_graph._IMPORT_QUERIES["rattle"],
    }
    for preset, per_lang in _CODE_SEARCH_PRESETS.items():
        if "rattle" in per_lang:
            queries[f"preset:{preset}"] = per_lang["rattle"]
    assert len(queries) >= 10
    for name, src in queries.items():
        try:
            Query(lang, src)
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"rattle query {name!r} does not compile: {exc}")


def test_rattle_aliases_and_scan_exts():
    assert _ERROR_LANG_ALIASES["rt"] == "rattle"
    assert ".rt" in _IMPACT_SCAN_EXTS
