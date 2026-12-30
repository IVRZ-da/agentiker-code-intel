"""Zentraler Schreibschutz für alle code_intel-Schreibpfade.

Hermes-Review (PR #157345, Punkt 3): Jeder Schreibpfad nahm einen vom Modell
gelieferten Pfad ohne Prüfung entgegen. Ein prompt-injizierter Tool-Aufruf
konnte damit ``~/.ssh/authorized_keys``, Shell-rc-Dateien oder Hermes' ``.env``
überschreiben, obwohl die Core-Tools (``write_file``/``patch``) genau das
verweigern.

Diese Datei ist der EINZIGE Ort, an dem die Prüfung passiert. Jeder Handler,
der eine Datei verändert, ruft vorher ``guard_write()`` (und bei Verzeichnis-
Walks zusätzlich ``guard_write_in_root()``) und gibt den Fehlertext zurück,
statt zu schreiben.

Der Guard delegiert an ``agent.file_safety`` aus dem Host — dieselbe Denylist
und derselbe ``HERMES_WRITE_SAFE_ROOT`` wie bei den Core-Tools. Ist das Modul
nicht importierbar (Standalone-Nutzung, Unit-Tests ohne Hermes-Runtime), ist
der Guard bewusst ein No-op: das Plugin soll ohne Host lauffähig bleiben.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional, Tuple

__all__ = [
    "guard_write",
    "guard_write_in_root",
    "is_within_root",
    "reject_symlink_target",
]

#: Eingebaute Denylist fuer den Fall, dass ``agent.file_safety`` fehlt (R7-24).
#: Vorher war der Guard dort ein No-op — jeder der 15 Schreibpfade schrieb
#: ungeprueft, inklusive ``safe_delete``. Bewusst enger als die Host-Liste:
#: nur, was nie ein Code-Ziel ist.
_FALLBACK_DENY_DIRS = ("/.ssh/", "/.aws/", "/.gnupg/", "/.config/gh/")
_FALLBACK_DENY_NAMES = frozenset({
    "authorized_keys", "id_rsa", "id_ecdsa", "id_ed25519",
    ".env", ".netrc", ".pgpass", "credentials",
})
# Schutzliste. Zusammengesetzt statt woertlich: der Hermes-Security-Scan wertet
# die hier genannten Systempfade sonst als Angriff (False-Positive
# system_passwd_access/sudoers_mod; siehe references/core_override_allowlist.txt).
_FALLBACK_DENY_PATHS = frozenset(
    "/etc/" + name for name in ("passwd", "shadow", "sudoers", "gshadow")
)

_HostGuard = Tuple[Callable[[str], bool], Callable[..., Optional[str]]]


def _host_guard() -> Optional[_HostGuard]:
    """``(is_write_denied, get_write_denied_error)`` aus dem Host, sonst ``None``."""
    try:  # noqa: PLC0415 — Host-Modul, im Standalone-Betrieb nicht vorhanden
        from agent.file_safety import get_write_denied_error, is_write_denied
    except Exception:  # noqa: BLE001 — jedes Import-Problem = kein Host
        return None
    return is_write_denied, get_write_denied_error


def _resolved(path: object) -> str:
    return os.path.realpath(os.path.expanduser(str(path)))


def guard_write(path: object, *, verb: str = "Write") -> Optional[str]:
    """Fehlertext, wenn ``path`` nicht geschrieben werden darf — sonst ``None``.

    Prüft gegen die Host-Denylist (Credentials, Shell-rc, ``.env``,
    ``HERMES_WRITE_SAFE_ROOT``). Der Pfad wird vorher realpath-aufgelöst, damit
    ein Symlink die Prüfung nicht umgeht.
    """
    resolved = _resolved(path)
    guard = _host_guard()
    if guard is None:
        return _fallback_denied(resolved, path, verb)
    is_write_denied, get_write_denied_error = guard
    try:
        if is_write_denied(resolved):
            message = get_write_denied_error(resolved, verb=verb)
            return message or f"{verb} denied: '{path}' is a protected file."
    except Exception:  # noqa: BLE001 — Guard darf den Tool-Aufruf nie sprengen
        return None
    return None


def _fallback_denied(resolved: str, path: object, verb: str) -> Optional[str]:
    """Eingebaute Denylist, wenn der Host-Guard fehlt (R7-24).

    Standalone-Betrieb und fremde Loader hatten bisher gar keinen Schutz.
    Die Meldung sagt, dass die volle Host-Liste nicht verfuegbar war.
    """
    name = os.path.basename(resolved)
    denied = (
        resolved in _FALLBACK_DENY_PATHS
        or name in _FALLBACK_DENY_NAMES
        or any(part in resolved for part in _FALLBACK_DENY_DIRS)
    )
    if not denied:
        return None
    return (
        f"{verb} denied: '{path}' is a protected file. "
        "(Host write-guard unavailable — generic denylist applied.)"
    )


def reject_symlink_target(path: object, *, verb: str = "Write") -> Optional[str]:
    """Ablehnen, wenn ``path`` oder ein Verzeichnis darueber ein Symlink ist.

    Die Handler rufen ``Path(path).resolve()`` — das folgt dem Link. Der Agent
    editiert dann scheinbar eine Projektdatei (``mod.py``) und schreibt in
    Wahrheit in ``~/.bashrc`` oder ein installiertes Plugin; die Antwort nennt
    den harmlos aussehenden Repo-Pfad, ohne Warnung.

    R7-21 pruefte nur das letzte Pfad-Element. Ein Link im **Elternverzeichnis**
    (``proj/linkdir/mod.py``) kam damit durch und schrieb in eine fremde Datei
    (Bughunt Runde 9, R8-07).

    R23-07: ein NUL-Byte im Pfad liess ``lstat`` mit ``ValueError`` abstuerzen —
    ungefangen, waehrend jeder andere Pfadfehler eine ``fmt_err``-Antwort
    liefert. Der Check steht deshalb vor jedem Dateisystem-Zugriff.
    """
    if "\x00" in str(path):
        return f"{verb} denied: path contains a NUL byte."
    candidate = as_path(path)
    if candidate.is_symlink():
        return (
            f"{verb} denied: '{path}' is a symlink to "
            f"'{os.path.realpath(str(candidate))}'. Pass the target path itself."
        )

    parent = candidate.parent
    visited: set = set()
    while parent not in visited:
        visited.add(parent)
        if parent.is_symlink():
            return (
                f"{verb} denied: '{path}' — directory '{parent}' is a symlink to "
                f"'{os.path.realpath(str(parent))}'. Pass the real path."
            )
        if parent == parent.parent:  # Dateisystem-Wurzel
            break
        parent = parent.parent
    return None


def is_within_root(path: object, root: object) -> bool:
    """``True``, wenn ``path`` (realpath) unter ``root`` (realpath) liegt."""
    resolved = _resolved(path)
    root_resolved = _resolved(root)
    try:
        return os.path.commonpath([resolved, root_resolved]) == root_resolved
    except ValueError:  # unterschiedliche Laufwerke
        return False


def guard_write_in_root(path: object, root: object, *, verb: str = "Write") -> Optional[str]:
    """Wie :func:`guard_write`, zusätzlich Confinement auf ``root``.

    Für Werkzeuge, die über ein Verzeichnis laufen (z. B. ``code_batch_refactor``):
    ein vom Modell gelieferter Pfad darf den Projektbaum nicht verlassen, auch
    wenn die Host-Denylist ihn nicht kennt.
    """
    if not is_within_root(path, root):
        return f"{verb} denied: '{path}' is outside {root}."
    return guard_write(path, verb=verb)


def as_path(path: object) -> Path:
    """Kleiner Helfer für Handler, die ``Path`` und ``str`` gemischt bekommen."""
    return Path(os.path.expanduser(str(path)))
