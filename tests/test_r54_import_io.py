"""Runde 54, Welle 1 — R54-08: Import-Graph cacht unlesbare Datei als 0 Kanten.

Vorher lieferte ``parse_imports_in_file`` bei einem Lesefehler ``[]``; der
Graph persistierte die Datei mit 0 Kanten, und der mtime-basierte Stale-Check
sah danach nie eine Aenderung (chmod aendert die mtime nicht).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


def _skip_if_root():
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root ignoriert chmod 000")


def test_unreadable_file_raises_instead_of_zero_edges(tmp_path):
    _skip_if_root()
    from code_intel._import_graph import ImportGraph, ImportParseUnavailable

    proj = tmp_path / "proj"
    proj.mkdir()
    target = proj / "a.py"
    target.write_text("import os\nimport json\n", encoding="utf-8")
    (proj / "b.py").write_text("import a\n", encoding="utf-8")
    target.chmod(0)
    try:
        with pytest.raises(ImportParseUnavailable):
            ImportGraph.for_project(str(proj), str(tmp_path / "g.db"), depth=2, force_rescan=True)
    finally:
        target.chmod(0o644)

    graph = ImportGraph.for_project(str(proj), str(tmp_path / "g.db"), depth=2, force_rescan=False)
    edges = {Path(k).name: [Path(x).name for x in v] for k, v in graph.graph.items()}
    assert Path(tmp_path / "g.db").exists()
    assert any("b.py" == k for k in edges), edges
    assert edges.get("b.py"), edges


def test_unreadable_file_does_not_overwrite_existing_graph(tmp_path):
    _skip_if_root()
    from code_intel._import_graph import ImportGraph, ImportParseUnavailable

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.py").write_text("import b\n", encoding="utf-8")
    (proj / "b.py").write_text("import a\n", encoding="utf-8")
    db = tmp_path / "g.db"
    g1 = ImportGraph.for_project(str(proj), str(db), depth=2, force_rescan=True)
    before = {k: sorted(v) for k, v in g1.graph.items()}
    assert before and any(v for v in before.values())

    (proj / "a.py").chmod(0)
    try:
        with pytest.raises(ImportParseUnavailable):
            ImportGraph.for_project(str(proj), str(db), depth=2, force_rescan=True)
    finally:
        (proj / "a.py").chmod(0o644)

    g2 = ImportGraph.load(str(db), str(proj))
    assert g2 is not None
    assert {k: sorted(v) for k, v in g2.graph.items()} == before


def test_parse_imports_in_file_raises_on_unreadable(tmp_path):
    _skip_if_root()
    from code_intel._import_graph import ImportParseUnavailable, parse_imports_in_file

    target = tmp_path / "b.py"
    target.write_text("import sys\n", encoding="utf-8")
    target.chmod(0)
    try:
        with pytest.raises(ImportParseUnavailable):
            parse_imports_in_file(str(target))
    finally:
        target.chmod(0o644)
