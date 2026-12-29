"""Tests: ungueltige Hunt-ID meldet Validierungsfehler statt 'Datei bleibt erhalten' (0.6.167)."""

import importlib
import json


def _ok(raw):
    return json.loads(raw) if isinstance(raw, str) else raw


def _persistence():
    return importlib.import_module("code_intel.bughunt.core.persistence")


def _handlers():
    return importlib.import_module("code_intel.bughunt.bughunt_tools")


class TestValidationError:
    def test_valid_id_is_none(self):
        per = _persistence()
        assert per.session_id_validation_error("6038c12b-159") is None

    def test_host_id_names_hunt_id_and_host_session(self):
        per = _persistence()
        host = "local-" + "ab" * 32
        msg = per.session_id_validation_error(host)
        assert msg and "hunt_id" in msg and "Host-Session-ID" in msg
        assert "bleibt erhalten" not in msg

    def test_path_traversal_rejected(self):
        per = _persistence()
        msg = per.session_id_validation_error("../evil")
        assert msg and "hunt_id" in msg

    def test_long_non_host_id_is_not_called_host_session(self):
        per = _persistence()
        msg = per.session_id_validation_error("x" * 70)
        assert msg and "64 Zeichen" in msg and "Host-Session-ID" not in msg

    def test_history_explicit_local_hunt_id_reports_validation(self, monkeypatch, tmp_path):
        per = _persistence()
        monkeypatch.setattr(per, "SESSIONS_DIR", tmp_path)
        tools = _handlers()
        out = _ok(tools.bug_hunt_history({"hunt_id": "local-" + "ab" * 32}))
        assert out["status"] == "error"
        assert "Host-Session-ID" in out.get("error", "")

    def test_legacy_session_load_error_unchanged(self):
        per = _persistence()
        assert "ungueltige session_id" in (per.session_load_error("../evil") or "")


class TestHandlersRejectInvalidId:
    def test_list_host_id_no_corrupt_file_message(self, monkeypatch, tmp_path):
        per = _persistence()
        monkeypatch.setattr(per, "SESSIONS_DIR", tmp_path)
        tools = _handlers()
        host = "local-" + "ab" * 32
        out = _ok(tools.bug_hunt_list({"hunt_id": host}))
        assert out["status"] == "error"
        text = out.get("error", "") + out.get("message", "")
        assert "Host-Session-ID" in text and "hunt_id" in text
        assert "bleibt erhalten" not in text and "unlesbar" not in text

    def test_finding_host_id_no_corrupt_file_message(self, monkeypatch, tmp_path):
        per = _persistence()
        monkeypatch.setattr(per, "SESSIONS_DIR", tmp_path)
        tools = _handlers()
        out = _ok(tools.bug_hunt_finding({"hunt_id": "local-" + "ab" * 32, "title": "x"}))
        assert out["status"] == "error"
        assert "bleibt erhalten" not in out.get("error", "")

    def test_delete_invalid_id_reports_validation(self, monkeypatch, tmp_path):
        per = _persistence()
        monkeypatch.setattr(per, "SESSIONS_DIR", tmp_path)
        tools = _handlers()
        out = _ok(tools.bug_hunt_delete({"hunt_id": "../evil"}))
        assert out["deleted"] is False
        assert "hunt_id" in out["error"]

    def test_corrupt_file_still_reports_unreadable(self, monkeypatch, tmp_path):
        per = _persistence()
        monkeypatch.setattr(per, "SESSIONS_DIR", tmp_path)
        (tmp_path / "broken-1.json").write_text("{kaputt", encoding="utf-8")
        tools = _handlers()
        out = _ok(tools.bug_hunt_list({"hunt_id": "broken-1"}))
        text = out.get("error", "") + out.get("message", "")
        assert "unlesbar" in text and "bleibt erhalten" in text
