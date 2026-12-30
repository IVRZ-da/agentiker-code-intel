"""Tests fuer dashboard/plugin_api.py (Dashboard-Tab "Code Intel").

Der Router wird per Pfad geladen (wie im Dashboard-Prozess) und in eine kleine
FastAPI-App gehaengt. ``_save_setting`` wird gemockt — es wird NIE in die echte
config.yaml geschrieben.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

ENV_KEYS = (
    "CODE_INTEL_GREP_GUARD",
    "CODE_INTEL_READ_FILE_GUARD",
    "CODE_INTEL_SEARCH_FILES_GUARD",
    "CODE_INTEL_LOG_LEVEL",
    "CODE_INTEL_BACKUP_DIR",
)


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PLUGIN_USAGE_LOG", str(tmp_path / "usage.jsonl"))
    spec = importlib.util.spec_from_file_location(
        "code_intel_dashboard_api_under_test", PLUGIN_DIR / "dashboard" / "plugin_api.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Wie Hermes' import_user_code: Modul waehrend exec in sys.modules, sonst kann
    # pydantic die String-Annotationen (from __future__ import annotations) nicht aufloesen.
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    module._settings.reset_cache()
    app = FastAPI()
    app.include_router(module.router)
    return {"module": module, "client": TestClient(app), "home": tmp_path}


def _write_config(home: Path, settings: dict) -> None:
    (home / "config.yaml").write_text(
        yaml.safe_dump({"plugins": {"entries": {"agentiker-code-intel": {"settings": settings}}}}),
        encoding="utf-8",
    )


def _write_usage(path: Path, records: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


# ─── GET /status ────────────────────────────────────────────────────────────


def test_status_lists_all_settings_with_source(api):
    _write_config(api["home"], {"read_file_guard": False})
    api["module"]._settings.reset_cache()
    resp = api["client"].get("/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["plugin"] == "agentiker-code-intel"
    assert data["version"] == (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()
    settings = data["settings"]
    assert set(settings) == {
        "grep_guard", "read_file_guard", "search_files_guard",
        "policy_enforce", "ticket_ttl_min", "log_level", "backup_dir",
        "transform_enabled", "eager_tools",
    }
    assert settings["read_file_guard"]["value"] is False
    assert settings["read_file_guard"]["source"] == "config"
    assert settings["grep_guard"]["value"] is True
    assert settings["grep_guard"]["source"] == "default"
    assert settings["log_level"]["live"] is False
    assert data["readonly"]["namespaces"] in (True, False)
    assert isinstance(data["readonly"]["tool_profile"], str)


def test_status_readonly_reflects_env(api, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "0")
    monkeypatch.setenv("CODE_INTEL_TOOL_PROFILE", "ALL")
    data = api["client"].get("/status").json()
    assert data["readonly"]["namespaces"] is False
    assert data["readonly"]["tool_profile"] == "all"


def test_status_tool_profile_is_effective_value(api, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_TOOL_PROFILE", "bogus")
    assert api["client"].get("/status").json()["readonly"]["tool_profile"] == "all"
    monkeypatch.setenv("CODE_INTEL_TOOL_PROFILE", "")
    assert api["client"].get("/status").json()["readonly"]["tool_profile"] == "all"
    monkeypatch.setenv("CODE_INTEL_TOOL_PROFILE", "LSP")
    assert api["client"].get("/status").json()["readonly"]["tool_profile"] == "lsp"


def test_status_log_level_null_falls_back_to_default(api):
    _write_config(api["home"], {"log_level": None})
    api["module"]._settings.reset_cache()
    s = api["client"].get("/status").json()["settings"]["log_level"]
    assert s["value"] == "WARNING"
    assert s["source"] == "default"


def test_status_usage_counts_guard_separately(api):
    now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    recent = now.isoformat(timespec="seconds")
    old = (now - __import__("datetime").timedelta(days=30)).isoformat(timespec="seconds")
    _write_usage(api["home"] / "usage.jsonl", [
        {"ts": recent, "plugin": "code_intel", "tool": "code_search", "op": "search", "error": False},
        {"ts": recent, "plugin": "code_intel", "tool": "code_lsp", "op": "references", "error": True},
        {"ts": recent, "plugin": "code_intel", "tool": "code_search", "op": "overview", "origin": "guard"},
        {"ts": old, "plugin": "code_intel", "tool": "code_search", "op": "search", "error": False},
        {"ts": recent, "plugin": "firecrawl", "tool": "mcp__firecrawl__firecrawl_search", "error": False},
    ])
    usage = api["client"].get("/status").json()["usage"]
    assert usage["available"] is True
    assert usage["calls"] == 2          # nur code_intel; firecrawl und alter Eintrag fallen raus
    assert usage["guard_served"] == 1
    assert usage["errors"] == 1
    assert usage["top_tools"]["code_search"] == 1
    assert "mcp__firecrawl__firecrawl_search" not in usage["top_tools"]


def test_status_usage_missing_log_is_not_an_error(api):
    usage = api["client"].get("/status").json()["usage"]
    assert usage["available"] is False


# ─── PUT /settings ──────────────────────────────────────────────────────────


def test_put_settings_writes_validated_value(api, monkeypatch):
    calls = []
    monkeypatch.setattr(api["module"], "_save_setting", lambda key, value: calls.append((key, value)))
    resp = api["client"].put("/settings", json={"values": {"grep_guard": "0", "log_level": "info"}})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert sorted(body["written"]) == ["grep_guard", "log_level"]
    assert ("grep_guard", False) in calls
    assert ("log_level", "INFO") in calls
    assert body["settings"]["grep_guard"]["value"] is True  # Resolver unveraendert (Mock schreibt nicht)


def test_put_settings_rejects_unknown_key(api, monkeypatch):
    called = []
    monkeypatch.setattr(api["module"], "_save_setting", lambda key, value: called.append(key))
    resp = api["client"].put("/settings", json={"values": {"gibts_nicht": True}})
    assert resp.status_code == 400
    assert "Unbekannte Einstellung" in resp.json()["detail"]
    assert called == []


def test_put_settings_rejects_wrong_type_before_writing(api, monkeypatch):
    called = []
    monkeypatch.setattr(api["module"], "_save_setting", lambda key, value: called.append(key))
    resp = api["client"].put("/settings", json={"values": {"grep_guard": False, "log_level": "laut"}})
    assert resp.status_code == 400
    assert called == []  # alles-oder-nichts


def test_put_settings_rejects_empty_body(api):
    assert api["client"].put("/settings", json={"values": {}}).status_code == 400


def test_put_settings_returns_503_without_hermes_module(api, monkeypatch):
    def boom(key, value):
        raise ImportError("hermes_cli fehlt")

    monkeypatch.setattr(api["module"], "_save_setting", boom)
    resp = api["client"].put("/settings", json={"values": {"grep_guard": False}})
    assert resp.status_code == 503
    assert "plugins_state" in resp.json()["detail"]


def test_put_settings_returns_403_on_managed_install(api, monkeypatch):
    def boom(key, value):
        raise PermissionError("administrator-managed")

    monkeypatch.setattr(api["module"], "_save_setting", boom)
    resp = api["client"].put("/settings", json={"values": {"grep_guard": False}})
    assert resp.status_code == 403


def test_put_settings_reports_partial_write_on_second_key(api, monkeypatch):
    calls = []

    def flaky(key, value):
        if key == "log_level":
            raise OSError("disk voll")
        calls.append(key)

    monkeypatch.setattr(api["module"], "_save_setting", flaky)
    resp = api["client"].put("/settings", json={"values": {"grep_guard": False, "log_level": "INFO"}})
    assert resp.status_code == 500
    detail = resp.json()["detail"]
    assert "grep_guard" in detail and "geschrieben" in detail
    assert calls == ["grep_guard"]


def test_save_setting_writes_through_plugins_state(api, monkeypatch):
    """Der echte _save_setting-Pfad: importiert hermes_cli.plugins_state und ruft es."""
    recorded = {}

    class FakeState:
        @staticmethod
        def save_plugin_setting(plugin_id, segments, value):
            recorded["args"] = (plugin_id, segments, value)

    fake = type("FakePluginsState", (), {"save_plugin_setting": staticmethod(FakeState.save_plugin_setting)})
    monkeypatch.setitem(sys.modules, "hermes_cli.plugins_state", fake)
    api["module"]._save_setting("backup_dir", "/tmp/x")
    assert recorded["args"] == ("agentiker-code-intel", ("backup_dir",), "/tmp/x")


# ─── GET /usage + GET /events ───────────────────────────────────────────────


def _iso(days_ago: int = 0) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")


def test_usage_report_aggregates_and_filters(api):
    _write_usage(api["home"] / "usage.jsonl", [
        {"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "search", "error": False,
         "session_id": "a"},
        {"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "overview", "error": True,
         "session_id": "a"},
        {"ts": _iso(1), "plugin": "code_intel", "tool": "code_search", "op": "overview", "error": False,
         "session_id": "b"},
        {"ts": _iso(1), "plugin": "code_intel", "tool": "code_search", "op": "overview", "origin": "guard"},
        {"ts": _iso(0), "plugin": "firecrawl", "tool": "firecrawl_search", "op": "search"},
        {"ts": _iso(0), "plugin": "scout", "tool": "scout_x", "op": "y"},
        {"ts": _iso(0), "plugin": None, "tool": "code_search", "op": "search"},
        {"ts": _iso(0), "tool": "code_search", "op": "search"},
        {"ts": _iso(0), "plugin": "code_intel", "op": "search", "event": "session_ops"},
        {"ts": _iso(0), "plugin": "code_intel", "tool": "", "op": "search"},
        {"ts": _iso(30), "plugin": "code_intel", "tool": "code_search", "op": "search"},
    ])
    data = api["client"].get("/usage?days=7").json()
    assert data["available"] is True
    assert data["days"] == 7
    assert data["calls"] == 3
    assert data["errors"] == 1
    assert data["guard_served"] == 1
    assert data["sessions"] == 2
    assert data["error_rate"] == round(1 / 3, 4)
    assert data["by_tool"] == {"code_search": 3}
    assert "" not in data["by_tool"]
    assert data["by_op"] == {"overview": 2, "search": 1}
    assert data["errors_by_tool_op"] == [{"tool": "code_search", "op": "overview", "count": 1}]
    assert data["guard_by_tool"] == {"code_search": 1}
    assert len(data["per_day"]) == 7
    assert data["per_day"][-1]["calls"] == 2
    assert data["per_day"][-2]["calls"] == 1
    assert data["per_day"][-2]["guard"] == 1


def test_usage_days_bounds(api):
    _write_usage(api["home"] / "usage.jsonl", [])
    assert api["client"].get("/usage?days=0").status_code == 400
    assert api["client"].get("/usage?days=91").status_code == 400
    assert api["client"].get("/usage?days=1").status_code == 200
    assert api["client"].get("/usage?days=90").status_code == 200


def test_usage_missing_log_is_not_an_error(api):
    data = api["client"].get("/usage").json()
    assert data["available"] is False
    assert data["days"] == 7
    ev = api["client"].get("/events").json()
    assert ev["available"] is False
    assert ev["guards"] == []
    assert ev["errors"] == []


def test_usage_reads_incrementally_after_append(api):
    path = api["home"] / "usage.jsonl"
    _write_usage(path, [{"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "search"}])
    assert api["client"].get("/usage").json()["calls"] == 1
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": _iso(0), "plugin": "code_intel", "tool": "code_lsp", "op": "hover"}) + "\n")
    data = api["client"].get("/usage").json()
    assert data["calls"] == 2
    assert data["by_tool"] == {"code_lsp": 1, "code_search": 1}


def test_usage_incomplete_last_line_waits(api):
    path = api["home"] / "usage.jsonl"
    good = json.dumps({"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "search"})
    late = json.dumps({"ts": _iso(0), "plugin": "code_intel", "tool": "code_lsp", "op": "hover"})
    path.write_text(good + "\n" + late[:10], encoding="utf-8")
    assert api["client"].get("/usage").json()["calls"] == 1
    with path.open("a", encoding="utf-8") as fh:
        fh.write(late[10:] + "\n")
    assert api["client"].get("/usage").json()["calls"] == 2


def test_events_latest_guards_and_errors(api):
    recs = []
    for i in range(25):
        recs.append({"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": f"op{i}",
                     "origin": "guard"})
        recs.append({"ts": _iso(0), "plugin": "code_intel", "tool": "code_lsp", "op": f"e{i}", "error": True})
    _write_usage(api["home"] / "usage.jsonl", recs)
    ev = api["client"].get("/events").json()
    assert ev["available"] is True
    assert len(ev["guards"]) == 20
    assert len(ev["errors"]) == 20
    assert ev["guards"][0]["op"] == "op24"
    assert ev["errors"][0]["op"] == "e24"
    assert ev["guards"][0]["kind"] == "guard"
    assert ev["errors"][0]["kind"] == "error"
    assert set(ev["guards"][0]) >= {"ts", "tool", "op", "kind"}


def test_usage_errors_with_empty_op_keep_tool_key(api):
    _write_usage(api["home"] / "usage.jsonl", [
        {"ts": _iso(0), "plugin": "code_intel", "tool": "code_lsp", "op": "", "error": True},
        {"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "search"},
    ])
    data = api["client"].get("/usage").json()
    assert data["errors_by_tool_op"] == [{"tool": "code_lsp", "op": "", "count": 1}]
    assert "" not in data["by_op"]
    assert data["by_tool"] == {"code_lsp": 1, "code_search": 1}


def test_usage_top_tools_never_has_empty_key(api):
    recs = [{"ts": _iso(0), "plugin": "code_intel", "tool": f"tool_{i}", "op": "x"} for i in range(12)]
    recs.append({"ts": _iso(0), "plugin": "code_intel", "tool": "", "op": "x"})
    _write_usage(api["home"] / "usage.jsonl", recs)
    data = api["client"].get("/usage").json()
    assert "" not in data["top_tools"]
    assert len(data["top_tools"]) == 8
    assert data["calls"] == 12


def test_usage_truncate_resets_aggregate(api):
    path = api["home"] / "usage.jsonl"
    recs = [{"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "search"}] * 3
    _write_usage(path, recs)
    assert api["client"].get("/usage").json()["calls"] == 3
    _write_usage(path, [{"ts": _iso(0), "plugin": "code_intel", "tool": "code_lsp", "op": "hover"}])
    data = api["client"].get("/usage").json()
    assert data["calls"] == 1
    assert data["by_tool"] == {"code_lsp": 1}


def test_usage_tail_window_reads_only_tail(api, monkeypatch):
    path = api["home"] / "usage.jsonl"
    recs = [{"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "search"} for _ in range(40)]
    _write_usage(path, recs)
    full = api["client"].get("/usage").json()["calls"]
    assert full == 40
    api["module"]._USAGE_MAX_BYTES = 1000
    api["module"]._AGG.update({"key": None, "agg": None, "offset": 0, "size": -1, "mtime": -1})
    data = api["client"].get("/usage").json()
    assert data["calls"] < full
    assert data["calls"] > 0


def test_events_include_session_id(api):
    _write_usage(api["home"] / "usage.jsonl", [
        {"ts": _iso(0), "plugin": "code_intel", "tool": "code_lsp", "op": "references",
         "error": True, "session_id": "sess-42"},
        {"ts": _iso(0), "plugin": "code_intel", "tool": "code_search", "op": "overview",
         "origin": "guard", "session_id": "sess-7"},
    ])
    ev = api["client"].get("/events").json()
    assert ev["errors"][0]["session_id"] == "sess-42"
    assert ev["guards"][0]["session_id"] == "sess-7"
