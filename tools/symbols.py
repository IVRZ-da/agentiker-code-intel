#!/usr/bin/env python3
"""
tools/symbols.py — Symbol-Extraktion aus code_tools.py ausgelagert.

AST-powered symbol extraction using tree-sitter queries.
Extracted from code_tools.py for modularity.
"""

from pathlib import Path
from typing import List, Optional

from .._dep_hint import missing_message
from .._fmt import fmt_err, fmt_result  # fmt_info unused
from .._logging import setup_logger as _setup_code_intel_logger
from .._limits import MAX_FILE_BYTES, file_problem, is_too_large
from .base import (
    _EXT_TO_LANG,
    _SYMBOL_CACHE,
    _classify_symbol_kind,
    _detect_if_method,
    _extract_candidate,
    _set_cache,
    _setup_query,
    detect_language,
)
from .base import iter_source_files

logger = _setup_code_intel_logger(__name__)


# ---------------------------------------------------------------------------
# Syntax-Fehler sichtbar machen (R8-30)
# ---------------------------------------------------------------------------

_SYNTAX_FLAG_CACHE: dict = {}


def source_has_syntax_errors(path, lang_key: str) -> bool:
    """True, wenn tree-sitter ERROR-Knoten im Baum findet.

    ``def f(:`` liefert trotzdem ein Symbol ``f`` — der Baum enthaelt einen
    Teilknoten plus ERROR. Ohne dieses Flag hielt der Agent kaputten Code fuer
    strukturierten Code (R8-30).
    """
    key = None
    try:
        st = Path(path).stat()
        key = (str(path), st.st_mtime_ns, st.st_size, lang_key)
        if key in _SYNTAX_FLAG_CACHE:
            return _SYNTAX_FLAG_CACHE[key]
        source = Path(path).read_bytes()
    except OSError:
        return False

    result = _setup_query(lang_key)
    if result is None:
        return False
    parser, _lang, _query = result
    try:
        broken = bool(parser.parse(source).root_node.has_error)
    except Exception as exc:  # noqa: BLE001
        logger.debug("source_has_syntax_errors(%s): %s", path, exc)
        return False
    if len(_SYNTAX_FLAG_CACHE) > 512:
        _SYNTAX_FLAG_CACHE.clear()
    if key is not None:
        _SYNTAX_FLAG_CACHE[key] = broken
    return broken


def extract_symbols(
    source: bytes,
    lang_key: str,
    pattern_filter: Optional[str] = None,
    kind_filter: Optional[str] = None,
    include_body: bool = False,
) -> List[dict]:
    """Extract symbols from source code using tree-sitter queries.

    Returns a list of dicts with keys:
        - name: symbol name
        - kind: function, class, method, interface, type, enum, struct, trait, etc.
        - line: start line (1-indexed)
        - end_line: end line (1-indexed)
        - signature: first line text
        - body: source text of the body (if include_body=True)
    """
    from tree_sitter import QueryCursor

    result = _setup_query(lang_key)
    if result is None:
        return []
    parser, lang, query = result

    # R55-06: CR-only-Quellen auf LF normalisieren — tree-sitter zaehlt Zeilen
    # nur an \n, sonst stand jedes Symbol auf Zeile 1 (laengengleich, Byte-
    # Spannen bleiben gueltig).
    from .._offsets import normalise_parser_source

    source = normalise_parser_source(source)
    tree = parser.parse(source)
    qc = QueryCursor(query)
    seen: set = set()
    symbols: List[dict] = []
    source_lines = source.split(b"\n")

    for _pattern_idx, captures_dict in qc.matches(tree.root_node):
        name_nodes = captures_dict.get("name", [])
        directive_nodes = captures_dict.get("directive")
        def_nodes = (
            captures_dict.get("def")
            or captures_dict.get("constant")
            or captures_dict.get("field")
            or captures_dict.get("arrow")
        )

        # Handle directives ("use client", "use server")
        if directive_nodes and not name_nodes and not def_nodes:
            directive_node = directive_nodes[0]
            dir_text = directive_node.text.decode("utf-8", errors="replace").strip('"')
            if dir_text in ("use client", "use server"):
                sym = {
                    "name": dir_text,
                    "kind": "directive",
                    "line": directive_node.start_point[0] + 1,
                    "end_line": directive_node.end_point[0] + 1,
                    "signature": dir_text,
                }
                symbols.append(sym)
            continue

        if not name_nodes:
            continue

        name_node = name_nodes[0]
        if def_nodes:
            def_node = def_nodes[0]
        else:
            def_node = name_node.parent
            if def_node is None:
                continue

        name_text = name_node.text.decode("utf-8", errors="replace")
        key = (name_text, def_node.start_point[0])
        if key in seen:
            continue
        seen.add(key)

        kind = _classify_symbol_kind(def_node, name_node)
        kind = _detect_if_method(def_node, kind)

        # React-specific classification for TSX:
        # PascalCase function → component
        # useXxx function → hook
        if lang_key == "tsx" and kind == "function":
            if name_text[0].isupper():
                kind = "component"
            elif name_text.startswith("use") and len(name_text) > 3 and name_text[3].isupper():
                kind = "hook"

        if kind_filter and kind_filter != "all" and kind != kind_filter:
            continue
        if pattern_filter and pattern_filter.lower() not in name_text.lower():
            continue

        sym = _extract_candidate(def_node, name_node, source, source_lines, kind, include_body)
        symbols.append(sym)

    symbols.sort(key=lambda s: s["line"])
    return symbols


