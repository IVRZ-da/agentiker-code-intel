"""R57-01: projects_bridge._write_fallback haelt den Dateimodus unter jeder umask.

R56-07 uebergab den Altmodus an ``os.open(..., mode)`` — der wird von der umask
maskiert: 0664 wurde unter umask 022 zu 0644, 0644/0640 unter umask 077 zu 0600.
Fix: ``os.fchmod(fd, mode)`` direkt nach dem open.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO.parent) not in sys.path:
    sys.path.insert(0, str(REPO.parent))

bridge = importlib.import_module("code_intel.projects_bridge")


@contextlib.contextmanager
def _umask(value: int):
    old = os.umask(value)
    try:
        yield
    finally:
        os.umask(old)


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


def test_umask_022_haelt_0664(home, store, folder):
    bridge.create_project("Alpha", [str(folder)])
    store.chmod(0o664)
    with _umask(0o022):
        bridge.use_project("alpha")
    assert store.stat().st_mode & 0o777 == 0o664, oct(store.stat().st_mode)


def test_umask_077_haelt_0644_und_0640(home, store, folder):
    bridge.create_project("Alpha", [str(folder)])
    for mode in (0o644, 0o640):
        store.chmod(mode)
        with _umask(0o077):
            bridge.use_project("alpha")
        assert store.stat().st_mode & 0o777 == mode, (oct(mode), oct(store.stat().st_mode))


def test_neuanlage_bleibt_0600_unter_umask_022(home, store, folder):
    with _umask(0o022):
        bridge.create_project("Beta", [str(folder)])
    assert store.stat().st_mode & 0o777 == 0o600, oct(store.stat().st_mode)


def test_store_bleibt_gueltiges_json(home, store, folder):
    bridge.create_project("Gamma", [str(folder)])
    store.chmod(0o664)
    with _umask(0o022):
        bridge.use_project("gamma")
    data = json.loads(store.read_text(encoding="utf-8"))
    assert data["active_id"] is not None
    assert [p["slug"] for p in data["projects"]] == ["gamma"]
