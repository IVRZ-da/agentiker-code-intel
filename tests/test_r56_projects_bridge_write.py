"""R56-05: Fallback-Store ``projects_bridge._write_fallback`` — Symlink + Lost Update.

- Der feste Temp-Name ``projects.json.tmp`` wurde ueberschrieben: ein Symlink an
  dem Pfad lenkte den Schreibvorgang auf ein fremdes Ziel (A-02).
- Lesen-Aendern-Schreiben ohne Lock verlor bei parallelen Prozessen Eintraege
  (A-01, Lost Update).
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO.parent) not in sys.path:
    sys.path.insert(0, str(REPO.parent))

bridge = importlib.import_module("code_intel.projects_bridge")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(h))
    monkeypatch.setattr(bridge, "_hermes_db", lambda: None)
    return h


@pytest.fixture()
def store(home):
    path = home / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture()
def folder(tmp_path):
    d = tmp_path / "proj-dir"
    d.mkdir()
    return d


def test_legacy_tmp_symlink_wird_nicht_beschrieben(home, store, folder):
    victim = home / "victim.txt"
    victim.write_text("bleibt", encoding="utf-8")
    (store.parent / (store.name + ".tmp")).symlink_to(victim)

    rec = bridge.create_project("Alpha", [str(folder)])
    assert rec["slug"] == "alpha"
    assert victim.read_text(encoding="utf-8") == "bleibt"
    data = json.loads(store.read_text(encoding="utf-8"))
    assert [p["slug"] for p in data["projects"]] == ["alpha"]


def test_store_symlink_wird_ersetzt_nicht_befolgt(home, store, folder):
    victim = home / "victim2.txt"
    victim.write_text("bleibt", encoding="utf-8")
    store.symlink_to(victim)

    bridge.create_project("Beta", [str(folder)])
    assert victim.read_text(encoding="utf-8") == "bleibt"
    assert store.is_file() and not store.is_symlink()
    assert [p["slug"] for p in json.loads(store.read_text())["projects"]] == ["beta"]


def test_keine_tmp_ueberbleibsel(home, store, folder):
    bridge.create_project("Gamma", [str(folder)])
    bridge.use_project("gamma")
    leftovers = [p.name for p in store.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == [], leftovers
    assert (store.parent / "projects.json.lock").exists()


def test_dateimodus_bleibt_erhalten(home, store, folder):
    # R56-07: neue Datei 0600, bestehende behaelt ihren Modus (vorher 0664).
    bridge.create_project("Delta", [str(folder)])
    assert store.stat().st_mode & 0o777 == 0o600, oct(store.stat().st_mode)
    store.chmod(0o640)
    bridge.use_project("delta")
    assert store.stat().st_mode & 0o777 == 0o640, oct(store.stat().st_mode)


def test_parallele_prozesse_verlieren_keine_projekte(tmp_path):
    home = tmp_path / "race-home"
    home.mkdir()
    env = os.environ.copy()
    env["HERMES_HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO.parent)
    env.pop("CODE_INTEL_NAMESPACES", None)
    total = 0
    for rnd in range(2):
        folders = []
        for i in range(4):
            d = tmp_path / f"r{rnd}-f{i}"
            d.mkdir()
            folders.append(d)
        procs = []
        for i, d in enumerate(folders):
            code = (
                "import sys\n"
                "sys.modules['hermes_cli.projects_db'] = None\n"
                f"sys.path.insert(0, {str(REPO.parent)!r})\n"
                "from code_intel import projects_bridge as b\n"
                f"b.create_project('P{rnd}-{i}', [{str(d)!r}])\n"
            )
            procs.append(
                subprocess.Popen(
                    [sys.executable, "-c", code], env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
            )
        for p in procs:
            out, err = p.communicate(timeout=90)
            assert p.returncode == 0, (out, err)
        total += len(folders)

    store = home / "plugin-data" / "agentiker-code-intel" / "projects" / "projects.json"
    data = json.loads(store.read_text(encoding="utf-8"))
    slugs = sorted(p["slug"] for p in data["projects"])
    assert len(slugs) == total, slugs
    assert len(set(slugs)) == total