def _format_symbols_output(
    file_path: str,
    symbols: List[dict],
    total_lines: int,
    lang_key: str,
    _raw: bool = False,
    pattern: Optional[str] = None,
) -> str:
    """Format extracted symbols into a compact, token-efficient string."""
    if not symbols:
        # R49-C-16: mit `pattern` ist "File may be empty or language not
        # supported" schlicht falsch — die Datei wurde geparst, der Filter traf
        # nur nichts.
        return fmt_result({
            "path": file_path,
            "language": lang_key,
            "total_lines": total_lines,
            "symbols": [],
            "message": (
                f"No symbol matched pattern {pattern!r}. The file was parsed — "
                "drop the pattern to list every symbol."
                if pattern else
                "No symbols found. File may be empty or language not supported."
            ),
        }, raw=_raw)

    lines = []
    lines.append(f"{file_path} ({total_lines} lines, {lang_key})")

    # Group by kind for readability
    current_kind = None
    for sym in symbols:
        if sym["kind"] != current_kind:
            current_kind = sym["kind"]
            lines.append(f"  [{current_kind}]")
        sig = sym["signature"]
        # Truncate long signatures
        if len(sig) > 120:
            sig = sig[:117] + "..."
        lines.append(f"  L{sym['line']:>4d}  {sym['name']}  {sig}")

    syntax: dict = {}
    try:
        if file_path and source_has_syntax_errors(file_path, lang_key):
            syntax["syntax_errors"] = True
            syntax["hint"] = (
                "The parser found syntax errors in this file — symbols may be "
                "partial or invented. Read the file before trusting them."
            )
    except Exception:  # noqa: BLE001 — Syntax-Hinweis darf Formatierung nie kippen
        syntax = {}
    payload = {
        "path": file_path,
        "language": lang_key,
        "total_lines": total_lines,
        "symbol_count": len(symbols),
        "symbols": symbols,
        "formatted": "\n".join(lines),
        **syntax,
    }
    # t6: Kompaktmodus fuer grosse Ergebnislisten (Spiegel zu symbols_extractor).
    from .._limits import COMPACT_TRIGGER_CHARS, compact_symbols_payload, json_size

    probe = {k: v for k, v in payload.items() if k != "formatted"}
    if json_size(probe) > COMPACT_TRIGGER_CHARS:
        return fmt_result(compact_symbols_payload(payload, symbols, None), raw=_raw)
    return fmt_result(payload, raw=_raw)


