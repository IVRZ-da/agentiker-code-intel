"""t6: Kompaktmodus bei grossen symbols/overview-Ergebnissen.

Vorher kuerzte cap_output die Symbolliste per Ratio auf ~24 Eintraege, egal was
max_results sagte (284/582 symbols-Antworten partial). Jetzt: max_results wird
respektiert, bei Truncation kompakte Name:Zeile-Liste (~3,7k Zeichen) mit
Rest-Hinweis auf pattern/kind; overview laesst Variablen weg und nennt depth.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")

from code_intel._fmt import reset_output_mode, set_output_mode  # noqa: E402
from code_intel._limits import (  # noqa: E402
    COMPACT_BUDGET_CHARS,
    compact_overview_entries,
    compact_symbols_payload,
)
from code_intel.tools.overview import code_overview_tool  # noqa: E402
from code_intel.tools.symbols import code_symbols_tool  # noqa: E402


def _big_py(tmp_path: Path, n: int = 180, vars_n: int = 60) -> Path:
    lines = []
    for i in range(vars_n):
        lines.append(f"SETTING_NUMBER_{i:03d} = {i}")
    for i in range(n):
        lines.append(f"def fn_{i:03d}(value):")
        lines.append(f"    return value + {i}")
        lines.append("")
    p = tmp_path / "big.py"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


@pytest.fixture()
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def test_symbols_respects_max_results_without_ratio_cap(tmp_path):
    target = _big_py(tmp_path)
    data = json.loads(code_symbols_tool(str(target), max_results=90, _raw=True))
    assert data.get("compact") is True
    assert data["symbol_count"] == 90, "max_results=90 muss 90 liefern (vorher 24)"
    assert len(data["symbols"]) == 90
    assert all(isinstance(s, dict) and "name" in s and "line" in s for s in data["symbols"])
    assert all("signature" not in s for s in data["symbols"])
    assert all(set(s) <= {"name", "line", "kind", "end_line"} for s in data["symbols"])


def test_symbols_compact_budget_and_hint(tmp_path):
    target = _big_py(tmp_path, n=400)
    data = json.loads(code_symbols_tool(str(target), max_results=0, _raw=True))
    assert data.get("compact") is True
    assert len(data["symbols"]) < 400
    assert data["status"] == "ok"
    hint = data.get("hint", "")
    assert "pattern=" in hint and "kind=" in hint
    assert "narrow with path" not in hint
    assert data["truncated"]["dropped"] > 0


def test_compact_symbols_payload_respects_budget():
    symbols = [{"name": f"very_long_symbol_name_{i:03d}", "line": i} for i in range(500)]
    out = compact_symbols_payload({"path": "x.py", "language": "python", "total_lines": 999}, symbols)
    assert out["compact"] is True
    assert out["symbol_count"] < 500
    assert out["truncated"]["reason"] == "compact_budget"
    assert "pattern=<substr> oder kind=" in out["hint"]


def test_dispatch_symbols_no_longer_capped_to_24(tmp_path, dispatch):
    target = _big_py(tmp_path)
    out = json.loads(dispatch["code_search"]({
        "op": "symbols", "path": str(target), "max_results": 90, "format": "json",
    }))
    assert out.get("compact") is True
    assert len(out["symbols"]) == 90


def test_overview_text_compact_omits_variables_and_mentions_depth(tmp_path):
    target = _big_py(tmp_path)
    out = code_overview_tool(str(target))
    assert "kompakt" in out
    assert "depth=" in out
    assert "Variablen nicht einzeln" in out
    assert "SETTING_NUMBER_000" not in out


def test_overview_json_compact(tmp_path):
    target = _big_py(tmp_path)
    token = set_output_mode("json")
    try:
        data = json.loads(code_overview_tool(str(target)))
    finally:
        reset_output_mode(token)
    assert data.get("compact") is True
    assert data["omitted_variables"] > 0
    assert "depth=" in data.get("hint", "")
    joined = "\n".join(data["symbols"])
    assert len(joined) <= COMPACT_BUDGET_CHARS + 100
    assert "SETTING_NUMBER_" not in joined


def test_compact_overview_entries_filters_variables_and_depth():
    symbols = [
        {"name": "VAR", "kind": "variable", "line": 1, "children": []},
        {"name": "Cls", "kind": "class", "line": 2, "children": [
            {"name": "field", "kind": "variable", "line": 3},
            {"name": "meth", "kind": "method", "line": 4},
        ]},
    ]
    entries, rest, omitted = compact_overview_entries(symbols, depth=1)
    assert rest == 0
    assert omitted == 2
    assert entries == ["class Cls:2", "  method meth:4"]
    entries0, _, _ = compact_overview_entries(symbols, depth=0)
    assert entries0 == ["class Cls:2"]


def test_narrow_hint_names_pattern_and_kind_not_path():
    from code_intel.namespaces import _narrow_fields, _narrow_hint

    tool = {"schema": {"parameters": {
        "properties": {"path": {}, "pattern": {}, "kind": {}, "language": {}},
        "required": ["path"],
    }}}
    assert _narrow_hint("code_search", "symbols", tool) == "pattern=<substr> oder kind=<kind>"
    assert _narrow_hint("code_search", "overview", tool) == "depth=0|1|2 oder language="
    fields = _narrow_fields(tool)
    assert "path=" not in fields
    assert "pattern=" in fields


# ── Review t6 Runde 1 ───────────────────────────────────────────────────────


def test_overview_directory_compact_is_not_an_error(tmp_path):
    _big_py(tmp_path)
    (tmp_path / "small.py").write_text("def tiny():\n    return 1\n", encoding="utf-8")
    token = set_output_mode("json")
    try:
        data = json.loads(code_overview_tool(str(tmp_path)))
    finally:
        reset_output_mode(token)
    assert data["failed_count"] == 0, data.get("errors")
    assert data["status"] == "ok"
    assert any(f.get("compact") for f in data["files"])
    assert "errors" not in data


def _huge_py(tmp_path: Path, n: int = 400) -> Path:
    lines = []
    for i in range(n):
        lines.append(f"def sehr_langer_funktionsname_mit_praefix_{i:04d}(wert):")
        lines.append("    return wert")
        lines.append("")
    p = tmp_path / "huge.py"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def test_overview_json_rest_truncated_with_depth_hint(tmp_path):
    target = _huge_py(tmp_path)
    token = set_output_mode("json")
    try:
        data = json.loads(code_overview_tool(str(target)))
    finally:
        reset_output_mode(token)
    assert data.get("compact") is True
    assert data["truncated"]["dropped"] > 0
    assert "depth=" in data["truncated"]["hint"]
    assert data["status"] == "partial"


def test_overview_text_rest_truncated_with_depth_hint(tmp_path):
    target = _huge_py(tmp_path)
    out = code_overview_tool(str(target))
    assert "kompakt" in out
    assert "weitere" in out and "depth=" in out


def test_compact_symbols_reason_max_results_vs_budget():
    symbols = [{"name": f"f{i}", "line": i} for i in range(100)]
    out = compact_symbols_payload(
        {"path": "x.py", "language": "python", "total_lines": 999}, symbols, total=460,
    )
    assert out["symbol_count"] == 100
    assert out["truncated"]["reason"] == "max_results"
    assert out["truncated"]["missing_by_max_results"] == 360
    assert out["truncated"]["missing_by_budget"] == 0
    assert "max_results" in out["hint"] and "pattern=" in out["hint"]


def test_compact_symbols_prefix_without_holes():
    symbols = (
        [{"name": "a" * 40, "line": i} for i in range(100)]
        + [{"name": "b", "line": 999}]
    )
    out = compact_symbols_payload({"path": "x.py"}, symbols)
    names = [s["name"] for s in out["symbols"]]
    assert names == ["a" * 40] * len(names), "kurzer Eintrag nach Budget darf nicht durchrutschen"


# ── Review t6 Runde 2 ───────────────────────────────────────────────────────


def _bad_big_py(tmp_path: Path) -> Path:
    lines = []
    for i in range(180):
        lines.append(f"def gut_{i:03d}(wert):")
        lines.append("    return wert")
    lines.append("def kaputt(:")
    p = tmp_path / "bad_big.py"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def test_symbols_compact_keeps_syntax_errors_warning(tmp_path):
    target = _bad_big_py(tmp_path)
    data = json.loads(code_symbols_tool(str(target), max_results=90, _raw=True))
    assert data.get("compact") is True
    assert data.get("syntax_errors") is True, "Warnung darf im Kompaktmodus nicht fehlen"
    hint = data.get("hint", "")
    assert "syntax errors" in hint
    assert "partial or invented" in hint


def test_overview_compact_keeps_syntax_errors_warning(tmp_path):
    target = _bad_big_py(tmp_path)
    token = set_output_mode("json")
    try:
        data = json.loads(code_overview_tool(str(target)))
    finally:
        reset_output_mode(token)
    assert data.get("compact") is True
    assert data.get("syntax_errors") is True
    hint = data.get("hint", "")
    assert "depth=" in hint
    assert "syntax errors" in hint


def test_tests_find_symbol_name_works_with_compact_output(tmp_path):
    lines = []
    for i in range(60):
        lines.append(f"def fn_{i:02d}(value):")
        lines.append("    y = value + 1")
        lines.append("    return y")
        lines.append("")
    target = tmp_path / "many.py"
    target.write_text("\n".join(lines), encoding="utf-8")
    from code_intel.tools.symbol_tests import _tests_find_symbol_name

    # Zeile 122 liegt im Rumpf von fn_30 (def-Zeile 121)
    assert _tests_find_symbol_name(str(target), 122, "python") == "fn_30"


def test_compact_entries_keep_end_line_for_callables():
    from code_intel._limits import compact_symbols_payload as csp

    syms = [{"name": "f", "line": 1, "end_line": 5, "kind": "function"}]
    out = csp({"path": "x.py"}, syms)
    assert out["symbols"][0]["end_line"] == 5


def test_compact_symbols_hint_names_both_causes():
    symbols = [{"name": "a" * 40, "line": i} for i in range(100)]
    out = compact_symbols_payload({"path": "x.py"}, symbols, total=460)
    tr = out["truncated"]
    assert tr["missing_by_budget"] > 0 and tr["missing_by_max_results"] > 0
    assert tr["reason"] == "compact_budget"
    assert "pattern=" in out["hint"] and "max_results" in out["hint"]
