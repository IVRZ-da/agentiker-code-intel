"""_call_graph.py — persistenter Call-Graph (calls/implements) in SQLite.

Kanten entstehen aus dem tree-sitter-AST (Aufruf-Ausdruecke, Klassen-Header)
und werden inkrementell per SHA-256 je Datei aktualisiert. Ablage:
``<project>/.code_intel/callgraph.db``. Kein Server, keine neue Abhaengigkeit.

Oeffentliche API:
    ensure_call_graph(root, force=False) -> dict
    callers_of(root, symbol, depth=3) -> dict
    analyze_symbol_impact(target_file, symbol, depth=3) -> dict
    call_hot_spots(root, top_n=10) -> list
    is_test_path(rel_path) -> bool
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from ._logging import setup_logger as _setup_logger

logger = _setup_logger(__name__)

_SCHEMA_VERSION = "1"
#: Algorithmus-Marker in der ``meta``-Tabelle. Fehlt er oder ist er anders,
#: werden Dateien neu geparst — heilt Alt-Caches, die ohne tree-sitter-Deps als
#: 0 defs/0 calls abgelegt wurden (R54-03, analog Import-Graph).
_CALL_GRAPH_PARSER_VERSION = "1"
_MAX_FILES = 4000
_MAX_FILE_BYTES = 1_000_000
_TIME_BUDGET_S = 5.0

_CALL_NODE_TYPES: dict[str, set[str]] = {
    "python": {"call"},
    "typescript": {"call_expression", "new_expression"},
    "tsx": {"call_expression", "new_expression"},
    "javascript": {"call_expression", "new_expression"},
    "jsx": {"call_expression", "new_expression"},
    "go": {"call_expression"},
    "rust": {"call_expression"},
    "java": {"method_invocation", "object_creation_expression"},
}
# Kontrollfluss-/Sprachwoerter und sehr haeufige Builtins: kein Call-Graph-Rauschen.
_CALL_SKIP = frozenset({
    "if", "for", "while", "switch", "catch", "else", "do", "try", "with",
    "return", "new", "sizeof", "typeof", "await", "yield", "delete", "void",
    "assert", "raise", "throw", "super", "this", "self", "null", "none",
    "true", "false", "print", "len", "range", "str", "int", "float", "bool",
    "list", "dict", "set", "tuple", "isinstance", "getattr", "setattr",
    "hasattr", "enumerate", "zip", "sorted", "min", "max", "sum", "any", "all",
    "type", "open", "require", "import", "console", "log",
})

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PY_CLASS_RE = re.compile(r"^\s*class\s+([A-Za-z_]\w*)\s*\(([^)]*)\)", re.M)
_JS_JAVA_CLASS_RE = re.compile(
    r"^\s*(?:export\s+|default\s+|public\s+|private\s+|protected\s+)*"
    r"(?:abstract\s+|final\s+)*(?:class|interface)\s+([A-Za-z_]\w*)([^{]*)\{",
    re.M,
)
_HERITAGE_KW_RE = re.compile(
    r"\b(extends|implements)\b(.*?)(?=\b(?:extends|implements)\b|$)"
)
_RUST_IMPL_RE = re.compile(
    r"^\s*impl(?:<[^>]*>)?\s+([A-Za-z_]\w*)\s+for\s+([A-Za-z_]\w*)", re.M
)
_GENERIC_RE = re.compile(r"<[^>]*>")
_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|spec)(?:/|$)"
    r"|(?:^|/)test_[^/]+$"
    r"|_test\.(?:py|go|rs)$"
    r"|\.(?:test|spec)\.[jt]sx?$"
)
_NON_CALLABLE_KINDS = frozenset({
    "variable", "constant", "field", "directive", "module", "property", "import",
})


# ── Pfad / DB ────────────────────────────────────────────────────────────


def _project_root_for(target: str | Path) -> Path:
    """Projektwurzel: .git > Projektmarker > Verzeichnis des Ziels."""
    raw = Path(str(target)).expanduser().resolve()
    p = raw.parent if raw.is_file() or not raw.exists() else raw
    marker: Path | None = None
    for cand in (p, *p.parents):
        if (cand / ".git").exists():
            return cand
        if marker is None and any(
            (cand / name).exists()
            for name in ("pyproject.toml", "package.json", "go.mod",
                         "Cargo.toml", "setup.py")
        ):
            marker = cand
    return marker or p


def call_graph_db_path(root: str | Path) -> str:
    """DB-Pfad je Projekt: plugin-data/callgraph/callgraph_<hash12>.db (env-Override)."""
    from ._paths import plugin_data_dir

    root_path = Path(str(root)).expanduser().resolve()
    env_dir = os.environ.get("CODE_INTEL_CALLGRAPH_DIR", "").strip()
    base = Path(env_dir).expanduser() if env_dir else plugin_data_dir("callgraph")
    base.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(str(root_path).encode("utf-8", "replace")).hexdigest()[:12]
    return str(base / f"callgraph_{digest}.db")


def _db_path(root: Path) -> Path:
    return Path(call_graph_db_path(root))


def _connect(root: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(_db_path(root)), timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS files(
            path TEXT PRIMARY KEY, sha256 TEXT, mtime_ns INTEGER, size INTEGER);
        CREATE TABLE IF NOT EXISTS defs(
            id INTEGER PRIMARY KEY, file TEXT, name TEXT, qualname TEXT,
            kind TEXT, line INTEGER, end_line INTEGER);
        CREATE TABLE IF NOT EXISTS calls(
            id INTEGER PRIMARY KEY, file TEXT, src_name TEXT, dst_name TEXT,
            kind TEXT, line INTEGER);
        CREATE INDEX IF NOT EXISTS idx_cg_calls_file ON calls(file);
        CREATE INDEX IF NOT EXISTS idx_cg_calls_dst ON calls(dst_name);
        CREATE INDEX IF NOT EXISTS idx_cg_defs_file ON defs(file);
        CREATE INDEX IF NOT EXISTS idx_cg_defs_name ON defs(name);
        """
    )
    row = con.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    if row is None:
        con.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (_SCHEMA_VERSION,),
        )
        con.commit()
    elif row[0] != _SCHEMA_VERSION:
        con.executescript(
            """
            DROP TABLE IF EXISTS files;
            DROP TABLE IF EXISTS defs;
            DROP TABLE IF EXISTS calls;
            DELETE FROM meta WHERE key = 'schema_version';
            """
        )
        con.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
            (_SCHEMA_VERSION,),
        )
        con.commit()
    return con


