"""Regressionstests Runde 45, Welle 3 — R45-C-01/C-04 (Deckel 0 = unbegrenzt).

Der Schema-Guard in `namespaces.py` lehnt negative Deckel ab und behauptet im
selben Satz „0 means unlimited" — kein Handler setzte das um. `[:top_n]` mit 0
leerte die Liste, der Zaehler im Payload nannte weiter Treffer, und `hot_paths`
verlor dabei sogar sein `truncated`. Der Slice ist jetzt `[:feld or None]`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

LONG_FN = """def alpha(x):
    y = x + 1
    z = y * 2
    if z > 10:
        z = z - 10
    w = z ** 2
    return w + y
"""


@pytest.fixture(autouse=True)
def _json_mode():
    from code_intel._fmt import reset_output_mode, set_output_mode

    token = set_output_mode("json")
    yield
    reset_output_mode(token)


def _dupe_tree(tmp_path: Path) -> Path:
    (tmp_path / "one.py").write_text(LONG_FN, encoding="utf-8")
    (tmp_path / "two.py").write_text(LONG_FN, encoding="utf-8")
    return tmp_path


def _call(tool_fn, **kwargs):
    out = tool_fn(**kwargs)
    return json.loads(out) if isinstance(out, str) else out


def test_graph_query_top_n_zero_is_unlimited(tmp_path: Path):
    from code_intel.tools.knowledge_graph import code_graph_query_tool

    (tmp_path / "b.py").write_text("def target():\n    return 1\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("import b\n\n\nx = b.target()\n", encoding="utf-8")
    unset = _call(code_graph_query_tool, path=str(tmp_path), query="callers", symbol="b")
    zero = _call(code_graph_query_tool, path=str(tmp_path), query="callers",
                 symbol="b", top_n=0)
    assert unset.get("callers"), f"Fixture muss einen Importeur liefern: {unset}"
    assert len(zero["callers"]) == len(unset["callers"])


def test_hot_paths_top_n_zero_is_unlimited(tmp_path: Path):
    from code_intel.tools.graph_analysis import code_hot_paths_tool

    (tmp_path / "a.py").write_text("import b\n\n\ndef f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("import a\n\n\ndef g():\n    return 2\n", encoding="utf-8")
    unset = _call(code_hot_paths_tool, path=str(tmp_path))
    zero = _call(code_hot_paths_tool, path=str(tmp_path), top_n=0)
    one = _call(code_hot_paths_tool, path=str(tmp_path), top_n=1)
    assert unset["hot_paths"], "Fixture muss mindestens einen Hot-Path liefern"
    assert len(zero["hot_paths"]) == len(unset["hot_paths"])
    assert len(one["hot_paths"]) <= len(unset["hot_paths"])


def test_duplicates_top_n_zero_is_unlimited(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    tree = _dupe_tree(tmp_path)
    unset = _call(code_duplicates_tool, path=str(tree), timeout=20)
    zero = _call(code_duplicates_tool, path=str(tree), timeout=20, top_n=0)
    assert unset["total_duplicate_groups"] >= 1, f"Fixture muss ein Duplikat enthalten: {unset}"
    assert len(zero["duplicates"]) == len(unset["duplicates"])


def test_duplicates_max_files_zero_scans_everything(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    tree = _dupe_tree(tmp_path)
    unset = _call(code_duplicates_tool, path=str(tree), timeout=20)
    zero = _call(code_duplicates_tool, path=str(tree), timeout=20, max_files=0)
    assert zero["files_scanned"] == unset["files_scanned"]


def test_symbols_max_results_zero_is_unlimited(tmp_path: Path):
    from code_intel.tools.symbols import code_symbols_tool

    src = "".join(f"def f{i}():\n    return {i}\n\n\n" for i in range(5))
    target = tmp_path / "s.py"
    target.write_text(src, encoding="utf-8")
    unset = _call(code_symbols_tool, path=str(target))
    zero = _call(code_symbols_tool, path=str(target), max_results=0)
    assert len(zero["symbols"]) == len(unset["symbols"]) == 5


def test_blame_limit_zero_is_unlimited():
    """Laeuft gegen das Plugin-Repo selbst — nur dort gibt es git-Historie."""
    from code_intel.tools.blame import code_git_blame_tool

    target = Path(__file__).resolve().parents[1] / "tools" / "pattern.py"
    unset = _call(code_git_blame_tool, path=str(target))
    zero = _call(code_git_blame_tool, path=str(target), limit=0)
    if unset.get("status") not in ("ok", "partial"):
        pytest.skip(f"keine git-Historie: {unset.get('status')}")
    key = "commits" if "commits" in unset else "lines"
    # 0 = unbegrenzt: nie leer, und mindestens so viel wie der Default-Deckel.
    assert zero[key], "limit=0 darf nicht leer sein (R45-C-01)"
    assert len(zero[key]) >= len(unset[key])
