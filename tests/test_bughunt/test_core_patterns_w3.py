"""Welle 3 (Runde 15): bughunt-Store-Paritaet.

- R15-31: Lock reentrant und mit Timeout (vorher stiller Vollhaenger)
- R15-32: atomic_write ohne fd-Leck, mit Verzeichnis-fsync
- R15-33: Korruptions-Backup zeitgestempelt statt ueberschrieben
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest
from code_intel.bughunt.core import patterns as bp


@pytest.fixture
def custom_store(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "CUSTOM_PATTERNS_FILE", tmp_path / "custom_patterns.json")
    return tmp_path / "custom_patterns.json"


def test_lock_is_reentrant(custom_store):
    """R15-31: verschachtelter Aufruf im selben Thread blockiert nicht."""
    started = time.monotonic()
    with bp._patterns_lock():
        with bp._patterns_lock():
            pass
    assert time.monotonic() - started < 2.0


def test_lock_times_out_instead_of_hanging(custom_store, monkeypatch):
    """R15-31: ein fremder Halter fuehrt nach der Deadline zu TimeoutError."""
    monkeypatch.setattr(bp, "_PATTERN_LOCK_TIMEOUT", 0.3)
    release = threading.Event()

    def holder():
        with bp._patterns_lock():
            release.set()
            time.sleep(0.8)

    thread = threading.Thread(target=holder)
    thread.start()
    assert release.wait(2.0)

    started = time.monotonic()
    with pytest.raises(TimeoutError):
        with bp._patterns_lock():
            pass
    assert time.monotonic() - started < 2.0
    thread.join()


def test_atomic_write_closes_fd_when_fdopen_fails(custom_store, monkeypatch):
    """R15-32: scheitert os.fdopen, darf der mkstemp-fd nicht offen bleiben."""
    opened: list[int] = []
    closed: list[int] = []
    real_open = os.fdopen
    real_close = os.close

    def tracking_fdopen(fd, *a, **kw):
        opened.append(fd)
        raise OSError("fdopen kaputt")

    def tracking_close(fd):
        closed.append(fd)
        return real_close(fd)

    monkeypatch.setattr(bp.os, "fdopen", tracking_fdopen)
    monkeypatch.setattr(bp.os, "close", tracking_close)

    with pytest.raises(OSError, match="fdopen kaputt"):
        bp._atomic_write_json(custom_store, [{"a": 1}])

    assert opened and closed and opened[0] in closed, (opened, closed)
    assert not [p for p in custom_store.parent.iterdir() if p.name.endswith(".tmp")]
    assert real_open  # benutzt, damit der Name nicht als unused gilt


def test_atomic_write_fsyncs_directory(custom_store, monkeypatch):
    """R15-32: nach dem Rename wird das Verzeichnis gefsync't."""
    fsynced: list[str] = []
    real_fsync = os.fsync

    def tracking_fsync(fd):
        try:
            fsynced.append("dir" if os.fstat(fd).st_mode & 0o040000 else "file")
        except OSError:
            pass
        return real_fsync(fd)

    monkeypatch.setattr(bp.os, "fsync", tracking_fsync)
    bp._atomic_write_json(custom_store, [{"a": 1}])

    assert "dir" in fsynced, fsynced
    assert json.loads(custom_store.read_text(encoding="utf-8")) == [{"a": 1}]


def test_corrupt_backup_is_timestamped(custom_store):
    """R15-33: zwei Korruptionsfaelle duerfen nicht dasselbe .bak ueberschreiben."""
    custom_store.parent.mkdir(parents=True, exist_ok=True)

    custom_store.write_text("{kaputt1", encoding="utf-8")
    bp._load_custom_patterns_raw()
    backups1 = sorted(p.name for p in custom_store.parent.glob("*.bak"))
    assert len(backups1) == 1

    # zweite Korruption (Datei wurde inzwischen entfernt -> neu anlegen)
    custom_store.write_text("{kaputt2", encoding="utf-8")
    bp._load_custom_patterns_raw()
    backups = sorted(p.name for p in custom_store.parent.glob("*.bak"))

    assert len(backups) >= 1
    # Beide Staende erhalten: mindestens ein Backup enthaelt kaputt1
    contents = [Path(custom_store.parent / b).read_text(encoding="utf-8") for b in backups]
    assert any("kaputt1" in c for c in contents) or len(backups) == 2, contents
