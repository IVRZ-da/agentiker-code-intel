"""tools/unused.py — Unused imports & functions detection.

Native implementation (no re-export from code_tools).
Provides _find_unused_imports_in_file, _find_identifier_occurrences,
_find_unused_imports, _find_unused_functions, code_unused_finder_tool,
CODE_UNUSED_FINDER_SCHEMA, and _handle_code_unused_finder with all
helper functions defined inline.
"""

from __future__ import annotations

import re
from pathlib import Path

from .._fmt import fmt_err, fmt_report
from .._limits import file_problem, is_too_large
from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)

from .base import (  # noqa: E402
    _SYMBOL_QUERIES,
    _get_language,
    _get_parser,
    detect_language,
    iter_source_files,  # noqa: E402 — Import-Block endet erst hier
)

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

_IMPORT_QUERIES = {
    "python": """
        (import_statement
            name: (dotted_name) @import_name) @import_stmt
        (import_from_statement
            module_name: (dotted_name)? @_from_mod
            name: (dotted_name) @from_name) @import_stmt
    """,
    "typescript": """
        (import_statement
            source: (string) @_source
           ) @import_stmt
    """,
    "tsx": """
        (import_statement
            source: (string) @_source
            ) @import_stmt
    """,
    "javascript": """
        (import_statement
            source: (string) @_source
            ) @import_stmt
    """,
    "jsx": """
        (import_statement
            source: (string) @_source
            ) @import_stmt
    """,
    # R39-P3-15: go/rust/java fehlten — ungenutzte Imports waren fuer diese
    # Sprachen strukturell immer [] (kein Fehler, kein Hinweis).
    "go": """
        (import_spec
            path: (interpreted_string_literal) @_source) @import_stmt
    """,
    "rust": """
        (use_declaration
            argument: (_) @_source) @import_stmt
    """,
    "rattle": """
        (use_declaration
            argument: (_) @_source) @import_stmt
    """,
    "java": """
        (import_declaration
            (scoped_identifier) @_source) @import_stmt
    """,
}


# ---------------------------------------------------------------------------
# Unused Imports Detection
# ---------------------------------------------------------------------------


def _name_from_source(raw: str, statement: str, lang_key: str) -> str:
    """Importierten Namen aus einem Modulpfad-Capture ableiten (R41-P1-06).

    Die go/rust/java-Queries liefern den Pfad (``"fmt"``, ``java.util.List``,
    ``std::fmt``), nicht den Namen. Ohne diese Ableitung blieb
    ``imported_names`` leer und der Aufrufer meldete fuer jede dieser Sprachen
    ``total_unused: 0`` — ununterscheidbar von "sauber".
    """
    text = (statement or "").strip()
    if text.startswith("_"):
        # Blank-/Dot-Import (``import _ "x"``, ``import . "x"``): absichtlich ungenutzt.
        return ""
    if lang_key == "go":
        alias = re.match(r'(?:[._]\s+)?([A-Za-z_]\w*)\s+"', text)
        if alias:
            return alias.group(1)
        return raw.strip().strip('"').strip("'").rsplit("/", 1)[-1]
    if lang_key in ("rust", "rattle", "java"):
        alias = re.search(r"\bas\s+([A-Za-z_]\w*)", text)
        if alias:
            return alias.group(1)
        seam = "::" if "::" in raw else "."
        parts = [p for p in raw.strip().strip(";").split(seam) if p]
        return parts[-1] if parts else ""
    return ""


def _extract_import_names(
    source_bytes: bytes,
    source_text: str,
    query,
    tree,
    lang_key: str = "",
) -> tuple[list, dict]:
    """Extract imported names and their ranges from a tree-sitter AST.

    Returns:
        (import_ranges, imported_names):
        import_ranges: list of (start, end) tuples in **Zeichen**-Offsets —
        ``_find_identifier_occurrences`` zaehlt in ``source_text`` (str)
        imported_names: dict of name -> [{\"line\", \"statement\", \"name\"}, ...]
    """
    from tree_sitter import QueryCursor

    import_ranges: list = []
    imported_names: dict = {}

    qc = QueryCursor(query)
    for _pattern_idx, captures_dict in qc.matches(tree.root_node):
        stmt_node = captures_dict.get("import_stmt", [None])[0]
        if stmt_node:
            import_ranges.append(
                _byte_span_to_char_span(source_bytes, stmt_node.start_byte, stmt_node.end_byte)
            )

        for node in captures_dict.get("import_name", []):
            name = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
            top_name = name.split(".")[0]
            stmt_text = (
                source_bytes[stmt_node.start_byte : stmt_node.end_byte].decode("utf-8", errors="replace")
                if stmt_node
                else name
            )
            if top_name not in imported_names:
                imported_names[top_name] = []
            line_num = node.start_point[0] + 1
            imported_names[top_name].append({"line": line_num, "statement": stmt_text, "name": top_name})

        for node in captures_dict.get("from_name", []):
            name = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
            top_name = name.split(".")[0]
            stmt_text = (
                source_bytes[stmt_node.start_byte : stmt_node.end_byte].decode("utf-8", errors="replace")
                if stmt_node
                else name
            )
            if top_name not in imported_names:
                imported_names[top_name] = []
            line_num = node.start_point[0] + 1
            imported_names[top_name].append({"line": line_num, "statement": stmt_text, "name": top_name})

        # R41-P1-06: go/rust/java-Queries capturen den Modulpfad als @_source;
        # ohne Auswertung blieb imported_names leer und der Aufrufer meldete
        # fuer jede dieser Sprachen "0 ungenutzte Imports".
        for node in captures_dict.get("_source", []):
            raw = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
            stmt_text = (
                source_bytes[stmt_node.start_byte : stmt_node.end_byte].decode("utf-8", errors="replace")
                if stmt_node
                else raw
            )
            name = _name_from_source(raw, stmt_text, lang_key)
            if not name:
                continue
            if name not in imported_names:
                imported_names[name] = []
            if not any(o["name"] == name for o in imported_names[name]):
                imported_names[name].append({
                    "line": node.start_point[0] + 1,
                    "statement": stmt_text,
                    "name": name,
                })

    return import_ranges, imported_names


