#!/usr/bin/env python3
"""
tools/base.py — Gemeinsame Infrastruktur für code_intel tools.

Stellt bereit:
- Language-Registry (tree-sitter Parser/Language)
- Symbol-Cache (OrderedDict mit Persistenz)
- Basis-Utilities: _find_project_root, detect_language, _classify_node,
  _classify_symbol_kind, _detect_if_method, _extract_candidate, _setup_query
- Konstanten: _EXT_TO_LANG, _NODE_KIND_MAP, _SYMBOL_QUERIES
"""

import json
import os
import threading
from collections import OrderedDict
from .. import _paths
from .._paths import is_generated_file, iter_source_files  # noqa: F401 — re-export
from .._atomic import atomic_write_json, quarantine_corrupt
from pathlib import Path
from typing import Dict, Optional

from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)

# ---------------------------------------------------------------------------
# Language registry — maps file extensions → tree-sitter Language objects
# Lazy-loaded on first use to avoid slow imports at module level.
# ---------------------------------------------------------------------------

_LANG_LOCK = threading.Lock()
_LANG_CACHE: Dict[str, object] = {}   # ext → Language
_PARSER_CACHE: Dict[str, object] = {} # lang_key → Parser
_LANG_READY = False
_SYMBOL_CACHE: OrderedDict = OrderedDict()
#: Schuetzt _SYMBOL_CACHE. Ohne Lock kollidierte die Iteration in
#: _invalidate_cache mit clear_symbol_cache() aus einer anderen Session:
#: "RuntimeError: OrderedDict mutated during iteration" — und zwar NACH dem
#: erfolgreichen Datei-Write, sodass ein Retry den Code duplizierte (R7-10).
_SYMBOL_LOCK = threading.RLock()

# ---------------------------------------------------------------------------
# Persistent symbol index — saves/loads AST cache to disk
# ---------------------------------------------------------------------------
_PERSIST_DIR = str(_paths.cache_dir())
_PERSIST_VERSION = 2  # bump to invalidate stale caches
#: Obergrenze fuer persistierte Projekt-Caches (LRU ueber mtime).
_PERSIST_MAX_FILES = 50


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
        env_root = os.environ.get("HERMES_PROJECT_ROOT", "")
        if env_root and Path(env_root).is_dir():
            return str(Path(env_root).resolve())
        start = Path.cwd()

    for p in [start] + list(start.parents):
        for marker in ("pnpm-workspace.yaml", "nx.json", "lerna.json"):
            if (p / marker).exists():
                return str(p)
        if p.parent == p:
            break
    for p in [start] + list(start.parents):
        for marker in (".git", "pyproject.toml", "Cargo.toml", "go.mod"):
            if (p / marker).exists():
                return str(p)
        if p.parent == p:
            break
    return str(start)


def _project_cache_path(project_root: str = "") -> str:
    """Return the per-project cache file path based on project root hash."""
    import hashlib
    root = project_root or _find_project_root()
    h = hashlib.sha256(root.encode()).hexdigest()[:12]
    return os.path.join(_PERSIST_DIR, f"symidx_{h}.json")