# ---------------------------------------------------------------------------
# code_symbols tool implementation
# ---------------------------------------------------------------------------

def code_symbols_tool(
    path: str,
    pattern: Optional[str] = None,
    kind: Optional[str] = None,
    include_body: bool = False,
    language: Optional[str] = None,
    max_results: int = 200,
    _raw: bool = False,
) -> str:
    """Extract symbols from source files using tree-sitter AST parsing."""
    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err(missing_message())

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if target.is_dir():
        return _symbols_scan_directory(target, language, pattern, kind, max_results, _raw=_raw)

    # R45-C-02: chmod 000 bestand die Groessenpruefung (die statet nur) und
    # scheiterte erst in read_bytes als unbehandelter PermissionError.
    from .._limits import file_problem as _file_problem

    _read_problem = _file_problem(target)
    if _read_problem:
        return fmt_err(f"Cannot read {path}: {_read_problem}")

    # Single file
    lang_key = detect_language(str(target), language)
    if lang_key is None:
        from .path_hints import unsupported_language_error

        return fmt_err(unsupported_language_error(path, set(_EXT_TO_LANG.values())))
    # R26-15: Ein expliziter Override, den keine Query kennt ('py' statt 'python'),
    # lieferte bisher still eine leere Symbol-Liste mit "No symbols found".
    if _setup_query(lang_key) is None:
        # R26-21: nur Sprachen mit eigener Symbol-Query nennen — c und cpp stehen
        # in _EXT_TO_LANG, haben aber keine Query und wuerden in dieselbe Leere
        # fuehren, aus der die Meldung heraushelfen soll.
        from .symbol_queries import _SYMBOL_QUERIES

        return fmt_err(
            f"Unknown language '{lang_key}' for '{path}'. "
            f"Supported languages: {', '.join(sorted(_SYMBOL_QUERIES))}"
        )

    symbols, total_lines = _symbols_extract_single(target, lang_key, pattern, kind, include_body, max_results)
    return _format_symbols_output(str(target), symbols, total_lines, lang_key, _raw=_raw, pattern=pattern)


def _symbols_extract_single(
    target: Path, lang_key: str,
    pattern: Optional[str], kind: Optional[str], include_body: bool,
    max_results: Optional[int] = None,
) -> tuple:
    """Extract symbols from a single file with caching."""
    # Grosse Dateien gar nicht erst lesen: dieser Pfad hatte als einziger
    # keinen Groessendeckel und zog eine 300-MB-Datei komplett in den Speicher
    # (R8-13). R52-12: file_problem unterscheidet "too_large" von
    # "unreadable"/"not_regular" — vorher hiess auch eine chmod-000-Datei
    # "ueberschreitet MAX_FILE_BYTES".
    _problem = file_problem(target)
    if _problem is None and is_too_large(target):
        _problem = "too_large"
    if _problem:
        if _problem == "too_large":
            logger.warning(
                "symbols: %s ueberschreitet MAX_FILE_BYTES (%d) — uebersprungen",
                target, MAX_FILE_BYTES,
            )
        else:
            logger.warning("symbols: %s nicht lesbar (%s) — uebersprungen", target, _problem)
        return [], 0
    _st = target.stat()
    mtime = _st.st_mtime_ns
    cache_key = (f"{str(target)}|{mtime}|{_st.st_size}|{lang_key}|"
                 f"{pattern or ''}|{kind or ''}|{include_body}")

    _cached = _SYMBOL_CACHE.get(cache_key)
    if _cached is not None:
        symbols = _cached
        total_lines = target.read_bytes().count(b"\n") + 1
    else:
        source = target.read_bytes()
        total_lines = source.count(b"\n") + 1
        symbols = extract_symbols(
            source, lang_key,
            pattern_filter=pattern,
            kind_filter=kind,
            include_body=include_body,
        )
        _set_cache(cache_key, symbols)
    if max_results is not None and max_results > 0 and len(symbols) > max_results:
        symbols = symbols[:max_results or None]
    return symbols, total_lines


