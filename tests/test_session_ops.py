"""Session-Op-Tracking (t7): genutzte code_*-Ops je Session + Bilanz am Session-Ende."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

usage = importlib.import_module("code_intel.usage")


@pytest.fixture(autouse=True)
def _log(tmp_path, monkeypatch):
    log = tmp_path / "usage.jsonl"
    monkeypatch.setenv("PLUGIN_USAGE_LOG", str(log))
    usage.reset_session_ops()
    yield log
    usage.reset_session_ops()


def _lines(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def _call(tool="code_search", op: "str | None" = "search", session_id="s1", status="ok"):
    args = {"op": op} if op is not None else {}
    usage.on_post_tool_call(tool_name=tool, args=args, session_id=session_id, status=status)


class TestSessionOps:
    def test_ops_are_collected_per_session(self):
        _call(op="search")
        _call(op="overview")
        _call(tool="code_graph", op="callers")
        assert usage.session_ops("s1") == {
            "code_search:search", "code_search:overview", "code_graph:callers",
        }

    def test_tool_without_op_is_tracked_as_tool_name(self):
        _call(tool="code_lsp", op=None)
        assert usage.session_ops("s1") == {"code_lsp"}

    def test_sessions_are_separated(self):
        _call(op="search", session_id="s1")
        _call(op="capsule", session_id="s2")
        assert usage.session_ops("s1") == {"code_search:search"}
        assert usage.session_ops("s2") == {"code_search:capsule"}

    def test_error_calls_are_not_counted(self):
        _call(op="search", status="error")
        assert usage.session_ops("s1") == set()

    def test_other_tools_are_ignored(self):
        _call(tool="terminal", op=None)
        assert usage.session_ops("s1") == set()
        assert usage.session_ops("-") == set()

    def test_reset_clears_all(self):
        _call(op="search")
        usage.reset_session_ops()
        assert usage.session_ops("s1") == set()

    def test_guard_served_counts_for_session(self):
        usage.record_guard_served("code_search", "overview", "s1")
        assert "code_search:overview" in usage.session_ops("s1")


class TestSessionFinalize:
    def test_finalize_writes_summary_line(self, _log):
        _call(op="search")
        _call(op="overview")
        usage.on_session_finalize(session_id="s1")

        summaries = [r for r in _lines(_log) if r.get("event") == "session_ops"]
        assert len(summaries) == 1
        summary = summaries[0]
        assert summary["session_id"] == "s1"
        assert summary["ops_distinct"] == 2
        assert summary["ops"] == ["code_search:overview", "code_search:search"]

    def test_finalize_without_ops_writes_nothing(self, _log):
        usage.on_session_finalize(session_id="leer")
        assert _lines(_log) == []

    def test_finalize_is_single_shot(self, _log):
        _call(op="search")
        usage.on_session_finalize(session_id="s1")
        usage.on_session_finalize(session_id="s1")
        assert len([r for r in _lines(_log) if r.get("event") == "session_ops"]) == 1

    def test_finalize_never_raises(self, monkeypatch):
        _call(op="search")
        monkeypatch.setattr(usage, "log_path",
                            lambda: (_ for _ in ()).throw(RuntimeError("kaputt")))
        usage.on_session_finalize(session_id="s1")  # darf nicht werfen
