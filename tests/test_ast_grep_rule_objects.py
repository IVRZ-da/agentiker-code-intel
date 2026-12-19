"""Regelobjekte in code_edit op=refactor (kind/has/inside/regex/all/any/not)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _as_json(out: str) -> dict:
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        pytest.fail(f"kein JSON: {out[:300]}")


def test_normalize_rule_and_pattern_text() -> None:
    from code_intel.tools.pattern import normalize_ast_grep_rule, rule_pattern_text

    rule, err = normalize_ast_grep_rule('{"kind": "function_item"}')
    assert err is None and rule == {"kind": "function_item"}
    assert normalize_ast_grep_rule({})[1]
    assert normalize_ast_grep_rule([])[1]
    assert "unbekannte Schluessel" in normalize_ast_grep_rule({"bogus": 1})[1]
    assert "kein gueltiges JSON" in normalize_ast_grep_rule("{")[1]

    nested = {
        "all": [
            {"pattern": "let $V = $E;"},
            {"not": {"pattern": "let mut $V = $E;"}},
        ],
        "kind": "let_declaration",
    }
    text = rule_pattern_text(nested)
    assert "let $V = $E;" in text and "let mut $V = $E;" in text


def test_schema_and_handler_expose_rule() -> None:
    from code_intel.tools.refactor_extractor import CODE_REFACTOR_SCHEMA

    params = CODE_REFACTOR_SCHEMA["parameters"]
    assert "rule" in params["properties"]
    assert params["required"] == ["path", "rewrite"]


def test_either_pattern_or_rule_required(tmp_path) -> None:
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.refactor_extractor import code_refactor_tool

    src = tmp_path / "x.rs"
    src.write_text("fn a() {}\n", encoding="utf-8")
    missing = _as_json(code_refactor_tool(path=str(src), rewrite="fn b() {}", dry_run=True))
    assert missing.get("status") == "error"
    assert "pattern oder rule" in json.dumps(missing, ensure_ascii=False)

    both = _as_json(
        code_refactor_tool(
            path=str(src),
            pattern="fn a() {}",
            rule={"kind": "function_item"},
            rewrite="fn b() {}",
            dry_run=True,
        )
    )
    assert both.get("status") == "error"
    assert "nicht beides" in json.dumps(both, ensure_ascii=False)


def test_rule_kind_with_has_matches_and_rewrites(tmp_path) -> None:
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.refactor_extractor import code_refactor_tool

    src = tmp_path / "x.rs"
    src.write_text(
        "fn alpha() { let x = 1; }\nfn beta() {}\n",
        encoding="utf-8",
    )
    rule = {
        "all": [
            {"kind": "function_item"},
            {"has": {"kind": "let_declaration", "stopBy": "end"}},
        ]
    }
    out = _as_json(
        code_refactor_tool(
            path=str(src),
            rule=rule,
            rewrite="fn alpha() { /* rewritten */ }",
            dry_run=True,
        )
    )
    assert out.get("status") == "ok", out
    assert out.get("match_count") == 1, out
    assert out.get("rule") == rule
    assert out["changes"][0]["original"].startswith("fn alpha()")


def test_rule_inside_captures_metavariables(tmp_path) -> None:
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.refactor_extractor import code_refactor_tool

    src = tmp_path / "x.rs"
    src.write_text("fn alpha() {\n    let old = value;\n}\n", encoding="utf-8")
    rule = {
        "all": [
            {"pattern": "let $V = $E;"},
            {"inside": {"kind": "function_item", "stopBy": "end"}},
        ]
    }
    out = _as_json(
        code_refactor_tool(
            path=str(src),
            rule=rule,
            rewrite="let mut $V = $E;",
            dry_run=True,
        )
    )
    assert out.get("status") == "ok", out
    assert out.get("match_count") == 1, out
    variables = out["changes"][0]["variables"]
    assert variables.get("V") == "old"
    assert out["changes"][0]["replacement"] == "let mut old = value;"


def test_rule_directory_mode(tmp_path) -> None:
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.refactor_extractor import code_refactor_tool

    (tmp_path / "a.rs").write_text("fn a() {}\n", encoding="utf-8")
    (tmp_path / "b.rs").write_text("fn b() {}\n", encoding="utf-8")
    out = _as_json(
        code_refactor_tool(
            path=str(tmp_path),
            rule={"kind": "function_item"},
            rewrite="fn replaced() {}",
            dry_run=True,
        )
    )
    assert out.get("status") == "ok", out
    assert out.get("files_changed") == 2
    assert out.get("match_count") == 2
    assert out.get("rule") == {"kind": "function_item"}
