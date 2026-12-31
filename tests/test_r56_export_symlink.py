"""R56-10: ``bug_hunt_export`` — Symlink-Guard + atomarer Write.

- Ein Symlink innerhalb ``EXPORTS_DIR`` (``link_export.md -> victim.md``) wurde
  von ``write_text`` befolgt: der Export meldete ``status ok`` und ueberschrieb
  einen fremden Report.
- ``write_text`` schrieb direkt in das Ziel (nicht atomar, kein fsync).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
for _p in (str(PLUGIN_DIR.parent), str(PLUGIN_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _mock_core(monkeypatch):
    import code_intel.bughunt.bughunt_core as core
    BugHuntSession, Finding = core.BugHuntSession, core.Finding
    sessions = {}

    def mock_save_session(s):
        sessions[s.session_id] = s.to_dict()
        return s.session_id

    def mock_load_session(sid):
        if sid in sessions:
            return BugHuntSession.from_dict(sessions[sid])
        return None

    monkeypatch.setattr(core, "save_session", mock_save_session)
    monkeypatch.setattr(core, "load_session", mock_load_session)
    monkeypatch.setattr(core, "list_sessions", lambda: list(sessions.values()))
    monkeypatch.setattr(core, "BugHuntSession", BugHuntSession)
    monkeypatch.setattr(core, "Finding", Finding)
    return sessions, BugHuntSession


@pytest.fixture()
def session(monkeypatch):
    sessions, BugHuntSession = _mock_core(monkeypatch)
    sess = BugHuntSession(project="/test")
    sessions[sess.session_id] = sess.to_dict()
    return sess.session_id


@pytest.fixture()
def exports_dir(tmp_path, monkeypatch):
    import importlib

    paths = importlib.import_module("code_intel.bughunt._compat.paths")
    d = tmp_path / "exports"
    d.mkdir()
    monkeypatch.setattr(paths, "EXPORTS_DIR", d)
    return d


def _export(session_id, output=None, fmt="markdown"):
    from code_intel.bughunt.bughunt_tools import bug_hunt_export

    args = {"session_id": session_id, "format": fmt}
    if output is not None:
        args["output"] = output
    out = bug_hunt_export(args)
    return json.loads(out) if isinstance(out, str) else out


def test_symlink_ziel_wird_abgelehnt_und_opfer_bleibt(session, exports_dir):
    victim = exports_dir / "victim.md"
    victim.write_text("VICTIM", encoding="utf-8")
    link = exports_dir / "link_export.md"
    link.symlink_to(victim)

    res = _export(session, "link_export.md")
    assert res["status"] == "error", res
    assert "symlink" in res.get("error", "").lower(), res
    assert victim.read_text(encoding="utf-8") == "VICTIM"
    assert link.is_symlink()


def test_symlink_verzeichnis_wird_abgelehnt(session, exports_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (exports_dir / "sub").symlink_to(outside)

    res = _export(session, "sub/report.md")
    assert res["status"] == "error", res
    assert not (outside / "report.md").exists()


def test_normaler_export_atomar_und_ohne_tmp_reste(session, exports_dir):
    res = _export(session, "report.md")
    assert res["status"] == "ok", res
    target = Path(res["output_path"])
    assert target == (exports_dir / "report.md").resolve()
    assert "# Bug-Hunt Report" in target.read_text(encoding="utf-8")
    assert not [p.name for p in exports_dir.iterdir() if p.name.endswith(".tmp")]


def test_bestehender_modus_bleibt(session, exports_dir):
    target = exports_dir / "report.md"
    target.write_text("alt", encoding="utf-8")
    target.chmod(0o640)

    res = _export(session, "report.md")
    assert res["status"] == "ok", res
    assert target.stat().st_mode & 0o777 == 0o640, oct(target.stat().st_mode)
    assert "# Bug-Hunt Report" in target.read_text(encoding="utf-8")