def _byte_span_to_char_span(source_bytes: bytes, start: int, end: int) -> tuple:
    """Byte-Offsets in Zeichen-Offsets umrechnen (R42-P3-02).

    ``import_ranges`` flossen in ``_find_identifier_occurrences``, das gegen
    ``source_text`` (str) laeuft. Byte- und Zeichenindex laufen auseinander,
    sobald vor dem Import ein Umlaut steht: das Fenster lag dann hinter dem
    Import, der Importname zaehlte als eigene Referenz und der Import galt als
    benutzt ("unused []" in einer Datei mit Umlauten).
    """

    def _chars(bound: int) -> int:
        return len(source_bytes[:bound].decode("utf-8", errors="replace"))

    return (_chars(start), _chars(end))


_TS_IMPORT_START_RE = re.compile(r"^\s*import\b")
_TS_FROM_RE = re.compile(r"""\bfrom\s*['"][^'"]*['"]""")


def _iter_ts_import_statements(source_text: str):
    """(startzeile, statement-text) fuer jede Import-Deklaration.

    Mehrzeilige Formen (``import {\n  a,\n  b,\n} from "./x"``) werden
    zusammengezogen; die Notbremse verhindert, dass ein unvollstaendiger Import
    den halben File schluckt.
    """
    lines = source_text.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not _TS_IMPORT_START_RE.match(line):
            idx += 1
            continue
        start = idx
        buf = line
        # Seiten-Effekt-Import ist einzeilig: import "./x.css"
        if re.match(r"^\s*import\s*['\"]", buf):
            yield start + 1, buf
            idx += 1
            continue
        while not _TS_FROM_RE.search(buf) and idx + 1 < len(lines) and idx - start < 20:
            idx += 1
            buf += "\n" + lines[idx]
        yield start + 1, buf
        idx += 1


def _names_from_ts_import(statement: str) -> list:
    """Lokale Namen einer TS/JS-Import-Deklaration (R42-P3-01).

    Die alte Fassung las nur den ersten Namen (``import { a, b }`` → ``a``) und
    suchte die Zeile per ``find("import {name}")`` — bei Mehrfachimporten
    landete ``line: 0``. Hier werden Default-, benannte, umbenannte und
    Namespace-Importe getrennt gelesen.
    """
    body = re.sub(r"^\s*import\s+", "", statement)
    body = re.split(r"\bfrom\b", body)[0].strip()
    if not body or body.startswith(("'", '"')):
        return []  # Seiten-Effekt-Import hat keinen Namen

    names: list = []

    brace = re.search(r"\{([^}]*)\}", body, re.S)
    if brace:
        for part in brace.group(1).split(","):
            part = part.strip()
            if part.startswith("type "):
                part = part[5:].strip()
            if not part:
                continue
            local = part.split(" as ")[-1].strip()
            if re.fullmatch(r"[A-Za-z_$][\w$]*", local):
                names.append(local)

    rest = re.sub(r"\{[^}]*\}", "", body, flags=re.S).replace(",", " ")
    for part in rest.split():
        part = part.strip()
        if part.startswith("*"):
            continue
        if part == "as":
            continue  # "Default as X" / "* as ns" — "as" ist kein lokaler Name
        if re.fullmatch(r"[A-Za-z_$][\w$]*", part):
            names.append(part)
    # "import * as ns from ..." — der Namespace-Name steht hinter "as"
    ns = re.search(r"\*\s+as\s+([A-Za-z_$][\w$]*)", body)
    if ns:
        names.append(ns.group(1))
    return names


def _supplement_ts_imports(source_text: str, imported_names: dict) -> None:
    """Ergaenzt Import-Namen, die die tree-sitter-Query nicht liefert."""
    for line_no, statement in _iter_ts_import_statements(source_text):
        for name in _names_from_ts_import(statement):
            if name in ("from", "type"):
                continue
            imported_names.setdefault(name, [])
            if not any(n["name"] == name for n in imported_names[name]):
                imported_names[name].append({
                    "line": line_no,
                    "statement": statement.strip(),
                    "name": name,
                })


_SKIP_IMPORT_NAMES = frozenset(
    {
        "typing",
        "TYPE_CHECKING",
        "Any",
        "Optional",
        "List",
        "Dict",
        "Set",
        "Tuple",
    }
)


_NOQA_RE = re.compile(
    r"#\s*noqa(?::\s*(?P<codes>[A-Za-z0-9]+(?:[,\s]+[A-Za-z0-9]+)*))?", re.IGNORECASE
)


def _has_noqa_f401(statement: str) -> bool:
    """True, wenn die Import-Anweisung ``F401`` per ``# noqa`` unterdrueckt.

    Ruff und Flake8 respektieren das; ein Werkzeug, das "unused imports"
    meldet, muss es ebenfalls tun — sonst gelten bewusst behaltene Re-Exports
    als Befund. In ``code_tools.py`` sind das ~30 Bloecke der Form
    ``from .tools.x import (...)  # noqa: E402, F401``; ohne diese Pruefung
    meldet der Lauf dort 159 Treffer (Bughunt Runde 11, R11-03).

    Ein blankes ``# noqa`` unterdrueckt ebenfalls alles.
    """
    match = _NOQA_RE.search(statement or "")
    if not match:
        return False
    codes = match.group("codes")
    if not codes:
        return True
    return "F401" in {part.strip().upper() for part in re.split(r"[,\s]+", codes) if part.strip()}


def _import_is_noqa_suppressed(statement: str, source_text: str, line: int) -> bool:
    """Prueft Anweisung UND Quellzeile.

    Bei mehrzeiligen Bloecken (``from x import (`` ... ``)``) traegt das
    ``statement`` den Kommentar mit, bei einzeiligen (``import sys  # noqa:
    F401``) endet der tree-sitter-Knoten vor dem Kommentar — dort hilft nur
    die Quellzeile.
    """
    if _has_noqa_f401(statement):
        return True
    lines = source_text.splitlines()
    if 0 < line <= len(lines):
        return _has_noqa_f401(lines[line - 1])
    return False