def _has_same_payload(path: str, data: dict) -> bool:
    """R12-09: identische Nutzlast nicht neu schreiben.

    ``on_session_end`` feuert pro Turn. ``atomic_write_json`` schrieb die Datei
    jedes Mal neu — neue mtime bei unveraendertem Inhalt. Das triggert Watcher
    und Backups und laesst die LRU-Verdraengung (``_evict_old_cache_files``,
    sortiert nach mtime) eine unveraenderte Datei als "frisch" gelten. Der
    dict-Vergleich ist reihenfolgeunabhaengig, kaputte Dateien gelten als
    "anders" und werden ueberschrieben.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh) == data
    except (OSError, ValueError):
        return False


def persist_symbol_cache() -> int:
    """Save current symbol cache to disk. Returns number of entries saved."""
    with _SYMBOL_LOCK:
        if not _SYMBOL_CACHE:
            return 0
        snapshot = list(_SYMBOL_CACHE.items())
    os.makedirs(_PERSIST_DIR, exist_ok=True)
    # Eintraege nach Projekt-Root gruppieren und je Projekt eine Datei
    # schreiben. Vorher landete der prozessweite Cache ALLER Projekte in der
    # Datei des CWD-Roots — eine Session im Projekt fand ihre eigene Datei
    # nie, und gleichnamige Pfade konnten fremde Symbole erben (R7-15).
    groups: Dict[str, Dict[str, object]] = {}
    root_memo: Dict[str, str] = {}
    for k, v in snapshot:
        key = str(k) if not isinstance(k, str) else k
        head = key.split("|", 1)[0]
        parent = os.path.dirname(head) or head
        root = root_memo.get(parent)
        if root is None:
            root = _find_project_root(head) if os.path.isabs(head) else "_unknown"
            root_memo[parent] = root
        try:
            json.dumps({key: v})
        except (TypeError, ValueError) as e:
            logger.debug("_persist_cache: skipping non-serializable entry: %s", e)
            continue
        groups.setdefault(root, {})[key] = v

    total = 0
    for root, entries in groups.items():
        path = _project_cache_path(root if root != "_unknown" else "")
        data = {
            "version": _PERSIST_VERSION,
            "project_root": root,
            "entries": entries,
        }
        try:
            if _has_same_payload(path, data):
                total += len(entries)
                continue
            atomic_write_json(path, data)
            total += len(entries)
            logger.debug("Persisted %d symbol cache entries to %s", len(entries), path)
        except Exception as e:
            logger.warning("Failed to persist symbol cache to %s: %s", path, e)
    _evict_old_cache_files()
    return total


def _evict_old_cache_files(keep: int = _PERSIST_MAX_FILES) -> None:
    """Aelteste ``symidx_*.json`` verdraengen (LRU ueber mtime).

    Eine Datei pro Projekt ohne Obergrenze waechst unbegrenzt — dieselbe
    Luecke wie bei den Graph-Dateien (R7-12).
    """
    base_dir = Path(_PERSIST_DIR)
    try:
        files = sorted(
            base_dir.glob("symidx_*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def load_symbol_cache() -> int:
    """Load symbol cache entries from disk. Returns number of entries loaded.

    Liest ALLE ``symidx_*.json`` im Cache-Verzeichnis, nicht nur die Datei des
    aktuellen CWD-Roots. Der Schluessel enthaelt den absoluten Dateipfad, fremde
    Eintraege kollidieren deshalb nicht — und eine Session findet ihre Eintraege
    unabhaengig davon, in welchem Verzeichnis der Gateway-Prozess laeuft (R7-15).
    """
    base_dir = Path(_PERSIST_DIR)
    if not base_dir.is_dir():
        return 0
    total = 0
    for path in sorted(base_dir.glob("symidx_*.json")):
        total += _load_one_cache_file(path)
    return total


def _load_one_cache_file(path) -> int:
    """Eine Cache-Datei laden; kaputte Dateien beiseitelegen (R7-14)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("version") != _PERSIST_VERSION:
            logger.info("Symbol cache version mismatch in %s, skipping", path)
            return 0
        loaded = 0
        with _SYMBOL_LOCK:
            for k, v in data.get("entries", {}).items():
                if k not in _SYMBOL_CACHE:
                    _SYMBOL_CACHE[k] = v
                    loaded += 1
        if loaded:
            logger.info("Loaded %d symbol cache entries from %s", loaded, path)
        return loaded
    except json.JSONDecodeError as e:
        if quarantine_corrupt(path):
            logger.warning(
                "Symbol cache %s war unlesbar (%s) — als .corrupt beiseitegelegt",
                path, e,
            )
        return 0
    except Exception as e:
        logger.warning("Failed to load symbol cache from %s: %s", path, e)
        return 0


def _set_cache(key, value):
    with _SYMBOL_LOCK:
        _SYMBOL_CACHE[key] = value
        if len(_SYMBOL_CACHE) > 2000:
            _SYMBOL_CACHE.popitem(last=False)


def get_symbol_cache_stats() -> dict:
    with _SYMBOL_LOCK:
        return {"entries": len(_SYMBOL_CACHE)}


