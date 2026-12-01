"""Tests for code_dependency_graph — visual dependency graph."""

import json
import tempfile
from pathlib import Path

from code_intel.code_tools import code_dependency_graph_tool


def _make_project(files: dict) -> Path:
    tmp = Path(tempfile.mkdtemp())
    for rel_path, content in files.items():
        full = tmp / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content)
    return tmp


class TestCodeDependencyGraph:
    """Tests for code_dependency_graph_tool."""

    def test_mermaid_output(self):
        """Mermaid output contains graph directive and edges."""
        project = _make_project(
            {
                "a.py": "import b\n",
                "b.py": "import c\n",
                "c.py": "",
            }
        )
        result = code_dependency_graph_tool(str(project), format="mermaid")
        assert "graph LR" in result or "graph TD" in result
        assert "a.py" in result
        assert "b.py" in result
        assert "c.py" in result

    def test_mermaid_direction_td(self):
        """TD direction produces graph TD."""
        project = _make_project(
            {
                "a.py": "import b\n",
                "b.py": "",
            }
        )
        result = code_dependency_graph_tool(str(project), format="mermaid", direction="TD")
        assert "graph TD" in result

    def test_tree_output(self):
        """Tree output shows hierarchical structure."""
        project = _make_project(
            {
                "a.py": "import b\n",
                "b.py": "",
            }
        )
        result = code_dependency_graph_tool(str(project), format="tree")
        # Tree should show root nodes and their imports
        assert "a.py" in result or "b.py" in result
        assert len(result) > 10  # meaningful output

    def test_invalid_path(self):
        """Non-existent directory returns an error."""
        result = json.loads(code_dependency_graph_tool("/nonexistent/path"))
        assert "error" in result

    def test_empty_directory(self):
        """Empty directory returns an error."""
        tmp = Path(tempfile.mkdtemp())
        result = json.loads(code_dependency_graph_tool(str(tmp)))
        assert "error" in result

    def test_invalid_format(self):
        """Unknown format returns an error."""
        project = _make_project({"a.py": ""})
        result = json.loads(code_dependency_graph_tool(str(project), format="unknown"))
        assert "error" in result

    def test_module_level_flag(self):
        """module_level=True produces shorter labels."""
        project = _make_project(
            {
                "src/modules/a.py": "import b\n",
                "src/modules/b.py": "",
            }
        )
        result_full = code_dependency_graph_tool(str(project), format="mermaid", module_level=False)
        result_module = code_dependency_graph_tool(str(project), format="mermaid", module_level=True)
        # With module_level, full paths like src/modules/ should be shortened
        assert len(result_module) < len(result_full) or result_module != result_full


# ═══════════════════════════════════════════════════════════════════════
# format=json / format=panel (Runde-6-Befund 833cef71)
# ═══════════════════════════════════════════════════════════════════════


def _mini_project(tmp_path):
    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def test_json_format_returns_valid_json(tmp_path):
    """Der Agenten-Modus schickt format=json — roher Mermaid-Text ist für ihn
    unbrauchbar, ein Fehler ("Unknown format") erst recht."""
    project = _mini_project(tmp_path)
    payload = json.loads(code_dependency_graph_tool(str(project), format="json"))

    assert payload["path"] == str(project)
    assert isinstance(payload["edges"], list)
    assert payload["files"] >= 2


def test_json_format_contains_structured_edges(tmp_path):
    project = _mini_project(tmp_path)
    payload = json.loads(code_dependency_graph_tool(str(project), format="json"))

    assert all({"from", "to"} <= set(edge) for edge in payload["edges"])
    assert any(edge["to"].endswith("b.py") for edge in payload["edges"])


def test_json_format_keeps_the_mermaid_text(tmp_path):
    project = _mini_project(tmp_path)
    payload = json.loads(code_dependency_graph_tool(str(project), format="json"))
    assert "graph" in payload["mermaid"] or "flowchart" in payload["mermaid"]


def test_panel_format_is_accepted(tmp_path):
    """format=panel kam vorher als "Unknown format: panel" zurück, obwohl die
    Op den Parameter selbst deklariert."""
    project = _mini_project(tmp_path)
    result = code_dependency_graph_tool(str(project), format="panel")

    assert "Unknown format" not in result
    assert "Dependency Graph" in result


def test_unknown_format_mentions_the_valid_options(tmp_path):
    project = _mini_project(tmp_path)
    result = code_dependency_graph_tool(str(project), format="dot")
    assert "Unknown format" in result
    assert "json" in result and "mermaid" in result


def test_schema_offers_json_to_agents():
    """R8-03: format=json liefert valides JSON, war im Schema aber nicht waehlbar —
    ein Agent, der dem Schema folgt, bekam nur 'graph LR'-Prosa."""
    from code_intel.tools.graph_analysis import CODE_DEPENDENCY_GRAPH_SCHEMA

    enum = CODE_DEPENDENCY_GRAPH_SCHEMA["parameters"]["properties"]["format"]["enum"]
    assert set(enum) == {"mermaid", "tree", "json"}
