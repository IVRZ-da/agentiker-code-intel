"""R10-10/R10-14/R10-17/R10-18 — die vier offenen P2 aus Runde 10, Welle 3.

* ``unused_finder.depth`` war deklariert und nie gelesen.
* ``op=batch`` fehlte in allen ``op``-Enums, ``ops`` war nirgends dokumentiert.
* ``position_to_offset`` verwarf die leere letzte Zeile (nach dem finalen \\n).
* Der Grep-Guard liess ``find … -name "*.py" | xargs grep`` durch.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestUnusedDepth:
    def test_depth_limits_the_scan(self, dispatch, tmp_path):
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        (tmp_path / "top.py").write_text("import os\n\n\ndef f():\n    return 1\n")
        (deep / "deep.py").write_text("import sys\n\n\ndef g():\n    return 2\n")

        out = json.loads(dispatch["code_review"]({
            "op": "unused_finder", "path": str(tmp_path), "depth": 1,
        }))

        files = {f["file"] for f in out["files"]}
        assert any(f.endswith("top.py") for f in files), files
        assert not any(f.endswith("deep.py") for f in files), files

    def test_depth_zero_is_unlimited(self, dispatch, tmp_path):
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        (deep / "deep.py").write_text("import sys\n\n\ndef g():\n    return 2\n")

        out = json.loads(dispatch["code_review"]({
            "op": "unused_finder", "path": str(tmp_path), "depth": 0,
        }))

        files = {f["file"] for f in out["files"]}
        assert any(f.endswith("deep.py") for f in files), files


class TestBatchOpDeclared:
    def test_batch_is_in_every_enum(self):
        import code_intel
        from code_intel import namespaces as ns
        from code_intel.lsp_bridge import register_lsp_tools

        catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
        for spec in ns.build_tool_specs(catalog):
            enum = spec["schema"]["parameters"]["properties"]["op"]["enum"]
            assert "batch" in enum, spec["name"]

    def test_help_mentions_ops_parameter(self, dispatch):
        out = dispatch["code_search"]({"op": "help", "format": "json"})
        assert "op=batch" in out
        assert "ops:" in out


class TestLastEmptyLine:
    def test_position_after_final_newline(self):
        from code_intel._offsets import position_to_offset

        text = "a\nb\n"
        assert position_to_offset(text, 2, 0) == len(text)
        assert position_to_offset(text, 3, 0) is None

    def test_offset_works_inside_the_text(self):
        from code_intel._offsets import position_to_offset

        assert position_to_offset("a\nb\n", 0, 0) == 0
        assert position_to_offset("a\nb\n", 1, 1) == 3


class TestGrepGuardFindPipe:
    def _classify(self, command: str):
        from code_intel.hooks import classify_terminal_command

        return classify_terminal_command(command)

    def test_find_xargs_grep_is_blocked(self):
        assert self._classify("find . -name '*.py' | xargs grep foo") == "block"

    def test_find_xargs_grep_without_source_ext_is_allowed(self):
        assert self._classify("find /var/log -name '*.log' | xargs grep error") == "allow"

    def test_plain_grep_without_source_ext_is_allowed(self):
        assert self._classify("grep foo notes.txt") == "allow"

    def test_test_output_grep_is_allowed(self):
        assert self._classify("pytest tests -q 2>&1 | grep FAILED") == "allow"
