"""R56-06: batch_refactor Text-Fallback — Dry-Run normalisiert CRLF/CR wie Apply.

``_fallback_apply`` matcht einheitliche CRLF/CR-only-Dateien gegen die LF-Form
(R48-A-06/R54-01); ``_fallback_scan`` tat das nicht und meldete im Dry-Run
0 Treffer, waehrend der Apply dieselben Dateien schrieb.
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


@pytest.mark.parametrize("nl", ["\n", "\r\n", "\r"], ids=["lf", "crlf", "cr"])
def test_dry_and_apply_agree_on_line_endings(dispatch, tmp_path, nl):
    d = tmp_path / "proj"
    d.mkdir()
    target = d / "mod.py"
    target.write_bytes(f"def f():{nl}    return old(){nl}".encode())
    before = target.read_bytes()

    dry = _run(dispatch, d, True)
    assert dry["status"] == "ok", dry
    assert dry["total_matches"] == 1, dry
    assert dry["files_changed"] == 1, dry
    assert target.read_bytes() == before, "dry_run darf nicht schreiben"

    applied = _run(dispatch, d, False)
    assert applied["status"] == "ok", applied
    assert applied["total_matches"] == dry["total_matches"], applied
    assert applied["files_changed"] == dry["files_changed"], applied

    raw = target.read_bytes()
    assert b"new()" in raw
    if nl == "\r\n":
        assert raw.count(b"\r\n") == 2 and raw.count(b"\n") == 2
    elif nl == "\r":
        assert raw.count(b"\r") == 2 and b"\n" not in raw


def test_mixed_endings_dry_matches_apply(dispatch, tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    target = d / "mod.py"
    target.write_bytes(b"def f():\r\n    return old()\n")

    dry = _run(dispatch, d, True)
    applied = _run(dispatch, d, False)
    assert dry["status"] == "ok" and applied["status"] == "ok", (dry, applied)
    assert dry["total_matches"] == applied["total_matches"], (dry, applied)
    assert dry["files_changed"] == applied["files_changed"], (dry, applied)
    raw = target.read_bytes()
    assert b"\r\n" in raw and raw.count(b"\n") == 2, raw  # Enden bleiben gemischt
