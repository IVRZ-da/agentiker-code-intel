"""Trigger-Hooks (t5, 0.6.176): Auto-Diagnostics nach Edit, Pre-Commit-Hinweis,
Session-Start-Workspace-Uebersicht.

Die drei Trigger liefen frueher ueber die Dispatcher (code_review/security_scan
nur nach Aufruf); jetzt haengen sie an den natuerlichen Stellen: Edit-Ergebnis,
``git commit``, erste User-Nachricht einer Session.
"""
from __future__ import annotations

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel import hooks  # noqa: E402


# ─── Auto-Diagnostics nach Edit ─────────────────────────────────────────────


@pytest.fixture
def source_file(tmp_path):
    f = tmp_path / "mod.py"
    f.write_text("def alpha():\n    return 1\n", encoding="utf-8")
    return str(f)


@pytest.fixture
def diag_on(monkeypatch):
    import code_intel._settings as settings

    monkeypatch.setattr(settings, "get_setting", lambda key, *a, **k: True)
    monkeypatch.setattr(hooks, "_auto_diagnostics_line", lambda p, d: "diag-line")
    monkeypatch.setattr(hooks, "_auto_unused_line", lambda p, d: None)


def test_patch_gets_diagnostics_appended(diag_on, source_file):
    out = hooks.on_transform_tool_result(
        tool_name="patch", args={"path": source_file}, result="patched",
        session_id="s-trig-1",
    )
    assert out is not None and "diag-line" in out and out.startswith("patched")


@pytest.mark.parametrize("tool", [
    "code_refactor", "code_rename", "code_replace_body",
    "code_insert_before", "code_safe_delete", "code_format",
])
def test_code_edit_tools_get_diagnostics_too(diag_on, source_file, tool):
    out = hooks.on_transform_tool_result(
        tool_name=tool, args={"path": source_file}, result='{"status": "ok"}',
        session_id="s-trig-2",
    )
    assert out is not None and "diag-line" in out


def test_non_edit_tool_stays_untouched(diag_on, source_file):
    assert hooks.on_transform_tool_result(
        tool_name="code_search", args={"path": source_file}, result="hits",
        session_id="s-trig-3",
    ) is None


def test_no_diagnostics_means_result_untouched(monkeypatch, source_file):
    import code_intel._settings as settings

    monkeypatch.setattr(settings, "get_setting", lambda key, *a, **k: True)
    monkeypatch.setattr(hooks, "_auto_diagnostics_line", lambda p, d: None)
    monkeypatch.setattr(hooks, "_auto_unused_line", lambda p, d: None)
    assert hooks.on_transform_tool_result(
        tool_name="patch", args={"path": source_file}, result="patched",
        session_id="s-trig-4",
    ) == "patched"


# ─── Pre-Commit-Hinweis (security_scan / unused_finder) ────────────────────


def test_commit_gate_message_names_security_scan_and_unused_finder():
    from code_intel import hooks as h

    msg = h._commit_gate_message_for(2, "a.py, b.py", set())
    assert "security_scan" in msg and "unused_finder" in msg
    assert "diff_analysis" in msg


def test_commit_gate_message_marks_already_run_checks():
    from code_intel import hooks as h

    msg = h._commit_gate_message_for(
        1, "a.py", {"code_review:security_scan", "code_review:unused_finder"}
    )
    assert "security_scan" in msg and "erledigt" in msg
    msg2 = h._commit_gate_message_for(1, "a.py", {"code_review:diff_analysis"})
    assert "security_scan" in msg2 and "offen" in msg2


def test_commit_gate_blocks_and_mentions_new_checks(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(hooks, "_guard_enabled", lambda: True)
    monkeypatch.setattr(hooks, "_session_code_review_seen", lambda sid: False)
    monkeypatch.setattr(hooks, "_changed_source_files", lambda cwd: ["a.py"])
    monkeypatch.setattr(hooks, "_session_seen_ops", lambda sid: set())
    out = hooks.on_commit_gate(
        tool_name="terminal", args={"command": "git commit -m x"},
        session_id="s-trig-5",
    )
    assert out and out.get("action") == "block"
    assert "security_scan" in out["message"] and "unused_finder" in out["message"]


def test_commit_gate_allows_after_review(monkeypatch):
    monkeypatch.setattr(hooks, "_guard_enabled", lambda: True)
    monkeypatch.setattr(hooks, "_session_code_review_seen", lambda sid: True)
    assert hooks.on_commit_gate(
        tool_name="terminal", args={"command": "git commit -m x"}, session_id="s-trig-6",
    ) is None


# ─── Session-Start Workspace-Uebersicht ────────────────────────────────────


@pytest.fixture
def mini_repo(tmp_path):
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (root / "app.py").write_text("print(1)\n", encoding="utf-8")
    (root / "pkg" / "mod.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    return root


def _first_msg(text="analysiere app.py", sid="s-ov-1"):
    return {"session_id": sid, "user_message": text,
            "messages": [{"role": "user", "content": text}]}


def test_workspace_overview_on_first_message(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    line = hooks._workspace_overview_line(_first_msg())
    assert line and "Workspace" in line and "workspace_summary" in line
    assert "python" in line.lower()


def test_workspace_overview_only_once_per_session(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    assert hooks._workspace_overview_line(_first_msg(sid="s-ov-2")) is not None
    second = {"session_id": "s-ov-2", "user_message": "weiter",
              "messages": [{"role": "user", "content": "a"},
                           {"role": "assistant", "content": "b"},
                           {"role": "user", "content": "weiter"}]}
    assert hooks._workspace_overview_line(second) is None


def test_workspace_overview_skips_subagents(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    msg = _first_msg(sid="s-ov-3")
    msg["parent_session_id"] = "parent-1"
    assert hooks._workspace_overview_line(msg) is None


def test_workspace_overview_skips_generic_chat(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    msg = _first_msg("how are you?", sid="s-ov-7")
    assert hooks._workspace_overview_line(msg) is None


def test_workspace_overview_handles_broken_messages(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    for bad in ("not a list", [], [{"role": "assistant", "content": "x"}]):
        assert hooks._workspace_overview_line(
            {"session_id": "s-ov-8", "messages": bad}
        ) is None


def test_workspace_overview_skips_non_project_dir(monkeypatch, tmp_path):
    hooks.reset_session_overview_state()
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "note.txt").write_text("hallo", encoding="utf-8")
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(plain))
    assert hooks._workspace_overview_line(_first_msg(sid="s-ov-4")) is None


def test_workspace_overview_can_be_switched_off(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setenv("CODE_INTEL_SESSION_OVERVIEW", "0")
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    assert hooks._workspace_overview_line(_first_msg(sid="s-ov-5")) is None


def test_pre_llm_call_includes_workspace_overview(monkeypatch, mini_repo):
    hooks.reset_session_overview_state()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(mini_repo))
    monkeypatch.setattr(hooks, "_code_intent_hint", lambda kwargs: None)
    monkeypatch.setattr(hooks, "_bughunt_intent_hint", lambda kwargs: None)
    monkeypatch.setattr(hooks, "_child_steering_text", lambda kwargs: None)
    monkeypatch.setattr(hooks, "_child_intent_hint", lambda kwargs: None)
    monkeypatch.setattr(hooks, "_pre_llm_call_inject_context", lambda **kw: None)
    monkeypatch.setattr(hooks, "_project_context_line", lambda kwargs: None)
    out = hooks.on_pre_llm_call(**_first_msg(sid="s-ov-6"))
    assert out and "Workspace" in out
