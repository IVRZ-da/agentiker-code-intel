"""Welle 1 (0.6.160): bughunt-Dispatcher-Hilfe, session_context-Text, Scan-Pfad, Cleanup-Schutz."""

from __future__ import annotations

import json
import os
import pathlib
import time

import pytest


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _bughunt_handler():
    """Namespace-Handler der bughunt-Gruppe mit echtem Schema-Katalog."""
    from code_intel import namespaces as ns
    from code_intel.bughunt import bughunt_tools

    schema_path = (
        pathlib.Path(bughunt_tools.__file__).resolve().parent / "data" / "tool_schemas.json"
    )
    entries = json.loads(schema_path.read_text(encoding="utf-8"))
    catalog = {
        e["name"]: {
            "handler": getattr(bughunt_tools, e["handler_name"]),
            "schema": e["schema"],
        }
        for e in entries
    }
    return ns._make_handler("bughunt", ns.GROUPS["bughunt"]["ops"], catalog)


def _call(handler, args):
    out = handler(args)
    return json.loads(out) if isinstance(out, str) else out


# ---------------------------------------------------------------------------
# 1) Dispatcher-Hilfe fuer die bughunt-Gruppe kommt aus tool_schemas.json
# ---------------------------------------------------------------------------

class TestBughuntGroupHelp:
    def test_group_help_names_bughunt_required_fields(self):
        payload = _call(_bughunt_handler(), {"op": "help"})
        text = payload["help"]
        assert "op=export  required: session_id" in text
        assert "op=list  required: session_id" in text
        # Code-Metadaten (tier) duerfen hier nicht durchschlagen.
        assert "tier 3" not in text

    def test_op_help_for_bughunt_export_is_not_code_meta(self):
        payload = _call(_bughunt_handler(), {"op": "help", "query": "export"})
        text = payload["help"]
        assert "tool bughunt" in text
        assert "code_meta" not in text
        assert "required: session_id" in text

    def test_missing_required_hint_is_not_unknown_op(self):
        payload = _call(_bughunt_handler(), {"op": "list"})
        assert payload["status"] == "error"
        assert "requires session_id" in payload["error"]
        hint = payload.get("help", "")
        assert "unbekannter op" not in hint
        assert "op=list" in hint
        assert "code_meta" not in hint

    def test_triage_missing_finding_ids_hint(self):
        payload = _call(_bughunt_handler(), {"op": "triage", "session_id": "x"})
        assert payload["status"] == "error"
        assert "requires finding_ids" in payload["error"]
        assert "unbekannter op" not in payload.get("help", "")


# ---------------------------------------------------------------------------
# 2) session_context behauptet keine implizite Session-Auswahl mehr
# ---------------------------------------------------------------------------

def _close_all_open() -> None:
    import bughunt_core as core

    for entry in core.list_sessions():
        sid = entry.get("session_id") if isinstance(entry, dict) else None
        if not sid:
            continue
        session = core.load_session(sid)
        if session is not None and str(getattr(session, "status", "open")) == "open":
            session.close()
            core.save_session(session)


class TestSessionContextWording:
    def test_no_implicit_session_claim(self):
        from code_intel.bughunt.bughunt_hooks import _hook_cache, session_context
        import bughunt_core as core

        _close_all_open()
        _hook_cache.clear()
        tracker = core.get_tracker()
        tracker.reset()

        own = core.BugHuntSession(project="/own")
        own.add_finding(core.Finding(title="eigener Fund", severity="P2"))
        core.save_session(own)
        other = core.BugHuntSession(project="/fremd")
        other.add_finding(core.Finding(title="fremder Fund", severity="P0"))
        core.save_session(other)
        try:
            result = session_context()
            assert "zuletzt gestartete" not in result
            assert "session_id ist Pflicht" in result
            assert own.session_id in result and other.session_id in result
        finally:
            for s in (own, other):
                s.close()
                core.save_session(s)
            tracker.reset()
            _hook_cache.clear()


# ---------------------------------------------------------------------------
# 3) Relativer Scan-Pfad wird gegen das Session-Projekt aufgeloest
# ---------------------------------------------------------------------------

SECRET = 'api_key = "abcdefghijklmnop1234"'