def clear_symbol_cache() -> None:
    with _SYMBOL_LOCK:
        _SYMBOL_CACHE.clear()


def _invalidate_cache(file_path: str) -> None:
    """Remove all cached entries for a specific file path."""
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


# ── Extension → language key mapping ──────────────────────────────────────
_EXT_TO_LANG = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".mts": "typescript",
    ".cts": "typescript",
    ".rs": "rust",
    ".rt": "rattle",
    ".antt": "antt",
    ".go": "go",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".h": "c",
    ".hpp": "cpp",
}

# Node types that indicate specific symbol kinds.
# Eine Quelle: die Kopie hier und in ``tools/language.py`` liefen auseinander —
# neue Knotentypen (TS `abstract_class_declaration`, `internal_module`) wirkten
# nur dort, während symbols_extractor über diese Datei klassifiziert (R23-06).
from .language import _NODE_KIND_MAP  # noqa: E402, F401 — re-export
from .symbol_queries import _SYMBOL_QUERIES  # noqa: E402, F401

# ── Language / parser helpers ─────────────────────────────────────────────

def _init_languages():
    """Load all language grammars. Thread-safe, runs once."""
    global _LANG_READY, _LANG_CACHE
    with _LANG_LOCK:
        if _LANG_READY:
            return

        try:
            import tree_sitter_go as tsgo
            import tree_sitter_java as tsjava
            import tree_sitter_javascript as tsjs
            import tree_sitter_python as tspython
            import tree_sitter_rust as tsrust
            import tree_sitter_typescript as tsts
            from tree_sitter import Language
            try:
                import tree_sitter_rattle as tsrattle
            except ImportError:
                tsrattle = None
        except ImportError as e:
            logger.warning("Code intelligence deps not installed: %s", e)
            return

        langs = {
            "python": Language(tspython.language()),
            "javascript": Language(tsjs.language()),
            "typescript": Language(tsts.language_typescript()),
            "tsx": Language(tsts.language_tsx()),
            "rust": Language(tsrust.language()),
            "go": Language(tsgo.language()),
            "java": Language(tsjava.language()),
        }
        if tsrattle is not None:
            langs["rattle"] = Language(tsrattle.language())

        _LANG_CACHE.update(langs)
        _LANG_READY = True


def _get_language(lang_key: str):
    """Get a tree-sitter Language by key, lazy-loading if needed."""
    if not _LANG_READY:
        _init_languages()
    return _LANG_CACHE.get(lang_key)


def _get_parser(lang_key: str):
    """Get or create a cached tree-sitter Parser for a language."""
    if not _LANG_READY:
        _init_languages()

    if lang_key not in _PARSER_CACHE:
        lang = _LANG_CACHE.get(lang_key)
        if lang is None:
            return None
        from tree_sitter import Parser
        parser = Parser(lang)
        _PARSER_CACHE[lang_key] = parser

    return _PARSER_CACHE[lang_key]


def detect_language(path: str, explicit_lang: Optional[str] = None) -> Optional[str]:
    """Detect language from file extension or explicit override."""
    if explicit_lang:
        return explicit_lang.lower()
    ext = Path(path).suffix.lower()
    return _EXT_TO_LANG.get(ext)


def _classify_node(node, query_capture_name: str) -> str:
    """Classify a tree-sitter node into a symbol kind."""
    if query_capture_name == "name":
        pass
    kind = _NODE_KIND_MAP.get(node.type)
    if kind:
        return kind
    return "symbol"


