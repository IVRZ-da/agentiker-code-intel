"""P2/t10: Import-Graph — nur Laufzeit-Importe zaehlen als Kanten.

Deferred Imports (in Funktionen) und ``if TYPE_CHECKING:``-Bloecke sind keine
Laufzeitkanten; vorher entstand daraus in code_intel ein 70-Datei-SCC.
"""

from __future__ import annotations

import json

from code_intel._import_graph import ImportGraph, parse_imports_in_file


def _graph(root):
    g = ImportGraph(str(root))
    g.scan(depth=3)
    g.parse_all()
    return g


def test_deferred_import_is_not_an_edge(tmp_path):
    (tmp_path / "a.py").write_text(
        "def run():\n    import b\n    return b.VALUE\n", encoding="utf-8"
    )
    (tmp_path / "b.py").write_text(
        "import a\n\nVALUE = 1\n", encoding="utf-8"
    )
    assert "b" not in parse_imports_in_file(str(tmp_path / "a.py"))
    assert _graph(tmp_path).find_cycles() == []


def test_type_checking_import_is_not_an_edge(tmp_path):
    (tmp_path / "a.py").write_text(
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n    from b import Thing\n",
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text(
        "from a import TYPE_CHECKING\n", encoding="utf-8"
    )
    imports = parse_imports_in_file(str(tmp_path / "a.py"))
    assert all("b" not in i for i in imports), imports
    assert _graph(tmp_path).find_cycles() == []


def test_module_level_cycle_still_detected(tmp_path):
    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("import a\n", encoding="utf-8")
    cycles = _graph(tmp_path).find_cycles()
    assert len(cycles) == 1 and len(cycles[0]) == 2, cycles


def test_dependency_risk_has_no_cycle_factor_for_deferred_imports(tmp_path):
    from code_intel.tools.export import code_dependency_risk_tool

    (tmp_path / "a.py").write_text(
        "def run():\n    import b\n    return b.VALUE\n", encoding="utf-8"
    )
    (tmp_path / "b.py").write_text("import a\n\nVALUE = 1\n", encoding="utf-8")
    raw = code_dependency_risk_tool(str(tmp_path))
    start = raw.find("{")
    # fmt_ok liefert Panel/Text; Faktoren ueber den JSON-Pfad pruefen falls vorhanden
    if start >= 0:
        data = json.loads(raw[start:])
        factors = [f["factor"] for f in data.get("factors", [])]
    else:
        factors = [] if "cyclic_dependencies" not in raw else ["cyclic_dependencies"]
    assert "cyclic_dependencies" not in factors
