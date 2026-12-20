"""Regressionstests der Bughunt-Runde 31 (code_intel 0.6.89).

Ein Test je Befund, jeweils gegen den Fall, der im Hunt gemessen wurde.
"""

from __future__ import annotations

import json

import pytest

from code_intel.lsp.heuristics import _ast_fallback_references


@pytest.fixture()
def scratch_like(tmp_path):
    """Elternverzeichnis mit package.json (wie ~/.hermes/cache/scratch)."""
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    decoy = tmp_path / "other"
    decoy.mkdir()
    (decoy / "decoy.py").write_text("def target(x):\n    return x\n", encoding="utf-8")
    pkg = tmp_path / "a" / "b"
    pkg.mkdir(parents=True)
    (pkg / "core.py").write_text("def target(x):\n    return x + 1\n", encoding="utf-8")
    (pkg / "user.py").write_text(
        "from core import target\n\n\ndef go():\n    return target(1)\n", encoding="utf-8"
    )
    return tmp_path, pkg


def test_r31_01_scan_root_is_file_parent(scratch_like):
    """R31-01: Der Text-Fallback darf nicht am Elternmarker hochklettern."""
    _tmp, pkg = scratch_like
    out = json.loads(_ast_fallback_references(str(pkg / "core.py"), 1, 4, "python"))

    assert out["status"] == "ok"
    assert out["scan_root"] == str(pkg)
    assert set(out["by_file"]) == {str(pkg / "core.py"), str(pkg / "user.py")}
    assert all("decoy" not in f for f in out["by_file"])
    assert out["reference_count"] >= 2


class _RefBridge:
    def __init__(self, refs):
        self._refs = refs

    def find_references(self, *args, **kwargs):
        return self._refs


def test_r31_02_missing_files_are_reported(tmp_path):
    """R31-02: fehlt eine referenzierende Datei im WorkspaceEdit, ist der Rename unvollstaendig."""
    from code_intel.lsp.tools_handler import _rename_missing_files

    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("def f(x):\n    return x\n", encoding="utf-8")
    b.write_text("from a import f\n\n\ndef go():\n    return f(1)\n", encoding="utf-8")

    bridge = _RefBridge([{"uri": f"file://{b}", "range": {}}])
    missing = _rename_missing_files(
        bridge, str(a), 0, 4, {str(a): [{"start": {}, "end": {}, "newText": "zz"}]}
    )
    assert len(missing) == 1
    assert "b.py" in missing[0]

    # Gegenfall: beide Dateien gedeckt
    assert _rename_missing_files(bridge, str(a), 0, 4, {str(a): [], str(b): []}) == []


def test_r31_03_replace_body_keeps_file_encoding(tmp_path):
    """R31-03: new_body wird in der Kodierung der Zieldatei geschrieben, nicht in UTF-8."""
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "legacy.py"
    f.write_bytes("# gr\xfc\xdfe\ndef alt(x):\n    return x\n".encode("latin-1"))

    out = json.loads(
        code_replace_body_tool(
            path=str(f),
            symbol="alt",
            new_body='def alt(x):\n    """Größe."""\n    return x * 2\n',
            dry_run=False,
        )
    )

    assert out["status"] == "ok"
    raw = f.read_bytes()
    assert raw.startswith(b"# gr\xfc\xdfe"), "Kopf muss byte-exakt latin-1 bleiben"
    assert "Größe" in raw.decode("latin-1")
    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")


def test_r31_04_filter_accepts_only_calls():
    """R31-04: Zuweisung, Kommentar und String sind keine Call-Sites."""
    from code_intel.lsp.call_hierarchy import _looks_like_call

    assert _looks_like_call("    return target(v)", "target", "python")
    assert _looks_like_call("x = target(1)", "target", "python")
    assert _looks_like_call("self.target(v)", "target", "python")

    assert not _looks_like_call("x = target", "target", "python")
    assert not _looks_like_call("# target(x) ist alt", "target", "python")
    assert not _looks_like_call('s = "target(2)"', "target", "python")
    assert not _looks_like_call("print(f'{target}')", "target", "python")

    assert _looks_like_call("const r = target(1);", "target", "typescript")
    assert not _looks_like_call("// target(1)", "target", "typescript")


def test_r31_04_text_fallback_drops_non_call_lines(monkeypatch):
    """R31-04: der Text-Fallback liefert nur die echte Aufrufzeile."""
    import code_intel.lsp.call_hierarchy as ch

    raw = {
        "status": "ok",
        "query": {"identifier": "target"},
        "references": [
            {"file": "/p/a.py", "line": 5, "text": "    x = target"},
            {"file": "/p/a.py", "line": 6, "text": "    # target(x) ist alt"},
            {"file": "/p/a.py", "line": 7, "text": '    s = "target(2)"'},
            {"file": "/p/a.py", "line": 8, "text": "    return target(v)"},
        ],
    }
    monkeypatch.setattr(ch, "code_references_tool", lambda *a, **kw: json.dumps(raw))

    out = ch._callers_from_text_references("/p/core.py", 1, 4, "python")
    assert [c["line"] for c in out] == [8]


