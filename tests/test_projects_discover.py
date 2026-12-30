"""Tests fuer die Projekt-Discovery (``code_intel.projects_discover``, t08)."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

discover = importlib.import_module("code_intel.projects_discover")


def _bridge(folders):
    return types.SimpleNamespace(
        list_projects=lambda include_archived=False: [{"folders": [{"path": f} for f in folders]}]
    )


def test_discover_findet_git_und_marker_und_skipt(tmp_path):
    dev = tmp_path / "dev"
    (dev / "repo-a" / ".git").mkdir(parents=True)
    pkg = dev / "pkg-b"
    pkg.mkdir(parents=True)
    (pkg / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (dev / "leer").mkdir()

    nested = dev / "repo-a" / "subpkg"
    nested.mkdir()
    (nested / "pyproject.toml").write_text("", encoding="utf-8")

    (dev / "node_modules" / "x").mkdir(parents=True)
    (dev / "node_modules" / "x" / "package.json").write_text("{}", encoding="utf-8")
    (dev / ".cache" / "y").mkdir(parents=True)
    (dev / ".cache" / "y" / "package.json").write_text("{}", encoding="utf-8")

    result = discover.discover_projects([str(dev)])
    assert result["roots"] == [str(dev)]
    assert result["count"] == 2
    assert [c["name"] for c in result["candidates"]] == ["pkg-b", "repo-a"]
    assert all(c["already_registered"] is False for c in result["candidates"])
    assert result["truncated"] is False
    assert result["scanned_dirs"] >= 1


def test_discover_tiefe_und_max_dirs(tmp_path):
    dev = tmp_path / "dev"
    allowed = dev / "a" / "b" / "c" / "d"
    allowed.mkdir(parents=True)
    (allowed / ".git").mkdir()
    too_deep = allowed / "e" / "f"
    too_deep.mkdir(parents=True)
    (too_deep / ".git").mkdir()

    result = discover.discover_projects([str(dev)], max_depth=4)
    assert [c["path"] for c in result["candidates"]] == [str(allowed)]

    truncated = discover.discover_projects([str(dev)], max_depth=4, max_dirs=2)
    assert truncated["truncated"] is True


def test_discover_already_registered_und_fehlende_roots(tmp_path):
    dev = tmp_path / "dev"
    repo = dev / "repo"
    (repo / ".git").mkdir(parents=True)

    result = discover.discover_projects([str(dev)], bridge=_bridge([str(repo), str(tmp_path / "anderes")]))
    assert result["candidates"][0]["already_registered"] is True

    missing = discover.discover_projects([str(tmp_path / "gibts-nicht")])
    assert missing["count"] == 0 and missing["candidates"] == []

    def boom(include_archived=False):
        raise RuntimeError("bridge kaputt")

    broken = types.SimpleNamespace(list_projects=boom)
    ok = discover.discover_projects([str(dev)], bridge=broken)
    assert ok["candidates"][0]["already_registered"] is False


def test_discover_default_roots_nutzen_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "dev" / "proj" / ".git").mkdir(parents=True)
    tool = tmp_path / "projekte" / "tool"
    tool.mkdir(parents=True)
    (tool / "package.json").write_text("{}", encoding="utf-8")

    result = discover.discover_projects()
    assert result["roots"] == ["~/dev", "~/projekte"]
    assert sorted(c["name"] for c in result["candidates"]) == ["proj", "tool"]


def test_discover_kandidaten_deckel(tmp_path):
    dev = tmp_path / "dev"
    for index in range(4):
        (dev / f"r{index}" / ".git").mkdir(parents=True)
    result = discover.discover_projects([str(dev)], max_candidates=2)
    assert result["count"] == 2
    assert result["truncated"] is True
