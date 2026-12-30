"""Auto-Index (t14): Callgraph-DB automatisch beim ersten Repo-Kontakt je Session."""

from __future__ import annotations

import importlib
import sys
import time
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _hooks():
    return importlib.import_module("code_intel.hooks")


def _call_graph():
    return importlib.import_module("code_intel._call_graph")


@pytest.fixture
def env(tmp_path, monkeypatch):
    hooks = _hooks()
    cg = _call_graph()
    hooks.reset_auto_index()
    root = tmp_path / "repo"
    root.mkdir()
    db = tmp_path / "cg.db"
    monkeypatch.setattr(cg, "_project_root_for", lambda target: root)
    monkeypatch.setattr(cg, "call_graph_db_path", lambda r: str(db))
    monkeypatch.setattr(hooks, "_head_commit_time", lambda r: None)
    yield hooks, cg, root, db
    hooks.reset_auto_index()


def _fake_ensure(calls, result=None):
    def ensure(root, *, force=False, time_budget_s=5.0):
        calls.append(str(root))
        return result if result is not None else {
            "root": str(root), "files": 3, "defs": 5, "calls": 7,
            "changed": 3, "removed": 0, "truncated": False, "unparsed": 0,
        }

    return ensure


class TestAutoIndexHint:
    def test_missing_db_builds_and_reports_numbers(self, env, monkeypatch):
        hooks, cg, root, db = env
        calls: list = []
        monkeypatch.setattr(cg, "ensure_call_graph", _fake_ensure(calls))

        line = hooks.auto_index_hint("/repo/app.py", "s1")

        assert calls == [str(root)]
        assert line.startswith("code_intel auto-index:")
        assert "3 Dateien" in line and "5 Symbole" in line and "7 Aufruf(e)" in line
        assert "repo" in line

    def test_once_per_session_and_repo(self, env, monkeypatch):
        hooks, cg, root, db = env
        calls: list = []
        monkeypatch.setattr(cg, "ensure_call_graph", _fake_ensure(calls))

        assert hooks.auto_index_hint("/repo/app.py", "s1")
        assert hooks.auto_index_hint("/repo/other.py", "s1") == ""
        assert len(calls) == 1

    def test_other_session_builds_again(self, env, monkeypatch):
        hooks, cg, root, db = env
        calls: list = []
        monkeypatch.setattr(cg, "ensure_call_graph", _fake_ensure(calls))

        assert hooks.auto_index_hint("/repo/app.py", "s1")
        assert hooks.auto_index_hint("/repo/app.py", "s2")
        assert len(calls) == 2

    def test_fresh_db_is_not_rebuilt(self, env, monkeypatch):
        hooks, cg, root, db = env
        db.write_text("", encoding="utf-8")
        calls: list = []
        monkeypatch.setattr(cg, "ensure_call_graph", _fake_ensure(calls))

        assert hooks.auto_index_hint("/repo/app.py", "s1") == ""
        assert calls == []

    def test_db_older_than_head_is_refreshed(self, env, monkeypatch):
        hooks, cg, root, db = env
        db.write_text("", encoding="utf-8")
        monkeypatch.setattr(hooks, "_head_commit_time", lambda r: time.time() + 3600)
        calls: list = []
        monkeypatch.setattr(cg, "ensure_call_graph", _fake_ensure(calls))

        line = hooks.auto_index_hint("/repo/app.py", "s1")

        assert calls and "3 Dateien" in line

    def test_ensure_error_is_silent_and_not_retried(self, env, monkeypatch):
        hooks, cg, root, db = env

        def boom(*_a, **_k):
            raise RuntimeError("kaputt")

        monkeypatch.setattr(cg, "ensure_call_graph", boom)
        assert hooks.auto_index_hint("/repo/app.py", "s1") == ""
        assert hooks.auto_index_hint("/repo/app.py", "s1") == ""

    def test_slow_ensure_times_out(self, env, monkeypatch):
        hooks, cg, root, db = env

        def slow(root, *, force=False, time_budget_s=5.0):
            time.sleep(2.0)
            return {"files": 1, "defs": 1, "calls": 1}

        monkeypatch.setattr(cg, "ensure_call_graph", slow)
        start = time.monotonic()
        assert hooks.auto_index_hint("/repo/app.py", "s1", timeout_s=0.05) == ""
        assert time.monotonic() - start < 1.0

    def test_empty_result_gives_no_line(self, env, monkeypatch):
        hooks, cg, root, db = env
        calls: list = []
        monkeypatch.setattr(cg, "ensure_call_graph",
                            _fake_ensure(calls, {"files": 0, "defs": 0, "calls": 0}))
        assert hooks.auto_index_hint("/repo/app.py", "s1") == ""


class TestPolicyIntegration:
    def test_read_file_replacement_appends_index_line(self, tmp_path, monkeypatch):
        policy = importlib.import_module("code_intel.policy")
        hooks = _hooks()
        target = tmp_path / "mod.py"
        target.write_text("def a():\n    return 1\n", encoding="utf-8")
        policy.reset_ticket_store()
        monkeypatch.setattr(hooks, "_overview_payload", lambda r, d: "OVERVIEW")
        monkeypatch.setattr(hooks, "_record_guard_usage", lambda *a, **k: None)
        monkeypatch.setattr(policy, "_impact_line", lambda r: "")
        monkeypatch.setattr(hooks, "auto_index_hint",
                            lambda r, sid="", *a, **k: "code_intel auto-index: 3 Dateien")

        out = policy._read_file_replacement({"path": str(target)}, "s1")

        assert out is not None and "OVERVIEW" in out
        assert out.endswith("\ncode_intel auto-index: 3 Dateien")

    def test_read_file_replacement_without_hint_unchanged(self, tmp_path, monkeypatch):
        policy = importlib.import_module("code_intel.policy")
        hooks = _hooks()
        target = tmp_path / "mod.py"
        target.write_text("def a():\n    return 1\n", encoding="utf-8")
        policy.reset_ticket_store()
        monkeypatch.setattr(hooks, "_overview_payload", lambda r, d: "OVERVIEW")
        monkeypatch.setattr(hooks, "_record_guard_usage", lambda *a, **k: None)
        monkeypatch.setattr(policy, "_impact_line", lambda r: "")
        monkeypatch.setattr(hooks, "auto_index_hint", lambda *a, **k: "")

        out = policy._read_file_replacement({"path": str(target)}, "s1")

        assert out is not None and "auto-index" not in out
