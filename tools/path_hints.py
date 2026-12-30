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
from typing import Iterable, Optional, Sequence

from .._paths import is_generated_file

_DEFAULT_LIMIT = 3
# rglob im Home-Verzeichnis waere teuer; der Walk bricht hart ab.
_MAX_DEPTH = 4
_MAX_ENTRIES = 2500
_TIME_BUDGET_S = 0.15

# Verzeichnisse, in denen niemand seine Quelle sucht. `.`-Praefix und die
# Liste aus _paths (node_modules, dist, build, coverage, vendor …) sind
# dieselbe Semantik wie im Index.
_SKIP_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", "dist", "build", ".next", ".nuxt",
    "__pycache__", ".cache", ".venv", "venv", "env", "site-packages",
    ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "coverage",
    "vendor", "target", ".gradle", ".idea",
    # Build-Ausgaben, die keine Dot-Dirs sind (R23-01)
    "storybook-static", "public_dist", ".output", ".svelte-kit",
})


def walk_files(
    root: str,
    suffixes: Iterable[str] = (),
    *,
    max_files: int = 5000,
    max_depth: int = _MAX_DEPTH,
    time_budget_s: float = _TIME_BUDGET_S,
    stats: Optional[dict] = None,
) -> Iterable[str]:
    """Source-Dateien unter ``root`` — BFS, harte Schranken, kein ``sorted``.

    ``Path.rglob`` ueber ``/home/jo`` brauchte 27,7 s und lieferte Treffer aus
    ``~/.cache/uv``. Dieser Generator respektiert Skip-Dirs, Tiefe, Dateizahl
    und ein Zeitbudget und materialisiert nichts.

    ``stats`` (optional) wird beim Beenden gefuellt:
    ``files``, ``truncated``, ``reason`` (max_files | time_budget | depth |
    None) und ``depth_limited`` (Zahl der wegen ``max_depth`` verworfenen
    Verzeichnisse). R30-04: ohne diesen Kanal war ein Depth-Cut unsichtbar —
    ``scan_truncated`` blieb false, waehrend Unterbaeume fehlten.
    """
    wanted = tuple(s.lower() for s in suffixes)
    deadline = time.monotonic() + time_budget_s
    produced = 0
    depth_limited = 0
    reason: Optional[str] = None
    stack: list[tuple[str, int]] = [(root, 0)]
    try:
        while stack:
            if time.monotonic() > deadline:
                reason = "time_budget"
                return
            directory, depth = stack.pop()
            if depth > max_depth:
                depth_limited += 1
                continue
            try:
                with os.scandir(directory) as it:
                    for entry in it:
                        if time.monotonic() > deadline:
                            reason = "time_budget"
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
                                # Eine Semantik fuer alle Scans (R23-01): Vite-Chunks,
                                # *.min.js und public/*/assets sind Build-Ausgabe.
                                if is_generated_file(entry.path, root):
                                    continue
                                # R31-08: erst abbrechen, wenn wirklich eine
                                # weitere Datei vorliegt — sonst meldete ein
                                # Baum mit exakt max_files Dateien truncated.
                                if produced >= max_files:
                                    reason = "max_files"
                                    return
                                produced += 1
                                yield entry.path
                        except OSError:
                            continue
            except OSError:
                continue
    finally:
        if stats is not None:
            stats["files"] = produced
            stats["depth_limited"] = depth_limited
            stats["reason"] = reason or ("depth" if depth_limited else None)
            stats["truncated"] = stats["reason"] is not None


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


_TEXT_SUFFIXES = frozenset({
    ".md", ".markdown", ".txt", ".rst", ".json", ".jsonl", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".env", ".log", ".csv", ".tsv", ".xml",
    ".lock", ".mdx", ".html", ".htm", ".css", ".scss",
})


def _shebang(path: str) -> str:
    """Erste Zeile einer endungslosen Datei, wenn sie ein Shebang ist."""
    try:
        with open(path, "rb") as fh:
            first = fh.readline(80)
    except OSError:
        return ""
    if first.startswith(b"#!"):
        return first.decode("utf-8", "replace").strip()[:60]
    return ""


def unsupported_language_error(path: object, supported: Iterable[str] = ()) -> str:
    """Fehlermeldung fuer Nicht-Quell-Dateien, die den richtigen Weg nennt.

    0.6.152 (Adoption B4): code_search/code_symbols auf README.md/JSON liefen in
    "Unsupported language … Supported: c, cpp, …" — eine Sackgasse, die den
    Rueckfall auf cat/read_file provoziert. Die Meldung nennt read_file jetzt
    ausdruecklich.

    A3 (Oekonomie 2026-12-30): die 30-d-Fehlerliste fuehrte diese Klasse (9 von
    23 Fehlern in 7 d). Deshalb jetzt drei Zweige statt einer langen Liste:
    Textdatei -> read_file + Textsuche-Hinweis; endungslos -> Shebang nennen;
    sonst Source-Liste behalten.
    """
    p = str(path)
    suffix = Path(p).suffix.lower()
    msg = f"Unsupported language for '{path}'."
    if suffix in _TEXT_SUFFIXES:
        msg += (
            " Keine AST-Sprache (Textdatei) — Inhalt: read_file (offset/limit);"
            ' Textsuche: code_search op="search" query="<begriff>" path=<datei>.'
        )
        return msg
    if not suffix:
        sb = _shebang(p)
        msg += " Datei ohne Endung"
        if sb:
            msg += f" (Shebang: {sb})"
        msg += " — kein AST-Parser; nutze terminal oder read_file."
        return msg
    listing = ", ".join(sorted({str(s) for s in supported if s})) if supported else ""
    if listing:
        msg += f" Supported: {listing}."
    msg += (
        " For non-source files (README.md, JSON, YAML, logs) use read_file;"
        " the code_* parser only reads source code."
    )
    return msg
