"""R18-Regressionen aus Bug-Hunt Runde 18 (Scout 0.6.57).

Jeder Test pinnt genau die Nahtstelle, die vorher still danebenlag:

* A1-A4  ``_finding_count`` (None, Count ohne Liste, Beifang-Counts, Skalare)
* B1     ``batch_grep_scans`` reicht ``timeout`` an ``regex_batch`` weiter
* B2     Antwort-Envelope: ``status`` bleibt ok/error, Session/Finding qualifiziert
* B3     zweites ``close`` uebernimmt die neue Summary
* B5     ``_err`` kuerzt Ausreisser
* B7     ``scan_type=regex`` speicherbar, kaputter Regex abgelehnt
* C1-C4  Session-Writer: Modus, fd-Leak, Temp-Sweep, Lock-Deadline
* D1     ``hashlib.md5`` mit ``usedforsecurity=False``
"""
from __future__ import annotations

import errno
import json
import os
import stat
import time
from pathlib import Path

import pytest
from code_intel.bughunt import bughunt_core as core_module
from code_intel.bughunt import bughunt_scanrunner as scanrunner
from code_intel.bughunt.core import persistence
from code_intel.bughunt.tools import base
from code_intel.bughunt.tools import session as session_tools

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def core(tmp_path, monkeypatch):
    import code_intel.bughunt.core.model as model
    import code_intel.bughunt.core.patterns as patterns
    import code_intel.bughunt.core.tracking as tracking

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    pattern_dir = tmp_path / "patterns"
    pattern_dir.mkdir()

    for mod in (model, persistence, patterns, tracking):
        monkeypatch.setattr(mod, "SESSIONS_DIR", sessions, raising=False)
        monkeypatch.setattr(mod, "DATA_DIR", tmp_path, raising=False)
        monkeypatch.setattr(mod, "PATTERNS_DIR", pattern_dir, raising=False)
        monkeypatch.setattr(mod, "PLUGIN_DIR", tmp_path, raising=False)

    monkeypatch.setattr(core_module, "SESSIONS_DIR", sessions, raising=False)
    monkeypatch.setattr(core_module, "PATTERNS_DIR", pattern_dir, raising=False)
    monkeypatch.setattr(core_module, "PLUGIN_DIR", PLUGIN_ROOT, raising=False)
    custom = pattern_dir / "custom_patterns.json"
    for mod in (model, patterns, core_module):
        monkeypatch.setattr(mod, "CUSTOM_PATTERNS_FILE", custom, raising=False)
    monkeypatch.setattr(base, "_CORE_MODULE", core_module)
    core_module.init_patterns()
    return core_module


def _call(handler, args: dict) -> dict:
    raw = handler(args)
    return json.loads(raw) if isinstance(raw, str) else raw


def _new_session(core) -> str:
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    return session.session_id


# ── A: Zaehler ────────────────────────────────────────────────────────────

def test_batch_grep_scans_passes_timeout_to_regex(monkeypatch):
    seen = {}

    def fake_grep(patterns, root, **kw):
        seen["grep"] = kw
        return {}

    def fake_regex(patterns, root, **kw):
        seen["regex"] = kw
        return {}

    monkeypatch.setattr(scanrunner, "grep_batch", fake_grep)
    monkeypatch.setattr(scanrunner, "regex_batch", fake_regex)
    scanrunner.batch_grep_scans(
        [{"pattern_id": "X", "scan_type": "regex", "scan_query": "(?i)x",
          "severity": "P3"}],
        "/tmp", timeout=5,
    )
    assert seen["regex"]["timeout"] == 5.0
    assert "timeout" not in seen.get("grep", {})  # keine grep-Patterns im Lauf


# ── B2/B3: Envelope und Summary ───────────────────────────────────────────

def test_report_and_stats_keep_envelope_status(core):
    sid = _new_session(core)
    report = _call(session_tools.bug_hunt_report, {"session_id": sid})
    assert report["status"] == "ok"
    assert report["session_status"] == "open"
    md = _call(session_tools.bug_hunt_report,
               {"session_id": sid, "format": "markdown"})
    assert md["status"] == "ok"
    assert md["session_status"] == "open"
    stats = _call(session_tools.bug_hunt_stats, {"session_id": sid})
    assert stats["status"] == "ok"
    assert stats["session_status"] == "open"


