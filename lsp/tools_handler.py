"""lsp/handler.py — extracted from lsp/tools.py."""
# ruff: noqa: E402, F401, F405
from __future__ import annotations

import re as _re
from pathlib import Path
from typing import Any, List, Optional
from urllib.parse import unquote

from .._fmt import fmt_err, fmt_ok
from .._limits import directory_message
from .._offsets import line_starts, position_to_offset, read_source, write_source
from .._write_guard import guard_write, reject_symlink_target
from ..tools.symbols_extractor import resolve_symbol_position
from ._uris import uri_to_path
from .bridge import (
    _apply_edits_by_file,
    _build_rename_preview,
    _detect_language_for_lsp,
    _parse_workspace_edit,
    get_lsp_manager,
    logger,
)
from .heuristics import lsp_arg_problem, resolve_character
from .tools_core import *  # noqa: F401, F403
from .tools_core import _auto_detect_identifier_column  # noqa: F401
from .tools_extra import *  # noqa: F401, F403

_LINE_HINT = (
    'pass the 1-based line of the declaration — code_search op=symbols '
    'path="<file>" lists them'
)


def _require_line(args, op: str, *, allow_symbol: bool = False) -> Optional[str]:
    """R34-E1: ein fehlendes ``line`` lief mit ``lsp_line=-1`` zu ``status: ok`` durch.

    ``references``/``definition`` erhalten ``symbol=`` vom Handler aufgeloest
    (t7: ``_symbol_resolved_args``, hier kommt dann ``line`` an);
    ``hover``/``highlight``/``type_hierarchy`` kennen kein ``symbol``.
    ``callers``/``callees``/``call_hierarchy`` loesen Symbole selbst auf und
    duerfen ohne ``line`` laufen.
    """
    if allow_symbol:
        if args.get("symbol"):
            raw_line = args.get("line")
            if raw_line == "":
                raw_line = None
            return lsp_arg_problem(
                op, path=args.get("path"), line=raw_line,
                character=args.get("character"),
            )
        if args.get("line") in (None, ""):
            return fmt_err(f"code_{op}: pass line or symbol — {_LINE_HINT}.")
    elif args.get("symbol"):
        # R35-02: bis 0.6.93 wurde ein Extra-`symbol` neben einer gueltigen
        # `line` still ignoriert; R34-E1 machte daraus pauschal einen Fehler und
        # brach damit den natuerlichen Aufruf (line *und* symbol) ab. Abgelehnt
        # wird nur, wenn `symbol` die fehlende Zeile ersetzen soll.
        try:
            has_line = int(args.get("line")) >= 1
        except (TypeError, ValueError):
            has_line = False
        if not has_line:
            return fmt_err(
                f"code_{op}: symbol is not supported here — {_LINE_HINT}."
            )
    raw = args.get("line")
    try:
        line = int(raw)
    except (TypeError, ValueError):
        line = 0
    if line < 1:
        return fmt_err(
            f"code_{op}: line is 1-based and required (got {raw!r}) — {_LINE_HINT}."
        )
    return lsp_arg_problem(
        op, path=args.get("path"), line=line, character=args.get("character"),
    )


def _handle_code_highlight(args, **kw):
    if (problem := _require_line(args, "highlight")) is not None:
        return problem
    return code_highlight_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        character=args.get("character"),
        language=args.get("language"),
    )


def _handle_code_inlay_hints(args, **kw):
    start_raw = args.get("start_line")
    end_raw = args.get("end_line")
    if (problem := lsp_arg_problem(
        "inlay_hints", path=args.get("path"),
        start_line=start_raw, end_line=end_raw,
    )) is not None:
        return problem
    start_line = 1 if start_raw is None else int(start_raw)
    end_line = 0 if end_raw is None else int(end_raw)
    return code_inlay_hints_tool(
        path=args.get("path", ""),
        start_line=start_line,
        end_line=end_line,
    )


def _handle_code_type_hierarchy(args, **kw):
    if (problem := _require_line(args, "type_hierarchy")) is not None:
        return problem
    return code_type_hierarchy_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        character=args.get("character"),
        direction=args.get("direction", "both"),
        language=args.get("language"),
    )


def _handle_code_call_hierarchy(args, **kw):
    if (problem := _require_line(args, "call_hierarchy", allow_symbol=True)) is not None:
        return problem
    return code_call_hierarchy_tool(
        path=args.get("path", ""),
        line=args.get("line"),
        symbol=args.get("symbol"),
        character=args.get("character"),
        direction=args.get("direction", "both"),
        max_depth=args.get("max_depth", 3),
        max_callers_per_level=args.get("max_callers_per_level", 20),
        language=args.get("language"),
        # R42-P3-C21: ohne diese Zeile fiel der Wert in ignored_fields.
        format=args.get("format"),
    )


def _handle_code_document_symbols(args, **kw):
    return code_document_symbols_tool(
        path=args.get("path", ""),
        language=args.get("language"),
    )


def _symbol_resolved_args(args, op: str):
    """t7: ``symbol=`` fuer ``definition``/``references`` in line/character aufloesen.

    Gibt ``(args, error)`` zurueck. ``line`` hat Vorrang; ohne ``line`` wird der
    Name ueber denselben Weg wie ``code_edit op=rename`` zur Zeile aufgeloest
    (``resolve_symbol_position``).
    """
    if not args.get("symbol") or args.get("line") not in (None, ""):
        return args, None
    path = args.get("path", "")
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return args, fmt_err(f"Path not found: {path}")
    line, detected_char, resolve_error = resolve_symbol_position(
        str(target), str(args.get("symbol")), args.get("language")
    )
    if resolve_error or not line:
        return args, fmt_err(
            resolve_error
            or f"code_{op}: symbol {args.get('symbol')!r} not found in {path} — "
               "code_search op=symbols lists the names"
        )
    merged = dict(args)
    merged["line"] = int(line)
    if not args.get("character"):
        merged["character"] = detected_char
    return merged, None


def _handle_code_definition(args, **kw):
    args, _sym_err = _symbol_resolved_args(args, "definition")
    if _sym_err is not None:
        return _sym_err
    if (problem := _require_line(args, "definition", allow_symbol=True)) is not None:
        return problem
    return code_definition_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        character=int(args["character"]) if args.get("character") else None,
        language=args.get("language"),
    )


def _handle_code_references(args, **kw):
    args, _sym_err = _symbol_resolved_args(args, "references")
    if _sym_err is not None:
        return _sym_err
    if (problem := _require_line(args, "references", allow_symbol=True)) is not None:
        return problem
    return code_references_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        character=int(args["character"]) if args.get("character") else None,
        language=args.get("language"),
        include_declaration=args.get("include_declaration", True),
        group_by_file=args.get("group_by_file", False),
        max_results=int(args.get("max_results", 0)),
        # siehe _handle_code_symbols: maschinenlesbares JSON nur mit _raw
        _raw=bool(args.get("_raw", False)),
    )


def _handle_code_diagnostics(args, **kw):
    return code_diagnostics_tool(
        path=args.get("path", ""),
        language=args.get("language"),
        # siehe _handle_code_symbols: maschinenlesbares JSON nur mit _raw
        _raw=bool(args.get("_raw", False)),
    )


def _handle_code_callers(args, **kw):
    if (problem := _require_line(args, "callers", allow_symbol=True)) is not None:
        return problem
    return code_callers_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        character=args.get("character"),
        language=args.get("language"),
        group_by_file=args.get("group_by_file", False),
        symbol=args.get("symbol"),
    )


def _handle_code_callees(args, **kw):
    if (problem := _require_line(args, "callees", allow_symbol=True)) is not None:
        return problem
    return code_callees_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        language=args.get("language"),
        symbol=args.get("symbol"),
    )


# ---------------------------------------------------------------------------
# code_workspace_symbols — LSP workspace/symbol (monorepo-wide symbol search)
# ---------------------------------------------------------------------------


