"""R57-03: projects_cleanup findet verwaiste SQLite-Seitendateien ohne Basis-.db.

Seit 0.6.177 (R56-09) haengt der Cleanup -wal/-shm an eine gefundene .db. Fehlt
die .db (oder ist nur -journal uebrig), matcht kein Glob die Seitendatei — sie
blieb fuer immer liegen und fehlte in der Bytes-Summe.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from code_intel import projects_cleanup as cleanup


@pytest.fixture()
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "search"))
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "callgraph"))
    monkeypatch.setattr(cleanup, "JUNK_PREFIXES", ())
    monkeypatch.setattr(cleanup, "JUNK_MARKERS", ("/junkroot/",))
    return tmp_path


def _hash(path) -> str:
    return hashlib.sha256(str(Path(path).resolve()).encode("utf-8", "replace")).hexdigest()[:12]


def _symidx(root) -> Path:
    h = _hash(root)
    cache = cleanup.plugin_data_dir() / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"symidx_{h}.json"
    path.write_text(json.dumps({"project_root": str(root), "entries": {}}), encoding="utf-8")
    return path


def test_orphan_sidecars_without_db_werden_gefunden(env):
    sdir = Path(os.environ["CODE_INTEL_SEARCH_DIR"])
    sdir.mkdir(parents=True, exist_ok=True)
    h = "ab12cd34ef56"
    wal = sdir / f"search_{h}.db-wal"
    shm = sdir / f"search_{h}.db-shm"
    journal = sdir / f"search_{h}.db-journal"
    wal.write_bytes(b"w" * 40)
    shm.write_bytes(b"s" * 10)
    journal.write_bytes(b"j" * 7)

    dry = cleanup.cleanup_cache(dry_run=True, bridge=None)
    paths = {item["path"] for item in dry["items"]}
    assert {str(wal), str(shm), str(journal)} <= paths, paths
    assert dry["bytes"] == 57
    assert wal.exists() and shm.exists() and journal.exists()

    res = cleanup.cleanup_cache(dry_run=False, bridge=None)
    assert res["deleted"] == 3, res
    assert not wal.exists() and not shm.exists() and not journal.exists()


def test_sidecar_mit_db_wird_nicht_doppelt_gelistet(env):
    sdir = Path(os.environ["CODE_INTEL_SEARCH_DIR"])
    sdir.mkdir(parents=True, exist_ok=True)
    keep = env / "keep"
    keep.mkdir()
    _symidx(keep)
    h = _hash(keep)
    db = sdir / f"search_{h}.db"
    wal = sdir / f"search_{h}.db-wal"
    db.write_bytes(b"x" * 8)
    wal.write_bytes(b"w" * 40)

    res = cleanup.cleanup_cache(dry_run=True, bridge=None)
    listed = [item["path"] for item in res["items"]]
    assert listed.count(str(wal)) <= 1, listed
    # gesunde .db mit -wal (root existiert, kein junk) bleibt unangetastet
    assert str(wal) not in listed and str(db) not in listed


def test_geschuetzter_hash_bleibt(env):
    class _Bridge:
        def list_projects(self, include_archived=True):
            root = env / "registered"
            root.mkdir(exist_ok=True)
            return [{"folders": [{"path": str(root)}]}]

    bridge = _Bridge()
    root = env / "registered"
    root.mkdir(exist_ok=True)
    h = _hash(root)
    sdir = Path(os.environ["CODE_INTEL_SEARCH_DIR"])
    sdir.mkdir(parents=True, exist_ok=True)
    orphan = sdir / f"search_{h}.db-wal"
    orphan.write_bytes(b"w" * 12)

    res = cleanup.cleanup_cache(dry_run=False, bridge=bridge)
    assert orphan.exists(), res
    assert str(orphan) not in {item["path"] for item in res["items"]}


def test_graph_orphan_im_code_graph_ordner(env):
    folder = cleanup.plugin_data_dir() / "code_graph"
    folder.mkdir(parents=True, exist_ok=True)
    orphan = folder / "graph_0a1b2c3d4e5f.db-shm"
    orphan.write_bytes(b"s" * 20)

    dry = cleanup.cleanup_cache(dry_run=True, bridge=None)
    assert str(orphan) in {item["path"] for item in dry["items"]}
    res = cleanup.cleanup_cache(dry_run=False, bridge=None)
    assert res["deleted"] >= 1, res
    assert not orphan.exists()
