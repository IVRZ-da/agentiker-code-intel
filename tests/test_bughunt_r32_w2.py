"""Regressionstests der Bughunt-Runde 32, Welle 2 (LSP und Vertrag).

B3 (rename-Deckung kreuzt eine zweite Quelle), B4 (Hunk-Kontextzeilen),
B5 (git-quotete Pfade), B6 (geloeschte Dateien), C4 (hover ausserhalb),
C6 (batch-Status).
"""

from __future__ import annotations

import json

import code_intel
from code_intel.lsp.tools_handler import _rename_missing_files
from code_intel.tools.impact import _changed_line_ranges, _unquote_git_path


# ---------------------------------------------------------------------------
# B4 / B5 / B6 — Diff-Parsing
# ---------------------------------------------------------------------------

DIFF = """diff --git a/x.py b/x.py
index 111..222 100644
--- a/x.py
+++ b/x.py
@@ -7,4 +7,4 @@ def f3():
     a = 1
     b = 2
-    c = 3
+    c = 4
     d = 5
"""


def test_r32_w2_b4_only_added_lines_count():
    """R32-B4: Kontextzeilen des Hunks sind keine Aenderung."""
    ranges = _changed_line_ranges(DIFF)

    assert ranges == {"x.py": {9}}


def test_r32_w2_b4_pure_deletion_marks_line_before():
    """R32-B4: eine reine Loeschung markiert die Zeile davor."""
    diff = """--- a/y.py
+++ b/y.py
@@ -5,2 +5,0 @@
-alt
-auch alt
"""
    ranges = _changed_line_ranges(diff)

    assert ranges["y.py"] == {4}


def test_r32_w2_b5_unquotes_octal_paths():
    """R32-B5: git quotet Umlaute als Oktalfolgen."""
    assert _unquote_git_path('"b/gr\\303\\266\\303\\237e.py"') == "b/gr\u00f6\u00dfe.py"
    assert _unquote_git_path("b/plain.py") == "b/plain.py"


def test_r32_w2_b6_deleted_file_is_listed():
    """R32-B6: eine geloeschte Datei verschwindet nicht aus dem Diff-Bild."""
    diff = """--- a/weg.py
+++ /dev/null
@@ -1,2 +0,0 @@
-x = 1
-y = 2
"""
    ranges = _changed_line_ranges(diff)

    assert "weg.py" in ranges


# ---------------------------------------------------------------------------
# B3 — rename-Deckung
# ---------------------------------------------------------------------------


class _EmptyBridge:
    def find_references(self, *args, **kwargs):
        return []


def test_r32_w2_b3_second_source_finds_missed_file(tmp_path):
    """R32-B3: der Server verpasst die Datei, die AST-Suche findet sie."""
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("def f(x):\n    return x\n", encoding="utf-8")
    b.write_text("from a import f\n\n\ndef go():\n    return f(1)\n", encoding="utf-8")

    missing = _rename_missing_files(
        _EmptyBridge(), str(a), 0, 4, {str(a): [{"file": str(a)}]}, "python"
    )

    assert any("b.py" in entry for entry in missing)


def test_r32_w2_b3_covered_file_is_not_reported(tmp_path):
    """R32-B3: was im WorkspaceEdit steht, gilt als gedeckt."""
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("def f(x):\n    return x\n", encoding="utf-8")
    b.write_text("from a import f\n\n\ndef go():\n    return f(1)\n", encoding="utf-8")

    missing = _rename_missing_files(
        _EmptyBridge(),
        str(a),
        0,
        4,
        {str(a): [{"file": str(a)}], str(b): [{"file": str(b)}]},
        "python",
    )

    assert missing == []


# ---------------------------------------------------------------------------
# C4 — hover ausserhalb der Datei
# ---------------------------------------------------------------------------


def test_r32_w2_c4_hover_out_of_range_is_error(tmp_path):
    """R32-C4: eine Position ausserhalb der Datei ist ein Fehler, kein Fremd-Symbol."""
    from code_intel.lsp.tools_handler import code_hover_tool

    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")

    out = json.loads(code_hover_tool(str(path), 99))
    assert out["status"] == "error"
    assert "outside" in out["error"]

    out = json.loads(code_hover_tool(str(path), 1, character=10 ** 9))
    assert out["status"] == "error"
    assert "outside" in out["error"]


# ---------------------------------------------------------------------------
# C6 — batch-Status
# ---------------------------------------------------------------------------


def _dispatcher() -> dict:
    from code_intel.namespaces import build_catalog, build_tool_specs

    def register_ast(target):
        code_intel._register_ast_tools(target)

    def register_lsp(target):
        from code_intel.lsp_bridge import register_lsp_tools

        register_lsp_tools(target)

    catalog = build_catalog(register_ast, register_lsp)
    return {spec["name"]: spec["handler"] for spec in build_tool_specs(catalog)}


def test_r32_w2_c6_batch_entry_reflects_child_status(tmp_path):
    """R32-C6: ein fehlgeschlagener Sub-Op ist nicht ok:true."""
    handler = _dispatcher()["code_search"]
    out = json.loads(
        handler(op="batch", ops=[{"op": "symbols", "path": str(tmp_path / "fehlt.py")}])
    )

    entry = out["batch"][0]
    assert entry["ok"] is False
    assert entry["status"] == "error"
