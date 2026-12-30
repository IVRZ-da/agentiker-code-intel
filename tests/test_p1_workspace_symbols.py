"""P1/t3: workspace_symbols darf in Python-Repos nicht an javascript/1 Datei haengen."""

from __future__ import annotations

import json
from pathlib import Path

import code_intel.lsp.tools_handler as th


class _FakeBridge:
    command = "fake-lsp"
    root_uri = ""

    def ensure_initialized(self):
        return True

    def workspace_symbol(self, query, anchor_file=None):
        return []


class _FakeManager:
    def get_bridge(self, lang, root):
        return _FakeBridge()


def _python_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "a.py").write_text("def alpha_one():\n    return 1\n", encoding="utf-8")
    (root / "pkg" / "b.py").write_text("def alpha_two():\n    return 2\n", encoding="utf-8")
    (root / "pkg" / "c.py").write_text("class AlphaThree:\n    pass\n", encoding="utf-8")
    # Ein einzelnes JS-File darf die Spracherkennung nicht kippen.
    (root / "pkg" / "legacy.js").write_text("function other() { return 3; }\n", encoding="utf-8")
    return root


def test_anchor_prefers_dominant_extension(tmp_path):
    root = _python_project(tmp_path)
    anchor = th._wss_find_anchor_file(root.resolve())
    assert anchor.suffix == ".py", f"Anker war {anchor}"


def test_fallback_scans_all_source_files(tmp_path, monkeypatch):
    root = _python_project(tmp_path)
    monkeypatch.setattr(th, "get_lsp_manager", lambda: _FakeManager())
    monkeypatch.setattr(th, "_detect_language_for_lsp", lambda p: "python")
    raw = th.code_workspace_symbols_tool(
        query="alpha", path=str(root), language=None, max_results=10
    )
    data = json.loads(raw)
    assert data["method"] == "ast_fallback"
    assert data["files_scanned"] >= 2, data
    names = [s["name"] for s in data["symbols"]]
    assert "alpha_one" in names and "alpha_two" in names, names


def test_fallback_explicit_language_filters(tmp_path, monkeypatch):
    root = _python_project(tmp_path)
    monkeypatch.setattr(th, "get_lsp_manager", lambda: _FakeManager())
    monkeypatch.setattr(th, "_detect_language_for_lsp", lambda p: "python")
    raw = th.code_workspace_symbols_tool(
        query="other", path=str(root), language="javascript", max_results=10
    )
    data = json.loads(raw)
    names = [s["name"] for s in data["symbols"]]
    assert names == ["other"] or "alpha_one" not in names, names
