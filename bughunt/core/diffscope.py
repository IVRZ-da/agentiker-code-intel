"""Git-Diff-Scope fuer ``bughunt(op='scan')`` — nur Zeilen seit einem Ref.

``changed_lines(root, since)`` liefert je Datei die Bereiche der Zeilen, die
sich gegenueber ``<since>`` geaendert haben (Diff Arbeitsbaum gegen den Ref,
inklusive untracked Dateien). Der Scan filtert damit Kandidaten, bevor sie den
500er-Cap und die Session erreichen — das Gegenstueck zu «New Code» bei
SonarQube bzw. diff-aware Scans bei Semgrep.

Fehler (kein Repo, unbekannter Ref, git fehlt) werden als
``DiffScopeError`` gemeldet; der Scan bricht ab und faellt NICHT still auf
einen Vollscan zurueck.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Any

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class DiffScopeError(RuntimeError):
    """Der Diff-Scope ist nicht bestimmbar (Aufrufer: Fehler melden)."""


def _git(root: str, *args: str, timeout: int = 15) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", "-C", root, "-c", "core.quotepath=false", *args],
            capture_output=True, text=True, timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise DiffScopeError("git nicht gefunden") from exc
    except subprocess.TimeoutExpired as exc:
        raise DiffScopeError(f"git {args[0] if args else 'diff'} hat das Zeitlimit ueberschritten") from exc


def _decode_path(raw: str) -> str:
    p = raw.strip()
    if len(p) >= 2 and p[0] == '"' and p[-1] == '"':
        p = p[1:-1]
        p = p.replace('\\"', '"').replace("\\\\", "\\")
    return p.replace("\\", "/")


def _count_lines(path: str) -> int:
    try:
        with open(path, "rb") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def changed_lines(root: str, since: str) -> dict[str, list[tuple[int, int]]]:
    """Zeilenbereiche je Pfad (relativ zu ``root``), die seit ``since`` geaendert sind."""
    since = str(since or "").strip()
    if not since:
        raise DiffScopeError("since ist leer")
    root_abs = os.path.realpath(os.path.expanduser(root))
    check = _git(root_abs, "rev-parse", "--is-inside-work-tree")
    if check.returncode != 0 or check.stdout.strip() != "true":
        raise DiffScopeError(f"kein Git-Repository: {root_abs}")

    proc = _git(root_abs, "diff", "--relative", "--unified=0", "--no-color", "--no-ext-diff", "-M", since, timeout=30)
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = lines[0][:200] if lines else "unbekannter Fehler"
        raise DiffScopeError(f"git diff {since} fehlgeschlagen: {detail}")

    ranges: dict[str, list[tuple[int, int]]] = {}
    current: str | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target == "/dev/null":
                current = None
                continue
            p = _decode_path(target)
            if p.startswith("b/"):
                p = p[2:]
            current = p
            ranges.setdefault(current, [])
            continue
        if current is None or not line.startswith("@@"):
            continue
        m = _HUNK.match(line)
        if not m:
            continue
        start = int(m.group(1))
        count = int(m.group(2)) if m.group(2) is not None else 1
        if count > 0:
            ranges.setdefault(current, []).append((start, start + count - 1))

    # Untracked Dateien zaehlen als vollstaendig neu.
    others = _git(root_abs, "ls-files", "--others", "--exclude-standard")
    if others.returncode == 0:
        for rel in others.stdout.splitlines():
            rel = _decode_path(rel)
            if not rel:
                continue
            count = _count_lines(os.path.join(root_abs, rel))
            if count:
                ranges.setdefault(rel, []).append((1, count))
    return ranges


def in_scope(ranges: Any, line: Any) -> bool:
    """True, wenn ``line`` in einem der Bereiche liegt."""
    try:
        n = int(line)
    except (TypeError, ValueError):
        return False
    if not isinstance(ranges, list):
        return False
    for start, end in ranges:
        if start <= n <= end:
            return True
    return False
