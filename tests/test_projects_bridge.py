"""Tests fuer die Projekt-Bridge (``code_intel.projects_bridge``, t01).

Deckt den gemeinsamen Rueckgabe-Vertrag ueber beide Backends ab:
- Hermes-Backend (``hermes_cli.projects_db``) mit injiziertem Fake-Modul
- Fallback-JSON unter ``$HERMES_HOME/plugin-data/agentiker-code-intel/projects/projects.json``
- Leerer Zustand, kaputte Dateien, Fehler im Hermes-Aufruf (nie eine Exception nach aussen)
- Standalone-Ladbarkeit per ``spec_from_file_location`` (wie dashboard/plugin_api._load_module)
"""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

bridge = importlib.import_module("code_intel.projects_bridge")


class FakeProject:
    """Minimales Gegenstueck zu hermes_cli.projects_db.Project."""

    def __init__(self, raw):
        self._raw = raw

    def to_dict(self):
        return dict(self._raw)


def _raw_project(pid="p_1", slug="alpha", name="Alpha", *, archived=False, folders=None, **extra):
    record = {
        "id": pid,
        "slug": slug,
        "name": name,
        "description": None,
        "icon": None,
        "color": None,
        "board_slug": None,
        "primary_path": None,
        "archived": archived,
        "created_at": 100,
        "folders": folders if folders is not None else [],
    }
    record.update(extra)
    return record


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "hermes-home"
    h.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(h))
    return h


@pytest.fixture()
def fallback_file(home):
    path = home / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _write_fallback(path: Path, data) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def _install_fake_hermes(monkeypatch, *, projects=None, by_token=None, by_path=None,
                         active_id=None, fail=None):
    """Fake-Modul ``hermes_cli.projects_db`` in sys.modules haengen; Aufrufe protokollieren."""
    calls = {"connect": [], "list": [], "get": [], "path": [], "active": []}

    @contextlib.contextmanager
    def connect_closing(db_path=None):
        calls["connect"].append(str(db_path))
        if fail == "connect":
            raise RuntimeError("connect kaputt")
        yield object()

    def _maybe_fail(which):
        if fail == which:
            raise RuntimeError(f"{which} kaputt")

    def list_projects(conn, include_archived=False):
        calls["list"].append(bool(include_archived))
        _maybe_fail("list")
        return list(projects or [])

    def get_project(conn, token):
        calls["get"].append(token)
        _maybe_fail("get")
        return (by_token or {}).get(token)

    def project_for_path(conn, path, include_archived=False):
        calls["path"].append((path, bool(include_archived)))
        _maybe_fail("path")
        return by_path

    def get_active_id(conn):
        calls["active"].append(True)
        _maybe_fail("active")
        return active_id

    mod = types.ModuleType("hermes_cli.projects_db")
    mod.connect_closing = connect_closing
    mod.list_projects = list_projects
    mod.get_project = get_project
    mod.project_for_path = project_for_path
    mod.get_active_id = get_active_id
    monkeypatch.setitem(sys.modules, "hermes_cli.projects_db", mod)
    monkeypatch.setattr(sys.modules["hermes_cli"], "projects_db", mod, raising=False)
    return mod, calls


def _touch_db(home: Path) -> Path:
    db = home / "projects.db"
    db.write_bytes(b"")
    return db


# ─── Pfade und Backend-Erkennung ────────────────────────────────────────────


def test_hermes_home_env_und_default(home, monkeypatch):
    assert bridge.hermes_home() == home
    assert bridge.projects_db_path() == home / "projects.db"
    assert bridge.fallback_store_path() == (
        home / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    )
    monkeypatch.delenv("HERMES_HOME", raising=False)
    assert bridge.hermes_home() == Path.home() / ".hermes"


def test_backend_info_none_ohne_hermes_und_ohne_datei(home):
    info = bridge.backend_info()
    assert info["backend"] == "none"
    assert info["db_path"] == str(home / "projects.db")
    assert info["fallback_path"] == str(
        home / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    )


def test_backend_info_fallback_wenn_json_existiert(fallback_file, home):
    _write_fallback(fallback_file, {"projects": [], "active_id": None})
    assert bridge.backend_info()["backend"] == "fallback"


def test_backend_info_hermes_wenn_modul_importierbar(home, monkeypatch):
    _install_fake_hermes(monkeypatch)
    assert bridge.backend_info()["backend"] == "hermes"


