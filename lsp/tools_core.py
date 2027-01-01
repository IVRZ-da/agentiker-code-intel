"""lsp/core.py — extracted from lsp/tools.py."""
# ruff: noqa: E402, F401, F405
from __future__ import annotations

import json as _json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .._fmt import fmt_err, fmt_json, fmt_ok, fmt_result, json_mode
from .._limits import directory_message
from ._uris import path_to_uri
from .bridge import (
    LSPBridge,
    _cached_read_lines,
    _detect_language_for_lsp,
    _find_workspace_root,
    _location_to_dict,
    _read_context_lines,
    get_lsp_manager,
    logger,
)


def _with_lsp_note(payload: str, bridge: Any) -> str:
    """Haengt einen LSP-Fehlschlag an ein Fallback-Ergebnis (R8-10).

    Im Nicht-strict-Pfad gibt die Bridge bei Timeout/Prozess-Tod ``None``
    zurueck, die Aufrufer machen daraus eine leere Liste — das Ergebnis sieht
    aus wie "nichts gefunden". Hier wird der gemerkte Fehlschlag sichtbar
    gemacht, statt ihn zu verschweigen.

    Nur **frische** Fehlschlaege (10 s) zaehlen: vorher trug ein sauberes
    "0 Treffer" bis zu zwei Minuten lang den Timeout einer frueheren Anfrage
    und die Aufforderung, zu wiederholen (R10-A11).
    """
    if bridge is None:
        return payload
    try:
        # R49-B-17: `definition` meldete bei einem 15-s-Timeout gar keinen
        # Fehlschlag. Ein Timeout-Fenster von 10 s lag zu knapp daneben —
        # 30 s deckt den 15-s-Timeout samt Nachlauf ab.
        note = bridge.last_failure(max_age=30.0)
    except Exception:  # noqa: BLE001 — Diagnose darf nie den Tool-Call kippen
        return payload
    if not note:
        return payload
    try:
        data = _json.loads(payload)
    except (TypeError, ValueError):
        return payload
    if not isinstance(data, dict):
        return payload
    data["method"] = "ast-fallback"
    data["lsp_error"] = note
    # R42-P2-03: "retry" ist bei einer fehlenden Methode die falsche Empfehlung —
    # der Server wird sie beim zweiten Versuch genauso wenig koennen.
    if note.get("kind") == "unsupported_method":
        data["hint"] = (
            f"LSP server does not implement the method ({note.get('message')}) — "
            "the fallback result is all there is; asking again will not change it"
        )
    else:
        data["hint"] = (
            f"LSP request failed ({note.get('kind')}): {note.get('message')} — "
            "the fallback result may be incomplete; retry before trusting it"
        )
    try:
        return _json.dumps(data, ensure_ascii=False)
    except (TypeError, ValueError):
        return payload


