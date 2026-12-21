"""tools/capsule.py — Capsule tool: one-shot symbol overview.

Native implementation (no re-export from code_tools).
Provides code_capsule_tool, CODE_CAPSULE_SCHEMA, and _handle_code_capsule
with all helper functions defined inline.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from .._fmt import fmt_err, fmt_json
from .._logging import setup_logger as _setup_code_intel_logger
from .path_hints import path_error

logger = _setup_code_intel_logger(__name__)


def _capsule_symbol_span(sym: dict) -> tuple:
    """1-basierte Spanne eines Symbol-Eintrags.

    R42-P2-07: der Extraktor liefert ``line``/``end_line``, nicht ``start_line``.
    Der alte Zugriff las ``0`` und damit war jedes Symbol "enthalten" — die
    Auswahl fiel auf den ersten Eintrag der Datei, nicht auf den umschliessenden.
    """
    sl = sym.get("start_line")
    if sl is None:
        sl = sym.get("line", 0)
    el = sym.get("end_line", sl)
    try:
        sl_i = int(sl or 0)
        el_i = int(el if el is not None else sl_i)
    except (TypeError, ValueError):
        return (0, 0)
    return (sl_i, el_i)


def _capsule_find_symbol(symbols: list, line: int) -> Optional[dict]:
    """Finde den Symbol-Eintrag der die angegebene Zeile enthält (engste Spanne)."""
    best = None
    best_span = None
    for sym in symbols:
        sl, el = _capsule_symbol_span(sym)
        if sl and sl <= line <= el:
            span = el - sl
            if best_span is None or span < best_span:
                best, best_span = sym, span
    return best


def _capsule_get_definition(target: str, line: int, lang: Optional[str]) -> dict:
    """Rufe LSP Definition für das Symbol ab (direkt via Bridge, kein fmt_ok)."""
    try:
        from ..lsp.bridge import get_lsp_manager
        from ..lsp_bridge import _auto_detect_identifier_column

        manager = get_lsp_manager()
        bridge = manager.get_bridge(lang, target) if lang else None
        if bridge is None:
            return {"error": f"No LSP bridge for {lang}"}
        # Spalte 0 zeigt auf "def"/"function" — LSP braucht den Identifier.
        col = _auto_detect_identifier_column(target, line - 1) or 1
        locations = bridge.goto_definition(target, line - 1, col - 1)
        if locations:
            return {"definition": locations[0], "count": len(locations)}
        return {"error": "No definition found"}
    except Exception as exc:
        return {"error": str(exc)}


def _capsule_path_of(loc: dict) -> str:
    """Dateipfad einer LSP-Location (R42-P3-C18).

    LSP-Referenzen tragen ``uri`` (``file:///…``), der Text-Fallback ``file``.
    Vorher stand derselbe Schluessel je nach Quelle in zwei Formaten im selben
    ``top_references``-Array. ``impact`` wandelt seit R28 genauso um.
    """
    raw = loc.get("file") or loc.get("uri") or ""
    if not isinstance(raw, str):
        return str(raw)
    if raw.startswith("file://"):
        try:
            from ..lsp._uris import uri_to_path

            return uri_to_path(raw)
        except Exception:  # noqa: BLE001 — Pfad bleibt lieber roh als falsch
            return raw
    return raw


def _location_line(loc: dict) -> Optional[int]:
    """R31-09: Zeile einer LSP-Location (1-basiert fuer die Antwort).

    LSP liefert ``range.start.line`` 0-basiert; ein Top-Level ``line`` gibt es
    nicht — ``loc.get("line")`` war deshalb immer ``None``.
    """
    rng = loc.get("range") or {}
    start = rng.get("start") or {}
    line = start.get("line")
    if isinstance(line, int):
        return line + 1
    fallback = loc.get("line")
    return fallback if isinstance(fallback, int) else None


def _capsule_get_references(
    target: str, line: int, matched: Optional[dict], lang: Optional[str]
) -> dict:
    """Rufe LSP References ab und gruppiere Top-5 (direkt via Bridge, kein fmt_ok)."""
    try:
        from ..lsp.bridge import get_lsp_manager

        manager = get_lsp_manager()
        bridge = manager.get_bridge(lang, target) if lang else None
        if bridge is None:
            return {"total": 0, "top": [], "files": 0}
        # Symbole tragen kein start_column; ohne Auto-Erkennung landete die
        # Suche auf "def" und lieferte null Referenzen.
        char = (matched.get("start_column", 0) or 0) - 1 if matched else -1
        if char < 0:
            from ..lsp_bridge import _auto_detect_identifier_column

            char = (_auto_detect_identifier_column(target, line - 1) or 1) - 1
        refs = bridge.find_references(target, line - 1, char, include_declaration=False)
    except Exception:
        logger.debug("capsule: find_references failed")
        return {"total": 0, "top": [], "files": 0}

    if not refs:
        # R31-15: ein leerer LSP-Befund ist kein Beweis — pylsp liefert fuer
        # Dateien ohne Projektkontext regelmaessig nichts (R29-05). Der
        # AST-gefilterte Text-Fallback liefert nur echte Aufrufstellen.
        try:
            from ..lsp.call_hierarchy import _callers_from_text_references

            refs = _callers_from_text_references(target, line, char + 1, lang) or []
        except Exception:
            logger.debug("capsule: Text-Fallback failed")
            refs = []

    # Gruppiere nach Datei
    by_file: Dict[str, list] = {}
    for loc in refs:
        fp = _capsule_path_of(loc)
        by_file.setdefault(fp, []).append(loc)

    top_refs = []
    total_refs = 0
    for fpath, locations in sorted(by_file.items(), key=lambda kv: -len(kv[1]))[:5]:
        total_refs += len(locations)
        top_refs.append({
            "file": fpath,
            # R31-09: LSP-Locations tragen range.start.line, kein Top-Level "line".
            "lines": [_location_line(loc) for loc in locations[:3]],
            "count": len(locations),
        })
    return {"total": total_refs, "top": top_refs, "files": len(by_file)}


def _capsule_extract_doc(target: Path, matched: Optional[dict], line: int) -> str:
    """Extrahiere Docstring/Kommentar oberhalb des Symbols."""
    from .._limits import file_problem as _file_problem

    if _file_problem(target) is not None:  # R45-C-02: kein Traceback im Doc-Pfad
        return ""
    try:
        file_lines = target.read_text("utf-8", errors="replace").split("\n")
        if matched:
            sym_line = matched.get("start_line", line) - 1
            comment_lines = []
            for i in range(sym_line - 1, -1, -1):
                stripped = file_lines[i].strip()
                if (
                    stripped.startswith("#")
                    or stripped.startswith("//")
                    or stripped.startswith("/*")
                    or stripped.startswith("*")
                ):
                    comment_lines.insert(0, stripped.lstrip("#/* "))
                elif stripped == "" or stripped.startswith("@") or stripped.startswith("["):
                    continue
                else:
                    break
            return " | ".join(comment_lines[:3])
    except Exception as e:
        logger.debug("_capsule_extract_docstring: error extracting docstring: %s", e)
        pass
    return ""


def _capsule_find_tests(
    target: str, line: int, matched: Optional[dict], lang: Optional[str]
) -> list:
    """Finde Test-Dateien die dieses Symbol referenzieren (direkt via Bridge)."""
    try:
        from ..lsp.bridge import get_lsp_manager

        manager = get_lsp_manager()
        bridge = manager.get_bridge(lang, target) if lang else None
        if bridge is None:
            return []
        # Symbole tragen kein start_column; ohne Auto-Erkennung landete die
        # Suche auf "def" und lieferte null Referenzen.
        char = (matched.get("start_column", 0) or 0) - 1 if matched else -1
        if char < 0:
            from ..lsp_bridge import _auto_detect_identifier_column

            char = (_auto_detect_identifier_column(target, line - 1) or 1) - 1
        refs = bridge.find_references(target, line - 1, char, include_declaration=False)
        if not refs:
            return []
        test_files = set()
        for loc in refs:
            fp = _capsule_path_of(loc)
            if "test" in fp.lower() or "spec" in fp.lower():
                test_files.add(fp)
        return sorted(test_files)[:3]
    except Exception:
        logger.debug("capsule: test file collection failed")
        return []


def code_capsule_tool(
    path: str,
    line: Optional[int] = None,
    language: Optional[str] = None,
    include_tests: bool = False,
    symbol: Optional[str] = None,
) -> str:
    """One-shot compact symbol capsule: signature, docs, definition, top refs, imports.

    Reduces multiple tool calls (code_symbols + code_definition + code_references
    + read_file) into a single token-efficient JSON block.

    ``line`` oder ``symbol``: die Zeile ist der direkte Weg, der Name der
    beworbene. Vorher war ``line`` Pflicht, obwohl das Schema ``symbol`` in der
    Beschreibung fuehrte — jeder Aufruf mit Namen scheiterte an
    "requires line". Der Name wird ueber ``resolve_symbol_position`` aufgeloest
    (SKILL-Regel 15).
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(path_error(path))

    # R45-C-02: unlesbare Datei lieferte einen PermissionError statt einer Antwort.
    from .._limits import file_problem as _file_problem

    _read_problem = _file_problem(target)
    if _read_problem:
        return fmt_err(f"Cannot read {path}: {_read_problem}")

    if line in (None, "", 0):
        if not symbol:
            return fmt_err(
                f"code_capsule: 'line' oder 'symbol' fehlt. "
                f'Fertig: code_search op="symbols" path="{path}" liefert die '
                f'Zeilennummern, dann op="capsule" path="{path}" line=<N>.'
            )
        from .symbols_extractor import resolve_symbol_position

        resolved, _char, err = resolve_symbol_position(
            str(target), symbol, language
        )
        if resolved is None:
            return fmt_err(
                f"code_capsule: Symbol '{symbol}' nicht aufgeloest"
                + (f" ({err})" if err else "")
                + f'. Fertig: code_search op="symbols" path="{path}" '
                'pattern="<name>" zeigt die Treffer samt Zeile.'
            )
        line = resolved
    try:
        line = int(line)
    except (TypeError, ValueError):
        return fmt_err(f"code_capsule: 'line' muss eine Zahl sein (got: {line!r})")

    # Lazy import to avoid circular dependency: tools.symbols loads via tools.__init__
    # and tools.__init__ imports from tools.capsule.
    from ..tools.base import detect_language
    from ..tools.symbols import _symbols_extract_single

    lang = language or detect_language(str(target))

    # 1. Symbol metadata via direkte Extraktion
    if lang is None:
        from .path_hints import unsupported_language_error

        return fmt_err(unsupported_language_error(path))
    _symbols, _ = _symbols_extract_single(target, lang, None, None, True, None)
    matched = _capsule_find_symbol(_symbols, line)

    # 2. Definition
    # R42-P2-07: lag ``line`` im Rumpf eines Symbols, fragte goto_definition den
    # Identifier an genau dieser Zeile — der Payload nannte dann einen anderen
    # Namen (symbol "caller", definition "used_helper"). Die Definition gehoert
    # zum Symbol, also an dessen Deklarationszeile.
    _def_at = line
    if matched:
        _sym_start, _ = _capsule_symbol_span(matched)
        if _sym_start and _sym_start != line:
            _def_at = _sym_start
    def_data = _capsule_get_definition(str(target), _def_at, lang)

    # 3. Top references
    refs_result = _capsule_get_references(str(target), line, matched, lang)

    # 4. Docstring / heading
    doc_preview = _capsule_extract_doc(target, matched, line)

    capsule = {
        "path": str(target),
        "line": line,
        # R31-10: die Zeilenfelder dieses Payloads sind 1-basiert, die
        # LSP-Range in 'definition' bleibt roh (0-basiert).
        "line_base": "1-based",
        "symbol": matched.get("name") if matched else None,
        "kind": matched.get("kind") if matched else None,
        "signature": matched.get("signature") if matched else None,
        "doc_preview": doc_preview[:300],
        "definition": def_data.get("definition") if isinstance(def_data, dict) else None,
        "reference_count": refs_result["total"],
        "top_references": refs_result["top"],
        "files_affected": refs_result["files"],
    }

    # R42-P3-C19: ``_capsule_get_definition`` meldet "No LSP bridge",
    # "No definition found" und Exceptions — der Payload warf die Meldung weg
    # und lieferte ``definition: null`` ohne Grund.
    if isinstance(def_data, dict) and def_data.get("error") and not def_data.get("definition"):
        capsule["definition_error"] = def_data["error"]
        capsule["status"] = "partial"
        capsule.setdefault("warnings", []).append(
            f"definition not resolved: {def_data['error']}"
        )

    # 5. Optional: find tests referencing this symbol
    if include_tests:
        capsule["test_files"] = _capsule_find_tests(str(target), line, matched, lang)

    if _def_at != line:
        # R42-P2-07: die Abweichung wird benannt, nicht stillschweigend gedreht.
        capsule["definition_for"] = {
            "symbol": capsule.get("symbol"),
            "line": _def_at,
            "reason": (
                "the requested line was inside the symbol body; the definition "
                "was resolved at the declaration line"
            ),
        }

    if isinstance(capsule.get("definition"), dict):
        capsule["definition"]["line_base"] = "0-based (LSP raw)"

    return fmt_json(capsule)


CODE_CAPSULE_SCHEMA = {
    "name": "code_capsule",
    "description": (
        "One-shot compact symbol capsule: signature, short doc, "
        "definition location, top references, and imports for a symbol. "
        "Use this INSTEAD of multiple separate calls to code_symbols, code_definition, "
        "and code_references for a quick understanding of a symbol."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "File path containing the symbol",
            },
            "line": {
                "type": "integer",
                "description": "1-based line (optional if symbol given)",
            },
            "symbol": {
                "type": "string",
                "description": "Symbol name (resolves the line)",
            },
            "language": {
                "type": "string",
                "description": "Language override (auto-detected)",
            },
            "include_tests": {
                "type": "boolean",
                "description": "Include test files referencing it (default: false)",
            },
        },
        "required": ["path"],
    },
}


def _handle_code_capsule(args, **kw):
    return code_capsule_tool(
        path=args.get("path", ""),
        # Kein int()-Cast auf 0: "weggelassen" muss "weggelassen" bleiben,
        # sonst greift die symbol-Aufloesung nie (SKILL-Regel 14).
        line=args.get("line"),
        language=args.get("language"),
        include_tests=args.get("include_tests", False),
        symbol=args.get("symbol"),
    )


__all__ = [
    "code_capsule_tool",
    "CODE_CAPSULE_SCHEMA",
    "_handle_code_capsule",
]