def test_modul_ohne_vollstaendige_api_gilt_nicht_als_backend(home, monkeypatch):
    mod = types.ModuleType("hermes_cli.projects_db")
    mod.list_projects = lambda conn, include_archived=False: []
    monkeypatch.setitem(sys.modules, "hermes_cli.projects_db", mod)
    assert bridge.backend_info()["backend"] == "none"
    assert bridge.list_projects() == []


def test_leerer_zustand_ergibt_leere_liste(home):
    assert bridge.list_projects() == []
    assert bridge.get_project("egal") is None
    assert bridge.project_for_path("/tmp/irgendwas") is None
    assert bridge.get_active_id() is None
    assert bridge.active_project() is None


def test_standalone_ladbar_wie_plugin_api_load_module(home):
    path = PLUGIN_DIR / "projects_bridge.py"
    spec = importlib.util.spec_from_file_location("code_intel_projects_bridge_standalone", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.list_projects() == []
    assert module.backend_info()["backend"] == "none"


# ─── Fallback-JSON ──────────────────────────────────────────────────────────


def _fallback_payload(root: Path):
    return {
        "version": 1,
        "projects": [
            _raw_project(
                "p_a", "alpha", "Alpha", primary_path=str(root),
                folders=[
                    {"path": str(root), "label": None, "is_primary": True, "added_at": 5},
                    {"path": str(root / "docs"), "label": "Docs", "is_primary": False, "added_at": 6},
                ],
            ),
            _raw_project(
                "p_b", "beta", "Beta", archived=True,
                folders=[{"path": str(root / "sub"), "label": None, "is_primary": True, "added_at": 7}],
            ),
        ],
        "active_id": "p_a",
    }


def test_fallback_list_projects_und_include_archived(home, fallback_file, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    _write_fallback(fallback_file, _fallback_payload(root))

    listed = bridge.list_projects()
    assert [p["slug"] for p in listed] == ["alpha"]
    item = listed[0]
    assert item["source"] == "fallback"
    assert item["primary_path"] == str(root)
    assert item["archived"] is False
    assert [f["path"] for f in item["folders"]] == [str(root), str(root / "docs")]
    assert item["folders"][1]["label"] == "Docs"
    assert item["folders"][1]["is_primary"] is False
    assert item["folders"][0]["added_at"] == 5
    assert item["description"] is None

    both = bridge.list_projects(include_archived=True)
    assert [p["slug"] for p in both] == ["alpha", "beta"]
    assert both[1]["archived"] is True


def test_fallback_get_project_per_id_und_slug(home, fallback_file, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    _write_fallback(fallback_file, _fallback_payload(root))

    assert bridge.get_project("p_a")["slug"] == "alpha"
    assert bridge.get_project("ALPHA")["slug"] == "alpha"
    assert bridge.get_project("Beta")["id"] == "p_b"
    assert bridge.get_project("gibts-nicht") is None
    assert bridge.get_project("") is None
    assert bridge.get_project(None) is None


def test_fallback_project_for_path_laengster_ordner_gewinnt(home, fallback_file, tmp_path):
    root = tmp_path / "proj"
    sub = root / "sub"
    sub.mkdir(parents=True)
    _write_fallback(fallback_file, _fallback_payload(root))

    # Beta ist archiviert -> standardmaessig nicht aufgeloest, Alpha erbt den Pfad
    assert bridge.project_for_path(str(sub / "x.py"))["slug"] == "alpha"
    assert bridge.project_for_path(str(root / "docs" / "a.md"))["slug"] == "alpha"
    assert bridge.project_for_path(str(tmp_path / "fremd")) is None
    assert bridge.project_for_path("") is None
    assert bridge.project_for_path(None) is None
    # mit include_archived gewinnt der laengere Ordner (sub) von Beta
    assert bridge.project_for_path(str(sub / "x.py"), include_archived=True)["slug"] == "beta"


def test_fallback_active_id_und_active_project(home, fallback_file, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    _write_fallback(fallback_file, _fallback_payload(root))
    assert bridge.get_active_id() == "p_a"
    assert bridge.active_project()["slug"] == "alpha"


def test_fallback_active_id_unbekannt_ergibt_none(home, fallback_file, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    payload = _fallback_payload(root)
    payload["active_id"] = "p_gibts_nicht"
    _write_fallback(fallback_file, payload)
    assert bridge.get_active_id() == "p_gibts_nicht"
    assert bridge.active_project() is None


@pytest.mark.parametrize("content", [
    "kein json",
    "[]",
    json.dumps({"projects": "kaputt"}),
    json.dumps({"projects": [1, "x", None, {"name": "ohne id"}]}),
])
def test_fallback_kaputte_daten_werfen_nie(home, fallback_file, content):
    fallback_file.write_text(content, encoding="utf-8")
    assert bridge.list_projects() == []
    assert bridge.get_project("alpha") is None
    assert bridge.get_active_id() is None


def test_fallback_norm_folder_akzeptiert_objekte_und_skippt_leere(home, fallback_file, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    folder_obj = SimpleNamespace(path=str(root / "obj"), label="Objekt", is_primary=True, added_at="7")
    normalized = bridge._norm_folder(folder_obj)
    assert normalized == {
        "path": str(root / "obj"), "label": "Objekt", "is_primary": True, "added_at": 7
    }
    payload = {
        "projects": [
            {
                "id": "p_x",
                "slug": "x",
                "name": "X",
                "folders": [{"path": str(root / "dict"), "label": "Dict", "is_primary": False, "added_at": 4},
                            {"path": ""}, "kein-dict"],
                "created_at": "keine-zahl",
            },
            "kein-projekt-dict",
            {"slug": "nur-slug", "folders": None, "primary_path": str(root / "nur")},
        ],
        "active_id": "  ",
    }
    _write_fallback(fallback_file, payload)
    listed = bridge.list_projects()
    assert [p["slug"] for p in listed] == ["x", "nur-slug"]
    x = listed[0]
    assert x["created_at"] == 0
    assert x["folders"] == [{"path": str(root / "dict"), "label": "Dict", "is_primary": False, "added_at": 4}]
    assert listed[1]["id"] == "nur-slug"
    assert listed[1]["folders"] == []
    assert listed[1]["primary_path"] == str(root / "nur")
    assert bridge.get_active_id() is None


# ─── Hermes-Backend (Fake-Modul) ────────────────────────────────────────────


def test_hermes_list_projects_nutzt_connect_und_normt(home, monkeypatch):
    _touch_db(home)
    raw = _raw_project(
        "p_h", "hermes-projekt", "Hermes Projekt",
        folders=[{"path": str(home / "code"), "label": None, "is_primary": True, "added_at": 3}],
    )
    _, calls = _install_fake_hermes(monkeypatch, projects=[FakeProject(raw), "kein-projekt"])

    listed = bridge.list_projects(include_archived=True)
    assert len(listed) == 1
    assert listed[0]["source"] == "hermes"
    assert listed[0]["slug"] == "hermes-projekt"
    assert listed[0]["folders"][0]["path"] == str(home / "code")
    assert calls["connect"] == [str(home / "projects.db")]
    assert calls["list"] == [True]


def test_hermes_ohne_db_datei_liefert_leer_ohne_connect(home, monkeypatch):
    _, calls = _install_fake_hermes(monkeypatch, projects=[FakeProject(_raw_project())])
    assert bridge.list_projects() == []
    assert bridge.get_project("p_1") is None
    assert bridge.project_for_path(str(home)) is None
    assert bridge.get_active_id() is None
    assert calls["connect"] == []


def test_hermes_fehlende_db_wird_nicht_angelegt(home, monkeypatch):
    _install_fake_hermes(monkeypatch)
    bridge.list_projects()
    assert not (home / "projects.db").exists()


def test_hermes_get_project_und_project_for_path(home, monkeypatch):
    _touch_db(home)
    raw = _raw_project("p_h", "h-slug", "H")
    _, calls = _install_fake_hermes(
        monkeypatch, by_token={"p_h": FakeProject(raw)}, by_path=FakeProject(raw)
    )
    found = bridge.get_project("p_h")
    assert found["slug"] == "h-slug" and found["source"] == "hermes"
    by_path = bridge.project_for_path(str(home / "code" / "a.py"), include_archived=True)
    assert by_path["id"] == "p_h"
    assert calls["get"] == ["p_h"]
    assert calls["path"] == [(str(home / "code" / "a.py"), True)]


def test_hermes_active_id_und_active_project(home, monkeypatch):
    _touch_db(home)
    raw = _raw_project("p_h", "h-slug", "H")
    _install_fake_hermes(monkeypatch, by_token={"p_h": FakeProject(raw)}, active_id="p_h")
    assert bridge.get_active_id() == "p_h"
    assert bridge.active_project()["slug"] == "h-slug"


def test_hermes_active_id_leer_ergibt_none(home, monkeypatch):
    _touch_db(home)
    _install_fake_hermes(monkeypatch, active_id="   ")
    assert bridge.get_active_id() is None
    assert bridge.active_project() is None


@pytest.mark.parametrize("fail", ["connect", "list", "get", "path", "active"])
def test_hermes_fehler_werden_abgefangen(home, monkeypatch, fail):
    _touch_db(home)
    _install_fake_hermes(monkeypatch, fail=fail)
    assert bridge.list_projects() == []
    assert bridge.get_project("p_1") is None
    assert bridge.project_for_path(str(home)) is None
    assert bridge.get_active_id() is None


def test_hermes_kaputtes_to_dict_wird_uebersprungen(home, monkeypatch):
    _touch_db(home)

    class BrokenProject:
        def to_dict(self):
            raise RuntimeError("kaputt")

    _install_fake_hermes(monkeypatch, projects=[BrokenProject()], by_token={"p_1": BrokenProject()})
    assert bridge.list_projects() == []
    assert bridge.get_project("p_1") is None


def test_hermes_liste_mit_dict_statt_project(home, monkeypatch):
    _touch_db(home)
    _install_fake_hermes(monkeypatch, projects=[{"id": "p_d", "slug": "dict-projekt", "name": "D"}])
    listed = bridge.list_projects()
    assert listed[0]["slug"] == "dict-projekt"
    assert listed[0]["source"] == "hermes"


# ─── Schreibende API: create/use (t07) ──────────────────────────────────────


def test_fallback_create_project_und_slug_kollision(home, tmp_path):
    d1, d2 = tmp_path / "eins", tmp_path / "zwei"
    d1.mkdir()
    d2.mkdir()
    first = bridge.create_project("Mein Projekt!", [str(d1)], description="  Beschreibung  ")
    assert first["slug"] == "mein-projekt"
    assert first["id"].startswith("p_")
    assert first["source"] == "fallback"
    assert first["description"] == "Beschreibung"
    assert first["folders"][0] == {
        "path": str(d1), "label": None, "is_primary": True, "added_at": first["folders"][0]["added_at"],
    }
    second = bridge.create_project("Mein Projekt", [str(d2)])
    assert second["slug"] == "mein-projekt-2"
    listed = bridge.list_projects()
    assert [p["slug"] for p in listed] == ["mein-projekt", "mein-projekt-2"]


def test_fallback_create_guards(home, tmp_path):
    folder = tmp_path / "ordner"
    folder.mkdir()
    file_path = tmp_path / "datei.txt"
    file_path.write_text("x", encoding="utf-8")

    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("", [str(folder)])
    assert err.value.code == "invalid"

    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Ohne Ordner", None)
    assert err.value.code == "invalid"

    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Fehlt", [str(tmp_path / "gibts-nicht")])
    assert err.value.code == "invalid"

    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Datei", [str(file_path)])
    assert err.value.code == "invalid"

    bridge.create_project("Erstes", [str(folder)])
    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Zweites", [str(folder)])
    assert err.value.code == "conflict"
    assert "erstes" in err.value.message

    nested = folder / "unter"
    nested.mkdir()
    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Drittes", [str(nested)])
    assert err.value.code == "conflict"


def test_fallback_create_aus_kaputter_datei(home, fallback_file, tmp_path):
    folder = tmp_path / "d"
    folder.mkdir()
    fallback_file.write_text("kein json", encoding="utf-8")
    record = bridge.create_project("Neu", [str(folder)])
    assert record["slug"] == "neu"
    assert [p["slug"] for p in bridge.list_projects()] == ["neu"]
    raw = json.loads(fallback_file.read_text(encoding="utf-8"))
    assert raw["version"] == 1 and len(raw["projects"]) == 1


def test_fallback_use_project(home, tmp_path):
    d1, d2 = tmp_path / "eins", tmp_path / "zwei"
    d1.mkdir()
    d2.mkdir()
    first = bridge.create_project("Eins", [str(d1)])
    second = bridge.create_project("Zwei", [str(d2)])
    assert bridge.get_active_id() is None

    record = bridge.use_project("ZWEI")
    assert record["id"] == second["id"]
    assert bridge.get_active_id() == second["id"]
    assert bridge.active_project()["slug"] == "zwei"

    with pytest.raises(bridge.BridgeError) as err:
        bridge.use_project("gibts-nicht")
    assert err.value.code == "not_found"

    with pytest.raises(bridge.BridgeError) as err:
        bridge.use_project("   ")
    assert err.value.code == "invalid"
    assert bridge.get_active_id() == second["id"]
    assert first["id"] != second["id"]


def _write_fake_module(monkeypatch, *, create_impl=None, set_active_impl=None, name="hermes_cli.projects_db"):
    mod = types.ModuleType(name)

    @contextlib.contextmanager
    def connect_closing(db_path=None):
        yield object()

    def list_projects(conn, include_archived=False):
        return []

    def get_project(conn, token):
        if token in ("p_new", "neu"):
            return FakeProject(_raw_project(
                "p_new", "neu", "Neu",
                folders=[{"path": "/x", "label": None, "is_primary": True, "added_at": 1}],
            ))
        return None

    def project_for_path(conn, path, include_archived=False):
        return None

    def get_active_id(conn):
        return None

    mod.connect_closing = connect_closing
    mod.list_projects = list_projects
    mod.get_project = get_project
    mod.project_for_path = project_for_path
    mod.get_active_id = get_active_id
    if create_impl is not None:
        mod.create_project = create_impl
    if set_active_impl is not None:
        mod.set_active = set_active_impl
    monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(sys.modules["hermes_cli"], "projects_db", mod, raising=False)
    return mod


def test_hermes_create_und_use(home, monkeypatch, tmp_path):
    _touch_db(home)
    calls = {"created": [], "active": []}

    def create_project(conn, *, name, folders=None, primary_path=None, description=None):
        calls["created"].append({"name": name, "folders": list(folders or []),
                                 "primary": primary_path, "desc": description})
        return "p_new"

    def set_active(conn, project_id):
        calls["active"].append(project_id)

    _write_fake_module(monkeypatch, create_impl=create_project, set_active_impl=set_active)
    folder = tmp_path / "projdir"
    folder.mkdir()

    record = bridge.create_project("Neu", [str(folder)], description="Beschreibung")
    assert record["slug"] == "neu" and record["source"] == "hermes"
    assert calls["created"] == [{
        "name": "Neu", "folders": [str(folder)], "primary": str(folder), "desc": "Beschreibung",
    }]

    used = bridge.use_project("neu")
    assert used["id"] == "p_new"
    assert calls["active"] == ["p_new"]


def test_hermes_create_konflikt_und_valueerror(home, monkeypatch, tmp_path):
    _touch_db(home)
    folder = tmp_path / "projdir"
    folder.mkdir()

    mod = _write_fake_module(monkeypatch, create_impl=lambda *a, **k: "p_new")
    existing = FakeProject(_raw_project("p_alt", "altprojekt", "Alt"))
    monkeypatch.setattr(mod, "project_for_path", lambda conn, path, include_archived=False: existing)
    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Neu", [str(folder)])
    assert err.value.code == "conflict" and "altprojekt" in err.value.message

    def dup_create(conn, **kwargs):
        raise ValueError("folder already belongs to project 'altprojekt' (p_alt)")
    monkeypatch.setattr(mod, "project_for_path", lambda conn, path, include_archived=False: None)
    monkeypatch.setattr(mod, "create_project", dup_create)
    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Neu", [str(folder)])
    assert err.value.code == "conflict"

    def boom_create(conn, **kwargs):
        raise RuntimeError("anderer Fehler")
    monkeypatch.setattr(mod, "create_project", boom_create)
    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Neu", [str(folder)])
    assert err.value.code == "invalid"


def test_hermes_ohne_schreibfunktionen_unavailable(home, monkeypatch, tmp_path):
    _touch_db(home)
    _write_fake_module(monkeypatch)  # nur Lese-API
    folder = tmp_path / "projdir"
    folder.mkdir()
    with pytest.raises(bridge.BridgeError) as err:
        bridge.create_project("Neu", [str(folder)])
    assert err.value.code == "unavailable"
    with pytest.raises(bridge.BridgeError) as err:
        bridge.use_project("neu")
    assert err.value.code == "unavailable"