def code_definition_tool(
    path: str,
    line: int,
    character: Optional[int] = None,
    language: Optional[str] = None,
) -> str:
    """Go to definition: find where a symbol is defined.

    Uses LSP (pyright/pylsp) for Python files with automatic fallback
    to AST-based search if the server is unavailable.

    Args:
        path: Absolute file path.
        line: 1-based line number (where the symbol reference is).
        character: 1-based column (optional, will auto-detect the identifier).
        language: Language override (default: auto-detect from extension).

    Returns:
        JSON with definition locations.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if (problem := lsp_arg_problem("definition", path=str(target),
                                   line=line, character=character)) is not None:
        return problem

    lang = language or _detect_language_for_lsp(str(target))
    lsp_line = int(line) - 1  # Convert to 0-based (cast: Hermes may pass str)

    # Auto-detect character position if not provided
    if character is None:
        character = _auto_detect_identifier_column(str(target), lsp_line)
    lsp_char = max(0, resolve_character(str(target), lsp_line, character) - 1)

    logger.info("code_definition_tool: %s:%d:%s lang=%s", path, line, character or "auto", lang)

    # Try LSP first
    manager = get_lsp_manager()
    lsp_bridge = None  # fuer die Fehlschlag-Notiz im Fallback (R8-10)
    if lang:
        bridge = manager.get_bridge(lang, str(target))
        lsp_bridge = bridge
        if bridge is None:
            logger.warning("code_definition: no LSP bridge for lang=%s file=%s", lang, path)
        elif not bridge.ensure_initialized():
            logger.warning("code_definition: LSP bridge failed to initialize (server=%s)", bridge.command)
        else:
            logger.debug("code_definition: using LSP bridge: %s (rootUri=%s)", bridge.command, bridge.root_uri)
            locations = bridge.goto_definition(str(target), lsp_line, lsp_char)
            if locations:
                logger.info("code_definition: LSP returned %d locations", len(locations))
                defs = [_location_to_dict(loc) for loc in locations]
                return fmt_ok({
                    "path": str(target),
                    "query": {"line": line, "character": character},
                    "method": "lsp",
                    "lsp_server": bridge.command,
                    "definition_count": len(defs),
                    "definitions": defs,
                    "formatted": _format_definitions(defs),
                })
            else:
                logger.info("code_definition: LSP returned 0 locations, falling back to AST")

    # Fallback: AST-based definition search
    logger.debug("code_definition: using AST fallback")
    return _with_lsp_note(
        _ast_fallback_definition(str(target), line, character, lang), lsp_bridge
    )


def code_highlight_tool(
    path: str,
    line: int,
    character: Optional[int] = None,
    language: Optional[str] = None,
) -> str:
    """Find ALL occurrences of a symbol in the current file (file-local).

    Faster than code_references when you only need file-local matches.
    Returns ranges with kind (1=text, 2=read, 3=write) and surrounding context.

    Args:
        path: Absolute file path.
        line: 1-based line number.
        character: 1-based column (optional, will auto-detect the identifier).
        language: Language override (default: auto-detect from extension).

    Returns:
        JSON with highlight locations.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if (_dirm := directory_message(str(target))) is not None:
        return fmt_err(_dirm)  # R57-05

    if (problem := lsp_arg_problem("highlight", path=str(target),
                                   line=line, character=character)) is not None:
        return problem

    lang = language or _detect_language_for_lsp(str(target))
    lsp_line = int(line) - 1  # Convert to 0-based (cast: Hermes may pass str)

    # Auto-detect character position if not provided
    if character is None:
        character = _auto_detect_identifier_column(str(target), lsp_line)
    lsp_char = max(0, resolve_character(str(target), lsp_line, character) - 1)

    logger.info("code_highlight_tool: %s:%d:%s lang=%s", path, line, character, lang)

    # Try LSP first
    manager = get_lsp_manager()
    if lang:
        bridge = manager.get_bridge(lang, str(target))
        if bridge is None:
            logger.warning("code_highlight: no LSP bridge for lang=%s file=%s", lang, path)
        elif not bridge.ensure_initialized():
            logger.warning("code_highlight: LSP bridge failed to initialize (server=%s)", bridge.command)
        else:
            logger.debug("code_highlight: using LSP bridge: %s (rootUri=%s)", bridge.command, bridge.root_uri)
            highlights = bridge.document_highlight(str(target), lsp_line, lsp_char)
            if highlights:
                logger.info("code_highlight: LSP returned %d highlights", len(highlights))
                # Format highlights with context
                formatted = []
                for h in highlights:
                    rng = h.get("range", {})
                    start = rng.get("start", {})
                    end = rng.get("end", {})
                    hl_line = start.get("line", 0)
                    context_lines = _read_context_lines(str(target), hl_line, context=2)
                    # R17-21: ``context_lines[1]`` ist nur die Trefferzeile, wenn
                    # mindestens zwei Zeilen davor existieren. In den ersten
                    # beiden Dateizeilen (und bei kurzen Fenstern) stand dort
                    # eine Nachbarzeile — der Text gehoerte zu einer anderen
                    # Zeile als ``line``. Direkt auf die Trefferzeile zugreifen.
                    src_lines = _cached_read_lines(str(target))
                    text = (
                        src_lines[hl_line].strip()[:200]
                        if 0 <= hl_line < len(src_lines) else ""
                    )
                    fmt = {
                        "line": hl_line + 1,
                        "start_column": start.get("character", 0) + 1,
                        "end_line": end.get("line", 0) + 1,
                        "end_column": end.get("character", 0) + 1,
                        "kind": h.get("kind", 0),
                        "kind_label": {1: "text", 2: "read", 3: "write"}.get(h.get("kind", 0), "unknown"),
                        "text": text,
                        "context": context_lines,
                    }
                    formatted.append(fmt)

                return fmt_ok({
                    "path": str(target),
                    "query": {"line": line, "character": character},
                    "method": "lsp",
                    "lsp_server": bridge.command,
                    "highlight_count": len(formatted),
                    "highlights": formatted,
                })

    # No LSP — documentHighlight has no AST fallback (it's LSP-only)
    return fmt_ok({
        "path": str(target),
        "query": {"line": line, "character": character},
        "method": "none",
        "highlight_count": 0,
        "highlights": [],
        "note": "documentHighlight requires LSP — no AST fallback available",
    })


