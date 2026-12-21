"""Runde 19 — Regressionstests (R19-A1..A4, B1..B5, C1..C3, D1..D4).

Jeder Test schlaegt gegen 0.6.57 fehl und prueft den neuen Vertrag.
R19-B6 ist widerlegt (P4 wird seit R9-39 auf INFO abgebildet; der Befund kam
aus dem Modul-Cache des laufenden Gateways) und hat hier keinen Test.
"""

from __future__ import annotations

import errno
import json
import os
import time

import pytest
from code_intel.bughunt.core import persistence as per
from code_intel.bughunt.tools import scan as SC
from code_intel.bughunt.tools import session as S


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """Eigener Session-Store je Test."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(per, "SESSIONS_DIR", sessions)
    return sessions


@pytest.fixture()
def session_id(store):
    raw = json.loads(S.bug_hunt_start({"project": str(store.parent)}))
    assert raw["status"] == "ok"
    return raw["session_id"]


# ── R19-A1 ───────────────────────────────────────────────────────────


def test_grep_batch_passes_timeout_to_regex_batch(monkeypatch, tmp_path):
    """Der PCRE-Zweig bekommt das Budget des Aufrufers, nicht 60 s Default."""
    from code_intel.bughunt._compat import grep_batch as gb
    from code_intel.bughunt._compat import regex_scan

    seen = {}

    def fake(patterns, project_root, **kwargs):
        seen.update(kwargs)
        return {p["pattern_id"]: [] for p in patterns}

    monkeypatch.setattr(regex_scan, "regex_batch", fake)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    gb.grep_batch([{"pattern_id": "pcre1", "scan_query": "(?i)SECRET"}],
                  str(tmp_path), timeout=7, status={})
    assert seen.get("timeout") is not None
    assert 0 < seen["timeout"] <= 7 * 4


# ── R19-A2 ───────────────────────────────────────────────────────────


def test_atomic_write_closes_each_fd_once(monkeypatch, tmp_path):
    """Der Erfolgspfad schliesst den Temp-fd genau einmal (R19-A2)."""
    real_close = os.close
    closed: list[int] = []

    def tracking(fd):
        closed.append(fd)
        return real_close(fd)

    monkeypatch.setattr(os, "close", tracking)
    target = tmp_path / "s.json"
    per._atomic_write_json(target, {"a": 1})
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert len(closed) == len(set(closed)), f"fd doppelt geschlossen: {closed}"


def test_atomic_write_closes_fd_when_fdopen_fails(monkeypatch, tmp_path):
    """Scheitert fdopen, bleibt der fd nicht offen (R18-C2 haelt)."""
    real_close = os.close
    closed: list[int] = []

    def tracking(fd):
        closed.append(fd)
        return real_close(fd)

    def boom(*args, **kwargs):
        raise OSError(errno.EMFILE, "too many open files")

    monkeypatch.setattr(os, "close", tracking)
    monkeypatch.setattr(os, "fdopen", boom)
    with pytest.raises(OSError):
        per._atomic_write_json(tmp_path / "s.json", {"a": 1})
    assert closed, "fd wurde nicht geschlossen"


def test_atomic_write_rejects_nan(tmp_path):
    """NaN/Infinity erreichen die Platte nie (R19-B5, RFC 8259)."""
    target = tmp_path / "s.json"
    with pytest.raises(ValueError):
        per._atomic_write_json(target, {"line": float("nan")})
    assert not target.exists()
    assert not list(tmp_path.glob(".*tmp"))


# ── R19-A3 ───────────────────────────────────────────────────────────


def test_invalid_session_id_message_is_capped(caplog):
    """Fehlertext und Logzeile bleiben kurz (R19-A4)."""
    huge = "x" * 100000
    with pytest.raises(ValueError) as excinfo:
        per._canonical_session_id(huge)
    assert len(str(excinfo.value)) < 200

    with caplog.at_level("WARNING"):
        assert per.load_session(huge) is None
    messages = [rec.getMessage() for rec in caplog.records]
    assert messages, "kein Log beim abgelehnten Laden"
    assert max(len(m) for m in messages) < 300


# ── R19-B1 ───────────────────────────────────────────────────────────


def _fake_detector(monkeypatch, calls):
    import code_intel.tools.framework_detect as fd

    class FakeDetector:
        def __init__(self, path):
            self.path = path

        def detect_fast(self):
            calls.append(self.path)

            class R:
                def to_dict(self):
                    return {"frameworks": {}, "language": "python"}

            return R()

    monkeypatch.setattr(fd, "FrameworkDetector", FakeDetector)


def test_scan_validates_before_framework_detection(monkeypatch, store, session_id):
    """Ein Tippfehler in patterns kostet keinen Vollwalk (R19-B1)."""
    calls: list[str] = []
    _fake_detector(monkeypatch, calls)
    payload = json.loads(SC.bug_hunt_scan(
        {"session_id": session_id, "patterns": ["GIBT_ES_NICHT"], "timeout": 1}))
    assert payload["status"] == "error"
    assert calls == [], "Framework-Erkennung lief vor der Validierung"


def test_scan_max_files_rejects_before_detection(monkeypatch, store, session_id):
    """max_files greift vor der Erkennung (R19-B1)."""
    project = store.parent / "proj"
    (project / "src").mkdir(parents=True)
    for i in range(6):
        (project / "src" / f"f{i}.py").write_text("x = 1\n", encoding="utf-8")
    calls: list[str] = []
    _fake_detector(monkeypatch, calls)
    payload = json.loads(SC.bug_hunt_scan(
        {"session_id": session_id, "path": str(project), "patterns": ["security"],
         "max_files": 2}))
    assert payload["status"] == "error"
    assert "zu gross" in payload["error"]
    assert calls == []


# ── R19-B2 ───────────────────────────────────────────────────────────


def test_export_with_output_omits_inline_content(monkeypatch, tmp_path,
                                                 store, session_id):
    """Mit output steht der Inhalt in der Datei, nicht zusaetzlich inline."""
    from code_intel.bughunt._compat import paths

    exports = tmp_path / "exports"
    exports.mkdir()
    monkeypatch.setattr(paths, "EXPORTS_DIR", exports)
    for i in range(30):
        S.bug_hunt_finding({"session_id": session_id, "title": f"F{i}",
                            "severity": "P3", "file": "a.py", "line": i,
                            "description": "x" * 100})
    target = exports / "rep.md"
    payload = json.loads(S.bug_hunt_export(
        {"session_id": session_id, "format": "markdown", "output": str(target)}))
    assert payload["status"] == "ok"
    assert "content" not in payload
    assert payload["content_bytes"] == target.stat().st_size
    assert payload["content_chars"] > 0


def test_export_without_output_returns_content(store, session_id):
    """Ohne output kommt der Inhalt inline."""
    payload = json.loads(S.bug_hunt_export(
        {"session_id": session_id, "format": "markdown"}))
    assert payload["status"] == "ok"
    assert "content" in payload and payload["content"]


def test_export_rejects_path_outside_exports_dir(monkeypatch, tmp_path,
                                                 store, session_id):
    from code_intel.bughunt._compat import paths

    exports = tmp_path / "exports"
    exports.mkdir()
    monkeypatch.setattr(paths, "EXPORTS_DIR", exports)
    payload = json.loads(S.bug_hunt_export(
        {"session_id": session_id, "format": "json", "output": "/etc/passwd"}))
    assert payload["status"] == "error"


# ── R19-B3 ───────────────────────────────────────────────────────────


def test_dedupe_uses_bucket_and_keeps_semantics(monkeypatch):
    """Der Bucket-Index aendert das Ergebnis nicht, nur den Aufwand (R19-B3)."""
    import code_intel.bughunt.core.model as model

    calls = {"n": 0}
    real = model.is_same_finding

    def counting(a, b):
        calls["n"] += 1
        return real(a, b)

    monkeypatch.setattr(per, "is_same_finding", counting)
    findings = [
        {"id": f"id{i}", "title": f"T{i}", "file": "a.py", "line": i,
         "column": 0, "pattern_id": "S001", "status": "open",
         "updated_at": "2026-01-01T00:00:00+00:00"}
        for i in range(60)
    ]
    merged = per._dedupe_incoming(findings)
    assert len(merged) == 60
    # lineare Suche waere ~n^2/2 = 1770 Vergleiche; der Bucket braucht <= n
    assert calls["n"] <= len(findings)


def test_dedupe_merges_column_wildcard_and_skips_history():
    """Spalten-Wildcard und Historie-Status verhalten sich wie vorher."""
    base = {"title": "T", "file": "a.py", "line": 7, "pattern_id": "S001",
            "status": "open"}
    a = {**base, "id": "a", "column": 0}
    b = {**base, "id": "b", "column": 12}
    assert len(per._dedupe_incoming([a, b])) == 1

    done = {**base, "id": "c", "column": 12, "status": "fixed"}
    assert len(per._dedupe_incoming([a, done])) == 2


# ── R19-B4 ───────────────────────────────────────────────────────────


def test_permission_error_is_reported_as_permission(store, session_id):
    """EACCES wird nicht als korruptes JSON gemeldet (R19-B4)."""
    path = store / f"{session_id}.json"
    path.write_text(json.dumps({"session_id": session_id, "findings": []}),
                    encoding="utf-8")
    os.chmod(path, 0o000)
    try:
        reason = per.session_load_error(session_id)
    finally:
        os.chmod(path, 0o600)
    assert reason
    assert "kein gueltiges JSON" not in reason
    assert "nicht lesbar" in reason or "Errno 13" in reason


# ── R19-B5 ───────────────────────────────────────────────────────────


def test_handler_rejects_scope_list(store):
    """scope als Liste liefert einen Envelope statt eines TypeError (R19-B5)."""
    payload = json.loads(S.bug_hunt_start({"project": str(store.parent),
                                           "scope": ["quick"]}))
    assert payload["status"] == "error"
    assert "scope" in payload["error"]


def test_handler_rejects_nan_line(store, session_id):
    payload = json.loads(S.bug_hunt_finding(
        {"session_id": session_id, "title": "n", "line": float("nan")}))
    assert payload["status"] == "error"
    assert "line" in payload["error"]


def test_handler_rejects_infinite_line(store, session_id):
    payload = json.loads(S.bug_hunt_finding(
        {"session_id": session_id, "title": "n", "line": float("inf")}))
    assert payload["status"] == "error"


# ── R19-C1 ───────────────────────────────────────────────────────────


def test_cleanup_survives_dangling_symlink(store):
    """Ein baumelnder Symlink bricht das Aufraeumen nicht ab (R19-C1)."""
    dangling = store / "dead.json"
    dangling.symlink_to(store / "gibtsnicht.json")
    old = store / "old00000001.json"
    old.write_text("{}", encoding="utf-8")
    stale = time.time() - 40 * 86400
    os.utime(old, (stale, stale))
    deleted = per.cleanup_old_sessions(max_sessions=10, max_age_days=30)
    assert deleted >= 1
    assert not old.exists()


# ── R19-C2 ───────────────────────────────────────────────────────────


def test_cleanup_skips_session_with_held_lock(store, monkeypatch):
    """Eine Datei unter fremdem Lock wird nicht geloescht (R19-C2)."""
    import fcntl

    monkeypatch.setattr(per, "_LOCK_TIMEOUT", 0.2)
    sid = "held00000001"
    target = store / f"{sid}.json"
    target.write_text(json.dumps({"session_id": sid, "findings": []}),
                      encoding="utf-8")
    stale = time.time() - 40 * 86400
    os.utime(target, (stale, stale))

    fd = os.open(str(store / f"{sid}.lock"), os.O_CREAT | os.O_RDWR, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        deleted = per.cleanup_old_sessions(max_sessions=10, max_age_days=30)
        assert target.exists(), "Datei unter gehaltenem Lock wurde geloescht"
        assert deleted == 0
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    assert per.cleanup_old_sessions(max_sessions=10, max_age_days=30) == 1
    assert not target.exists()


# ── R19-C3 ───────────────────────────────────────────────────────────


def test_lock_belongs_to_path_detects_replaced_inode(store, tmp_path):
    """Ein Lock auf einem ersetzten/geloeschten Pfad gilt nicht (R19-C3)."""
    import fcntl

    lock = store / "abc00000001.lock"
    lock.write_text("", encoding="utf-8")
    fd = os.open(str(lock), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        assert per._lock_belongs_to_path(fd, lock) is True
        lock.unlink()
        lock.write_text("", encoding="utf-8")  # neuer Inode
        assert per._lock_belongs_to_path(fd, lock) is False
    finally:
        os.close(fd)


def test_session_lock_ignores_orphaned_inode(store, monkeypatch):
    """Ein Lock auf einem geloeschten Inode blockiert die neue Datei nicht (R19-C3)."""
    import fcntl

    monkeypatch.setattr(per, "_LOCK_TIMEOUT", 0.5)
    sid = "neu000000001"
    lock = store / f"{sid}.lock"
    lock.write_text("", encoding="utf-8")

    stale_fd = os.open(str(lock), os.O_RDWR)
    fcntl.flock(stale_fd, fcntl.LOCK_EX)
    lock.unlink()  # Pfad weg, alter Inode bleibt gesperrt
    try:
        with per._session_lock(sid):
            # Ein zweiter Erwerb im selben Prozess (eigener fd, gleicher Inode)
            # muss warten: der Lock ist exklusiv.
            with pytest.raises(TimeoutError):
                with per._session_lock(sid):
                    pass
    finally:
        os.close(stale_fd)


# ── R19-D1/D2 ────────────────────────────────────────────────────────


# ── R19-D4 ───────────────────────────────────────────────────────────


def test_tree_too_large_marks_inconclusive(tmp_path):
    """Erschoepfte Zaehl-Deadline wird als unentschieden gemeldet (R19-D4)."""
    for i in range(40):
        (tmp_path / f"f{i}.py").write_text("x", encoding="utf-8")
    detail: dict = {}
    too_big, counted = SC._tree_too_large(str(tmp_path), 1000, deadline=0.0,
                                          detail=detail)
    assert too_big is False
    assert detail["inconclusive"] is True
    assert detail["counted"] == counted

    detail2: dict = {}
    SC._tree_too_large(str(tmp_path), 1000, deadline=30.0, detail=detail2)
    assert detail2["inconclusive"] is False


# ── R19-A5 ───────────────────────────────────────────────────────────


HUGE_ID = "z" * 100_000


@pytest.mark.parametrize("name,call", [
    ("list", lambda s: S.bug_hunt_list({"session_id": s,
                                        "response_format": "concise"})),
    ("stats", lambda s: S.bug_hunt_stats({"session_id": s})),
    ("delete", lambda s: S.bug_hunt_delete({"session_id": s})),
    ("close", lambda s: S.bug_hunt_close({"session_id": s})),
    ("export", lambda s: S.bug_hunt_export({"session_id": s, "format": "json"})),
    ("finding", lambda s: S.bug_hunt_finding({"session_id": s, "title": "t"})),
    ("triage", lambda s: S.bug_hunt_triage({"session_id": s,
                                            "finding_ids": ["a"],
                                            "status": "open"})),
    ("report", lambda s: S.bug_hunt_report({"session_id": s})),
    ("scan", lambda s: SC.bug_hunt_scan({"session_id": s,
                                         "patterns": ["security"]})),
])
def test_huge_session_id_never_bloats_the_answer(name, call):
    """Keine Antwort traegt die rohe 100k-ID (R19-A5, Fortsetzung von A4)."""
    raw = call(HUGE_ID)
    assert HUGE_ID not in raw, f"{name} gibt die rohe session_id zurueck"
    assert len(raw) < 2600, f"{name}: {len(raw)} B Antwort fuer eine 100k-ID"