def _wss_ext_order(anchor: Path) -> tuple:
    """Extension-Reihenfolge nach Dominanz im Baum (t3, 2026-12-30).

    Vorher fest (.ts vor .py): in einem Python-Repo mit einer JS-Datei wurde die
    JS-Datei zum Anker, `language` damit javascript, der AST-Fallback scannte nur
    JS → 0 Treffer (workspace_symbols war so fuer Python-Repos tot).
    """
    import os

    exts = (".ts", ".tsx", ".js", ".jsx", ".py", ".go", ".rs", ".rt")
    counts: dict = {}
    seen = 0
    for dirpath, dirnames, filenames in os.walk(anchor):
        dirnames[:] = [d for d in dirnames if d not in _WSS_SKIP_DIRS]
        for fn in filenames:
            ext = os.path.splitext(fn)[1]
            if ext in exts:
                counts[ext] = counts.get(ext, 0) + 1
            seen += 1
        if seen >= 4000:
            break
    return tuple(sorted(exts, key=lambda e: (-counts.get(e, 0), exts.index(e))))


def _wss_find_anchor_file(anchor: Path) -> Path:
    """Wenn anchor ein Dir ist, finde eine passende Source-Datei für LSP-Seeding.

    Bevorzugt bekannte Projektverzeichnisse (packages, apps, src, lib, app)
    und dort die im Projekt haeufigste Source-Endung.
    """
    if not anchor.is_dir():
        return anchor
    _PREFERRED_ANCHOR_DIRS = ("packages", "apps", "src", "lib", "app")
    smart_extensions = _wss_ext_order(anchor)
    hit = None
    for pref_dir in _PREFERRED_ANCHOR_DIRS:
        candidate = anchor / pref_dir
        if candidate.is_dir():
            for ext in smart_extensions:
                hit = next(candidate.rglob(f"*{ext}"), None)
                if hit:
                    break
        if hit:
            break
    if not hit:
        for ext in smart_extensions:
            hit = next(anchor.rglob(f"*{ext}"), None)
            if hit:
                break
    return hit if hit else anchor


_LSP_KIND_NAMES = {
    1: "file", 2: "module", 3: "namespace", 4: "package", 5: "class",
    6: "method", 7: "property", 8: "field", 9: "constructor", 10: "enum",
    11: "interface", 12: "function", 13: "variable", 14: "constant",
    15: "string", 16: "number", 17: "boolean", 18: "array", 19: "object",
    20: "key", 21: "null", 22: "enum_member", 23: "struct", 24: "event",
    25: "operator", 26: "type_parameter",
}


_WSS_SKIP_DIRS = frozenset({
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".next", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".hypothesis",
    "target", "vendor", "site-packages", ".idea", ".vscode",
})
_WSS_MAX_FILES = 2000
_WSS_MAX_FILE_BYTES = 1_000_000
_WSS_TIMEOUT_S = 10.0


def _wss_score(name: str, query: str) -> int:
    """Match-Qualitaet: 0 = exakt, 1 = Praefix, 2 = Substring, 4 = kein Match.

    Unterstrich/Bindestrich werden ignoriert, damit "CodeComplexity" auch
    "code_complexity" exakt trifft (Snake/CamelCase-Mix).

    Bewusst KEIN Subsequenz-Matching (frueher Score 3): eine Query wie "widget"
    traf damit "test_dispatch_with_pending_none_result" und flutete das Ergebnis
    mit Rauschen. Symbolsuche ueber Teilstrings ist vorhersehbarer.
    """
    norm = str.maketrans("", "", "_-")
    # R37-02: query kann als int/float/bool ankommen (Schema erlaubt es nicht,
    # der Dispatcher prueft den Typ aber nicht). Vorher: AttributeError
    # "'int' object has no attribute 'lower'".
    n, q = name.lower().translate(norm), str(query or "").lower().translate(norm)
    if not q:
        return 0
    if n == q:
        return 0
    if n.startswith(q):
        return 1
    if q in n:
        return 2
    return 4


def _wss_ast_fallback(
    query: str, root: Path, kind: Optional[str], max_results: int, lang: Optional[str]
) -> dict:
    """AST-Scan als Ersatz fuer LSP ``workspace/symbol``.

    Hintergrund: pylsp (und einige andere Server) implementieren workspace/symbol
    nicht und antworten mit ``null``. Dieser Fallback laeuft ueber alle Quelldateien
    unter ``root``, extrahiert Symbole per tree-sitter und filtert fuzzy.

    Hart begrenzt (Review-Vorgabe): max. ``_WSS_MAX_FILES`` Dateien,
    ``_WSS_MAX_FILE_BYTES`` pro Datei, ``_WSS_TIMEOUT_S`` Sekunden Gesamtlaufzeit.
    """
    import os
    import time

    from ..tools.base import detect_language
    from ..tools.symbols import extract_symbols

    started = time.monotonic()
    symbols: List[dict] = []
    files_scanned = 0
    # R36-05: uebersprungene Dateien zaehlen. Vorher verschwanden unlesbare und
    # zu grosse Dateien in `continue`, und `files_scanned` beschrieb nur die
    # erfolgreichen — ein unvollstaendiges Ergebnis sah vollstaendig aus.
    skipped = {"unreadable": 0, "too_large": 0, "parse_error": 0}
    truncated = False
    stopped = False
    root = Path(root)
    # Mehr sammeln als ausgeliefert wird, damit die Sortierung nach Match-Qualitaet
    # die besten Treffer behaelt (exakt > Praefix > Substring > Subsequenz).
    collect_cap = max(max_results * 4, 200)

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _WSS_SKIP_DIRS)
        for filename in sorted(filenames):
            if time.monotonic() - started > _WSS_TIMEOUT_S or files_scanned >= _WSS_MAX_FILES:
                stopped = True
                break
            fp = Path(dirpath) / filename
            file_lang = detect_language(str(fp))
            if file_lang is None or (lang and file_lang != lang):
                continue
            try:
                # R44-03: eine FIFO im Baum hat size 0 und passiert die Groesse
                # oben — ``read_bytes`` wuerde ohne Timeout auf einen Schreiber
                # warten. ``file_problem`` erkennt sie vorher.
                from .._limits import file_problem as _file_problem

                if _file_problem(str(fp)) is not None:
                    skipped["unreadable"] += 1
                    continue
                if fp.stat().st_size > _WSS_MAX_FILE_BYTES:
                    skipped["too_large"] += 1
                    continue
                source = fp.read_bytes()
            except OSError:
                skipped["unreadable"] += 1
                continue
            files_scanned += 1
            try:
                found = extract_symbols(source, file_lang)
            except Exception:  # noqa: BLE001 — eine defekte Datei darf den Scan nicht killen
                skipped["parse_error"] += 1
                continue
            for sym in found:
                if kind and str(sym.get("kind", "")).lower() != kind.lower():
                    continue
                name = str(sym.get("name", ""))
                score = _wss_score(name, query)
                if score > 3:
                    continue
                symbols.append({
                    "name": name,
                    "kind": sym.get("kind", ""),
                    "container": "",
                    "file": str(fp),
                    "line": sym.get("line"),
                    "character": 1,
                    "_score": score,
                })
                if len(symbols) >= collect_cap:
                    truncated = True
                    break
            if truncated:
                break
        if stopped or truncated:
            break

    symbols.sort(key=lambda s: (s["_score"], len(s["name"]), s["name"].lower()))
    total_found = len(symbols)
    if total_found > max_results:
        truncated = True
    symbols = symbols[:max_results or None]
    for sym in symbols:
        sym.pop("_score", None)

    _skipped_total = sum(skipped.values())
    return {
        "symbols": symbols,
        "files_scanned": files_scanned,
        "files_skipped": _skipped_total,
        "skipped": {k: v for k, v in skipped.items() if v},
        "truncated": truncated or stopped,
        "total_found": total_found,
        "stopped_at_limit": stopped,
        "duration_s": round(time.monotonic() - started, 2),
    }


