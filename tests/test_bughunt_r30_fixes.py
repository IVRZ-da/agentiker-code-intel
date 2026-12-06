"""Regressionstests Bughunt-Runde 30 — code_intel 0.6.88.

Jeder Test schlaegt ohne den zugehoerigen Fix fehl (Vakuum-Probe im CHANGELOG).
"""

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch


PY_SOURCE = """def helper(x):
    return x + 1
"""


def _load(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return {"_text": str(raw)}


class TestBlastRadiusImporters:
    """R30-01: 'transitive_callers' waren Datei-Importeure."""

    def test_field_is_named_importers(self, tmp_path):
        from code_intel.tools.impact import code_blast_radius_tool

        f = tmp_path / "sample.py"
        f.write_text(PY_SOURCE)

        mock_bridge = MagicMock()
        mock_bridge.ensure_initialized.return_value = True
        mock_bridge.incoming_calls.return_value = []

        with (
            patch("code_intel.lsp_bridge.get_lsp_manager") as mock_mgr_fn,
            patch("code_intel._import_graph.ImportGraph") as mock_graph_cls,
            patch("code_intel.tools.impact.code_tests_for_symbol_tool") as mock_tests,
        ):
            mgr = MagicMock()
            mgr.get_bridge.return_value = mock_bridge
            mock_mgr_fn.return_value = mgr
            graph = MagicMock()
            graph.analyze_blast_radius.return_value = {
                "levels": {1: [str(tmp_path / "importer.py")]},
                "total": 1,
                "max_depth_reached": False,
            }
            mock_graph_cls.return_value = graph
            mock_tests.return_value = json.dumps({"test_files": []})

            data = _load(code_blast_radius_tool(path=str(f), line=1))

        assert "transitive_callers" not in data
        importer_block = data["transitive_importers"]
        assert importer_block["count"] == 1
        assert importer_block["unit"] == "files"
        assert importer_block["method"] == "import_graph"
        assert "call_hierarchy" in importer_block["hint"]


class TestReadCacheFreshness:
    """R30-02: Cache war mtime-blind — nach einem Edit kamen alte Zeilen."""

    def test_edit_invalidates_cache(self, tmp_path):
        from code_intel.lsp.bridge import server

        server._ast_file_cache.clear()
        f = tmp_path / "live.py"
        f.write_text("a\n")
        assert server._cached_read_lines(str(f))[0] == "a"

        f.write_text("bb\n")  # andere Laenge → anderer Stamp
        assert server._cached_read_lines(str(f))[0] == "bb"

    def test_stamp_covers_mtime(self, tmp_path):
        from code_intel.lsp.bridge import server

        server._ast_file_cache.clear()
        f = tmp_path / "same_size.py"
        f.write_text("x\n")
        server._cached_read_lines(str(f))

        later = 1_900_000_000
        os.utime(f, (later, later))
        f.write_text("y\n")
        os.utime(f, (later + 10, later + 10))
        assert server._cached_read_lines(str(f))[0] == "y"


class TestCallersTextFallback:
    """R30-03: ohne Language-Server war callers blind."""

    def test_text_fallback_finds_call_site(self, tmp_path):
        from code_intel.lsp.call_hierarchy import _fallback_reference_callers

        pkg = tmp_path / "pkg"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "a.py").write_text(PY_SOURCE)
        (pkg / "b.py").write_text(
            "from pkg.a import helper\n\n\ndef user(x):\n    return helper(x)\n"
        )

        mgr = MagicMock()
        mgr.get_bridge.return_value = None
        with patch("code_intel.lsp.call_hierarchy.get_lsp_manager", return_value=mgr):
            callers = _fallback_reference_callers(str(pkg / "a.py"), 1, None, "python")

        files = {Path(c["file"]).name for c in callers}
        assert "b.py" in files, f"Text-Fallback fand keinen Aufruf: {callers}"
        texts = " ".join(c.get("text", "") for c in callers)
        assert "helper(x)" in texts