def _determine_unused_imports(
    imported_names: dict,
    file_path: str,
    source_text: str,
    skip_ranges=(),
    lang_key: str = "",
) -> list:
    """Check which imported names have zero non-import references.

    ``skip_ranges`` = Import-Statement-Bereiche; Referenzen darin zaehlen nicht
    (R41-P1-06). ``_SKIP_IMPORT_NAMES`` gilt nur fuer Python: die Liste enthaelt
    ``List``/``Set``/``Dict`` — als sprachunabhaengiger Filter schluckte sie
    jedes Java-``import java.util.List`` (gleicher Befund).
    """
    unused = []
    for name, occurrences in imported_names.items():
        if not name or len(name) < 2:
            continue
        if lang_key in ("", "python") and name in _SKIP_IMPORT_NAMES:
            continue

        # Import-Ranges sind aus der Referenzzaehlung ausgeschlossen (R41-P1-06),
        # deshalb heisst "nur die Import-Stellen" jetzt schlicht 0 Treffer.
        ref_count = sum(1 for _ in _find_identifier_occurrences(name, source_text, skip_ranges))
        if ref_count == 0:
            for occ in occurrences:
                if _import_is_noqa_suppressed(
                    occ.get("statement", ""), source_text, occ.get("line", 0)
                ):
                    continue
                unused.append(
                    {
                        "name": occ["name"],
                        "line": occ["line"],
                        "statement": occ["statement"],
                        "file": file_path,
                        "kind": "import",
                    }
                )
    return unused