def _symbols_scan_directory(
    target: Path, language: Optional[str],
    pattern: Optional[str], kind: Optional[str],
    max_results: int = 200,
    _raw: bool = False,
) -> str:
    """Scan all supported files in a directory for symbols."""
    results = []
    all_symbols = []
    count = 0
    done = False
    # R55-09: der Scan brach bei max_results still ab (40 Dateien -> 2 Dateien,
    # status ok ohne truncated). Jetzt sichtbar als scan_truncated.
    hit_limit = False
    _skipped: list = []  # R52-09/25
    file_errors: list = []  # R52-12
    exts = {ext.lower() for ext in _EXT_TO_LANG}

    def _wanted(p):
        # R52-09: Endungsloser FIFO wird als Skipped gesehen, ``pipe.txt``
        # nicht; regulaere Dateien ohne Quell-Endung bleiben aussen vor.
        if p.suffix.lower() in exts:
            return True
        return p.suffix == "" and not p.is_file()

    # R52-09: eine Traversierung mit Endungsfilter statt einer je Endung —
    # sonst blieb ein endungsloser FIFO unsichtbar.
    for file_path in iter_source_files(target, "*", skipped=_skipped, predicate=_wanted):
        if done:
            break
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() not in exts:
            continue
        file_lang = detect_language(str(file_path), language)
        if file_lang is None:
            continue
        # R52-12: unlesbare regulaere Dateien (chmod 000, zu gross) zaehlen
        # statt sie still als "leer" zu behandeln.
        _problem = file_problem(file_path)
        if _problem:
            file_errors.append((str(file_path), _problem))
            logger.warning("symbols: %s uebersprungen (%s)", file_path, _problem)
            continue
        try:
            mtime = file_path.stat().st_mtime
        except OSError as exc:
            file_errors.append((str(file_path), f"unreadable: {exc}"))
            continue

        cache_key = f"{str(file_path)}|{mtime}|{file_lang}|{pattern or ''}|{kind or ''}|False"
        if cache_key in _SYMBOL_CACHE:
            syms = _SYMBOL_CACHE[cache_key]
            try:
                source = file_path.read_bytes()
            except OSError as exc:
                file_errors.append((str(file_path), f"unreadable: {exc}"))
                continue
        else:
            try:
                source = file_path.read_bytes()
            except OSError as exc:
                file_errors.append((str(file_path), f"unreadable: {exc}"))
                continue
            syms = extract_symbols(
                source, file_lang,
                pattern_filter=pattern,
                kind_filter=kind,
                include_body=False,
            )
            _set_cache(cache_key, syms)

        if not syms:
            continue

        # Apply max_results limit per batch of symbols
        if max_results > 0:
            available = max_results - count
            if available <= 0:
                done = True
                hit_limit = True
                break
            if len(syms) > available:
                syms = syms[:available]
                hit_limit = True

        results.append({
            "path": str(file_path),
            "language": file_lang,
            "total_lines": source.count(b"\n") + 1,
            "symbol_count": len(syms),
            "symbols": syms,
        })
        for s in syms:
            s["file"] = str(file_path)
            all_symbols.append(s)
        count += len(syms)

        if max_results > 0 and count >= max_results:
            done = True
            hit_limit = True
            break

    warnings = []
    if _skipped:
        warnings.append(
            f"{len(_skipped)} nicht-regulaere Datei(en) uebersprungen "
            "(FIFO/Socket/Device) — das Ergebnis ist NICHT vollstaendig."
        )
    if file_errors:
        warnings.append(
            f"{len(file_errors)} Datei(en) nicht lesbar uebersprungen — "
            "das Ergebnis ist NICHT vollstaendig."
        )

    def _with_status(payload: dict) -> dict:
        if _skipped:
            # R52-25: FIFOs sind not_regular, nicht "unreadable".
            payload["files_skipped"] = len(_skipped)
            payload["skipped"] = {"not_regular": len(_skipped)}
            payload["status"] = "partial"
        if file_errors:
            payload["file_errors"] = len(file_errors)
            payload["file_error_details"] = [f"{p}: {e}" for p, e in file_errors[:5]]
            payload["status"] = "partial"
        if hit_limit:
            payload["scan_truncated"] = True
            payload["truncated"] = {"reason": "max_results", "limit": max_results}
            payload["status"] = "partial"
            payload["hint"] = (
                f"max_results={max_results} erreicht — der Verzeichnis-Scan brach "
                "vorzeitig ab; raise max_results (0 = unendlich) oder filtere mit "
                "pattern/kind."
            )
        if warnings:
            payload["warning"] = " ".join(warnings)
        return payload

    if not results:
        return fmt_result(_with_status({
            "path": str(target),
            "message": "No symbols found in directory scan.",
            "supported_extensions": sorted(set(_EXT_TO_LANG.values())),
        }), raw=_raw)

    lines = [f"Directory: {target} ({len(results)} files with symbols)"]
    for r in results:
        lines.append(f"\n{r['path']} ({r['total_lines']} lines, {r['language']})")
        for sym in r["symbols"]:
            sig = sym["signature"]
            if len(sig) > 100:
                sig = sig[:97] + "..."
            lines.append(f"  L{sym['line']:>4d}  [{sym['kind']}] {sym['name']}  {sig}")

    return fmt_result(_with_status({
        "path": str(target),
        "file_count": len(results),
        "total_symbols": len(all_symbols),
        "results": results,
        "formatted": "\n".join(lines),
    }), raw=_raw)