class TestWalkStats:
    """R30-04: Depth-Cut war unsichtbar."""

    def test_depth_cut_is_reported(self, tmp_path):
        from code_intel.tools.path_hints import walk_files

        p = tmp_path
        for i in range(14):
            p = p / f"d{i}"
            p.mkdir()
        (p / "deep.py").write_text("x = 1\n")

        stats: dict = {}
        found = list(walk_files(str(tmp_path), (".py",), max_depth=4, stats=stats))

        assert found == []
        assert stats["truncated"] is True
        assert stats["reason"] == "depth"
        assert stats["depth_limited"] >= 1

    def test_complete_walk_is_not_truncated(self, tmp_path):
        from code_intel.tools.path_hints import walk_files

        (tmp_path / "a.py").write_text("x = 1\n")
        stats: dict = {}
        found = list(walk_files(str(tmp_path), (".py",), stats=stats))

        assert len(found) == 1
        assert stats["truncated"] is False
        assert stats["reason"] is None


class TestUnusedKind:
    """R30-05: Klassen wurden als kind=function gemeldet."""

    def test_class_line_is_class(self):
        from code_intel.tools.unused import _definition_kind

        text = "class Child(Base):\n    pass\n"
        assert _definition_kind(text, 1) == "class"
        assert _definition_kind("def f():\n    pass\n", 1) == "function"
        assert _definition_kind("async def g():\n    pass\n", 1) == "function"
        assert _definition_kind("", 99) == "function"


class TestDirectoryError:
    """R30-06: existierende Datei wurde als 'Directory not found' gemeldet."""

    def test_file_message_differs_from_missing(self, tmp_path):
        from code_intel.tools.graph_analysis import _directory_error

        f = tmp_path / "cycle.py"
        f.write_text("x = 1\n")

        file_msg = str(_directory_error(str(f)))
        assert "is a file, not a directory" in file_msg
        assert "Directory not found" not in file_msg

        missing_msg = str(_directory_error(str(tmp_path / "nope")))
        assert "Path not found" in missing_msg


class TestImplementationsMessage:
    """R30-07: Fehlertext sprach von 'caller analysis'."""

    def test_error_message_names_implementations(self, tmp_path):
        from code_intel.lsp.extra.definition import code_implementations_tool

        f = tmp_path / "iface.py"
        f.write_text("class Base:\n    def run(self):\n        raise NotImplementedError\n")

        bridge = MagicMock()
        bridge.ensure_initialized.return_value = True
        bridge.implementations.return_value = []
        bridge.command = "pylsp"

        mgr = MagicMock()
        mgr.get_bridge.return_value = bridge
        with patch("code_intel.lsp.extra.definition.get_lsp_manager", return_value=mgr):
            msg = str(code_implementations_tool(path=str(f), line=2))

        # R35-L5: ein leeres Ergebnis ist ein Erfolg, kein Fehler — die
        # Antwort nennt die Op trotzdem beim Namen.
        data = json.loads(msg)
        assert "caller analysis" not in msg
        assert data["status"] == "ok", data
        assert "implementations" in data["note"]
        assert data["count"] == 0


class TestCompletionCharacter:
    """R30-08: character war null im Erfolgsfall."""

    def test_default_character_is_one(self, tmp_path):
        from code_intel.lsp.extra.completion import code_completion_tool

        f = tmp_path / "comp.py"
        f.write_text("import os\n")

        bridge = MagicMock()
        bridge.ensure_initialized.return_value = True
        bridge.completion.return_value = {"items": [{"label": "os", "kind": 9}]}
        bridge.command = "pylsp"

        mgr = MagicMock()
        mgr.get_bridge.return_value = bridge
        with patch("code_intel.lsp.extra.completion.get_lsp_manager", return_value=mgr):
            data = _load(code_completion_tool(path=str(f), line=1))

        assert data["character"] == 1
        assert data["character_defaulted"] is True
