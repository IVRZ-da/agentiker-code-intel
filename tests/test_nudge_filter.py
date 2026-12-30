"""t4: Nudge-Filter — nur Source-Pfade zaehlen, write_file nie replace_body.

Messbasis: Nudge zaehlte in einer Session 4x falsch (MD-/Plan-Reads und
write_file auf neue Scratch-Dateien mit replace_body-Empfehlung).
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


def _take(sid: str = "s1", tool_name: str = "terminal"):
    return _hooks().on_transform_tool_result(
        tool_name=tool_name, args={}, result="OK", session_id=sid,
    )


def test_md_and_json_reads_do_not_count():
    for _ in range(5):
        _post("read_file", {"path": "/tmp/PLAN.md"})
        _post("read_file", {"path": "/tmp/state.json"})
        _post("search_files", {"pattern": "foo", "path": "/tmp/docs/README.md"})
    assert _take() is None


def test_source_paths_still_count():
    for _ in range(3):
        _post("read_file", {"path": "src/app.py"})
    out = _take()
    assert out is not None and "src/app.py" in out


def test_terminal_grep_on_non_source_does_not_count():
    for _ in range(5):
        _post("terminal", {"command": "grep -n foo /tmp/PLAN.md"})
    assert _take() is None


def test_build_artifact_does_not_count():
    for _ in range(5):
        _post("read_file", {"path": "node_modules/pkg/index.js"})
    assert _take() is None


def test_write_file_new_file_with_symbols_does_not_count():
    # Drei verschiedene neue Dateien: jede ist "first seen" -> kein Zaehler.
    for i in range(3):
        _post("write_file", {"path": f"src/new_{i}.py", "content": "def f():\n    return 1\n"})
    assert _take() is None


def test_write_file_without_symbols_does_not_count():
    for _ in range(5):
        _post("write_file", {"path": "src/scratch.py", "content": "x = 1\ny = 2\n"})
    assert _take() is None


def test_write_file_existing_with_symbols_counts_but_never_replace_body():
    content = "def f():\n    return 1\n"
    for _ in range(4):
        _post("write_file", {"path": "src/existing.py", "content": content})
    out = _take()
    assert out is not None
    assert "replace_body" not in out, out
    assert 'code_search op="overview"' in out, out


def test_pending_dropped_after_code_call():
    for _ in range(3):
        _post("read_file", {"path": "src/app.py"})
    assert _hooks()._nudge_state("s1").get("pending"), "Nudge muesste anstehen"
    _post("code_search", {"op": "overview", "path": "src/app.py"})
    assert _take() is None


def test_max_three_nudges_per_session():
    emitted = 0
    for _ in range(10):
        for _ in range(3):
            _post("read_file", {"path": "src/app.py"})
        if _take() is not None:
            emitted += 1
        for _ in range(5):
            _post("skill_view", {})
    assert emitted == 3


# ── Review t4 Runde 1 ──────────────────────────────────────────────────────


def test_search_files_directory_counts():
    for _ in range(3):
        _post("search_files", {"pattern": "foo", "path": "src"})
    out = _take()
    assert out is not None


def test_search_files_repo_root_dot_counts():
    for _ in range(3):
        _post("search_files", {"pattern": "foo", "path": "."})
    assert _take() is not None


def test_search_files_file_with_md_extension_does_not_count():
    for _ in range(5):
        _post("search_files", {"pattern": "foo", "path": "docs/PLAN.md"})
    assert _take() is None


def test_pub_fn_rust_symbols_count_for_write_file():
    content = "pub fn foo() -> i32 {\n    1\n}\n"
    assert _hooks()._DEF_RE.search(content) is not None
    for _ in range(4):
        _post("write_file", {"path": "src/lib.rs", "content": content})
    out = _take()
    assert out is not None and "replace_body" not in out


def test_seen_paths_normalized():
    content = "def f():\n    return 1\n"
    for _ in range(4):
        _post("write_file", {"path": "./src/a.py", "content": content})
    state = _hooks()._nudge_state("s1")
    assert __import__("os").path.abspath("src/a.py") in state["seen_paths"]
    out = _take()
    assert out is not None


def test_pending_dropped_when_code_tool_result_arrives_first():
    # Produktion: transform_tool_result von code_* feuert VOR post_tool_call.
    for _ in range(3):
        _post("read_file", {"path": "src/app.py"})
    assert _take(tool_name="code_search") is None
    state = _hooks()._nudge_state("s1")
    assert state["pending"] == ""
    assert state["emitted"] == 0


def test_discarded_pending_does_not_consume_budget():
    for _ in range(3):
        for _ in range(3):
            _post("read_file", {"path": "src/app.py"})
        _post("code_search", {"op": "overview", "path": "src/app.py"})  # verwirft pending
    assert _hooks()._nudge_state("s1")["emitted"] == 0
    for _ in range(3):
        _post("read_file", {"path": "src/app.py"})
    assert _take() is not None


def test_sessions_are_isolated():
    for _ in range(3):
        _post("read_file", {"path": "src/app.py"}, sid="s1")
    assert _take(sid="s2") is None
    assert _take(sid="s1") is not None
