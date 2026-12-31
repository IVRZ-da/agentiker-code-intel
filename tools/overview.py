#!/usr/bin/env python3
"""tools/overview.py — Compact overview of symbols in a file or directory.

AST-powered tree view of symbols using tree-sitter queries.
Native module (not a re-export facade).
"""

from pathlib import Path
from typing import List, Optional

import json

from .._dep_hint import install_hint
from .._fmt import fmt_err, fmt_json, json_mode
from .._logging import setup_logger as _setup_code_intel_logger
from .._limits import MAX_FILE_BYTES, file_problem
from .base import (
    _EXT_TO_LANG,
    _classify_symbol_kind,
    _detect_if_method,
    _setup_query,
    detect_language,
)
from .base import iter_source_files

logger = _setup_code_intel_logger(__name__)

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

CODE_OVERVIEW_SCHEMA = {
    "name": "code_overview",
    "description": (
        "Get a compact overview of all symbols in a source file or directory. "
        "Shows a tree view with symbol names, kinds, line numbers, and "
        "hierarchy. More token-efficient than code_symbols or "
        "code_document_symbols for quick orientation. "
        "Use depth=0 for top-level only, depth=1 (default) for methods/fields, "
        "depth=2 for deeper nesting."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Absolute file or directory path.",
            },
            "depth": {
                "type": "integer",
                "description": (
                    "How deep to expand: 0 = top-level only, "
                    "1 (default) = include class members, "
                    "2 = include nested members."
                ),
                "default": 1,
            },
            "language": {
                "type": "string",
                "description": "Language override (auto-detected from extension).",
            },
            "max_files": {
                "type": "integer",
                "description": "Max. Dateien bei Verzeichnis-Scan (0 = alle).",
                "default": 200,
            },
        },
        "required": ["path"],
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_overview_tree(
    source: bytes,
    lang_key: str,
    depth: int = 1,
) -> List[dict]:
    """Build a hierarchy of symbols from source code.

    Returns a list of dicts with nesting via 'children' key.
    Each entry: {name, kind, line, end_line, signature, children}
    """
    from tree_sitter import QueryCursor as _QC

    setup = _setup_query(lang_key)
    if setup is None:
        return []
    parser, lang, query = setup

    from .._offsets import normalise_parser_source

    # R56-11: tree-sitter erhoeht Zeilen nur an ``\n``; CR-only-Quellen sonst
    # alle auf Zeile 1 (wie in symbols/symbols_extractor, R55-06).
    source = normalise_parser_source(source)
    tree = parser.parse(source)
    qc = _QC(query)
    source_lines = source.split(b"\n")

    top_level: List[dict] = []
    _seen: set[tuple] = set()

    for _pidx, caps in qc.matches(tree.root_node):
        name_nodes = caps.get("name", [])
        def_nodes = (
            caps.get("def")
            or caps.get("constant")
            or caps.get("field")
            or caps.get("arrow")
        )
        if not name_nodes or not def_nodes:
            continue

        name_node = name_nodes[0]
        def_node = def_nodes[0]

        try:
            name_text = name_node.text.decode("utf-8", errors="replace")
        except (UnicodeDecodeError, IndexError, AttributeError) as e:
            logger.debug("_extract_symbol_names: decoding name text: %s", e)
            continue

        start_line = def_node.start_point[0] + 1
        end_line = def_node.end_point[0] + 1
        sig_start = def_node.start_point[0]
        sig_end = min(def_node.end_point[0], sig_start + 2)
        signature = (
            b"\n".join(source_lines[sig_start:sig_end])
            .decode("utf-8", errors="replace")
            .strip()
        )
        # R26-03: name_node mitgeben, sonst entscheidet der Statement-Knoten und
        # 'const a = 1, f = () => 2' meldet alle Deklaratoren als function.
        kind = _classify_symbol_kind(def_node, name_node)
        kind = _detect_if_method(def_node, kind)

        entry = {
            "name": name_text,
            "kind": kind,
            "line": start_line,
            "end_line": end_line,
            "signature": signature,
            "children": [],
        }

        # Der TypeScript-Query matcht `export function f()` zweimal
        # (export_statement und function_declaration): dasselbe Symbol, gleiche
        # Zeile. Vorher stand jede Funktion doppelt im Ueberblick (R23-08).
        _key = (entry["name"], entry["line"], entry["kind"])
        if _key in _seen:
            continue
        _seen.add(_key)

        # Determine nesting level based on parent chain
        _parent = def_node.parent
        _depth = 0
        _is_nested = False
        while _parent and _depth < 10:
            if _parent.type in (
                "class_definition", "class_declaration",
                "block", "body", "declaration_list",
                "impl_item", "interface_declaration",
                "module_body", "program",
            ):
                pass  # structural parents
            _parent = _parent.parent
            _depth += 1

        # Simple heuristic: if parents include a class/impl, it's nested
        _p = def_node.parent
        _found_class = False
        while _p and _p.type != "program" and _p.type != "module":
            if _p.type in (
                "class_definition", "class_declaration",
                "impl_item", "interface_declaration",
                "decorated_definition",
            ):
                _found_class = True
                break
            _p = _p.parent

        if _found_class and depth > 0:
            # Add to last top-level symbol's children
            if top_level:
                top_level[-1]["children"].append(entry)
            else:
                top_level.append(entry)
        elif not _found_class:
            top_level.append(entry)
        # else: depth=0 and inside a class — skip (no children at depth=0)

    return top_level


