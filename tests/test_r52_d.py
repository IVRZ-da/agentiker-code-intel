"""Regressionstests Bughunt-Runde 52, Welle W2c.

- R52-10: f-String-Ausdruecke in ``_module_only_reference`` (Scanner statt Regex)
- R52-11: Batch-Snapshot-Zweig zaehlt alle geaenderten Dateien, Meldung trennt
  pre_existing und restore_error
- R52-17: Verzeichnis-Refactor ohne ast-grep meldet ``error`` statt ``partial``
- R52-18: Einzeldatei-Dry-Run previewt nur die Zieldatei
- R52-20: ``new_is_template`` nur bei echten ast-grep-Metavariablen
- R52-26: falscher Typ fuer ``rules`` bekommt eine Typmeldung

Bericht: ``references/bughunt-runde52.md`` (R52-10, 11, 17, 18, 20, 26).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return out if isinstance(out, dict) else json.loads(out)


def _need_ast_grep() -> None:
    from code_intel.tools import batch

    if batch._find_ast_grep() is None:
        pytest.skip("ast-grep CLI nicht installiert")


# ── R52-10: f-String-Scanner ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "context,name,expected",
    [
        # echte Referenzen bleiben Referenzen (False)
        ('msg = f"{alpha}"', "alpha", False),
        ('msg = f"{alpha()}"', "alpha", False),
        ('msg = f"{alpha:{w}}"', "alpha", False),
        ('msg = f"{alpha:>{w}}"', "alpha", False),
        ('msg = f"{alpha:>{w}}"', "w", False),
        ('msg = f"{alpha.foo}"', "alpha", False),
        ('msg = f"{x if y else {1: 2}}"', "x", False),
        ('msg = rf"{alpha}"', "alpha", False),
        ('msg = F"{alpha}"', "alpha", False),
        ('msg = RF"{alpha}"', "alpha", False),
        ('msg = f"{d["alpha"]}"', "d", False),
        (r'msg = f"{d[\"alpha\"]}"', "d", False),
        ("msg = f\"{d['{']}\"", "d", False),
        ('msg = f"{alpha=}"', "alpha", False),
        ('msg = f"{alpha!r}"', "alpha", False),
        ('msg = f"""{\n    alpha\n}"""', "alpha", False),
        # String-Inhalte sind keine Referenzen (True)
        ('msg = f"{d["alpha"]}"', "alpha", True),
        (r'msg = f"{d[\"alpha\"]}"', "alpha", True),
        ('msg = f"{beta} {alpha}"', "beta", False),
        ('msg = f"{beta} {alpha}"', "gamma", True),
        ('LABEL = "alpha"', "alpha", True),
        (r'LABEL = "\"alpha\""', "alpha", True),
    ],
)
def test_r52_10_fstring_scanner(context, name, expected):
    from code_intel.lsp.tools_handler import _module_only_reference

    assert _module_only_reference(context, name) is expected, context


# ── R52-11: Snapshot-Zweig zaehlt alle geaenderten Dateien ──────────────────


def test_r52_11_snapshot_branch_counts_all_changed_files(tmp_path: Path):
    _need_ast_grep()
    from code_intel.tools.batch import code_batch_refactor_tool

    good = tmp_path / "good.py"
    good.write_text("def f():\n    old_call(1)\n", encoding="utf-8")
    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\nold_call(2)\n", encoding="utf-8")

    data = _json(code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="old_call($A)",
        rewrite="new_call($A)",
        file_glob="*.py",
        dry_run=False,
    ))
    assert data["status"] == "partial", data
    assert data["files_changed"] == 2, data
    assert data["files_pre_existing"] == 1, data
    assert data["files_restored"] == 0, data
    assert "pre_existing" in data["error"]
    assert "new_call(1)" in good.read_text(encoding="utf-8")


def test_r52_11_snapshot_message_separates_restore_error(
    tmp_path: Path, monkeypatch
):
    _need_ast_grep()
    from code_intel.tools.batch import code_batch_refactor_tool

    good = tmp_path / "good.py"
    good.write_text("def f():\n    old_call(1)\n", encoding="utf-8")
    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\nold_call(2)\n", encoding="utf-8")

    real_write_bytes = Path.write_bytes

    def failing_write(self, data):
        if self.name == "good.py":
            raise OSError("restore refused")
        return real_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", failing_write)
    data = _json(code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="old_call($A)",
        rewrite="new_call($A",
        file_glob="*.py",
        dry_run=False,
    ))
    assert data["status"] == "partial", data
    assert data["files_pre_existing"] == 1, data
    assert data["files_changed"] == 2, data
    assert "restore_error" in data["error"], data["error"]


# ── R52-17: Verzeichnis-Refactor ohne ast-grep -> error ─────────────────────


def test_r52_17_directory_refactor_switch_is_error(tmp_path: Path, monkeypatch):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text("def f():\n    return 1\n", encoding="utf-8")
    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")

    data = _json(code_refactor_tool(
        path=str(tmp_path),
        pattern="return $A",
        rewrite="return $A + 1",
        dry_run=False,
    ))
    assert data["status"] == "error", data
    assert "CODE_INTEL_NO_AST_GREP" in data["error"]
    assert data["files_changed"] == 0, data
    for name in ("a.py", "b.py"):
        assert (tmp_path / name).read_text(encoding="utf-8").endswith("return 1\n")


def test_r52_17_directory_refactor_missing_dep_is_error(tmp_path: Path, monkeypatch):
    import sys

    from code_intel.tools.refactor_extractor import code_refactor_tool

    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    monkeypatch.delenv("CODE_INTEL_NO_AST_GREP", raising=False)
    monkeypatch.setitem(sys.modules, "ast_grep_py", None)

    data = _json(code_refactor_tool(
        path=str(tmp_path),
        pattern="return $A",
        rewrite="return $A + 1",
        dry_run=True,
    ))
    assert data["status"] == "error", data
    assert "ast-grep-py not installed" in data["error"]


# ── R52-18: Einzeldatei-Dry-Run previewt nur die Zieldatei ─────────────────


def test_r52_18_single_file_dry_run_preview_scope(tmp_path: Path, monkeypatch):
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "target.py"
    target.write_text("def old():\n    return 1\n", encoding="utf-8")
    other = tmp_path / "other.py"
    other.write_text("def other():\n    return 9\n", encoding="utf-8")
    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")

    data = _json(code_batch_refactor_tool(
        path=str(target),
        pattern=r"return (\d+)",
        rewrite=r"return 2",
        file_glob="*.py",
        dry_run=True,
    ))
    preview = data.get("preview") or []
    assert [Path(p["path"]).name for p in preview] == ["target.py"], data
    assert data["files_scanned"] == 1, data
    assert data["would_write"] is True, data
    # nichts geschrieben
    assert other.read_text(encoding="utf-8").endswith("return 9\n")


# ── R52-20: new_is_template nur bei echten Metavariablen ────────────────────


@pytest.mark.parametrize(
    "rewrite",
    ["return 1  # $", "return 1  # $$"],
)
def test_r52_20_literal_dollar_is_not_template(tmp_path: Path, rewrite: str):
    _need_ast_grep()
    from code_intel.tools.batch import code_batch_refactor_tool

    (tmp_path / "one.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    data = _json(code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="return 1",
        rewrite=rewrite,
        file_glob="*.py",
        dry_run=True,
    ))
    assert data["used_ast_grep"] is True, data
    change = (data.get("changes") or [])[0]
    assert change["new"] == rewrite, change
    assert not change.get("new_is_template"), change


def test_r52_20_real_metavar_is_still_template(tmp_path: Path):
    _need_ast_grep()
    from code_intel.tools.batch import code_batch_refactor_tool

    (tmp_path / "one.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    data = _json(code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="return $A",
        rewrite="return $A + 1",
        file_glob="*.py",
        dry_run=True,
    ))
    change = (data.get("changes") or [])[0]
    assert change["new"] == "return $A + 1", change
    assert change.get("new_is_template") is True, change


# ── R52-26: falscher rules-Typ ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad_rules",
    [123, {"pattern": "x", "rewrite": "y"}, True],
)
def test_r52_26_handler_rejects_wrong_rules_type(tmp_path: Path, bad_rules):
    from code_intel.tools.migration import _handle_code_migration

    data = _json(_handle_code_migration({
        "path": str(tmp_path),
        "rules": bad_rules,
    }))
    assert data["status"] == "error", data
    assert "Either 'rules' or 'rules_file' is required" not in data["error"]
    assert "must be a JSON array or list" in data["error"], data


def test_r52_26_tool_rejects_wrong_rules_type(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    data = _json(code_migration_tool(
        path=str(tmp_path),
        rules=123,
        dry_run=True,
    ))
    assert data["status"] == "error", data
    assert "Either 'rules' or 'rules_file' is required" not in data["error"]
    assert "must be a JSON array or list" in data["error"], data


def test_r52_26_tool_rejects_non_object_rule(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    data = _json(code_migration_tool(
        path=str(tmp_path),
        rules=[123],
        dry_run=True,
    ))
    assert data["status"] == "error", data
    assert "rule" in data["error"].lower()
    assert "object" in data["error"].lower() or "mapping" in data["error"].lower()
