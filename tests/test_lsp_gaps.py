"""Unit tests for the 6 new LSP 3.18 tools in lsp/tools.py.

Tests cover:
- code_completion_tool
- code_code_lens_tool
- code_folding_range_tool
- code_selection_range_tool
- code_linked_editing_tool
- code_prepare_rename_tool

Each tool gets:
  • a normal-case test (LSP bridge returns valid data)
  • an error-case test (file not found, no bridge, etc.)

The conftest.py mocks _fmt so fmt_ok() / fmt_err() return JSON.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from code_intel.lsp.tools import (
    _handle_code_completion,
    _try_cli_formatter,
    code_code_lens_tool,
    code_completion_tool,
    code_folding_range_tool,
    code_linked_editing_tool,
    code_prepare_rename_tool,
    code_selection_range_tool,
)

# =============================================================================
# Mocking helpers
# =============================================================================


def _mock_bridge(**kwargs) -> MagicMock:
    """Build a mocked LSP bridge with common defaults."""
    bridge = MagicMock()
    bridge.ensure_initialized.return_value = kwargs.pop("initialized", True)
    for attr, val in kwargs.items():
        setattr(bridge, attr, val)
    return bridge


def _patch_lsp_tools(lang="python", bridge_data: dict = None) -> MagicMock:
    """Context manager that patches get_lsp_manager and _detect_language_for_lsp.

    Yields the mock bridge so callers can set return values on bridge methods.
    """
    from code_intel.lsp.extra import completion as _lsp_extra

    if bridge_data is None:
        bridge_data = {}
    bridge = _mock_bridge(command="test-lsp", **bridge_data)

    mgr = MagicMock()
    mgr.get_bridge.return_value = bridge

    patcher_mgr = patch.object(_lsp_extra, "get_lsp_manager", return_value=mgr, create=True)
    patcher_lang = patch.object(_lsp_extra, "_detect_language_for_lsp", return_value=lang, create=True)

    patcher_mgr.start()
    patcher_lang.start()
    return bridge


# =============================================================================
# 1. code_completion_tool
# =============================================================================


class TestCodeCompletionTool:
    """code_completion_tool / _handle_code_completion"""

    @pytest.mark.integration
    def test_normal(self, tmp_path):
        """LSP returns completions → tool yields formatted completions."""
        f = tmp_path / "test.py"
        f.write_text("import os\nos.path.join(\n")

        bridge = _patch_lsp_tools()
        bridge.completion.return_value = {
            "items": [
                {"label": "join", "kind": 2, "detail": "os.path.join", "documentation": "Join paths"},
                {"label": "abspath", "kind": 2, "detail": "os.path.abspath", "documentation": ""},
            ]
        }

        result = json.loads(code_completion_tool(path=str(f), line=2, character=1))
        assert result.get("status") == "ok"
        assert result.get("total") == 2
        assert len(result.get("completions", [])) == 2
        assert result["completions"][0]["label"] == "join"
        assert result["completions"][0]["kind"] == "Method"
        assert result["lsp_server"] == "test-lsp"

    def test_file_not_found(self):
        """Non-existent path → fmt_err."""
        result = json.loads(code_completion_tool(path="/nonexistent/foo.py", line=1))
        assert result.get("status") == "error"
        assert "Path not found" in result.get("error", "")

    def test_no_bridge(self, tmp_path: Path):
        """get_bridge returns None → fmt_err."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        with patch("code_intel.lsp.extra.completion.get_lsp_manager") as mock_get_mgr:
            mgr = MagicMock()
            mgr.get_bridge.return_value = None
            mock_get_mgr.return_value = mgr

            result = json.loads(code_completion_tool(path=str(f), line=1))
        assert result.get("status") == "error"
        assert "No LSP bridge" in result.get("error", "")

    @pytest.mark.integration
    def test_no_completions(self, tmp_path):
        """LSP returns None → fmt_err."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        bridge = _patch_lsp_tools()
        bridge.completion.return_value = None

        result = json.loads(code_completion_tool(path=str(f), line=1))
        # R43-P3: ein leeres Ergebnis ist kein Fehler.
        assert result.get("status") == "ok"
        assert result.get("total") == 0
        assert result.get("completions") == []

    def test_handler_dispatch(self, tmp_path: Path):
        """_handle_code_completion unpacks args correctly."""
        f = tmp_path / "test.py"
        f.write_text("#!/usr/bin/env python\nprint(42)\n")

        bridge = _patch_lsp_tools()
        bridge.completion.return_value = {"items": [{"label": "print", "kind": 2, "detail": "builtins.print"}]}

        result = json.loads(
            _handle_code_completion(
                {
                    "path": str(f),
                    "line": 2,
                    "character": 6,
                    "language": "python",
                }
            )
        )
        assert result.get("status") == "ok"


# =============================================================================
# 2. code_code_lens_tool
# =============================================================================


@pytest.mark.integration
class TestCodeCodeLensTool:
    """code_code_lens_tool / _handle_code_code_lens"""

    def test_normal(self, tmp_path: Path):
        """LSP bridge returns code lens items → tool yields formatted items."""
        f = tmp_path / "test.py"
        f.write_text("def foo(): pass\ndef bar(): pass\n")

        bridge = _patch_lsp_tools()
        bridge.code_lens.return_value = [
            {
                "range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 12}},
                "command": {"title": "1 reference", "command": "editor.showReferences"},
            },
            {
                "range": {"start": {"line": 1, "character": 0}, "end": {"line": 1, "character": 12}},
                "command": {"title": "0 references", "command": ""},
            },
        ]

        result = json.loads(code_code_lens_tool(path=str(f)))
        assert result.get("status") == "ok"
        assert result.get("total") == 2
        assert len(result.get("lens_items", [])) == 2
        assert result["lens_items"][0]["title"] == "1 reference"
        assert result["lens_items"][0]["range"]["start_line"] == 1

    def test_file_not_found(self):
        """Non-existent path → fmt_err."""
        result = json.loads(code_code_lens_tool(path="/nonexistent/foo.py"))
        assert result.get("status") == "error"
        assert "Path not found" in result.get("error", "")

    def test_no_lang(self, tmp_path: Path):
        """Unrecognized extension with no language override → fmt_err."""
        f = tmp_path / "test.xyz"
        f.write_text("data\n")

        from code_intel.lsp.extra import completion as _lsp_extra

        with patch.object(_lsp_extra, "_detect_language_for_lsp", return_value=None):
            result = json.loads(code_code_lens_tool(path=str(f)))
        assert result.get("status") == "error"
        assert "Could not auto-detect" in result.get("error", "")

    def test_no_lens_items(self, tmp_path: Path):
        """LSP returns None → fmt_err."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        bridge = _patch_lsp_tools()
        bridge.code_lens.return_value = None

        result = json.loads(code_code_lens_tool(path=str(f)))
        assert result.get("status") == "error"
        assert "No code lens items" in result.get("error", "")


