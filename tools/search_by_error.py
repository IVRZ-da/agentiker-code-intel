"""tools/search_by_error.py — Search-By-Error Tool for code_intel plugin.

Searches for error handling sites (raise/throw, catch/except, custom error classes).
"""

from __future__ import annotations

from .._fmt import fmt_err, fmt_json
from .._limits import file_problem
from .._logging import setup_logger as _setup_code_intel_logger
from .._paths import iter_source_files

logger = _setup_code_intel_logger(__name__)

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
; R39-P2-08: `catch_parameter` existiert in der TS-Grammatik nicht — der
; QueryError wurde von einem except geschluckt, die ganze Datei war damit tot.
; `class_heritage` traegt ebenfalls keine identifier, sondern extends_clause.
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
    "javascript": """
; R53-05: .js/.jsx liefen in den Default-Zweig (kein Query) und endeten als
; status ok mit files_scanned 0. JavaScript-Grammatik: Klassenname ist ein
; identifier (nicht type_identifier).
(throw_statement
    (new_expression
        constructor: (identifier) @error_name
    )
) @throw_site

(catch_clause
    parameter: (identifier) @error_name
) @catch_site

(class_declaration
    name: (identifier) @custom_name
    (class_heritage
        (identifier) @error_name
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

_ERROR_SUPPORTED_LANGS = set(_ERROR_QUERIES.keys())

# R52-27: Kurzformen, die ein Aufrufer plausibel schickt.
_ERROR_LANG_ALIASES = {
    "py": "python", "python3": "python",
    "ts": "typescript",
    "js": "javascript", "jsx": "javascript", "mjs": "javascript", "cjs": "javascript",
    "rs": "rust",
    "rt": "rattle",
}


def code_search_by_error_tool(
    path: str,
    error: str,
    language: str = "",
    max_files: int = 500,
    max_findings: int = 100,
    timeout: int = 60,
) -> str:
    """Find all places that handle specific error types.

    Searches for:
    - raise/throw sites
    - catch/except sites
    - custom error class definitions

    Args:
        path: File or directory to search.
        error: Error type name (e.g. "ValidationError", "ValueError").
        language: Language filter (optional).
        max_files: Maximum number of files to scan (default: 500).
        max_findings: Stop after finding this many matches (default: 100).
        timeout: Maximum seconds for the search (default: 60).

    Returns:
        Formatted result with matches grouped by category.

    """
    import time
    from pathlib import Path as _Path

    # Lazy imports from parent module
    from ..code_tools import _get_language, _get_parser, detect_language

    # R52-23: negatives Zeitbudget ist ein Aufruferfehler.
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout < 0:
        return fmt_err(
            f"timeout must be >= 0 (got {timeout}); 0 disables the time budget."
        )
    # R52-27: unbekannte Sprache lieferte still status ok mit files_scanned 0.
    if language:
        _requested_lang = str(language).strip().lower()
        _requested_lang = _ERROR_LANG_ALIASES.get(_requested_lang, _requested_lang)
        if _requested_lang not in _ERROR_SUPPORTED_LANGS:
            return fmt_err(
                f"Unsupported language '{language}'. Supported: "
                "python (aliases: py, python3), typescript (aliases: ts), "
                "tsx, javascript (aliases: js, jsx), go, rust"
            )
        language = _requested_lang

    search_path = _Path(path).expanduser().resolve()
    if not search_path.exists():
        return fmt_err(f"Path not found: {path}")

    from tree_sitter import Query, QueryCursor

    start_time = time.time()

    # Collect files to search
    files_to_search = []
    _skipped: list = []  # R49-13
    _file_errors: list = []  # R52-12
    if search_path.is_file():
        files_to_search.append(search_path)
    else:
        # R54-07: Endungen nicht mehr von Hand pflegen — aus derselben Tabelle
        # wie `detect_language` ableiten, damit .mjs/.cjs/.mts/.cts/.pyi nicht
        # still uebersprungen werden.
        from .base import _EXT_TO_LANG as _ALL_EXT_LANG

        _exts = {
            ext for ext, _lang in _ALL_EXT_LANG.items()
            if _lang in _ERROR_SUPPORTED_LANGS
        }

        def _wanted(p):
            # R52-09: endungsloser FIFO zaehlt, ``pipe.txt`` nicht.
            if p.suffix.lower() not in _exts and not (
                p.suffix == "" and not p.is_file()
            ):
                return False
            try:
                parts = p.relative_to(search_path).parts
            except ValueError:
                return False
            return not any(part in _ERROR_EXCLUDE_DIRS for part in parts)

        for f in iter_source_files(search_path, "*", skipped=_skipped, predicate=_wanted):
            files_to_search.append(f)

    if not files_to_search:
        # R53-24: bei einem Verzeichnis voller FIFOs/Devices war die Antwort
        # nur "No source files found" — der Grund (uebersprungene Eintraege)
        # verschwand. skipped/file_errors wie im regulaeren Pfad mitgeben.
        msg = "No source files found"
        if _skipped:
            msg += (
                f"; {len(_skipped)} nicht-regulaere Datei(en) wie FIFO/Socket "
                "uebersprungen — das Ergebnis ist NICHT vollstaendig."
            )
        if _file_errors:
            msg += (
                f"; {len(_file_errors)} Datei(en) nicht lesbar uebersprungen — "
                "das Ergebnis ist NICHT vollstaendig."
            )
        payload: dict = {"status": "error", "error": msg, "message": msg}
        if _skipped:
            payload["files_skipped"] = len(_skipped)
            payload["skipped"] = {"not_regular": len(_skipped)}
        if _file_errors:
            payload["file_errors"] = len(_file_errors)
            payload["file_error_details"] = [
                f"{p}: {e}" for p, e in _file_errors[:5]
            ]
        return fmt_json(payload)

    # R52-14: Kappung der Dateiliste markieren statt still zu kuerzen.
    files_available = len(files_to_search)
    if max_files > 0 and len(files_to_search) > max_files:
        files_to_search = files_to_search[:max_files]

    # Search each file
    raise_sites: list = []
    catch_sites: list = []
    custom_sites: list = []
    files_scanned = 0
    timed_out = False

    for f in files_to_search:
        # Check timeout — R53-13: timeout=0 heisst "kein Zeitbudget".
        if timeout and time.time() - start_time > timeout:
            timed_out = True
            break

        lang_key = language or detect_language(str(f))
        if lang_key:
            lang_key = str(_ERROR_LANG_ALIASES.get(str(lang_key).strip().lower(), lang_key))
        if not lang_key or lang_key not in _ERROR_SUPPORTED_LANGS:
            continue

        query_source = _ERROR_QUERIES.get(lang_key)
        if not query_source:
            continue

        lang_obj = _get_language(lang_key)
        parser = _get_parser(lang_key)
        if parser is None or lang_obj is None:
            continue

        try:
            q = Query(lang_obj, query_source)
        except Exception as e:
            logger.debug("code_search_by_error: creating Query: %s", e)
            continue

        # R52-12: chmod 000 / uebergrosse Dateien nicht still als "leer" lesen.
        _problem = file_problem(f)
        if _problem:
            _file_errors.append((str(f), _problem))
            logger.warning("code_search_by_error: %s uebersprungen (%s)", f, _problem)
            continue

        try:
            with open(str(f), "rb") as sf:
                source_bytes = sf.read()
        except OSError as e:
            logger.debug("code_search_by_error: reading file: %s", e)
            _file_errors.append((str(f), f"unreadable: {e}"))
            continue

        tree = parser.parse(source_bytes)
        if tree is None:
            continue

        files_scanned += 1

        qc2 = QueryCursor(q)
        for _pi, cd in qc2.matches(tree.root_node):
            errors_found = set()
            for n in cd.get("error_name", []):
                try:
                    name = source_bytes[n.start_byte:n.end_byte].decode("utf-8", errors="replace")
                except Exception as e:
                    logger.debug("code_search_by_error: decoding error name: %s", e)
                    continue
                errors_found.add(name)

            if error not in errors_found:
                continue

            line = 0
            for dn in cd.get("raise_site", cd.get("throw_site", cd.get("return_site", cd.get("catch_site", cd.get("custom_site", []))))):
                line = dn.start_point[0] + 1
                break

            for _rn in cd.get("raise_site", []):
                raise_sites.append({"file": str(f), "line": line})
            for _tn in cd.get("throw_site", []):
                raise_sites.append({"file": str(f), "line": line})
            for _rn2 in cd.get("return_site", []):
                raise_sites.append({"file": str(f), "line": line})
            for _cn in cd.get("catch_site", []):
                catch_sites.append({"file": str(f), "line": line})
            for _cs in cd.get("custom_site", []):
                custom_sites.append({"file": str(f), "line": line})

        # Early-exit: stop scanning after reaching max_findings
        # R44-13: `max_findings=0` heisst "unbegrenzt" (so sagt es der Guard in
        # namespaces und so steht es im Fehlertext). Ohne die Wahrheitspruefung
        # brach die Schleife nach der ersten Datei ab (`0 >= 0`) und lieferte
        # `status ok`, `files_scanned 1`, `total 0` — ein stiller Nulllauf.
        total_findings = len(raise_sites) + len(catch_sites) + len(custom_sites)
        if max_findings and total_findings >= max_findings:
            break

    total_findings = len(raise_sites) + len(catch_sites) + len(custom_sites)
    result = {
        # R28-01: das Feld hiess ``error`` — genau wie die Fehler-Envelope von
        # ``fmt_err``. ``_ensure_status`` setzte deshalb auf einem erfolgreichen
        # Lauf ``status: error``, und ein Agent, der darauf verzweigt, verwarf
        # das Ergebnis. Hier steht der GESUCHTE Typ, nicht ein Fehler.
        "error_type": error,
        "results": {
            "raise/throw": sorted(raise_sites, key=lambda x: x["file"]),
            "catch/except": sorted(catch_sites, key=lambda x: x["file"]),
            "custom_classes": sorted(custom_sites, key=lambda x: x["file"]),
        },
        "total": total_findings,
        "files_scanned": files_scanned,
        "timed_out": timed_out,
    }
    _warnings = []
    _partial = False
    if _skipped:
        # R49-13: ein FIFO im Baum verschwand still — die Antwort sah vollstaendig aus.
        # R52-25: FIFOs heissen not_regular, nicht unreadable.
        result["files_skipped"] = len(_skipped)
        result["skipped"] = {"not_regular": len(_skipped)}
        _partial = True
        _warnings.append(
            f"{len(_skipped)} nicht-regulaere Datei(en) uebersprungen (FIFO/Socket/"
            "Device) — das Ergebnis ist NICHT vollstaendig."
        )
    if _file_errors:
        # R52-12: unlesbare regulaere Dateien zaehlen und melden.
        result["file_errors"] = len(_file_errors)
        result["file_error_details"] = [f"{p}: {e}" for p, e in _file_errors[:5]]
        _partial = True
        _warnings.append(
            f"{len(_file_errors)} Datei(en) nicht lesbar uebersprungen — "
            "das Ergebnis ist NICHT vollstaendig."
        )
    if files_available > len(files_to_search):
        # R52-14: stille Kappung machte aus 1 von 3 Dateien ein "status ok".
        result["files_available"] = files_available
        result["max_files_reached"] = True
        result["truncated"] = {
            "dropped": files_available - len(files_to_search),
            "of": files_available,
            "hint": "raise max_files= to scan the whole tree",
            "scope": "files",
        }
        _partial = True
        _warnings.append(
            f"max_files={max_files} gekappt: nur {len(files_to_search)} von "
            f"{files_available} Dateien geprueft — das Ergebnis ist NICHT vollstaendig."
        )
    if timed_out:
        # R52-23: Timeout-Lauf (auch timeout=0) ist kein belastbares "nichts gefunden".
        _partial = True
        _warnings.append(
            f"Zeitbudget ({timeout}s) ueberschritten nach {files_scanned} Datei(en) — "
            "das Ergebnis ist NICHT vollstaendig."
        )
    if _partial:
        result["status"] = "partial"
        result["partial"] = True
    if _warnings:
        result["warning"] = " ".join(_warnings)

    return fmt_json(result)


# Schema + Handler
CODE_SEARCH_BY_ERROR_SCHEMA = {
    "name": "code_search_by_error",
    "description": "Find all places that handle specific error types. "
                   "Searches for raise/throw sites, catch/except blocks, "
                   "and custom error class definitions. Supports Python, TypeScript, Go, Rust.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File or directory to search"},
            "error": {"type": "string", "description": "Error type name (e.g. 'ValidationError', 'ValueError')"},
            "language": {"type": "string", "description": "Language filter (optional)"},
            "max_files": {"type": "integer", "description": "Maximum number of files to scan (default: 500)"},
            "max_findings": {"type": "integer", "description": "Stop after finding this many matches (default: 100)"},
            "timeout": {"type": "integer", "description": "Maximum seconds for the search (default: 60)"},
        },
        "required": ["path", "error"],
    },
}


def _handle_code_search_by_error(args, **kw):
    return code_search_by_error_tool(
        path=args.get("path", ""),
        error=args.get("error", ""),
        language=args.get("language", ""),
        max_files=args.get("max_files", 500),
        max_findings=args.get("max_findings", 100),
        timeout=args.get("timeout", 60),
    )
