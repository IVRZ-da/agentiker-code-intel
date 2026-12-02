"""Pfad-Fehler mit Vorschlag statt Sackgasse.

Gemessen (30 Tage, state.db): 4 calls endeten mit "Path not found" und einem
geratenen Pfad ("demo.ts"). Ein Modell, das dort eine Sackgasse sieht, nimmt
beim naechsten Mal wieder ``cat``. Der Fehler nennt deshalb jetzt Kandidaten
mit gleichem Dateinamen unterhalb des Arbeitsverzeichnisses.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Iterable, Sequence

_DEFAULT_LIMIT = 3
# rglob im Home-Verzeichnis waere teuer; der Walk bricht hart ab.
_MAX_DEPTH = 4
_MAX_ENTRIES = 2500
_TIME_BUDGET_S = 0.15

# Verzeichnisse, in denen niemand seine Quelle sucht.
_SKIP_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", "dist", "build", ".next", ".nuxt",
    "__pycache__", ".cache", ".venv", "venv", "env", "site-packages",
    ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "coverage",
    "vendor", "target", ".gradle", ".idea",
})


def walk_files(
    root: str,
    suffixes: Iterable[str] = (),
    *,
    max_files: int = 5000,
    max_depth: int = _MAX_DEPTH,
    time_budget_s: float = _TIME_BUDGET_S,
) -> Iterable[str]:
    """Source-Dateien unter ``root`` — BFS, harte Schranken, kein ``sorted``.

    ``Path.rglob`` ueber ``/home/jo`` brauchte 27,7 s und lieferte Treffer aus
    ``~/.cache/uv``. Dieser Generator respektiert Skip-Dirs, Tiefe, Dateizahl
    und ein Zeitbudget und materialisiert nichts.
    """
    wanted = tuple(s.lower() for s in suffixes)
    deadline = time.monotonic() + time_budget_s
    produced = 0
    stack: list[tuple[str, int]] = [(root, 0)]
    while stack:
        if produced >= max_files or time.monotonic() > deadline:
            return
        directory, depth = stack.pop()
        if depth > max_depth:
            continue
        try:
            with os.scandir(directory) as it:
                for entry in it:
                    if produced >= max_files or time.monotonic() > deadline:
                        return
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            name = entry.name
                            if name.startswith(".") or name in _SKIP_DIRS:
                                continue
                            stack.append((entry.path, depth + 1))
                        elif entry.is_file(follow_symlinks=False):
                            if wanted and not entry.name.lower().endswith(wanted):
                                continue
                            produced += 1
                            yield entry.path
                    except OSError:
                        continue
        except OSError:
            continue


def suggest_paths(
    path: str,
    bases: Sequence[str] | None = None,
    limit: int = _DEFAULT_LIMIT,
) -> list[str]:
    """Dateien mit gleichem Namen unterhalb von ``bases`` (Default: cwd)."""
    name = Path(str(path)).name
    if not name:
        return []
    roots: Iterable[str] = bases or [os.getcwd()]
    hits: list[str] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for candidate in walk_files(root, (), max_files=_MAX_ENTRIES):
            if os.path.basename(candidate) == name:
                hits.append(candidate)
                if len(hits) >= limit:
                    return hits
    return hits


def path_error(path: str, bases: Sequence[str] | None = None) -> str:
    """``Path not found`` mit Kandidaten und dem naechsten sinnvollen Schritt."""
    msg = f"Path not found: {path}"
    hits = suggest_paths(path, bases)
    if hits:
        msg += "\nMeinten Sie: " + ", ".join(hits)
    else:
        msg += (
            "\nTipp: relative Pfade werden gegen das Arbeitsverzeichnis aufgeloest — "
            'absolut angeben oder code_search op="overview" path="<projektordner>" '
            "nutzen, um die Struktur zu sehen."
        )
    return msg
