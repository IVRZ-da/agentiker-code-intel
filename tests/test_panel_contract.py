"""Vertrag je Op: Berichte sind modusabhängig, Ketten sind es nie (Befund 9059f012).

Zwei Ebenen:

1. **Struktur** (vollständig, alle betroffenen Ops): Die Berichts-Ops geben per
   ``fmt_report`` zurück, die Ketten-Ops per ``fmt_json``. Das prüft die
   Vollständigkeit — ein neuer ``fmt_json``-Return in einem Bericht fällt auf.
2. **Verhalten** (Stichproben, gegen das echte ``_fmt``): ``format=panel``
   liefert kein JSON, ``format=json`` liefert valides JSON.

Warum die Strukturprüfung nötig ist: Der conftest-Mock macht aus jedem
Formatter JSON, damit Tests parsen können. Verhaltenstests gegen den Mock
könnten den Panel-Pfad also gar nicht sehen.
"""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

#: (Datei, Funktion) -> die Ausgabe geht an den Aufrufer, darf ein Panel sein.
REPORT_OPS = {
    ("tools/export.py", "code_export_tool"),
    ("tools/metrics.py", "code_metrics_tool"),
    ("tools/unused.py", "code_unused_finder_tool"),
    ("tools/duplicates_extractor.py", "code_duplicates_tool"),
    ("tools/graph_analysis.py", "code_hot_paths_tool"),
    ("tools/graph_analysis.py", "code_cycle_detector_tool"),
    ("tools/impact.py", "code_blast_radius_tool"),
    ("tools/impact.py", "code_pr_impact_tool"),
}

#: (Datei, Funktion) -> die Ausgabe wird weitergeparst, muss JSON bleiben.
CHAIN_OPS = {
    ("tools/capsule.py", "code_capsule_tool"),
    ("tools/complexity.py", "code_complexity_tool"),
    ("tools/impact.py", "code_impact_tool"),
    ("tools/search_by_error.py", "code_search_by_error_tool"),
}


def _returned_call_names(file_path: str, function_name: str) -> set[str]:
    """Namen aller Funktionen, die ``function_name`` direkt zurückgibt."""
    tree = ast.parse((PLUGIN_ROOT / file_path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            names = set()
            for child in ast.walk(node):
                if isinstance(child, ast.Return) and isinstance(child.value, ast.Call):
                    func = child.value.func
                    if isinstance(func, ast.Name):
                        names.add(func.id)
                    elif isinstance(func, ast.Attribute):
                        names.add(func.attr)
            return names
    raise AssertionError(f"{file_path}: Funktion {function_name} nicht gefunden")


# =============================================================================
# Struktur: vollständig
# =============================================================================


@pytest.mark.parametrize("file_path,function_name", sorted(REPORT_OPS))
def test_report_op_uses_fmt_report(file_path, function_name):
    returned = _returned_call_names(file_path, function_name)
    assert "fmt_report" in returned, (
        f"{function_name} gibt kein fmt_report zurück — format=panel bliebe dort "
        f"wirkungslos (gefunden: {sorted(returned)})"
    )


@pytest.mark.parametrize("file_path,function_name", sorted(CHAIN_OPS))
def test_chain_op_never_uses_fmt_report(file_path, function_name):
    """Eine Kette mit Panel-Zweig bricht das json.loads des Aufrufers."""
    source = (PLUGIN_ROOT / file_path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            body = ast.dump(node)
            assert "fmt_report" not in body, (
                f"{function_name} ist eine Kette und darf fmt_report nicht nutzen"
            )
            return
    raise AssertionError(f"{file_path}: Funktion {function_name} nicht gefunden")


def test_overview_is_mode_aware_already():
    """overview hatte den json_mode-Zweig schon vor dieser Runde."""
    source = (PLUGIN_ROOT / "tools/overview.py").read_text(encoding="utf-8")
    assert "if json_mode():" in source


# =============================================================================
# Verhalten: Stichproben gegen das echte _fmt
# =============================================================================


@pytest.fixture(scope="module")
def real_fmt():
    src = PLUGIN_ROOT / "_fmt.py"
    spec = importlib.util.spec_from_file_location("_panel_real_fmt", src)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def real_reports(real_fmt, monkeypatch):
    """Patcht die Tool-Module auf das echte fmt_report (statt des conftest-Mocks)."""
    import code_intel.tools.export as export_mod
    import code_intel.tools.graph_analysis as graph_mod
    import code_intel.tools.metrics as metrics_mod

    for module in (export_mod, graph_mod, metrics_mod):
        monkeypatch.setattr(module, "fmt_report", real_fmt.fmt_report)
    return real_fmt


def _project(tmp_path):
    (tmp_path / "a.py").write_text(
        "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha()\n",
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text("from a import beta\n\nbeta()\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("op", ["export", "metrics", "hot_paths"])
def test_report_op_returns_a_panel_in_panel_mode(real_reports, tmp_path, op):
    """Der Pfad, den format=panel verspricht — vorher kam hier immer JSON."""
    from code_intel.tools.export import code_export_tool
    from code_intel.tools.graph_analysis import code_hot_paths_tool
    from code_intel.tools.metrics import code_metrics_tool

    functions = {"export": code_export_tool, "metrics": code_metrics_tool, "hot_paths": code_hot_paths_tool}
    project = _project(tmp_path)

    token = real_reports.set_output_mode("panel")
    try:
        output = functions[op](str(project))
    finally:
        real_reports.reset_output_mode(token)

    assert not output.lstrip().startswith("{"), f"{op} lieferte im Panel-Modus JSON"


@pytest.mark.parametrize("op", ["export", "metrics", "hot_paths"])
def test_report_op_returns_json_in_json_mode(real_reports, tmp_path, op):
    from code_intel.tools.export import code_export_tool
    from code_intel.tools.graph_analysis import code_hot_paths_tool
    from code_intel.tools.metrics import code_metrics_tool

    functions = {"export": code_export_tool, "metrics": code_metrics_tool, "hot_paths": code_hot_paths_tool}
    project = _project(tmp_path)

    token = real_reports.set_output_mode("json")
    try:
        output = functions[op](str(project))
    finally:
        real_reports.reset_output_mode(token)

    assert isinstance(json.loads(output), dict)