# ── Extraktion (AST) ─────────────────────────────────────────────────────


def _enclosing_symbol(
    ranges: list[tuple[int, int, str]], line: int
) -> str:
    """Kleinster Symbolbereich, der ``line`` enthaelt."""
    best: tuple[int, str] | None = None
    for start, end, name in ranges:
        if start <= line <= end:
            span = end - start
            if best is None or span < best[0]:
                best = (span, name)
    return best[1] if best else ""


def _call_name(node: Any) -> str:
    """Letzter Identifier des Aufrufziels (funktion, methode, pfad.seg)."""
    fn = node.child_by_field_name("function")
    if fn is None:
        fn = node.child_by_field_name("name")
    if fn is None:
        fn = node.child_by_field_name("type") or node.child_by_field_name("constructor")
    source_node = fn if fn is not None else node
    try:
        text = source_node.text.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — kaputter Node -> kein Name
        return ""
    text = _GENERIC_RE.sub("", text)[:200]
    ids = [t for t in _IDENT_RE.findall(text) if t not in _CALL_SKIP]
    return ids[-1] if ids else ""


def _extract_implements(
    text: str, lang: str
) -> dict[tuple[str, str], int]:
    """(class, base) -> Zeile aus Klassen-Headern / Rust-impl."""
    edges: dict[tuple[str, str], int] = {}
    if lang == "python":
        for match in _PY_CLASS_RE.finditer(text):
            cls, args = match.group(1), match.group(2)
            line = text.count("\n", 0, match.start()) + 1
            for raw in args.split(","):
                raw = raw.split("=")[0].strip()
                ids = _IDENT_RE.findall(_GENERIC_RE.sub("", raw))
                if not ids:
                    continue
                base = ids[-1]
                if base == cls or base in ("object", "ABC"):
                    continue
                edges.setdefault((cls, base), line)
    elif lang in ("typescript", "tsx", "javascript", "jsx", "java"):
        for match in _JS_JAVA_CLASS_RE.finditer(text):
            cls, rest = match.group(1), match.group(2) or ""
            line = text.count("\n", 0, match.start()) + 1
            for _kw, clause in _HERITAGE_KW_RE.findall(rest):
                clause = _GENERIC_RE.sub("", clause)
                for raw in clause.split(","):
                    raw = raw.strip().split()[0] if raw.strip() else ""
                    ids = _IDENT_RE.findall(raw)
                    if not ids:
                        continue
                    base = ids[0]
                    if base and base != cls:
                        edges.setdefault((cls, base), line)
    elif lang == "rust":
        for match in _RUST_IMPL_RE.finditer(text):
            trait, typ = match.group(1), match.group(2)
            line = text.count("\n", 0, match.start()) + 1
            edges.setdefault((typ, trait), line)
    return edges