# =============================================================================
# 3. code_folding_range_tool
# =============================================================================


@pytest.mark.integration
class TestCodeFoldingRangeTool:
    """code_folding_range_tool / _handle_code_folding_range"""

    def test_normal(self, tmp_path: Path):
        """LSP bridge returns folding ranges → tool yields formatted ranges."""
        f = tmp_path / "test.py"
        f.write_text("# block\nif True:\n    pass\n")

        bridge = _patch_lsp_tools()
        bridge.folding_range.return_value = [
            {"startLine": 0, "endLine": 2, "kind": 1},
            {"startLine": 1, "endLine": 2, "kind": 2},
        ]

        result = json.loads(code_folding_range_tool(path=str(f)))
        assert result.get("status") == "ok"
        assert result.get("total") == 2
        assert len(result.get("ranges", [])) == 2
        assert result["ranges"][0]["kind"] == "comments"
        assert result["ranges"][1]["kind"] == "imports"

    def test_file_not_found(self):
        """Non-existent path → fmt_err."""
        result = json.loads(code_folding_range_tool(path="/nonexistent/foo.py"))
        assert result.get("status") == "error"
        assert "Path not found" in result.get("error", "")

    def test_bridge_not_initialized(self, tmp_path: Path):
        """Bridge exists but ensure_initialized returns False → fmt_err."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        from code_intel.lsp.extra import completion as _lsp_extra

        with patch.object(_lsp_extra, "get_lsp_manager") as mock_get_mgr:
            mgr = MagicMock()
            bridge = MagicMock()
            bridge.ensure_initialized.return_value = False
            mgr.get_bridge.return_value = bridge
            mock_get_mgr.return_value = mgr

            result = json.loads(code_folding_range_tool(path=str(f)))
        assert result.get("status") == "error"
        assert "No LSP bridge" in result.get("error", "")


# =============================================================================
# 4. code_selection_range_tool
# =============================================================================


@pytest.mark.integration
class TestCodeSelectionRangeTool:
    """code_selection_range_tool / _handle_code_selection_range"""

    def test_normal(self, tmp_path: Path):
        """LSP bridge returns selection ranges → tool yields nested ranges."""
        f = tmp_path / "test.py"
        f.write_text("def foo():\n    return 42\n")

        bridge = _patch_lsp_tools()
        bridge.selection_range.return_value = [
            {"range": {"start": {"line": 1, "character": 4}, "end": {"line": 1, "character": 12}}},
            {"range": {"start": {"line": 0, "character": 0}, "end": {"line": 1, "character": 12}}},
        ]

        result = json.loads(code_selection_range_tool(path=str(f), line=2, character=8))
        assert result.get("status") == "ok"
        assert result.get("selection_levels") == 2
        assert len(result.get("ranges", [])) == 2
        assert result["ranges"][0]["start_line"] == 2  # 1-based (line 1 + 1)

    def test_file_not_found(self):
        """Non-existent path → fmt_err."""
        result = json.loads(code_selection_range_tool(path="/nonexistent/foo.py", line=1))
        assert result.get("status") == "error"
        assert "Path not found" in result.get("error", "")

    def test_bridge_returns_none(self, tmp_path: Path):
        """LSP returns None → fmt_err."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        bridge = _patch_lsp_tools()
        bridge.selection_range.return_value = None

        result = json.loads(code_selection_range_tool(path=str(f), line=1))
        # R43-W3: ohne Bridge greift der AST-Fallback (gleiche Bauart wie bei
        # folding_range); ein Ergebnis aus dem Fallback ist kein Fehler.
        assert result.get("status") == "ok"
        assert result.get("source") == "ast-fallback"
        assert result.get("selection_levels", 0) >= 1


