"""R56-08/09: ``_atomic.atomic_write_json`` Modus-Erhalt + Cleanup ``-wal``/``-shm``.

- R56-08: ``tempfile.mkstemp`` legt hart 0600 an -> eine bestehende Cache-Datei
  (z. B. 0640) verlor ihren Modus. Jetzt wird der Altmodus uebernommen.
- R56-09: ``projects_cleanup`` loeschte nur ``*.db`` und liess SQLite-Seitendateien
  ``-wal``/``-shm`` als Waisen liegen (Bytes fehlten in der Summe).
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

atomic = importlib.import_module("code_intel._atomic")
cleanup = importlib.import_module("code_intel.projects_cleanup")


def test_atomic_write_json_preserves_existing_mode(tmp_path):
    target = tmp_path / "symidx_abc.json"
    target.write_text('{"a": 1}', encoding="utf-8")
    target.chmod(0o640)

    atomic.atomic_write_json(target, {"a": 2})
    assert target.stat().st_mode & 0o777 == 0o640, oct(target.stat().st_mode)
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 2}
    assert not [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_atomic_write_json_new_file_bleibt_0600(tmp_path):
    target = tmp_path / "neu.json"
    atomic.atomic_write_json(target, {"a": 1})
    assert target.stat().st_mode & 0o777 == 0o600, oct(target.stat().st_mode)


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


def test_cleanup_loescht_wal_und_shm_mit(env):
    root = env / "junkroot" / "proj"
    root.mkdir(parents=True)
    symidx = _symidx(root)
    h = _hash(root)
    sdir = Path(os.environ["CODE_INTEL_SEARCH_DIR"])
    sdir.mkdir(parents=True, exist_ok=True)
    db = sdir / f"search_{h}.db"
    wal = sdir / f"search_{h}.db-wal"
    shm = sdir / f"search_{h}.db-shm"
    db.write_bytes(b"x" * 8)
    wal.write_bytes(b"w" * 40)
    shm.write_bytes(b"s" * 10)
    expected_bytes = symidx.stat().st_size + 8 + 40 + 10

    dry = cleanup.cleanup_cache(dry_run=True, bridge=None)
    paths = {item["path"] for item in dry["items"]}
    assert {str(db), str(wal), str(shm)} <= paths, paths
    assert dry["bytes"] == expected_bytes, (dry["bytes"], expected_bytes)
    assert db.exists() and wal.exists() and shm.exists()

    res = cleanup.cleanup_cache(dry_run=False, bridge=None)
    assert res["deleted"] == 4, res
    assert not db.exists() and not wal.exists() and not shm.exists()
    assert not symidx.exists()
    assert res["bytes"] == expected_bytes


def test_cleanup_laesst_gesunde_seitendateien_in_ruhe(env):
    keep = env / "keep"
    keep.mkdir()
    _symidx(keep)
    h = _hash(keep)
    sdir = Path(os.environ["CODE_INTEL_SEARCH_DIR"])
    sdir.mkdir(parents=True, exist_ok=True)
    db = sdir / f"search_{h}.db"
    wal = sdir / f"search_{h}.db-wal"
    db.write_bytes(b"x" * 8)
    wal.write_bytes(b"w" * 40)

    res = cleanup.cleanup_cache(dry_run=False, bridge=None)
    assert res["count"] == 0 and res["deleted"] == 0, res
    assert db.exists() and wal.exists()
