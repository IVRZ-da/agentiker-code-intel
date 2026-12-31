"""Atomare Dateischreibvorgaenge fuer persistente Caches (Bughunt-Runde 7, R7-14).

`persist_symbol_cache` schrieb direkt in die Zieldatei (`open(path, "w")` +
`json.dump`). Ein Abbruch mitten im Schreiben — Gateway-Neustart, OOM, Timeout —
hinterliess eine halbe Datei mit 734 KB; `load_symbol_cache` verwarf sie still
als „nichts da". Bei 1,9 MB pro Schreibvorgang ist das Fenster nicht selten.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

__all__ = ["atomic_write_json", "quarantine_corrupt"]


def atomic_write_json(path, data, *, fsync: bool = True) -> None:
    """Schreibe *data* als JSON nach *path* — temp-Datei, fsync, ``os.replace``.

    Bei einem Fehler wird die temp-Datei entfernt und die Ausnahme
    weitergereicht; die Zieldatei bleibt in ihrem alten, gueltigen Zustand.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # R56-08: mkstemp legt hart 0600 an — der Modus einer bestehenden Datei
    # (z.B. 0640) bleibt erhalten, neue Dateien behalten 0600.
    try:
        mode: int | None = target.stat().st_mode & 0o777
    except OSError:
        mode = None
    fd, tmp = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    try:
        if mode is not None:
            os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def quarantine_corrupt(path) -> bool:
    """Benenne eine unlesbare Cache-Datei nach ``*.corrupt`` um.

    Returns True, wenn umbenannt wurde. So bleibt der Schaden sichtbar, statt
    dass die kaputte Datei beim naechsten Schreibvorgang ueberschrieben wird.
    """
    source = Path(path)
    if not source.exists():
        return False
    try:
        os.replace(source, source.with_name(source.name + ".corrupt"))
        return True
    except OSError:
        return False
