"""Tests fuer den read_file-Guard (pre_tool_call, grosse Source-Dateien).

Warum: Der grep-Guard kennt nur ``terminal``. Daneben stehen 1.351 Voll-Reads
auf Source-Dateien in 30 Tagen (gemessen in ``state.db``), davon 455 mit mehr
als 300 Zeilen — rund 277.000 Zeilen Kontext, die als Symboluebersicht reichen
waeren. Geblockt wird nur der ungeteilte Dump; jeder Zeilenbereich bleibt frei,
und der Block liefert die Uebersicht gleich mit (das ist der Mechanismus, der
nachweislich wirkt: 541 Guard-Treffer in 30 Tagen).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("CODE_INTEL_READ_FILE_GUARD", "CODE_INTEL_GREP_GUARD"):
        monkeypatch.delenv(key, raising=False)


def _make_py(tmp_path: Path, lines: int, name: str = "big.py") -> Path:
    target = tmp_path / name
    body = ['"""Fixture."""'] + [f"def f{i}():\n    return {i}\n" for i in range(lines // 2)]
    target.write_text("\n".join(body) + "\n")
    return target


def test_large_file_full_read_is_blocked(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    verdict = hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)})

    assert verdict is not None, "400-Zeilen-Datei ohne offset/limit muss blocken"
    assert verdict["action"] == "block"
    assert "read_file" in verdict["message"]
    assert "offset=1, limit=120" in verdict["message"]
    assert "CODE_INTEL_READ_FILE_GUARD=0" in verdict["message"]


def test_block_ships_overview(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    verdict = hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)})

    assert verdict is not None
    # Der Ersatz ist der eigentliche Wirkmechanismus — nicht nur eine Belehrung.
    assert "code_search" in verdict["message"] or "overview" in verdict["message"]


def test_range_read_is_allowed(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(target), "limit": 120}
    ) is None
    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(target), "offset": 1, "limit": 200}
    ) is None


def test_small_file_is_allowed(hooks, tmp_path):
    target = _make_py(tmp_path, 40)

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_mid_size_file_is_blocked_since_threshold_120(hooks, tmp_path):
    """Schwelle 120 (vorher 300): 200-Zeilen-Dump lief ungeblockt durch.

    Messung 30 Tage: 1.380 Voll-Reads auf Source <=300 Zeilen, davon 726 im
    Bereich 121-300 — genau diese Luecke schliesst die neue Schwelle.
    """
    target = _make_py(tmp_path, 200)

    verdict = hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)})

    assert verdict is not None and verdict["action"] == "block"


def test_file_below_threshold_is_allowed(hooks, tmp_path):
    # lines=60 -> 91 Zeilen (jeder Block bringt 3 Zeilen mit)
    target = _make_py(tmp_path, 60)

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_non_source_file_is_allowed(hooks, tmp_path):
    target = tmp_path / "notes.md"
    target.write_text("\n".join(f"Zeile {i}" for i in range(800)))

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_build_artifact_is_allowed(hooks, tmp_path):
    target = tmp_path / "dist" / "bundle.js"
    target.parent.mkdir()
    target.write_text("\n".join(f"var x{i} = {i};" for i in range(800)))

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_missing_file_is_allowed(hooks, tmp_path):
    """Nicht aufloesbar -> kein Block. Der Guard darf nie ins Leere greifen."""
    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(tmp_path / "gibtsnicht.py")}
    ) is None


def test_switch_turns_guard_off(hooks, tmp_path, monkeypatch):
    target = _make_py(tmp_path, 400)
    monkeypatch.setenv("CODE_INTEL_READ_FILE_GUARD", "0")

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_master_switch_turns_guard_off(hooks, tmp_path, monkeypatch):
    """CODE_INTEL_GREP_GUARD=0 schaltet alles ab, nicht nur grep."""
    target = _make_py(tmp_path, 400)
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_terminal_guard_unaffected(hooks):
    """Regression: der grep-Zweig bleibt, wie er war.

    Bewusst ohne tmp_path im Kommando: ``pytest-of-jo`` im Pfad trifft die
    Allowlist (``\\bpytest\\b``) und gibt jeden Test-Lauf frei — genau so soll es
    sein.
    """
    verdict = hooks.on_grep_guard(
        tool_name="terminal", args={"command": "grep -n 'def f1' src/app.py"}
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "terminal | grep" in verdict["message"]


def test_other_tools_untouched(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    for tool in ("write_file", "patch", "search_files", "code_search"):
        assert hooks.on_grep_guard(tool_name=tool, args={"path": str(target)}) is None
