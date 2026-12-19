"""Extracted from code_tools.py — duplicates_extractor."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

from .._fmt import fmt_err, fmt_json, fmt_report
from .._limits import file_problem
from .._logging import setup_logger as _setup_code_intel_logger
from .base import (
    _SYMBOL_QUERIES,
    _get_language,
    _get_parser,
    detect_language,
    iter_source_files,
)

logger = _setup_code_intel_logger(__name__)

# ---------------------------------------------------------------------------
# B1: code_workspace_summary — Monorepo/Project overview
# ---------------------------------------------------------------------------


# Extension-to-language mapping for workspace summary
_EXT_LANG = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript",
}
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# B2a: code_search_by_error — Find error handling sites
# ---------------------------------------------------------------------------

# Language-specific error detection queries
_ERROR_QUERIES: dict = {
    "python": """
; raise ValueError("msg")
(raise_statement
    (call
        function: (identifier) @error_name
    )
) @raise_site

; except ValueError:
(except_clause
    (identifier) @error_name
) @catch_site

; custom class(MyError):
(class_definition
    name: (identifier) @custom_name
    (argument_list
        (identifier) @error_name
    )
) @custom_site

; raise SomeException (without args)
(raise_statement
    (identifier) @error_name
) @raise_site
""",
    "typescript": """
; throw new Error("msg")
(throw_statement
    (new_expression
        constructor: (identifier) @error_name
    )
) @throw_site

; catch (e) / catch (e: Error)
(catch_clause
    parameter: (identifier) @error_name
) @catch_site

; class MyError extends Error
(class_declaration
    name: (type_identifier) @custom_name
    (class_heritage
        (extends_clause
            (identifier) @error_name
        )
    )
) @custom_site

; throw SomeError
(throw_statement
    (identifier) @error_name
) @throw_site
""",
    "tsx": """
(throw_statement
    (new_expression
        constructor: (identifier) @error_name
    )
) @throw_site
(catch_clause
    parameter: (identifier) @error_name
) @catch_site
(class_declaration
    name: (type_identifier) @custom_name
    (class_heritage
        (extends_clause
            (identifier) @error_name
        )
    )
) @custom_site
(throw_statement
    (identifier) @error_name
) @throw_site
""",
    "go": """
; return fmt.Errorf("msg")
(call_expression
    function: (selector_expression
        field: (field_identifier) @error_name
    )
) @return_site
""",
    "rust": """
; Err(MyError)
(match_pattern
    (identifier) @error_name
) @return_site
""",
    "rattle": """
