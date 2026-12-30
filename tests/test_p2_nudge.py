"""P2/t11: Nudge nach Tool-Art trennen — patch/write_file -> code_edit, Lesen -> overview."""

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


def _take(sid: str = "s1"):
    return _hooks().on_transform_tool_result(
        tool_name="terminal", args={}, result="OK", session_id=sid,
    )


def test_patch_streak_suggests_code_edit():
    for _ in range(3):
        _post("patch", {"path": "src/app.py"})
    out = _take()
    assert out is not None
    assert 'code_edit op="replace_body"' in out, out
    assert "src/app.py" in out
    assert 'code_search op="overview"' not in out, out


def test_write_file_streak_never_suggests_replace_body():
    # t4: erste write_file auf neuen Pfad zaehlt nicht; danach zaehlt es,
    # bekommt aber NIE den code_edit replace_body-Hinweis.
    for i in range(4):
        _post("write_file", {"path": "src/new.py", "content": f"def f{i}():\n    pass\n"})
    out = _take()
    assert out is not None
    assert "replace_body" not in out, out
    assert 'code_search op="overview" path="src/new.py"' in out, out


def test_read_streak_still_suggests_overview():
    for _ in range(3):
        _post("read_file", {"path": "src/app.py"})
    out = _take()
    assert out is not None
    assert 'code_search op="overview" path="src/app.py"' in out, out
    assert "code_edit" not in out, out


def test_last_tool_wins_in_mixed_streak():
    _post("read_file", {"path": "src/app.py"})
    _post("patch", {"path": "src/app.py"})
    _post("patch", {"path": "src/app.py"})
    out = _take()
    assert out is not None and 'code_edit op="replace_body"' in out, out