def code_inlay_hints_tool(
    path: str,
    start_line: int = 1,
    end_line: int = 0,
) -> str:
    """Get inferred type hints (inlay hints) for a code range.

    Shows types for variables, parameters, and return values inline.
    Like VSCode's type hints but accessible from the terminal.

    Args:
        path: Absolute file path.
        start_line: 1-based start line (default: 1).
        end_line: 1-based end line (default: 0 = full file).

    Returns:
        JSON with inlay hints.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        # R35-L9: hier stand die Sprach-Meldung — Pfad und Sprache waren vertauscht.
        return fmt_err(f"Path not found: {path}")

    if (_dirm := directory_message(str(target))) is not None:
        return fmt_err(_dirm)  # R57-05

    if (problem := lsp_arg_problem("inlay_hints", path=str(target),
                                   start_line=start_line, end_line=end_line)) is not None:
        return problem

    lang = _detect_language_for_lsp(str(target))
    if not lang:
        return fmt_err("Could not auto-detect language")

    logger.info("code_inlay_hints_tool: %s lines=%d-%d lang=%s", path, start_line, end_line or "EOF", lang)

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        # R35-L9: ... und hier die Pfad-Meldung, obwohl der Pfad existiert.
        return fmt_err(f"No LSP server available for {lang}: {bridge.command if bridge else 'none'}")

    hints = bridge.inlay_hints(str(target), start_line=start_line, end_line=end_line)
    if not hints:
        return fmt_ok({
            "path": str(target),
            "range": {"start_line": start_line, "end_line": end_line},
            "hint_count": 0,
            "hints": [],
            "note": "No inlay hints returned (LSP server may not support textDocument/inlayHint)",
        })

    # Format hints
    formatted = []
    for h in hints:
        pos = h.get("position", {})
        label_parts = h.get("label", [])
        # label can be a string or an array of InlayHintLabelPart
        if isinstance(label_parts, list):
            label = "".join(p.get("value", str(p)) for p in label_parts)
        else:
            label = str(label_parts)
        formatted.append({
            "line": pos.get("line", 0) + 1,
            "column": pos.get("character", 0) + 1,
            "label": label[:200],
            "kind": h.get("kind", 0),
            "kind_label": {1: "type", 2: "parameter"}.get(h.get("kind", 0), "unknown"),
        })

    return fmt_ok({
        "path": str(target),
        "range": {"start_line": start_line, "end_line": end_line},
        "method": "lsp",
        "lsp_server": bridge.command,
        "hint_count": len(formatted),
        "hints": formatted,
    })


def code_document_symbols_tool(
    path: str,
    language: Optional[str] = None,
) -> str:
    """Get all symbols in a file via LSP textDocument/documentSymbol.

    Returns functions, classes, variables, constants, type aliases, and
    other symbols with their hierarchy (children nesting). Supplements the
    AST-based code_symbols with LSP-level information including constants,
    type aliases, and proper nesting that pure AST parsing may miss.

    Args:
        path: Absolute file path.
        language: Language override (default: auto-detect from extension).

    Returns:
        JSON with document symbols tree.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if (_dirm := directory_message(str(target))) is not None:
        return fmt_err(_dirm)  # R57-05

    lang = language or _detect_language_for_lsp(str(target))
    if not lang:
        return fmt_err("Could not auto-detect language")

    logger.info("code_document_symbols_tool: %s lang=%s", path, lang)

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        return fmt_err(f"No LSP bridge available for {lang}")

    symbols = bridge.document_symbols(str(target))
    if not symbols:
        return fmt_ok({
            "path": str(target),
            "method": "lsp",
            "lsp_server": bridge.command,
            "symbol_count": 0,
            "symbols": [],
            "note": "No document symbols returned (LSP server may not support textDocument/documentSymbol)",
        })

    # Format with kind names for readability
    _SYMBOL_KIND_NAMES = {
        1: "file", 2: "module", 3: "namespace", 4: "package", 5: "class",
        6: "method", 7: "property", 8: "field", 9: "constructor", 10: "enum",
        11: "interface", 12: "function", 13: "variable", 14: "constant",
        15: "string", 16: "number", 17: "boolean", 18: "array", 19: "object",
        20: "key", 21: "null", 22: "enumMember", 23: "struct", 24: "event",
        25: "operator", 26: "typeParameter",
    }

    def _format_symbol(sym: dict, depth: int = 0) -> dict:
        """Recursively format a DocumentSymbol with kind name."""
        kind_val = sym.get("kind", 0)
        rng = sym.get("selectionRange", {})
        start = rng.get("start", {}) if rng else {}
        # R55-06: pylsp antwortet mit SymbolInformation (``location.range``)
        # statt DocumentSymbol (``selectionRange``); vorher stand jedes
        # Symbol auf Zeile 1 (start.get("line", 0) + 1 mit leerem rng).
        if not start:
            loc_range = (sym.get("location") or {}).get("range") or {}
            start = loc_range.get("start", {}) if isinstance(loc_range, dict) else {}
        formatted_sym = {
            "name": sym.get("name", ""),
            "kind": kind_val,
            "kind_name": _SYMBOL_KIND_NAMES.get(kind_val, "unknown"),
            "detail": sym.get("detail", ""),
            "line": start.get("line", 0) + 1,
        }
        children = sym.get("children")
        if children:
            formatted_sym["children"] = [
                _format_symbol(c, depth + 1) for c in children
            ]
            formatted_sym["child_count"] = len(children)
        return formatted_sym

    formatted = [_format_symbol(s) for s in symbols]

    return fmt_ok({
        "path": str(target),
        "method": "lsp",
        "lsp_server": bridge.command,
        "symbol_count": len(formatted),
        "symbols": formatted,
    })