def _wss_format_symbol_results(raw: list, kind: Optional[str], max_results: int) -> tuple:
    """Formatiere raw LSP workspace/symbol Response in Hermes-Dicts.

    Returns (symbols, truncated).
    """
    _KIND_NAMES = _LSP_KIND_NAMES
    symbols: List[dict] = []
    for sym in raw:
        loc = sym.get("location") or {}
        uri = loc.get("uri", "")
        file_path = uri_to_path(uri) if uri.startswith("file://") else uri
        rng = loc.get("range") or {}
        start = rng.get("start") or {}
        kind_num = sym.get("kind", 0)
        kind_name = _KIND_NAMES.get(kind_num, f"kind_{kind_num}")

        if kind and kind.lower() != kind_name:
            continue

        symbols.append({
            "name": sym.get("name", ""),
            "kind": kind_name,
            "container": sym.get("containerName") or "",
            "file": file_path,
            "line": start.get("line", 0) + 1 if start else None,
            "character": start.get("character", 0) + 1 if start else None,
        })

    truncated = len(symbols) > max_results
    symbols = symbols[:max_results or None]
    return symbols, truncated


def code_workspace_symbols_tool(
    query: str,
    path: Optional[str] = None,
    language: Optional[str] = None,
    kind: Optional[str] = None,
    max_results: int = 50,
    limit: Optional[int] = None,
) -> str:
    """Search symbols across the workspace using LSP workspace/symbol.

    Much faster than search_files for finding classes/functions/interfaces by name
    in large projects — returns only real symbols (not comments/strings) with
    their kind (class, function, interface, etc.) pre-indexed by the LSP server.

    Note for monorepos: The LSP server indexes symbols based on open documents.
    For best results, pass a specific source file as ``path`` (not a directory).
    When a directory is given, the tool picks an anchor file from packages/ or apps/.
    If results are empty, the LSP server may not have indexed that part of the monorepo
    — use code_search (AST-based) as an alternative that works without LSP indexing.

    Args:
        query: Fuzzy symbol name (e.g. 'UserService', 'createLogger').
        path: Optional file in the workspace to anchor the LSP root detection.
            For monorepos, prefer passing a specific source file for best results.
            Defaults to cwd.
        language: Language override ('typescript', 'python', etc.). Auto-detected
            from ``path`` if provided.
        kind: Optional filter: class, function, method, interface, enum, variable,
            constant, module, struct.
        limit: Max results to return (default 50).

    Returns:
        JSON string with matched symbols (name, kind, file, line, container).
    """

    anchor = Path(path).expanduser().resolve() if path else Path.cwd().resolve()
    if not anchor.exists():
        return fmt_err(f"Path not found: {path}")

    # Das Schema nennt das Feld `limit`, der Handler las nur `max_results` —
    # ein Aufruf mit limit=1 lieferte alle Treffer (R8-19). Beide Namen gelten,
    # `0` heisst ueberall „unbegrenzt“ (R8-17).
    effective = limit if limit is not None else max_results
    if not isinstance(effective, int) or effective <= 0:
        effective = 10**9
    max_results = effective

    probe_file = _wss_find_anchor_file(anchor)

    lang = language or _detect_language_for_lsp(str(probe_file))
    if not lang:
        return fmt_err(
            "Could not auto-detect language. Pass language= explicitly.", title="Info"
        )

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(probe_file))
    if bridge is None or not bridge.ensure_initialized():
        # Ein fehlender LSP-Server ist ein Fehlschlag, kein Erfolg mit
        # `error`-Feld: Agenten, die auf `status` verzweigen, uebersahen ihn.
        return fmt_err(
            f"No LSP bridge available for language={lang}. "
            "Use search_files (target='content') as fallback."
        )

    logger.info("code_workspace_symbols: query=%r lang=%s root=%s",
                query, lang, bridge.root_uri)
    raw = bridge.workspace_symbol(query, anchor_file=str(probe_file))
    if not raw:
        # Zwei Faelle, gleiche Behandlung:
        #   a) Server kennt workspace/symbol nicht (pylsp 1.14 hat kein Plugin dafuer,
        #      antwortet mit null -> Bridge normalisiert zu [])
        #   b) Server unterstuetzt es, findet aber nichts -> AST-Scan ist die bessere Antwort
        # R42-P2-02: ``bridge.root_uri`` ist ein **Pfad**, keine URI (pool.py:166,
        # server.py:912) — der file://-Zweig war toter Code, und mit einem
        # Dateipfad als Anker wurde die Datei selbst zur Scanwurzel
        # (files_scanned 0). Erst dekodieren, dann eine Datei auf ihr
        # Elternverzeichnis heben.
        _root_uri = bridge.root_uri or ""
        root = Path(uri_to_path(_root_uri)) if _root_uri else Path(anchor)
        if root.is_file():
            root = root.parent
        # t3: der AST-Fallback filtert nur auf eine explizit angeforderte Sprache.
        # Eine erkannte (evtl. falsche) Sprache liess ihn sonst nur 0-1 Dateien scannen.
        fb = _wss_ast_fallback(query, root, kind, max_results, language)
        payload = {
            "query": query,
            "language": lang,
            "method": "ast_fallback",
            # Befund Runde 3: Heuristik-Ergebnis muss als degradiert erkennbar sein.
            "degraded": True,
            "reason": f"{bridge.command} lieferte kein workspace/symbol-Ergebnis "
                      "(Server-Support fehlt oder Index leer) — AST-Scan verwendet",
            "workspace_root": str(root),
            "files_scanned": fb["files_scanned"],
            # R36-05: der AST-Fallback baute den Payload neu — die Zaehler
            # mussten hier mit durch.
            "files_skipped": fb.get("files_skipped", 0),
            "skipped": fb.get("skipped", {}),
            "duration_s": fb["duration_s"],
            "stopped_at_limit": fb["stopped_at_limit"],
            "total_found": fb["total_found"],
            "total_returned": len(fb["symbols"]),
            "truncated": fb["truncated"],
            "symbols": fb["symbols"],
        }
        # R37-18: ein uebersprungener File ist kein voller Erfolg. unused_finder
        # meldet in derselben Lage status=partial; hier fehlte das.
        _skipped_n = int(fb.get("files_skipped", 0) or 0)
        if _skipped_n:
            payload["status"] = "partial"
            _sk = fb.get("skipped") or {}
            payload["warning"] = (
                f"{_skipped_n} Datei(en) uebersprungen ({_sk}) — ihre Symbole fehlen "
                "im Ergebnis. Das Ergebnis ist NICHT vollstaendig."
            )
        return fmt_ok(payload)

    symbols, truncated = _wss_format_symbol_results(raw, kind, max_results)

    return fmt_ok({
        "query": query,
        "language": lang,
        "method": "lsp",
        "lsp_server": bridge.command,
        "total_returned": len(symbols),
        "truncated": truncated,
        "symbols": symbols,
    })


CODE_WORKSPACE_SYMBOLS_SCHEMA = {
    "name": "code_workspace_symbols",
    "description": (
        "Fuzzy search symbols (classes, functions, interfaces, etc.) across the entire "
        "workspace via LSP workspace/symbol. Sub-second monorepo-wide lookup that returns "
        "ONLY real symbols (not comments or string matches) with their kind and location. "
        "Use this INSTEAD of search_files when looking for a named entity like 'UserService' "
        "or 'createLogger' across many apps — it is faster, semantic, and avoids false positives."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Fuzzy symbol name to search for."},
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "language": {"type": "string", "description": "Language override: typescript, python, go, rust, etc."},
            "kind": {
                "type": "string",
                # R10-B11: die Werte standen als Prosa in der Beschreibung; ohne
                # Enum verlor der Gruppenschema-Merge den Filter (der laengere
                # Beschreibungstext von workspace_symbols gewann gegen export).
                # R35-07: `type` und `trait` fehlten — `symbols` kennt sie,
                # export/workspace_symbols lehnten denselben Filter ab (seit R33).
                "enum": [
                    "all", "class", "function", "method", "interface",
                    "type", "enum", "variable", "constant", "module",
                    "struct", "trait",
                ],
                "description": "Filter by symbol kind.",
            },
            # R10-3: der Handler liest max_results — das Schema bewarb `limit`.
            "max_results": {"type": "integer", "description": "Max results (50)."},
        },
        "required": ["query"],
    },
}


