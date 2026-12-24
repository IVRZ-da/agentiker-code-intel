"""tools/search_index.py — lokale Hybridsuche: FTS5-BM25 ueber AST-Chunks + Graph-Rerank.

Spec: references/hybridsuche-design.md (op=find, Task t5).
Ablage je Projekt: <plugin-data>/search/search_<hash12>.db (SQLite, WAL).
Kein Server, keine neue Abhaengigkeit (sqlite3 stdlib; FTS5 in der Runtime).
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
import unicodedata
from pathlib import Path
from typing import Any

from .._fmt import fmt_err, fmt_ok
from .._logging import setup_logger as _setup_logger
from .._paths import iter_source_files, plugin_data_dir
from .base import _EXT_TO_LANG
from .symbols import extract_symbols

logger = _setup_logger(__name__)

_MAX_FILES = 4000
_MAX_FILE_BYTES = 1_000_000
_MAX_CHUNK_LINES = 60
_MAX_CHUNK_CHARS = 1200
_SNIPPET_LINES = 6
_TIME_BUDGET_S = 1.5
_BM25_POOL = 40

#: Doku-RAG (t6): Markdown/README/ADR/rst/txt als kind=doc im selben Index.
_DOC_LANGS = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "rst",
    ".txt": "text",
}
_DOC_MAX_LINES = 40
_MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_RST_UNDERLINE_RE = re.compile(r"^\s*([=\-~^\"'`#*+])\1{2,}\s*$")

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "your", "you",
    "are", "was", "were", "not", "but", "has", "have", "had", "its", "all", "any",
    "how", "who", "what", "when", "where", "which", "why", "does", "did", "can",
    "der", "die", "das", "und", "mit", "von", "fuer", "für", "fur", "auf", "den",
    "dem", "des", "ein", "eine", "einem", "ist", "sind", "wird", "werden",
    "wie", "wo", "was", "wer", "nicht", "auch", "aus", "bei", "im", "in",
    "on", "of", "to", "a", "an", "is", "it", "as", "be", "or", "by", "at",
})


def _fold_diacritics(text: str) -> str:
    """Diakritika entfernen wie FTS5 ``remove_diacritics 2`` (R54-04).

    Der Index speichert ``fördern`` als ``fordern``; der alte ASCII-Tokenizer
    zerschnitt den Query an ``ö``/``ü`` und lieferte still 0 Treffer.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# ── Pfad / DB ─────────────────────────────────────────────────────────────


def _normalize_root(path: str) -> tuple[Path, str]:
    """Projektwurzel (git-root, sonst Verzeichnis) + optionaler Anker-Dateipfad."""
    raw = Path(str(path)).expanduser() if path else Path.cwd()
    raw = raw.resolve()
    anchor_file = ""
    if raw.is_file():
        anchor_file = raw.name
        raw = raw.parent
    root = raw
    for cand in (raw, *raw.parents):
        if (cand / ".git").exists():
            root = cand
            break
    if anchor_file:
        try:
            anchor_file = (raw / anchor_file).relative_to(root).as_posix()
        except ValueError:
            anchor_file = ""
    return root, anchor_file


def _db_path(root: Path) -> Path:
    env_dir = os.environ.get("CODE_INTEL_SEARCH_DIR", "").strip()
    base = Path(env_dir).expanduser() if env_dir else plugin_data_dir("search")
    base.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(str(root).encode("utf-8", "replace")).hexdigest()[:12]
    return base / f"search_{digest}.db"


def _connect(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path), timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "CREATE TABLE IF NOT EXISTS files("
        "path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, lang TEXT)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS chunks("
        "id INTEGER PRIMARY KEY, path TEXT, start_line INTEGER, end_line INTEGER, "
        "kind TEXT, name TEXT, text TEXT, lang TEXT)"
    )
    con.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5("
        "text, name, path, tokenize='unicode61 remove_diacritics 2')"
    )
    return con


# ── Chunking ─────────────────────────────────────────────────────────────