class TestScanPathResolution:
    def test_helper_resolves_against_session_project(self, tmp_path):
        from code_intel.bughunt.tools.scan import _resolve_scan_path

        proj = tmp_path / "proj"
        (proj / "tests").mkdir(parents=True)

        class S:
            project = str(proj)

        assert _resolve_scan_path("tests", S()) == str(proj / "tests")

    def test_helper_keeps_absolute_and_unknown_paths(self, tmp_path):
        from code_intel.bughunt.tools.scan import _resolve_scan_path

        proj = tmp_path / "proj"
        proj.mkdir()

        class S:
            project = str(proj)

        assert _resolve_scan_path(str(proj / "tests"), S()) == str(proj / "tests")
        assert _resolve_scan_path("gibt-es-nicht", S()) == "gibt-es-nicht"
        assert _resolve_scan_path("", S()) == ""

    def test_scan_with_relative_path_uses_session_project(self, tmp_path, monkeypatch):
        from code_intel.bughunt.tools.scan import bug_hunt_scan
        from code_intel.bughunt.tools.session import bug_hunt_start

        proj = tmp_path / "proj"
        (proj / "src").mkdir(parents=True)
        (proj / "src" / "app.py").write_text(SECRET + "\n", encoding="utf-8")
        sid = _call(bug_hunt_start, {"project": str(proj)})["session_id"]

        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)

        res = _call(bug_hunt_scan, {
            "session_id": sid, "path": "src", "patterns": ["S002"],
        })
        assert res.get("status") == "ok", res
        assert res["auto_findings_count"] == 1


# ---------------------------------------------------------------------------
# 4) Cleanup schont Sessions mit offenen Findings und meldet das Ergebnis
# ---------------------------------------------------------------------------

def _write_session(dirpath, sid, findings, status="open", mtime=None):
    data = {
        "session_id": sid, "project": "/p", "scope": "quick", "status": status,
        "findings": findings, "started_at": "2026-12-01T00:00:00+00:00",
    }
    path = dirpath / f"{sid}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class TestCleanupProtection:
    def test_count_cleanup_keeps_open_findings(self, tmp_path):
        import code_intel.bughunt.core.persistence as persistence

        sessions_dir = tmp_path / "sessions"
        sessions_dir.mkdir()
        now = time.time()
        protected = _write_session(
            sessions_dir, "keep-open", [{"id": "a", "status": "open"}], mtime=now - 300
        )
        _write_session(sessions_dir, "done-1", [{"id": "b", "status": "false_positive"}],
                       mtime=now - 200)
        _write_session(sessions_dir, "done-2", [{"id": "c", "status": "fixed"}],
                       mtime=now - 100)
        report: dict = {}
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(persistence, "SESSIONS_DIR", sessions_dir)
            deleted = persistence.cleanup_old_sessions(
                max_sessions=1, max_age_days=365, report=report,
            )
        assert protected.exists()
        assert deleted == 1  # done-1 (der aelteste ungeschuetzte)
        assert report["protected"] == ["keep-open"]
        assert report["deleted"] == ["done-1"]

    def test_broken_file_is_not_swept(self, tmp_path):
        import code_intel.bughunt.core.persistence as persistence

        sessions_dir = tmp_path / "sessions"
        sessions_dir.mkdir()
        broken = sessions_dir / "kaputt.json"
        broken.write_text("{nicht json", encoding="utf-8")
        old = time.time() - 10 * 86400
        os.utime(broken, (old, old))
        report: dict = {}
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(persistence, "SESSIONS_DIR", sessions_dir)
            persistence.cleanup_old_sessions(max_sessions=10, max_age_days=1, report=report)
        assert broken.exists()
        assert "kaputt" in report["protected"]

    def test_age_cleanup_keeps_open_findings(self, tmp_path):
        import code_intel.bughunt.core.persistence as persistence

        sessions_dir = tmp_path / "sessions"
        sessions_dir.mkdir()
        old = time.time() - 100 * 86400
        protected = _write_session(
            sessions_dir, "old-open", [{"id": "a", "status": "triaged"}], mtime=old
        )
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(persistence, "SESSIONS_DIR", sessions_dir)
            deleted = persistence.cleanup_old_sessions(max_sessions=10, max_age_days=30)
        assert protected.exists()
        assert deleted == 0

    def test_start_reports_cleanup_in_response(self, tmp_path, monkeypatch):
        import bughunt_core as core
        from code_intel.bughunt.tools.session import bug_hunt_start

        def fake_cleanup(max_sessions=None, max_age_days=None, report=None):
            if report is not None:
                report["deleted"] = ["alt-1", "alt-2"]
                report["protected"] = ["offen-1"]
            return 2

        monkeypatch.setattr(core, "cleanup_old_sessions", fake_cleanup)
        payload = _call(bug_hunt_start, {"project": str(tmp_path)})
        assert payload["status"] == "ok"
        cleanup = payload.get("cleanup", {})
        assert cleanup.get("removed_sessions") == ["alt-1", "alt-2"]
        assert cleanup.get("removed_count") == 2
        assert cleanup.get("kept_open_findings") == ["offen-1"]
        assert cleanup.get("kept_count") == 1