def _handle_code_workspace_symbols(args, **kw):
    return code_workspace_symbols_tool(
        query=args.get("query", ""),
        path=args.get("path"),
        language=args.get("language"),
        kind=args.get("kind"),
        max_results=args.get("max_results", 50),
    )


# ---------------------------------------------------------------------------
# code_rename — LSP textDocument/rename (semantic, cross-file)
# ---------------------------------------------------------------------------


def _rename_conflicts(edits_by_file: dict, new_name: str,
                      old_name: Optional[str]) -> dict:
    """R19-01: Dateien, in denen ``new_name`` schon als Symbol existiert.

    Ein Rename auf einen bereits belegten Namen erzeugt zwei Definitionen
    desselben Namens — die zweite gewinnt, alle Aufrufe zeigen auf die falsche
    Funktion, und die Antwort war trotzdem ``status: ok``. Die Pruefung laeuft
    auf dem Originalstand, also bevor eine Datei geschrieben wurde.
    """
    if not new_name or new_name == (old_name or ""):
        return {}
    from ..code_tools import detect_language
    from ..tools.symbols_extractor import extract_symbols

    found: Dict[str, list] = {}
    for fp in edits_by_file:
        try:
            lang_key = detect_language(fp)
            if not lang_key:
                continue
            symbols = extract_symbols(Path(fp).read_bytes(), lang_key)
        except Exception:  # noqa: BLE001 — Pruefung darf den Rename nie sprengen
            continue
        hits = [
            {"line": s.get("line"), "kind": s.get("kind")}
            for s in symbols
            if s.get("name") == new_name
        ]
        if hits:
            found[fp] = hits
    return found


def _symbol_at(path: str, lsp_line: int, lsp_char: int, language: Optional[str] = None) -> str:
    """Identifier unter der Cursorposition (R32-B3, fuer die AST-Gegenprobe)."""
    try:
        lines = read_source(path)[0].splitlines()
    except Exception:  # noqa: BLE001 — Positionshilfe, nie kritisch
        return ""
    if lsp_line < 0 or lsp_line >= len(lines):
        return ""
    chars = lines[lsp_line]
    idx = min(max(lsp_char, 0), max(len(chars) - 1, 0))
    start = idx
    while start > 0 and (chars[start - 1].isalnum() or chars[start - 1] == "_"):
        start -= 1
    end = idx
    while end < len(chars) and (chars[end].isalnum() or chars[end] == "_"):
        end += 1
    return chars[start:end]


_SKIP_DIR_NAMES = frozenset({
    "dist", "build", ".next", ".nuxt", "out", "node_modules",
    ".code_intel.prev", "target", "coverage", "__pycache__", ".venv", "venv",
})


def _is_build_or_backup_path(fp: str) -> bool:
    """Build-Ausgabe oder Backup-Kopie — kein Aufrufer, der beim Rename mitmuss.

    Live (rename, 2026-12-19): der Rename brach in zwei echten Repos ab, weil
    Referenzen in ``dist/config.js`` und in einer ``.code_intel.prev``-Kopie
    lagen. Das LSP-Workspace-Edit deckt solche Dateien nie ab; ein alter Name
    darin ist kein Fehler.
    """
    p = Path(fp)
    if any(part in _SKIP_DIR_NAMES for part in p.parts):
        return True
    name = p.name
    return (
        ".prev" in name
        or name.endswith((".bak", ".orig", ".rej", ".temp"))
        or ".min." in name
    )


def _rename_missing_files(
    bridge, target: str, lsp_line: int, lsp_char: int, edits_by_file: dict,
    language: Optional[str] = None, symbol: Optional[str] = None,
) -> list:
    """R31-02/R32-B3: Dateien, die das Symbol referenzieren, aber im Edit fehlen.

    ``rename`` deckte bei einem 1-Zeichen-Namen nur die Definitionsdatei ab; die
    Antwort war trotzdem ``status: ok`` und der Import des Aufrufers brach. Die
    Pruefung fragte bisher nur ``bridge.find_references`` — dieselbe blinde
    Quelle, die den Treffer schon verpasst hatte, und feuerte damit nie.
    Jetzt kommt eine zweite, unabhaengige Quelle (AST-Referenzsuche ueber den
    Dateibaum) hinzu.
    """
    covered = {str(Path(fp).resolve()) for fp in edits_by_file}
    referencing: dict = {}

    try:
        refs = bridge.find_references(
            target, lsp_line, lsp_char, include_declaration=False
        ) or []
    except Exception:
        logger.debug("rename: Deckungspruefung nicht moeglich (find_references failed)")
        refs = []

    for loc in refs:
        uri = loc.get("uri") or loc.get("file") or ""
        if not uri:
            continue
        fp = unquote(uri[7:]) if uri.startswith("file://") else uri
        resolved = str(Path(fp).resolve())
        if resolved != str(Path(target).resolve()):
            referencing[resolved] = referencing.get(resolved, 0) + 1

    # Zweite Quelle: Namenssuche im Dateibaum. Sie findet genau die Dateien,
    # die der Server-Cache verpasst; Kommentarzeilen zaehlen nicht.
    leaf = Path(target).stem  # Fallback, wird unten durch den Symbolnamen ersetzt
    try:
        from ..tools.ast_edit_tools.base import _ast_search_references
        from .bridge import _find_workspace_root

        # R33-B3: die Suchwurzel ist die Projektwurzel, nicht target.parent.
        # Mit dem Elternverzeichnis blieben Referenzen aus Nachbarpaketen
        # unsichtbar — derselbe Fehler, den safe_delete in 0.6.91 behoben hat.
        try:
            _search_root = _find_workspace_root(str(target))
        except Exception:  # noqa: BLE001
            _search_root = str(Path(target).parent)
        # R37-03: ohne .git faellt _find_workspace_root auf das Dateiverzeichnis
        # zurueck (hier pkga/) — das ist keine Projektwurzel. Ueber die
        # __init__.py-Kette hinaus erweitern, damit Referenzen aus Nachbarpaketen
        # (pkgb/user.py) sichtbar werden. Die weitere Wurzel gewinnt.
        try:
            _pkg_root = Path(target).resolve().parent
            while (_pkg_root / "__init__.py").exists() and _pkg_root.parent != _pkg_root:
                _pkg_root = _pkg_root.parent
            if len(_pkg_root.parts) < len(Path(_search_root).parts):
                _search_root = str(_pkg_root)
        except OSError:
            pass

        # R37-03: der bekannte Symbolname (Op-Argument) gewinnt. Vorher riet die
        # Funktion per LSP oder nahm den DATEISTAMM ("mod") — die AST-Suche lief
        # damit ins Leere und Nachbarpakete blieben unentdeckt.
        symbol_name = symbol or _symbol_at(target, lsp_line, lsp_char, language) or leaf
        for ref in _ast_search_references(_search_root, symbol_name, language):
            ctx = (ref.get("context") or "").strip()
            if ctx.startswith("#") or ctx.startswith("//"):
                continue
            # R43-P2 (A7): ein Modulname im Import ist keine Symbolreferenz.
            if _module_only_reference(ctx, symbol_name):
                continue
            resolved = str(Path(ref["file"]).resolve())
            if resolved != str(Path(target).resolve()):
                referencing[resolved] = referencing.get(resolved, 0) + 1
    except Exception as exc:  # noqa: BLE001 — Zusatzquelle darf nie sprengen
        logger.debug("rename: AST-Gegenprobe nicht moeglich: %s", exc)

    missing = {
        fp: n for fp, n in referencing.items()
        if fp not in covered and not _is_build_or_backup_path(fp)
    }
    return [f"{fp} ({n} refs)" for fp, n in sorted(missing.items())]


