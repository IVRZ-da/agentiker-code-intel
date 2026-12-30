"""lsp/call_hierarchy.py — Call hierarchy tools (callers, callees, call hierarchy).

Extracted from tools_core.py.
"""
# ruff: noqa: E402, F401, F405
from __future__ import annotations

import json as _json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .._fmt import fmt_err, fmt_ok
from ..tools.symbols_extractor import resolve_symbol_position
from .bridge import (
    LSPBridge,
    _cached_read_lines,
    _find_workspace_root,
    _group_by_file,
    _location_to_dict,
    _read_context_lines,
    get_lsp_manager,
    logger,
)
from .heuristics import _auto_detect_identifier_column
from .tools_core import _detect_language_for_lsp, _resolve_target_and_lang, code_references_tool


def _try_lsp_callers(target, lang, line, col):
    """Try LSP callHierarchy/incomingCalls, return ``(callers, None)`` or ``(None, error_json)``."""
    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target)) if lang else None
    if not bridge or not bridge.ensure_initialized():
        return None, None
    try:
        lsp_results = bridge.incoming_calls(str(target), line - 1, col - 1)
        if not lsp_results:
            return None, None
        callers = []
        for item in lsp_results:
            file_path = LSPBridge._uri_to_path(item.get("uri", ""))
            rng = item.get("range", {})
            start = rng.get("start", {}) if isinstance(rng, dict) else {}
            sl = start.get("line", 0) + 1
            callers.append({
                "file": file_path, "line": sl,
                "name": item.get("name", ""), "kind": item.get("kind", 0),
            })
        return callers, None
    except Exception as exc:
        logger.debug("code_callers: LSP callHierarchy failed: %s", exc)
        return None, None


def _regex_call(text: str, identifier: str) -> bool:
    """Grobe Aufruf-Erkennung ohne Parser: ``name(`` als ganzes Wort."""
    import re as _re

    return _re.search(rf"\b{_re.escape(identifier)}\s*\(", text) is not None


def _looks_like_call(line_text: str, identifier: str, lang: Optional[str]) -> bool:
    """R31-04: echte Aufrufstelle statt Zeichen-Heuristik.

    Vorher galt jede Zeile mit ``(``, ``=`` oder ``return`` als Aufruf — damit
    waren ``x = target``, ``# target(x) ist alt`` und ``print(f'{target}')``
    Call-Sites. Fuer Python entscheidet jetzt der AST (ein ``Call``, dessen
    Funktion den Namen traegt), fuer andere Sprachen ein Wort-Regex plus
    Kommentarfilter.
    """
    stripped = line_text.strip()
    if not stripped or stripped.startswith(("#", "//", "/*", "*", "<!--")):
        return False
    # R33-B7b: ``@target`` ist kein Call-Knoten (nur ``@target(...)`` waere einer).
    # Ein Dekorator ruft das Symbol aber genauso auf — als Call-Site werten.
    if stripped.startswith("@") and identifier:
        deco = stripped.lstrip("@").split("(")[0].split(".")[-1].strip()
        if deco == identifier:
            return True
    if not identifier:
        return "(" in stripped
    if lang == "python":
        import ast as _ast
        import textwrap as _tw

        try:
            tree = _ast.parse(_tw.dedent(stripped))
        except SyntaxError:
            return _regex_call(stripped, identifier)
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Call):
                func = node.func
                name = (
                    func.id if isinstance(func, _ast.Name)
                    else func.attr if isinstance(func, _ast.Attribute)
                    else ""
                )
                if name == identifier:
                    return True
        return False
    return _regex_call(stripped, identifier)