def test_r31_05_column_zero_is_not_defaulted():
    from code_intel.lsp.extra.completion import _lsp_column

    assert _lsp_column(None) == 0
    assert _lsp_column(0) == 0
    assert _lsp_column(1) == 0
    assert _lsp_column(2) == 1


def test_r31_06_changed_lines_are_parsed():
    from code_intel.tools.impact import _changed_line_ranges

    diff = (
        "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n"
        "@@ -1,3 +1,4 @@\n def alpha():\n     return 1\n def beta():\n+    return 2\n"
    )
    # R32-B4: nur die ``+``-Zeile zaehlt; die Hunk-Spanne 1..4 enthielt die
    # drei Kontextzeilen und meldete unveraenderte Funktionen als geaendert.
    assert _changed_line_ranges(diff)["m.py"] == {4}


def test_r31_07_scan_truncated_comes_only_from_walk():
    from code_intel.tools.search_extractor import _scan_truncated

    assert _scan_truncated({}) is False
    assert _scan_truncated({"truncated": False}) is False
    assert _scan_truncated({"truncated": True}) is True


def test_r31_08_no_truncation_at_exact_max_files(tmp_path):
    from code_intel.tools.path_hints import walk_files

    for i in range(8):
        (tmp_path / f"f{i}.py").write_text("x = 1\n", encoding="utf-8")

    stats: dict = {}
    files = list(walk_files(str(tmp_path), (".py",), max_files=8, stats=stats))
    assert len(files) == 8
    assert stats["truncated"] is False

    stats2: dict = {}
    files2 = list(walk_files(str(tmp_path), (".py",), max_files=7, stats=stats2))
    assert len(files2) == 7
    assert stats2["reason"] == "max_files"


def test_r31_09_location_line_is_one_based():
    from code_intel.tools.capsule import _location_line

    assert _location_line({"range": {"start": {"line": 11}}}) == 12
    assert _location_line({"line": 5}) == 5
    assert _location_line({}) is None


def test_r31_10_capsule_declares_line_base(tmp_path, monkeypatch):
    import code_intel.tools.capsule as caps

    f = tmp_path / "a.py"
    f.write_text("def target(x):\n    return x\n", encoding="utf-8")
    monkeypatch.setattr(
        caps,
        "_capsule_get_definition",
        lambda *a, **k: {"definition": {"uri": "file://x", "range": {"start": {"line": 0}}}},
    )
    monkeypatch.setattr(
        caps,
        "_capsule_get_references",
        lambda *a, **k: {"total": 1, "top": [{"file": "x.py", "lines": [12], "count": 1}], "files": 1},
    )
    monkeypatch.setattr(caps, "_capsule_find_tests", lambda *a, **k: [])

    out = json.loads(caps.code_capsule_tool(path=str(f), symbol="target"))
    assert out["line_base"] == "1-based"
    assert out["definition"]["line_base"] == "0-based (LSP raw)"


def test_r31_11_rename_preview_counts_real_changes(tmp_path):
    from code_intel.lsp.bridge.server import _build_rename_preview

    f = tmp_path / "a.py"
    f.write_text("from b import f\n\n\ndef go():\n    return f(1)\n", encoding="utf-8")
    new_text = "from b import zz\n\n\ndef go():\n    return zz(1)\n"
    edits = {
        str(f): [
            {
                "range": {"start": {"line": 0, "character": 0}, "end": {"line": 5, "character": 0}},
                "newText": new_text,
            }
        ]
    }

    preview = _build_rename_preview(edits, "zz")
    assert preview[0]["edit_count"] == 2
    assert preview[0]["lines"] == [1, 5]