# R52-10: f-Strings sind kein Regex-Flickwerk. Der Scanner kennt Prefixe
# (rf/fr/RF, case-insensitiv), Escapes, geschachtelte Braces, Format-Specs mit
# geschachtelten Ersatzfeldern und mehrzeilige Triple-Strings.
_STR_START_RE = _re.compile(
    r"""(?<![A-Za-z0-9_])([rRbBuUfF]{0,2})('''|\"\"\"|'|\")"""
)
_VALID_STR_PREFIXES = frozenset(("", "r", "u", "b", "f", "br", "rb", "fr", "rf"))


def _scan_plain_string(text: str, pos: int, quote: str) -> int:
    """Endposition (hinter dem schliessenden Quote) eines normalen Strings."""
    n = len(text)
    qlen = len(quote)
    i = pos
    while i < n:
        if text.startswith(quote, i):
            return i + qlen
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if qlen == 1 and ch == "\n":
            return i
        i += 1
    return n


def _scan_fexpr_tail(text: str, buf: list, extra: list, pos: int):
    """Rest eines f-String-Felds: Format-Spec (inkl. Ersatzfelder) bis ``}``."""
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch == "}":
            return "".join(buf), pos + 1, extra
        if ch == ":":
            pos += 1
            while pos < n:
                ch2 = text[pos]
                if ch2 == "{" and not (pos + 1 < n and text[pos + 1] == "{"):
                    inner, pos, inner_extra = _scan_fexpr(text, pos + 1)
                    if inner.strip():
                        extra.append(inner)
                    extra.extend(inner_extra)
                    continue
                if ch2 == "\\":
                    pos += 2
                    continue
                if ch2 == "}":
                    return "".join(buf), pos + 1, extra
                pos += 1
            return "".join(buf), pos, extra
        if ch == "{":
            inner, pos, inner_extra = _scan_fexpr(text, pos + 1)
            if inner.strip():
                extra.append(inner)
            extra.extend(inner_extra)
            continue
        pos += 1
    return "".join(buf), pos, extra


def _scan_fexpr(text: str, pos: int):
    """Liest einen f-String-Ausdruck ab *pos* bis ``}``.

    Rueckgabe: (Ausdrucksquelltext ohne Konversion/Format-Spec, Folgeposition,
    zusaetzliche Ausdruecke aus geschachtelten Format-Spec-Feldern).
    """
    n = len(text)
    buf: list = []
    extra: list = []
    depth = 0
    # R53-04: ``:`` in ``()``/``[]`` ist Slice bzw. Lambda, kein Format-Spec
    # (``f'{(y := alpha)}'``, ``f'{arr[low:alpha]}'``, ``f'{(lambda: alpha)()}'``).
    bracket = 0
    while pos < n:
        m = _STR_START_RE.match(text, pos)
        if m and m.group(1).lower() in _VALID_STR_PREFIXES:
            prefix = m.group(1).lower()
            quote = m.group(2)
            if "f" in prefix:
                end, _inner = _scan_fstring_body(text, m.end(), quote)
                buf.append(text[pos:end])
            else:
                end = _scan_plain_string(text, m.end(), quote)
                buf.append(" ")
            pos = end
            continue
        ch = text[pos]
        # In Ausdruecken vorkommende escaped Quotes (\") sind String-Literal,
        # kein Code — wie die normalen Quotes oben entfernen.
        if ch == "\\" and pos + 1 < n and text[pos + 1] in "'\"":
            q = text[pos + 1]
            idx = text.find(q, pos + 2)
            pos = idx + 1 if idx != -1 else n
            buf.append(" ")
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
            pos += 1
            continue
        if ch == "}":
            if depth == 0:
                return "".join(buf), pos + 1, extra
            depth -= 1
            buf.append(ch)
            pos += 1
            continue
        if ch in "([":
            bracket += 1
            buf.append(ch)
            pos += 1
            continue
        if ch in ")]":
            bracket = max(0, bracket - 1)
            buf.append(ch)
            pos += 1
            continue
        if depth == 0 and bracket == 0 and ch == "!" and pos + 1 < n and text[pos + 1] in "sra":
            nxt = pos + 2
            if nxt >= n or text[nxt] in ":}":
                return _scan_fexpr_tail(text, buf, extra, nxt)
        if depth == 0 and bracket == 0 and ch == ":":
            return _scan_fexpr_tail(text, buf, extra, pos + 1)
        buf.append(ch)
        pos += 1
    return "".join(buf), pos, extra


def _scan_fstring_body(text: str, pos: int, quote: str):
    """Liest den Rumpf eines f-Strings; sammelt Ausdruecke, ueberspringt Text."""
    n = len(text)
    qlen = len(quote)
    exprs = []
    i = pos
    while i < n:
        if text.startswith(quote, i):
            return i + qlen, exprs
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if qlen == 1 and ch == "\n":
            return i, exprs
        if ch == "{":
            if i + 1 < n and text[i + 1] == "{":
                i += 2
                continue
            expr, i, extra = _scan_fexpr(text, i + 1)
            if expr.strip():
                exprs.append(expr)
            exprs.extend(extra)
            continue
        if ch == "}" and i + 1 < n and text[i + 1] == "}":
            i += 2
            continue
        i += 1
    return n, exprs


def _strip_strings_keep_fexprs(text: str) -> str:
    """Entfernt String-Literale, behaelt aber Code aus f-String-Ausdruecken."""
    out = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch == "#":
            nl = text.find("\n", i)
            if nl == -1:
                break
            out.append(" ")
            i = nl
            continue
        m = _STR_START_RE.match(text, i)
        if m and m.group(1).lower() in _VALID_STR_PREFIXES:
            prefix = m.group(1).lower()
            quote = m.group(2)
            if "f" in prefix:
                end, exprs = _scan_fstring_body(text, m.end(), quote)
                for expr in exprs:
                    out.append(" ")
                    out.append(_strip_strings_keep_fexprs(expr))
            else:
                end = _scan_plain_string(text, m.end(), quote)
            out.append(" ")
            i = end
            continue
        if ch == "\\" and i + 1 < n and text[i + 1] in "'\"":
            q = text[i + 1]
            idx = text.find(q, i + 2)
            i = idx + 1 if idx != -1 else n
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _module_only_reference(context: str, name: str) -> bool:
    """True, wenn *context* den Namen nur als Modul nennt (R43-P2-A7, R44-07).

    ``from alpha import Service`` referenziert das Modul ``alpha``, nicht das
    Symbol ``alpha``. R43 deckte nur die unqualifizierte Form ab; qualifizierte
    Pfade (``from pkg.alpha import X``, ``import pkg.alpha as a``), Alias-Zeilen
    und Attributzugriffe (``pkg.alpha.f()``) sowie String-Literale (``LABEL =
    "alpha"``) zaehlten als Referenzen und liessen ``rename`` mit falschen
    ``missing_files`` abbrechen. (R44-B2)

    R52-10: f-String-Ausdruecke werden mit einem Scanner extrahiert statt mit
    einer Regex (Format-Spec, geschachtelte Braces, Prefixe wie rf/F/RF,
    escaped/nested Quotes, Mehrzeiler); String-Literale entfernt der Scanner
    escape-fest.

    Echte Referenzen bleiben: ``from alpha import alpha``, ``import x`` in einer
    Zeile mit dem Namen, ``x = alpha``, ``alpha.foo()`` auf einer Variablen.
    """
    ctx = (context or "").strip()
    if not ctx or not name:
        return False
    esc = _re.escape(name)

    # String-Literale sind keine Referenzen; Code in f-String-Ausdruecken schon.
    bare = _strip_strings_keep_fexprs(ctx)
    if not _re.search(rf"\b{esc}\b", bare):
        return True

    # Jede ``import``-Zeile nennt Module/Aliasnamen, nie ein Importziel.
    if _re.match(r"^\s*import\b", ctx):
        return True

    # ``from <pfad> import ...``: nur ein Importziel ist eine Referenz.
    m = _re.match(r"^\s*from\s+(\S+)\s+import\s+(.+)$", ctx)
    if m:
        return not _re.search(rf"\b{esc}\b", m.group(2))

    # ``pkg.NAME.f()`` — qualifizierter Modulpfad, kein Symbolzugriff.
    if _re.search(rf"\b\w+\.{esc}\.", bare):
        return True
    return False