def _format_overview_tree(
    path: str,
    symbols: List[dict],
    lang_key: str,
    total_lines: int,
    depth: int = 1,
) -> str:
    """Format the symbol tree as a compact string."""
    lines = []

    # Header
    p = Path(path)
    lang_display = lang_key or "unknown"
    lines.append(f"📄 {p.name} ({lang_display}, {total_lines} lines)")

    if not symbols:
        lines.append("  (no symbols found)")
        return "\n".join(lines)

    for i, sym in enumerate(symbols):
        is_last = i == len(symbols) - 1
        prefix = "└── " if is_last else "├── "
        _line_info = f"line {sym['line']}" + (
            f"-{sym['end_line']}" if sym['end_line'] != sym['line'] else ""
        )
        icon = {
            "function": "ƒ", "method": "ƒ", "class": "⊞",
            "interface": "⊟", "struct": "⊡", "enum": "⊡",
            "type": "τ", "variable": "v", "constant": "c",
            "module": "⊟", "trait": "τ", "impl": "⊞",
        }.get(sym["kind"], "•")
        lines.append(f"{prefix}{icon} {sym['kind']} {sym['name']} ({_line_info})")

        # Children (methods, fields)
        if sym["children"] and depth > 0:
            for j, child in enumerate(sym["children"]):
                is_last_child = j == len(sym["children"]) - 1
                c_prefix = "    " + ("└── " if is_last_child else "├── ")
                _c_line = f"line {child['line']}" + (
                    f"-{child['end_line']}" if child['end_line'] != child['line'] else ""
                )
                c_icon = {
                    "function": "ƒ", "method": "ƒ",
                    "class": "⊞", "field": "•",
                    "variable": "v", "constant": "c",
                }.get(child["kind"], "•")
                lines.append(f"{c_prefix}{c_icon} {child['kind']} {child['name']} ({_c_line})")

    text = "\n".join(lines)
    # t6: grosse Bäume kompakt: Variablen nicht einzeln auflisten, Budget ~4,4k,
    # Hinweis auf depth (vorher kürzte cap_output wild auf 80/24 Einträge).
    from .._limits import COMPACT_TRIGGER_CHARS, compact_overview_entries

    if len(text) <= COMPACT_TRIGGER_CHARS:
        return text
    entries, rest, omitted_vars = compact_overview_entries(symbols, depth)
    out = [f"📄 {p.name} ({lang_display}, {total_lines} lines, kompakt)"]
    out.extend(entries)
    if rest:
        out.append(f"  … {rest} weitere (depth=0|1|2 steuert die Tiefe)")
    if omitted_vars:
        out.append(
            f"  ({omitted_vars} Variablen nicht einzeln aufgelistet — "
            'code_search op="symbols" kind="variable" fuer alle)'
        )
    out.append("  Hinweis: depth=0|1|2 steuert die Tiefe (0 = nur Top-Level).")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


#: Verzeichnisse, die bei einem Projekt-Ueberblick nichts beitragen (R7-16).
_OVERVIEW_SKIP_DIRS = frozenset({
    "node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build",
    ".next", "target", "vendor", "coverage", ".pytest_cache",
})


