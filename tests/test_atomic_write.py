"""Atomares Schreiben + Backup (R9B-05).

``write_source`` schrieb direkt in die Zieldatei. Ein Abbruch mittendrin
(Timeout, Kill, voller Datentraeger) liess eine halb geschriebene Quelle
zurueck — bei ``code_format`` und ``code_rename`` besonders bitter, weil dort
die ganze Datei neu geschrieben wird.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel._offsets import write_source  # noqa: E402


def test_atomic_write_leaves_no_temp_file(tmp_path):
    target = tmp_path / "mod.py"
    target.write_text("old = 1\n", "utf-8")
    write_source(target, "new = 2\n", "utf-8")
    assert target.read_text("utf-8") == "new = 2\n"
    leftovers = [p.name for p in tmp_path.iterdir() if p.name != "mod.py"]
    assert leftovers == []


def test_failed_replace_keeps_the_old_content(tmp_path, monkeypatch):
    target = tmp_path / "mod.py"
    target.write_text("old = 1\n", "utf-8")

    def boom(*args, **kwargs):
        raise OSError("Datentraeger voll")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        write_source(target, "new = 2\n", "utf-8")

    assert target.read_text("utf-8") == "old = 1\n", "alter Inhalt muss stehen bleiben"
    assert [p.name for p in tmp_path.iterdir()] == ["mod.py"], "temp-Datei nicht aufgeraeumt"


def test_identical_content_is_not_rewritten(tmp_path):
    target = tmp_path / "mod.py"
    target.write_text("same = 1\n", "utf-8")
    before = target.stat().st_mtime_ns
    assert write_source(target, "same = 1\n", "utf-8") is None
    assert target.stat().st_mtime_ns == before


def test_mode_is_preserved(tmp_path):
    target = tmp_path / "exec.py"
    target.write_text("x = 1\n", "utf-8")
    target.chmod(0o600)
    write_source(target, "x = 2\n", "utf-8")
    assert (target.stat().st_mode & 0o777) == 0o600


def test_backup_goes_to_the_backup_dir(tmp_path, monkeypatch):
    backup_dir = tmp_path / "backups"
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(backup_dir))
    target = tmp_path / "mod.py"
    target.write_text("old = 1\n", "utf-8")

    path = write_source(target, "new = 2\n", "utf-8", backup=True)
    assert path and os.path.exists(path)
    assert open(path, encoding="utf-8").read() == "old = 1\n"
    assert target.read_text("utf-8") == "new = 2\n"


def test_no_backup_for_identical_content(tmp_path, monkeypatch):
    backup_dir = tmp_path / "backups"
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(backup_dir))
    target = tmp_path / "mod.py"
    target.write_text("same = 1\n", "utf-8")
    assert write_source(target, "same = 1\n", "utf-8", backup=True) is None
    assert not backup_dir.exists()
