"""Extracted from code_tools.py — search_extractor."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .._dep_hint import missing_message
from .._fmt import fmt_err, fmt_ok
from .._logging import setup_logger as _setup_code_intel_logger
from .path_hints import path_error, walk_files
from .base import (
    _EXT_TO_LANG,
    _get_language,
    _get_parser,
    detect_language,
)

logger = _setup_code_intel_logger(__name__)

# R29-06: harte Schranken fuer den Verzeichnis-Scan. Ohne sie lief pro Endung
# ein ungebremstes rglob ueber den ganzen Baum; lag die „Wurzel“ im Elternbaum
# eines Temp-Verzeichnisses, blockierte der Aufruf minutenlang (die Testsuite
# hing an test_go_function_definition).
_DIR_SCAN_MAX_FILES = 3000
# t7: Textsuche-Fallback fuer Verzeichnisse ohne Quelldateien (Docs-Ordner).
_TEXT_FALLBACK_SUFFIXES = (
    ".md", ".markdown", ".rst", ".txt", ".adoc", ".org",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
)
_TEXT_FALLBACK_MAX_BYTES = 512 * 1024
_DIR_SCAN_MAX_DEPTH = 12
_DIR_SCAN_TIME_S = 5.0


# ---------------------------------------------------------------------------
# code_search — AST-aware structural search via tree-sitter Query
# ---------------------------------------------------------------------------

# Preset queries for common patterns (user can also pass raw queries)
_CODE_SEARCH_PRESETS = {
    "function_calls": {
        "python": "(call function: (identifier) @func) @call",
        "typescript": "(call_expression function: (identifier) @func) @call",
        "javascript": "(call_expression function: (identifier) @func) @call",
        "rust": "(call_expression function: (identifier) @func) @call",
        "rattle": "(call_expression function: (identifier) @func) @call",
        "go": "(call_expression function: (identifier) @func) @call",
        "java": "(method_invocation name: (identifier) @func) @call",
    },
    "string_literals": {
        "python": '(string) @str',
        "typescript": '(string) @str',
        "javascript": '(string) @str',
        "rust": '(string_literal) @str',
        "rattle": '(string_literal) @str',
        "go": '(interpreted_string_literal) @str',
        "java": '(string_literal) @str',
    },
    "imports": {
        "python": "(import_statement) @import\n(import_from_statement) @import",
        "typescript": "(import_statement) @import",
        "javascript": "(import_statement) @import",
        "rust": "(use_declaration) @import",
        "rattle": "(use_declaration) @import",
        "go": "(import_declaration) @import",
        "java": "(import_declaration) @import",
    },
    "decorator_calls": {
        "python": "(decorator) @deco",
        "typescript": "(decorator) @deco",
        "javascript": "(decorator) @deco",
    },
    "try_catch": {
        "python": "(try_statement) @tc",
        "typescript": "(try_statement) @tc",
        "javascript": "(try_statement) @tc",
        "java": "(try_statement) @tc",
    },
    "return_stmts": {
        "python": "(return_statement) @ret",
        "typescript": "(return_statement) @ret",
        "javascript": "(return_statement) @ret",
        "rust": "(return_expression) @ret",
        "rattle": "(return_expression) @ret",
        "go": "(return_statement) @ret",
        "java": "(return_statement) @ret",
    },
    "assignments": {
        "python": "(assignment left: (_) @lhs right: (_) @rhs) @assign",
        "typescript": "(assignment_expression left: (_) @lhs right: (_) @rhs) @assign",
        "javascript": "(assignment_expression left: (_) @lhs right: (_) @rhs) @assign",
        "rust": "(assignment_expression left: (_) @lhs right: (_) @rhs) @assign",
        "rattle": "(assignment_expression left: (_) @lhs right: (_) @rhs) @assign",
        "go": "(short_var_declaration left: (_) @lhs right: (_) @rhs) @assign",
    },
    "lets": {
        "rust": "(let_declaration) @let",
        "rattle": "(let_declaration) @let\n(let_expression) @let",
    },
    "definitions": {
        "rattle": (
            "(function_item name: (identifier) @name) @def\n"
            "(function_signature_item name: (identifier) @name) @def\n"
            "(struct_item name: (type_identifier) @name) @def\n"
            "(enum_item name: (type_identifier) @name) @def\n"
            "(union_item name: (type_identifier) @name) @def\n"
            "(trait_item name: (type_identifier) @name) @def\n"
            "(const_item name: (identifier) @name) @def\n"
            "(static_item name: (identifier) @name) @def\n"
            "(type_item name: (type_identifier) @name) @def\n"
            "(ghost_item name: (identifier) @name) @def\n"
            "(enum_variant name: (identifier) @name) @def\n"
            "(field_declaration name: (field_identifier) @name) @def\n"
            "(associated_type name: (type_identifier) @name) @def\n"
            "(macro_definition name: (identifier) @name) @def"
        ),
    },
    "contracts": {
        "rattle": "(contract_clause) @contract",
    },
    "ghost": {
        "rattle": (
            '(contract_clause "ghost" @kw) @ghost\n'
            '(field_declaration "ghost" @kw) @ghost\n'
            "(ghost_item) @ghost\n"
            "(ghost_use) @ghost"
        ),
    },
    "prove": {
        "rattle": "(prove_expression) @prove",
    },
    "member_calls": {
        "typescript": "(call_expression function: (member_expression property: (property_identifier) @method) @call) @member_call",
        "javascript": "(call_expression function: (member_expression property: (property_identifier) @method) @call) @member_call",
        "python": "(call function: (attribute attribute: (identifier) @method) @call) @member_call",
        "go": "(call_expression function: (selector_expression field: (field_identifier) @method) @call) @member_call",
        "java": "(method_invocation name: (identifier) @method) @member_call",
        "rust": "(call_expression function: (field_expression field: (field_identifier) @method) @call) @member_call",
        "rattle": "(call_expression function: (field_expression field: (field_identifier) @method) @call) @member_call",
    },
}

# Alias presets to common names
_PRESET_ALIASES = {
    "calls": "function_calls",
    "strings": "string_literals",
    "imports": "imports",
    "decorators": "decorator_calls",
    "try": "try_catch",
    "catch": "try_catch",
    "methods": "member_calls",
    "returns": "return_stmts",
    "assigns": "assignments",
    "defs": "definitions",
}


# ---------------------------------------------------------------------------
# Text-Fallback-Erkennung
# ---------------------------------------------------------------------------
# ``op=search`` wirbt mit "Suche", erwartet aber eine tree-sitter-Query.
# Gemessen (30 Tage, state.db): 34 von 217 search-Calls endeten mit
# "Invalid tree-sitter query" — jeder Treffer mit Bindestrich, Leerzeichen
# oder Umlaut ("tree-sitter", "def foo", "code_*"). Ein Nicht-Pattern ist
# aber eine legitime Suchanfrage und wird jetzt als Text gesucht.
_TS_SYNTAX = re.compile(r"[()@]")
_WORD_IDENT = re.compile(r"[A-Za-z_][\w.]*")


def _looks_like_ts_query(query: str) -> bool:
    """True, wenn der String tree-sitter-Syntax enthaelt (Klammer oder @-Capture)."""
    return bool(_TS_SYNTAX.search(query or ""))


def _is_plain_identifier(query: str) -> bool:
    """True fuer ``createTask``/``os.path``: Wortgrenzen-Suche statt Teilstring."""
    return bool(_WORD_IDENT.fullmatch((query or "").strip()))


def _looks_like_error_payload(text) -> bool:
    """True, wenn *text* eine Fehlermeldung von ``fmt_err`` ist (R39-P3-14).

    ``fmt_err`` liefert im JSON-Modus ein Objekt, im Legacy-/Panel-Modus aber
    einen Rahmen (``╭``…). Die Pruefung per ``startswith("{")`` hielt den
    Panel-Text fuer eine Query und kompilierte ihn ("Invalid syntax at row 0")
    statt "Unknown preset" zu melden.
    """
    if not isinstance(text, str):
        return False
    head = text.lstrip()
    # R53-07: ein Suchtext, der zufaellig mit "[q" oder "{" beginnt
    # (query="["), ist keine Fehlermeldung — nur ein JSON-Objekt mit
    # error/status gilt hier als Payload.
    if head.startswith("{"):
        try:
            parsed = json.loads(head)
        except (TypeError, ValueError):
            return False
        return isinstance(parsed, dict) and ("error" in parsed or "status" in parsed)
    if head.startswith("["):
        return False
    if head[:1] in ("╭", "┌", "│", "\u256d"):
        return True
    return False


def _resolve_preset(preset: str, lang_key: str) -> Optional[str]:
    """Resolve a preset name to a tree-sitter query string."""
    canonical = _PRESET_ALIASES.get(preset, preset)
    lang_queries = _CODE_SEARCH_PRESETS.get(canonical)
    if lang_queries is None:
        return None
    query = lang_queries.get(lang_key)
    if query is None and lang_key == "tsx":
        # R39-P2-12: detect_language liefert fuer .tsx den Key "tsx", die Presets
        # fuehren nur "typescript". Ohne diesen Fallback war jede Preset-Suche auf
        # einer .tsx-Datei eine leere Query (“Invalid syntax at row 0, column 0”).
        query = lang_queries.get("typescript")
    return query


def _ts_query_example(lang_key: str) -> str:
    """Beispiel-Query fuer Fehlermeldungen (Fallback: function_calls/Python)."""
    presets = _CODE_SEARCH_PRESETS.get("function_calls") or {}
    if lang_key == "tsx" and presets.get("typescript"):
        # t8 R1: tsx-Dateien nutzen die typescript-Grammatik; ohne Alias war das
        # Python-Beispiel fuer tsx ungueltig ("Invalid node type call").
        return presets["typescript"]
    return (
        presets.get(lang_key)
        or presets.get("python")
        or "(call function: (identifier) @func) @call"
    )


def _ts_query_error_details(error_text: str, lang_key: str) -> dict:
    """Strukturierte Query-Syntaxfehler-Details (t8).

    Extrahiert Zeile/Spalte aus der tree-sitter-Meldung ("Invalid syntax at
    row 0, column 6"), nennt eine gueltige Beispiel-Query der Datei-Sprache und
    verweist fuer Symbolnamen auf op=symbols/search.
    """
    import re as _re

    text = str(error_text or "")
    match = _re.search(r"row\s+(\d+)\s*,\s*column\s+(\d+)", text)
    row = int(match.group(1)) if match else None
    col = int(match.group(2)) if match else None
    example = _ts_query_example(lang_key)
    where = (
        f"Zeile {row + 1}, Spalte {col + 1} (tree-sitter row {row}, column {col})"
        if row is not None and col is not None
        else "Zeile/Spalte unbekannt"
    )
    hint = (
        f"Query-Syntaxfehler: {where}. Gueltiges Beispiel fuer {lang_key}: "
        f"query={example!r} (oder preset='function_calls', pattern='<name>'). "
        'Fuer Symbolnamen: op=symbols/search (code_search op="symbols" pattern=<name>) '
        "oder op=search pattern=<name>."
    )
    return {
        "message": text,
        "language": lang_key,
        "row": row,
        "column_zero_based": col,
        "line": row + 1 if row is not None else None,
        "column": col + 1 if col is not None else None,
        "example_query": example,
        "hint": hint,
    }


def validate_query_syntax(query: str, lang_key: str) -> Optional[dict]:
    """Validiert eine tree-sitter-Query vor dem Lauf; None = syntaktisch ok."""
    if not query or not str(query).strip():
        return None
    try:
        from tree_sitter import Query
        lang = _get_language(lang_key)
        if lang is None:
            return None
        Query(lang, query)
        return None
    except Exception as exc:  # noqa: BLE001 — Compile-Fehler ist ein Befund
        return _ts_query_error_details(str(exc), lang_key)


def _with_query_error_fields(data: dict, details: Optional[dict]) -> dict:
    """Haengt query_error/example_query/hint an eine Fallback-Antwort an (t8)."""
    if not details:
        return data
    data["query_error"] = details
    data["example_query"] = details.get("example_query")
    _prev = str(data.get("hint") or "").strip()
    _new = str(details.get("hint") or "").strip()
    data["hint"] = f"{_prev} {_new}".strip() if _prev else _new
    if details.get("line") is not None:
        data["query_error_text"] = (
            f"Zeile {details['line']}, Spalte {details['column']}: "
            f"{details.get('message', '')}"
        )
    else:
        data["query_error_text"] = (
            f"Zeile/Spalte unbekannt: {details.get('message', '')}"
        )
    return data


def code_search_tool(
    path: str,
    query: Optional[str] = None,
    preset: Optional[str] = None,
    pattern: Optional[str] = None,
    language: Optional[str] = None,
    max_results: int = 50,
    _raw: bool = False,
) -> str:

    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err(missing_message())
    """AST-aware structural code search using tree-sitter Query API.

    Supports three modes:
    1. Raw tree-sitter query (via 'query' param)
    2. Named preset like 'function_calls', 'imports', 'try_catch', etc.
    3. Simple text pattern filter on captured nodes (via 'pattern' param)

    Accepts both files and directories (recursive scan of supported files).
    """
    target = Path(path).expanduser().resolve()

    if not target.exists():
        return fmt_err(path_error(path))

    # Eine Semantik fuer alle Ops: 0 = unbegrenzt (R8-17). Vorher bedeutete
    # max_results=0 bei op=search „sofort aufhoeren“ und bei op=symbols
    # „alles“ — derselbe dokumentierte Wert, zwei Ergebnisse.
    #
    # R35-06: 0 blieb stillschweigend „alles“ (486 Treffer ohne Hinweis), und
    # negative Werte waren ebenfalls eine Kurzform fuer „alles“ — anders als bei
    # `blame` (R12-08: negative Werte sind keine Kurzform). Jetzt: negativ =
    # Fehler, 0 = unbegrenzt **benannt**.
    if isinstance(max_results, bool) or not isinstance(max_results, int):
        return fmt_err(f"max_results must be an integer (got: {max_results!r}).")
    if max_results < 0:
        return fmt_err(
            f"max_results must be >= 0 (got {max_results}); 0 means unlimited, "
            "a negative value is not a short form for it."
        )
    unlimited = max_results == 0
    if unlimited:
        max_results = 10**9

    if target.is_file():
        out = _code_search_single_file(
            target, query, preset, pattern, language, max_results, _raw=_raw
        )
    else:
        # Directory: scan all supported files recursively
        out = _code_search_directory(
            target, query, preset, pattern, language, max_results, _raw=_raw
        )
    return _with_limit_notes(out, unlimited)


def _with_limit_notes(out: str, unlimited: bool) -> str:
    """R35-06: benennt "0 = unbegrenzt" und erklaert eine Kappung.

    `symbols`/`duplicates` sagen ``{dropped, of, hint}``; `search` schwieg. Die
    Gesamtzahl ist hier nicht berechenbar (der Scan bricht beim Deckel ab), also
    wird gesagt, dass `match_count` der Deckel ist — statt eine Zahl zu erfinden.
    """
    try:
        data = json.loads(out)
    except (TypeError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    changed = False
    if unlimited:
        data["max_results"] = "unlimited"
        data["max_results_note"] = (
            "max_results=0 bedeutet unbegrenzt (R8-17) — diese Antwort ist nicht gekappt."
        )
        changed = True
    if data.get("truncated") is True and "hint" not in data:
        data["match_count_is_capped"] = True
        data["hint"] = (
            "match_count ist der Ausgabe-Deckel (max_results), nicht die Zahl der "
            "Vorkommen. Fuer die Gesamtzahl max_results erhoehen."
        )
        changed = True
    return json.dumps(data) if changed else out


def _code_search_single_file(
    target: Path,
    query: Optional[str] = None,
    preset: Optional[str] = None,
    pattern: Optional[str] = None,
    language: Optional[str] = None,
    max_results: int = 50,
    _raw: bool = False,
) -> str:
    """Run code_search on a single file."""
    lang_key = detect_language(str(target), language)
    if lang_key is None:
        # A3 (Oekonomie): Textdateien (.md/.json/...) und endungslose Skripte
        # liefen hier in eine Sackgasse ("Unsupported language"), obwohl
        # op=search eine Textsuche ist und keinen Parser braucht. Mit
        # query/pattern liefert die Datei jetzt Treffer statt eines Fehlerturns.
        ident = (query or pattern or "").strip()
        if ident:
            return _identifier_search_in_file(
                target, ident, max_results, _raw, language,
                literal=True,
                note=("Datei hat keine AST-Sprache — Textsuche (Teilstring, "
                      "case-insensitiv); Inhalt: read_file (offset/limit)"),
            )
        from .path_hints import unsupported_language_error

        return fmt_err(
            unsupported_language_error(target, set(_EXT_TO_LANG.values()))
        )

    query_str = _resolve_query(query, preset, pattern, lang_key, str(target))
    if _looks_like_error_payload(query_str):
        return query_str  # error JSON

    parser = _get_parser(lang_key)
    lang = _get_language(lang_key)
    if parser is None or lang is None:
        return fmt_err(f"No tree-sitter grammar for {lang_key}")

    # t8: Query vor dem Parsen kompilieren (eine Compile-Stufe, kein doppeltes
    # Query(lang, ...)), Fehler mit Zeile/Spalte + Beispiel-Query +
    # Hinweis auf op=symbols/search; Textsuche als Rueckfall wie seit 0.6.152.
    try:
        from tree_sitter import Query, QueryCursor
        ts_query = Query(lang, query_str)
    except Exception as e:
        details = _ts_query_error_details(str(e), lang_key)
        ident = (query or "").strip()
        if ident:
            return _identifier_search_in_file(
                target, ident, max_results, _raw, lang_key,
                literal=not _is_plain_identifier(ident),
                tree_sitter_error=str(e),
                query_details=details,
            )
        example = _ts_query_example(lang_key)
        _where = (
            f"Zeile {details['line']}, Spalte {details['column']}"
            if details.get("line") is not None
            else "Zeile/Spalte unbekannt"
        )
        return fmt_err(
            f"Invalid tree-sitter query: {e}. {_where} ({lang_key}). "
            f"Example for {lang_key}: "
            f"query={example!r} (or preset='function_calls', pattern='<name>'). "
            'Fuer Symbolnamen: op=symbols/search (code_search op="symbols" '
            f'path="{target}" pattern="<name>").'
        )

    # R57-11: tree-sitter akzeptiert eine Leerzeichen-Query wirkungslos — das
    # lief bisher als status ok mit 0 Treffern durch. Jetzt klare Meldung.
    if not str(query_str).strip():
        return fmt_err(
            f"query is empty (whitespace only) for {lang_key}. "
            f"Provide 'query', 'preset', or 'pattern'. "
            f"Example for {lang_key}: query={_ts_query_example(lang_key)!r} "
            "or pattern='<name>'."
        )

    source = target.read_bytes()
    from .._offsets import normalise_parser_source

    # R56-11: CR-only-Quellen fuer den Parser auf LF bringen (Zeilenpunkte).
    tree = parser.parse(normalise_parser_source(source))

    qc = QueryCursor(ts_query)
    results = []
    seen_spans = set()

    for _pat_idx, captures_dict in qc.matches(tree.root_node):
        for cap_name, nodes in captures_dict.items():
            for node in nodes:
                row, col = node.start_point
                end_row, end_col = node.end_point
                span = (row, col, end_row, end_col)

                if span in seen_spans:
                    continue
                seen_spans.add(span)

                text = node.text.decode("utf-8", errors="replace")

                if pattern and pattern.lower() not in text.lower():
                    continue

                display = text if len(text) <= 200 else text[:197] + "..."

                results.append({
                    "capture": cap_name,
                    "text": display,
                    "line": row + 1,
                    "end_line": end_row + 1,
                    "column": col,
                    "kind": node.type,
                })

                if len(results) >= max_results:
                    break
            if len(results) >= max_results:
                break
        if len(results) >= max_results:
            break

    truncated = len(results) >= max_results
    data = {
        "path": str(target),
        "language": lang_key,
        "query": query_str[:200],
        "match_count": len(results),
        "truncated": truncated,
        "results": results,
    }
    return json.dumps(data) if _raw else fmt_ok(data)


def _identifier_search_in_file(
    target: Path,
    symbol: str,
    max_results: int,
    _raw: bool,
    language: Optional[str] = None,
    literal: bool = False,
    tree_sitter_error: Optional[str] = None,
    note: Optional[str] = None,
    query_details: Optional[dict] = None,
) -> str:
    """Wortsuche in EINER Datei — Fallback fuer ``op=search`` auf einer Datei.

    ``literal=True`` sucht den String als Teilstring (case-insensitiv) statt an
    Wortgrenzen. Noetig fuer Anfragen mit Bindestrich, Leerzeichen oder ``*``
    ("tree-sitter", "def foo", "code_*"), die an einer Wortgrenze nie treffen.
    """
    if literal:
        rx = re.compile(re.escape(symbol), re.IGNORECASE)
    else:
        rx = re.compile(rf"(?<![\w]){re.escape(symbol)}(?![\w])")
    limit = max_results if isinstance(max_results, int) and max_results > 0 else 10**9
    hits: list[dict] = []
    try:
        lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError as exc:
        return fmt_err(f"Cannot read {target}: {exc}")
    for row, line in enumerate(lines, 1):
        if rx.search(line):
            hits.append({"path": str(target), "line": row, "text": line.strip()[:200]})
            if len(hits) >= limit:
                break
    data = {
        "path": str(target),
        "query": symbol,
        "language": language,
        "mode": "text-search" if note else (
            "text-fallback" if literal else "identifier-fallback"
        ),
        "note": note or (
            "query war kein tree-sitter-Pattern — als Text gesucht (Teilstring, "
            "case-insensitiv)"
            if literal else
            "query war kein tree-sitter-Pattern — als Bezeichner gesucht"
        ),
        "match_count": len(hits),
        "truncated": len(hits) >= limit,
        "results": hits,
    }
    if tree_sitter_error:
        # Die Query KAM als tree-sitter-Pattern, war aber kaputt (z. B. "(call @c").
        # Frueher endete das als Fehler mit "use search_files" — jetzt Textsuche
        # plus sichtbarer Kompilierfehler, damit das Modell die Query korrigieren kann.
        data["tree_sitter_error"] = str(tree_sitter_error)[:200]
    data = _with_query_error_fields(data, query_details)
    return json.dumps(data) if _raw else fmt_ok(data)


def _identifier_search(
    target: Path,
    symbol: str,
    max_results: int,
    _raw: bool,
    language: Optional[str] = None,
    literal: bool = False,
    tree_sitter_error: Optional[str] = None,
    query_details: Optional[dict] = None,
) -> str:
    """Wortsuche nach einem Bezeichner — Fallback fuer ``op=search``.

    ``op=search query="createTask"`` ist der naheliegendste Aufruf ("wo ist X?")
    und war bis 0.6.69 der einzige, der ausnahmslos scheiterte: ein Identifier
    ist kein tree-sitter-Pattern, also kam "query rejected by tree-sitter" —
    und das Modell wechselte zu grep/cat. Gemessen: 2 Fehlversuche in 30 Tagen,
    dazu jeder erste Kontakt mit dem Tool.
    """
    rx = re.compile(re.escape(symbol), re.IGNORECASE) if literal else re.compile(
        rf"(?<![\w]){re.escape(symbol)}(?![\w])"
    )
    limit = max_results if isinstance(max_results, int) and max_results > 0 else 10**9
    hits: list[dict] = []
    scanned = 0
    truncated = False
    scan_stats: dict = {}

    # Kein sorted(rglob) pro Endung: das materialisierte den ganzen Baum und
    # lief in /home/jo nicht durch. walk_files hat Tiefe, Dateizahl, Zeit und
    # Skip-Dirs (node_modules, .git, venvs) als harte Schranken.
    from .path_hints import walk_files

    for file_path in walk_files(
        str(target), tuple(_EXT_TO_LANG), max_files=5000, time_budget_s=1.5,
        stats=scan_stats,
    ):
        if detect_language(file_path, language) is None:
            continue
        scanned += 1
        try:
            lines = open(
                file_path, encoding="utf-8", errors="ignore"
            ).read().splitlines()
        except OSError:
            continue
        for row, line in enumerate(lines, 1):
            if not rx.search(line):
                continue
            hits.append({
                "path": file_path,
                "line": row,
                "text": line.strip()[:200],
            })
            if len(hits) >= limit:
                truncated = True
                break
        if truncated:
            break

    data = {
        "path": str(target),
        "query": symbol,
        "mode": "text-fallback" if literal else "identifier-fallback",
        "note": (
            "query war kein tree-sitter-Pattern — als Text gesucht (Teilstring, "
            "case-insensitiv)"
            if literal else
            "query war kein tree-sitter-Pattern — als Bezeichner gesucht"
        ),
        "files_scanned": scanned,
        "match_count": len(hits),
        "truncated": truncated,
        # R30-04: der Bezeichner-Scan ist ebenfalls begrenzt.
        "scan_truncated": bool(scan_stats.get("truncated")),
        "results": hits,
    }
    if tree_sitter_error:
        data["tree_sitter_error"] = str(tree_sitter_error)[:200]
    if scan_stats.get("truncated"):
        data["scan_reason"] = scan_stats.get("reason")
        data["scan_hint"] = (
            "Scan unvollstaendig (Grund: "
            + str(scan_stats.get("reason"))
            + ") — nicht alle Unterbaeume wurden geprueft; 0 Treffer heisst "
            "hier nicht 'gibt es nicht'."
        )
    if truncated:
        # R23-05: match_count ist hier der Deckel, nicht das Vorkommen.
        data["match_count_is_capped"] = True
        data["hint"] = (
            "match_count ist der Ausgabe-Deckel (max_results), nicht die Zahl "
            "der Vorkommen. Fuer die Gesamtzahl max_results erhoehen."
        )
    # t8 R1: nach dem truncated-Hinweis anhängen, damit der Syntax-Hinweis
    # (op=symbols/search) nicht ueberschrieben wird (merge).
    data = _with_query_error_fields(data, query_details)
    return json.dumps(data) if _raw else fmt_ok(data)


def _scan_truncated(scan_stats: dict) -> bool:
    """R31-07: nur der Walk entscheidet ueber 'truncated', nicht die Laufzeit.

    Vorher galt der Scan auch dann als abgeschnitten, wenn der Walk vollstaendig
    durchlief und nur die Auswertung das Zeitbudget riss — ``scan_reason`` nannte
    dann ``time_budget`` und der Hinweis behauptete ungepruefte Unterbaeume.
    """
    return bool(scan_stats.get("truncated"))


def _noncode_directory_search(
    target: Path,
    term: str,
    max_results: int,
    _raw: bool,
) -> str:
    """t7: Verzeichnis ohne Quellcode — Nicht-Code-Textdateien als Textsuche.

    ``walk_files`` kennt nur ``_EXT_TO_LANG``; ein Docs-Ordner ergab deshalb
    ``No matches found`` mit ``files_scanned: 0`` (stille Falsch-negative).
    Gesucht wird als case-insensitiver Teilstring in .md/.txt/... und
    endungslosen Textdateien, bounded (Datei-Cap, kein NUL-Byte, Walk-Budget).
    """
    needle = term.lower()
    results: list[dict] = []
    remaining = max_results
    scanned = 0
    truncated = False
    scan_stats: dict = {}
    for raw_path in walk_files(
        str(target),
        (),
        max_files=_DIR_SCAN_MAX_FILES,
        max_depth=_DIR_SCAN_MAX_DEPTH,
        time_budget_s=_DIR_SCAN_TIME_S,
        stats=scan_stats,
    ):
        path = Path(raw_path)
        suffix = path.suffix.lower()
        if suffix in _EXT_TO_LANG:
            # R56-13: .c/.h/.cpp/.antt stehen in _EXT_TO_LANG, haben aber keinen
            # Parser/keine Query — als Text lesen statt still 0 Treffer melden.
            _lang_key = _EXT_TO_LANG[suffix]
            if _get_parser(_lang_key) is not None and _get_language(_lang_key) is not None:
                continue
        elif suffix and suffix not in _TEXT_FALLBACK_SUFFIXES:
            continue
        try:
            if path.stat().st_size > _TEXT_FALLBACK_MAX_BYTES:
                continue
            blob = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in blob:
            continue
        text = blob.decode("utf-8", errors="replace")
        scanned += 1
        for lineno, line in enumerate(text.splitlines(), 1):
            if needle not in line.lower():
                continue
            if remaining <= 0:
                # R56-17: erst wenn der Deckel erreicht ist UND ein weiterer
                # Treffer existiert, ist das Ergebnis abgeschnitten.
                truncated = True
                break
            results.append({
                "file": str(path),
                "line": lineno,
                "text": line.strip()[:200],
            })
            remaining -= 1
        if truncated:
            break
    scan_truncated = _scan_truncated(scan_stats)
    data = {
        "path": str(target),
        "mode": "text-search",
        "query": term,
        "note": (
            "Keine Quellcode-Dateien im Verzeichnis — Textsuche in "
            "Nicht-Code-Dateien (.md/.txt/... oder ohne Endung), "
            "Teilstring case-insensitiv."
        ),
        "files_scanned": scanned,
        "files_with_matches": len({r["file"] for r in results}),
        "match_count": len(results),
        "truncated": truncated,
        "scan_budget": {
            "max_files": _DIR_SCAN_MAX_FILES,
            "time_budget_s": _DIR_SCAN_TIME_S,
        },
        "scan_truncated": scan_truncated,
        "results": results,
    }
    if not results:
        data["message"] = "No matches found in non-code text files."
        data["hint"] = (
            "Das Verzeichnis enthaelt keine Quellcode-Dateien; gesucht wurde "
            "als Teilstring in Textdateien (.md, .txt, endungslos). Fuer "
            "Regex: search_files; Inhalt: read_file."
        )
    return json.dumps(data) if _raw else fmt_ok(data)


def _code_search_directory(
    target: Path,
    query: Optional[str] = None,
    preset: Optional[str] = None,
    pattern: Optional[str] = None,
    language: Optional[str] = None,
    max_results: int = 50,
    _raw: bool = False,
) -> str:
    """Run code_search across all supported files in a directory."""
    # R33-B11: ein unbekanntes Preset fuehrte pro Datei zu ``None`` aus
    # _search_single_file — 51 uebersprungene Dateien, ``match_count: 0`` und
    # ``status: ok``. Einmal vorab pruefen und den Fehler zurueckgeben.
    _probe = _resolve_query(query, preset, pattern, "python", str(target))
    if _looks_like_error_payload(_probe):
        return _probe
    # t8 R1: kaputte Query auch in einem Verzeichnis ohne passende Dateien
    # erkennen (nicht erst, wenn eine Datei geparst wird).
    _pre_details = None
    if query and str(query).strip():
        _pre_details = validate_query_syntax(query, language or "python")

    results = []
    files_scanned = 0
    supported_files = 0
    # ``0`` heisst ueberall „unbegrenzt“ (R8-17). Vorher brach die Schleife
    # sofort ab und meldete "No matches", waehrend op=symbols mit demselben
    # Wert alle Treffer lieferte.
    remaining = max_results if isinstance(max_results, int) and max_results > 0 else 10**9
    query_errors: list[str] = []
    query_error_details: Optional[dict] = None
    scan_truncated = False
    walked = 0
    scan_stats: dict = {}

    # R29-06: begrenzter Walk statt eines rglob je Endung.
    for path_str in walk_files(
        str(target),
        tuple(_EXT_TO_LANG),
        max_files=_DIR_SCAN_MAX_FILES,
        max_depth=_DIR_SCAN_MAX_DEPTH,
        time_budget_s=_DIR_SCAN_TIME_S,
        stats=scan_stats,
    ):
        if remaining <= 0:
            break
        walked += 1
        file_path = Path(path_str)
        if not file_path.is_file():
            continue
        file_lang = detect_language(str(file_path), language)
        if file_lang is None:
            continue

        file_matches = _search_single_file(file_path, file_lang, query, preset,
                                            pattern, remaining)
        if file_matches is None:
            # kein Parser/Sprache oder unlesbar: nicht als "gescannt" zaehlen
            # (R56-13: .c/.h/.antt zaehlten hier als supported und unterdrueckten
            # damit den Textsuch-Fallback).
            continue
        supported_files += 1
        # R43-P2 (C4): ``files_scanned`` zaehlte nur Dateien mit Treffern —
        # ein Verzeichnis ohne Treffer meldete "0 Dateien gescannt".
        # R56-14: ``_search_single_file`` liefert fuer "gescannt, 0 Treffer"
        # jetzt ein Dict statt None, sonst zaehlte der Zaehler nie hoch.
        files_scanned += 1
        if file_matches.get("error"):
            _raw_err = str(file_matches["error"])
            if _raw_err not in query_errors:
                query_errors.append(_raw_err)
            if query_error_details is None:
                _lang_prefix, _sep, _msg = _raw_err.partition(": ")
                _err_lang = _lang_prefix if _sep and _lang_prefix in _EXT_TO_LANG.values() else (language or file_lang)
                query_error_details = _ts_query_error_details(
                    _msg if _sep else _raw_err, _err_lang
                )
            continue

        results.extend(file_matches["results"])
        remaining = file_matches["remaining"]

    scan_truncated = _scan_truncated(scan_stats)
    scan_reason = scan_stats.get("reason")

    if not results and query_errors:
        # Kein einziges file war auswertbar: das ist ein Query-Fehler, kein
        # leeres Suchergebnis (R8-16).
        #
        # 0.6.70: Ein Bezeichner ist kein tree-sitter-Pattern. Statt einer
        # Belehrung die Wortsuche — 'wo ist X?' ist der haeufigste Aufruf.
        # 0.6.152: auch bei ( oder @ im Query (Kompilierfehler) als Text suchen
        # — vorher empfahl die Fehlermeldung woertlich search_files.
        ident = (query or "").strip()
        if ident:
            return _identifier_search(
                target, ident, max_results, _raw, language,
                literal=not _is_plain_identifier(ident),
                tree_sitter_error=query_errors[0] if query_errors else None,
                query_details=query_error_details,
            )
        _details = query_error_details or _ts_query_error_details(
            query_errors[0] if query_errors else "Invalid tree-sitter query",
            language or "python",
        )
        example = _details.get("example_query") or _ts_query_example(language or "python")
        _where = (
            f"Zeile {_details['line']}, Spalte {_details['column']}."
            if _details.get("line") is not None
            else "Zeile/Spalte unbekannt."
        )
        return fmt_err(
            "code_search: query rejected by tree-sitter — "
            + query_errors[0]
            + f". {_where}"
            + f" Example: query={example!r} or preset='function_calls' / "
            + "pattern='<name>'. Fuer Symbolnamen: op=symbols/search "
            + '(code_search op="symbols" path=<datei|verzeichnis> pattern="<name>").'
        )

    _fallback_term = str(pattern or query or "").strip()
    if (
        not results
        and supported_files == 0
        and not preset
        and _fallback_term
        and not (query and _looks_like_ts_query(query))
    ):
        return _noncode_directory_search(
            target, _fallback_term, remaining, _raw,
        )

    if not results and _pre_details and supported_files == 0:
        # t8 R1: leeres Verzeichnis/nur Textdateien — die kaputte Query ist
        # trotzdem ein Syntaxfehler, kein "No matches".
        _example = _pre_details.get("example_query") or _ts_query_example(language or "python")
        _where = (
            f"Zeile {_pre_details['line']}, Spalte {_pre_details['column']}"
            if _pre_details.get("line") is not None
            else "Zeile/Spalte unbekannt"
        )
        return fmt_err(
            f"Invalid tree-sitter query: {_pre_details.get('message')}. {_where} "
            f"({_pre_details.get('language')}). Example: query={_example!r} or "
            "preset='function_calls' / pattern='<name>'. Fuer Symbolnamen: "
            'op=symbols/search (code_search op="symbols" path=<datei|verzeichnis> '
            'pattern="<name>").'
        )

    if not results:
        data = {
            "path": str(target),
            "message": "No matches found in directory.",
            "files_scanned": files_scanned,
            "files_with_matches": 0,
            "match_count": 0,
            # R29-06: der Scan ist begrenzt — sonst sah „No matches“ aus wie
            # ein vollstaendiges Ergebnis ueber den ganzen Baum.
            "scan_budget": {
                "max_files": _DIR_SCAN_MAX_FILES,
                "time_budget_s": _DIR_SCAN_TIME_S,
            },
            "scan_truncated": scan_truncated,
        }
        if scan_truncated:
            # R30-04: auch ein Depth-Cut landet hier — der Grund steht im Feld.
            data["scan_reason"] = scan_reason
            data["scan_hint"] = (
                "Scan unvollstaendig (Grund: "
                + str(scan_reason)
                + ") — es wurden nicht alle Dateien geprueft. Fuer gezielte "
                "Suche path=<datei> oder eine Op mit Index (symbols) nutzen."
            )
        if pattern:
            # R8-16: `pattern` ist ein Substring-Filter, keine Regex. Wer hier
            # `def f([a-z` uebergibt, bekommt "No matches" — wahr, aber
            # irrefuehrend, weil er einen Regex-Treffer erwartet.
            data["mode"] = "text-filter"
            data["hint"] = (
                "'pattern' is a literal, case-insensitive substring filter, "
                "not a regular expression. Use 'query' for a tree-sitter "
                "query or the search_files tool for regex."
            )
        return json.dumps(data) if _raw else fmt_ok(data)

    data = {
        "path": str(target),
        "files_scanned": files_scanned,
        "files_with_matches": len({r["file"] for r in results}),
        "match_count": len(results),
        # Ohne dieses Feld war nicht erkennbar, dass die Liste am Limit
        # abgeschnitten wurde — der Agent hielt 1 Treffer fuer das Ganze.
        "truncated": remaining <= 0,
        # R29-06: Scan-Budget macht sichtbar, dass der Baum nicht komplett
        # durchsucht wurde.
        "scan_budget": {
            "max_files": _DIR_SCAN_MAX_FILES,
            "time_budget_s": _DIR_SCAN_TIME_S,
        },
        "scan_truncated": scan_truncated,
        "results": results,
    }
    if scan_truncated:
        # R30-04: der Walk kann auch an der Tiefe enden — dann fehlen
        # Unterbaeume, ohne dass Datei- oder Zeitbudget erreicht sind.
        data["scan_reason"] = scan_reason
        data["scan_hint"] = (
            "Scan unvollstaendig (Grund: "
            + str(scan_reason)
            + ") — nicht alle Unterbaeume wurden geprueft. Fuer gezielte "
            "Suche path=<datei> nutzen."
        )
    if remaining <= 0:
        # R23-05: match_count ist dann der Deckel, nicht das Vorkommen. Das
        # Feld bleibt aus Kompatibilitaetsgruenden, wird aber markiert.
        data["match_count_is_capped"] = True
        data["hint"] = (
            "match_count ist der Ausgabe-Deckel (max_results), nicht die Zahl "
            "der Vorkommen. Fuer die Gesamtzahl max_results erhoehen."
        )
    return json.dumps(data) if _raw else fmt_ok(data)


def _search_single_file(
    file_path: Path, file_lang: str,
    query: Optional[str], preset: Optional[str],
    pattern: Optional[str], remaining: int,
) -> Optional[dict]:
    """Search a single file with the given query. Returns result dict or None."""
    query_str = _resolve_query(query, preset, pattern, file_lang, str(file_path))
    if _looks_like_error_payload(query_str):
        return None

    parser = _get_parser(file_lang)
    lang = _get_language(file_lang)
    if parser is None or lang is None:
        return None

    try:
        source = file_path.read_bytes()
    except (OSError, PermissionError):
        return None

    from .._offsets import normalise_parser_source

    tree = parser.parse(normalise_parser_source(source))
    try:
        from tree_sitter import Query, QueryCursor
        ts_query = Query(lang, query_str)
    except Exception as exc:
        # Frueher wurde der Fehler verschluckt: der Aufrufer uebersprang die
        # Datei und meldete am Ende "No matches found" mit files_scanned 0 —
        # ein Tippfehler in der Query sah aus wie ein leeres Ergebnis (R8-16).
        logger.debug("search_extractor: query invalid for %s: %s", file_lang, exc)
        return {"error": f"{file_lang}: {exc}", "remaining": remaining}

    # R57-11: Leerzeichen-Query wirkungslos akzeptiert -> beim Verzeichnis-Scan
    # als Fehler melden statt still 0 Treffer.
    if not str(query_str).strip():
        return {
            "error": (
                f"{file_lang}: query is empty (whitespace only) — "
                "provide 'query', 'preset', or 'pattern'"
            ),
            "remaining": remaining,
        }

    qc = QueryCursor(ts_query)
    file_results = []

    for _pat_idx, captures_dict in qc.matches(tree.root_node):
        if remaining <= 0:
            break
        file_results, remaining = _process_match_captures(
            captures_dict, file_path, pattern, file_results, remaining
        )
        if remaining <= 0:
            break

    if not file_results:
        # R56-14: "gescannt, 0 Treffer" ist kein Fehlerfall — nur Parser-/Lese-
        # Fehler liefern None. Sonst zaehlte `files_scanned` nur Dateien mit
        # Treffern und der R43-Fix war wirkungslos.
        return {"results": [], "remaining": remaining}

    return {"results": file_results, "remaining": remaining}


def _process_match_captures(
    captures_dict: dict, file_path: Path,
    pattern: Optional[str], file_results: list, remaining: int,
) -> tuple[list, int]:
    """Process captures from a tree-sitter match. Returns (results, remaining)."""
    seen_spans = set()
    for cap_name, nodes in captures_dict.items():
        if remaining <= 0:
            break
        for node in nodes:
            if remaining <= 0:
                break

            row, col = node.start_point
            end_row, end_col = node.end_point
            span = (row, col, end_row, end_col)
            if span in seen_spans:
                continue
            seen_spans.add(span)

            text = node.text.decode("utf-8", errors="replace")
            if pattern and pattern.lower() not in text.lower():
                continue

            display = text if len(text) <= 200 else text[:197] + "..."
            file_results.append({
                "file": str(file_path),
                "capture": cap_name,
                "text": display,
                "line": row + 1,
                "end_line": end_row + 1,
                "column": col,
                "kind": node.type,
            })
            remaining -= 1
    return file_results, remaining
def _resolve_query(
    query: Optional[str],
    preset: Optional[str],
    pattern: Optional[str],
    lang_key: str,
    file_path: str,
) -> str:
    """Resolve query string from query/preset/pattern. Returns JSON error string on failure."""
    # R57-11: Whitespace-only zaehlt nur dann als Query, wenn es keine
    # Alternative gibt — mit preset/pattern faellt es auf diese durch. Ohne
    # Alternative laeuft es in den Query-Bau (Fehlermeldung in code_search_tool
    # bzw. "query is empty" nach erfolgreichem Bau, siehe unten).
    if query and (str(query).strip() or not (preset or pattern)):
        return query
    elif preset:
        query_str = _resolve_preset(preset, lang_key)
        if query_str is None:
            available = sorted(_CODE_SEARCH_PRESETS.keys()) + sorted(_PRESET_ALIASES.keys())
            return fmt_err(
                f"Unknown preset '{preset}' for {lang_key} ({file_path}). "
                f"Available: {', '.join(available)}. "
                f"Example: query={_ts_query_example(lang_key)!r}."
            )
        return query_str
    elif pattern:
        return "(_) @node"
    else:
        return fmt_err(
            "Provide 'query', 'preset', or 'pattern'. "
            f"Example for {lang_key}: query={_ts_query_example(lang_key)!r} "
            "or pattern='<name>'. "
            "Presets: function_calls, string_literals, imports, "
            "decorator_calls, try_catch, return_stmts, assignments, "
            "lets, contracts, ghost, prove."
        )


CODE_SEARCH_SCHEMA = {
    "name": "code_search",
    "description": (
        "AST-aware structural code search — find function calls, imports, decorators, "
        "try/catch blocks, return statements, assignments by their semantic structure, "
        "not just text. Use this INSTEAD of search_files (grep) when searching for code "
        "patterns inside source files — it understands syntax and won't match comments "
        "or strings by accident. Accepts files and directories (recursive scan). "
        "Use named presets: function_calls, imports, decorator_calls, try_catch, "
        "return_stmts, string_literals, assignments, lets, contracts, ghost, prove."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "query": {"type": "string", "description": "Raw tree-sitter query string (e.g. '(call function: (identifier) @func) @call')"},
            "preset": {"type": "string", "description": "Named preset: function_calls, string_literals, imports, decorator_calls, try_catch, return_stmts, assignments, lets, contracts, ghost, prove (contracts/ghost/prove sind Rattle-spezifisch)"},
            "pattern": {"type": "string", "description": "Simple text pattern to filter captured nodes (substring match)"},
            "language": {"type": "string", "description": "Override language auto-detection"},
            "max_results": {"type": "integer", "description": "Maximum number of results (default: 50)"},
        },
        "required": ["path"],
    },
}


def _handle_code_search(args, **kw):
    return code_search_tool(
        path=args.get("path", ""),
        query=args.get("query"),
        preset=args.get("preset"),
        pattern=args.get("pattern"),
        language=args.get("language"),
        max_results=args.get("max_results", 50),
    )
