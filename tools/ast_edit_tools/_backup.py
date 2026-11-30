"""Backup-Helfer für die AST-Edit-Ops.

Alle vier Ops legten ihre ``.bak``-Datei direkt mit ``write_bytes`` an: ohne
``guard_write``, ohne Symlink-Prüfung. Ein vorhandenes ``mod.py.bak``-Symlink
wurde damit zum Schreibziel — die „Sicherung" überschrieb eine fremde Datei
(Bughunt-Runde 5, F13). Zusätzlich schrieben die Rollback-Zweige die
Originalbytes erneut ins Backup statt in die beschädigte Datei.

Beides läuft jetzt hier zentral.
"""

from __future__ import annotations

import errno
import logging
import os
from pathlib import Path
from typing import Optional

from ..._write_guard import guard_write

logger = logging.getLogger(__name__)


def backup_path_for(target: Path) -> Path:
    """Pfad der Sicherungsdatei neben ``target``."""
    return target.with_suffix(target.suffix + ".bak")


def create_backup(target: Path, source_bytes: bytes) -> Optional[str]:
    """Schreibt ``source_bytes`` nach ``<target>.bak``.

    Returns:
        Fehlertext, wenn die Sicherung nicht angelegt werden darf/durfte —
        sonst ``None``.
    """
    backup = backup_path_for(target)
    if backup.is_symlink():
        return f"Backup denied: '{backup}' is a symlink."
    denied = guard_write(backup, verb="Backup")
    if denied:
        return denied
    # O_NOFOLLOW statt write_bytes: der Symlink-Test oben und das Schreiben
    # lagen Mikrosekunden auseinander — ein dazwischen angelegter Link wurde
    # befolgt, waehrend guard_write() einen anderen Pfad geprueft hatte
    # (R7-27, TOCTOU). O_NOFOLLOW wirkt beim Oeffnen, das Fenster ist zu.
    try:
        fd = os.open(
            str(backup),
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            return f"Backup denied: '{backup}' is a symlink."
        return f"Cannot create backup: {exc}"
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(source_bytes)
    except OSError as exc:
        return f"Cannot create backup: {exc}"
    return None


def restore_from_backup(target: Path, source_bytes: bytes) -> Optional[str]:
    """Rollback: schreibt die Originalbytes zurück in ``target``."""
    try:
        target.write_bytes(source_bytes)
    except OSError as exc:
        return f"Cannot restore file: {exc}"
    return None


def drop_backup(target: Path) -> None:
    """Entfernt die Sicherungsdatei nach erfolgreichem Schreiben."""
    try:
        backup_path_for(target).unlink()
    except OSError as exc:
        logger.debug("cleanup backup unlink (%s): %s", target.name, exc)