def code_overview_tool(
    path: str,
    depth: int = 1,
    language: Optional[str] = None,
    max_files: int = 200,
) -> str:
    """Get a compact overview of symbols in a file or directory.

    Args:
        path: Absolute file or directory path.
        depth: How deep to expand (0=top-level, 1=members, 2=nested).
        language: Language override.

    Returns:
        Formatted overview string.

    """
    # R53-29: depth<0 war unvalidiert; `_build_overview_tree` behandelte -1
    # wie 0. Negativ ist ein Aufruferfehler, kein Shortcut.
    if isinstance(depth, int) and not isinstance(depth, bool) and depth < 0:
        return fmt_err(
            f"depth must be >= 0 (got {depth}) — negative depth is not a "
            "shortcut for unlimited."
        )
    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err(f"Tree-sitter not available. {install_hint()}")

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if target.is_dir():
        # Scan directory — mit Ausschluessen und Kappung. Vorher lief die
        # Rekursion ueber alles: 40k Dateien (inkl. node_modules) ergaben
        # 120 s und 2,17 MB Ausgabe (R7-16).
        results = []
        count = 0
        skipped_by_limit = 0
        for ext, lang_key in sorted(_EXT_TO_LANG.items(), key=lambda x: x[0]):
            for f in iter_source_files(target, f"*{ext}"):
                if not f.is_file() or f.is_symlink():
                    continue
                try:
                    rel_parts = f.relative_to(target).parts
                except ValueError:
                    continue
                if any(p in _OVERVIEW_SKIP_DIRS for p in rel_parts):
                    continue
                if max_files > 0 and count >= max_files:
                    skipped_by_limit += 1
                    continue
                overview = code_overview_tool(str(f), depth=depth, language=lang_key)
                results.append(overview)
                count += 1
        # format=json wurde hier ignoriert: der Agent bekam Panel-Prosa mit
        # Doppel-Newline-Joins (R8-04). Die Kind-Aufrufe liefern im JSON-Modus
        # bereits JSON-Strings, sie werden nur noch zusammengefuehrt.
        if json_mode():
            files: List[dict] = []
            for item in results:
                try:
                    files.append(json.loads(item))
                except (TypeError, ValueError):
                    files.append({"path": None, "error": item})
            # R45-C-09: `count` zaehlte nur die Dateien mit status=ok — bei 8
            # Dateien und einer Fehlerantwort stand oben `count: 7`, `status: ok`
            # und kein Hinweis auf den inneren Fehler.
            # t6 R2: kompaktierte Dateien (status=partial, compact=True) sind
            # KEINE Fehler — frueher landeten sie in failed_count/errors.
            _failed = [
                f for f in files
                if f.get("status") == "error" or f.get("error")
            ]
            payload = {
                "status": "partial" if _failed else "ok",
                "path": str(target),
                "count": len(files),
                "ok_count": len(files) - len(_failed),
                "failed_count": len(_failed),
                "skipped_by_limit": skipped_by_limit,
                "files": files,
            }
            if _failed:
                payload["errors"] = [
                    {"path": f.get("path"), "error": f.get("error")}
                    for f in _failed[:20]
                ]
                payload["hint"] = (
                    "Einzelne Dateien konnten nicht gelesen/geparst werden — "
                    "`errors` nennt sie."
                )
            return fmt_json(payload)

        if skipped_by_limit:
            results.append(
                f"[gekappt: {skipped_by_limit} weitere Dateien nicht aufgenommen "
                f"(max_files={max_files}). Engeren Pfad waehlen oder max_files erhoehen.]"
            )
        return "\n\n".join(results) if results else "No supported files found."

    # Single file
    lang_key = detect_language(str(target), language)
    if lang_key is None:
        # R18-01: vorher fmt_ok — die Antwort trug status=ok UND ein error-Feld,
        # sodass Clients die nicht analysierbare Datei fuer erfolgreich hielten.
        from .path_hints import unsupported_language_error

        return fmt_err(
            unsupported_language_error(path, set(_EXT_TO_LANG.values())),
        )

    # R37-07: ``is_too_large`` beantwortete auch FIFO/Socket/Device mit True und
    # dieser Zweig meldete dann "0.0 MB — over MAX_FILE_BYTES (5 MB)". Die
    # Ursache (kein regulaeres File) ist eine andere und muss so heissen.
    problem = file_problem(target)
    if problem == "not_regular":
        return fmt_err(
            f"Not a regular file (FIFO, socket or device): {target}. "
            "Nothing was read — this is NOT an empty file.",
            title="⚠️ Not a regular file",
        )
    if problem == "unreadable":
        return fmt_err(f"Cannot stat/read file: {target}")
    if problem == "too_large":
        # Vorher las dieser Pfad eine 5,5-MB-Datei komplett ein, waehrend
        # symbols/complexity sie uebersprangen (R10-6) — drei Antworten auf
        # dieselbe Datei.
        size_mb = target.stat().st_size / 1_000_000
        return fmt_err(
            f"{target} is {size_mb:.1f} MB — over MAX_FILE_BYTES "
            f"({MAX_FILE_BYTES / 1_000_000:.0f} MB). Nothing was parsed; "
            f"this is NOT an empty file.",
            title="⚠️ File skipped (too large)",
        )

    try:
        source = target.read_bytes()
        from .._offsets import normalise_parser_source

        # R56-11: Zeilenzahl und Parse gegen die LF-Form (CR-only hatte
        # total_lines=1 und alle Symbole auf Zeile 1).
        parse_source = normalise_parser_source(source)
        total_lines = 0 if not source else parse_source.count(b"\n") + 1
    except (OSError, IOError) as e:
        return fmt_err(f"Cannot read file: {e}")

    symbols = _build_overview_tree(parse_source, lang_key, depth=depth)
    if json_mode():
        # Der Baum ist eine Anzeigeform; Agenten brauchen die Symbole selbst.
        payload = {
            "status": "ok",
            "path": str(target),
            "language": lang_key,
            "total_lines": total_lines,
            "depth": depth,
            "symbols": symbols,
        }
        if total_lines == 0:
            payload["message"] = "File is empty (0 bytes)."
        else:
            try:
                from .symbols import source_has_syntax_errors

                if source_has_syntax_errors(str(target), lang_key):
                    payload["syntax_errors"] = True
                    payload["hint"] = (
                        "The parser found syntax errors — the symbol tree may be "
                        "partial or invented. Read the file before trusting it."
                    )
            except Exception:  # noqa: BLE001
                pass
        from .._limits import COMPACT_TRIGGER_CHARS, compact_overview_entries, json_size

        if json_size(payload) > COMPACT_TRIGGER_CHARS:
            entries, rest, omitted_vars = compact_overview_entries(symbols, depth)
            compact_payload = {
                "status": "partial" if rest else "ok",
                "path": str(target),
                "language": lang_key,
                "total_lines": total_lines,
                "depth": depth,
                "compact": True,
                "symbols": entries,
                "symbol_count": len(entries),
                "omitted_variables": omitted_vars,
            }
            # t6 R2: Syntax-Warnung des Original-Payloads erhalten und mit dem
            # Kompakt-/depth-Hinweis zusammenfuehren (nicht ersetzen).
            for key in ("syntax_errors", "syntax_error", "message"):
                if key in payload:
                    compact_payload[key] = payload[key]
            hint = (
                "kompakt: Variablen nicht einzeln aufgelistet; depth=0|1|2 "
                "steuert die Tiefe (0 = nur Top-Level), language= erzwingt die Sprache."
            )
            if payload.get("syntax_errors") and payload.get("hint"):
                hint += " " + str(payload["hint"])
            if rest:
                compact_payload["truncated"] = {
                    "dropped": rest,
                    "of": len(entries) + rest,
                    "reason": "compact_budget",
                    "hint": "depth=0|1|2 oder language= schraenkt ein",
                }
                hint += f" {rest} weitere Eintraege — depth=0|1|2."
            compact_payload["hint"] = hint
            return fmt_json(compact_payload)
        return fmt_json(payload)
    return _format_overview_tree(str(target), symbols, lang_key, total_lines, depth=depth)


def _handle_code_overview(args, **kw):
    return code_overview_tool(
        path=args.get("path", ""),
        depth=int(args.get("depth", 1)),
        language=args.get("language"),
        max_files=int(args.get("max_files", 200)),
    )


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

__all__ = [
    "CODE_OVERVIEW_SCHEMA",
    "code_overview_tool",
    "_handle_code_overview",
    "_build_overview_tree",
    "_format_overview_tree",
]
