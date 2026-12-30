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
