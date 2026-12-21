"""Die Nutzungs-Messung schreibt eine Zeile pro bughunt-Aufruf und nie eine für Fremd-Tools."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from code_intel.bughunt._compat import usage  # noqa: E402


@pytest.fixture()
def logfile(tmp_path, monkeypatch):
    target = tmp_path / "plugin-usage.jsonl"
    monkeypatch.setenv(usage.LOG_ENV, str(target))
    return target


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_records_dispatcher_call_with_op(logfile):
    usage.on_post_tool_call(tool_name="bughunt", arguments={"op": "scan", "patterns": ["x"]},
                            session_id="s1")
    (row,) = _rows(logfile)
    assert row["plugin"] == "code_intel"
    assert row["tool"] == "bughunt"
    assert row["op"] == "scan"
    assert row["session_id"] == "s1"
    assert row["error"] is False
    assert row["ts"].endswith("+00:00")


def test_accepts_json_string_arguments(logfile):
    usage.on_post_tool_call(tool_name="bughunt", arguments='{"op": "scan", "path": "."}')
    assert _rows(logfile)[0]["op"] == "scan"


def test_counts_legacy_tool_names(logfile):
    usage.on_post_tool_call(tool_name="bug_hunt_save")
    usage.on_post_tool_call(tool_name="bug_hunt_scan")
    assert [r["tool"] for r in _rows(logfile)] == ["bug_hunt_save", "bug_hunt_scan"]


def test_ignores_foreign_tools(logfile):
    for name in ("read_file", "terminal", "code_search", "plan_create"):
        usage.on_post_tool_call(tool_name=name, arguments={"op": "x"})
    assert not logfile.exists() or _rows(logfile) == []


def test_never_raises_on_bad_payload(logfile):
    usage.on_post_tool_call(tool_name="bughunt", arguments="{kein json")
    usage.on_post_tool_call()  # ohne tool_name
    (row,) = _rows(logfile)
    assert row["op"] is None


# ─── Fehlerflag (Host-Vertrag: status/error_type/error_message) ───────────

def test_status_error_sets_error_flag(logfile):
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "scan"}, status="error",
                            error_type="ValueError", error_message="kaputt")
    row = _rows(logfile)[0]
    assert row["error"] is True
    assert row["status"] == "error"


def test_status_ok_keeps_error_flag_false(logfile):
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "list"}, status="ok")
    row = _rows(logfile)[0]
    assert row["error"] is False
    assert row["status"] == "ok"


def test_status_alias_values_are_not_errors(logfile):
    for status in ("success", "completed", "succeeded", "", " OK "):
        usage.on_post_tool_call(tool_name="bughunt", args={"op": "list"}, status=status)
    assert [r["error"] for r in _rows(logfile)] == [False] * 5


def test_error_type_without_status_is_an_error(logfile):
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "list"},
                            error_message="timeout")
    assert _rows(logfile)[0]["error"] is True


def test_explicit_is_error_and_error_string(logfile):
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "list"}, is_error=True)
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "list"}, error=False)
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "list"}, error="error")
    assert [r["error"] for r in _rows(logfile)] == [True, False, True]


def test_args_key_is_read_like_the_host_sends_it(logfile):
    usage.on_post_tool_call(tool_name="bughunt", args={"op": "scan"})
    assert _rows(logfile)[0]["op"] == "scan"