# =============================================================================
# 5. code_linked_editing_tool
# =============================================================================


@pytest.mark.integration
class TestCodeLinkedEditingTool:
    """code_linked_editing_tool / _handle_code_linked_editing"""

    def test_normal(self, tmp_path: Path):
        """LSP bridge returns linked editing data → tool yields word range."""
        f = tmp_path / "test.html"
        f.write_text("<div>Hello</div>\n")

        bridge = _patch_lsp_tools(lang="html")
        bridge.linked_editing.return_value = {
            "wordRange": {
                "start": {"line": 0, "character": 1},
                "end": {"line": 0, "character": 4},
            },
            "ranges": [
                {"start": {"line": 0, "character": 1}, "end": {"line": 0, "character": 4}},
                {"start": {"line": 0, "character": 11}, "end": {"line": 0, "character": 14}},
            ],
        }

        result = json.loads(code_linked_editing_tool(path=str(f), line=1, character=2))
        assert result.get("status") == "ok"
        assert result.get("linked_ranges_count") == 2
        assert "word_range" in result
        assert result["word_range"]["start_line"] == 1

    def test_file_not_found(self):
        """Non-existent path → fmt_err."""
        result = json.loads(code_linked_editing_tool(path="/nonexistent/index.html", line=1))
        assert result.get("status") == "error"
        assert "Path not found" in result.get("error", "")

    def test_bridge_returns_none(self, tmp_path: Path):
        """LSP returns None → gueltiges leeres Ergebnis (empty_lsp_answer)."""
        f = tmp_path / "test.html"
        f.write_text("<div></div>\n")

        bridge = _patch_lsp_tools(lang="html")
        bridge.linked_editing.return_value = None

        result = json.loads(code_linked_editing_tool(path=str(f), line=1))
        # R43-W3: ein Server ohne linkedEditing-Ranges ist kein Fehler;
        # empty_lsp_answer liefert ok + leere Liste + Hinweis.
        assert result.get("status") == "ok"
        assert result.get("results") == []
        assert "valid empty result" in result.get("note", "")


