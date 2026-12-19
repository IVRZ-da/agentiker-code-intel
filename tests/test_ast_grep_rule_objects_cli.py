"""Regelobjekte in den CLI-/Migrationspfaden (batch_refactor, migration)."""

from __future__ import annotations

import json

import pytest

RULE = {
    "all": [
        {"pattern": "let $V = $E;"},
        {"inside": {"kind": "function_item", "stopBy": "end"}},
    ]
}


def _json(out: str) -> dict:
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        pytest.fail(f"kein JSON: {out[:300]}")


def test_batch_schema_has_rule() -> None:
    from code_intel.tools.batch import CODE_BATCH_REFACTOR_SCHEMA

    params = CODE_BATCH_REFACTOR_SCHEMA["parameters"]
    assert "rule" in params["properties"]
    assert params["required"] == ["path", "rewrite"]


def test_batch_rule_dry_run_and_apply(tmp_path) -> None:
    from code_intel.tools.batch import code_batch_refactor_tool

    alpha = tmp_path / "a.rs"
    beta = tmp_path / "b.rs"
    alpha.write_text("fn alpha() {\n    let old = value;\n}\n", encoding="utf-8")
    beta.write_text("fn beta() {}\n", encoding="utf-8")

    dry = _json(
        code_batch_refactor_tool(
            path=str(tmp_path),
            rule=RULE,
            rewrite="let mut $V = $E;",
            file_glob="*.rs",
            language="rust",
            dry_run=True,
        )
    )
    assert dry.get("used_ast_grep") is True, dry
    assert "let old = value;" in json.dumps(dry, ensure_ascii=False), dry
    assert alpha.read_text(encoding="utf-8") == "fn alpha() {\n    let old = value;\n}\n"

    applied = _json(
        code_batch_refactor_tool(
            path=str(tmp_path),
            rule=RULE,
            rewrite="let mut $V = $E;",
            file_glob="*.rs",
            language="rust",
            dry_run=False,
        )
    )
    assert applied.get("used_ast_grep") is True, applied
    assert applied.get("status") in ("ok", "partial"), applied
    assert alpha.read_text(encoding="utf-8") == "fn alpha() {\n    let mut old = value;\n}\n"
    assert beta.read_text(encoding="utf-8") == "fn beta() {}\n"


def test_batch_rule_rejects_pattern_and_rule(tmp_path) -> None:
    from code_intel.tools.batch import code_batch_refactor_tool

    src = tmp_path / "a.rs"
    src.write_text("fn a() {}\n", encoding="utf-8")
    both = code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="fn $N() {}",
        rule={"kind": "function_item"},
        rewrite="fn b() {}",
        language="rust",
        dry_run=True,
    )
    assert "nicht beides" in both
    missing = code_batch_refactor_tool(
        path=str(tmp_path), rewrite="fn b() {}", language="rust", dry_run=True
    )
    assert "pattern oder rule" in missing


def test_migration_rule_dry_run_and_apply(tmp_path) -> None:
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.migration import code_migration_tool

    src = tmp_path / "a.rs"
    src.write_text("fn alpha() {\n    let old = value;\n}\n", encoding="utf-8")
    rules = [
        {
            "name": "mut-let",
            "rule": RULE,
            "rewrite": "let mut $V = $E;",
            "language": "rust",
        }
    ]
    dry = _json(
        code_migration_tool(path=str(tmp_path), rules=rules, dry_run=True)
    )
    assert dry.get("total_matches") == 1, dry
    assert src.read_text(encoding="utf-8") == "fn alpha() {\n    let old = value;\n}\n"

    applied = _json(
        code_migration_tool(path=str(tmp_path), rules=rules, dry_run=False)
    )
    assert applied.get("total_matches") == 1, applied
    assert applied.get("total_files_changed") == 1, applied
    assert src.read_text(encoding="utf-8") == "fn alpha() {\n    let mut old = value;\n}\n"


def test_migration_rejects_pattern_and_rule_and_bad_rule(tmp_path) -> None:
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.migration import code_migration_tool

    src = tmp_path / "a.rs"
    src.write_text("fn a() {}\n", encoding="utf-8")
    both = _json(
        code_migration_tool(
            path=str(tmp_path),
            rules=[
                {
                    "name": "both",
                    "pattern": "fn $N() {}",
                    "rule": {"kind": "function_item"},
                    "rewrite": "fn b() {}",
                    "language": "rust",
                }
            ],
            dry_run=True,
        )
    )
    assert any("schliessen sich aus" in e for e in both.get("error_messages", [])), both

    bad = _json(
        code_migration_tool(
            path=str(tmp_path),
            rules=[
                {
                    "name": "bad",
                    "rule": {"bogus": 1},
                    "rewrite": "fn b() {}",
                    "language": "rust",
                }
            ],
            dry_run=True,
        )
    )
    assert any("unbekannte Schluessel" in e for e in bad.get("error_messages", [])), bad