def code_rename_tool(
    path: str,
    line: Optional[int] = None,
    new_name: str = "",
    character: Optional[int] = None,
    language: Optional[str] = None,
    dry_run: bool = True,
    symbol: Optional[str] = None,
) -> str:
    """Semantically rename a symbol across all files using LSP textDocument/rename.

    Unlike code_refactor (pure AST text match), this understands types, scopes, and
    imports — it only renames references to THIS specific symbol (not unrelated ones
    that happen to have the same name).

    Args:
        path: Absolute file path where the symbol appears.
        line: 1-based line number. Optional since 0.6.64 — mit ``symbol`` allein
            wird die Position aufgeloest (R10-C7).
        symbol: Symbolname; wird nur gebraucht, wenn ``line`` fehlt.
        new_name: New symbol name.
        character: 1-based column (auto-detected if omitted).
        language: Language override.
        dry_run: Preview changes without writing. Default TRUE — always preview first.

    Returns:
        JSON with per-file edit list and (if dry_run=False) applied diff.
    """

    # R19-02: der vom Modell gelieferte Pfad darf kein Symlink sein. ``resolve()``
    # folgt dem Link; der LSP bekam danach den echten Zielpfad und der Rename
    # schrieb ausserhalb des Repos (belegt: ../outside.py wurde geaendert, die
    # Antwort nannte nur den Repo-Pfad). Pruefung deshalb VOR dem Resolve.
    _denied = reject_symlink_target(path)
    if _denied:
        return fmt_err(_denied)

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if not line:
        if not symbol:
            return fmt_err(
                "code_edit op=rename needs line= (position) or symbol= (name)."
            )
        line, detected_char, resolve_error = resolve_symbol_position(
            str(target), symbol, language
        )
        if resolve_error:
            return fmt_err(resolve_error)
        if character is None:
            character = detected_char
    line = int(line)

    lang = language or _detect_language_for_lsp(str(target))
    if not lang:
        return fmt_err("Could not auto-detect language")

    lsp_line = int(line) - 1
    lsp_char = resolve_character(str(target), lsp_line, character) - 1

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        # R19-10: vorher fmt_ok — die Antwort trug damit status: ok UND ein
        # error-Feld (Klasse R18-01, nur an dieser Stelle übersehen).
        return fmt_err(
            f"No LSP bridge available for language={lang}. "
            "LSP server is required for semantic rename; text-AST fallback: code_edit op=refactor."
        )

    logger.info("code_rename: %s:%d:%s -> %r (dry_run=%s)",
                path, line, character, new_name, dry_run)
    workspace_edit = bridge.rename(str(target), lsp_line, lsp_char, new_name)
    if not workspace_edit:
        # R29-05: „symbol not renameable“ war die haeufigste, aber nicht die
        # einzige Ursache. pylsp liefert auch fuer ein eindeutig umbenennbares
        # Symbol keine Edits, wenn die Datei in keinem Projekt/Workspace liegt
        # (z.B. Temp-Verzeichnis) — dann fehlt dem Server der Projektkontext.
        return fmt_err(
            "LSP rename returned no edits. Haeufigste Ursachen: (a) die Datei "
            "liegt in keinem Projekt/Workspace (z.B. Temp-Verzeichnis) — der "
            "Language-Server braucht Projektkontext, (b) das Symbol an dieser "
            "Position ist nicht umbenennbar. "
            f"path={target} line={line} character={character} new_name={new_name}. "
            "Text-AST-Alternative ohne Projekt: code_edit op=refactor."
        )

    edits_by_file = _parse_workspace_edit(workspace_edit)

    # R31-02: Deckungspruefung vor jedem Schreiben (auch im Preview). Fehlt eine
    # referenzierende Datei im WorkspaceEdit, ist der Rename unvollstaendig —
    # frueher kam trotzdem status: ok und der Import des Aufrufers brach.
    missing_files = _rename_missing_files(
        bridge, str(target), lsp_line, lsp_char, edits_by_file, language, symbol=symbol
    )
    if missing_files:
        return fmt_ok({
            "status": "partial",
            "dry_run": dry_run,
            "new_name": new_name,
            "files_affected": len(edits_by_file),
            "missing_files": missing_files,
            "applied": [],
            "message": (
                "Rename aborted: the LSP workspace edit does not cover every file "
                "that references this symbol. Nothing was written."
            ),
            "hint": (
                "Files like test/ or scripts/ often sit outside the tsconfig `include` "
                "list — the TS server never sees them, so its workspace edit cannot cover "
                "them (live: unitos-planer include=[\"src\"], test/r5-r4-reste.ts). "
                "Either widen tsconfig `include`, or run code_edit op=refactor for a "
                "text-level rename. Use a longer, unambiguous symbol name. "
                "The files above are the missing ones."
            ),
        })

    # R19-01: ein bereits belegter Zielname erzeugt zwei gleichnamige
    # Definitionen. In der Zieldatei ist das ein harter Abbruch (die Datei
    # bliebe semantisch kaputt); in anderen Dateien nur eine Warnung.
    conflicts = _rename_conflicts(edits_by_file, new_name, symbol)
    hard_conflict = conflicts.get(str(target))
    if hard_conflict:
        where = ", ".join(f"{h['kind']} line {h['line']}" for h in hard_conflict)
        return fmt_err(
            f"Rename rejected: '{new_name}' already exists in {target} ({where}). "
            "Choose a name that is not yet taken — otherwise both definitions "
            "end up with the same name and calls resolve to the wrong one."
        )

    preview = _build_rename_preview(edits_by_file, new_name)

    result = {
        "dry_run": dry_run,
        "new_name": new_name,
        "files_affected": len(edits_by_file),
        "total_edits": sum(p.get("lsp_edits", p["edit_count"]) for p in preview),
        "total_occurrences": sum(p.get("occurrences", 0) for p in preview),
        "preview": preview,
        "lsp_server": bridge.command,
    }
    if conflicts:
        result["warnings"] = [
            f"'{new_name}' already exists in {fp} (line {h['line']})"
            for fp, hits in conflicts.items() if fp != str(target) for h in hits
        ]

    if dry_run:
        result["hint"] = "Re-run with dry_run=False to apply. Changes are NOT written."
        return fmt_ok(result)

    # Apply edits: sort per-file by (line, char) DESC to avoid offset drift
    applied = _apply_edits_by_file(edits_by_file)
    result["applied"] = applied
    failed = [a for a in applied if str(a.get("status", "")).startswith("error")]
    if failed:
        # R19-02-Folge: ein fehlgeschlagener Schreibvorgang (Symlink, Rechte,
        # Guard) war bisher nur ein String im applied-Array bei status: ok.
        result["status"] = "error" if len(failed) == len(applied) else "partial"
        result["errors"] = failed
        result["message"] = (
            f"{len(failed)} of {len(applied)} file(s) were not written — see 'errors'."
        )
    return fmt_ok(result)


CODE_RENAME_SCHEMA = {
    "name": "code_rename",
    "description": (
        "Semantically rename a symbol across all files using LSP (understands types, scopes, imports). "
        "Only renames references to THIS symbol — not unrelated identifiers with the same name. "
        "Use this INSTEAD of code_refactor when renaming a class/function/variable across a monorepo. "
        "DRY-RUN by default — always preview before applying. Requires an LSP server (pyright, tsserver, gopls, etc.)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path where the symbol appears."},
            "line": {"type": "integer", "description": "1-based line number."},
            "new_name": {"type": "string", "description": "New symbol name."},
            "character": {"type": "integer", "description": "1-based column (auto-detected if omitted)."},
            "language": {"type": "string", "description": "Language override."},
            "dry_run": {"type": "boolean", "description": "Preview without writing. Default: true."},
            "symbol": {"type": "string", "description": "Symbol name — resolves line= when omitted."},
        },