def _callers_from_text_references(
    target: str, line: int, character: Optional[int], lang: Optional[str]
) -> List[dict]:
    """Call-Sites aus dem Text-Fallback von ``code_references_tool`` (R30-03).

    ``_fallback_reference_callers`` hatte nur ``bridge.find_references``; ohne
    Language-Server war die Antwort deshalb leer. Der Text-Fallback findet die
    Stellen auch dann — er liefert Import- und Deklarationszeilen mit, die hier
    herausgefiltert werden.
    """
    try:
        raw = code_references_tool(
            target, line, character, lang, include_declaration=False, _raw=True,
            # R42-P3-B8: der Aufrufer hat die Bridge schon gefragt; ein zweiter
            # Request liefert dieselbe leere Antwort.
            lsp_first=False,
        )
        data = _json.loads(raw) if isinstance(raw, str) else raw
    except Exception as exc:  # noqa: BLE001 — ein Fallback darf nie werfen
        logger.debug("_callers_from_text_references: reference search failed: %s", exc)
        return []
    if not isinstance(data, dict) or data.get("status") == "error":
        return []

    callers: List[dict] = []
    decl = Path(target).resolve()
    identifier = str((data.get("query") or {}).get("identifier") or "")
    for ref in data.get("references") or []:
        fpath = ref.get("file")
        ref_line = ref.get("line")
        if not fpath or not isinstance(ref_line, int):
            continue
        try:
            # Die Deklarationszeile ist kein Aufruf — der Text-Fallback kennt
            # ``include_declaration=False`` nicht.
            if ref_line == line and Path(fpath).resolve() == decl:
                continue
        except OSError:
            pass
        text = ref.get("text") or ""
        stripped = text.strip()
        if stripped.startswith(("def ", "async def ", "class ", "from ", "import ")):
            continue
        if _looks_like_call(stripped, identifier, lang):
            callers.append({
                "file": fpath,
                "line": ref_line,
                "column": ref.get("column"),
                "text": text[:120],
            })
    return callers


def _fallback_reference_callers(target, line, character, lang):
    """Fallback: use LSP find_references + heuristic filter to find callers."""
    from .bridge import LSPBridge
    from .heuristics import _auto_detect_identifier_column, _extract_identifier

    # R31-04: der Aufrufname wird fuer die AST-Pruefung der Kandidatenzeilen
    # gebraucht (vorher entschied nur das Vorhandensein von "(" / "=" / "return").
    try:
        identifier = _extract_identifier(str(target), int(line), character) or ""
    except Exception:
        identifier = ""

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target)) if lang else None
    locations = []
    lsp_ready = bool(bridge and bridge.ensure_initialized())
    if lsp_ready:
        assert bridge is not None  # fuer den Type-Checker
        try:
            # R10-B12: die Spalte wurde immer neu geraten, obwohl der Aufrufer
            # sie kennt — bei mehreren Symbolen in einer Zeile traf der
            # Fallback dann ein anderes als das angefragte.
            col = int(character) if character else (
                _auto_detect_identifier_column(str(target), int(line) - 1) or 1
            )
            locations = bridge.find_references(
                str(target), line - 1, col - 1, include_declaration=False
            ) or []
        except Exception:
            logger.debug("_fallback_reference_callers: find_references failed")
    if not locations:
        # R31-14: auch ein initialisierter Server, der [] liefert, ist kein
        # Beweis — der Text-Fallback findet die Stellen und bleibt sonst leer.
        return _callers_from_text_references(str(target), int(line), character, lang)

    by_file: Dict[str, list] = {}
    for loc in locations:
        fpath = LSPBridge._uri_to_path(loc.get("uri", ""))
        if not fpath:
            continue
        rng = loc.get("range", {}) or {}
        start = rng.get("start", {}) or {}
        ref_line = start.get("line", 0) + 1
        by_file.setdefault(fpath, []).append({"line": ref_line, "column": start.get("character", 0) + 1})
    callers = []
    for file_path, locations in by_file.items():
        try:
            lines_list = _cached_read_lines(file_path)
            for loc in locations:
                ln = loc.get("line", 0)
                if 1 <= ln <= len(lines_list):
                    line_text = lines_list[ln - 1]
                    if _looks_like_call(line_text, identifier, lang):
                        callers.append({
                            "file": file_path, "line": ln,
                            "column": loc.get("column"), "text": line_text[:120],
                        })
        except Exception as e:
            logger.debug("code_references_tool: processing LSP locations: %s", e)
            continue
    return callers


