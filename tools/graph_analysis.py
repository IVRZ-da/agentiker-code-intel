"""tools/graph_analysis.py — Graph analysis tools (hot paths, cycles, dependency graph).

Extracted from code_tools.py (L2809-3051) into its own module.
Uses ImportGraph directly — no lazy imports needed.
"""

from __future__ import annotations

from pathlib import Path

from .._fmt import fmt_err, fmt_json, fmt_ok, fmt_report
from .._import_graph import ImportGraph
from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)


def _directory_error(path: str) -> str:
    """Fehler fuer eine Op, die ein Verzeichnis braucht (R30-06).

    Vorher hiess es auch fuer eine existierende Datei "Directory not found" —
    das schickt den Agenten auf die Spur eines Tippfehlers.
    """
    try:
        exists = Path(path).expanduser().exists()
    except OSError:  # pragma: no cover — unlesbarer Pfad
        exists = False
    if exists:
        return fmt_err(
            f"{path} is a file, not a directory — this op scans a project tree. "
            "Pass the project root or the parent directory."
        )
    return fmt_err(f"Path not found: {path}")


# ═══════════════════════════════════════════════════════════════════════
# code_hot_paths
# ═══════════════════════════════════════════════════════════════════════

def code_hot_paths_tool(
    path: str,
    top_n: int = 10,
    depth: int = 5,
) -> str:
    """Find the most-imported files (hot paths) in a project.

    Uses ImportGraph to scan the project and rank files by
    transitive caller count.

    Args:
        path: Project root directory to scan.
        top_n: Number of top results (default: 10).
        depth: Scan depth for subdirectories (default: 5).

    Returns:
        JSON with ranked hot paths.

    """
    # R45-C-08: depth=0 liess den Scan still auf die Wurzel schrumpfen —
    # total_edges fiel auf einen Bruchteil, ohne Hinweis.
    if depth < 1:
        return fmt_err(
            f"depth must be >= 1 (got {depth}) — 0 scans only the root directory "
            "and silently drops almost every edge."
        )

    root = Path(path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return _directory_error(path)

    g = ImportGraph(str(root))
    g.scan(depth=depth)
    if not g.files:
        return fmt_err("No source files found")

    g.parse_all()
    hot = g.find_hot_paths(top_n=top_n)

    result = {
        "project": str(root),
        "total_files": len(g.files),
        "total_edges": sum(len(v) for v in g.graph.values()),
        "top_n": top_n,
        "hot_paths": hot,
    }
    # Persistenter AST-Call-Graph: Funktionen mit den meisten Aufrufern.
    try:
        from .._call_graph import call_hot_spots

        result["call_hot_spots"] = call_hot_spots(root, top_n=top_n)
    except Exception as exc:  # noqa: BLE001 — Import-Graph bleibt nutzbar
        logger.debug("code_hot_paths: call graph failed: %s", exc)
        result["call_hot_spots"] = []
        result["call_hot_spots_note"] = f"call graph unavailable: {exc}"
    return fmt_report(result, title="🔥 Hot Paths")


CODE_HOT_PATHS_SCHEMA = {
    "name": "code_hot_paths",
    "description": "Find the most-imported files (hot paths) in a project. "
                   "Uses ImportGraph to rank files by transitive caller count.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project root directory"},
            "top_n": {"type": "integer", "description": "Number of top results (default: 10)"},
            "depth": {"type": "integer", "description": "Scan depth (default: 5)"},
        },
        "required": ["path"],
    },
}


def _handle_code_hot_paths(args, **kw):
    return code_hot_paths_tool(
        path=args.get("path", ""),
        top_n=args.get("top_n", 10),
        depth=args.get("depth", 5),
    )


# ═══════════════════════════════════════════════════════════════════════
# code_cycle_detector
# ═══════════════════════════════════════════════════════════════════════