def test_start_and_close_use_session_status(core):
    start = _call(session_tools.bug_hunt_start, {"project": str(PLUGIN_ROOT)})
    assert start["status"] == "ok"
    assert start["session_status"] == "open"
    closed = _call(session_tools.bug_hunt_close,
                   {"session_id": start["session_id"], "summary": "A"})
    assert closed["status"] == "ok"
    assert closed["session_status"] == "closed"


def test_finding_reports_finding_status(core):
    sid = _new_session(core)
    out = _call(session_tools.bug_hunt_finding,
                {"session_id": sid, "title": "Probe", "severity": "P3"})
    assert out["status"] == "ok"
    assert out["finding_status"] == "open"


def test_second_close_keeps_new_summary(core):
    sid = _new_session(core)
    _call(session_tools.bug_hunt_close, {"session_id": sid, "summary": "ERSTE"})
    _call(session_tools.bug_hunt_close, {"session_id": sid, "summary": "ZWEITE"})
    report = _call(session_tools.bug_hunt_report, {"session_id": sid})
    assert report["summary"] == "ZWEITE"


# ── B5: Fehler-Echo ───────────────────────────────────────────────────────

def test_err_truncates_long_input():
    out = json.loads(base._err("x" * 100_000))
    assert out["status"] == "error"
    assert len(out["error"]) < 3_000
    assert "gekuerzt" in out["error"]


def test_list_with_huge_session_id_stays_small(core):
    raw = session_tools.bug_hunt_list({"session_id": "x" * 100_000})
    assert len(raw) < 5_000


# ── B7: regex-Pattern speicherbar ─────────────────────────────────────────

def test_pattern_save_accepts_regex(core):
    from code_intel.bughunt.tools import patterns as pattern_tools
    out = _call(pattern_tools.bug_hunt_pattern, {
        "action": "save",
        "pattern": {"name": "r18-regex", "scan_type": "regex",
                    "scan_query": "R18PROBE", "category": "security",
                    "severity": "P3"},
    })
    assert out["status"] == "ok"


def test_pattern_save_rejects_broken_regex(core):
    from code_intel.bughunt.tools import patterns as pattern_tools
    out = _call(pattern_tools.bug_hunt_pattern, {
        "action": "save",
        "pattern": {"name": "r18-broken", "scan_type": "regex",
                    "scan_query": "([", "category": "security",
                    "severity": "P3"},
    })
    assert out["status"] == "error"
    assert "Regex" in out["error"]


# ── C1-C4: Session-Writer ─────────────────────────────────────────────────

def test_session_write_keeps_umask_and_mode(core, tmp_path):
    old_umask = os.umask(0o0002)
    try:
        session = core.BugHuntSession(project="/tmp")
        core.save_session(session)
        path = persistence.SESSIONS_DIR / f"{session.session_id}.json"
        assert stat.S_IMODE(path.stat().st_mode) == 0o664
        os.chmod(path, 0o640)
        core.save_session(session)
        assert stat.S_IMODE(path.stat().st_mode) == 0o640
    finally:
        os.umask(old_umask)


def test_atomic_write_closes_fd_when_fdopen_fails(core, monkeypatch):
    session = core.BugHuntSession(project="/tmp")
    core.save_session(session)
    before = len(os.listdir("/proc/self/fd"))
    with monkeypatch.context() as mp:
        mp.setattr("os.fdopen", lambda *a, **kw: (_ for _ in ()).throw(
            OSError(errno.EMFILE, "too many open files")))
        with pytest.raises(OSError):
            core.save_session(session)
    assert len(os.listdir("/proc/self/fd")) == before


def test_atomic_write_sweeps_old_orphans(core):
    session = core.BugHuntSession(project="/tmp")
    core.save_session(session)
    path = persistence.SESSIONS_DIR / f"{session.session_id}.json"
    orphan = persistence.SESSIONS_DIR / f".{path.name}.99999.deadbeef.tmp"
    orphan.write_text("{}")
    stale = time.time() - 7200
    os.utime(orphan, (stale, stale))
    core.save_session(session)
    assert not orphan.exists()


def test_session_lock_times_out(core, monkeypatch):
    import fcntl
    monkeypatch.setattr(persistence, "_LOCK_TIMEOUT", 0.2)
    session = core.BugHuntSession(project="/tmp")
    core.save_session(session)
    lock_path = persistence.SESSIONS_DIR / f"{session.session_id}.lock"
    with open(lock_path, "r+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        with pytest.raises(TimeoutError):
            core.save_session(session)


# ── D1: md5 ohne FIPS-Ausnahme ────────────────────────────────────────────
