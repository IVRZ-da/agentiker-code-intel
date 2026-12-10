"""R10-C8/C9: Diff-Beleg und Zeilenenden.

* ``refactor`` zeigte bei einzeiligen Treffern den Originaltext doppelt
  (``"original": "return 1    return 1"``) — der Match wurde zweimal angehaengt.
* ``replace_body`` fuegte ``new_body`` roh als UTF-8 ein: in einer CRLF-Datei
  entstanden LF-only-Zeilen mitten im Block.
"""

from __future__ import annotations

import json

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestRefactorDiffOriginal:
    def test_single_line_match_is_not_duplicated(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def f():\n    return 1\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "refactor", "path": str(path),
            "pattern": "return 1", "rewrite": "return 7",
            "dry_run": True,
        }))

        assert out["status"] == "ok", out
        changes = out.get("changes") or []
        assert changes, out
        original = changes[0]["original"]
        assert original.count("return 1") == 1, original

    def test_multi_line_match_keeps_the_whole_block(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def f():\n    a = 1\n    b = 2\n    return a\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "refactor", "path": str(path),
            "pattern": "a = 1\n    b = 2", "rewrite": "a = 9\n    b = 9",
            "dry_run": True,
        }))

        # R41-A9: ast-grep lehnt ein Muster mit mehreren AST-Knoten ab; vorher
        # kam das als dict mit "error" durch fmt_ok, also als status ok.
        if out.get("status") == "ok":
            assert out.get("changes"), "ok ohne changes"
            original = out["changes"][0]["original"]
            assert "a = 1" in original and "b = 2" in original, original
        else:
            assert out.get("status") == "error", out
            assert "Multiple AST nodes" in json.dumps(out), out


class TestReplaceBodyLineEndings:
    def test_crlf_file_stays_crlf(self, dispatch, tmp_path):
        path = tmp_path / "win.py"
        path.write_bytes(
            b"def foo():\r\n    return 1\r\n\r\n\r\ndef bar():\r\n    return 2\r\n"
        )

        out = json.loads(dispatch["code_edit"]({
            "op": "replace_body", "path": str(path), "symbol": "foo",
            "new_body": "def foo():\n    return 99\n", "dry_run": False,
        }))

        assert out["status"] == "ok", out
        raw = path.read_bytes()
        assert raw.count(b"\r\n") == raw.count(b"\n"), "LF-only Zeilen in CRLF-Datei"
        assert b"return 99" in raw

    def test_lf_file_stays_lf(self, dispatch, tmp_path):
        path = tmp_path / "unix.py"
        path.write_bytes(b"def foo():\n    return 1\n\n\ndef bar():\n    return 2\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "replace_body", "path": str(path), "symbol": "foo",
            "new_body": "def foo():\n    return 99\n", "dry_run": False,
        }))

        assert out["status"] == "ok", out
        assert b"\r\n" not in path.read_bytes()