def code_references_tool(
    path: str,
    line: int,
    character: Optional[int] = None,
    language: Optional[str] = None,
    include_declaration: bool = True,
    group_by_file: bool = False,
    max_results: int = 0,
    _raw: bool = False,
    lsp_first: bool = True,
) -> str:
    """Find all references to a symbol across the project.

    Uses LSP (pyright/pylsp) for Python files with automatic fallback
    to AST-based search if the server is unavailable.

    Args:
        path: Absolute file path.
        line: 1-based line number (where the symbol is).
        character: 1-based column (optional, will auto-detect the identifier).
        language: Language override (default: auto-detect from extension).
        include_declaration: Include the symbol's own declaration (default: True).
        group_by_file: Return references grouped by file instead of a flat list (default: False).
            Reduces token usage for large codebases.
        max_results: Maximum references to return (default: 0 = unlimited).

    Returns:
        JSON with reference locations.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if (problem := lsp_arg_problem("references", path=str(target),
                                   line=line, character=character)) is not None:
        return problem

    lang = language or _detect_language_for_lsp(str(target))
    lsp_line = int(line) - 1  # Convert to 0-based (cast: Hermes may pass str)

    # Auto-detect character position if not provided
    if character is None:
        character = _auto_detect_identifier_column(str(target), lsp_line)
    lsp_char = max(0, resolve_character(str(target), lsp_line, character) - 1)

    logger.info("code_references_tool: %s:%d:%s lang=%s includeDecl=%s",
        path, line, character, lang, include_declaration)

    # Try LSP first
    manager = get_lsp_manager()
    lsp_bridge = None  # fuer die Fehlschlag-Notiz im Fallback (R8-10)
    # R42-P3-B8: Aufrufer, die die Bridge schon befragt haben (capsule,
    # call-hierarchy-Fallback), fragten sie hier ein zweites Mal.
    if lsp_first and lang:
        bridge = manager.get_bridge(lang, str(target))
        lsp_bridge = bridge
        if bridge is None:
            logger.warning("code_references: no LSP bridge for lang=%s file=%s", lang, path)
        elif not bridge.ensure_initialized():
            logger.warning("code_references: LSP bridge failed to initialize (server=%s)", bridge.command)
        else:
            logger.debug("code_references: using LSP bridge: %s (rootUri=%s)", bridge.command, bridge.root_uri)
            locations = bridge.find_references(
                str(target), lsp_line, lsp_char, include_declaration
            )
            if locations:
                logger.info("code_references: LSP returned %d locations", len(locations))
                refs = [_location_to_dict(loc) for loc in locations]
                # R37-08: den Deckel sichtbar machen. Vorher lieferte
                # max_results=1 eine von sieben Referenzen ohne total/truncated —
                # der Agent hielt 1 fuer die Gesamtzahl.
                total_refs = len(refs)
                truncated = None
                if max_results > 0 and total_refs > max_results:
                    truncated = {
                        "dropped": total_refs - max_results,
                        "of": total_refs,
                        "hint": "Raise max_results to see the rest.",
                    }
                    refs = refs[:max_results or None]
                # Group by file
                by_file: Dict[str, List[dict]] = {}
                for r in refs:
                    by_file.setdefault(r["file"], []).append(r)

                if not group_by_file:
                    payload = {
                        "path": str(target),
                        "query": {"line": line, "character": character},
                        "method": "lsp",
                        "lsp_server": bridge.command,
                        "reference_count": len(refs),
                        "total_references": total_refs,
                        "files_affected": len(by_file),
                        "references": refs,
                        "by_file": by_file,
                        "formatted": _format_references(refs, by_file),
                    }
                    if truncated:
                        payload["truncated"] = truncated
                    return fmt_result(payload, raw=_raw)
                # Compact group-by-file mode (token-saving)
                compact_by_file = {
                    f: [{"line": r["line"], "column": r.get("column"), "text": r.get("text", "")[:80]}
                         for r in file_refs]
                    for f, file_refs in sorted(by_file.items())
                }
                compact_payload = {
                    "path": str(target),
                    "query": {"line": line, "character": character},
                    "method": "lsp",
                    "lsp_server": bridge.command,
                    "reference_count": len(refs),
                    "total_references": total_refs,
                    "files_affected": len(by_file),
                    "by_file": compact_by_file,
                    "formatted": _format_references(refs, by_file),
                }
                if truncated:
                    compact_payload["truncated"] = truncated
                return fmt_result(compact_payload, raw=_raw)
            else:
                logger.info("code_references: LSP returned 0 locations, falling back to AST")

    # Fallback: AST-based references search
    logger.debug("code_references: using AST fallback")
    return _with_lsp_note(
        _ast_fallback_references(
            str(target), line, character, lang,
            include_declaration=include_declaration, max_results=max_results,
        ), lsp_bridge
    )


def _wait_for_cached_diagnostics(
    bridge: Any, target: str, timeout: float = 1.5
) -> Optional[List[dict]]:
    """Warte kurz auf die push-Notification ``textDocument/publishDiagnostics``.

    Der Server sendet sie asynchron nach dem didOpen; ``_wait_for_document_ready``
    ist nur ein fester sleep und reichte live nicht (Cache war ``None``, obwohl
    pylsp kurze Zeit spaeter 0 Diagnostics pusht — gemessen 2026-12-19).
    Nur echte Bridges haben ``_diagnostics_cache``; Test-Fakes warten nicht.
    """
    cached = bridge.get_cached_diagnostics(target)
    if cached is not None:
        return cached
    if not hasattr(bridge, "_diagnostics_cache"):
        return None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.05)
        cached = bridge.get_cached_diagnostics(target)
        if cached is not None:
            return cached
    return None


def code_diagnostics_tool(
    path: str,
    language: Optional[str] = None,
    _raw: bool = False,
) -> str:
    """Fetch LSP diagnostics (errors, warnings, info) for a file.

    Falls back to lightweight AST heuristic if no LSP server is available.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    lang = language or _detect_language_for_lsp(str(target))
    diagnostics: list[dict] = []
    bridge: Optional[Any] = None
    # R35-L8: ``[]`` vom Server heisst "keine Probleme"; ``None`` heisst
    # "keine Antwort". Vorher pruefte der Code ``if cached:`` und behandelte
    # beides gleich — die Antwort war dann 0 Fehler MIT dem Warnhinweis
    # "LSP server unavailable", also nicht von "nicht geprueft" zu trennen.
    lsp_answered = False

    manager = get_lsp_manager()
    if lang:
        bridge = manager.get_bridge(lang, str(target))
        if bridge and bridge.ensure_initialized():
            # Open the document first so the LSP server sends publishDiagnostics
            bridge.open_document(str(target))
            bridge._wait_for_document_ready(is_first_request=True)

            # Try cached LSP diagnostics (populated by textDocument/publishDiagnostics)
            cached = _wait_for_cached_diagnostics(bridge, str(target))
            if cached is not None:
                diagnostics = cached
                lsp_answered = True
                logger.info("code_diagnostics: got %d cached diagnostics for %s", len(cached), str(target))

    diagnostics, pulled, lsp_rpc_error = _pull_lsp_diagnostics(diagnostics, bridge, str(target))
    # R41-F1: ein leeres Pull-Ergebnis ({"items": []}) ist eine Antwort, keine
    # fehlende — ohne dieses Flag fiel eine saubere Datei in die AST-Heuristik,
    # die dann "possibly unused import" erfand.
    lsp_answered = lsp_answered or pulled

    # TS/JS: typescript-language-server liefert weder Pull (-32601) noch Push
    # (kein publishDiagnostics) — stattdessen der echte Typechecker, bevor die
    # erfundene "Possibly unused import"-Heuristik rausgeht.
    tsc_used = False
    if lang and is_tsjs(lang) and not (diagnostics or lsp_answered):
        _tsc = _tsc_diagnostics(str(target))
        if _tsc is not None:
            diagnostics = _tsc
            tsc_used = True
            lsp_answered = True

    if diagnostics or lsp_answered:
        # R35-L16: LSP-Ranges sind 0-basiert — im Payload gilt 1-basiert.
        diagnostics = one_based_diagnostics(diagnostics)
        summary = {
            "path": str(target),
            "method": "tsc" if tsc_used else "lsp",
            "lsp_server": bridge.command if bridge else None,
            "diagnostic_count": len(diagnostics),
            "errors": len([d for d in diagnostics if d.get("severity", 1) == 1]),
            "warnings": len([d for d in diagnostics if d.get("severity", 2) == 2]),
            "diagnostics": diagnostics[:20],  # Cap to avoid token bloat
        }
        # R41-F6: der Deckel war unsichtbar (count 25, Liste 20, kein Hinweis).
        if len(diagnostics) > 20:
            summary["truncated"] = {"dropped": len(diagnostics) - 20, "of": len(diagnostics)}
        return fmt_result(summary, raw=_raw)

    # Fallback: AST heuristic
    logger.debug("code_diagnostics: using AST fallback")
    return _with_lsp_note(
        _ast_fallback_diagnostics(str(target), lang, lsp_rpc_error=lsp_rpc_error), bridge
    )



