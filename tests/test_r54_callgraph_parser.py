"""Runde 54, Welle 1 — R54-03: Call-Graph Parser-Ausfall vergiftet den Cache.

Vorher lieferte ``extract_file_call_graph`` bei fehlendem Parser still
``([], [])``; ``ensure_call_graph`` schrieb den SHA-256 der Datei und 0
defs/0 calls fest — der Cache blieb dauerhaft leer, bis ``force=True``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


def _project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "m.py").write_text(
        "def helper():\n    return 1\n\ndef caller():\n    return helper()\n",
        encoding="utf-8",
    )
    return proj


def _break_parser(monkeypatch):
    import code_intel.tools.base as tb

    monkeypatch.setattr(tb, "_get_parser", lambda lang: None)


def test_extract_file_call_graph_raises_when_parser_missing(monkeypatch):
    from code_intel._call_graph import CallGraphParseUnavailable, extract_file_call_graph

    _break_parser(monkeypatch)
    with pytest.raises(CallGraphParseUnavailable):
        extract_file_call_graph(b"def f():\n    return 1\n", "x.py", "python")


def test_ensure_call_graph_does_not_poison_cache_on_parser_missing(tmp_path, monkeypatch):
    from code_intel._call_graph import ensure_call_graph

    proj = _project(tmp_path)
    _break_parser(monkeypatch)
    first = ensure_call_graph(proj)
    assert first["files"] == 0, first
    assert first["defs"] == 0 and first["calls"] == 0, first
    assert first["unparsed"] == 1, first
    assert "warning" in first, first

    monkeypatch.undo()
    second = ensure_call_graph(proj)
    assert second["unparsed"] == 0, second
    assert second["files"] == 1, second
    assert second["defs"] == 2 and second["calls"] == 1, second
    assert second["changed"] == 1, second

    third = ensure_call_graph(proj)
    assert third["changed"] == 0, third
    assert third["defs"] == 2 and third["calls"] == 1, third


def test_ensure_call_graph_heals_old_zero_edge_cache_without_marker(tmp_path, monkeypatch):
    from code_intel._call_graph import _connect, ensure_call_graph

    proj = _project(tmp_path)
    raw = (proj / "m.py").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    con = _connect(proj)
    try:
        # Altstand wie von 0.6.162/0.6.163 ohne Parser geschrieben: Datei-Digest
        # vorhanden, 0 defs/0 calls, kein parser_version-Marker.
        con.execute(
            "INSERT INTO files(path, sha256, mtime_ns, size) VALUES (?,?,?,?)",
            ("m.py", digest, 0, len(raw)),
        )
        con.execute("DELETE FROM meta WHERE key = 'parser_version'")
        con.commit()
    finally:
        con.close()

    stats = ensure_call_graph(proj)
    assert stats["files"] == 1, stats
    assert stats["defs"] == 2 and stats["calls"] == 1, stats
    assert stats["changed"] == 1, stats


def test_callers_of_reports_unparsed_index(tmp_path, monkeypatch):
    from code_intel._call_graph import callers_of

    proj = _project(tmp_path)
    _break_parser(monkeypatch)
    res = callers_of(proj, "helper")
    assert res["index"]["unparsed"] == 1, res["index"]
    assert res["direct"] == []


def test_repo_map_marks_call_graph_truncated_when_unparsed(tmp_path, monkeypatch):
    from code_intel.tools import repo_map

    proj = _project(tmp_path)
    _break_parser(monkeypatch)
    defs, calls, truncated = repo_map._load_call_graph_rows(proj, ["m.py"])
    assert truncated is True
    assert calls == {}