class CallGraphParseUnavailable(RuntimeError):
    """Parser-Stack (tree-sitter/Grammatik/Query) fehlt oder parst nicht.

    R54-03: extract_file_call_graph lieferte in diesem Fall still ``([], [])``;
    ensure_call_graph schrieb den SHA-256 der Datei und 0 defs/0 calls fest —
    der Cache war danach dauerhaft vergiftet (aendert sich die Datei nicht,
    bleibt changed=0). Jetzt wird die Datei nicht persistiert und beim
    naechsten Lauf erneut versucht.
    """


def extract_file_call_graph(
    source: bytes, rel_path: str, lang: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Defs + calls/implements-Kanten einer Datei (AST, keine LSP-Aufloesung)."""
    from .tools.base import _setup_query
    from .tools.symbols import extract_symbols

    # R55-06: CR-only-Quellen auf LF normalisieren (laengengleich).
    from ._offsets import normalise_parser_source

    source = normalise_parser_source(source)
    text = source.decode("utf-8", errors="replace")
    setup = _setup_query(lang)
    if setup is None:
        raise CallGraphParseUnavailable(
            f"tree-sitter parser/query unavailable for language '{lang}' — "
            "code-intel dependencies missing in this Python runtime"
        )
    parser, _lang_obj, _query = setup
    try:
        symbols = extract_symbols(source, lang, include_body=False)
    except Exception as exc:  # noqa: BLE001
        raise CallGraphParseUnavailable(
            f"symbol extraction failed for {rel_path}: {exc}"
        ) from exc

    defs: list[dict[str, Any]] = []
    ranges: list[tuple[int, int, str]] = []
    for sym in symbols:
        try:
            line = int(sym.get("line") or 0)
            end = int(sym.get("end_line") or line)
        except (TypeError, ValueError):
            continue
        name = str(sym.get("name") or "")
        if line <= 0 or not name:
            continue
        kind = str(sym.get("kind") or "symbol")
        defs.append({
            "name": name, "kind": kind, "line": line,
            "end_line": max(line, end),
        })
        if kind not in _NON_CALLABLE_KINDS:
            ranges.append((line, max(line, end), name))
    ranges.sort(key=lambda r: (r[0], -(r[1] - r[0])))

    edges: dict[tuple[str, str, str], tuple[int, str]] = {}
    node_types = _CALL_NODE_TYPES.get(lang, set())
    if node_types:
        try:
            tree = parser.parse(source)
        except Exception as exc:  # noqa: BLE001
            raise CallGraphParseUnavailable(
                f"tree-sitter parse failed for {rel_path}: {exc}"
            ) from exc
        if tree is None:
            raise CallGraphParseUnavailable(f"tree-sitter parse returned None for {rel_path}")
        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            if node.type in node_types:
                callee = _call_name(node)
                if callee:
                    line = node.start_point[0] + 1
                    caller = _enclosing_symbol(ranges, line) or "<module>"
                    key = (caller, callee, "calls")
                    prev = edges.get(key)
                    if prev is None or line < prev[0]:
                        edges[key] = (line, callee)
            stack.extend(node.children)

    for (cls, base), line in _extract_implements(text, lang).items():
        key = (cls, base, "implements")
        if key not in edges:
            edges[key] = (line, base)

    calls = [
        {"src_name": src, "dst_name": dst, "kind": kind, "line": line}
        for (src, dst, kind), (line, _d) in edges.items()
    ]
    return defs, calls


# ── Index ────────────────────────────────────────────────────────────────


def ensure_call_graph(
    root: str | Path,
    *,
    force: bool = False,
    time_budget_s: float = _TIME_BUDGET_S,
) -> dict[str, Any]:
    """Call-Graph bauen/aktualisieren; Dateien inkrementell per SHA-256."""
    from ._paths import iter_source_files
    from .tools.base import _EXT_TO_LANG, _SYMBOL_QUERIES

    root_path = Path(str(root)).expanduser().resolve()
    con = _connect(root_path)
    try:
        _marker_row = con.execute(
            "SELECT value FROM meta WHERE key = 'parser_version'"
        ).fetchone()
        _marker_ok = bool(_marker_row) and _marker_row[0] == _CALL_GRAPH_PARSER_VERSION
        if _marker_ok:
            existing: dict[str, str] = {
                row[0]: row[1]
                for row in con.execute("SELECT path, sha256 FROM files")
            }
        else:
            # Alt-Cache ohne/anderen Marker (z. B. ohne tree-sitter-Deps als
            # 0 defs/0 calls abgelegt): Datei-Digests verwerfen -> Neu-Parse.
            existing = {}
            logger.info(
                "call_graph: Cache ohne Parser-Marker %s — Neu-Parse",
                _CALL_GRAPH_PARSER_VERSION,
            )
        files = iter_source_files(
            root_path, predicate=lambda p: p.suffix.lower() in _EXT_TO_LANG
        )
        truncated = len(files) > _MAX_FILES
        scanned: list[tuple[str, Path, Any, str]] = []
        for f in files[:_MAX_FILES]:
            try:
                st = f.stat()
                rel = f.relative_to(root_path).as_posix()
            except (OSError, ValueError):
                continue
            if st.st_size > _MAX_FILE_BYTES:
                continue
            lang = _EXT_TO_LANG.get(f.suffix.lower(), "")
            if not lang:
                continue
            # R55-05: Sprachen ohne Symbol-Query (z.B. .c/.cpp/.h/.antt aus
            # _EXT_TO_LANG) sind dauerhaft nicht unterstuetzt — frueher warfen
            # sie bei jedem Lauf CallGraphParseUnavailable und meldeten
            # "dependencies missing", obwohl die Installation gesund ist.
            # Statisch ueber _SYMBOL_QUERIES entscheiden (nicht ueber
            # _setup_query): eine kaputte Laufzeit fuer eine unterstuetzte
            # Sprache muss weiter sichtbar "unparsed" melden (R54-03).
            if lang not in _SYMBOL_QUERIES:
                continue
            scanned.append((rel, f, st, lang))

        seen: set[str] = set()
        changed = 0
        unparsed = 0
        unparsed_reason = ""
        complete = not truncated
        started = time.monotonic()
        for rel, f, st, lang in scanned:
            seen.add(rel)
            try:
                raw = f.read_bytes()
            except OSError:
                continue
            digest = hashlib.sha256(raw).hexdigest()
            if not force and existing.get(rel) == digest:
                continue
            if time.monotonic() - started > time_budget_s:
                truncated = True
                complete = False
                break
            try:
                defs, calls = extract_file_call_graph(raw, rel, lang)
            except CallGraphParseUnavailable as exc:
                # R54-03: Datei NICHT mit 0 Kanten persistieren — alte
                # Datei-/Kanten-Zeilen entfernen, damit der naechste Lauf sie
                # erneut parst (kein SHA-Digest, der den Ausfall festhaelt).
                unparsed += 1
                if not unparsed_reason:
                    unparsed_reason = str(exc)
                con.execute("DELETE FROM files WHERE path = ?", (rel,))
                con.execute("DELETE FROM defs WHERE file = ?", (rel,))
                con.execute("DELETE FROM calls WHERE file = ?", (rel,))
                continue
            con.execute("DELETE FROM defs WHERE file = ?", (rel,))
            con.execute("DELETE FROM calls WHERE file = ?", (rel,))
            con.executemany(
                "INSERT INTO defs(file, name, qualname, kind, line, end_line) "
                "VALUES (?,?,?,?,?,?)",
                [(rel, d["name"], d["name"], d["kind"], d["line"], d["end_line"])
                 for d in defs],
            )
            con.executemany(
                "INSERT INTO calls(file, src_name, dst_name, kind, line) "
                "VALUES (?,?,?,?,?)",
                [(rel, c["src_name"], c["dst_name"], c["kind"], c["line"])
                 for c in calls],
            )
            con.execute(
                "INSERT INTO files(path, sha256, mtime_ns, size) VALUES (?,?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET sha256=excluded.sha256, "
                "mtime_ns=excluded.mtime_ns, size=excluded.size",
                (rel, digest, st.st_mtime_ns, st.st_size),
            )
            changed += 1

        removed = 0
        if complete:
            indexed_files = [
                row[0] for row in con.execute("SELECT path FROM files")
            ]
            for rel in indexed_files:
                if rel in seen:
                    continue
                con.execute("DELETE FROM defs WHERE file = ?", (rel,))
                con.execute("DELETE FROM calls WHERE file = ?", (rel,))
                con.execute("DELETE FROM files WHERE path = ?", (rel,))
                removed += 1
        con.execute(
            "INSERT INTO meta(key, value) VALUES ('parser_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (_CALL_GRAPH_PARSER_VERSION,),
        )
        con.commit()
        n_files = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        n_defs = con.execute("SELECT COUNT(*) FROM defs").fetchone()[0]
        n_calls = con.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        out = {
            "root": str(root_path),
            "files": int(n_files),
            "defs": int(n_defs),
            "calls": int(n_calls),
            "changed": changed,
            "removed": removed,
            "truncated": bool(truncated),
            "unparsed": int(unparsed),
        }
        if unparsed:
            out["warning"] = (
                f"{unparsed} file(s) could not be parsed (parser/dependency "
                f"unavailable?) — not cached, retried next run: {unparsed_reason}"
            )
        return out
    finally:
        con.close()


# ── Abfragen ─────────────────────────────────────────────────────────────


def _load_edges(
    root: Path,
) -> dict[str, list[tuple[str, str, str, int]]]:
    con = _connect(root)
    try:
        by_dst: dict[str, list[tuple[str, str, str, int]]] = {}
        for file, src, dst, kind, line in con.execute(
            "SELECT file, src_name, dst_name, kind, line FROM calls"
        ):
            by_dst.setdefault(dst, []).append((file, src, kind, line))
        return by_dst
    finally:
        con.close()


def _dedupe_callers(rows: list[tuple[str, str, str, int]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for file, src, _kind, line in rows:
        key = (file, src)
        prev = merged.get(key)
        if prev is None or line < prev["line"]:
            merged[key] = {"file": file, "caller": src, "line": line}
    return sorted(merged.values(), key=lambda e: (e["file"], e["line"]))


def callers_of(
    root: str | Path, symbol: str, depth: int = 3
) -> dict[str, Any]:
    """Direkte + transitive Aufrufer (BFS ueber dst_name) + Implementierer."""
    root_path = Path(str(root)).expanduser().resolve()
    index_info = ensure_call_graph(root_path)
    symbol = str(symbol or "").strip()
    depth = max(0, min(int(depth or 0), 8))
    if not symbol:
        return {
            "direct": [],
            "transitive": {"levels": {}, "total": 0, "max_depth_reached": False},
            "implementers": [],
            "index": index_info,
        }
    by_dst = _load_edges(root_path)
    incoming = by_dst.get(symbol, [])
    direct = _dedupe_callers([r for r in incoming if r[2] == "calls"])
    impl = _dedupe_callers([r for r in incoming if r[2] == "implements"])

    visited: set[tuple[str, str]] = {(e["file"], e["caller"]) for e in direct}
    levels: dict[str, list[dict[str, Any]]] = {}
    frontier = list(visited)
    deeper_total = 0
    for dist in range(2, depth + 1):
        next_rows: list[tuple[str, str, str, int]] = []
        for _file, caller in frontier:
            next_rows.extend(
                r for r in by_dst.get(caller, [])
                if r[2] == "calls" and (r[0], r[1]) not in visited
            )
        if not next_rows:
            break
        level_items = _dedupe_callers(next_rows)
        for item in level_items:
            visited.add((item["file"], item["caller"]))
        levels[str(dist)] = level_items
        deeper_total += len(level_items)
        frontier = [(e["file"], e["caller"]) for e in level_items]

    max_depth_reached = False
    if frontier:
        for _file, caller in frontier:
            for r in by_dst.get(caller, []):
                if r[2] == "calls" and (r[0], r[1]) not in visited:
                    max_depth_reached = True
                    break
    return {
        "direct": direct,
        "transitive": {
            "levels": levels,
            "total": deeper_total,
            "max_depth_reached": max_depth_reached,
        },
        "implementers": impl,
        "index": index_info,
    }


def is_test_path(rel_path: str) -> bool:
    return bool(_TEST_PATH_RE.search(str(rel_path or "").replace("\\", "/")))


def compute_risk_score(
    *, direct: int = 0, transitive: int = 0, implementers: int = 0, tests: int = 0
) -> dict[str, Any]:
    """0..100: direkte Aufrufer, Tiefe, Implementierer, ungetesteter Blast."""
    score = 12 * min(int(direct), 4) + 2 * min(int(transitive), 15)
    if int(implementers) > 0:
        score += 8
    if int(direct) + int(transitive) > 0 and int(tests) == 0:
        score += 14
    score = max(0, min(100, score))
    level = "high" if score >= 60 else ("medium" if score >= 25 else "low")
    return {"score": int(score), "level": level}


def analyze_symbol_impact(
    target_file: str | Path, symbol: str, depth: int = 3
) -> dict[str, Any]:
    """Impact eines Symbols: Tiefe, betroffene Tests, Risiko-Score."""
    tf = Path(str(target_file)).expanduser().resolve()
    root = _project_root_for(tf)
    res = callers_of(root, symbol, depth=depth)
    direct = res["direct"]
    deeper = res["transitive"]
    deeper_items = [
        item
        for items in deeper["levels"].values()
        for item in (items if isinstance(items, list) else [])
    ]
    implementers = res["implementers"]
    test_files = sorted({
        item["file"]
        for item in [*direct, *deeper_items, *implementers]
        if is_test_path(item.get("file", ""))
    })
    risk = compute_risk_score(
        direct=len(direct),
        transitive=len(deeper_items),
        implementers=len(implementers),
        tests=len(test_files),
    )
    return {
        "project": str(root),
        "symbol": str(symbol),
        "target": str(tf),
        "depth": depth,
        "direct_callers": {"count": len(direct), "items": direct[:50]},
        "transitive_callers": {
            "count": len(deeper_items),
            "levels": {k: v[:50] for k, v in deeper["levels"].items()},
            "max_depth_reached": deeper["max_depth_reached"],
            "unit": "functions",
        },
        "implementers": {"count": len(implementers), "items": implementers[:50]},
        "affected_tests": test_files,
        "risk_score": risk["score"],
        "risk_level": risk["level"],
        "index": {
            "files": res["index"]["files"],
            "calls": res["index"]["calls"],
            "truncated": res["index"]["truncated"],
            "unparsed": res["index"].get("unparsed", 0),
            **({"warning": res["index"]["warning"]} if res["index"].get("warning") else {}),
        },
    }


#: t9: haeufige Builtin-/Methodennamen, die als Aufrufziel in ``calls`` landen
#: (``d.get(``, ``Path.exists(``, ``s.split(``) und nur deshalb in den Hot-Spots
#: stehen, weil irgendwo im Projekt eine gleichnamige Methode/Funktion definiert
#: ist. 7d-Messung in code_intel: "get" 1452 Aufrufer, "exists" 240, "items" 219.
_IGNORED_CALL_NAMES: frozenset[str] = frozenset({
    "get", "items", "keys", "values", "append", "extend", "insert", "remove",
    "pop", "update", "setdefault", "clear", "copy", "add", "discard",
    "split", "rsplit", "splitlines", "strip", "lstrip", "rstrip", "replace",
    "format", "join", "encode", "decode", "startswith", "endswith", "find",
    "rfind", "index", "count", "lower", "upper", "title", "casefold",
    "read", "readline", "readlines", "write", "writelines", "close", "flush",
    "open", "exists", "is_file", "is_dir", "is_symlink", "resolve", "mkdir",
    "rmdir", "unlink", "glob", "rglob", "rename", "chmod", "stat", "match",
    "search", "sub", "group", "groups", "compile", "dumps", "loads", "load",
    "dump", "run", "call", "check_output", "wait", "put", "getenv", "patch",
    "print", "len", "str", "int", "float", "bool", "list", "dict", "set",
    "tuple", "range", "enumerate", "zip", "sorted", "reversed", "min", "max",
    "sum", "abs", "any", "all", "isinstance", "issubclass", "hasattr",
    "getattr", "setattr", "type", "id", "hash", "repr", "next", "iter",
    "map", "filter",
})


def call_hot_spots(root: str | Path, top_n: int = 10) -> list[dict[str, Any]]:
    """Funktionen mit den meisten verschiedenen Aufrufern (Call-Graph).

    Filtert Builtin-/Methodennamen (``_IGNORED_CALL_NAMES``) und Dunder-Namen aus.
    """
    root_path = Path(str(root)).expanduser().resolve()
    ensure_call_graph(root_path)
    con = _connect(root_path)
    names = sorted(_IGNORED_CALL_NAMES)
    placeholders = ",".join("?" for _ in names)
    try:
        rows = con.execute(
            "SELECT dst_name, COUNT(*) AS n FROM ("
            "  SELECT DISTINCT file, src_name, dst_name FROM calls"
            "  WHERE kind = 'calls' AND dst_name IN (SELECT DISTINCT name FROM defs)"
            f"   AND dst_name NOT IN ({placeholders})"
            "   AND substr(dst_name, 1, 2) <> '__'"
            ") GROUP BY dst_name ORDER BY n DESC, dst_name ASC LIMIT ?",
            (*names, max(1, int(top_n or 10))),
        ).fetchall()
        return [{"function": r[0], "callers": int(r[1])} for r in rows]
    finally:
        con.close()
