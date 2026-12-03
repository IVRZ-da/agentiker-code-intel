"""``format`` bei ``op=dependency_graph``: Ausgabemodus vs. Op-Parameter (R9C-02).

Der Dispatcher lässt ``format`` an die Op durch, wenn die Op den Namen selbst
deklariert (``mermaid|tree|json|panel``). Diese Tests nageln alle vier Wege
fest — inklusive des früheren Fehlers „Unknown format: json“ (Runde-6-Befund
833cef71), der Agenten statt Daten ein Bild lieferte.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel._fmt import set_output_mode  # noqa: E402
from code_intel.tools.graph_analysis import code_dependency_graph_tool  # noqa: E402


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("import os\nfrom b import thing\n", "utf-8")
    (tmp_path / "b.py").write_text("thing = 1\n", "utf-8")
    return tmp_path


@pytest.fixture(autouse=True)
def json_mode():
    set_output_mode("json")
    yield
    set_output_mode("panel")


def test_json_is_a_graph_not_a_picture(project):
    data = json.loads(code_dependency_graph_tool(str(project), format="json"))
    assert data["files"] >= 2
    assert data["edges"], "JSON-Antwort ohne Kanten"
    assert "mermaid" in data


def test_mermaid_stays_available(project):
    out = code_dependency_graph_tool(str(project), format="mermaid")
    assert out.lstrip().startswith(("graph", "flowchart"))


def test_tree_stays_available(project):
    out = code_dependency_graph_tool(str(project), format="tree")
    assert "a.py" in out


def test_panel_returns_the_envelope(project):
    data = json.loads(code_dependency_graph_tool(str(project), format="panel"))
    assert data["status"] == "ok"
    assert data["files"] >= 2


def test_unknown_format_is_an_error_not_a_fallback(project):
    data = json.loads(code_dependency_graph_tool(str(project), format="bogus"))
    assert data["status"] == "error"
    assert "Unknown format" in data["error"]


def test_missing_path_is_an_error(tmp_path):
    data = json.loads(code_dependency_graph_tool(str(tmp_path / "nope"), format="json"))
    assert data["status"] == "error"