def _span_chunks(
    lines: list[str], start: int, end: int, kind: str, name: str
) -> list[dict[str, Any]]:
    """Einen Zeilenbereich in Chunks <= _MAX_CHUNK_LINES zerlegen."""
    total = len(lines)
    start = max(1, start)
    end = min(total, end)
    out: list[dict[str, Any]] = []
    pos = start
    while pos <= end:
        chunk_end = min(end, pos + _MAX_CHUNK_LINES - 1)
        text = "\n".join(lines[pos - 1:chunk_end]).strip("\n")
        if text.strip():
            out.append({
                "start_line": pos,
                "end_line": chunk_end,
                "kind": kind,
                "name": name,
                "text": text[:_MAX_CHUNK_CHARS],
            })
        pos = chunk_end + 1
    return out


def _chunk_lines(
    rel: str, lang: str, lines: list[str], symbols: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Code-Zeilen in Symbol-Chunks + ungedeckte Block-Chunks teilen."""
    total = len(lines)
    if total == 0:
        return []
    spans: list[tuple[int, int, str, str]] = []
    for sym in symbols or []:
        try:
            start = int(sym.get("line") or 0)
            end = int(sym.get("end_line") or start)
        except (TypeError, ValueError):
            continue
        if start >= 1 and end >= start:
            spans.append((start, end, str(sym.get("kind") or "symbol"),
                          str(sym.get("name") or "")))
    spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    top: list[tuple[int, int, str, str]] = []
    last_end = 0
    for start, end, kind, name in spans:
        if start < last_end:  # verschachtelt -> vom Eltern-Chunk abgedeckt
            continue
        top.append((start, end, kind, name))
        last_end = end

    chunks: list[dict[str, Any]] = []
    cursor = 1
    for start, end, kind, name in top:
        if start > cursor:
            chunks.extend(_span_chunks(lines, cursor, start - 1, "block", ""))
        chunks.extend(_span_chunks(lines, start, end, kind or "symbol", name))
        cursor = max(cursor, end + 1)
    if cursor <= total:
        chunks.extend(_span_chunks(lines, cursor, total, "block", ""))
    for ch in chunks:
        ch["lang"] = lang
    return chunks


def _chunk_doc(rel: str, lines: list[str], lang: str) -> list[dict[str, Any]]:
    """Doku (Markdown/rst/txt) an Ueberschriften/Leerzeilen in <=40-Zeilen-Chunks."""
    total = len(lines)
    if total == 0:
        return []
    chunks: list[dict[str, Any]] = []
    stem = Path(rel).stem
    cur: list[str] = []
    start = 1
    cur_name = stem

    def flush(end: int) -> None:
        nonlocal cur
        text = "\n".join(cur).strip("\n")
        if text.strip():
            chunks.append({
                "start_line": start,
                "end_line": min(end, total),
                "kind": "doc",
                "name": cur_name[:80],
                "text": text[:_MAX_CHUNK_CHARS],
                "lang": lang,
            })

    i = 0
    total = len(lines)
    while i < total:
        line = lines[i]
        md = _MD_HEADING_RE.match(line)
        rst_next = (
            i + 1 < total
            and bool(lines[i + 1].strip())
            and bool(_RST_UNDERLINE_RE.match(lines[i + 1]))
        )
        if md or rst_next:
            if any(ln.strip() for ln in cur):
                flush(i)  # Zeile vor der Ueberschrift (i ist 0-basiert, current = i+1)
                cur = []
                start = i + 1
            title = md.group(2).strip() if md else line.strip()
            if title:
                cur_name = title
        cur.append(line)
        if len(cur) >= _DOC_MAX_LINES:
            flush(i + 1)
            cur = []
            start = i + 2
        i += 1
    if cur:
        flush(total)
    return chunks


# ── Index ────────────────────────────────────────────────────────────────


def _scan_project(root: Path) -> tuple[list[tuple[str, Path, int, int, str]], bool]:
    files = iter_source_files(
        root,
        predicate=lambda p: (
            p.suffix.lower() in _EXT_TO_LANG or p.suffix.lower() in _DOC_LANGS
        ),
    )
    truncated = len(files) > _MAX_FILES
    out: list[tuple[str, Path, int, int, str]] = []
    for f in files[:_MAX_FILES]:
        try:
            st = f.stat()
            rel = f.relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
        if st.st_size > _MAX_FILE_BYTES:
            continue
        suffix = f.suffix.lower()
        lang = _EXT_TO_LANG.get(suffix) or _DOC_LANGS.get(suffix) or ""
        if not lang:
            continue
        out.append((rel, f, st.st_mtime_ns, st.st_size, lang))
    return out, truncated


def ensure_index(root: Path) -> dict[str, Any]:
    """Projekt lazy indexieren/aktualisieren (mtime_ns+size)."""
    db = _db_path(root)
    con = _connect(db)
    try:
        existing = {
            row[0]: (row[1], row[2])
            for row in con.execute("SELECT path, mtime_ns, size FROM files")
        }
        scanned, scan_truncated = _scan_project(root)
        seen: set[str] = set()
        updated = 0
        removed = 0
        truncated = scan_truncated
        complete = not scan_truncated
        started = time.monotonic()
        for rel, f, mtime_ns, size, lang in scanned:
            seen.add(rel)
            if existing.get(rel) == (mtime_ns, size):
                continue
            if time.monotonic() - started > _TIME_BUDGET_S:
                truncated = True
                complete = False
                break
            try:
                raw = f.read_bytes()
            except OSError:
                continue
            lines = raw.decode("utf-8", errors="replace").splitlines()
            if lang in _DOC_LANGS.values():
                chunks = _chunk_doc(rel, lines, lang)
            else:
                try:
                    symbols = extract_symbols(raw, lang, include_body=False) if raw else []
                except Exception:  # noqa: BLE001 — Baum kaputt -> Block-Chunks
                    symbols = []
                chunks = _chunk_lines(rel, lang, lines, symbols)
            old_ids = [r[0] for r in con.execute(
                "SELECT id FROM chunks WHERE path = ?", (rel,)
            )]
            if old_ids:
                con.executemany(
                    "DELETE FROM chunks_fts WHERE rowid = ?", [(i,) for i in old_ids]
                )
                con.execute("DELETE FROM chunks WHERE path = ?", (rel,))
            for ch in chunks:
                cur = con.execute(
                    "INSERT INTO chunks(path, start_line, end_line, kind, name, text, lang) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (rel, ch["start_line"], ch["end_line"], ch["kind"],
                     ch["name"], ch["text"], ch["lang"]),
                )
                con.execute(
                    "INSERT INTO chunks_fts(rowid, text, name, path) VALUES (?,?,?,?)",
                    (cur.lastrowid, ch["text"], ch["name"], rel),
                )
            con.execute(
                "INSERT INTO files(path, mtime_ns, size, lang) VALUES (?,?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET "
                "mtime_ns=excluded.mtime_ns, size=excluded.size, lang=excluded.lang",
                (rel, mtime_ns, size, lang),
            )
            updated += 1
        if complete:
            for rel in list(existing):
                if rel in seen:
                    continue
                old_ids = [r[0] for r in con.execute(
                    "SELECT id FROM chunks WHERE path = ?", (rel,)
                )]
                if old_ids:
                    con.executemany(
                        "DELETE FROM chunks_fts WHERE rowid = ?", [(i,) for i in old_ids]
                    )
                con.execute("DELETE FROM chunks WHERE path = ?", (rel,))
                con.execute("DELETE FROM files WHERE path = ?", (rel,))
                removed += 1
        con.commit()
        n_files = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        n_chunks = con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {
            "files": int(n_files),
            "chunks": int(n_chunks),
            "updated": updated,
            "removed": removed,
            "truncated": bool(truncated),
        }
    finally:
        con.close()


# ── Suche / Ranking ─────────────────────────────────────────────────────


def _query_tokens(query: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in _TOKEN_RE.findall(str(query or "").lower()):
        tok = _fold_diacritics(raw)
        if len(tok) < 3 or tok in _STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        out.append(tok)
        if len(out) >= 12:
            break
    return out


def _graph_edges(root: Path) -> dict[str, set[str]]:
    """Symmetrische Datei-Kanten aus dem persistenten Import-Graph, falls vorhanden."""
    db = root / ".code_intel" / "graph.db"
    if not db.exists():
        return {}
    try:
        from .._import_graph import ImportGraph

        graph = ImportGraph.load(str(db), str(root))
        if graph is None:
            return {}
        edges: dict[str, set[str]] = {}

        def _rel(p: Any) -> str:
            try:
                return Path(str(p)).resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                return ""

        for src, targets in graph.graph.items():
            a = _rel(src)
            if not a:
                continue
            for t in targets:
                b = _rel(t)
                if not b:
                    continue
                edges.setdefault(a, set()).add(b)
                edges.setdefault(b, set()).add(a)
        return edges
    except Exception:  # noqa: BLE001 — Graph ist Bonus, nie Pflicht
        return {}


def _graph_scores(
    edges: dict[str, set[str]], anchors: set[str], candidates: list[str]
) -> dict[str, float]:
    if not anchors:
        return {c: 0.0 for c in candidates}
    neighbours: set[str] = set()
    for a in anchors:
        neighbours |= edges.get(a, set())
    anchor_dirs = {Path(a).parent.as_posix() for a in anchors}
    out: dict[str, float] = {}
    for c in candidates:
        if c in anchors:
            out[c] = 1.0
        elif c in neighbours:
            out[c] = 0.5
        elif Path(c).parent.as_posix() in anchor_dirs:
            out[c] = 0.3
        else:
            out[c] = 0.0
    return out


def _snippet(start_line: int, text: str) -> str:
    lines = text.splitlines()[:_SNIPPET_LINES]
    return "\n".join(f"{start_line + i}| {ln}" for i, ln in enumerate(lines))[:500]


def search_project(
    root: Path,
    query: str,
    *,
    anchor_file: str = "",
    kind: str = "all",
    language: str = "",
    max_results: int = 8,
) -> dict[str, Any]:
    """BM25-Kandidaten holen, per RRF (BM25 + Graph + Name/Pfad) neu ordnen."""
    tokens = _query_tokens(query)
    if not tokens:
        raise ValueError(
            "query needs at least one word of 3+ characters "
            "(stop words and 1-2-letter tokens are ignored)"
        )
    if kind not in ("all", "code", "doc"):
        raise ValueError(f"kind must be one of: all, code, doc — got {kind!r}")
    if max_results < 0:
        raise ValueError("max_results must be >= 0 (0 = unlimited)")
    language = str(language or "").strip().lower()
    if language:
        valid_langs = sorted(set(_EXT_TO_LANG.values()) | set(_DOC_LANGS.values()))
        if language not in valid_langs:
            raise ValueError(
                "language must be one of: " + ", ".join(valid_langs)
                + f" — got {language!r}"
            )
    index_info = ensure_index(root)
    con = _connect(_db_path(root))
    try:
        match = " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens)
        sql = (
            "SELECT c.id, c.path, c.start_line, c.end_line, c.kind, c.name, c.text, "
            "bm25(chunks_fts) AS bm FROM chunks_fts "
            "JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ?"
        )
        params: list[Any] = [match]
        if kind == "doc":
            sql += " AND c.kind = 'doc'"
        elif kind == "code":
            sql += " AND c.kind != 'doc'"
        if language:
            sql += " AND c.lang = ?"
            params.append(language)
        sql += " ORDER BY bm LIMIT ?"
        params.append(_BM25_POOL)
        rows = con.execute(sql, params).fetchall()
    finally:
        con.close()

    if not rows:
        return {
            "status": "ok",
            "mode": "bm25+graph",
            "query": query,
            "tokens": tokens,
            "index": index_info,
            "candidate_count": 0,
            "hits": [],
        }

    rows.sort(key=lambda r: r[7])  # bm25 aufsteigend = besser
    anchors: set[str] = set()
    if anchor_file:
        anchors.add(anchor_file)
    else:
        anchors = {r[1] for r in rows[:5]}
    edges = _graph_edges(root)
    gscores = _graph_scores(edges, anchors, [r[1] for r in rows])
    by_id = {r[0]: r for r in rows}

    bm_rank = {r[0]: i + 1 for i, r in enumerate(rows)}
    graph_order = sorted(rows, key=lambda r: (-gscores.get(r[1], 0.0), r[7]))
    graph_rank = {r[0]: i + 1 for i, r in enumerate(graph_order)}
    name_hit = {
        r[0]: any(
            t in _fold_diacritics((str(r[5] or "") + " " + str(r[1] or "")).lower())
            for t in tokens
        )
        for r in rows
    }
    name_order = sorted(
        rows, key=lambda r: (0 if name_hit[r[0]] else 1, r[7])
    )
    name_rank = {r[0]: i + 1 for i, r in enumerate(name_order)}

    scored: list[tuple[float, int]] = []
    for cid, row in by_id.items():
        score = (
            1.0 / (60 + bm_rank[cid])
            + 0.5 / (60 + graph_rank[cid])
            + 0.5 / (60 + name_rank[cid])
        )
        scored.append((score, cid))
    scored.sort(key=lambda x: (-x[0], bm_rank[x[1]]))

    limit = len(scored) if max_results == 0 else max_results
    hits: list[dict[str, Any]] = []
    for score, cid in scored[:limit]:
        row = by_id[cid]
        hits.append({
            "path": row[1],
            "start_line": row[2],
            "end_line": row[3],
            "kind": row[4],
            "name": row[5],
            "score": round(score, 4),
            "snippet": _snippet(row[2], row[6] or ""),
        })
    out: dict[str, Any] = {
        "mode": "bm25+graph",
        "query": query,
        "tokens": tokens,
        "index": index_info,
        "candidate_count": len(rows),
        "hits": hits,
    }
    if index_info.get("truncated"):
        out["status"] = "partial"
        out["hint"] = "search index incomplete (scan/time budget) — rerun later"
    return out


# ── Tool: code_find ─────────────────────────────────────────────────────

CODE_FIND_SCHEMA = {
    "name": "code_find",
    "description": (
        "Keyword/natural-language search over indexed code chunks: SQLite FTS5 BM25 "
        "over AST chunks, re-ranked with import-graph proximity and name/path matches "
        "(RRF). Returns path + line range + snippet. Use for 'where is X handled?' "
        "questions; follow up with code_search op=capsule/overview or code_lsp."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Keywords or a natural-language question (3+ char words).",
            },
            "path": {
                "type": "string",
                "description": "Project root or file to anchor the search (default: cwd).",
            },
            "max_results": {
                "type": "integer",
                "description": "Max hits (default 8, 0 = unlimited).",
            },
            "limit": {
                "type": "integer",
                "description": "Alias for max_results.",
            },
            "kind": {
                "type": "string",
                "enum": ["all", "code", "doc"],
                "description": "Chunk kind filter (default all).",
            },
            "language": {
                "type": "string",
                "description": "Optional language filter (python, typescript, ...).",
            },
        },
        "required": ["query"],
    },
}


def code_find_tool(
    query: str,
    path: str = "",
    max_results: int = 8,
    limit: int | None = None,
    kind: str = "all",
    language: str = "",
) -> str:
    """Run a hybrid BM25+graph search over the project (op=find)."""
    effective = int(limit) if limit is not None else int(max_results)
    if effective < 0:
        return fmt_err("max_results/limit must be >= 0 (0 = unlimited)")
    if not str(query or "").strip():
        return fmt_err(
            "query is required — e.g. query='rate limit token' or a question"
        )
    if path and not Path(str(path)).expanduser().exists():
        return fmt_err(f"Path not found: {path}")
    try:
        root, anchor = _normalize_root(path)
        result = search_project(
            root, str(query), anchor_file=anchor, kind=str(kind or "all"),
            language=str(language or ""), max_results=effective,
        )
    except ValueError as exc:
        return fmt_err(str(exc))
    except Exception as exc:  # noqa: BLE001 — FTS5/SQLite: ehrlicher Fehler
        return fmt_err(f"search index failed: {exc}")
    result.setdefault("status", "ok")
    result["project"] = str(root)
    return fmt_ok(result)


def _handle_code_find(args: dict[str, Any], **kw: Any) -> str:
    args = args or {}
    mr = args.get("max_results")
    return code_find_tool(
        query=str(args.get("query", "")),
        path=str(args.get("path") or ""),
        max_results=int(mr) if mr is not None else 8,
        limit=args.get("limit"),
        kind=str(args.get("kind") or "all"),
        language=str(args.get("language") or ""),
    )
