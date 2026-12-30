"""Tests fuer den Cache-Cleanup (``code_intel.projects_cleanup``, t09)."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import types
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

cleanup = importlib.import_module("code_intel.projects_cleanup")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "search"))
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "callgraph"))
    # pytest-tmp_path liegt selbst unter ~/.hermes/cache/scratch -> Default-Marker neutralisieren.
    monkeypatch.setattr(cleanup, "JUNK_PREFIXES", ())
    monkeypatch.setattr(cleanup, "JUNK_MARKERS", ())
    yield home


def _hash(path) -> str:
    return hashlib.sha256(str(Path(path).resolve()).encode("utf-8", "replace")).hexdigest()[:12]


def _symidx(root, h=None):
    h = h if h is not None else _hash(root)
    cache = cleanup.plugin_data_dir() / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"symidx_{h}.json"
    path.write_text(json.dumps({"project_root": str(root), "entries": {}}), encoding="utf-8")
    return path, h


def _db(kind: str, h: str, size: int = 8) -> Path:
    if kind == "search":
        base = Path(os.environ["CODE_INTEL_SEARCH_DIR"])
        name = f"search_{h}.db"
    elif kind == "callgraph":
        base = Path(os.environ["CODE_INTEL_CALLGRAPH_DIR"])
        name = f"callgraph_{h}.db"
    else:
        base = cleanup.plugin_data_dir() / "code_graph"
        name = f"graph_{h}.db"
    base.mkdir(parents=True, exist_ok=True)
    path = base / name
    path.write_text("x" * size, encoding="utf-8")
    return path


def test_cleanup_klassifiziert_und_loescht_nicht(tmp_path, monkeypatch):
    monkeypatch.setattr(cleanup, "JUNK_MARKERS", ("/junkroot/",))

    keep = tmp_path / "keep"
    keep.mkdir()
    keep_sym, keep_h = _symidx(keep)
    keep_db = _db("search", keep_h)

    gone_sym, gone_h = _symidx(tmp_path / "gone")
    gone_graph = _db("graph", gone_h, 11)

    junk = tmp_path / "junkroot" / "proj"
    junk.mkdir(parents=True)
    junk_sym, junk_h = _symidx(junk)
    junk_cg = _db("callgraph", junk_h, 13)

    cache = cleanup.plugin_data_dir() / "cache"
    corrupt = cache / "symidx_feedface0000.json"
    corrupt.write_text("kein json", encoding="utf-8")
    orphan = _db("graph", "deadbeef0000", 17)

    result = cleanup.cleanup_cache()
    assert result["dry_run"] is True
    assert result["deleted"] == 0 and result["errors"] == 0

    reasons = {Path(item["path"]).name: item["reason"] for item in result["items"]}
    assert "symidx_feedface0000.json" in reasons and reasons["symidx_feedface0000.json"] == "symidx unlesbar"
    assert "graph_deadbeef0000.db" in reasons and reasons["graph_deadbeef0000.db"] == "ohne symidx-root"
    assert any(name.startswith("symidx_") and reason == "root fehlt" for name, reason in reasons.items())
    assert any(name.startswith("graph_") and reason == "root fehlt" for name, reason in reasons.items())
    assert any(name.startswith("callgraph_") and reason == "junk-root" for name, reason in reasons.items())
    assert any(name.startswith("symidx_") and reason == "junk-root" for name, reason in reasons.items())

    kept_names = {keep_sym.name, keep_db.name}
    assert not (kept_names & set(reasons))
    assert result["count"] == len(result["items"]) == 6
    assert result["bytes"] == sum(int(item["bytes"]) for item in result["items"])
    for path in (keep_sym, keep_db, gone_sym, gone_graph, junk_sym, junk_cg, corrupt, orphan):
        assert path.exists()


def test_cleanup_dry_run_false_loescht(tmp_path):
    keep = tmp_path / "keep"
    keep.mkdir()
    keep_sym, _ = _symidx(keep)

    gone_a, _ = _symidx(tmp_path / "gone-a")
    gone_b, gone_h = _symidx(tmp_path / "gone-b")
    gone_db = _db("search", gone_h)

    result = cleanup.cleanup_cache(dry_run=False)
    assert result["dry_run"] is False
    assert result["deleted"] == 3 and result["errors"] == 0
    assert not gone_a.exists() and not gone_b.exists() and not gone_db.exists()
    assert keep_sym.exists()


def test_cleanup_zaehlt_loeschfehler(tmp_path):
    gone, _ = _symidx(tmp_path / "gone")
    cache_dir = gone.parent
    cache_dir.chmod(0o500)
    try:
        result = cleanup.cleanup_cache(dry_run=False)
    finally:
        cache_dir.chmod(0o755)
    assert result["dry_run"] is False
    assert result["errors"] == 1 and result["deleted"] == 0
    assert gone.exists()


def test_cleanup_registrierte_projekte_geschuetzt(tmp_path, monkeypatch):
    monkeypatch.setattr(cleanup, "JUNK_MARKERS", ("/junkroot/",))
    registered = tmp_path / "junkroot" / "registered"
    registered.mkdir(parents=True)
    reg_sym, reg_h = _symidx(registered)
    reg_db = _db("search", reg_h)
    sub = registered / "sub"
    sub.mkdir()
    sub_sym, _ = _symidx(sub)

    bridge = types.SimpleNamespace(
        list_projects=lambda include_archived=False: [{"folders": [{"path": str(registered)}]}]
    )
    protected = cleanup.cleanup_cache(bridge=bridge)
    assert protected["count"] == 0 and protected["items"] == []

    unprotected = cleanup.cleanup_cache(bridge=None)
    names = {Path(item["path"]).name for item in unprotected["items"]}
    assert reg_sym.name in names and reg_db.name in names and sub_sym.name in names


def test_cleanup_leer(tmp_path):
    result = cleanup.cleanup_cache(dry_run=False)
    assert result == {
        "dry_run": False, "count": 0, "bytes": 0, "items": [], "deleted": 0, "errors": 0,
    }


def test_cleanup_kaputte_bridge_wirft_nicht(tmp_path):
    def boom(include_archived=False):
        raise RuntimeError("bridge kaputt")

    gone, _ = _symidx(tmp_path / "gone")
    result = cleanup.cleanup_cache(bridge=types.SimpleNamespace(list_projects=boom))
    assert any(Path(item["path"]) == gone for item in result["items"])
