"""R57-04: batch_refactor Dry-Run prueft denselben Pfad-Guard wie der Apply.

Eine Symlink-Datei im Baum, die nach ausserhalb zeigt, meldete der Dry-Run
(Text-Fallback) als ``would_write: true``; der Apply verweigerte sie mit einem
Guard-Fehler. Jetzt blockiert der Dry-Run sie ebenfalls (``blocked_files``).
"""

from __future__ import annotations

import json

import pytest

PATTERN = r"old\(\)$"
REWRITE = "new()"


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture(autouse=True)
def _text_fallback(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")


def _run(dispatch, directory, dry):
    out = dispatch["code_edit"]({
        "op": "batch_refactor", "path": str(directory), "pattern": PATTERN,
        "rewrite": REWRITE, "file_glob": "*.py", "dry_run": dry,
    })
    return json.loads(out)


def test_dry_run_blockt_symlink_nach_aussen_wie_apply(dispatch, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("def f():\n    return old()\n", encoding="utf-8")
    link = root / "link.py"
    link.symlink_to(outside)
    before = outside.read_bytes()

    dry = _run(dispatch, root, True)
    assert dry["status"] == "partial", dry
    assert dry.get("would_write") is False, dry
    blocked = dry.get("blocked_files") or []
    assert str(link) in {item["path"] for item in blocked}, blocked
    assert all(item.get("would_write", False) is False for item in blocked)

    applied = _run(dispatch, root, False)
    assert applied["status"] == "partial", applied
    assert applied.get("write_error_count", 0) >= 1, applied
    assert applied.get("files_actually_changed", 0) == 0, applied
    assert outside.read_bytes() == before
    assert link.is_symlink(), "Symlink-Ziel darf nicht ersetzt werden"


def test_dry_run_normale_datei_bleibt_would_write(dispatch, tmp_path):
    root = tmp_path / "proj2"
    root.mkdir()
    target = root / "mod.py"
    target.write_text("def f():\n    return old()\n", encoding="utf-8")
    before = target.read_bytes()

    dry = _run(dispatch, root, True)
    assert dry["status"] == "ok", dry
    assert dry["would_write"] is True, dry
    assert not dry.get("blocked_files"), dry
    assert target.read_bytes() == before