def _pull_lsp_diagnostics(diagnostics: list, bridge, target: str) -> tuple:
    """Try LSP 3.17+ diagnostic pull.

    Rueckgabe ``(diagnostics, answered, rpc_error)``. ``answered`` ist True, sobald
    der Server geantwortet hat — auch mit ``{"items": []}``: das ist eine gueltige
    Null-Diagnose, keine fehlende Antwort (R41-F1). ``rpc_error`` traegt die
    JSON-RPC-Antwort, wenn der Server die Methode ablehnt (R42-P2-03): dann ist
    er erreichbar und die Meldung "server unavailable" schlicht falsch.
    """
    if diagnostics or not bridge or not bridge.ensure_initialized():
        return diagnostics, bool(diagnostics), None
    try:
        resp = bridge._send_request("textDocument/diagnostic", {
            "textDocument": {"uri": path_to_uri(target)},
            "identifier": "code_intel",
            "previousResultId": None,
        }, timeout=10, strict=True)
        if resp is not None and "items" in resp:
            diagnostics = resp["items"]
            logger.info("code_diagnostics: LSP pull returned %d items", len(diagnostics))
            return diagnostics, True, None
    except Exception as exc:
        logger.debug("textDocument/diagnostic not supported by %s: %s", bridge.command, exc)
        code = getattr(exc, "code", None)
        if code is not None:
            return diagnostics, False, {
                "code": code,
                "message": str(getattr(exc, "message", exc)),
                "method": "textDocument/diagnostic",
                "server": getattr(bridge, "command", None),
            }
    return diagnostics, False, None


