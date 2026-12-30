"""P2/t9: call_hot_spots filtert Builtin-/Methodennamen (get, items, exists)."""

from __future__ import annotations

import pytest

from code_intel._call_graph import call_hot_spots


@pytest.fixture(autouse=True)
def _cg_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "cg"))


def _repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "util.py").write_text(
        "def hot():\n    return 1\n\n\ndef get(x):\n    return x\n",
        encoding="utf-8",
    )
    (root / "a.py").write_text(
        "from util import hot, get\n\n\ndef run_a(d):\n"
        "    d.get(1)\n    d.get(2)\n    return hot()\n",
        encoding="utf-8",
    )
    (root / "b.py").write_text(
        "from util import hot, get\n\n\ndef run_b(d):\n"
        "    d.items()\n    return hot()\n",
        encoding="utf-8",
    )
    (root / "c.py").write_text(
        "def run_c(d, s):\n    d.get(3)\n    s.strip()\n    return d.get(4)\n",
        encoding="utf-8",
    )
    return root


def test_builtin_method_names_are_filtered(tmp_path):
    root = _repo(tmp_path)
    spots = {s["function"]: s["callers"] for s in call_hot_spots(root, top_n=10)}
    assert spots.get("hot", 0) >= 2, spots
    assert "get" not in spots, spots
    assert "items" not in spots, spots
    assert "strip" not in spots, spots