def _validate_and_parse_file(file_path: str):
    """Validate file and parse with tree-sitter. Returns (source_text, source_bytes, query, tree, lang_key) or None."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return None

    lang_key = detect_language(file_path)
    if not lang_key:
        return None

    parser = _get_parser(lang_key)
    lang_obj = _get_language(lang_key)
    if parser is None or lang_obj is None:
        return None

    try:
        from tree_sitter import Query
    except ImportError:
        return None

    query_source = _IMPORT_QUERIES.get(lang_key)
    if not query_source:
        return None

    try:
        query = Query(lang_obj, query_source)
    except Exception:
        return None

    if is_too_large(file_path):
        return None
    try:
        with open(file_path, "rb") as f:
            source_bytes = f.read()
    except (OSError, IOError):
        return None

    if not source_bytes:
        return None

    tree = parser.parse(source_bytes)
    if not tree or not tree.root_node:
        return None

    source_text = source_bytes.decode("utf-8", errors="replace")
    return source_text, source_bytes, query, tree, lang_key


def _find_unused_imports_in_file(file_path: str) -> list:
    """Find unused imports in a single file using tree-sitter AST analysis."""
    result = _validate_and_parse_file(file_path)
    if result is None:
        return []
    source_text, source_bytes, query, tree, lang_key = result

    import_ranges, imported_names = _extract_import_names(
        source_bytes, source_text, query, tree, lang_key
    )
    # R41-P1-06: das TS-Supplement lief NACH dem fruehen return und erreichte
    # deshalb nie den Fall "Query capturet nichts" — ts/tsx/js meldeten immer 0.
    if lang_key in ("typescript", "tsx", "javascript", "jsx"):
        _supplement_ts_imports(source_text, imported_names)

    if not imported_names:
        return []

    return _determine_unused_imports(
        imported_names, file_path, source_text, skip_ranges=import_ranges, lang_key=lang_key
    )


def _find_identifier_occurrences(name: str, source_text: str, skip_ranges=()) -> list:
    """Find non-import occurrences of an identifier in source text.

    Uses word-boundary matching to avoid false positives on substrings.
    ``skip_ranges`` sind die Zeichen-Bereiche der Import-Statements (R41-P1-06,
    Byte→Zeichen seit R42-P3-02):
    ohne sie zaehlt ``import { foo } from './foo'`` den Namen zweimal (Name und
    Modulpfad) und gilt als benutzt.

    Returns:
        List of line numbers where the identifier appears.

    """
    import re as _re

    results = []
    # Look for word-boundary-delimited occurrences
    pattern = _re.compile(r"\b" + _re.escape(name) + r"\b")
    for m in pattern.finditer(source_text):
        if any(start <= m.start() < end for start, end in skip_ranges):
            continue
        results.append(source_text[: m.start()].count("\n") + 1)
    return results


def _find_unused_imports_scan(
    path: str, depth: int = 5, max_files: int = 0, timeout: float = 0,
    skipped: list | None = None, unreadable: list | None = None,
) -> tuple:
    """Unused imports plus Scan-Status.

    R36-01: Der Deckel (`max_files`) verliess die Funktion vorher nur als
    ``logger.warning`` — der Aufrufer konnte "sauber" nicht von "40 von 334
    Dateien gesehen" unterscheiden. Rueckgabe: ``(treffer, limit_reached,
    files_scanned)``.
    R52-12: *unreadable* sammelt unlesbare regulaere Dateien (chmod 000/zu gross).
    """
    root = _Path_scan(path)
    if root is None or root.is_file():
        return (_find_unused_imports_in_file(str(root)) if root is not None else [], False, 1, False)
    return _scan_unused_imports(
        root, depth, max_files, timeout, skipped=skipped, unreadable=unreadable
    )


def _Path_scan(path: str):
    from pathlib import Path as _Path

    root = _Path(path).expanduser().resolve()
    return root if root.exists() else None


def _find_unused_imports(path: str, depth: int = 5, max_files: int = 0,
                         timeout: float = 0) -> list:
    """Find unused imports across a project directory or single file.

    Rueckwaertskompatibler Wrapper (nur Treffer, ohne Deckel-Info).
    """
    return _find_unused_imports_scan(
        path, depth=depth, max_files=max_files, timeout=timeout
    )[0]


def _scan_extensions() -> tuple:
    """Endungen, fuer die es eine Import-Query gibt (R42-P3-03)."""
    from .base import _EXT_TO_LANG

    return tuple(sorted(
        ext for ext, lang_key in _EXT_TO_LANG.items() if lang_key in _IMPORT_QUERIES
    ))


def _scan_unused_imports(root, depth: int = 5, max_files: int = 0,
                         timeout: float = 0, skipped: list | None = None,
                         unreadable: list | None = None) -> tuple:
    """Find unused imports across a project directory or single file.

    Args:
        path: File or directory path to scan.
        depth: Max scan depth for directories (default: 5).
        max_files: Max files to scan (0 = unlimited).

    Returns:
        List of unused import dicts from _find_unused_imports_in_file.

    """
    from pathlib import Path as _Path

    # R36-01: dieser Body stammt aus _find_unused_imports (dort hiess der Wert
    # `path`); Parameter ist jetzt `root`.
    path = root
    root = _Path(path).expanduser().resolve() if isinstance(path, str) else path
    if not root.exists():
        return ([], False, 0, False)

    if root.is_file():
        return (_find_unused_imports_in_file(str(root)), False, 1, False)

    if not root.is_dir():
        return ([], False, 0, False)

    import time as _time

    # R42-P3-04: ``timeout`` erreichte nur den Funktions-Zweig. Ein Aufruf mit
    # timeout=1 auf 500 Dateien lief voll durch, meldete status ok und
    # "keine ungenutzten Importe" fuer die Haelfte — ohne Hinweis auf den Abbruch.
    deadline = _time.monotonic() + timeout if timeout else 0.0
    timed_out = False
    results = []
    files_scanned = 0
    limit_reached = False
    _unreadable = unreadable if unreadable is not None else []
    # R42-P3-03: die Liste war hart (.py/.ts/.tsx/.js/.jsx) — .go/.rs/.java
    # wurden nie gelesen, obwohl es Import-Queries dafuer gibt ("0 ungenutzte
    # Importe" fuer ein Go-Projekt, ohne Hinweis). Jetzt aus der Quelle.
    _exts = set(_scan_extensions())
    _excluded_dirs = (
        "node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build", ".next"
    )

    def _wanted(p):
        # R52-09: endungsloser FIFO zaehlt, ``pipe.txt`` nicht; regulaere
        # Dateien ohne Quell-Endung bleiben aussen vor.
        if p.suffix.lower() not in _exts and not (
            p.suffix == "" and not p.is_file()
        ):
            return False
        try:
            parts = p.relative_to(root).parts
        except ValueError:
            return False
        if depth > 0 and len(parts) > depth + 1:
            return False
        return not any(part in _excluded_dirs for part in parts)

    # R52-09: eine Traversierung mit Endungsfilter statt einer je Endung.
    # R49-13: FIFO/Socket/Device werden uebersprungen — jetzt gezaehlt.
    for f in iter_source_files(root, "*", skipped=skipped, predicate=_wanted):
        if f.is_symlink():
            continue  # keine Doppelzaehlung ueber Symlinks (R7-19)
        if deadline and _time.monotonic() > deadline:
            timed_out = True
            break
        if max_files > 0 and files_scanned >= max_files:
            limit_reached = True
            break
        try:
            # R52-12: chmod 000 / uebergrosse Dateien nicht still als "leer" lesen.
            _problem = file_problem(str(f))
            if _problem:
                _unreadable.append((str(f), _problem))
                logger.warning("_find_unused_imports: %s uebersprungen (%s)", f, _problem)
                continue
            file_results = _find_unused_imports_in_file(str(f))
            results.extend(file_results)
            files_scanned += 1
            if files_scanned % 50 == 0:
                logger.debug("_find_unused_imports: scanned %d files so far (path=%s)", files_scanned, path)
        except OSError as e:
            _unreadable.append((str(f), f"unreadable: {e}"))
            continue
        except Exception as e:
            logger.debug("_find_unused_imports: scanning file: %s", e)
            continue

    if timed_out:
        logger.warning(
            "_find_unused_imports: Zeitbudget %.1fs ueberschritten nach %d Dateien "
            "(path=%s) — Ergebnis unvollstaendig",
            timeout, files_scanned, root,
        )
    if limit_reached:
        logger.warning(
            "_find_unused_imports: reached max_files limit of %d (path=%s)",
            max_files,
            root,
        )

    # R36-01: Deckel und Dateizahl gehoeren in die Antwort, nicht nur ins Log.
    # R42-P3-04: der Timeout gehoert dazu — sonst ist "nichts gefunden" nicht
    # von "nicht zu Ende gesucht" zu unterscheiden.
    return (results, limit_reached, files_scanned, timed_out)


# ---------------------------------------------------------------------------
# Unused Functions Detection
# ---------------------------------------------------------------------------

_FALLBACK_QUERIES = {
    # R39: eine Query adressiert genau eine Grammatik. Die fruehere Mischung aus
    # `function_definition` (Python) und `function_declaration` (JS) kompilierte
    # in KEINER Grammatik — jeder Aufruf lief in den except-Zweig.
    "python": "(function_definition name: (identifier) @name) @def",
    "javascript": "(function_declaration name: (identifier) @name) @def",
    "typescript": "(function_declaration name: (identifier) @name) @def",
    "tsx": "(function_declaration name: (identifier) @name) @def",
    "go": "(function_declaration name: (identifier) @name) @def",
    "rust": "(function_item name: (identifier) @name) @def",
    "rattle": (
        "(function_item name: (identifier) @name) @def\n"
        "(function_signature_item name: (identifier) @name) @def\n"
        "(ghost_item name: (identifier) @name) @def\n"
        "(const_item name: (identifier) @name) @def\n"
        "(static_item name: (identifier) @name) @def\n"
        "(type_item name: (type_identifier) @name) @def\n"
        "(enum_variant name: (identifier) @name) @def\n"
        "(field_declaration name: (field_identifier) @name) @def\n"
        "(associated_type name: (type_identifier) @name) @def"
    ),
    "java": "(method_declaration name: (identifier) @name) @def",
}


def _extract_functions_from_file(
    fpath: str,
    all_texts: dict,
    max_files: int,
    path: str,
    depth: int = 5,
    skipped: list | None = None,
    unreadable: list | None = None,
) -> tuple[dict, dict, bool]:
    """Scan source files for function definitions via tree-sitter.

    ``depth`` gilt seit R42-P3-C15 wie im Import-Zweig: 0 = unbegrenzt, sonst
    die Zahl der Verzeichnisebenen unterhalb der Wurzel. Vorher war der Wert im
    Schema versprochen und hier nie gelesen.

    R52-19: *skipped* sammelt uebersprungene nicht-regulaere Dateien auch im
    functions-Zweig; R52-12 *unreadable* unlesbare regulaere Dateien.

    Returns:
        (file_functions, all_texts, limit_reached)
    """
    from pathlib import Path as _Path

    from tree_sitter import Query, QueryCursor

    root = _Path(fpath).expanduser().resolve()
    if not root.exists():
        return {}, {}, False
    _unreadable = unreadable if unreadable is not None else []

    source_files = []
    if root.is_file():
        source_files = [root]
    elif root.is_dir():
        _exts = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts",
                 ".cts", ".pyi", ".go", ".rs", ".rt", ".java"}
        _excluded_dirs = (
            "node_modules", ".git", "__pycache__", "venv", ".venv", "dist",
            "build", ".next", "target",
        )

        def _wanted(p):
            # R52-09: endungsloser FIFO zaehlt, ``pipe.txt`` nicht.
            if p.suffix.lower() not in _exts and not (
                p.suffix == "" and not p.is_file()
            ):
                return False
            try:
                parts = p.relative_to(root).parts
            except ValueError:
                return False
            # R42-P3-C15: dieselbe Semantik wie im Import-Scan (dort
            # ``len(parts) > depth + 1``), 0 = unbegrenzt.
            if depth > 0 and len(parts) > depth + 1:
                return False
            return not any(p in _excluded_dirs for p in parts)

        # R52-09: eine Traversierung mit Endungsfilter statt einer je Endung.
        for f in iter_source_files(root, "*", skipped=skipped, predicate=_wanted):
            source_files.append(f)

    file_functions = {}
    files_scanned = 0
    limit_reached = False

    for f in source_files:
        if max_files > 0 and files_scanned >= max_files:
            limit_reached = True
            break
        try:
            fpath_str = str(f)
            lang_key = detect_language(fpath_str)
            if not lang_key:
                continue
            parser = _get_parser(lang_key)
            lang_obj = _get_language(lang_key)
            if parser is None or lang_obj is None:
                continue

            # R52-12: unlesbare regulaere Dateien zaehlen statt still zu ueberspringen.
            _problem = file_problem(fpath_str)
            if _problem:
                _unreadable.append((fpath_str, _problem))
                logger.warning("_extract_functions_from_file: %s uebersprungen (%s)", fpath_str, _problem)
                continue
            with open(fpath_str, "rb") as fh:
                source_bytes = fh.read()
            if not source_bytes:
                continue
            source_text = source_bytes.decode("utf-8", errors="replace")
            all_texts[fpath_str] = source_text

            func_query_text = _SYMBOL_QUERIES.get(lang_key) or _FALLBACK_QUERIES.get(lang_key)
            if not func_query_text:
                logger.debug("_extract_functions: keine Query fuer %r", lang_key)
                continue
            try:
                query = Query(lang_obj, func_query_text)
            except Exception as e:
                logger.debug("_extract_functions: Query failed for %r: %s", lang_key, e)
                continue

            tree = parser.parse(source_bytes)
            if not tree or not tree.root_node:
                continue

            functions = []
            # R42-P3-C16: ``seen_names`` deduplizierte pro **Name**. Die zweite
            # ``def run`` in derselben Datei galt damit als Referenz der ersten —
            # beide "benutzt", keine gemeldet. Jetzt zaehlt (Name, Zeile).
            seen_defs = set()
            qc = QueryCursor(query)
            for _pattern_idx, captures_dict in qc.matches(tree.root_node):
                for node in captures_dict.get("name", []):
                    name = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
                    line_num = node.start_point[0] + 1
                    if name and (name, line_num) not in seen_defs:
                        seen_defs.add((name, line_num))
                        functions.append((name, line_num))
            if functions:
                file_functions[fpath_str] = functions

            files_scanned += 1
            if files_scanned % 50 == 0:
                logger.debug("_extract_functions: scanned %d files so far (path=%s)", files_scanned, fpath)
        except Exception as e:
            if isinstance(e, OSError):
                _unreadable.append((str(f), f"unreadable: {e}"))
            logger.debug("_extract_functions: scanning file: %s", e)
            continue

    return file_functions, all_texts, limit_reached


_DEFINITION_NODE_TYPES = frozenset({
    "function_definition", "function_declaration", "function_item",
    "function_signature_item",
    "method_definition", "method_declaration", "method_signature",
    "class_definition", "class_declaration", "class_specifier",
    "type_declaration", "type_alias_declaration", "type_spec",
    "struct_item", "enum_item", "trait_item", "interface_declaration",
    "const_item", "contract_declaration", "static_item", "union_item",
    "macro_definition", "ghost_item", "enum_variant", "field_declaration",
    "associated_type",
})


def _walk_ast_for_function_ref(
    tree,
    source_bytes: bytes,
    func_name: str,
    def_file: str,
    def_line: int,
    search_path: str,
) -> int:
    """Walk tree-sitter AST counting identifier references to a function.

    Skips comments, imports, and type annotations to avoid false positives.
    Excludes the function's own definition line.
    """
    ref_count = 0

    def _walk(node, in_annotation=False, in_import=False):
        nonlocal ref_count
        node_type = node.type

        if node_type in ("comment", "block_comment", "line_comment"):
            return
        if node_type in (
            "type_annotation",
            "type_alias_declaration",
            "type_definition",
            "type_spec",
            "type_parameter",
            "type_parameters",
            "generic_type",
        ):
            in_annotation = True
        if node_type in (
            "import_statement",
            "import_from_statement",
            "import_declaration",
            "import_specifier",
            "import_alias",
            "require_statement",
            "import",
            "from_clause",
        ):
            in_import = True
        # R42-P3-05: ein Go-Methodenaufruf (``r.Save()``) und ein Rust-Feldzugriff
        # sind im AST ``field_identifier``, kein ``identifier``. Ohne den Knoten
        # blieb jede Methode ohne Treffer und galt als unbenutzt.
        if node_type in ("identifier", "property_identifier", "field_identifier"):
            # R42-P3-C16: der Name einer Definition ist keine Referenz. Vorher
            # wurde nur die Zeile der *eigenen* Definition ausgeschlossen — eine
            # zweite ``def run`` in derselben Datei zaehlte als Aufruf der ersten.
            parent = node.parent
            is_def_name = False
            if parent is not None and parent.type in _DEFINITION_NODE_TYPES:
                try:
                    is_def_name = parent.child_by_field_name("name") == node
                except Exception:  # noqa: BLE001 — Grammatik ohne name-Feld
                    is_def_name = False
            if not in_import and not in_annotation and not is_def_name:
                try:
                    text = source_bytes[node.start_byte : node.end_byte].decode("utf-8")
                except Exception:
                    text = ""
                if text == func_name:
                    if not (search_path == def_file and node.start_point[0] + 1 == def_line):
                        ref_count += 1
        for child in node.named_children:
            _walk(child, in_annotation, in_import)

    _walk(tree.root_node)
    return ref_count


def _definition_kind(text: str, def_line: int) -> str:
    """Art der Definition aus der Quellzeile (R30-05, R42-P3-C17).

    Der functions-Zweig kennt nur (name, zeile); ohne diesen Blick auf die
    Quellzeile wurden Klassen **und** Go-Typen als ``kind: "function"``
    gemeldet — ein unbenutzter ``struct`` sah damit wie eine Funktion aus.
    """
    lines = text.splitlines()
    if not (1 <= def_line <= len(lines)):
        return "function"
    stripped = lines[def_line - 1].lstrip()

    if stripped.startswith(("class ", "abstract class ", "export default class ",
                            "export class ")):
        return "class"
    if stripped.startswith(("interface ", "export interface ")):
        return "interface"
    # Go: ``type X struct {``, ``type X interface {``, ``type X = ...``
    if stripped.startswith("type "):
        if " struct" in stripped:
            return "struct"
        if " interface" in stripped:
            return "interface"
        return "type"
    # Go-Methoden: ``func (r *R) Save() …``
    if stripped.startswith("func ("):
        return "method"
    # Rust: ``struct``/``enum``/``trait``
    for kw, kind in (("struct ", "struct"), ("enum ", "enum"), ("trait ", "trait"),
                     ("impl ", "impl")):
        if stripped.startswith(("pub " + kw, kw)):
            return kind
    if stripped.startswith(("def ", "func ", "function ", "async def ", "async func ",
                            "export function ", "export async function ",
                            "export const ", "const ")):
        return "function"
    return "function"


def _check_functions_for_unused(file_functions: dict, all_texts: dict,
                                timeout: float = 0) -> list:
    """Check extracted functions for unused references across all texts.

    ``timeout`` (Sekunden, 0 = kein Limit) deckelt den Lauf.
    """
    import time as _time

    deadline = _time.monotonic() + timeout if timeout else 0.0
    timed_out = False
    # Baeume EINMAL pro Datei bauen: vorher parste jeder Funktionskandidat jede
    # Datei erneut (O(Funktionen x Dateien) Parses) — 60 Dateien 1,0 s,
    # 120 Dateien 4,0 s, 240 Dateien 8,3 s (R7-06).
    _tree_cache: dict = {}
    unused = []
    for fpath, funcs in file_functions.items():
        for func_name, def_line in funcs:
            if len(func_name) < 2 or func_name.startswith("__") or func_name.startswith("test_"):
                continue

            total_refs = 0
            for search_path, search_text in all_texts.items():
                try:
                    parsed = _tree_cache.get(search_path)
                    if parsed is None:
                        lang_key = detect_language(search_path)
                        if not lang_key:
                            continue
                        parser = _get_parser(lang_key)
                        if parser is None:
                            continue

                        source_bytes_c = search_text.encode("utf-8")
                        tree_c = parser.parse(source_bytes_c)
                        if not tree_c or not tree_c.root_node:
                            continue
                        parsed = (source_bytes_c, tree_c)
                        _tree_cache[search_path] = parsed
                    source_bytes, tree = parsed

                    total_refs += _walk_ast_for_function_ref(
                        tree,
                        source_bytes,
                        func_name,
                        fpath,
                        def_line,
                        search_path,
                    )
                except Exception as e:
                    logger.debug("_find_unused_functions: walking tree: %s", e)
                    continue

            if total_refs == 0:
                unused.append(
                    {
                        "name": func_name,
                        "file": fpath,
                        "line": def_line,
                        "kind": _definition_kind(all_texts.get(fpath, ""), def_line),
                        "total_references": total_refs,
                    }
                )

            if deadline and _time.monotonic() > deadline:
                timed_out = True
                break

        if timed_out:
            break

    if timed_out:
        logger.warning(
            "_check_functions_for_unused: Zeitbudget %.0fs ueberschritten — "
            "Ergebnis unvollstaendig", timeout,
        )

    return unused


def _find_unused_functions(path: str, depth: int = 5, max_files: int = 0,
                           timeout: float = 0, skipped: list | None = None,
                           unreadable: list | None = None) -> tuple:
    """Find unused functions across a project.

    Rueckgabe: ``(unused, files_scanned)`` — die Zahl gehoert in den Report
    (R42-P3-C14), sonst steht dort ``files_scanned: 0`` neben 39 Befunden.
    """
    from pathlib import Path as _Path

    root = _Path(path).expanduser().resolve()
    if not root.exists():
        return [], 0

    all_texts: dict = {}
    file_functions, all_texts, limit_reached = _extract_functions_from_file(
        path,
        all_texts,
        max_files,
        path,
        depth=depth,
        skipped=skipped,
        unreadable=unreadable,
    )
    files_read = len(all_texts)

    if not file_functions:
        return [], files_read

    unused = _check_functions_for_unused(file_functions, all_texts, timeout)

    if limit_reached:
        # Bei gekapptem Scan sind 0 Referenzen nicht beweisbar: Dateien
        # ausserhalb von max_files wurden nie gelesen. Vorher meldete das Tool
        # lebenden Code als unbenutzt (Bughunt R7-05).
        for entry in unused:
            entry["references_complete"] = False
            entry["note"] = (
                f"max_files={max_files} erreicht — Dateien ausserhalb wurden nicht "
                "gescannt; 0 Referenzen bedeutet 'unbekannt', nicht 'unbenutzt'"
            )
        logger.warning(
            "_find_unused_functions: reached max_files limit of %d (path=%s) — "
            "Referenzzaehlung unvollstaendig", max_files, path,
        )

    return unused, files_read


def code_unused_finder_tool(
    path: str,
    kinds: list = None,
    depth: int = 5,
    max_files: int = 500,
    timeout: int = 60,
) -> str:
    """Find unused imports and unused functions in a project.

    Uses tree-sitter AST analysis to detect:
    - Unused imports: names that are imported but never referenced in the file body
    - Unused functions: functions defined but never called project-wide

    Args:
        path: File or directory path to scan.
        kinds: Types of unused code to find: ["imports"], ["functions"], or both.
               (default: ["imports"]).
        depth: Scan depth for directories (default: 5).
        max_files: Max files to scan (default: 500).
        timeout: Max seconds to allow for scanning (default: 60).

    Returns:
        JSON with grouped unused code findings.

    """
    if kinds is None:
        kinds = ["imports"]

    # R9-04: ein Tippfehler im Pfad ergab `total_unused: 0` — ununterscheidbar
    # von "Projekt ist sauber". Erst pruefen, dann scannen.
    from pathlib import Path as _Path

    target = _Path(path).expanduser()
    if not target.exists():
        # Der Hinweis gehoert in die message: fmt_err verwirft `title` im
        # JSON-Modus, und dieser Pfad ist der Agenten-Pfad.
        return fmt_err(
            f"code_unused_finder: path not found: {path} — check the path; "
            "a non-existent path is not a clean project"
        )

    if "functions" in kinds and target.is_file():
        # R10-9: _find_unused_functions liefert fuer eine einzelne Datei nichts —
        # "keine unbenutzten Funktionen" ist dort nicht belegbar, weil die
        # Referenzsuche das Projekt braucht.
        return fmt_err(
            "code_unused_finder: kinds=['functions'] needs a directory — a single "
            "file cannot show whether a function is called anywhere; an empty "
            "result here would not mean 'clean'"
        )
    if target.is_file():
        _single_problem = file_problem(target)
        if _single_problem:
            return fmt_err(f"code_unused_finder: cannot read {path}: {_single_problem}")

    results = []
    timed_out = False

    # R36-01: Deckel-Zustand des Import-Scans getrennt mitfuehren.
    import_scan_state = {"limit_reached": False, "files_scanned": 0, "timed_out": False}
    # R42-P3-C14: der Funktions-Zweig las Dateien, ohne sie zu zaehlen.
    function_scan_state = {"limit_reached": False, "files_scanned": 0}
    # R52-12/19: Skipped- und Unlesbar-Listen beider Zweige getrennt sammeln.
    _skipped_imports: list = []
    _unreadable_imports: list = []
    _skipped_functions: list = []
    _unreadable_functions: list = []

    # R43-P2 (C13): ein negatives Zeitbudget wurde als "Scan timed out after -5s"
    # gemeldet. Ein Budget < 0 ist ein Aufruferfehler, kein Projektbefund.
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout < 0:
        return fmt_err(
            f"timeout must be >= 0 (got {timeout}); 0 disables the time budget."
        )

    def _run_scan():
        scan_results = []

        if "imports" in kinds:
            found, import_limit, import_files, import_timed_out = _find_unused_imports_scan(
                path, depth=depth, max_files=max_files, timeout=timeout,
                skipped=_skipped_imports, unreadable=_unreadable_imports,
            )
            import_scan_state["limit_reached"] = import_limit
            import_scan_state["files_scanned"] = import_files
            import_scan_state["timed_out"] = import_timed_out
            import_scan_state["files_skipped"] = len(_skipped_imports)
            import_scan_state["skipped"] = _skipped_imports[:10]
            scan_results.extend(found)

        if "functions" in kinds:
            import inspect as _inspect
            import time as _time  # der Alias oben ist lokal zu _find_unused_imports

            _t0 = _time.monotonic()
            _fn_kw = {"depth": depth, "max_files": max_files, "timeout": timeout}
            # R43-Test-Monkeypatch (test_r43_unused_timeout_is_reported) hat die
            # alte Signatur ohne skipped/unreadable: nur uebergeben wenn vorhanden.
            try:
                _params = _inspect.signature(_find_unused_functions).parameters
            except (TypeError, ValueError):
                _params = {}
            if "skipped" in _params:
                _fn_kw["skipped"] = _skipped_functions
            if "unreadable" in _params:
                _fn_kw["unreadable"] = _unreadable_functions
            found, functions_files = _find_unused_functions(path, **_fn_kw)
            _elapsed = _time.monotonic() - _t0
            function_scan_state["files_scanned"] = functions_files
            # R43-P2 (B9): der functions-Zweig prueft kein eigenes Zeitbudget —
            # timeout=1 auf 750 Funktionen lief voll durch und meldete das
            # Ergebnis als vollstaendig. Die Ueberschreitung wird jetzt gemessen.
            if timeout and _elapsed > timeout:
                function_scan_state["timed_out"] = True
                function_scan_state["elapsed"] = round(_elapsed, 2)
            scan_results.extend(found)

        return scan_results

    # Synchronous execution - avoids tree-sitter signal.signal() crash in sub-thread
    results = _run_scan()
    # R42-P3-04: der Import-Scan kennt den Timeout jetzt selbst und meldet ihn.
    timed_out = bool(import_scan_state.get("timed_out")) or bool(
        function_scan_state.get("timed_out")
    )

    # Kappung an den Eintraegen ablesen: bei erreichtem max_files sind
    # 0 Referenzen nicht beweisbar (R7-05).
    # R36-01: bei null Treffern gibt es nichts abzuleiten — der Deckel des
    # Import-Scans kommt deshalb direkt aus dem Scanner.
    limit_reached = (
        any(r.get("references_complete") is False for r in results)
        or import_scan_state["limit_reached"]
    )

    # Group by file for a clean output
    by_file: dict = {}
    for r in results:
        fpath = r.get("file", "")
        if fpath not in by_file:
            by_file[fpath] = []
        by_file[fpath].append(r)

    # Sort for deterministic output
    sorted_files = sorted(by_file.keys())
    grouped = []
    for fpath in sorted_files:
        grouped.append(
            {
                "file": fpath,
                "unused": by_file[fpath],
                "total": len(by_file[fpath]),
            }
        )

    total = len(results)
    result = {
        "status": "ok",
        "project": str(path),
        "total_unused": total,
        # R42-P3-C14: "gelesene Dateien" ist die Summe der Scans der aktiven
        # Zweige; die Aufteilung steht daneben, damit die Zahl nachvollziehbar
        # bleibt (eine Datei kann in beiden Zweigen gelesen werden).
        "files_scanned": import_scan_state["files_scanned"] + function_scan_state["files_scanned"],
        "scan_files": {
            "imports": import_scan_state["files_scanned"],
            "functions": function_scan_state["files_scanned"],
        },
        "files": grouped,
    }
    # R49-13: uebersprungene nicht-regulaere Dateien gehoeren in die Antwort.
    # R52-19: auch der functions-Zweig meldet sie; ueber beide Zweige dedupliziert.
    _all_skipped = sorted(set(_skipped_imports) | set(_skipped_functions))
    _all_unreadable = list({
        p: e for p, e in (_unreadable_imports + _unreadable_functions)
    }.items())
    warnings = []
    if _all_skipped:
        # R52-25: FIFOs heissen not_regular, nicht unreadable.
        result["files_skipped"] = len(_all_skipped)
        result["skipped"] = {"not_regular": len(_all_skipped)}
        result["skipped_files"] = _all_skipped[:10]
        result["status"] = "partial"
        warnings.append(
            f"{len(_all_skipped)} nicht-regulaere Datei(en) uebersprungen (FIFO/Socket/"
            "Device) — das Ergebnis ist NICHT vollstaendig."
        )
    if _all_unreadable:
        # R52-12: unlesbare regulaere Dateien zaehlen und melden.
        result["file_errors"] = len(_all_unreadable)
        result["file_error_details"] = [f"{p}: {e}" for p, e in _all_unreadable[:5]]
        result["status"] = "partial"
        warnings.append(
            f"{len(_all_unreadable)} Datei(en) nicht lesbar uebersprungen — "
            "das Ergebnis ist NICHT vollstaendig."
        )
    if timed_out:
        # R42-P3-04/R43-P2: ein abgebrochener Scan ist kein "sauberes Projekt".
        result["status"] = "partial"
        result["timed_out"] = True
        _branches = []
        if import_scan_state.get("timed_out"):
            _branches.append("imports")
        if function_scan_state.get("timed_out"):
            _branches.append("functions")
        result["timed_out_branches"] = _branches
        warnings.append(
            f"Scan timed out after {timeout}s ({', '.join(_branches) or 'unbekannt'}) — "
            f"results are incomplete; 'no unused …' is NOT proven for the unscanned files."
        )
    if max_files > 0:
        result["max_files_limit"] = max_files
    if import_scan_state["limit_reached"]:
        # R36-01: "keine ungenutzten Importe" ist fuer die nicht gescannten
        # Dateien nicht belegt — die Antwort darf nicht als clean gelesen werden.
        result["status"] = "partial"
        result["limit_reached"] = True
        warnings.append(
            f"max_files erreicht: nur {import_scan_state['files_scanned']} Dateien "
            "auf ungenutzte Importe geprueft — fuer den Rest ist 'keine' NICHT belegt. "
            "Erhoehe max_files fuer eine belastbare Aussage."
        )
    if limit_reached:
        result["limit_reached"] = True
        warnings.append(
            "max_files erreicht: Funktionen ohne Referenzen sind NICHT als "
            "unbenutzt belegt. Erhoehe max_files fuer eine belastbare Aussage."
        )
    if warnings:
        result["warning"] = " ".join(warnings)

    return fmt_report(result, title="🧹 Unused Code")


CODE_UNUSED_FINDER_SCHEMA = {
    "name": "code_unused_finder",
    "description": "Find unused imports and unused functions in a project. "
    "Uses tree-sitter AST analysis to detect dead code.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File or directory path to scan"},
            "kinds": {
                "type": "array",
                "items": {"type": "string", "enum": ["imports", "functions"]},
                "description": "Types of unused code to find (default: ['imports'])",
            },
            "depth": {"type": "integer", "description": "Scan depth for directories (default: 5)"},
            "max_files": {"type": "integer", "description": "Max files to scan (default: 500)"},
            "timeout": {"type": "integer", "description": "Max seconds to allow for scanning (default: 60)"},
        },
        "required": ["path"],
    },
}


def _handle_code_unused_finder(args, **kw):
    return code_unused_finder_tool(
        path=args.get("path", ""),
        kinds=args.get("kinds", ["imports"]),
        depth=args.get("depth", 5),
        max_files=args.get("max_files", 500),
        timeout=args.get("timeout", 60),
    )
