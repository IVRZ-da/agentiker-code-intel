"""tools/knowledge_graph.py — Pre-indexed code knowledge graph with SQLite cache.

Provides:
- code_index — Build/persist import graph for a project
- code_graph_query — Query cached graph (callers, callees, hot paths, cycles)
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .._fmt import fmt_err, fmt_ok
from .._import_graph import ImportGraph, ImportParseUnavailable
from .. import _paths
from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)

__all__ = ["code_index_tool", "code_graph_query_tool",
           "CODE_INDEX_SCHEMA", "CODE_GRAPH_QUERY_SCHEMA"]

# ---------------------------------------------------------------------------
# Schema: code_index
# ---------------------------------------------------------------------------
CODE_INDEX_SCHEMA = {
    "name": "code_index",
    "description": (
        "Build and persist a code knowledge graph for a project. "
        "Scans all source files, builds import relationships, call graphs, "
        "and caches them in a SQLite database (~/.hermes/code_graph/<project>.db). "
        "Subsequent calls are instant (mtime check). Use force_rescan=True to rebuild."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Project root path.",
            },
            "force_rescan": {
                "type": "boolean",
                "description": "Force full rescan even if cache is fresh (default: false).",
                "default": False,
            },
            "depth": {
                "type": "integer",
                "description": "Directory scan depth (default: 5).",
                "default": 5,
            },
        },
        "required": ["path"],
    },
}

# ---------------------------------------------------------------------------
# Schema: code_graph_query
# ---------------------------------------------------------------------------
CODE_GRAPH_QUERY_SCHEMA = {
    "name": "code_graph_query",
    "description": (
        "Query a cached code knowledge graph. Returns callers, callees, "
        "hot paths, cycles, or dependency health for a project. "
        "Run code_index first to build the cache."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Project root path (must have been indexed).",
            },
            "query": {
                "type": "string",
                "enum": ["callers", "callees", "hot_paths", "cycles", "health", "summary"],
                "description": "Query type.",
            },
            "symbol": {
                "type": "string",
                "description": "File path or symbol name for callers/callees queries.",
            },
            "top_n": {
                "type": "integer",
                "description": "Max results (default: 10).",
                "default": 10,
            },
        },
        "required": ["path", "query"],
    },
}


# ---------------------------------------------------------------------------
# Default cache path
# ---------------------------------------------------------------------------
#: Obergrenze fuer Graph-Dateien im Cache-Verzeichnis (LRU ueber mtime).
_GRAPH_DB_MAX_FILES = 32


def _default_cache_path(project_root: str) -> str:
    """Cache-Datei je Projekt: ``graph_<hash12>.db``.

    Vorher hiess die Datei nach dem Verzeichnis-BASENAME: jedes Projekt mit
    einem Ordner ``src`` teilte ``src.db``, und die Knoten verschiedener
    Projekte landeten in einer Datei (R7-12). Der Hash des absoluten Roots
    trennt sie; die aeltesten Dateien werden bei Bedarf verdraengt.
    """
    root = str(Path(project_root).expanduser().resolve())
    digest = hashlib.sha256(root.encode("utf-8")).hexdigest()[:12]
    base = _paths.plugin_data_dir("code_graph")
    _evict_old_graphs(base)
    return str(base / f"graph_{digest}.db")


def _evict_old_graphs(base, keep: int = _GRAPH_DB_MAX_FILES) -> None:
    """Aelteste ``graph_*.db`` loeschen, damit der Cache nicht unbegrenzt waechst."""
    try:
        files = sorted(
            base.glob("graph_*.db"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for old in files[keep:]:
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(str(old) + suffix).unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Tool: code_index
# ---------------------------------------------------------------------------
def code_index_tool(path: str, force_rescan: bool = False, depth: int = 5) -> str:
    """Build and persist a code knowledge graph for a project."""
    project = Path(path).expanduser().resolve()
    if not project.exists():
        return fmt_err(f"Path not found: {path}")
    # R33-A4: eine Datei als path ergab "files_indexed: 0" samt status=ok —
    # der Aufrufer hielt einen leeren Index fuer ein Ergebnis.
    if not project.is_dir():
        return fmt_err(
            f"Not a directory: {path}. code_index indiziert ein Projektverzeichnis; "
            f"fuer eine einzelne Datei code_search op=overview oder op=symbols nutzen."
        )

    db_path = _default_cache_path(str(project))

    try:
        graph = ImportGraph.for_project(str(project), db_path, depth, force_rescan)
    except ImportParseUnavailable as exc:
        return fmt_err(
            f"Index nicht erstellt: {exc}. Das ist ein Abhaengigkeits-/Laufzeitproblem "
            f"(tree-sitter fehlt in dieser Python-Umgebung), kein leeres Projekt — "
            f"der Parser-Stack muss installiert sein (z. B. im Hermes-Runtime-Venv)."
        )

    stats = {
        "project": str(project),
        "cache": db_path,
        "files_indexed": len(graph._graph),
        "edges": sum(len(v) for v in graph._graph.values()),
        "rescan": force_rescan or not Path(db_path).exists(),
    }
    # Persistenter Call-Graph (calls/implements, inkrementell per SHA-256) mitpflegen.
    try:
        from .._call_graph import call_graph_db_path, ensure_call_graph

        cg_stats = ensure_call_graph(project, force=force_rescan)
        stats["call_graph"] = {
            "cache": call_graph_db_path(project),
            "files": cg_stats.get("files", 0),
            "defs": cg_stats.get("defs", 0),
            "calls": cg_stats.get("calls", 0),
            "changed": cg_stats.get("changed", 0),
            "removed": cg_stats.get("removed", 0),
            "truncated": cg_stats.get("truncated", False),
            "unparsed": cg_stats.get("unparsed", 0),
            **({"warning": cg_stats["warning"]} if cg_stats.get("warning") else {}),
        }
    except Exception as exc:  # noqa: BLE001 — Import-Graph bleibt nutzbar
        stats["call_graph"] = {"error": str(exc)}
    # R39-P3-12: 0 Dateien sah wie ein erfolgreicher Lauf aus — der wahrscheinliche
    # Grund (keine unterstuetzte Dateiendung) gehoert in die Antwort.
    if not stats["files_indexed"]:
        stats["warning"] = (
            "keine unterstuetzte Quelldatei gefunden — code_index erwartet "
            ".py/.ts/.js/.go/.rs/.java; ein leeres Verzeichnis und ein Verzeichnis "
            "ohne passende Dateien sehen sonst gleich aus."
        )
    return fmt_ok(stats)


# ---------------------------------------------------------------------------
# Tool: code_graph_query
# ---------------------------------------------------------------------------
_KG_DEF_RE = None


def _kg_resolve_symbol(graph, symbol: str):
    """Loese ``symbol`` auf eine Datei im Knowledge-Graph auf.

    Reihenfolge: (1) exakter/teilweiser Dateipfad, (2) Definition suchen
    (``def``/``class``/``func``/``function``/``const`` …). Frueher wurde nur
    gegen Dateipfade gematcht — ein Symbolname wie ``callers(Foo)`` konnte
    deshalb nie funktionieren, obwohl der Parameter ``symbol`` heisst.
    """
    import re as _re
    from pathlib import Path as _Path

    for node in graph._graph:
        if symbol in node:
            return node

    global _KG_DEF_RE
    if _KG_DEF_RE is None:
        _KG_DEF_RE = _re.compile(
            r"^\s*(?:export\s+)?(?:async\s+)?"
            r"(?:def|class|func|function|const|let|var|type|interface)\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)",
            _re.MULTILINE,
        )
    for node in graph._graph:
        try:
            text = _Path(node).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if symbol not in text:
            continue
        for match in _KG_DEF_RE.finditer(text):
            if match.group(1) == symbol:
                return node
    return None


def code_graph_query_tool(path: str, query: str,
                          symbol: str = "", top_n: int = 10) -> str:
    """Query a cached code knowledge graph."""
    project = Path(path).expanduser().resolve()
    if not project.exists():
        return fmt_err(f"Path not found: {path}")

    db_path = _default_cache_path(str(project))
    # for_project prueft die Frische und rescannt bei Abweichungen; load() allein
    # lieferte auch nach Edits und neuen Dateien den alten Stand (R7-09).
    try:
        graph = ImportGraph.for_project(str(project), db_path=db_path, force_rescan=False)
    except ImportParseUnavailable as exc:
        return fmt_err(
            f"Graph nicht lesbar: {exc}. tree-sitter fehlt in dieser Python-Umgebung; "
            f"der Cache kann nicht neu geprueft werden, statt 0 Kanten zu melden."
        )
    if not graph.files:
        return fmt_err(
            f"No cached graph for {project}. Run code_index first."
        )

    if query == "summary":
        return fmt_ok({
            "project": str(project),
            "files": len(graph._graph),
            "edges": sum(len(v) for v in graph._graph.values()),
            "hot_paths": graph.find_hot_paths(top_n),
            "cycles": len(graph.find_cycles()),
        })

    elif query == "hot_paths":
        hot = graph.find_hot_paths(top_n)
        return fmt_ok({"hot_paths": hot})

    elif query == "cycles":
        cycles = graph.find_cycles()
        return fmt_ok({
            "cycles_found": len(cycles),
            "cycles": cycles[:top_n or None],
        })

    elif query == "health":
        cycles = graph.find_cycles()
        hot = graph.find_hot_paths(5)
        return fmt_ok({
            "total_files": len(graph._graph),
            "total_edges": sum(len(v) for v in graph._graph.values()),
            "cycle_count": len(cycles),
            "has_cycles": len(cycles) > 0,
            "top_imported": hot,
            "health_score": max(0, 10 - len(cycles) * 2) if cycles else 10,
        })

    elif query in ("callers", "callees"):
        if not symbol:
            return fmt_err("'symbol' parameter required for callers/callees query")

        # 'symbol' ist entweder ein Dateipfad(-Fragment) oder ein Symbolname.
        target_path = _kg_resolve_symbol(graph, symbol)
        if target_path is None:
            return fmt_err(
                f"'{symbol}' ist weder ein indizierter Pfad noch eine Definition "
                f"in einer indizierten Datei. Mit query=summary siehst du die Dateien."
            )

        if target_path not in graph._graph:
            return fmt_err(f"File not indexed: {target_path}")

        # R33-A11: der Knowledge-Graph ist ein Import-Graph. "callers" sind
        # Dateien, die diese Datei importieren — keine Funktionsaufrufe. Ohne
        # diesen Hinweis las sich das Ergebnis wie ein Call-Graph.
        _note = (
            "Import-Graph, keine Aufrufanalyse: 'callers' = Dateien, die diese "
            "Datei importieren, 'callees' = von ihr importierte Dateien. "
            "Echte Aufrufer liefert code_callers path=<datei> symbol=<name>."
        )
        if query == "callers":
            # Files that import this file
            importers = []
            for node, imports in graph._graph.items():
                if target_path in imports:
                    importers.append(node)
            return fmt_ok({
                "file": target_path,
                "symbol": symbol if symbol not in target_path else None,
                "callers": importers[:top_n or None],
                "caller_count": len(importers),
                "granularity": "file",
                "edge_kind": "import",
                "note": _note,
            })
        else:  # callees
            imports = list(graph._graph.get(target_path, set()))
            return fmt_ok({
                "file": target_path,
                "symbol": symbol if symbol not in target_path else None,
                "callees": imports[:top_n or None],
                "callee_count": len(imports),
                "granularity": "file",
                "edge_kind": "import",
                "note": _note,
            })

    else:
        return fmt_err(f"Unknown query: {query}. Use: callers, callees, hot_paths, cycles, health, summary")


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
def _handle_code_index(args: dict, **kw: Any) -> str:
    return code_index_tool(
        path=args.get("path", "."),
        force_rescan=args.get("force_rescan", False),
        depth=args.get("depth", 5),
    )


def _handle_code_graph_query(args: dict, **kw: Any) -> str:
    return code_graph_query_tool(
        path=args.get("path", "."),
        query=args.get("query", "summary"),
        symbol=args.get("symbol", ""),
        top_n=args.get("top_n", 10),
    )