def test_r31_12_replace_body_does_not_grow(tmp_path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "g.py"
    f.write_text("def alt(x):\n    return x\n", encoding="utf-8")
    sizes = []
    for _ in range(3):
        json.loads(
            code_replace_body_tool(
                path=str(f), symbol="alt", new_body="def alt(x):\n    return x * 2\n", dry_run=False
            )
        )
        sizes.append(len(f.read_bytes()))
    assert sizes[0] == sizes[1] == sizes[2]


def test_r31_13_replace_body_writes_read_only_file(tmp_path):
    import stat as _stat

    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "r.py"
    f.write_text("def alt(x):\n    return x\n", encoding="utf-8")
    f.chmod(0o444)

    out = json.loads(
        code_replace_body_tool(
            path=str(f), symbol="alt", new_body="def alt(x):\n    return x * 3\n", dry_run=False
        )
    )
    assert out["status"] == "ok"
    assert _stat.S_IMODE(f.stat().st_mode) == 0o444


def test_r31_14_empty_call_hierarchy_falls_back(tmp_path, monkeypatch):
    """R31-14: ein leeres LSP-callHierarchy-Ergebnis blockiert den Fallback nicht."""
    import code_intel.lsp.call_hierarchy as ch

    f = tmp_path / "a.py"
    f.write_text("def target(x):\n    return x\n", encoding="utf-8")
    monkeypatch.setattr(ch, "_try_lsp_callers", lambda *a, **k: ([], None))
    monkeypatch.setattr(
        ch,
        "_callers_from_text_references",
        lambda *a, **k: [{"file": str(f), "line": 5, "column": 1, "text": "return target(1)"}],
    )

    out = json.loads(ch.code_callers_tool(path=str(f), symbol="target"))
    assert out["caller_count"] == 1


def test_r31_14_empty_references_falls_back(tmp_path, monkeypatch):
    """R31-14: initialisierter Server mit [] blockiert den Text-Fallback nicht."""
    import code_intel.lsp.call_hierarchy as ch

    f = tmp_path / "a.py"
    f.write_text("def target(x):\n    return x\n", encoding="utf-8")

    class _Bridge:
        command = "pylsp"

        def ensure_initialized(self):
            return True

        def find_references(self, *a, **k):
            return []

    class _Manager:
        def get_bridge(self, *a, **k):
            return _Bridge()

    monkeypatch.setattr(ch, "get_lsp_manager", lambda: _Manager())
    monkeypatch.setattr(ch, "_callers_from_text_references", lambda *a, **k: [{"file": "x", "line": 1}])

    found = ch._fallback_reference_callers(str(f), 1, 5, "python")
    assert len(found) == 1


def test_r31_15_capsule_falls_back_without_lsp(tmp_path, monkeypatch):
    """R31-15: capsule nimmt den Text-Fallback, wenn der LSP-Befund leer ist."""
    import code_intel.lsp.bridge as bridge_mod
    import code_intel.lsp.call_hierarchy as ch
    import code_intel.tools.capsule as caps

    f = tmp_path / "a.py"
    f.write_text("def target(x):\n    return x\n", encoding="utf-8")

    class _Bridge:
        def find_references(self, *a, **k):
            return []

    class _Manager:
        def get_bridge(self, *a, **k):
            return _Bridge()

    monkeypatch.setattr(bridge_mod, "get_lsp_manager", lambda: _Manager())
    monkeypatch.setattr(
        ch, "_callers_from_text_references", lambda *a, **k: [{"file": str(f), "line": 5}]
    )

    out = caps._capsule_get_references(str(f), 1, {"start_column": 5}, "python")
    assert out["total"] == 1
    assert out["top"][0]["lines"] == [5]


def test_r31_02_rename_ignoriert_build_und_backup_referenzen(tmp_path):
    """Build-Ausgabe (.dist) und Backup-Kopien (*.prev) brechen den Rename nicht.

    Live: der Rename brach in unitos-planer (dist/config.js) und im Plugin-Repo
    (.code_intel.prev/hooks.py) ab, weil das LSP-Workspace-Edit diese Dateien
    nie abdeckt.
    """
    from code_intel.lsp.tools_handler import _rename_missing_files

    a = tmp_path / "a.py"
    a.write_text("def f(x):\n    return x\n", encoding="utf-8")
    b = tmp_path / "b.py"
    b.write_text("from a import f\n\n\ndef go():\n    return f(1)\n", encoding="utf-8")
    dist = tmp_path / "dist" / "a.js"
    dist.parent.mkdir(parents=True)
    dist.write_text("f(1)\n", encoding="utf-8")
    prev = tmp_path / ".code_intel.prev" / "a.py"
    prev.parent.mkdir()
    prev.write_text("def f():\n    return 1\n", encoding="utf-8")

    bridge = _RefBridge([
        {"uri": f"file://{b}", "range": {}},
        {"uri": f"file://{dist}", "range": {}},
        {"uri": f"file://{prev}", "range": {}},
    ])

    missing = _rename_missing_files(
        bridge, str(a), 0, 4, {str(a): [{"start": {}, "end": {}, "newText": "zz"}]}
    )
    assert len(missing) == 1
    assert "b.py" in missing[0]
    # Gegenfall: auch die echte Referenz ist gedeckt
    assert _rename_missing_files(bridge, str(a), 0, 4, {str(a): [], str(b): []}) == []


def test_r31_02_build_backup_pfaderkennung():
    from code_intel.lsp.tools_handler import _is_build_or_backup_path

    assert _is_build_or_backup_path("/p/dist/config.js")
    assert _is_build_or_backup_path("/p/node_modules/x/y.js")
    assert _is_build_or_backup_path("/p/.code_intel.prev/hooks.py")
    assert _is_build_or_backup_path("/p/tools/foo.py.bak")
    assert not _is_build_or_backup_path("/p/src/config.ts")
    assert not _is_build_or_backup_path("/p/test/r5-reste.ts")


def test_r31_02_rename_abbruch_hinweis_nennt_tsconfig_include():
    """Der Abbruch-Hinweis nennt die tsconfig-include-Ursache (live: test/ fehlt)."""
    from code_intel.lsp import tools_handler as th

    src = open(th.__file__, encoding="utf-8").read()
    assert "tsconfig `include`" in src
    assert "code_edit op=refactor" in src
