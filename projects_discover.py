"""Projekt-Discovery — findet Git-Repos/Marker-Ordner als Registrierungs-Vorschlaege (t08).

Read-only: scannt Roots bounded (Tiefe, Verzeichnis-Deckel), ueberspringt Build-/Cache-Ordner
und versteckte Verzeichnisse. Stdlib-only, keine relativen Importe (Dashboard laedt per
``_load_module``).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable, Optional

DEFAULT_ROOTS = ("~/dev", "~/projekte")
MAX_DEPTH = 4
MAX_DIRS = 4000
MAX_CANDIDATES = 200
SKIP_DIRS = frozenset({
    "node_modules", ".venv", "venv", "__pycache__", ".git", ".hg", ".svn", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", ".hypothesis", ".next", ".turbo", ".cache", "dist",
    "build", "target", "out", "vendor", ".idea", ".vscode", "coverage",
})
MARKERS = ("pyproject.toml", "package.json", "Cargo.toml", "go.mod")


def _norm(path: Any) -> str:
    raw = str(path or "").strip()
    if not raw:
        return ""
    try:
        return os.path.abspath(os.path.expanduser(raw))
    except (OSError, ValueError):
        return raw


def _owns(folder: str, path: str) -> bool:
    f = str(folder or "").rstrip("/\\")
    t = str(path or "").rstrip("/\\")
    if not f or not t:
        return False
    return t == f or t.startswith(f + os.sep) or t.startswith(f + "/")


def _registered_folders(bridge: Any) -> list[str]:
    if bridge is None:
        return []
    try:
        projects = bridge.list_projects(include_archived=True)
    except Exception:  # noqa: BLE001 — Discovery darf nie an der Bridge scheitern
        return []
    folders: list[str] = []
    for project in projects or []:
        if not isinstance(project, dict):
            continue
        for entry in project.get("folders") or []:
            if isinstance(entry, dict):
                path = _norm(entry.get("path"))
                if path:
                    folders.append(path)
    return folders


def discover_projects(
    roots: Optional[Iterable[Any]] = None,
    *,
    max_depth: int = MAX_DEPTH,
    bridge: Any = None,
    max_dirs: int = MAX_DIRS,
    max_candidates: int = MAX_CANDIDATES,
) -> dict[str, Any]:
    """Roots bounded nach Projektkandidaten absuchen; schreibt nichts."""
    root_texts = [str(root) for root in (roots if roots is not None else DEFAULT_ROOTS)]
    registered = _registered_folders(bridge)
    found: list[dict[str, Any]] = []
    accepted_paths: list[str] = []
    scanned = 0
    truncated = False
    for root_text in root_texts:
        if truncated:
            break
        base = Path(_norm(root_text))
        if not base.is_dir():
            continue
        base_parts = len(base.parts)
        for dirpath, dirnames, _filenames in os.walk(base):
            if truncated:
                break
            current = Path(dirpath)
            depth = len(current.parts) - base_parts
            dirnames[:] = sorted(
                name for name in dirnames
                if name not in SKIP_DIRS and not name.startswith(".") and depth + 1 <= max_depth
            )
            scanned += 1
            if scanned > max_dirs:
                truncated = True
                break
            if current == base:
                continue
            path = str(current)
            is_git = (current / ".git").exists()
            has_marker = any((current / marker).is_file() for marker in MARKERS)
            if not (is_git or has_marker):
                continue
            if not is_git and any(_owns(existing, path) and existing != path for existing in accepted_paths):
                continue
            accepted_paths.append(path)
            if len(found) >= max_candidates:
                truncated = True
                break
            found.append({
                "path": path,
                "name": current.name,
                "already_registered": any(_owns(folder, path) for folder in registered),
            })
    found.sort(key=lambda item: item["path"])
    return {
        "roots": root_texts,
        "max_depth": max_depth,
        "count": len(found),
        "truncated": truncated,
        "scanned_dirs": min(scanned, max_dirs),
        "candidates": found,
    }