; Err(MyError)
(match_pattern
    (identifier) @error_name
) @return_site
""",
}


# Files to exclude from search
_ERROR_EXCLUDE_DIRS = {"node_modules", ".venv", "__pycache__", ".git", ".next", "dist", "build", "target"}




# ---------------------------------------------------------------------------
# B3a: code_hot_paths — Hot Path Detection via ImportGraph
# ---------------------------------------------------------------------------
# C1: code_replace_body — Replace symbol body via AST
# ---------------------------------------------------------------------------
# C2: code_safe_delete — Delete symbol if unreferenced
# C3: code_insert_before — Insert code before a symbol
# ---------------------------------------------------------------------------
# C4: code_insert_after — Insert code after a symbol
# ---------------------------------------------------------------------------
# C5: code_overview — Compact file overview
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Unused Imports Detection — moved to tools/unused.py
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# C12: code_move_tool — Move a symbol between files via AST extraction
# ---------------------------------------------------------------------------
# Duplicate Code Detection (C13) — AST-based duplicate/similar code finder
# ---------------------------------------------------------------------------


# ── Helper: function collection ───────────────────────────────────


def _collect_function_definitions(root: Path, max_files: int, timeout: int, min_lines: int,
                                  file_errors: list | None = None,
                                  state: dict | None = None):
    """Sammle alle Function-Definitionen via AST.

    Returns (functions, start_time, total_files) mit timeout-Handling.
    Falls < 2 Funktionen: gibt (None, start_time, None) für Early-Exit.

    R49-13: das letzte Element sind die uebersprungenen nicht-regulaeren
    Eintraege (FIFO/Socket/Device) — sie verschwanden vorher still.
    R52-09: eine Traversierung mit Endungsfilter statt einer je Endung.
    R52-12: *file_errors* sammelt unlesbare regulaere Dateien; *state* traegt
    die tatsaechlich gelesene Dateizahl (auch bei Timeout ehrlich).
    """
    import time
    start_time = time.time()
    _file_errors = file_errors if file_errors is not None else []
    _state = state if state is not None else {"files_scanned": 0}

    source_files = []
    _skipped_dups: list = []  # R49-13
    if root.is_file():
        source_files = [root]
    elif root.is_dir():
        exts = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".rt", ".java"}

        def _wanted(p):
            if p.is_symlink():
                return False
            if p.suffix.lower() in exts:
                return True
            # R52-09: endungsloser FIFO zaehlt als Skipped, .txt nicht.
            return p.suffix == "" and not p.is_file()

        for f in iter_source_files(root, "*", skipped=_skipped_dups, predicate=_wanted):
            # Symlinkte Dateien sind keine eigenstaendigen Quellen: sonst
            # meldet das Tool dieselbe Funktion als Duplikat ihrer selbst
            # und zaehlt sie doppelt (R7-19).
            if f.is_symlink():
                continue
            source_files.append(f)

    # max_files=0 bedeutet "unbegrenzt" (wie in unused.py). Vorher schnitt
    # [:0] die Liste leer — das Tool meldete dann "keine Duplikate" statt zu
    # arbeiten (Bughunt R7, stiller Ausfall).
    files_available = len(source_files)
    if max_files > 0:
        source_files = source_files[:max_files or None]

    functions = []
    collect_timed_out = False
    for f in source_files:
        # R53-13: timeout=0 heisst "kein Zeitbudget" (wie Schema/Meldung und
        # unused.py sagen) — `now - start > 0` brach sonst sofort ab.
        if timeout and time.time() - start_time > timeout:
            # Bisher brach die Sammelphase still ab: das Ergebnis sah aus wie
            # "Projekt hat keine Duplikate" (R8-21).
            collect_timed_out = True
            break
        try:
            fpath = str(f)
            lang_key = detect_language(fpath)
            if not lang_key:
                continue
            parser = _get_parser(lang_key)
            lang_obj = _get_language(lang_key)
            if parser is None or lang_obj is None:
                continue
            # R52-12: chmod 000 / uebergrosse Dateien nicht still ueberspringen.
            _problem = file_problem(fpath)
            if _problem:
                _file_errors.append((fpath, _problem))
                logger.warning("_collect_function_definitions: %s uebersprungen (%s)", fpath, _problem)
                continue
            with open(fpath, "rb") as fh:
                source_bytes = fh.read()
            _state["files_scanned"] += 1
            if not source_bytes:
                continue
            source_text = source_bytes.decode("utf-8", errors="replace")
            if source_text.count("\n") > 5000:
                continue

            from tree_sitter import Query, QueryCursor

            func_query_text = _SYMBOL_QUERIES.get(lang_key, """\
                (function_definition name: (identifier) @name) @def
                (function_declaration name: (identifier) @name) @def
                (method_definition name: (property_identifier) @name) @def
            """)
            try:
                query = Query(lang_obj, func_query_text)
            except Exception:
                try:
                    query = Query(lang_obj, """\
                        (function_definition name: (identifier) @name) @def
                        (function_declaration name: (identifier) @name) @def
                    """)
                except Exception:
                    continue

            tree = parser.parse(source_bytes)
            if not tree or not tree.root_node:
                continue

            seen_names = set()
            qc = QueryCursor(query)
            for _pattern_idx, captures_dict in qc.matches(tree.root_node):
                def_nodes = captures_dict.get("def", [])
                name_nodes = captures_dict.get("name", [])
                if not def_nodes or not name_nodes:
                    continue
                def_node = def_nodes[0]
                name_node = name_nodes[0]
                name = source_bytes[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")
                if not name or name in seen_names:
                    continue
                seen_names.add(name)

                func_text = source_bytes[def_node.start_byte:def_node.end_byte].decode("utf-8", errors="replace")
                lines = func_text.split("\n")
                if len(lines) < min_lines:
                    continue

                # start_point[0] statt Byte-Offset auf str: bei Umlauten im
                # Text verschob jeder Nicht-ASCII-Zeichen den Schnitt (R7-17).
                start_line = def_node.start_point[0] + 1
                functions.append({
                    "name": name,
                    "file": fpath,
                    "line": start_line,
                    "text": func_text,
                })
        except Exception as exc:
            if isinstance(exc, OSError):
                _file_errors.append((str(f), str(exc)))
            logger.debug("duplicates_extractor: continue failed")
            continue
    return functions, start_time, source_files, files_available, collect_timed_out, _skipped_dups


# ── Helper: normalization ─────────────────────────────────────────


def _normalize_duplicate_text(text: str) -> str:
    """Normalize function text for duplicate detection.

    Removes string literals, numbers, collapses whitespace.
    """
    text = re.sub(r'"""[\s\S]*?"""', '"""..."""', text)
    text = re.sub(r"'''[\s\S]*?'''", "'''...'''", text)
    text = re.sub(r'"[^"]*"', '"..."', text)
    text = re.sub(r"'[^']*'", "'...'", text)
    text = re.sub(r'\b\d+\b', 'N', text)
    lines_norm = []
    for line in text.split("\n"):
        line = line.strip()
        if line:
            lines_norm.append(line)
    return "\n".join(lines_norm)


# ── Helper: duplicate groups ──────────────────────────────────────


def _detect_duplicate_groups(normalized: list, similarity_threshold: float,
                             timeout: float = 0) -> tuple:
    """Detect exact and near-duplicate groups from normalized function list.

    ``timeout`` (Sekunden, 0 = kein Limit) deckelt die Paarvergleiche.
    Rueckgabe: ``(groups, timed_out)``.
    """
    import difflib
    import hashlib
    import time as _time

    deadline = _time.monotonic() + timeout if timeout else 0.0
    timed_out = False

    for fn in normalized:
        ntext = _normalize_duplicate_text(fn["text"])
        h = hashlib.md5(ntext.encode()).hexdigest()
        fn["normalized"] = ntext
        fn["hash"] = h

    hash_groups: dict = {}
    for fn in normalized:
        h = fn["hash"]
        if h not in hash_groups:
            hash_groups[h] = []
        hash_groups[h].append(fn)

    exact_groups = [g for g in hash_groups.values() if len(g) >= 2]
    singletons = [g[0] for g in hash_groups.values() if len(g) == 1]

    similar_groups = []
    processed = set()
    for i, a in enumerate(singletons):
        if i in processed:
            continue
        group = [a]
        processed.add(i)
        for j, b in enumerate(singletons):
            if j <= i or j in processed:
                continue
            if deadline and _time.monotonic() > deadline:
                timed_out = True
                break
            ratio = difflib.SequenceMatcher(None, a["normalized"], b["normalized"]).ratio()
            if ratio >= similarity_threshold:
                group.append(b)
                processed.add(j)
                # Kein break: vorher blieb jede Gruppe bei zwei Elementen,
                # vier identische Rumpfe ergaben 2x2 statt 1x4 (R7-18).
        if len(group) >= 2:
            similar_groups.append(group)
        if timed_out:
            break

    if timed_out:
        logger.warning(
            "_detect_duplicate_groups: Zeitbudget %.0fs ueberschritten — "
            "Vergleich abgebrochen, Ergebnis unvollstaendig", timeout,
        )

    return exact_groups + similar_groups, timed_out


# ── Helper: formatting ────────────────────────────────────────────


def _format_duplicate_results(all_groups: list, top_n: int, total_functions: int,
                              path: str, timed_out: bool = False,
                              files_available: Optional[int] = None,
                              files_scanned: Optional[int] = None,
                              files_skipped: int = 0,
                              file_errors: list | None = None,
                              files_scheduled: Optional[int] = None) -> str:
    """Format duplicate groups into final JSON."""
    all_groups.sort(key=lambda g: len(g), reverse=True)
    grouped_results = []
    for group in all_groups[:top_n or None]:
        entries = []
        for fn in group:
            entries.append({
                "name": fn["name"],
                "file": fn["file"],
                "line": fn["line"],
            })
        grouped_results.append({
            "size": len(group),
            "functions": entries,
        })

    payload = {
        "project": str(path),
        "total_functions": total_functions,
        "total_duplicate_groups": len(all_groups),
        "duplicates": grouped_results,
        "timed_out": timed_out,
    }
    if timed_out:
        # R42-P3: der Abbruch stand nur im Log und als `timed_out: true`. Ohne
        # `partial` las der Aufrufer "status ok" und damit "nichts gefunden".
        payload["status"] = "partial"
        payload["partial"] = True
        payload["warning"] = (
            "Zeitbudget waehrend der Aehnlichkeitspruefung ueberschritten — "
            "die Liste ist unvollstaendig; 'keine Duplikate' ist NICHT belegt."
        )
    # R10-19: eine gekappte Dateiliste war unsichtbar — "keine Duplikate" konnte
    # auch heissen "nur 200 von 4000 Dateien angesehen".
    # R53-23: die Kappung ist `files_scheduled < files_available`, nicht
    # `files_scanned < files_available` — eine unlesbare Datei kappte nichts.
    if files_available is not None and files_scanned is not None:
        payload["files_scanned"] = files_scanned
        scheduled = files_scheduled if files_scheduled is not None else files_scanned
        if files_available > scheduled:
            payload["files_available"] = files_available
            payload["max_files_reached"] = True
            payload["truncated"] = {
                "dropped": files_available - scheduled,
                "of": files_available,
                "hint": "raise max_files= to scan the whole tree",
                "scope": "files",
            }
            payload["status"] = "partial"
            payload["partial"] = True
            _cap_note = (
                f"max_files gekappt: nur {scheduled} von {files_available} "
                "Dateien geprueft — das Ergebnis ist NICHT vollstaendig."
            )
            payload["warning"] = (
                f"{payload['warning']} {_cap_note}".strip()
                if payload.get("warning") else _cap_note
            )
    if files_skipped:
        # R49-13: uebersprungene nicht-regulaere Dateien nennen.
        # R52-25: FIFO/Socket heissen not_regular, nicht "unreadable".
        payload["files_skipped"] = files_skipped
        payload["skipped"] = {"not_regular": files_skipped}
        payload["status"] = "partial"
        _skip_note = (
            f"{files_skipped} nicht-regulaere Datei(en) uebersprungen "
            "(FIFO/Socket/Device) — das Ergebnis ist NICHT vollstaendig."
        )
        payload["warning"] = (
            f"{payload['warning']} {_skip_note}".strip()
            if payload.get("warning") else _skip_note
        )
    if file_errors:
        # R52-12: unlesbare regulaere Dateien zaehlen und melden.
        payload["file_errors"] = len(file_errors)
        payload["file_error_details"] = [f"{p}: {e}" for p, e in file_errors[:5]]
        payload["status"] = "partial"
        _note = (
            f"{len(file_errors)} Datei(en) nicht lesbar uebersprungen — "
            "das Ergebnis ist NICHT vollstaendig."
        )
        payload["warning"] = f"{payload['warning']} {_note}".strip() if payload.get("warning") else _note
    return fmt_report(payload)


def code_duplicates_tool(
    path: str = ".",
    min_lines: int = 5,
    top_n: int = 20,
    max_files: int = 200,
    similarity_threshold: float = 0.8,
    timeout: int = 60,
) -> str:
    """Find duplicate/similar code blocks via AST comparison.

    Uses tree-sitter AST to find all function definitions, normalizes them
    (removing names, string literals, numbers), then detects duplicates via
    exact hash matching and string similarity with difflib.
    """
    # R52-23: negatives Zeitbudget ist ein Aufruferfehler, kein sofortiger
    # Timeout-Lauf ("status ok" + timed_out).
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout < 0:
        return fmt_err(
            f"timeout must be >= 0 (got {timeout}); 0 disables the time budget."
        )
    # R53-30: min_lines<0 wurde still wie 0 behandelt, similarity_threshold
    # ausserhalb [0, 1] akzeptierte jeden Vergleich.
    if (
        not isinstance(min_lines, int)
        or isinstance(min_lines, bool)
        or min_lines < 0
    ):
        return fmt_err(f"min_lines must be an integer >= 0 (got {min_lines!r}).")
    if (
        not isinstance(similarity_threshold, (int, float))
        or isinstance(similarity_threshold, bool)
        or not (0.0 <= similarity_threshold <= 1.0)
    ):
        return fmt_err(
            "similarity_threshold must be between 0 and 1 "
            f"(got {similarity_threshold!r})."
        )
    root = Path(path).expanduser().resolve()
    if not root.exists():
        return fmt_json({"error": f"Path not found: {path}", "duplicates": [], "total": 0})

    _unreadable: list = []
    _state = {"files_scanned": 0}
    # Step 1: Collect all function definitions via AST
    functions, start_time, source_files, files_available, collect_timed_out, _skipped_dups = _collect_function_definitions(
        root, max_files, timeout, min_lines,
        file_errors=_unreadable, state=_state,
    )

    if len(functions) < 2:
        payload = {
            "project": str(path),
            "total_functions": len(functions),
            "duplicates": [],
            "total_duplicate_groups": 0,
            "timed_out": collect_timed_out,
            "files_scanned": _state["files_scanned"],
        }
        if files_available > len(source_files):
            payload["files_available"] = files_available
            payload["max_files_reached"] = True
            payload["truncated"] = {
                "dropped": files_available - len(source_files),
                "of": files_available,
                "hint": "raise max_files= to scan the whole tree",
                "scope": "files",
            }
            payload["status"] = "partial"
            payload["partial"] = True
            _cap_note = (
                f"max_files gekappt: nur {len(source_files)} von "
                f"{files_available} Dateien geprueft — das Ergebnis ist "
                "NICHT vollstaendig."
            )
            payload["warning"] = (
                f"{payload['warning']} {_cap_note}".strip()
                if payload.get("warning") else _cap_note
            )
        if collect_timed_out:
            payload["status"] = "partial"
            payload["partial"] = True
            payload["hint"] = (
                "the scan hit its timeout before it could collect enough "
                "functions — increase timeout= or narrow path="
            )
            _timeout_note = (
                f"Zeitbudget ({timeout}s) vor dem Sammeln genuegender Funktionen "
                "ueberschritten — 'keine Duplikate' ist NICHT belegt."
            )
            payload["warning"] = (
                f"{payload['warning']} {_timeout_note}".strip()
                if payload.get("warning") else _timeout_note
            )
        if _skipped_dups:
            # R49-13: ein FIFO im Baum verschwand still.
            # R52-25: not_regular statt unreadable.
            payload["files_skipped"] = len(_skipped_dups)
            payload["skipped"] = {"not_regular": len(_skipped_dups)}
            payload["status"] = "partial"
            _skip_note = (
                f"{len(_skipped_dups)} nicht-regulaere Datei(en) uebersprungen "
                "(FIFO/Socket/Device) — das Ergebnis ist NICHT vollstaendig."
            )
            payload["warning"] = (
                f"{payload['warning']} {_skip_note}".strip()
                if payload.get("warning") else _skip_note
            )
        if _unreadable:
            # R52-12: unlesbare regulaere Dateien zaehlen und melden.
            payload["file_errors"] = len(_unreadable)
            payload["file_error_details"] = [f"{p}: {e}" for p, e in _unreadable[:5]]
            payload["status"] = "partial"
            _note = (
                f"{len(_unreadable)} Datei(en) nicht lesbar uebersprungen — "
                "das Ergebnis ist NICHT vollstaendig."
            )
            payload["warning"] = (
                f"{payload['warning']} {_note}".strip()
                if payload.get("warning") else _note
            )
        return fmt_report(payload)

    # Step 2: Detect duplicate groups — Restzeit des EINEN Budgets (R10-19:
    # vorher galt timeout zweimal, gesamt also bis 2x). R53-13: timeout=0
    # bedeutet kein Zeitbudget, nicht "sofort abgelaufen".
    if timeout:
        remaining = max(1.0, timeout - (time.time() - start_time))
    else:
        remaining = 0.0
    all_groups, _timed_out = _detect_duplicate_groups(
        functions, similarity_threshold, remaining
    )

    # Step 3: Format and return — Sammel-Timeout zaehlt mit (R8-21)
    return _format_duplicate_results(
        all_groups, top_n, len(functions), path,
        timed_out=_timed_out or collect_timed_out,
        files_available=files_available,
        files_scanned=_state["files_scanned"],
        files_skipped=len(_skipped_dups),
        file_errors=_unreadable,
        files_scheduled=len(source_files),
    )


CODE_DUPLICATES_SCHEMA = {
    "name": "code_duplicates",
    "description": "Find duplicate/similar code blocks via AST comparison.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project root path"},
            "min_lines": {"type": "integer", "description": "Minimum lines for a duplicate block (default: 5)"},
            "top_n": {"type": "integer", "description": "Number of top results (default: 20)"},
            "max_files": {"type": "integer", "description": "Maximum number of files to scan (default: 200)"},
            "similarity_threshold": {"type": "number", "description": "Similarity ratio threshold for near-duplicate detection (default: 0.8)"},
            "timeout": {"type": "integer", "description": "Maximum seconds for the search (default: 60)"},
        },
        "required": ["path"],
    },
}


def _handle_code_duplicates(args, **kw):
    return code_duplicates_tool(
        path=args.get("path", "."),
        min_lines=args.get("min_lines", 5),
        top_n=args.get("top_n", 20),
        max_files=args.get("max_files", 200),
        similarity_threshold=args.get("similarity_threshold", 0.8),
        timeout=args.get("timeout", 60),
    )


# ---------------------------------------------------------------------------
# LSP-based tools — code_definition & code_references (cross-file resolution)
# ---------------------------------------------------------------------------

# LSP tools are registered via register_lsp_tools() called from __init__.py
# during plugin load — do NOT call register_lsp_tools() at module level
# ---------------------------------------------------------------------------
# D1: code_diagram_symbol — Re-exported from tools/diagram.py
# ---------------------------------------------------------------------------

# code_docstring_generate_tool — Generate docstring template from AST
# ---------------------------------------------------------------------------
# code_dependency_risk_tool — Dependency health analysis
# ── Re-Exports for backward compat (tests + internal callers) ──
