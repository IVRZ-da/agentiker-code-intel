"""End-to-End: code_refactor/migration/batch mit echtem Rattle-Pack (0.1.7, µ-Expando)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

DEFAULT_PACK = Path("/home/jo/dev/plugins/rattle-ast-grep")


def _pack_dir() -> Path:
    pack = Path(os.environ.get("RATTLE_AST_GREP_PACK_DIR", str(DEFAULT_PACK)))
    assert (pack / "manifest.json").is_file(), f"Rattle-Pack fehlt: {pack}"
    assert (pack / "rattle.so").is_file(), f"rattle.so fehlt: {pack}"
    assert (pack / "sgconfig.yml").is_file(), f"sgconfig.yml fehlt: {pack}"
    return pack


@pytest.fixture(autouse=True)
def _real_pack(monkeypatch):
    pack = _pack_dir()
    monkeypatch.delenv("CODE_INTEL_NO_AST_GREP", raising=False)
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(pack))
    from code_intel.tools import ast_grep_dynamic as agd

    agd._reset_state_for_tests()
    yield pack
    agd._reset_state_for_tests()


def test_code_refactor_with_real_rattle_pack(tmp_path) -> None:
    from code_intel.tools.refactor_extractor import code_refactor_tool

    src = tmp_path / "sample.rt"
    src.write_text("fn greet() {}\n", encoding="utf-8")
    out = code_refactor_tool(
        path=str(src),
        pattern="fn $N() {}",
        rewrite="fn renamed_$N() {}",
        dry_run=True,
    )
    assert "renamed_greet" in out, out[:600]
    assert "match_count" in out
    assert src.read_text(encoding="utf-8") == "fn greet() {}\n"


def test_code_batch_refactor_with_real_rattle_pack(tmp_path) -> None:
    from code_intel.tools.batch import code_batch_refactor_tool

    src = tmp_path / "sample.rt"
    src.write_text("fn greet() {}\nfn other(x: u8) -> u8 { x }\n", encoding="utf-8")
    out = code_batch_refactor_tool(
        path=str(src),
        pattern="fn $N() {}",
        rewrite="fn renamed_$N() {}",
        language="rattle",
        dry_run=True,
    )
    assert '"used_ast_grep": true' in out, out[:800]
    assert '"files_changed": 1' in out, out[:800]
    assert '"total_matches": 1' in out, out[:800]
    assert '"new_is_template": true' in out, out[:800]
    assert src.read_text(encoding="utf-8").startswith("fn greet() {}")


def test_code_migration_with_real_rattle_pack(tmp_path) -> None:
    from code_intel.tools.migration import code_migration_tool

    src = tmp_path / "sample.rt"
    src.write_text("fn greet() {}\n", encoding="utf-8")
    out = code_migration_tool(
        path=str(tmp_path),
        rules=[
            {
                "name": "rename-greet",
                "pattern": "fn $N() {}",
                "rewrite": "fn renamed_$N() {}",
                "language": "rattle",
            }
        ],
        dry_run=True,
    )
    assert "total_matches" in out
    assert "1" in out
    assert src.read_text(encoding="utf-8") == "fn greet() {}\n"
