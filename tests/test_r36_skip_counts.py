"""R36-03 / R36-05: uebersprungene und geloeschte Dateien muessen gezaehlt werden.

R36-03 batch: ein `OSError` beim Nachher-Vergleich hiess "unveraendert"; eine im
Lauf geloeschte Datei war unsichtbar, ein unbekannter Vorher-Zustand galt als gleich.
R36-05 workspace_symbols: unlesbare und zu grosse Dateien verschwanden in
`continue`, `files_scanned` beschrieb nur die erfolgreichen.
"""
from __future__ import annotations

import os


from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


class TestBatchSnapshot:
    def test_deleted_file_counts_as_changed(self, tmp_path):
        from code_intel.tools.batch import _files_changed_since, _snapshot_files

        f = tmp_path / "a.py"
        f.write_text("x = 1\n")
        state = _snapshot_files([{"path": str(f)}])
        f.unlink()
        assert _files_changed_since(state) == [str(f)], "geloescht ist eine Aenderung"

    def test_unknown_before_state_counts_as_changed(self, tmp_path):
        from code_intel.tools.batch import _files_changed_since

        f = tmp_path / "b.py"
        f.write_text("y = 2\n")
        assert _files_changed_since({str(f): None}) == [str(f)]

    def test_unreadable_at_snapshot_is_tracked_as_unknown(self, tmp_path):
        from code_intel.tools.batch import _snapshot_files

        f = tmp_path / "c.py"
        f.write_text("z = 3\n")
        os.chmod(f, 0o000)
        try:
            state = _snapshot_files([{"path": str(f)}])
        finally:
            os.chmod(f, 0o644)
        assert str(f) in state, "unlesbare Kandidaten duerfen nicht verschwinden"

    def test_unchanged_file_is_not_reported(self, tmp_path):
        from code_intel.tools.batch import _files_changed_since, _snapshot_files

        f = tmp_path / "d.py"
        f.write_text("keep = 1\n")
        state = _snapshot_files([{"path": str(f)}])
        assert _files_changed_since(state) == []

    def test_changed_file_is_reported(self, tmp_path):
        from code_intel.tools.batch import _files_changed_since, _snapshot_files

        f = tmp_path / "e.py"
        f.write_text("old = 1\n")
        state = _snapshot_files([{"path": str(f)}])
        f.write_text("new = 2\n")
        assert _files_changed_since(state) == [str(f)]


class TestWorkspaceSymbolSkipCounts:
    def test_payload_reports_skipped_files(self, tmp_path, monkeypatch):
        from code_intel.lsp import tools_handler

        small = tmp_path / "small.py"
        small.write_text("a = 1\n")          # 6 Byte — unter dem Deckel
        big = tmp_path / "big.py"
        big.write_text("b = '" + "x" * 60 + "'\n")

        monkeypatch.setattr(tools_handler, "_WSS_MAX_FILE_BYTES", 20)
        import json

        out = tools_handler._handle_code_workspace_symbols({"path": str(tmp_path), "query": "a"})
        data = json.loads(out) if isinstance(out, str) else out
        # R37-18: ein uebersprungener File ist kein voller Erfolg — der Payload
        # traegt jetzt status=partial und eine Warnung (wie unused_finder).
        assert data.get("status") == "partial", data
        assert "warning" in data, data
        assert data["files_skipped"] >= 1, data
        assert data["skipped"].get("too_large", 0) >= 1, data
        assert data["files_scanned"] >= 1, data

    def test_no_skips_keeps_payload_clean(self, tmp_path):
        from code_intel.lsp import tools_handler

        (tmp_path / "good.py").write_text("def alpha():\n    return 1\n")
        import json

        out = tools_handler._handle_code_workspace_symbols({"path": str(tmp_path), "query": "alpha"})
        data = json.loads(out) if isinstance(out, str) else out
        assert data.get("status") == "ok", data
        assert data["files_skipped"] == 0
        assert data["skipped"] == {}