def _identifier_for_line(target: str, line: int, character, lang) -> str:
    """Symbolname an ``line`` (Spalte oder Symboltabelle)."""
    try:
        from .heuristics import _extract_identifier

        ident = _extract_identifier(str(target), int(line), character) or ""
    except Exception:  # noqa: BLE001
        ident = ""
    if ident:
        return ident
    try:
        from ..tools.symbols_extractor import _symbols_extract_single

        symbols, _total, _skip = _symbols_extract_single(
            Path(target), lang, None, None, False, None
        )
        for sym in symbols:
            if sym.get("line") == int(line) and sym.get("name"):
                return str(sym["name"])
    except Exception:  # noqa: BLE001
        pass
    return ""


def _comment_or_string_line(file_path: str, line: int) -> bool:
    """True, wenn ``line`` in Kommentar/Docstring/String liegt (kein Call-Site-Kandidat).

    t4: Der Text-Fallback zaehlte Doku-Zeilen als Aufrufer (Probe 2026-12-30:
    ``_write_guard.py:10``, Docstring „ruft vorher guard_write()“). Python: tokenize,
    andere Sprachen: Zeilenanfang-Heuristik.
    """
    if not file_path or not line:
        return False
    try:
        raw_text = Path(file_path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    lines = raw_text.splitlines()
    if not (1 <= int(line) <= len(lines)):
        return False
    raw = lines[int(line) - 1]
    stripped = raw.strip()
    if Path(file_path).suffix.lower() == ".py":
        import io
        import tokenize

        first_nonspace = len(raw) - len(raw.lstrip())
        try:
            for tok in tokenize.generate_tokens(io.StringIO(raw_text).readline):
                t_start, t_end = tok.start, tok.end
                if not (t_start[0] <= int(line) <= t_end[0]):
                    continue
                if tok.type == tokenize.STRING:
                    if t_start[0] < int(line) or t_start[1] == first_nonspace:
                        return True
                elif tok.type == tokenize.COMMENT:
                    if t_start[0] == int(line) and t_start[1] <= first_nonspace:
                        return True
        except (tokenize.TokenError, IndentationError):
            return False
        return False
    return stripped.startswith(("#", "//", "*", "/*", "--"))


def _callers_from_callgraph(target: str, line: int, character, lang) -> List[dict]:
    """t4: Aufrufer aus der Callgraph-DB (incoming ``calls``-Kanten)."""
    try:
        from .. import _call_graph as cg
    except Exception:  # noqa: BLE001
        return []
    identifier = _identifier_for_line(target, line, character, lang)
    if not identifier:
        return []
    try:
        root = cg._project_root_for(target)
        data = cg.callers_of(root, identifier, depth=1)
    except Exception:  # noqa: BLE001
        return []
    out: List[dict] = []
    for entry in data.get("direct") or []:
        fpath = str(entry.get("file") or "")
        ln = entry.get("line")
        if not fpath or not isinstance(ln, int):
            continue
        text = ""
        try:
            file_lines = _cached_read_lines(fpath)
            if 1 <= ln <= len(file_lines):
                text = file_lines[ln - 1][:120]
        except Exception:  # noqa: BLE001
            pass
        out.append({
            "file": fpath,
            "line": ln,
            "column": None,
            "text": text,
            "caller": entry.get("caller"),
        })
    return out


def code_callers_tool(
    path: str,
    line: Optional[int] = None,
    character: Optional[int] = None,
    language: Optional[str] = None,
    group_by_file: bool = False,
    symbol: Optional[str] = None,
) -> str:
    """Find call sites of a symbol (where it is invoked).

    Uses LSP ``callHierarchy/incomingCalls`` when a language server is
    available, falls back to reference-based heuristic filtering.

    ``symbol`` ist eine Alternative zu ``line`` (R12-02): das Tool bewirbt den
    symbolbasierten Aufruf, der Dispatcher verlangte aber ``line``.
    """

    from ..tools.symbols_extractor import resolve_target_line

    target_path, line, symbol_problem = resolve_target_line(path, line, symbol, language)
    if symbol_problem:
        return fmt_err(symbol_problem)
    if not line:
        return fmt_err("code_callers: line or symbol required — pass symbol= or line=")
    path = target_path or path
    line = int(line)
    target, lang, col_or_error = _resolve_target_and_lang(path, line, character, language)
    if target is None:
        return str(col_or_error)  # error JSON

    col = col_or_error if isinstance(col_or_error, int) else 0

    # ── Try LSP callHierarchy first ──
    callers, _ = _try_lsp_callers(target, lang, line, col)
    # R31-14: ein leeres callHierarchy-Ergebnis ist kein Beweis — pylsp liefert
    # fuer Dateien ohne Projektkontext regelmaessig [], obwohl Aufrufe existieren
    # (R29-05). Der Referenz-Fallback entscheidet dann.
    if callers:
        result = {
            "path": str(target), "method": "lsp_call_hierarchy",
            "query": {"line": line, "character": col},
            "caller_count": len(callers),
            "files_affected": len({c["file"] for c in callers}),
            "callers": callers,
        }
        if group_by_file:
            result["by_file"] = _group_by_file(callers)
        return fmt_ok(result)

    # ── Fallback: reference-based heuristic ──
    fallback = _fallback_reference_callers(str(target), line, character, lang)
    if isinstance(fallback, str):
        return fallback  # error JSON
    method = "fallback_heuristic"
    # R33-B7b: dritte Quelle immer dazunehmen und deduplizieren — sie findet
    # ``self.method()`` und ``@decorator``, die der Text-Fallback verliert.
    ast_extra = _callers_from_ast_tree(str(target), line, character, lang)
    if ast_extra:
        seen = {(str(c.get("file")), c.get("line")) for c in fallback}
        added = [c for c in ast_extra if (str(c.get("file")), c.get("line")) not in seen]
        if added:
            fallback = list(fallback) + added
            method = "fallback_heuristic+ast" if fallback != added else "ast_fallback"
    # t4: Callgraph-DB als vierte Quelle (incoming calls). Sie kennt Kanten aus
    # einem echten Parser statt Textzeilen und ist damit robuster als der
    # Zeilen-Filter, wenn kein LSP-Server laeuft.
    db_extra = _callers_from_callgraph(str(target), line, character, lang)

    def _ckey(entry: dict) -> tuple:
        try:
            return (str(Path(str(entry.get("file") or "")).resolve()), entry.get("line"))
        except Exception:  # noqa: BLE001
            return (str(entry.get("file") or ""), entry.get("line"))

    if db_extra:
        seen = {_ckey(c) for c in fallback}
        added = [c for c in db_extra if _ckey(c) not in seen]
        if added:
            fallback = list(fallback) + added
            method = "callgraph+" + method
    # Docstring-/Kommentar-Zeilen sind keine Aufrufstellen (Probe: _write_guard.py:10).
    fallback = [
        c for c in fallback
        if not _comment_or_string_line(str(c.get("file") or ""), int(c.get("line") or 0))
    ]
    if not fallback:
        return fmt_ok({
            "path": str(target), "query": {"line": line},
            "callers": [],
            "note": "Could not identify call sites via LSP/AST. Use code_references for raw usages.",
        })
    result = {
        "path": str(target), "method": method,
        "query": {"line": line, "character": character},
        "caller_count": len(fallback),
        "files_affected": len({c["file"] for c in fallback}),
        "callers": fallback,
    }
    if group_by_file:
        result["by_file"] = _group_by_file(fallback)
    return fmt_ok(result)


def _callers_from_ast_tree(target: str, line: int, character, lang) -> List[dict]:
    """R33-B7b: dritte Quelle — AST-Referenzsuche im Projektbaum.

    ``_fallback_reference_callers`` fragt den LSP und den Text-Fallback von
    ``code_references``; liefern beide nichts (kein Projektkontext, unaufgeloestes
    Symbol), blieben ``self.method()`` und ``@decorator`` unsichtbar. Die
    AST-Suche kennt nur den Dateibaum — und filtert mit derselben
    ``_looks_like_call``-Pruefung.
    """
    from ..tools.ast_edit_tools.base import _ast_search_references
    from .heuristics import _extract_identifier

    try:
        identifier = _extract_identifier(str(target), int(line), character) or ""
    except Exception:  # noqa: BLE001
        identifier = ""
    if not identifier:
        # Ohne Spalte (character=None) findet _extract_identifier nichts; dann
        # den Symbolnamen der Zeile aus der AST-Symboltabelle nehmen.
        try:
            from ..tools.symbols_extractor import _symbols_extract_single

            symbols, _total, _skip = _symbols_extract_single(
                Path(target), lang, None, None, False, None
            )
            for sym in symbols:
                if sym.get("line") == int(line) and sym.get("name"):
                    identifier = str(sym["name"])
                    break
        except Exception:  # noqa: BLE001
            identifier = ""
    if not identifier:
        return []
    try:
        root = _find_workspace_root(str(target))
    except Exception:  # noqa: BLE001
        root = str(Path(target).parent)

    out: List[dict] = []
    decl = Path(target).resolve()
    for ref in _ast_search_references(root, identifier, lang):
        text = ref.get("context") or ""
        try:
            if int(ref.get("line") or 0) == int(line) and Path(ref["file"]).resolve() == decl:
                continue
        except (OSError, ValueError):
            pass
        if _looks_like_call(text, identifier, lang):
            out.append({
                "file": ref["file"],
                "line": ref.get("line"),
                "column": None,
                "text": text.strip()[:120],
            })
    return out


def code_callees_tool(
    path: str,
    line: Optional[int] = None,
    language: Optional[str] = None,
    symbol: Optional[str] = None,
) -> str:
    """Find symbols CALLED BY a specific function/method.

    Uses LSP ``callHierarchy/outgoingCalls`` when available, falls back
    to AST extraction (call expressions inside the function body).

    ``symbol`` ist eine Alternative zu ``line`` (R12-02).
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    from ..tools.symbols_extractor import resolve_target_line

    target_path, line, symbol_problem = resolve_target_line(path, line, symbol, language)
    if symbol_problem:
        return fmt_err(symbol_problem)
    if not line:
        return fmt_err("code_callees: line or symbol required — pass symbol= or line=")
    path = target_path or path
    # R28-09: hier wurde nur ``path`` weitergereicht, gelesen wurde weiter
    # ``target`` — bei ``path=<projekt> symbol=x`` blieb das also das Verzeichnis
    # und der AST-Fallback lief in "[Errno 21] Is a directory".
    target = Path(path).expanduser().resolve()
    line = int(line)

    from .bridge import _detect_language_for_lsp as _dl
    lang = language or _dl(str(target))

    # ── Try LSP callHierarchy first ──
    # R17-11: ``_auto_detect_identifier_column`` erwartet eine 0-basierte Zeile
    # (wie alle anderen Aufrufer: ``lsp_line = int(line) - 1``). Hier stand die
    # 1-basierte — die Spalte kam damit aus der Folgezeile, und bei TS/JS ohne
    # ``def``-Praefix landete outgoing_calls auf dem falschen Token.
    col = _auto_detect_identifier_column(str(target), line - 1) or 1
    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target)) if lang else None
    if bridge and bridge.ensure_initialized():
        try:
            lsp_results = bridge.outgoing_calls(str(target), line - 1, col - 1)
            if lsp_results:
                callees = []
                for item in lsp_results:
                    file_path = LSPBridge._uri_to_path(item.get("uri", ""))
                    rng = item.get("range", {})
                    start = rng.get("start", {}) if isinstance(rng, dict) else {}
                    sl = start.get("line", 0) + 1
                    callees.append({
                        "file": file_path,
                        "line": sl,
                        "name": item.get("name", ""),
                        "kind": item.get("kind", 0),
                    })
                return fmt_ok({
                    "path": str(target),
                    "method": "lsp_call_hierarchy",
                    "query": {"line": line, "character": col},
                    "callee_count": len(callees),
                    "callees": callees,
                })
        except Exception as exc:
            logger.debug("code_callees: LSP callHierarchy failed: %s", exc)

    # ── Fallback: AST extraction ──
    from .heuristics import _ast_fallback_callees as _afc
    return _afc(str(target), line, lang)


def _walk_calls(
    bridge,
    seen: set,
    warnings: list,
    file_path: str,
    ln: int,
    ch: int,
    depth: int,
    max_depth: int,
    max_per_level: int,
    walk_fn,
    prefix: str = "",
) -> list[str]:
    """Generic recursive call walker for incoming/outgoing calls."""
    if depth <= 0:
        return []
    key = f"{prefix}{file_path}:{ln}"
    if key in seen:
        if prefix == "in:":
            return [f"    {'  ' * (max_depth - depth)}↺ {Path(file_path).name}:{ln} (cycle)"]
        return []
    seen.add(key)

    lsp_items = walk_fn(file_path, ln - 1, ch - 1)
    if not lsp_items:
        return []

    if len(lsp_items) > max_per_level:
        warnings.append(
            f"Level {max_depth - depth}: >{max_per_level} at {Path(file_path).name}:{ln}, truncated"
        )
        lsp_items = lsp_items[:max_per_level]

    lines = []
    for i, item in enumerate(lsp_items):
        callee_file = LSPBridge._uri_to_path(item.get("uri", ""))
        callee_name = item.get("name", "?")
        rng = item.get("range", {})
        start = rng.get("start", {}) if isinstance(rng, dict) else {}
        callee_line = start.get("line", 0)
        connector = "├── " if i < len(lsp_items) - 1 else "└── "
        indent = "    " if i < len(lsp_items) - 1 else "    "
        lines.append(f"{'  ' * depth}{connector}{Path(callee_file).name}:{callee_line + 1} — {callee_name}")
        children = _walk_calls(bridge, seen, warnings, callee_file, callee_line + 1, 1,
                              depth - 1, max_depth, max_per_level, walk_fn, prefix)
        for child in children:
            lines.append(f"{'  ' * depth}{indent}{child}")
    return lines


def code_call_hierarchy_tool(
    path: str,
    line: Optional[int] = None,
    character: Optional[int] = None,
    direction: str = "both",
    max_depth: int = 3,
    max_callers_per_level: int = 20,
    language: Optional[str] = None,
    symbol: Optional[str] = None,
    format: Optional[str] = None,
) -> str:
    """Find call hierarchy — incoming calls (who calls this) and outgoing calls (what this calls).

    Uses LSP callHierarchy with configurable transitive depth.
    Returns a formatted tree.

    ``line`` ist seit 0.6.64 optional: mit ``symbol`` allein wird die Position
    aufgeloest, bei Mehrdeutigkeit kommt eine Kandidatenliste (R10-C7).
    """
    from pathlib import Path

    # R42-P3-C21: ``format`` stand weder im Schema noch wurde es gelesen — der
    # Wert landete in ignored_fields und sah wie ein Fehler aus, ohne einer zu
    # sein. Jetzt ist er ein echter Parameter.
    _fmt_mode = str(format).strip().lower() if format is not None else "json"
    if _fmt_mode not in ("json", "tree"):
        return fmt_err(
            f"code_call_hierarchy: format={format!r} is not supported "
            "(valid: json, tree)"
        )

    if direction not in ("incoming", "outgoing", "both"):
        # R9-03: das Namespace-Schema erlaubt fuer code_graph auch 'LR'/'TD'
        # (Mermaid-Richtung von op=dependency_graph). Frueher fiel so ein Wert
        # durch beide Zweige und das Tool lieferte "" — der Agent sah eine
        # leere Antwort ohne Fehler.
        return fmt_err(
            f"code_call_hierarchy: invalid direction '{direction}' — expected one of "
            "incoming, outgoing, both. 'LR'/'TD' is the Mermaid direction of "
            "code_graph op=dependency_graph."
        )

    # R10-C7: line ist optional — mit symbol allein wird die Position aufgeloest.
    if not line:
        if not symbol:
            return fmt_err(
                "code_graph op=call_hierarchy needs line= (position) or symbol= (name)."
            )
        from ..tools.symbols_extractor import locate_symbol

        # R12-02: locate_symbol liefert die *Datei* mit. Ohne sie blieb ``path``
        # das Verzeichnis, die LSP-Bridge fand keinen Server und der Aufruf
        # endete mit dem irrefuehrenden "Path not found: <verzeichnis>".
        resolved_file, resolved_line, resolve_error = locate_symbol(
            path, symbol, language
        )
        if resolve_error:
            return fmt_err(resolve_error)
        line = int(resolved_line or 1)
        if resolved_file:
            path = resolved_file

    line = int(line)
    target, lang, col_or_error = _resolve_target_and_lang(path, line, character, language)
    if target is None:
        return str(col_or_error)
    col = int(col_or_error)
    # R39-P3-13: die Kappung war still — max_depth=2 und =10 lieferten dieselbe
    # Antwort, ohne dass der Payload den wirksamen Wert nannte.
    _requested_depth = max_depth
    max_depth = min(max_depth, 5)

    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target)) if lang else None
    if not bridge or not bridge.ensure_initialized():
        # R39-P2-20: der Pfad existiert; es fehlt der Language-Server.
        return fmt_err(
            f"No language server available for {lang} — install it or pass language= "
            f"(file exists: {path})"
        )

    seen: set = set()
    warnings: list[str] = []
    if _requested_depth > max_depth:
        warnings.append(f"max_depth {_requested_depth} capped to {max_depth}")
    sym_name = Path(str(target)).name
    result_lines: list[str] = []
    incoming: list[str] = []
    outgoing: list[str] = []

    if direction in ("incoming", "both"):
        result_lines.append(f"Incoming Calls ({sym_name}:{line}):")
        incoming = _walk_calls(
            bridge, seen, warnings, str(target), line - 1, col - 1,
            max_depth, max_depth, max_callers_per_level,
            bridge.incoming_calls, "in:",
        )
        result_lines.extend(incoming if incoming else ["  (none)"])

    if direction == "both":
        result_lines.append("")

    if direction in ("outgoing", "both"):
        result_lines.append(f"Outgoing Calls ({sym_name}:{line}):")
        outgoing = _walk_calls(
            bridge, seen, warnings, str(target), line - 1, col - 1,
            max_depth, max_depth, max_callers_per_level,
            bridge.outgoing_calls, "out:",
        )
        result_lines.extend(outgoing if outgoing else ["  (none)"])

    if warnings:
        result_lines.append("")
        for w in warnings:
            result_lines.append(f"⚠️ {w}")

    # R28-06: pylsp liefert keine callHierarchy-Daten. Dann stand hier
    # "(none)" mit status ok — an derselben Zeile findet ``callees`` über den
    # AST-Fallback 117 Aufrufe. Ein leeres Ergebnis ist keine Aussage.
    if not incoming and not outgoing:
        warnings.append(
            "no call-hierarchy data from the LSP server — use code_graph "
            "op=callers / op=callees (AST fallback) for a populated answer"
        )
        result_lines.append("")
        result_lines.append(f"⚠️ {warnings[-1]}")

    # R10-D5: war das einzige Op der Gruppe ohne Envelope — `format=json`
    # lieferte Prosa und `json.loads` scheiterte. `rendered` bleibt die
    # Baumdarstellung fuer Menschen, die Listen sind der Agenten-Pfad.
    payload = {
        "path": str(target),
        "line": line,
        "direction": direction,
        "incoming": incoming,
        "outgoing": outgoing,
        "rendered": "\n".join(result_lines),
        "format": _fmt_mode,
    }
    if _fmt_mode == "tree":
        # Der Textbaum IST das Ergebnis; die Listen bleiben daneben stehen,
        # damit ein Agent sie weiterverarbeiten kann.
        payload["tree"] = payload["rendered"]
    if warnings:
        payload["warnings"] = warnings
    if not incoming and not outgoing:
        # R28-06: status partial, damit ein Agent die leere Antwort nicht fuer
        # "niemand ruft das auf" haelt.
        payload["status"] = "partial"
    return fmt_ok(payload)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

CODE_CALL_HIERARCHY_SCHEMA = {
    "name": "code_call_hierarchy",
    "description": "Find call hierarchy — incoming and outgoing calls for a symbol."
                   "(what does this call). Uses LSP callHierarchy with configurable transitive depth. "
                   "Returns a formatted tree.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path"},
            "line": {"type": "integer", "description": "1-based line number"},
            "character": {"type": "integer", "description": "1-based column (auto-detected if omitted)"},
            "direction": {"type": "string", "enum": ["incoming", "outgoing", "both"], "description": "Direction of hierarchy (default: both)"},
            "max_depth": {"type": "integer", "description": "Maximum transitive depth (default: 3, max: 5)"},
            "max_callers_per_level": {"type": "integer", "description": "Max callers shown per level (default: 20)"},
            "language": {"type": "string", "description": "Language override"},
            "symbol": {"type": "string", "description": "Symbol name — resolves line= when omitted."},
            "format": {
                "type": "string",
                "enum": ["json", "tree"],
                "description": "json (default) = structured lists; tree = rendered call tree.",
            },
        },
"required": ["path"],
    },
}

CODE_CALLERS_SCHEMA = {
    "name": "code_callers",
    "description": (
        "Find call sites of a symbol — files and lines WHERE it is invoked. "
        "Requires a file or directory path plus line or symbol. Uses LSP references with heuristics."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "line": {"type": "integer", "description": "1-based line number where the callee is defined"},
            "character": {"type": "integer", "description": "1-based column position (optional, auto-detected)"},
            "language": {"type": "string", "description": "Language override (e.g. 'python'). Auto-detected from extension."},
            "group_by_file": {"type": "boolean", "description": "Group results by file to save tokens (default: False)"},
            "symbol": {"type": "string", "description": "Symbol name — resolves line= when omitted."},
        },
        "required": ["path"],
    },
}

CODE_CALLEES_SCHEMA = {
    "name": "code_callees",
    "description": (
        "Find symbols CALLED BY a specific function or method. "
        "Requires a file or directory path plus line or symbol. "
        "Uses AST-based extraction for Python/TS/JS; LSP fallback if available."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "line": {"type": "integer", "description": "1-based line number where the function is defined"},
            "language": {"type": "string", "description": "Language override (e.g. 'python'). Auto-detected from extension."},
            "symbol": {"type": "string", "description": "Symbol name — resolves line= when omitted."},
        },
        "required": ["path"],
    },
}


__all__ = [
    "code_callers_tool",
    "code_callees_tool",
    "code_call_hierarchy_tool",
    "_try_lsp_callers",
    "_fallback_reference_callers",
    "CODE_CALL_HIERARCHY_SCHEMA",
    "CODE_CALLERS_SCHEMA",
    "CODE_CALLEES_SCHEMA",
]
