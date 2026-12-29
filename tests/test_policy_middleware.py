"""Tests fuer die tool_execution-Middleware (Policy p2).

Regelwerk: read_file auf Source liefert ohne Ticket (oder ganz ohne offset/limit)
die code_search-Uebersicht als ERFOLG statt eines Block-Fehlers; mit Ticket
(code_search/code_lsp der Session auf dieselbe Datei) laeuft next_call. Non-Source,
fehlende Dateien und Fehlerpfade bleiben passthrough (fail-open).
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

OK_RESULT = '{"status": "ok", "match_count": 2}'
ERR_RESULT = '{"status": "error", "error": "Path not found: x"}'
LINES = "<<LINES>>"


@pytest.fixture(scope="module")
def policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(autouse=True)
def _clean(policy, monkeypatch):
    for key in ("CODE_INTEL_POLICY", "CODE_INTEL_TICKET_TTL_MIN"):
        monkeypatch.delenv(key, raising=False)
    policy.reset_ticket_store()
    yield
    policy.reset_ticket_store()


def _make_py(tmp_path: Path, name: str = "mod.py") -> Path:
    target = tmp_path / name
    target.write_text(
        '"""Fixture."""\n\n\ndef foo(x):\n    return x + 1\n\n\ndef bar():\n    return foo(1)\n',
        encoding="utf-8",
    )
    return target


def _next(calls: list, value=LINES):
    def next_call(args):
        calls.append(args)
        return value

    return next_call


# ─── R1: read_file ohne Ticket -> Uebersicht ─────────────────────────────────


def test_read_file_source_without_ticket_returns_overview(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert calls == [], "next_call darf nicht laufen, wenn der Ersatz liefert"
    assert isinstance(result, str)
    assert "code_intel" in result
    assert "code_search" in result and "overview" in result
    assert '"status": "error"' not in result and "❌ Error" not in result
    assert "return x + 1" not in result, "Datei-Inhalt darf nicht im Ersatz stehen"


def test_read_file_range_without_ticket_returns_overview(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 120},
        next_call=_next(calls),
        session_id="s1",
    )

    assert calls == []
    assert "code_search" in result


def test_read_file_source_with_ticket_passes_through(policy, tmp_path):
    target = _make_py(tmp_path)
    policy.ticket_store().record("s1", str(target))
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 120},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES
    assert len(calls) == 1


def test_full_read_with_ticket_is_still_overview(policy, tmp_path):
    target = _make_py(tmp_path)
    policy.ticket_store().record("s1", str(target))
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert calls == []
    assert "code_search" in result


def test_ticket_is_bound_to_session(policy, tmp_path):
    target = _make_py(tmp_path)
    policy.ticket_store().record("s1", str(target))
    calls: list = []

    policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 50},
        next_call=_next(calls),
        session_id="s2",
    )

    assert calls == []


# ─── Passthrough ─────────────────────────────────────────────────────────────


def test_read_file_non_source_passes_through(policy, tmp_path):
    target = tmp_path / "notes.md"
    target.write_text("# Notizen\n", encoding="utf-8")
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_read_file_missing_file_passes_through(policy, tmp_path):
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(tmp_path / "gibtsnicht.py")},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_bad_args_never_raise(policy):
    calls: list = []
    assert policy.on_tool_execution(
        tool_name="read_file", args=None, next_call=_next(calls), session_id=""
    ) == LINES
    assert policy.on_tool_execution(
        tool_name="read_file", args={"path": 123}, next_call=_next(calls), session_id=""
    ) == LINES
    assert policy.on_tool_execution(
        tool_name="read_file", args={"offset": 1}, next_call=_next(calls), session_id=""
    ) == LINES
    assert len(calls) == 3


def test_other_tool_passes_through_unchanged(policy):
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="terminal",
        args={"command": "git status"},
        next_call=_next(calls, "git-out"),
        session_id="s1",
    )

    assert result == "git-out" and len(calls) == 1


# ─── Tickets durch code_search / code_lsp ────────────────────────────────────


def test_code_search_success_grants_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": str(target)},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    assert result == OK_RESULT and len(calls) == 1

    calls.clear()
    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 120},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_code_search_error_grants_no_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": str(target)},
        next_call=_next(calls, ERR_RESULT),
        session_id="s1",
    )
    assert result == ERR_RESULT
    calls.clear()

    policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 120},
        next_call=_next(calls),
        session_id="s1",
    )
    assert calls == [], "Fehler-result darf kein Ticket ausstellen"


def test_code_search_on_directory_grants_no_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "search", "query": "foo", "path": str(tmp_path)},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    calls.clear()

    policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 50},
        next_call=_next(calls),
        session_id="s1",
    )
    assert calls == []


def test_code_lsp_grants_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="code_lsp",
        args={"op": "references", "path": str(target), "line": 4},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    calls.clear()

    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_tool_call_bridge_grants_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="tool_call",
        args={"calls": [{"name": "code_lsp", "arguments": {
            "op": "references", "path": str(target), "line": 4}}]},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    calls.clear()

    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_tool_call_bridge_without_code_tools_grants_nothing(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="tool_call",
        args={"calls": [{"name": "code_graph", "arguments": {
            "op": "callers", "path": str(target)}}]},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    calls.clear()

    policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    )
    assert calls == []


# ─── policy_enforce=0 ────────────────────────────────────────────────────────


def test_policy_disabled_passes_read_file(policy, tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_POLICY", "0")
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_policy_disabled_records_no_tickets(policy, tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_POLICY", "0")
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": str(target)},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    assert len(policy.ticket_store()) == 0


# ─── Robuste Eingaben und Fail-open ──────────────────────────────────────────


def test_args_as_json_string_is_handled(policy, tmp_path):
    """Modelle liefern Argumente teils als JSON-String (Bridge-Pfade)."""
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args=json.dumps({"path": str(target)}),
        next_call=_next(calls),
        session_id="s1",
    )

    assert calls == [] and "code_search" in result


def test_args_scalar_json_string_is_passthrough(policy):
    calls: list = []
    assert policy.on_tool_execution(
        tool_name="read_file", args='"nur ein string"', next_call=_next(calls), session_id=""
    ) == LINES
    assert len(calls) == 1


def test_tool_call_calls_as_json_string_grants_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []
    inner = [{"name": "code_lsp", "arguments": {
        "op": "references", "path": str(target), "line": 4}}]

    policy.on_tool_execution(
        tool_name="tool_call",
        args={"calls": json.dumps(inner)},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    calls.clear()

    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_tool_call_calls_invalid_json_grants_nothing(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="tool_call",
        args={"calls": "kein json"},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )
    calls.clear()

    policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    )
    assert calls == []


def test_emoji_error_result_grants_no_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": str(target)},
        next_call=_next(calls, "❌ Error: kaputt"),
        session_id="s1",
    )
    calls.clear()

    policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    )
    assert calls == []


def test_non_string_result_is_not_an_error(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": str(target)},
        next_call=_next(calls, {"status": "ok"}),
        session_id="s1",
    )
    calls.clear()

    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "limit": 20},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_resolve_failure_passes_read_file_through(policy, tmp_path, monkeypatch):
    from code_intel import hooks as hooks_mod

    def _boom(*_a, **_kw):
        raise RuntimeError("aufloesen kaputt")

    monkeypatch.setattr(hooks_mod, "_resolve_guard_path", _boom)
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_middleware_fail_open_when_policy_enabled_raises(policy, tmp_path, monkeypatch):
    target = _make_py(tmp_path)
    calls: list = []

    def _boom():
        raise RuntimeError("settings kaputt")

    monkeypatch.setattr(policy, "policy_enabled", _boom)

    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_middleware_fail_open_when_replacement_raises(policy, tmp_path, monkeypatch):
    target = _make_py(tmp_path)
    calls: list = []

    def _boom(*_a, **_kw):
        raise RuntimeError("ersatz kaputt")

    monkeypatch.setattr(policy, "_read_file_replacement", _boom)

    assert policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=_next(calls),
        session_id="s1",
    ) == LINES
    assert len(calls) == 1


def test_middleware_fail_open_when_targets_raise(policy, monkeypatch):
    calls: list = []

    def _boom(*_a, **_kw):
        raise RuntimeError("targets kaputt")

    monkeypatch.setattr(policy, "_ticket_targets", _boom)

    assert policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": "/tmp/x.py"},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    ) == OK_RESULT
    assert len(calls) == 1


def test_ticket_record_failure_does_not_break_result(policy, tmp_path, monkeypatch):
    target = _make_py(tmp_path)
    calls: list = []

    def _boom(*_a, **_kw):
        raise RuntimeError("store kaputt")

    monkeypatch.setattr(policy, "_record_tickets", _boom)

    result = policy.on_tool_execution(
        tool_name="code_search",
        args={"op": "overview", "path": str(target)},
        next_call=_next(calls, OK_RESULT),
        session_id="s1",
    )

    assert result == OK_RESULT and len(calls) == 1
