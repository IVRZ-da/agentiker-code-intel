"""Tests fuer die Projekt-Routen der Dashboard-API (GET /projects, GET /projects/{slug})."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "search"))
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "callgraph"))
    monkeypatch.delenv("BUGHUNT_DATA_DIR", raising=False)
    monkeypatch.delenv("SCOUT_DATA_DIR", raising=False)
    monkeypatch.setenv("PLAN_FOLLOW_PLANS_DIR", str(tmp_path / "plans"))
    monkeypatch.setenv("PLUGIN_USAGE_LOG", str(tmp_path / "usage.jsonl"))
    spec = importlib.util.spec_from_file_location(
        "code_intel_dashboard_api_projects_under_test", PLUGIN_DIR / "dashboard" / "plugin_api.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    module._settings.reset_cache()
    module._projects_status.reset_cache()
    app = FastAPI()
    app.include_router(module.router)
    yield {"module": module, "client": TestClient(app), "home": tmp_path}
    module._projects_status.reset_cache()


def _write_projects(home: Path, projects, active_id=None):
    path = home / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "projects": projects, "active_id": active_id}), encoding="utf-8")


def _project(pid, slug, name, root: Path, archived=False):
    return {
        "id": pid, "slug": slug, "name": name, "description": None,
        "primary_path": str(root), "archived": archived, "created_at": 1,
        "folders": [{"path": str(root), "label": None, "is_primary": True, "added_at": 1}],
    }


def test_projects_leer(api):
    resp = api["client"].get("/projects")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["projects"] == []
    assert data["active_slug"] is None
    assert data["version"] == (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()


def test_projects_liste_mit_projekten(api):
    home = api["home"]
    r1, r2 = home / "alpha", home / "beta"
    r1.mkdir()
    r2.mkdir()
    (r1 / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    _write_projects(home, [
        _project("p_1", "alpha", "Alpha", r1),
        _project("p_2", "beta", "Beta", r2),
    ], active_id="p_2")

    data = api["client"].get("/projects").json()
    assert data["count"] == 2
    assert data["active_slug"] == "beta"
    by_slug = {p["slug"]: p for p in data["projects"]}
    assert by_slug["alpha"]["version"] == "1.2.3"
    assert by_slug["alpha"]["path"] == str(r1)
    assert by_slug["alpha"]["folders"] == [str(r1)]
    assert by_slug["beta"]["active"] is True
    assert by_slug["alpha"]["active"] is False
    for key in ("id", "name", "archived", "branch", "dirty", "languages", "index_mb",
                "plans_open", "findings_open"):
        assert key in by_slug["alpha"]


def test_project_detail_per_slug_und_id(api):
    home = api["home"]
    root = home / "alpha"
    root.mkdir()
    (root / "VERSION").write_text("3.2.1\n", encoding="utf-8")
    _write_projects(home, [_project("p_1", "alpha", "Alpha", root)], active_id="p_1")

    for token in ("alpha", "p_1"):
        resp = api["client"].get(f"/projects/{token}")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["project"]["slug"] == "alpha"
        assert data["project"]["active"] is True
        assert data["project"]["version"] == {"value": "3.2.1", "source": "VERSION"}
        assert data["backend"] == "fallback"
        assert data["version"] == (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()
        assert "git" in data["project"] and "index" in data["project"]


def test_project_detail_unbekannt_404(api):
    home = api["home"]
    home.mkdir(exist_ok=True)
    _write_projects(home, [])
    resp = api["client"].get("/projects/gibts-nicht")
    assert resp.status_code == 404
    assert "nicht gefunden" in resp.json()["detail"]


def _fake_status(slug: str) -> dict:
    return {
        "id": f"p_{slug}", "slug": slug, "name": slug.title(), "active": False,
        "archived": False, "primary_path": f"/tmp/{slug}", "folders": [f"/tmp/{slug}"],
        "git": {}, "version": {"value": None, "source": None}, "stack": {},
        "plans": {"total": 0, "open": 0}, "bughunt": {"sessions": 0, "findings": 0, "open_findings": 0},
        "cache_mb": 0.0,
    }


def test_projects_liste_isoliert_kaputtes_projekt(api):
    home = api["home"]
    for name in ("gut", "kaputt"):
        (home / name).mkdir()
    _write_projects(home, [
        _project("p_1", "gut", "Gut", home / "gut"),
        _project("p_2", "kaputt", "Kaputt", home / "kaputt"),
    ], active_id="p_1")
    module = api["module"]

    def boom(**kwargs):
        raise RuntimeError("aggregator kaputt")

    def only_good(project, **kwargs):
        if project["slug"] == "kaputt":
            raise RuntimeError("projekt kaputt")
        st = _fake_status("gut")
        st["active"] = True
        return st

    module._projects_status.build_projects_status = boom
    module._projects_status.project_status = only_good

    data = api["client"].get("/projects").json()
    assert data["count"] == 1
    assert [p["slug"] for p in data["projects"]] == ["gut"]
    assert data["active_slug"] == "gut"


def test_projects_liste_bridge_kaputt_liefert_leer(api):
    module = api["module"]

    def boom(**kwargs):
        raise RuntimeError("aggregator kaputt")

    def bridge_boom(**kwargs):
        raise RuntimeError("bridge kaputt")

    module._projects_status.build_projects_status = boom
    module._projects_bridge.list_projects = bridge_boom
    resp = api["client"].get("/projects")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0 and data["projects"] == [] and data["active_slug"] is None


def test_project_detail_bridge_fehler_500(api):
    module = api["module"]

    def boom(token):
        raise RuntimeError("register kaputt")

    module._projects_bridge.get_project = boom
    resp = api["client"].get("/projects/alpha")
    assert resp.status_code == 500
    assert "register kaputt" in resp.json()["detail"]


def test_post_projects_anlegen_use_und_validierung(api):
    home = api["home"]
    root = home / "proj"
    root.mkdir()

    resp = api["client"].post("/projects", json={"name": "Mein Projekt", "path": str(root)})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True
    assert data["project"]["slug"] == "mein-projekt"
    project_id = data["project"]["id"]

    duplicate = api["client"].post("/projects", json={"name": "Noch eins", "path": str(root)})
    assert duplicate.status_code == 409
    assert "mein-projekt" in duplicate.json()["detail"]

    empty = api["client"].post("/projects", json={"name": "  ", "path": str(root)})
    assert empty.status_code == 400

    without_path = api["client"].post("/projects", json={"name": "Ohne Pfad"})
    assert without_path.status_code == 400

    bad_path = api["client"].post("/projects", json={"name": "Falsch", "path": str(home / "fehlt")})
    assert bad_path.status_code == 400

    use = api["client"].post("/projects/mein-projekt/use")
    assert use.status_code == 200
    assert use.json()["ok"] is True
    assert use.json()["active_id"] == project_id

    missing = api["client"].post("/projects/gibts-nicht/use")
    assert missing.status_code == 404

    listing = api["client"].get("/projects").json()
    assert listing["count"] == 1
    assert listing["active_slug"] == "mein-projekt"


def test_get_projects_discover_nicht_von_slug_verschluckt(api):
    home = api["home"]
    dev = home / "dev"
    (dev / "repo" / ".git").mkdir(parents=True)
    resp = api["client"].get("/projects/discover", params={"roots": str(dev)})
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["candidates"][0]["name"] == "repo"
    assert data["error"] is None


def test_post_projects_cleanup_dry_run_und_delete(api):
    home = api["home"]
    search = home / "search"
    search.mkdir(parents=True, exist_ok=True)
    orphan = search / "search_cafebabe0000.db"
    orphan.write_text("x", encoding="utf-8")

    preview = api["client"].post("/projects/cleanup", json={})
    assert preview.status_code == 200
    data = preview.json()
    assert data["dry_run"] is True and data["count"] == 1
    assert orphan.exists()

    done = api["client"].post("/projects/cleanup", json={"dry_run": False})
    assert done.status_code == 200
    assert done.json()["deleted"] == 1
    assert not orphan.exists()

    no_body = api["client"].post("/projects/cleanup")
    assert no_body.status_code == 200
    assert no_body.json()["dry_run"] is True
