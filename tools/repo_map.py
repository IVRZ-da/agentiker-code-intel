"""tools/repo_map.py — Token-budgeted Repo-Map (Aider-Prinzip).

Baut aus dem Projekt einen kompakten Text-Abriss:
- Knoten = Dateien; Kanten = calls/implements (aus dem Call-Graph) + Imports
  (Import-Graph-Cache) -> gewichtetes PageRank, optional personalisiert per focus.
- Top-Dateien werden mit ihren Symbolen gerendert; bei knappem Budget werden
  Methoden-/Scopelisten elidiert (nur Top-Level-Symbole) und schliesslich weitere
  Dateien weggelassen.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .._fmt import fmt_err, fmt_ok
from .._logging import setup_logger as _setup_logger
from .._paths import iter_source_files
from .base import _EXT_TO_LANG

logger = _setup_logger(__name__)

_DEFAULT_MAX_TOKENS = 2000
_MAX_TOKENS_LIMIT = 20000
_MAX_FILES = 4000
_CHARS_PER_TOKEN = 4
_MAX_SYMBOLS_FULL = 25   # Zeilen pro Datei im Voll-Modus
_MAX_SYMBOLS_ELIDE = 10  # Top-Level-Symbole pro Datei im Elide-Modus
_SKIP_DEF_KINDS = frozenset({
    "variable", "constant", "field", "property", "directive", "module",
    "import", "namespace",
})
_TOP_LEVEL_KINDS = frozenset({
    "class", "function", "interface", "struct", "trait", "enum", "type",
    "component", "hook",
})
_NESTED_KINDS = frozenset({"method", "function", "property", "field"})


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN)


def _iter_project_files(root: Path, include_tests: bool) -> list[str]:
    from .._call_graph import is_test_path

    found = iter_source_files(
        root, predicate=lambda p: p.suffix.lower() in _EXT_TO_LANG
    )
    out: list[str] = []
    for f in found[:_MAX_FILES]:
        try:
            rel = f.relative_to(root).as_posix()
        except ValueError:
            continue
        if not include_tests and is_test_path(rel):
            continue
        out.append(rel)
    return out


def _load_call_graph_rows(root: Path, files: list[str]) -> tuple[dict, dict, bool]:
    """defs/calls aus dem persistenten Call-Graph (bauen, falls noetig)."""
    from .._call_graph import call_graph_db_path, ensure_call_graph

    if not files:
        return {}, {}, False
    stats = ensure_call_graph(root)
    con = sqlite3.connect(call_graph_db_path(root))
    try:
        file_set = set(files)
        defs: dict[str, list[dict[str, Any]]] = {}
        for file, name, kind, line, end_line in con.execute(
            "SELECT file, name, kind, line, end_line FROM defs ORDER BY file, line"
        ):
            if file in file_set and kind not in _SKIP_DEF_KINDS:
                defs.setdefault(file, []).append({
                    "name": name, "kind": kind, "line": int(line or 0),
                    "end_line": int(end_line or 0),
                })
        calls: dict[tuple[str, str, str], int] = {}
        for file, dst_name, kind in con.execute(
            "SELECT file, dst_name, kind FROM calls WHERE kind IN ('calls','implements')"
        ):
            if file in file_set:
                calls.setdefault((file, dst_name, kind), 0)
                calls[(file, dst_name, kind)] += 1
    finally:
        con.close()
    return defs, calls, bool(stats.get("truncated")) or bool(stats.get("unparsed"))


def _import_edges(root: Path, files: list[str]) -> dict[tuple[str, str], float]:
    """Datei-Import-Kanten aus dem Import-Graph-Cache (Fehler -> keine Kanten)."""
    edges: dict[tuple[str, str], float] = {}
    try:
        from .._import_graph import ImportGraph
        from .knowledge_graph import _default_cache_path

        graph = ImportGraph.for_project(str(root), _default_cache_path(str(root)), 5)
        file_set = set(files)

        def _rel(p: Any) -> str:
            try:
                return Path(str(p)).resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                return ""

        for src, targets in graph.graph.items():
            a = _rel(src)
            if a not in file_set:
                continue
            for t in targets:
                b = _rel(t)
                if b and b in file_set and b != a:
                    key = (a, b) if a <= b else (b, a)
                    edges[key] = edges.get(key, 0.0) + 1.0
    except Exception as exc:  # noqa: BLE001 — Import-Graph ist Bonus
        logger.debug("repo_map: import graph failed: %s", exc)
    return edges


def _build_edges(
    files: list[str],
    defs: dict[str, list[dict[str, Any]]],
    calls: dict[tuple[str, str, str], int],
    import_edges: dict[tuple[str, str], float],
) -> dict[str, dict[str, float]]:
    """Ungerichtete, gewichtete Datei-Kanten (calls/implements 2x, imports 1x)."""
    name_to_files: dict[str, list[str]] = {}
    for file, rows in defs.items():
        for row in rows:
            name_to_files.setdefault(row["name"], [])
            if file not in name_to_files[row["name"]]:
                name_to_files[row["name"]].append(file)
    weights: dict[tuple[str, str], float] = {}
    for (file, dst_name, kind), cnt in calls.items():
        targets = [t for t in name_to_files.get(dst_name, []) if t != file]
        # Bei Mehrdeutigkeit nur Dateien, deren Symbol dieselbe Datei ist: alle
        # Def-Owner bekommen Gewicht (namensbasierte Approximation).
        for target in targets[:5]:
            key = (file, target) if file <= target else (target, file)
            weights[key] = weights.get(key, 0.0) + (2.0 if kind == "calls" else 2.0) * min(cnt, 3)
    for (a, b), w in import_edges.items():
        key = (a, b) if a <= b else (b, a)
        weights[key] = weights.get(key, 0.0) + w
    adjacency: dict[str, dict[str, float]] = {f: {} for f in files}
    for (a, b), w in weights.items():
        if a in adjacency and b in adjacency:
            adjacency[a][b] = adjacency[a].get(b, 0.0) + w
            adjacency[b][a] = adjacency[b].get(a, 0.0) + w
    return adjacency


def _focus_vector(
    files: list[str],
    focus: str,
    defs: dict[str, list[dict[str, Any]]],
) -> dict[str, float] | None:
    terms = [t.lower() for t in re.split(r"[,;\s]+", focus or "") if t.strip()]
    if not terms:
        return None
    weights: dict[str, float] = {}
    for file in files:
        fl = file.lower()
        score = 0.0
        for term in terms:
            if term in fl:
                score += 2.0
        for row in defs.get(file, []):
            nm = str(row["name"]).lower()
            if any(term in nm for term in terms):
                score += 1.5
                break
        weights[file] = score + 0.01  # Basis, damit Graph nachziehen kann
    return weights


def _pagerank(
    files: list[str],
    adjacency: dict[str, dict[str, float]],
    personal: dict[str, float] | None = None,
    *,
    damping: float = 0.85,
    iterations: int = 20,
) -> dict[str, float]:
    n = len(files)
    if n == 0:
        return {}
    idx = {f: i for i, f in enumerate(files)}
    out_weight = [0.0] * n
    for i, f in enumerate(files):
        for nb, w in adjacency.get(f, {}).items():
            if nb in idx and w > 0:
                out_weight[i] += w
    if personal:
        total = sum(max(1e-9, personal.get(f, 0.0)) for f in files)
        pvec = [max(1e-9, personal.get(f, 0.0)) / total for f in files]
    else:
        pvec = [1.0 / n] * n
    rank = [1.0 / n] * n
    for _ in range(iterations):
        new = [(1.0 - damping) * pvec[i] for i in range(n)]
        dangling = 0.0
        for i, f in enumerate(files):
            if out_weight[i] <= 0.0:
                dangling += rank[i]
                continue
            share = damping * rank[i] / out_weight[i]
            for nb, w in adjacency.get(f, {}).items():
                j = idx.get(nb)
                if j is not None:
                    new[j] += share * w
        if dangling > 0.0:
            for i in range(n):
                new[i] += damping * dangling * pvec[i]
        rank = new
    return {f: rank[idx[f]] for f in files}


def _split_defs(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    """Top-Level-Symbole vs. (Index des Eltern-Symbols -> verschachtelte Defs)."""
    ordered = sorted(rows, key=lambda r: (r["line"], -(r["end_line"] - r["line"])))
    top: list[dict[str, Any]] = []
    containers: list[tuple[int, int, int]] = []  # (pos in top, line, end_line)
    nested: dict[int, list[dict[str, Any]]] = {}
    for row in ordered:
        line = row["line"]
        owner = None
        for pos, start, end in containers:
            if start < line <= end:
                owner = pos
                break
        if owner is None:
            pos = len(top)
            top.append(row)
            if row["kind"] in _TOP_LEVEL_KINDS or row["kind"] == "class":
                containers.append((pos, line, max(line, row["end_line"])))
        else:
            nested.setdefault(owner, []).append(row)
    return top, nested


def _render_file(
    rel: str,
    rows: list[dict[str, Any]],
    line_texts: dict[int, str],
    *,
    elided: bool,
) -> str:
    """Eine Datei als Textblock; elided = nur Top-Level-Symbole."""
    if not rows:
        return f"{rel}\n"
    top, nested = _split_defs(rows)
    out = [f"{rel}:"]

    def _text(row: dict[str, Any]) -> str:
        return (line_texts.get(row["line"], row["name"]) or row["name"]).strip()[:100]

    if elided:
        shown = top[:_MAX_SYMBOLS_ELIDE]
        for row in shown:
            out.append(f"  {_text(row)}")
        if len(top) > len(shown):
            out.append(f"  ... (+{len(top) - len(shown)} more top-level symbols)")
        hidden_nested = sum(len(v) for v in nested.values())
        if hidden_nested:
            out.append(f"  ... (+{hidden_nested} methods elided)")
        return "\n".join(out)

    budget_lines = _MAX_SYMBOLS_FULL
    emitted = 0
    for pos, row in enumerate(top):
        if emitted >= budget_lines:
            out.append(f"  ... (+{len(top) - pos} more symbols)")
            break
        out.append(f"  {_text(row)}")
        emitted += 1
        for child in nested.get(pos, []):
            if emitted >= budget_lines:
                break
            out.append(f"    {_text(child)}")
            emitted += 1
    return "\n".join(out)


def _read_line_texts(path: Path) -> dict[int, str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return {i: line for i, line in enumerate(text.splitlines(), 1)}


def build_repo_map(
    root: Path,
    *,
    focus: str = "",
    max_tokens: int = _DEFAULT_MAX_TOKENS,
    include_tests: bool = False,
    max_output_bytes: int = 0,
) -> dict[str, Any]:
    """Repo-Map bauen: PageRank -> Budget-Rendering mit Scope-Elision.

    ``max_output_bytes`` (R54-10): das Gesamt-JSON (Map + Zaehler + Metadaten)
    muss in das Ausgabelimit passen. Sonst kuerzte ``cap_output`` nachtraeglich
    den ``map``-String auf 80 Zeichen, waehrend Zaehler/estimated_tokens die
    Vollwerte nannten. Bei Ueberschreitung wird das Render-Budget schrittweise
    gesenkt und neu gerendert.
    """
    files = _iter_project_files(root, include_tests)
    if not files:
        raise ValueError(
            "No source files found — check the path or supported extensions "
            "(.py/.ts/.tsx/.js/.go/.rs/.java)"
        )
    defs, calls, cg_truncated = _load_call_graph_rows(root, files)
    import_edges = _import_edges(root, files)
    adjacency = _build_edges(files, defs, calls, import_edges)
    personal = _focus_vector(files, focus, defs)
    rank = _pagerank(files, adjacency, personal)
    if personal:
        # focus-Bonus: personalisierter PageRank waehlt aus, der Bonus macht
        # Treffer auch gegen stark vernetzte Hub-Dateien sichtbar oben.
        rank = {
            f: r * (1.0 + min(20.0, personal.get(f, 0.0)))
            for f, r in rank.items()
        }
    ordered = sorted(files, key=lambda f: (-rank.get(f, 0.0), f))

    def _render(budget: int) -> dict[str, Any]:
        elide_after = max(1, int(budget * 0.6))
        lines: list[str] = []
        used = 0
        included: list[str] = []
        elided_count = 0
        top_files: list[dict[str, Any]] = []

        for rel in ordered:
            rows = defs.get(rel, [])
            line_texts = _read_line_texts(root / rel)
            full_text = _render_file(rel, rows, line_texts, elided=False)
            arc_text = _render_file(rel, rows, line_texts, elided=True)
            full_cost = _estimate_tokens(full_text)
            arc_cost = _estimate_tokens(arc_text)

            if used < elide_after:
                choices = [
                    (full_text, full_cost, False),
                    (arc_text, arc_cost, True),
                ]
            else:
                choices = [(arc_text, arc_cost, True)]

            chosen: tuple[str, int, bool] | None = None
            for text, cost, was_elided in choices:
                if used + cost <= budget:
                    chosen = (text, cost, was_elided)
                    break
            if chosen is None:
                # Datei passt nicht mehr ins Budget -> weiter versuchen (kleinere
                # Dateien koennen noch passen); Gesamtzahl fehlender siehe unten.
                if used >= budget - 5:
                    break
                continue
            text, cost, was_elided = chosen
            lines.append(text)
            used += cost
            included.append(rel)
            if was_elided:
                elided_count += 1
            if len(top_files) < 10:
                top_files.append({
                    "file": rel,
                    "score": round(rank.get(rel, 0.0), 6),
                    "symbols": len(rows),
                })
            if used >= budget:
                break

        dropped = len(ordered) - len(included)
        if dropped > 0:
            lines.append(
                f"... {dropped} more files omitted "
                f"(budget {budget} tokens) — raise max_tokens or set focus=<path|symbol>"
            )
        map_text = "\n".join(lines)
        return {
            "project": str(root),
            "map": map_text,
            "total_files": len(files),
            "included_files": len(included),
            "elided_files": elided_count,
            "dropped_files": dropped,
            "estimated_tokens": used,
            "budget_tokens": budget,
            # R55-04: focus stand roh im Payload; 9000 Zeichen Focus rissen das
            # 8-KB-Limit allein und cap_output schnitt die map mit.
            "focus": (
                None if not focus else (focus if len(focus) <= 200 else focus[:197] + "...")
            ),
            "personalized": bool(focus.strip()),
            "include_tests": bool(include_tests),
            "ranking": "pagerank(files, calls/implements x2 + imports x1, damping 0.85)",
            "call_graph_truncated": cg_truncated,
            "top_files": top_files,
        }

    budget = max(50, int(max_tokens))
    payload = _render(budget)
    if max_output_bytes and max_output_bytes > 0:
        for _ in range(64):
            # fmt_ok wrappt mit {"status": "ok"} — konservativ mitzaehlen.
            size = len(
                json.dumps({"status": "ok", **payload}, ensure_ascii=False).encode("utf-8")
            )
            if size <= max_output_bytes or budget <= 50:
                break
            # R55-04: frueher sank budget nur um over/4; solange budget ueber
            # estimated_tokens lag, blieb das Rendering konstant (16 Schritte
            # -> budget 15552, JSON 8982 B > 7872) und cap_output schnitt die
            # map auf 81 Zeichen. Jetzt unter den tatsaechlich genutzten Wert
            # zwingen, damit _render mindestens eine Zeile fallen laesst.
            used = payload.get("estimated_tokens")
            over = size - max_output_bytes
            step_budget = budget - max(50, (over + 3) // 4)
            if (
                isinstance(used, int)
                and not isinstance(used, bool)
                and used < step_budget
            ):
                step_budget = max(50, used - 1)
            new_budget = max(50, min(step_budget, budget - 1))
            if new_budget >= budget:
                break
            budget = new_budget
            payload = _render(budget)
    return payload


# ── Tool / Schema ────────────────────────────────────────────────────────

CODE_REPO_MAP_SCHEMA = {
    "name": "code_repo_map",
    "description": (
        "Token-budgeted repository map (Aider principle): PageRank over file/"
        "symbol edges (calls, implements, imports), optionally personalized via "
        "focus, renders top-ranked files with their symbols and elides scopes to "
        "fit max_tokens. Use at session start for orientation."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Project root directory.",
            },
            "focus": {
                "type": "string",
                "description": (
                    "Optional path/dir/symbol focus (comma or space separated) to "
                    "personalize the PageRank."
                ),
            },
            "max_tokens": {
                "type": "integer",
                "description": (
                    "Token budget for the map text (default 2000; the whole "
                    "tool response is capped at ~8 KB, so larger values are "
                    "limited when rendering)."
                ),
            },
            "include_tests": {
                "type": "boolean",
                "description": "Include test files in the map (default false).",
            },
        },
        "required": ["path"],
    },
}


def code_repo_map_tool(
    path: str,
    focus: str = "",
    max_tokens: int = _DEFAULT_MAX_TOKENS,
    include_tests: bool = False,
) -> str:
    """Build a token-budgeted repo map for ``path`` (op=repo_map)."""
    try:
        budget = int(max_tokens)
    except (TypeError, ValueError):
        return fmt_err(f"max_tokens must be an integer, got {max_tokens!r}")
    if budget < 1:
        return fmt_err("max_tokens must be >= 1")
    budget = min(budget, _MAX_TOKENS_LIMIT)
    raw = Path(str(path)).expanduser()
    if not raw.exists():
        return fmt_err(f"Path not found: {path}")
    root = raw.resolve()
    if not root.is_dir():
        return fmt_err(
            f"Not a directory: {path}. repo_map builds a project overview; "
            "for a single file use code_search op=overview."
        )
    try:
        from .._limits import MAX_OUTPUT_BYTES
        from .op_meta import caps_for

        _caps = caps_for("repo_map") or {}
        _cap_tokens = _caps.get("max_tokens")
        _output_limit = MAX_OUTPUT_BYTES
        if isinstance(_cap_tokens, int) and _cap_tokens > 0:
            _output_limit = min(_output_limit, _cap_tokens * 4)
        payload = build_repo_map(
            root, focus=str(focus or ""), max_tokens=budget,
            include_tests=bool(include_tests),
            max_output_bytes=max(512, _output_limit - 128),
        )
    except ValueError as exc:
        return fmt_err(str(exc))
    except Exception as exc:  # noqa: BLE001 — Indexfehler ehrlich melden
        return fmt_err(f"repo map failed: {exc}")
    return fmt_ok(payload)


def _handle_code_repo_map(args: dict[str, Any], **kw: Any) -> str:
    args = args or {}
    mt = args.get("max_tokens")
    return code_repo_map_tool(
        path=str(args.get("path") or ""),
        focus=str(args.get("focus") or ""),
        max_tokens=int(mt) if mt is not None else _DEFAULT_MAX_TOKENS,
        include_tests=bool(args.get("include_tests") or False),
    )