def _resolve_target_and_lang(
    path: str, line: int, character: Optional[int] = None, language: Optional[str] = None,
):
    """Resolve path, detect language, auto-detect identifier column.

    Returns ``(target: Path | None, lang: str | None, col_or_error: int | str)``.
    On failure ``target`` is ``None`` and ``col_or_error`` holds the error JSON string.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return None, None, fmt_err(f"Path not found: {path}")
    lang = language or _detect_language_for_lsp(str(target))
    character_resolved = character
    if character_resolved is None:
        # R40-B02: _auto_detect_identifier_column erwartet eine 0-basierte
        # Zeile; hier stand die 1-basierte `line` — die Spalte stammte damit
        # aus der Folgezeile (gemessen: col=1 statt 5).
        character_resolved = _auto_detect_identifier_column(str(target), line - 1)
    col = character_resolved if character_resolved is not None else 1
    return target, lang, col




# ── Re-exports from extracted modules ───────────────────────
from .call_hierarchy import (  # noqa: F401
    CODE_CALL_HIERARCHY_SCHEMA,
    CODE_CALLEES_SCHEMA,
    CODE_CALLERS_SCHEMA,
    _fallback_reference_callers,
    _try_lsp_callers,
    code_call_hierarchy_tool,
    code_callees_tool,
    code_callers_tool,
)


def _import_detect_language():
    """Delegate to heuristics for test compat (tests patch tools_core._import_detect_language)."""
    from .heuristics import _import_detect_language as _idl
    return _idl()


# ── Schemas ──────────────────────────────────────────────
CODE_HIGHLIGHT_SCHEMA = {
    "name": "code_highlight",
    "description": "Find all occurrences of a symbol in the current file. Faster than code_references for file-local matches.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path"},
            "line": {"type": "integer", "description": "1-based line number"},
            "character": {"type": "integer", "description": "1-based column (auto-detected if omitted)"},
            # R10-B8: der Handler liest `language` (LSP-Bridge-Lookup), das
            # Schema nannte es nicht — ein strikter Client konnte die
            # Sprachwahl nicht treffen und die Antwort meldete das Feld als
            # "does not read", obwohl es wirkt.
            "language": {"type": "string", "description": "Language override. Auto-detected from extension."},
        },
        "required": ["path", "line"],
    },
}

CODE_INLAY_HINTS_SCHEMA = {
    "name": "code_inlay_hints",
    "description": "Get inferred type hints (inlay hints) for a code range. "
                   "Shows types for variables, parameters, and return values inline. "
                   "Like VSCode's type hints but accessible from the terminal.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path"},
            "start_line": {"type": "integer", "description": "1-based start line (default: 1)"},
            "end_line": {"type": "integer", "description": "1-based end line (default: 0 = full file)"},
        },
        "required": ["path"],
    },
}

CODE_TYPE_HIERARCHY_SCHEMA = {
    "name": "code_type_hierarchy",
    "description": "Find type hierarchy — supertypes and subtypes for a symbol."
                   "(child types). Uses LSP typeHierarchy when available (Java, C#, Swift), "
                   "falls back to AST-based analysis for Python/TypeScript.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path"},
            "line": {"type": "integer", "description": "1-based line number"},
            "character": {"type": "integer", "description": "1-based column (auto-detected if omitted)"},
            "direction": {"type": "string", "enum": ["supertypes", "subtypes", "both"], "description": "Direction of hierarchy (default: both)"},
            "language": {"type": "string", "description": "Language override"},
        },
        "required": ["path", "line"],
    },
}

CODE_DOCUMENT_SYMBOLS_SCHEMA = {
    "name": "code_document_symbols",
    "description": "Get ALL symbols in a file via LSP — functions, classes, variables, types."
                   "constants, type aliases, and nested hierarchy. Supplements the AST-based code_symbols with "
                   "LSP-level information including constants, type aliases, and proper nesting.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path"},
            "language": {"type": "string", "description": "Language override (auto-detected from extension)"},
        },
        "required": ["path"],
    },
}

CODE_DEFINITION_SCHEMA = {
    "name": "code_definition",
    "description": (
        "Navigate to the original declaration/definition of a symbol using LSP. "
        "Tells you WHERE a function, class, variable, or type is defined. "
        "Pass the file path plus line= (position of the reference) or symbol= (name). "
        "Uses pyright/pylsp for Python, typescript-language-server for TS/JS (cross-file resolution). "
        "Falls back to AST-based search if LSP is unavailable."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path containing the symbol reference"},
            "line": {"type": "integer", "description": "1-based line number where the symbol appears"},
            "symbol": {"type": "string", "description": "Symbol name (resolved to its declaration line when line is omitted)"},
            "character": {"type": "integer", "description": "1-based column position of the symbol (optional, auto-detected)"},
            "language": {"type": "string", "description": "Language override (e.g. 'python'). Auto-detected from extension."},
        },
        "required": ["path"],
    },
}

CODE_REFERENCES_SCHEMA = {
    "name": "code_references",
    "description": (
        "Find ALL project-wide usages/references of a symbol using LSP. "
        "Shows every file and line where a function, class, variable, or type is used. "
        "Pass the file path plus line= (position) or symbol= (name — resolved to its declaration line). "
        "Uses pyright/pylsp for Python, typescript-language-server for TS/JS (cross-file resolution). "
        "Falls back to text-based search if LSP is unavailable."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "line": {"type": "integer", "description": "1-based line number where the symbol appears"},
            "symbol": {"type": "string", "description": "Symbol name (resolved to its declaration line when line is omitted)"},
            "character": {"type": "integer", "description": "1-based column position of the symbol (optional, auto-detected)"},
            "language": {"type": "string", "description": "Language override (e.g. 'python'). Auto-detected from extension."},
            "include_declaration": {"type": "boolean", "description": "Include the symbol's own declaration in results (default: True)"},
            "group_by_file": {"type": "boolean", "description": "Group references by file and truncate line text to save tokens (default: False)"},
            "max_results": {"type": "integer", "description": "Maximum references to return (default: 0 = unlimited)"},
        },
        "required": ["path"],
    },
}

CODE_DIAGNOSTICS_SCHEMA = {
    "name": "code_diagnostics",
    "description": (
        "Fetch LSP diagnostics (errors, warnings, info) for a source file. "
        "Falls back to a lightweight AST lint heuristic if no LSP server is active."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "language": {"type": "string", "description": "Language override (e.g. 'python'). Auto-detected from extension."},
        },
        "required": ["path"],
    },
}

__all__ = [
    "code_definition_tool",
    "code_highlight_tool",
    "code_inlay_hints_tool",
    "code_document_symbols_tool",
    "code_references_tool",
    "code_diagnostics_tool",
    "code_type_hierarchy_tool",
    "code_callers_tool",
    "code_callees_tool",
    "code_call_hierarchy_tool",
    "_pull_lsp_diagnostics",
    "_resolve_target_and_lang",
    "_try_lsp_callers",
    "_fallback_reference_callers",
    "CODE_HIGHLIGHT_SCHEMA",
    "CODE_INLAY_HINTS_SCHEMA",
    "CODE_TYPE_HIERARCHY_SCHEMA",
    "CODE_DOCUMENT_SYMBOLS_SCHEMA",
    "CODE_DEFINITION_SCHEMA",
    "CODE_REFERENCES_SCHEMA",
    "CODE_DIAGNOSTICS_SCHEMA",
]

from .heuristics import (
    _ast_fallback_callees,
    _ast_fallback_definition,
    _ast_fallback_diagnostics,
    _ast_fallback_references,
    _auto_detect_identifier_column,
    _auto_detect_paren_column,
    _build_unused_import_diags,
    _extract_identifier,
    _extract_python_callees,
    _extract_ts_callees,
    _format_definitions,
    _format_diagnostics_result,
    _format_references,
    _import_detect_language,
    _python_ast_analyze,
    _read_file_safe,
    _rg_search,
    _tsc_diagnostics,
    _tsjs_import_heuristic,
    lsp_arg_problem,
    one_based_diagnostics,
    resolve_character,  # noqa: F401
)

from .langs import is_tsjs  # noqa: E402


def subtype_cap_warning(stats: Optional[dict]) -> Optional[str]:
    """R36-02: Meldung, wenn der Subtypes-Scan am Deckel abbrach.

    Ein leeres Subtypes-Ergebnis war vorher nicht von "diese Klasse hat keine
    Subtypen" zu unterscheiden — der Deckel lebte nur im Log.
    """
    if not stats or not stats.get("limit_reached"):
        return None
    return (
        f"Subtypes-Scan abgebrochen nach {stats.get('files_scanned')} Dateien "
        f"({stats.get('elapsed_s')}s von {stats.get('time_budget_s')}s, "
        f"Deckel {stats.get('max_files')}) — ein leeres Ergebnis ist fuer die "
        "nicht gescannten Dateien NICHT belegt."
    )


def code_type_hierarchy_tool(
    path: str,
    line: int,
    character: Optional[int] = None,
    direction: str = "both",
    language: Optional[str] = None,
) -> str:
    """Find type hierarchy — supertypes (parent types) and subtypes (child types).

    Uses LSP typeHierarchy when the server supports it (Java, C#, Swift).
    Falls back to AST-based analysis for Python/TypeScript.

    Args:
        path: Absolute file path.
        line: 1-based line number.
        character: 1-based column (auto-detected if omitted).
        direction: "supertypes", "subtypes", or "both" (default).
        language: Language override.

    Returns:
        Formatted tree string.
    """
    from pathlib import Path

    target = Path(path).expanduser().resolve()
    if not target.exists():
        # R39-P2-19: die beiden Meldungen standen vertauscht — ein fehlender Pfad
        # meldete "Could not auto-detect language", eine existierende Datei mit
        # unbekannter Endung "Path not found".
        return fmt_err(f"Path not found: {path}")

    if (_dirm := directory_message(str(target))) is not None:
        return fmt_err(_dirm)  # R57-05

    lang = language or _detect_language_for_lsp(str(target))
    if not lang:
        return fmt_err(f"Could not auto-detect language for {target.name}")

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target)) if lang else None

    # LSP Server die TypeHierarchy unterstützen
    _LANG_SUPPORTS_LSP_TYPE_HIERARCHY = {"java", "csharp", "swift"}

    col = character
    if col is None:
        col = _auto_detect_identifier_column(str(target), int(line) - 1) or 1

    result_lines = []
    warnings = []

    supers = None
    subs = None

    # LSP-Versuch (nur für Sprachen die TypeHierarchy unterstützen)
    if bridge and bridge.ensure_initialized() and lang in _LANG_SUPPORTS_LSP_TYPE_HIERARCHY:
        try:
            supers_lsp = bridge.type_supertypes(str(target), line - 1, col - 1)
            subs_lsp = bridge.type_subtypes(str(target), line - 1, col - 1)
            supers = supers_lsp
            subs = subs_lsp
            if supers or subs:
                warnings.append("via LSP TypeHierarchy")
        except Exception as e:
            logger.debug("code_type_hierarchy_tool: LSP type hierarchy failed: %s", e)
            pass

    # R42-P3-C13: der AST-Fallback kennt nur python/typescript/js. Fuer alle
    # anderen Sprachen kam "status ok + leere Listen" ohne jeden Hinweis.
    _TYPE_HIERARCHY_FALLBACK_LANGS = {"python", "typescript", "tsx", "javascript", "jsx"}

    # AST-Fallback (Python/TypeScript)
    if supers is None and subs is None:
        try:
            from ..code_tools import _ast_type_hierarchy_subtypes, _ast_type_hierarchy_supertypes
            supers = _ast_type_hierarchy_supertypes(str(target), line)
            # R36-02: Deckel des Subtypes-Scans mitnehmen (None = kein Cap).
            subs_stats: dict = {}
            subs = _ast_type_hierarchy_subtypes(str(target), line, stats=subs_stats)
            _cap_warning = subtype_cap_warning(subs_stats)
            if _cap_warning:
                warnings.append(_cap_warning)
            if supers or subs:
                warnings.append("via AST analysis (LSP typeHierarchy not available for this language)")
            elif lang not in _TYPE_HIERARCHY_FALLBACK_LANGS:
                warnings.append(
                    f"{lang}: no AST type-hierarchy fallback — only "
                    "python/typescript/javascript are covered; an empty answer "
                    "here means 'not checked', not 'no hierarchy'."
                )
        except Exception as e:
            logger.debug("code_type_hierarchy_tool: AST fallback failed: %s", e)
            warnings.append(f"AST type-hierarchy failed: {type(e).__name__}")
            pass

    # R37-05: im JSON-Modus ein Objekt liefern. Vorher gab die Op immer Text
    # ("Supertypes (hier.py:4): ...") — ein Agent konnte die Antwort nicht
    # parsen, waehrend jede andere LSP-Op JSON liefert.
    if json_mode():
        # R41-C07: der Payload zeigte das Argument (oft null), obwohl die
        # Spalte intern laengst ermittelt wird.
        # R42-P2-01: ``resolve_character`` erwartet eine **0-basierte** Zeile
        # (der korrekte Aufruf steht oben in ``col``) — hier ging die 1-basierte
        # durch, der Payload-character stammte damit aus der Folgezeile.
        _char_out = (
            character if character is not None
            else resolve_character(str(target), int(line) - 1, None)
        )
        # R42-P3-C12: ``direction`` filterte nur die Textausgabe. Im JSON standen
        # immer beide Listen — wer subtypes fragte, bekam still die supertypes mit.
        _show_supers = direction in ("supertypes", "both")
        _show_subs = direction in ("subtypes", "both")
        return fmt_json({
            "status": "ok",
            "path": str(target),
            "line": line,
            "character": _char_out,
            "direction": direction,
            "language": lang,
            "supertypes": (supers or []) if _show_supers else [],
            "subtypes": (subs or []) if _show_subs else [],
            "warnings": warnings,
        })

    # Output
    if direction in ("supertypes", "both"):
        result_lines.append(f"Supertypes ({Path(target).name}:{line}):")
        if supers:
            for s in supers:
                result_lines.append(f"  ├── {s.get('name', '?')} ({s.get('kind', '?')}) — line {s.get('line', '?')}")
        else:
            result_lines.append("  (none)")

    if direction == "both":
        result_lines.append("")

    if direction in ("subtypes", "both"):
        result_lines.append(f"Subtypes ({Path(target).name}:{line}):")
        if subs:
            for s in subs:
                result_lines.append(f"  ├── {s.get('name', '?')} ({s.get('kind', '?')}) — line {s.get('line', '?')}")
        else:
            result_lines.append("  (none)")

    if warnings:
        result_lines.append("")
        for w in warnings:
            result_lines.append(f"ℹ️ {w}")

    return "\n".join(result_lines)


# ---------------------------------------------------------------------------
# AST-based fallback
# ---------------------------------------------------------------------------