# =============================================================================
# 6. code_prepare_rename_tool
# =============================================================================


@pytest.mark.integration
class TestCodePrepareRenameTool:
    """code_prepare_rename_tool / _handle_code_prepare_rename"""

    def test_normal_renameable(self, tmp_path: Path):
        """Symbol is renameable → tool returns range + placeholder."""
        f = tmp_path / "test.py"
        f.write_text("my_var = 42\n")

        bridge = _patch_lsp_tools()
        bridge.prepare_rename.return_value = {
            "range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 6}},
            "placeholder": "my_var",
        }

        result = json.loads(code_prepare_rename_tool(path=str(f), line=1, character=0))
        assert result.get("status") == "ok"
        assert result.get("renameable") is True
        assert result["range"]["start_line"] == 1
        assert result["placeholder"] == "my_var"

    def test_normal_not_renameable(self, tmp_path: Path):
        """Symbol is NOT renameable (no 'range' key) → renameable=False."""
        f = tmp_path / "test.py"
        f.write_text("import os\n")

        bridge = _patch_lsp_tools()
        bridge.prepare_rename.return_value = {}  # no "range" key

        result = json.loads(code_prepare_rename_tool(path=str(f), line=1))
        assert result.get("status") == "ok"
        assert result.get("renameable") is False

    def test_file_not_found(self):
        """Non-existent path → fmt_err."""
        result = json.loads(code_prepare_rename_tool(path="/nonexistent/foo.py", line=1))
        assert result.get("status") == "error"
        assert "Path not found" in result.get("error", "")

    def test_bridge_returns_none(self, tmp_path: Path):
        """LSP returns None → Symbol-Fallback entscheidet (R33-B10)."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        bridge = _patch_lsp_tools()
        bridge.prepare_rename.return_value = None

        result = json.loads(code_prepare_rename_tool(path=str(f), line=1))
        # R33-B10: ohne prepareRename-Antwort liefert der Symbol-Fallback den
        # Bezeichner — ``code_rename`` arbeitet an derselben Position genauso.
        # Frueher stand hier renameable=False, obwohl der Rename funktioniert.
        assert result.get("status") == "ok"
        assert result.get("renameable") is True
        assert result.get("placeholder") == "x"


# =============================================================================
# 7. _try_cli_formatter
# =============================================================================


class TestTryCliFormatter:
    """_try_cli_formatter — CLI formatting fallback via ruff/prettier."""

    def test_python_calls_ruff(self, tmp_path: Path):
        """For lang='python', ruff format should be invoked."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        mock_run = MagicMock()
        mock_run.returncode = 0
        mock_run.stdout = "x = 1\n"
        mock_run.stderr = ""

        with patch("subprocess.run", return_value=mock_run):
            result = json.loads(_try_cli_formatter(path=str(f), lang="python"))

        assert result.get("status") == "ok"
        assert result.get("formatter") == "ruff"
        assert result.get("language") == "python"

    def test_typescript_calls_prettier(self, tmp_path: Path):
        """For lang='ts', prettier should be invoked."""
        f = tmp_path / "test.ts"
        f.write_text("const x: number = 1;\n")

        mock_run = MagicMock()
        mock_run.returncode = 0
        mock_run.stdout = "const x: number = 1;\n"
        mock_run.stderr = ""

        with patch("subprocess.run", return_value=mock_run):
            result = json.loads(_try_cli_formatter(path=str(f), lang="ts"))

        assert result.get("status") == "ok"
        assert result.get("formatter") == "prettier"
        assert result.get("language") == "ts"

    def test_file_not_found_handled(self, tmp_path: Path):
        """FileNotFoundError is caught and returns graceful error."""
        f = tmp_path / "test.py"
        f.write_text("x = 1\n")

        with patch("subprocess.run", side_effect=FileNotFoundError("ruff not found")):
            result = json.loads(_try_cli_formatter(path=str(f), lang="python"))

        # R10-7: ein fehlender Formatter ist ein Fehler, kein Erfolg mit error-Feld
        assert result.get("status") == "error"
        assert "not found" in result.get("error", "").lower()

    def test_unknown_language_returns_none(self):
        """Unknown language returns None (no formatter configured)."""
        result = _try_cli_formatter(path="/tmp/test.xyz", lang="unknown_lang")
        assert result is None