def _classify_symbol_kind(def_node, name_node=None) -> str:
    """Determine symbol kind from AST node type.

    Handles ``decorated_definition`` (unwraps to inner node) and Go
    ``type_spec`` with struct/interface children.
    """
    kind = _NODE_KIND_MAP.get(def_node.type, "symbol")
    if def_node.type == "decorated_definition" and kind == "symbol":
        for child in def_node.children:
            inner_kind = _NODE_KIND_MAP.get(child.type)
            if inner_kind:
                kind = inner_kind
                break
    if def_node.type == "type_spec" and kind in ("symbol", "type"):
        for child in def_node.children:
            child_kind = _NODE_KIND_MAP.get(child.type)
            if child_kind in ("struct", "interface"):
                kind = child_kind
                break
    # R24-01/R25-01: ``const f = () => …`` ist eine Funktion, ``const a = 1`` eine
    # Variable. Der Query liefert fuer beide denselben Statement-Knoten, deshalb
    # entscheidet der Deklarator DIESES Symbols (``name_node.parent``) — nicht das
    # ganze Statement. Vorher wurde bei ``const a = 1, f = () => 2`` jedes Symbol
    # zur Funktion.
    if def_node.type == "lexical_declaration":
        decl = name_node.parent if name_node is not None else None
        if decl is not None and decl.type == "variable_declarator":
            for inner in decl.children:
                if inner.type in ("arrow_function", "function_expression"):
                    return "function"
            return kind
        # Ohne Namen (Altaufrufer): Statement-weit, wie vor R25-01.
        for child in def_node.children:
            if child.type == "variable_declarator":
                for inner in child.children:
                    if inner.type in ("arrow_function", "function_expression"):
                        return "function"
    return kind


def _detect_if_method(def_node, current_kind: str) -> str:
    """Walk up the parent chain (max 4 levels) to detect if this
    function is actually a method (inside a class/struct/impl body).
    """
    kind = current_kind
    if kind != "function":
        return kind
    _cur = def_node.parent
    _depth = 0
    while _cur and _depth < 4:
        _par = _cur.parent
        if _cur.type == "block" and _par and _par.type == "class_definition":
            kind = "method"
            break
        elif _cur.type in ("class_body", "declaration_list"):
            if _par and _par.type in (
                "class_declaration", "class_definition",
                "impl_item", "struct_item",
            ):
                kind = "method"
            break
        elif _cur.type in ("decorated_definition", "abstract_method_declaration"):
            _cur = _par
            _depth += 1
            continue
        break
    return kind


def _extract_candidate(def_node, name_node, source, source_lines, kind, include_body):
    """Build a single symbol dict from an AST match."""
    name_text = name_node.text.decode("utf-8", errors="replace")
    start_line = def_node.start_point[0] + 1
    end_line = def_node.end_point[0] + 1
    sig_start = def_node.start_point[0]
    sig_end = min(def_node.end_point[0], sig_start + 2)
    signature = b"\n".join(source_lines[sig_start:sig_end]).decode("utf-8", errors="replace").strip()
    sym = {
        "name": name_text,
        "kind": kind,
        "line": start_line,
        "end_line": end_line,
        "signature": signature,
    }
    if include_body:
        sym["body"] = source[def_node.start_byte:def_node.end_byte].decode("utf-8", errors="replace")
    return sym


def _setup_query(lang_key: str):
    """Load parser and language, then compile symbol query.

    Returns ``(parser, language, query)`` or ``None`` on failure.
    """
    from tree_sitter import Query
    parser = _get_parser(lang_key)
    lang = _get_language(lang_key)
    if parser is None or lang is None:
        return None
    query_text = _SYMBOL_QUERIES.get(lang_key)
    if not query_text:
        # R41-D02: hier stand ein sprachgemischter Fallback (Python- und
        # C-artige Muster in einem Query). Er kompilierte fuer keine der
        # geladenen Grammatiken, fiel auf "return None" und meldete das nur
        # auf debug — jeder Aufruf lief also still ins Leere.
        logger.debug("No symbol query for language '%s'", lang_key)
        return None
    try:
        query = Query(lang, query_text)
    except Exception as e:
        logger.debug("Query compile error for %s: %s", lang_key, e)
        return None
    return parser, lang, query


__all__ = [
    '_find_project_root', '_get_language', '_get_parser', 'detect_language',
    '_classify_node', '_classify_symbol_kind', '_detect_if_method',
    '_extract_candidate', '_setup_query', '_init_languages',
    '_SYMBOL_CACHE', '_set_cache',
    '_EXT_TO_LANG', '_NODE_KIND_MAP', '_SYMBOL_QUERIES',
    '_invalidate_cache', 'get_symbol_cache_stats', 'clear_symbol_cache',
    'persist_symbol_cache', 'load_symbol_cache',
]
