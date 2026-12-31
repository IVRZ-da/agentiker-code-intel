"""Tests fuer die code_meta-Ops ``projects`` und ``project`` (t03).

Deckt Schemas, Registrierung, op_meta-Konsistenz und das Handler-Verhalten ueber den
Fallback-Projektstore ab (kein echtes Git, keine echten Plan-/Session-Dateien).
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

status_mod = importlib.import_module("code_intel.projects_status")
projects_tool = importlib.import_module("code_intel.tools.projects_tool")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "search"))
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "callgraph"))
    monkeypatch.delenv("BUGHUNT_DATA_DIR", raising=False)
    monkeypatch.delenv("SCOUT_DATA_DIR", raising=False)
    monkeypatch.setenv("PLAN_FOLLOW_PLANS_DIR", str(tmp_path / "plans"))
    status_mod.reset_cache()
    yield
    status_mod.reset_cache()


def _write_projects(projects, active_id=None):
    path = status_mod.hermes_home() / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "projects": projects, "active_id": active_id}),
        encoding="utf-8",
    )
    return path


def _project(pid, slug, name, root: Path, *, archived=False):
    return {
        "id": pid, "slug": slug, "name": name, "description": None,
        "primary_path": str(root), "archived": archived, "created_at": 1,
        "folders": [{"path": str(root), "label": None, "is_primary": True, "added_at": 1}],
    }


def _loads(out: str) -> dict:
    return json.loads(out)


def test_schemas_und_registrierung():
    """t2 (0.6.176): code_projects/code_project sind DEPRECATED_TOOLS (nie in 30 Tagen
    genutzt) und ihre Ops aus den Dispatchern entfernt; Schemas bleiben fuer die
    Handler-Tests erhalten, op_meta ist sauber."""
    from code_intel import _register_ast_tools, _register_bughunt, namespaces as ns
    from code_intel.lsp.handlers import register_lsp_tools
    from code_intel.tools import op_meta

    assert projects_tool.CODE_PROJECTS_SCHEMA["name"] == "code_projects"
    assert projects_tool.CODE_PROJECTS_SCHEMA["parameters"]["required"] == []
    assert projects_tool.CODE_PROJECT_SCHEMA["name"] == "code_project"
    assert projects_tool.CODE_PROJECT_SCHEMA["parameters"]["required"] == ["query"]

    assert "code_projects" in __import__("code_intel").DEPRECATED_TOOLS
    assert "code_project" in __import__("code_intel").DEPRECATED_TOOLS

    ns.reset_catalog()
    catalog = ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)
    assert "code_projects" not in catalog and "code_project" not in catalog
    assert op_meta.validate_against(catalog) == []

    specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}
    enum = specs["code_meta"]["schema"]["parameters"]["properties"]["op"]["enum"]
    assert "projects" not in enum and "project" not in enum
    assert "projects" not in ns.GROUPS["code_meta"]["ops"]
    assert "project" not in ns.GROUPS["code_meta"]["ops"]


def test_projects_liste_und_filter(tmp_path):
    r1, r2, r3 = tmp_path / "alpha", tmp_path / "beta", tmp_path / "gamma"
    for root in (r1, r2, r3):
        root.mkdir()
    (r1 / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    _write_projects([
        _project("p_1", "alpha", "Alpha", r1),
        _project("p_2", "beta", "Beta", r2),
        _project("p_3", "gamma", "Gamma", r3, archived=True),
    ], active_id="p_2")

    data = _loads(projects_tool.code_projects_tool())
    assert data["status"] == "ok"
    assert data["total"] == 2 and data["count"] == 2
    assert data["active_slug"] == "beta"
    by_slug = {p["slug"]: p for p in data["projects"]}
    assert by_slug["alpha"]["version"] == "1.0.0"
    assert by_slug["beta"]["active"] is True
    assert by_slug["alpha"]["active"] is False
    assert by_slug["alpha"]["path"] == str(r1)
    for key in ("name", "archived", "branch", "dirty", "languages", "index_mb",
                "plans_open", "findings_open"):
        assert key in by_slug["alpha"]

    filtered = _loads(projects_tool.code_projects_tool(query="alp"))
    assert filtered["matched"] == 1
    assert [p["slug"] for p in filtered["projects"]] == ["alpha"]

    by_path = _loads(projects_tool.code_projects_tool(query=str(r2)))
    assert [p["slug"] for p in by_path["projects"]] == ["beta"]

    limited = _loads(projects_tool.code_projects_tool(max_results=1))
    assert limited["count"] == 1 and limited["matched"] == 2 and limited["truncated"] is True

    clamped = _loads(projects_tool.code_projects_tool(max_results=0))
    assert clamped["count"] == 1

    fallback = _loads(projects_tool.code_projects_tool(max_results="quatsch"))
    assert fallback["count"] == 2


def test_projects_liste_leer():
    data = _loads(projects_tool.code_projects_tool())
    assert data["status"] == "ok"
    assert data["total"] == 0 and data["count"] == 0
    assert data["projects"] == []


def test_projects_liste_fehler_wird_gemeldet(monkeypatch, tmp_path):
    def boom(**kwargs):
        raise RuntimeError("kaputt")
    monkeypatch.setattr(status_mod, "build_projects_status", boom)
    data = _loads(projects_tool.code_projects_tool())
    assert data["status"] == "error"
    assert "kaputt" in data.get("error", "")


def test_project_detail_per_slug_name_und_pfad(tmp_path):
    root = tmp_path / "alpha"
    (root / "sub").mkdir(parents=True)
    (root / "VERSION").write_text("3.2.1\n", encoding="utf-8")
    _write_projects([
        _project("p_1", "alpha", "Alpha-Projekt", root),
        _project("p_2", "beta", "Beta", tmp_path),
    ], active_id="p_1")

    for query in ("p_1", "alpha", "ALPHA", "Alpha-Projekt", "alpha-projekt", str(root / "sub")):
        data = _loads(projects_tool.code_project_tool(query=query))
        assert data["status"] == "ok", (query, data)
        assert data["project"]["slug"] == "alpha"
        assert data["project"]["active"] is True
        assert data["backend"] == "fallback"
        assert data["project"]["version"] == {"value": "3.2.1", "source": "VERSION"}

    partial = _loads(projects_tool.code_project_tool(query="Projekt"))
    assert partial["project"]["slug"] == "alpha"


def test_project_detail_fehlerfaelle(tmp_path):
    root = tmp_path / "alpha"
    root.mkdir()
    _write_projects([_project("p_1", "alpha", "Alpha", root)])

    empty = _loads(projects_tool.code_project_tool(query="  "))
    assert empty["status"] == "error"
    assert "query" in empty.get("error", "")

    missing = _loads(projects_tool.code_project_tool(query="gibts-nicht"))
    assert missing["status"] == "error"
    assert "nicht gefunden" in missing.get("error", "")
    assert "alpha" in missing.get("error", "")


def test_project_bei_bridge_oder_status_fehler(monkeypatch):
    def boom():
        raise RuntimeError("bridge kaputt")
    monkeypatch.setattr(status_mod, "_load_bridge", boom)
    data = _loads(projects_tool.code_project_tool(query="alpha"))
    assert data["status"] == "error" and "bridge kaputt" in data.get("error", "")

    monkeypatch.undo()

    def status_boom(*args, **kwargs):
        raise RuntimeError("status kaputt")
    monkeypatch.setattr(status_mod, "_load_bridge", lambda: type("B", (), {
        "get_project": staticmethod(lambda q: {"id": "p_1", "slug": "alpha", "name": "Alpha",
                                               "folders": [], "primary_path": None}),
        "get_active_id": staticmethod(lambda: None),
        "backend_info": staticmethod(lambda: {"backend": "fallback"}),
        "list_projects": staticmethod(lambda include_archived=False: []),
    })())
    monkeypatch.setattr(status_mod, "project_status", status_boom)
    data = _loads(projects_tool.code_project_tool(query="alpha"))
    assert data["status"] == "error" and "status kaputt" in data.get("error", "")


def test_handle_funktionen(tmp_path):
    root = tmp_path / "alpha"
    root.mkdir()
    _write_projects([_project("p_1", "alpha", "Alpha", root)])

    listed = _loads(projects_tool._handle_code_projects({"query": "alpha", "max_results": 5}))
    assert listed["status"] == "ok" and listed["count"] == 1

    detail = _loads(projects_tool._handle_code_project({"query": "alpha"}))
    assert detail["status"] == "ok" and detail["project"]["slug"] == "alpha"


def test_project_action_create_und_use(tmp_path):
    root = tmp_path / "neu"
    root.mkdir()
    created = _loads(projects_tool.code_project_tool(query="Mein Tool", action="create", path=str(root)))
    assert created["status"] == "ok" and created["created"] is True
    assert created["project"]["slug"] == "mein-tool"

    listed = _loads(projects_tool.code_projects_tool(query="mein-tool"))
    assert listed["count"] == 1

    used = _loads(projects_tool.code_project_tool(query="mein-tool", action="use"))
    assert used["status"] == "ok" and used["active"] is True

    detail = _loads(projects_tool.code_project_tool(query="mein-tool"))
    assert detail["status"] == "ok"
    assert detail["project"]["active"] is True

    handled = _loads(projects_tool._handle_code_project({
        "query": "mein-tool", "action": "use",
    }))
    assert handled["status"] == "ok"


def test_project_action_fehler(tmp_path):
    root = tmp_path / "d"
    root.mkdir()

    no_path = _loads(projects_tool.code_project_tool(query="Ohne Pfad", action="create"))
    assert no_path["status"] == "error" and "Ordner" in no_path["error"]

    no_name = _loads(projects_tool.code_project_tool(query="", action="create", path=str(root)))
    assert no_name["status"] == "error" and "query" in no_name["error"]

    _loads(projects_tool.code_project_tool(query="Eins", action="create", path=str(root)))
    duplicate = _loads(projects_tool.code_project_tool(query="Zwei", action="create", path=str(root)))
    assert duplicate["status"] == "error" and "eins" in duplicate["error"]

    unknown = _loads(projects_tool.code_project_tool(query="gibts-nicht", action="use"))
    assert unknown["status"] == "error" and "nicht gefunden" in unknown["error"]

    no_use_name = _loads(projects_tool.code_project_tool(query="", action="use"))
    assert no_use_name["status"] == "error"

    bad_action = _loads(projects_tool.code_project_tool(query="x", action="loeschen"))
    assert bad_action["status"] == "error" and "action" in bad_action["error"]


def test_project_action_discover(tmp_path):
    dev = tmp_path / "dev"
    (dev / "repo-x" / ".git").mkdir(parents=True)

    data = _loads(projects_tool.code_project_tool(query="egal", action="discover", path=str(dev)))
    assert data["status"] == "ok"
    assert data["count"] == 1
    assert data["candidates"][0]["name"] == "repo-x"
    assert data["candidates"][0]["already_registered"] is False

    created = _loads(projects_tool.code_project_tool(
        query="Repo X", action="create", path=str(dev / "repo-x"),
    ))
    assert created["status"] == "ok"

    again = _loads(projects_tool.code_project_tool(query="egal", action="discover", path=str(dev)))
    assert again["candidates"][0]["already_registered"] is True


def test_project_action_cleanup(tmp_path):
    search_dir = status_mod._search_dir()
    search_dir.mkdir(parents=True, exist_ok=True)
    orphan = search_dir / "search_deadbeef0000.db"
    orphan.write_text("x", encoding="utf-8")

    preview = _loads(projects_tool.code_project_tool(query="", action="cleanup"))
    assert preview["status"] == "ok"
    assert preview["dry_run"] is True
    assert preview["count"] == 1
    assert orphan.exists()

    done = _loads(projects_tool.code_project_tool(query="", action="cleanup", dry_run=False))
    assert done["status"] == "ok"
    assert done["dry_run"] is False
    assert done["deleted"] == 1
    assert not orphan.exists()

    handled = _loads(projects_tool._handle_code_project({
        "query": "", "action": "cleanup", "dry_run": False,
    }))
    assert handled["status"] == "ok"


def test_active_project_path(monkeypatch, tmp_path):
    bridge = sys.modules["code_intel.projects_bridge"] if "code_intel.projects_bridge" in sys.modules else None
    if bridge is None:
        bridge = importlib.import_module("code_intel.projects_bridge")
    root = tmp_path / "proj"
    root.mkdir()
    other = tmp_path / "other"
    other.mkdir()

    monkeypatch.setattr(bridge, "active_project", lambda: {
        "id": "p1", "primary_path": str(root),
        "folders": [{"path": str(root), "is_primary": True}],
    })
    assert bridge.active_project_path() == str(root)

    monkeypatch.setattr(bridge, "active_project", lambda: None)
    assert bridge.active_project_path() == ""

    monkeypatch.setattr(bridge, "active_project", lambda: {
        "primary_path": str(tmp_path / "weg"), "folders": [],
    })
    assert bridge.active_project_path() == ""

    monkeypatch.setattr(bridge, "active_project", lambda: {
        "primary_path": None,
        "folders": [{"path": str(tmp_path / "missing")}, {"path": str(other)}],
    })
    assert bridge.active_project_path() == str(other)