def code_cycle_detector_tool(
    path: str,
    max_cycles: int = 20,
    depth: int = 5,
) -> str:
    """Find circular import chains in a project using ImportGraph.

    Uses Tarjan's strongly-connected-components algorithm on the
    project's import graph to detect cycles. A cycle of length >1
    means file A imports B and B imports A (directly or transitively).

    Args:
        path: Project root directory to scan.
        max_cycles: Max cycles to report (default: 20, 0 = unlimited).
        depth: Scan depth for subdirectories (default: 5).

    Returns:
        JSON with list of cycles, each showing the files in the cycle.

    """

    root = Path(path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return _directory_error(path)

    g = ImportGraph(str(root))
    g.scan(depth=depth)
    if not g.files:
        return fmt_err("No source files found")

    g.parse_all()
    cycles = g.find_cycles()

    # Filter: cycles of length > 1 (trivial self-imports are not interesting)
    real_cycles = [c for c in cycles if len(c) > 1]

    if max_cycles and max_cycles > 0:
        real_cycles = real_cycles[:max_cycles]

    # Build detailed output: for each cycle, trace the import edges
    detailed = []
    for cycle in real_cycles:
        edges = []
        n = len(cycle)
        for i in range(n):
            a = cycle[i]
            b = cycle[(i + 1) % n]
            callees = g.graph.get(a, set())
            if b in callees:
                edges.append(f"{a} \u2192 {b}")
        detailed.append({
            "cycle": cycle,
            "length": n,
            "edges": edges,
        })

    result = {
        "project": str(root),
        "total_files": len(g.files),
        "total_edges": sum(len(v) for v in g.graph.values()),
        "cycles_found": len(real_cycles),
        "cycles": detailed,
    }
    return fmt_report(result, title="🔄 Cycles")


CODE_CYCLE_DETECTOR_SCHEMA = {
    "name": "code_cycle_detector",
    "description": "Find circular import chains in a project. "
                   "Uses ImportGraph with Tarjan's SCC algorithm.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project root directory"},
            "max_cycles": {"type": "integer", "description": "Max cycles to report (default: 20, 0 = unlimited)"},
            "depth": {"type": "integer", "description": "Scan depth (default: 5)"},
        },
        "required": ["path"],
    },
}


def _handle_code_cycle_detector(args, **kw):
    return code_cycle_detector_tool(
        path=args.get("path", ""),
        max_cycles=args.get("max_cycles", 20),
        depth=args.get("depth", 5),
    )


# ═══════════════════════════════════════════════════════════════════════
# code_dependency_graph
# ═══════════════════════════════════════════════════════════════════════