"required": ["path", "new_name"],
    },
}


def _handle_code_rename(args, **kw):
    raw_line = args.get("line")
    if raw_line == "":
        raw_line = None
    if (problem := lsp_arg_problem(
        "rename", path=args.get("path"), line=raw_line,
        character=args.get("character"),
    )) is not None:
        return problem
    return code_rename_tool(
        path=args.get("path", ""),
        line=args.get("line"),
        symbol=args.get("symbol"),
        new_name=args.get("new_name", ""),
        character=args.get("character"),
        language=args.get("language"),
        dry_run=args.get("dry_run", True),
    )


# ---------------------------------------------------------------------------
# code_hover — LSP textDocument/hover (signatures, docstrings, types)
# ---------------------------------------------------------------------------




def _normalize_hover_contents(contents: Any) -> List[str]:
    """Normalize LSP hover response to text list."""
    text_parts: List[str] = []
    if isinstance(contents, str):
        text_parts.append(contents)
    elif isinstance(contents, dict):
        text_parts.append(contents.get("value", ""))
    elif isinstance(contents, list):
        for c in contents:
            if isinstance(c, str):
                text_parts.append(c)
            elif isinstance(c, dict):
                text_parts.append(c.get("value", ""))
    return text_parts


def code_hover_tool(
    path: str,
    line: int,
    character: Optional[int] = None,
    language: Optional[str] = None,
) -> str:
    """Get type signature + docstring for symbol at position (LSP hover).

    Faster than code_capsule when you only need the signature/type info
    (no references, no definition jump). Use BEFORE editing call sites to
    confirm parameter names/types match what you're passing.
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    if (_dirm := directory_message(str(target))) is not None:
        return fmt_err(_dirm)  # R57-05

    lang = language or _detect_language_for_lsp(str(target))
    if not lang:
        return fmt_err("Could not auto-detect language")

    lsp_line = int(line) - 1
    character = resolve_character(str(target), lsp_line, character)

    # R32-C4: eine Position ausserhalb der Datei ist ein Fehler. Vorher klemmte
    # pylsp sie auf das Zeilenende und lieferte den Docstring des letzten
    # Symbols (character=1e9 => int()), also die Antwort eines anderen Symbols.
    try:
        file_lines = read_source(target)[0].splitlines()
    except Exception:  # noqa: BLE001 — Pruefung darf den Aufruf nicht sprengen
        file_lines = []
    if file_lines:
        if lsp_line < 0 or lsp_line >= len(file_lines):
            return fmt_err(f"line {line} is outside {target.name} (1..{len(file_lines)})")
        width = len(file_lines[lsp_line])
        if character is not None and (character < 1 or character > max(width, 1)):
            return fmt_err(
                f"character {character} is outside line {line} (1..{max(width, 1)})"
            )

    lsp_char = (character or 1) - 1

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        # R39-P2-20: der Pfad existiert; es fehlt der Language-Server.
        return fmt_err(
            f"No language server available for {lang} — install it or pass language= "
            f"(file exists: {path})"
        )

    result = bridge.hover(str(target), lsp_line, lsp_char)
    if not result:
        return fmt_err("No hover info at position")

    text_parts = _normalize_hover_contents(result.get("contents"))

    return fmt_ok({
        "path": str(target),
        "line": line,
        "character": character,
        "hover": "\n".join(t for t in text_parts if t).strip(),
        "lsp_server": bridge.command,
    })


CODE_HOVER_SCHEMA = {
    "name": "code_hover",
    "description": (
        "Get type signature, parameter info, and docstring for a symbol via LSP hover. "
        "Use this BEFORE calling/editing a function to confirm its exact signature without "
        "reading the full definition. Faster + cheaper than code_capsule when you only need "
        "the type info. Requires LSP server (pyright/tsserver/gopls/etc)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path."},
            "line": {"type": "integer", "description": "1-based line number."},
            "character": {"type": "integer", "description": "1-based column (auto-detected if omitted)."},
            "language": {"type": "string", "description": "Language override."},
        },
        "required": ["path", "line"],
    },
}

CODE_FORMAT_SCHEMA = {
    "name": "code_format",
    "description": (
        "Format a file using the LSP server's textDocument/formatting. "
        "Automatically formats indentation, spacing, and style according to the "
        "language's formatter (pyright/pylsp for Python, tsserver for TypeScript, "
        "gopls for Go, rust-analyzer for Rust). "
        "Writes formatted content back to the file. "
        "Falls back to a safety check if LSP formatting is unavailable."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path to format."},
            "language": {"type": "string", "description": "Language override (auto-detected from extension)."},
            "dry_run": {"type": "boolean", "description": "Preview changes without writing (default: true)."},
        },
        "required": ["path"],
    },
}


def _handle_code_hover(args, **kw):
    if (problem := _require_line(args, "hover")) is not None:
        return problem
    return code_hover_tool(
        path=args.get("path", ""),
        line=int(args.get("line", 0)),
        character=args.get("character"),
        language=args.get("language"),
    )


# ---------------------------------------------------------------------------
# CLI formatter fallback for code_format_tool
# ---------------------------------------------------------------------------


def _try_cli_formatter(path: str, lang: str, dry_run: bool = True) -> Optional[str]:
    """Try to format a file using a CLI formatter (ruff/prettier).

    Returns a formatted result dict or None if no CLI formatter is available.

    ``dry_run=False`` schreibt das Ergebnis jetzt wirklich. Vorher kehrte die
    Funktion vor jedem Write zurueck und meldete trotzdem ``has_changes: true``
    (Bughunt Runde 9, R8-12).
    """
    import subprocess as _sp

    ext_to_cli = {
        "py": ["ruff", "format", "--stdin-filename", path, "-"],
        "python": ["ruff", "format", "--stdin-filename", path, "-"],
        "js": ["prettier", "--stdin-filepath", path],
        "jsx": ["prettier", "--stdin-filepath", path],
        "ts": ["prettier", "--stdin-filepath", path],
        "tsx": ["prettier", "--stdin-filepath", path],
        "typescript": ["prettier", "--stdin-filepath", path],
        "javascript": ["prettier", "--stdin-filepath", path],
    }

    cmd = ext_to_cli.get(lang)
    if not cmd:
        return None

    import difflib as _difflib

    try:
        target = Path(path).expanduser()
        _denied = reject_symlink_target(target) or guard_write(target)
        if _denied:
            return fmt_err(_denied)
        original, encoding = read_source(target)

        result = _sp.run(
            cmd,
            input=original,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            # Ein Formatter, der nicht formatieren konnte, ist ein Fehler — nicht
            # ein Erfolg mit einem error-Feld (R10-7). Vorher las ein Agent, der
            # nur status prueft, "ok" und glaubte an eine Formatierung.
            return fmt_err(
                f"{cmd[0]} konnte '{path}' nicht formatieren "
                f"(exit {result.returncode}): {result.stderr.strip()[:400]}"
            )

        formatted = result.stdout
        # Ruff/prettier geben LF aus. Bei einer CRLF- oder CR-only-Datei wuerde
        # das Schreiben jede Zeile umbauen (R10-8) — Zeilenenden der Quelle
        # wiederherstellen.
        if "\r" in original and "\r" not in formatted:
            from .._offsets import detect_newline_text as _detect_nl_text

            _orig_nl = _detect_nl_text(original)
            if _orig_nl != "\n":
                formatted = (
                    formatted.replace("\r\n", "\n").replace("\r", "\n").replace("\n", _orig_nl)
                )
        if formatted == original:
            return fmt_ok({
                "path": path,
                "language": lang,
                "method": "cli_fallback",
                "formatter": cmd[0],
                "info": "No changes needed",
                "has_changes": False,
            })

        # Generate diff
        original_lines = original.splitlines(keepends=True)
        formatted_lines = formatted.splitlines(keepends=True)
        diff_lines = list(_difflib.unified_diff(
            original_lines, formatted_lines,
            fromfile=f"a/{target.name}", tofile=f"b/{target.name}",
            lineterm="",
        ))

        payload = {
            "path": path,
            "language": lang,
            "method": "cli_fallback",
            "formatter": cmd[0],
            "diff": diff_lines[:100],
            "has_changes": True,
            "dry_run": dry_run,
        }
        if dry_run:
            payload["hint"] = "Re-run with dry_run=False to apply formatting."
            return fmt_ok(payload)
        _backup = write_source(target, formatted, encoding, backup=True)
        payload["applied"] = True
        if _backup:
            payload["backup"] = _backup
        return fmt_ok(payload)

    except FileNotFoundError:
        return fmt_err(
            f"{cmd[0]} not found — install it to enable CLI formatting fallback"
        )
    except _sp.TimeoutExpired:
        return fmt_err(f"{cmd[0]} timed out nach 30 s")
    except Exception as e:
        return fmt_err(f"{cmd[0]} failed: {e}")


def code_format_tool(
    path: str,
    dry_run: bool = True,
    language: Optional[str] = None,
) -> str:
    """Format a file using the LSP server's textDocument/formatting.

    Returns a diff-like preview of the changes or applies them.
    Falls back gracefully if no LSP formatter is available for the language.
    """
    import difflib as _difflib

    # Symlink-Guard vor dem Auflösen (R8-07): resolve() würde den Link folgen
    # und die fremde Datei dahinter editieren.
    _denied = reject_symlink_target(path) or guard_write(path)
    if _denied:
        return fmt_err(_denied)

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    lang = language or _detect_language_for_lsp(str(target))
    if not lang:
        return fmt_err("Could not auto-detect language")

    # Lesen ohne Zeilenenden- und Kodierungsverlust (R9B-02/R9B-03).
    # R33-C1a: read_source verweigert FIFO/Device/Riesendatei mit OSError —
    # das ist eine Antwort, kein Absturz.
    try:
        original, encoding = read_source(target)
    except OSError as exc:
        return fmt_err(str(exc), title="⚠️ File skipped (not readable)")

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        # CLI fallback: try ruff for Python, prettier for TS/JS
        cli_result = _try_cli_formatter(str(target), lang, dry_run=dry_run)
        if cli_result is not None:
            return cli_result
        # R32-A11: kein Formatter ist ein Fehler, kein "ok". Vorher sah der
        # Aufrufer "status: ok" und musste raten, ob formatiert wurde.
        return fmt_err(
            f"No formatter available for language={lang}. "
            "Install the language server or a CLI formatter (ruff/black/prettier)."
        )

    edits = bridge.format_document(str(target))
    if not edits:
        # CLI fallback: also try if LSP returned no edits
        cli_result = _try_cli_formatter(str(target), lang, dry_run=dry_run)
        if cli_result is not None:
            return cli_result
        return fmt_ok({
            "info": f"LSP formatter returned no changes for {lang}",
            "path": str(target),
        })

    # Apply TextEdits in reverse order (highest line first) to avoid offset drift
    sorted_edits = sorted(edits, key=lambda e: (
        -e.get("range", {}).get("start", {}).get("line", 0),
        -e.get("range", {}).get("start", {}).get("character", 0)
    ))

    starts = line_starts(original)
    content = list(original)  # character-level list
    edit_info = []
    for edit in sorted_edits:
        range_s = edit.get("range", {})
        start = range_s.get("start", {})
        end = range_s.get("end", {})
        s_line, s_char = start.get("line", 0), start.get("character", 0)
        e_line, e_char = end.get("line", 0), end.get("character", 0)
        new_text = edit.get("newText", "")

        # LSP-Spalten sind UTF-16-Code-Units, nicht Zeichen (R8-06).
        start_off = position_to_offset(original, s_line, s_char, starts=starts)
        end_off = position_to_offset(original, e_line, e_char, starts=starts)
        if start_off is None or end_off is None:
            return fmt_err(
                f"edit range out of file: line {s_line}..{e_line} "
                f"(file has {max(0, len(starts) - 1)} lines)"
            )

        edit_info.append({
            "range": f"L{s_line+1}:{s_char}–L{e_line+1}:{e_char}",
            "old_len": end_off - start_off,
            "new_len": len(new_text),
        })

        content[start_off:end_off] = list(new_text)

    formatted = "".join(content)

    # Generate a unified diff for preview
    original_lines = original.splitlines(keepends=True)
    formatted_lines = formatted.splitlines(keepends=True)
    diff_lines = list(_difflib.unified_diff(
        original_lines, formatted_lines,
        fromfile=f"a/{target.name}", tofile=f"b/{target.name}",
        lineterm="",
    ))

    result = {
        "path": str(target),
        "language": lang,
        "lsp_server": bridge.command,
        "edit_count": len(edits),
        "edit_details": edit_info,
        "diff": diff_lines,
        "dry_run": dry_run,
        "formatted_length": len(formatted),
        "original_length": len(original),
    }

    if dry_run:
        result["hint"] = "Re-run with dry_run=False to apply formatting."
        return fmt_ok(result)

    # Write formatted content back
    _denied = guard_write(target)
    if _denied:
        return fmt_err(_denied)
    _backup = write_source(target, formatted, encoding, backup=True)
    if _backup:
        result["backup"] = _backup
    result["applied"] = True
    return fmt_ok(result)


def _handle_code_format(args: dict, **kw: Any) -> str:
    return code_format_tool(
        path=args.get("path", ""),
        dry_run=args.get("dry_run", True),
        language=args.get("language"),
    )


# R53-33: Die Extra-Tools (completion, selection_range, linked_editing,
# prepare_rename, type_definition, implementations, signatures, action) liegen
# in lsp/extra/* und werden hier zentral fuer Dispatcher und Legacy-Handler
# validiert. Die Handler rufen die Tool-Funktionen ueber ihr Modul-Global auf;
# deshalb wird genau dieses Global ummantelt (die Original-Funktion bleibt fuer
# direkte Aufrufer unveraendert).
def _r53_guard_lsp_tool(op: str, tool):
    if getattr(tool, "_r53_arg_guarded", False):
        return tool
    import functools
    import inspect

    sig = inspect.signature(tool)

    @functools.wraps(tool)
    def _wrapped(*args, **kwargs):
        try:
            bound = sig.bind_partial(*args, **kwargs).arguments
        except TypeError:
            bound = {}
        raw_path = bound.get("path")
        if raw_path:
            try:
                if not Path(str(raw_path)).expanduser().exists():
                    return tool(*args, **kwargs)
            except OSError:
                pass
        problem = lsp_arg_problem(
            op,
            path=raw_path,
            line=bound.get("line"),
            character=bound.get("character"),
            start_line=bound.get("start_line"),
            end_line=bound.get("end_line"),
        )
        if problem is not None:
            return problem
        return tool(*args, **kwargs)

    setattr(_wrapped, "_r53_arg_guarded", True)
    return _wrapped


def _r53_install_extra_guards() -> None:
    from .extra import actions as _actions
    from .extra import completion as _completion
    from .extra import definition as _definition
    from .extra import signatures as _signatures

    targets = (
        (_completion, "code_completion_tool", "completion"),
        (_completion, "code_selection_range_tool", "selection_range"),
        (_completion, "code_linked_editing_tool", "linked_editing"),
        (_completion, "code_prepare_rename_tool", "prepare_rename"),
        (_definition, "code_type_definition_tool", "type_definition"),
        (_definition, "code_implementations_tool", "implementations"),
        (_signatures, "code_signatures_tool", "signatures"),
        (_actions, "code_action_tool", "action"),
    )
    for module, attr, op in targets:
        tool = getattr(module, attr, None)
        if tool is not None:
            setattr(module, attr, _r53_guard_lsp_tool(op, tool))


_r53_install_extra_guards()
