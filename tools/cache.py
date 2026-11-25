#!/usr/bin/env python3
"""tools/cache.py — Cache infrastructure for code_intel tools.

Extracted from code_tools.py for modularity.
Provides directory-level caches, persistent symbol index management,
and cache invalidation routines used by the AST code-intel tools.

Module-level globals:
    _LANG_LOCK, _LANG_CACHE, _PARSER_CACHE, _LANG_READY
    _SYMBOL_CACHE, _DIR_SYMBOL_CACHE, _MAX_DIR_CACHE
    _PERSIST_DIR, _PERSIST_VERSION

Functions:
    _set_dir_cache, _find_project_root, _cache_key_for_path,
    _project_cache_path, persist_symbol_cache, load_symbol_cache,
    _set_cache, get_symbol_cache_stats, clear_symbol_cache,
    _invalidate_cache
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from .. import _paths
from pathlib import Path
from typing import Dict

from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)

# ---------------------------------------------------------------------------
# Language registry — maps file extensions → tree-sitter Language objects
# Lazy-loaded on first use to avoid slow imports at module level.
# ---------------------------------------------------------------------------

_LANG_LOCK = threading.Lock()
_LANG_CACHE: Dict[str, object] = {}  # ext → Language
_PARSER_CACHE: Dict[str, object] = {}  # lang_key → Parser
_LANG_READY = False
# EINE Instanz fuer alle Module: base.py legt den Cache an, cache.py und
# tools/symbols.py greifen darauf zu. Eine zweite OrderedDict hier fuehrte
# dazu, dass _invalidate_cache nur die Haelfte raeumte und capsule/export
# nach Edits veraltete Symbole lieferten (Bughunt-Runde 5, F20).
from .base import (  # noqa: E402  (bewusst nach den Globals)
    _SYMBOL_CACHE,
    _SYMBOL_LOCK,
    load_symbol_cache as _base_load_symbol_cache,
    persist_symbol_cache as _base_persist_symbol_cache,
)

# Directory-level cache for _symbols_scan_directory.
# Key:   resolved_path|lang|pattern|kind|max_results
# Value: {"mtime": float, "files": {path: mtime}, "result": str}
_DIR_SYMBOL_CACHE = OrderedDict()
_MAX_DIR_CACHE = 10


def _set_dir_cache(key: str, value: dict) -> None:
    """Store entry in directory symbol cache with LRU eviction."""
    _DIR_SYMBOL_CACHE[key] = value
    if len(_DIR_SYMBOL_CACHE) > _MAX_DIR_CACHE:
        _DIR_SYMBOL_CACHE.popitem(last=False)


# ---------------------------------------------------------------------------
# Persistent symbol index (B5) — saves/loads AST cache to disk
# ---------------------------------------------------------------------------
_PERSIST_DIR = str(_paths.cache_dir())
_PERSIST_VERSION = 2  # bump to invalidate stale caches


def _find_project_root(filepath: str = "") -> str:
    """Find the project root (monorepo or standalone) from a file path or CWD.

    Walks up from the given file (or CWD) looking for monorepo markers first,
    then generic project markers like .git, pyproject.toml, etc.

    If no filepath is given, tries HERMES_PROJECT_ROOT env var before CWD
    so that the Agent process (running from its own dir) still resolves
    the correct user project root.
    """
    if filepath:
        start = Path(filepath).resolve().parent
    else:
        # Prefer explicit env var (set by hermes config or launcher)
        env_root = os.environ.get("HERMES_PROJECT_ROOT", "")
        if env_root and Path(env_root).is_dir():
            return str(Path(env_root).resolve())
        # Walk CWD but also try common project directories
        start = Path.cwd()

    # Monorepo markers take priority
    for p in [start] + list(start.parents):
        for marker in ("pnpm-workspace.yaml", "nx.json", "lerna.json"):
            if (p / marker).exists():
                return str(p)
        # Stop at filesystem root
        if p.parent == p:
            break
    # Fallback: generic project root
    for p in [start] + list(start.parents):
        for marker in (".git", "pyproject.toml", "Cargo.toml", "go.mod"):
            if (p / marker).exists():
                return str(p)
        if p.parent == p:
            break
    return str(start)


def _cache_key_for_path(file_path: str) -> str:
    """Generate a cache key for a file path, relative to project root.

    Falls back to absolute path if the file is outside the project root
    (e.g. on a different filesystem or symlink).
    """
    root = _find_project_root(file_path)
    try:
        return str(Path(file_path).relative_to(Path(root)))
    except ValueError:
        return str(Path(file_path).resolve())


def _project_cache_path(project_root: str = "") -> str:
    """Return the per-project cache file path based on project root hash."""
    root = project_root or _find_project_root()
    h = hashlib.sha256(root.encode()).hexdigest()[:12]
    return os.path.join(_PERSIST_DIR, f"symidx_{h}.json")


def persist_symbol_cache() -> int:
    """Persistieren delegiert an tools.base — eine Implementierung, ein Fix.

    Vorher gab es zwei Kopien (base.py und hier). Jeder Fix musste doppelt
    gemacht werden, und die Kopien liefen auseinander (R7-15).
    """
    return _base_persist_symbol_cache()


def load_symbol_cache() -> int:
    """Laden delegiert an tools.base (R7-15)."""
    return _base_load_symbol_cache()


def _set_cache(key, value):
    """Store an entry in the symbol cache with LRU eviction (max 2000)."""
    with _SYMBOL_LOCK:
        _SYMBOL_CACHE[key] = value
        if len(_SYMBOL_CACHE) > 2000:
            _SYMBOL_CACHE.popitem(last=False)


def get_symbol_cache_stats() -> dict:
    """Return current symbol cache statistics."""
    with _SYMBOL_LOCK:
        return {"entries": len(_SYMBOL_CACHE)}


def clear_symbol_cache() -> None:
    """Remove all entries from the in-memory symbol cache."""
    with _SYMBOL_LOCK:
        _SYMBOL_CACHE.clear()


def _invalidate_cache(file_path: str) -> None:
    """Remove all cached entries for a specific file path.

    Used by code_replace_body and code_safe_delete to ensure stale
    cached symbol data doesn't persist after edits.
    """
    prefix = str(Path(file_path).resolve()) + "|"
    with _SYMBOL_LOCK:
        stale_keys = [k for k in _SYMBOL_CACHE if k.startswith(prefix)]
        for k in stale_keys:
            try:
                del _SYMBOL_CACHE[k]
            except KeyError as e:
                logger.debug("_invalidate_cache: key not found: %s", e)
                pass
    if stale_keys:
        logger.debug("Invalidated %d cache entries for %s", len(stale_keys), file_path)