def code_dependency_graph_tool(
    path: str,
    format: str = "mermaid",
    direction: str = "LR",
    module_level: bool = False,
    depth: int = 5,
) -> str:
    """Generate a visual dependency graph for a project using ImportGraph.

    Supports Mermaid flowchart format and ASCII tree view.

    Args:
        path: Project root directory to scan.
        format: Output format — "mermaid" (default) or "tree".
        direction: Mermaid graph direction — "LR" (left-right, default) or "TD" (top-down).
        module_level: When True, show module-level paths instead of full file paths.
        depth: Scan depth for subdirectories (default: 5).

    Returns:
        Mermaid code block or ASCII tree string.

    """

    root = Path(path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return _directory_error(path)

    g = ImportGraph(str(root))
    g.scan(depth=depth)
    if not g.files:
        return fmt_err("No source files found")

    g.parse_all()

    fmt = format.lower()
    # R39-P2-21: `direction` kommt aus einer Enum-Union, die auch die Werte der
    # call_hierarchy-Ops enthaelt ("incoming"/"outgoing"). Mermaid kennt nur
    # TB/TD/BT/RL/LR — alles andere erzeugte "graph incoming", ein ungueltiges
    # Diagramm mit status ok.
    _valid_directions = {"TB", "TD", "BT", "RL", "LR"}
    _dir_key = str(direction).strip().upper()
    if _dir_key not in _valid_directions:
        return fmt_err(
            f"Unknown direction {direction!r} — valid for a Mermaid graph: "
            "TB, TD, BT, RL, LR. ('incoming'/'outgoing' belong to call_hierarchy.)"
        )
    direction = _dir_key
    if fmt == "mermaid":
        return g.to_mermaid(direction=direction, module_level=module_level)
    elif fmt == "tree":
        return g.to_tree()
    elif fmt == "json":
        # Der Dispatcher reicht format=json im Agenten-Modus durch. Vorher
        # antwortete die Op mit "Unknown format: json" (Runde-6-Befund
        # 833cef71) — ein Mermaid-Bild ist für einen Agenten unbrauchbar.
        all_edges = [
            {"from": src, "to": dst}
            for src, targets in sorted(g.graph.items())
            for dst in sorted(targets)
        ]
        # R33-C11: bei grossen Graphen kappte der Dispatcher die Antwort
        # (cap_output) und ersetzte sie durch ein truncated-Stub ohne Zahlen.
        # Hier wird selbst begrenzt — mit Kantenzahl und Grund.
        max_edges = 500
        edges = all_edges[:max_edges]
        payload = {
            "path": str(root),
            "direction": direction,
            "module_level": module_level,
            "files": len(g.files),
            "edge_count": len(all_edges),
            "edges": edges,
            "mermaid": g.to_mermaid(direction=direction, module_level=module_level),
        }
        if len(all_edges) > max_edges:
            payload["truncated"] = {
                "dropped": len(all_edges) - max_edges,
                "of": len(all_edges),
                "hint": (
                    f"Nur {max_edges} von {len(all_edges)} Kanten ausgeliefert. "
                    f"Mit path=<unterordner> oder depth=<n> eingrenzen."
                ),
            }
        return fmt_json(payload)
    elif fmt in ("panel", "rich", "text", "human", "pretty"):
        # format=panel explizit angefordert: die Op besitzt den Parameter,
        # also muss sie ihn auch bedienen (sonst "Unknown format: panel").
        summary = {
            "path": str(root),
            "files": len(g.files),
            "edges": sum(len(t) for t in g.graph.values()),
        }
        return fmt_ok(summary, title="🔗 Dependency Graph")
    else:
        return fmt_err(
            f"Unknown format: {format}. Use 'mermaid', 'tree', 'json' or 'panel'."
        )


CODE_DEPENDENCY_GRAPH_SCHEMA = {
    "name": "code_dependency_graph",
    "description": "Generate a visual dependency graph for a project. "
                   "Supports Mermaid flowchart and ASCII tree view.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project root directory"},
            "format": {"type": "string", "description": "Output format: 'mermaid' (default), 'tree', or 'json' (parseable for agents)", "enum": ["mermaid", "tree", "json"]},
            "direction": {"type": "string", "description": "Mermaid graph direction: 'LR' (left-right) or 'TD' (top-down)", "enum": ["LR", "TD"]},
            "module_level": {"type": "boolean", "description": "Show module-level paths instead of full file paths (default: false)"},
            "depth": {"type": "integer", "description": "Scan depth (default: 5)"},
        },
        "required": ["path"],
    },
}


def _handle_code_dependency_graph(args, **kw):
    return code_dependency_graph_tool(
        path=args.get("path", ""),
        format=args.get("format", "mermaid"),
        direction=args.get("direction", "LR"),
        module_level=args.get("module_level", False),
        depth=args.get("depth", 5),
    )


__all__ = [
    "code_hot_paths_tool",
    "code_cycle_detector_tool",
    "code_dependency_graph_tool",
    "CODE_HOT_PATHS_SCHEMA",
    "CODE_CYCLE_DETECTOR_SCHEMA",
    "CODE_DEPENDENCY_GRAPH_SCHEMA",
    "_handle_code_hot_paths",
    "_handle_code_cycle_detector",
    "_handle_code_dependency_graph",
]
