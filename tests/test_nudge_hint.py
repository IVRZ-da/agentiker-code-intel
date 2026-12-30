"""Nudge-Zaehler (t16): 3 code-lose Calls in Folge -> eine Nudge-Zeile am naechsten Ergebnis.

Module werden erst im Test geladen (conftest loescht code_intel.* zwischen Tests).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean():
    _hooks().reset_nudge_state()
    yield
    _hooks().reset_nudge_state()


def _post(tool: str, args: dict | None = None, sid: str = "s1"):
    _hooks().on_nudge_post_tool_call(tool_name=tool, args=args or {}, session_id=sid)


def _take(sid: str = "s1", result: "str | None" = "OK", tool: str = "terminal",
          args: dict | None = None):
    return _hooks().on_transform_tool_result(
        tool_name=tool, args=args or {}, result=result, session_id=sid,
    )


class TestNudge:
    def test_third_code_losing_call_sets_nudge_for_next_result(self):
        _post("read_file", {"path": "src/app.py"})
        _post("read_file", {"path": "src/app.py"})
        assert _take() is None
        _post("read_file", {"path": "src/app.py"})

        out = _take()
        assert isinstance(out, str) and out.startswith("OK\ncode_intel nudge:")
        assert 'code_search op="overview" path="src/app.py"' in out
        assert _take() is None, "Nudge ist EINE Zeile, danach leer"

    def test_code_call_resets_streak(self):
        _post("read_file", {"path": "a.py"})
        _post("read_file", {"path": "a.py"})
        _post("code_search", {"op": "overview"})
        _post("read_file", {"path": "a.py"})
        _post("read_file", {"path": "a.py"})
        assert _take() is None
        _post("read_file", {"path": "a.py"})
        assert _take() is not None

    def test_terminal_grep_counts_ls_does_not(self):
        for _ in range(3):
            _post("terminal", {"command": "grep -rn foo src/app.py"})
        out = _take()
        assert out is not None and "src/app.py" in out

        other = "s2"
        for _ in range(5):
            _post("terminal", {"command": "ls -la"}, sid=other)
        assert _take(sid=other) is None

    def test_session_separation(self):
        for _ in range(3):
            _post("read_file", {"path": "a.py"}, sid="s1")
        assert _take(sid="s2") is None
        assert _take(sid="s1") is not None

    def test_pending_survives_non_string_result(self):
        for _ in range(3):
            _post("read_file", {"path": "a.py"})
        assert _take(result=None) is None
        assert _take(result="frisch") is not None

    def test_cooldown_waits_five_calls(self):
        for _ in range(3):
            _post("read_file", {"path": "a.py"})
        assert _take() is not None
        # direkt danach: 3 code-lose Calls -> noch kein neuer Nudge (Drossel 5)
        for _ in range(3):
            _post("read_file", {"path": "a.py"})
        assert _take() is None
        _post("skill_view", {})
        _post("skill_view", {})
        _post("read_file", {"path": "a.py"})
        assert _take() is not None

    def test_max_three_per_session(self):
        emitted = 0
        for _ in range(12):
            for _ in range(3):
                _post("read_file", {"path": "a.py"})
            if _take() is not None:
                emitted += 1
            for _ in range(5):
                _post("skill_view", {})
        assert emitted == 3

    def test_generic_nudge_without_path(self):
        for _ in range(3):
            _post("read_file", {})
        out = _take()
        assert out is not None and "code_search" in out and "query=" in out