# ---------------------------------------------------------------------------
# Schema definitions
# ---------------------------------------------------------------------------

CODE_SYMBOLS_SCHEMA = {
    "name": "code_symbols",
    "description": (
        "AST-powered symbol extraction — get a structured index of functions, classes, "
        "methods, interfaces, types, enums, structs, traits from any source file. "
        "Use this INSTEAD of read_file when you need to understand what a file contains "
        "(what functions exist, what classes define which methods, where things are). "
        "Returns line numbers, signatures, and symbol kinds. Pass a directory to index "
        "all files at once. Supports Python, TypeScript, TSX, JavaScript, Rust, Go, Java."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File or directory path to extract symbols from"},
            "pattern": {"type": "string", "description": "Fuzzy symbol name filter (optional, substring match)"},
            "kind": {
                "type": "string",
                "enum": ["all", "function", "class", "method", "interface", "type", "enum", "struct", "trait", "constant", "variable", "module"],
                "description": "Filter by symbol kind (default: all)",
            },
            "include_body": {"type": "boolean", "description": "Include function/method body text (default: false, only for single file)"},
            "language": {"type": "string", "description": "Override language auto-detection (e.g. 'python', 'typescript')"},
            "max_results": {"type": "integer", "description": "Maximum results to return (default: 200, use 0 for unlimited)"},
        },
        "required": ["path"],
    },
}


def _check_code_intel_reqs() -> bool:
    """Always return True so the tools are visible, but fail gracefully."""
    return True


# ---------------------------------------------------------------------------
# Register tools
# ---------------------------------------------------------------------------

try:
    from tools.registry import registry  # noqa: E402
except ImportError:
    registry = None  # Graceful degradation: skip registration


def _handle_code_symbols(args, **kw):
    return code_symbols_tool(
        path=args.get("path", ""),
        pattern=args.get("pattern"),
        kind=args.get("kind"),
        include_body=args.get("include_body", False),
        language=args.get("language"),
        max_results=args.get("max_results", 200),
        # _raw durchreichen: ohne das liefert der Handler ein rich-Panel und
        # programmatische Aufrufer (Scout, hooks) koennen json.loads nicht nutzen.
        _raw=bool(args.get("_raw", False)),
    )



__all__ = [
    'code_symbols_tool',
    'extract_symbols',
    '_format_symbols_output',
    '_symbols_extract_single',
    '_symbols_scan_directory',
    '_handle_code_symbols',
    'CODE_SYMBOLS_SCHEMA',
    '_check_code_intel_reqs',
]
