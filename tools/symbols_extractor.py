"""Extracted from code_tools.py — symbols_extractor.

R53-11: Registriert ist dieses Modul (``__init__.py``, ``code_tools.py``).
Der historische Zwilling ``tools/symbols.py`` wird weiterhin von
``tools/__init__.py``, ``overview``, ``capsule``, ``export`` und Tests
importiert — Fixes an Extraktion/Traversierung muessen in beiden Dateien
gespiegelt werden, sonst laufen die Pfade wieder auseinander.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .path_hints import path_error
from .._dep_hint import missing_message
from .._fmt import fmt_err, fmt_result
from .._logging import setup_logger as _setup_code_intel_logger
from .base import (
    _EXT_TO_LANG,
    _SYMBOL_QUERIES,
    _classify_symbol_kind,
    _detect_if_method,
    _get_language,
    _get_parser,
    detect_language,
)
from .cache import _DIR_SYMBOL_CACHE, _SYMBOL_CACHE, _set_cache, _set_dir_cache
from .._limits import MAX_FILE_BYTES, file_problem
from .base import iter_source_files

logger = _setup_code_intel_logger(__name__)

def _setup_query(lang_key: str):
    """Load parser and language, then compile symbol query.

    Returns ``(parser, language, query)`` or ``None`` on failure.
    """
    from tree_sitter import Query
    parser = _get_parser(lang_key)
    lang = _get_language(lang_key)
    if parser is None or lang is None:
        return None
    query_text = _SYMBOL_QUERIES.get(lang_key)
    if not query_text:
        # Fallback: generic query for common definitions
        query_text = (
            "(function_definition name: (identifier) @name) @def\n"
            "(class_definition name: (identifier) @name) @def\n"
            "(function_declaration name: (identifier) @name) @def\n"
            "(class_declaration name: (type_identifier) @name) @def\n"
        )
    try:
        query = Query(lang, query_text)
    except Exception as e:
        logger.debug("Query compile error for %s: %s", lang_key, e)
        return None
    return parser, lang, query



def _extract_candidate(def_node, name_node, source, source_lines, kind, include_body):
    """Build a single symbol dict from an AST match."""
    name_text = name_node.text.decode("utf-8", errors="replace")
    start_line = def_node.start_point[0] + 1
    end_line = def_node.end_point[0] + 1
    sig_start = def_node.start_point[0]
    # +1, weil end_point[0] der Index der letzten Zeile ist: ohne das Inkrement
    # ist die Signatur bei einzeiligen Symbolen leer (sig_end == sig_start).
    sig_end = min(def_node.end_point[0] + 1, sig_start + 2)
    signature = b"\n".join(source_lines[sig_start:sig_end]).decode("utf-8", errors="replace")
    # R19-08: ein UTF-8-BOM (utf-8-sig) blieb am Anfang der Signatur stehen —
    # ".strip()" entfernt U+FEFF nicht, weil es kein Whitespace ist. Wer
    # Signaturen vergleicht, sah ein unsichtbares Zeichen mehr.
    signature = signature.lstrip("\ufeff").strip()
    sym = {
        "name": name_text,
        "kind": kind,
        "line": start_line,
        "end_line": end_line,
        "signature": signature,
    }
    if include_body:
        sym["body"] = source[def_node.start_byte:def_node.end_byte].decode("utf-8", errors="replace")
    return sym


def _ensure_utf8(source: bytes) -> bytes:
    """Bytes fuer tree-sitter nach UTF-8 bringen (Bughunt R7-20).

    Nicht-UTF-8-Quellen (latin-1, windows-1252) liessen den Parser den
    Identifier an der ersten ungueltigen Sequenz abschneiden: ``grüße`` wurde
    zu ``gr`` — mit ``✅ Success``. Latein-1 ist fuer solche Dateien die
    verlustfreie Annahme (Windows-1252 unterscheidet sich nur in 0x80-0x9F).
    """
    try:
        source.decode("utf-8")
        return source
    except UnicodeDecodeError:
        return source.decode("latin-1", errors="replace").encode("utf-8")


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

    source = _ensure_utf8(source)
    # R55-06: CR-only-Quellen auf LF normalisieren (laengengleich).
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



def _count_lines(source: bytes) -> int:
    """Zeilenzahl; eine leere Datei hat 0 Zeilen, nicht 1 (R8-30).

    R57-08: CR-only Dateien (alte Mac-Zeilenenden) zaehlten 1 statt N —
    ``\\r\\n`` zaehlt einmal, jedes ``\\n`` oder ``\\r`` sonst.
    """
    if not source:
        return 0
    return source.count(b"\n") + source.count(b"\r") - source.count(b"\r\n") + 1


def _syntax_note(file_path: str, lang_key: str, total_lines: int) -> dict:
    """``syntax_errors`` + Hinweis, wenn der Parser ERROR-Knoten findet."""
    note: dict = {}
    if total_lines == 0:
        note["message"] = "File is empty (0 bytes)."
        return note
    try:
        from .symbols import source_has_syntax_errors

        if source_has_syntax_errors(file_path, lang_key):
            note["syntax_errors"] = True
            note["hint"] = (
                "The parser found syntax errors in this file — symbols may be "
                "partial or invented. Read the file before trusting them."
            )
    except Exception:  # noqa: BLE001
        pass
    return note


def _format_symbols_output(
    file_path: str,
    symbols: List[dict],
    total_lines: int,
    lang_key: str,
    _raw: bool = False,
    total: Optional[int] = None,
    pattern: Optional[str] = None,
) -> str:
    """Format extracted symbols into a compact, token-efficient string.

    ``total`` ist die Zahl der gefundenen Symbole **vor** dem ``max_results``-
    Deckel. R33-S2: ohne dieses Feld meldete ``symbol_count`` bei 300 ``def``s
    nur 200 und sah wie die Gesamtzahl aus — ohne ``truncated``, ohne ``total``.
    """
    _truncation: dict = {}
    # R37-19: total_symbols gehoert auch ohne Kappung in die Antwort. Vorher
    # hing das Feld davon ab, ob max_results gegriffen hat.
    if total is not None:
        _truncation = {"total_symbols": total}
        if total > len(symbols):
            _truncation["truncated"] = {
                "dropped": total - len(symbols),
                "of": total,
                "hint": "Raise max_results to see the rest.",
            }
    if not symbols:
        # R53-11 (R49-C-16): mit `pattern` ist "File may be empty or language
        # not supported" falsch — die Datei wurde geparst, der Filter traf nur
        # nichts. total_symbols kommt aus `total` (vor dem pattern-Filter).
        _message = (
            f"No symbol matched pattern {pattern!r}. The file was parsed — "
            "drop the pattern to list every symbol."
            if pattern else
            "No symbols found. File may be empty or language not supported."
        )
        # symbol_count gehoert auch in den Leerfall: sonst fehlt der Schluessel
        # mal und ist mal da, und Consumer koennen sich nicht auf ihn verlassen
        # (Bughunt Runde 11, R11-05).
        return fmt_result({
            "status": "ok",
            "path": file_path,
            "language": lang_key,
            "total_lines": total_lines,
            "symbol_count": 0,
            "symbols": [],
            "message": _message,
            **_truncation,
            **_syntax_note(file_path, lang_key, total_lines),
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

    payload = {
        "status": "ok",
        "path": file_path,
        "language": lang_key,
        "total_lines": total_lines,
        "symbol_count": len(symbols),
        "symbols": symbols,
        "formatted": "\n".join(lines),
        **_truncation,
        **_syntax_note(file_path, lang_key, total_lines),
    }
    # t6: grosse Ergebnislisten nicht per cap_output auf ~24 Symbole schrumpfen —
    # kompakter Modus (Dicts name/line/kind/end_line ohne Signatur) bis ~4,4k
# serialisierte Zeichen, Rest-Hinweis.
    from .._limits import COMPACT_TRIGGER_CHARS, compact_symbols_payload, json_size

    probe = {k: v for k, v in payload.items() if k != "formatted"}
    if json_size(probe) > COMPACT_TRIGGER_CHARS:
        return fmt_result(compact_symbols_payload(payload, symbols, total), raw=_raw)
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
        return fmt_err(path_error(path))

    if target.is_dir():
        return _symbols_scan_directory(target, language, pattern, kind, max_results, _raw=_raw)

    # Single file
    lang_key = detect_language(str(target), language)
    if lang_key is None:
        from .path_hints import unsupported_language_error

        return fmt_err(
            unsupported_language_error(path, set(_EXT_TO_LANG.values()))
        )

    _stats: dict = {}
    symbols, total_lines, skip_reason = _symbols_extract_single(
        target, lang_key, pattern, kind, include_body, max_results, _stats
    )
    if skip_reason == "too_large":
        size_mb = target.stat().st_size / 1_000_000
        limit_mb = MAX_FILE_BYTES / 1_000_000
        return fmt_err(
            f"{target} is {size_mb:.1f} MB — over MAX_FILE_BYTES ({limit_mb:.0f} MB). "
            f"Nothing was parsed; this is NOT an empty file.",
            title="⚠️ File skipped (too large)",
        )
    if skip_reason == "not_regular":
        return fmt_err(
            f"{target} is not a regular file (FIFO, socket or device). "
            f"Nothing was parsed; reading it would block.",
            title="⚠️ File skipped (not a regular file)",
        )
    if skip_reason == "unreadable":
        return fmt_err(
            f"{target} cannot be read (missing or permission denied).",
            title="⚠️ File skipped (unreadable)",
        )
    return _format_symbols_output(
        str(target), symbols, total_lines, lang_key, _raw=_raw,
        total=_stats.get("total"), pattern=pattern,
    )


#: Deckel fuer die Symbolsuche im Baum: verhindert, dass ein Aufruf auf einem
#: Monorepo alle Dateien parst. Der Symbol-Cache greift fuer bereits gelesene.
_MAX_TREE_FILES = 300


def _resolve_symbol_in_tree(
    target: Path, symbol: str, language: Optional[str] = None,
) -> tuple[Optional[Path], Optional[int], Optional[str]]:
    """Symbol ueber einen Projektbaum aufloesen — ``(datei, line, error)``.

    R12-02: Die Graph-Ops bekommen als ``path`` das Projektverzeichnis. Ohne
    diesen Zweig scheiterte ``symbol`` dort zwangslaeufig an ``is_file()``.
    Mehrdeutigkeit wird wie im Datei-Pfad als Kandidatenliste gemeldet, nicht
    als blinder erster Treffer.
    """
    matches: list[tuple[Path, dict]] = []
    seen = 0
    for ext, lang_key in _EXT_TO_LANG.items():
        if language and lang_key != language:
            continue
        for file in iter_source_files(target, f"*{ext}"):
            if not file.is_file():
                continue
            seen += 1
            if seen > _MAX_TREE_FILES:
                break
            try:
                symbols, _total, _skip = _symbols_extract_single(
                    file, lang_key, None, None, False, None,
                )
            except Exception:  # noqa: BLE001 — eine kaputte Datei stoppt die Suche nicht
                continue
            for sym in symbols or []:
                if sym.get("name") == symbol:
                    matches.append((file, sym))
    if not matches:
        return None, None, f"Symbol '{symbol}' not found under {target} — pass line="
    if len(matches) > 1:
        listing = "; ".join(
            f"{f.relative_to(target)}:{m.get('line')} ({m.get('kind')})"
            for f, m in matches[:8]
        )
        more = "" if len(matches) <= 8 else f" (+{len(matches) - 8} more)"
        return None, None, (
            f"Symbol '{symbol}' is ambiguous under {target}: {listing}{more} — pass line="
        )
    return matches[0][0], int(matches[0][1].get("line") or 1), None


def locate_symbol(
    path: str, symbol: str, language: Optional[str] = None,
) -> tuple[Optional[str], Optional[int], Optional[str]]:
    """Symbol zu ``(datei, line, error)`` aufloesen — Datei oder Projektbaum.

    Anders als ``resolve_symbol_position`` liefert das auch die *Datei*: bei
    einem Verzeichnis als ``path`` liegt der Treffer in einer anderen Datei als
    der uebergebene Pfad (R12-02).
    """
    target = Path(path).expanduser()
    if not target.exists():
        return None, None, path_error(path)
    if target.is_dir():
        file, line, problem = _resolve_symbol_in_tree(target, symbol, language)
        return (str(file) if file is not None else None), line, problem
    lang = language
    if not lang:
        ext = target.suffix.lower()
        lang = next((lk for e, lk in _EXT_TO_LANG.items() if e == ext), None)
    if not lang:
        return None, None, f"Could not detect language for {target.name} — pass language="
    try:
        symbols, _total, skip = _symbols_extract_single(target, lang, None, None, False, None)
    except Exception as exc:  # noqa: BLE001
        return None, None, f"Could not parse {target.name}: {exc}"
    if skip == "too_large":
        return None, None, f"{target.name} is too large for symbol extraction — pass line="
    hits = [s for s in symbols if s.get("name") == symbol]
    if not hits:
        return None, None, f"Symbol '{symbol}' not found in {target.name} — pass line="
    if len(hits) > 1:
        listing = "; ".join(f"line {h.get('line')} ({h.get('kind')})" for h in hits[:8])
        more = "" if len(hits) <= 8 else f" (+{len(hits) - 8} more)"
        return None, None, (
            f"Symbol '{symbol}' is ambiguous in {target.name}: {listing}{more} — pass line="
        )
    return str(target), int(hits[0].get("line") or 1), None


def resolve_target_line(
    path: str, line: Optional[int], symbol: Optional[str], language: Optional[str] = None,
) -> tuple[Optional[str], Optional[int], Optional[str]]:
    """Ziel für eine Graph-Abfrage bestimmen — ``(datei, line, error)``.

    ``line`` hat Vorrang (dann bleibt ``path`` wie uebergeben), sonst wird
    ``symbol`` aufgeloest. R12-02: ``callers``, ``callees`` und ``blast_radius``
    verlangten ``line``, obwohl das Tool ``symbol`` bewirbt.
    """
    if line not in (None, "", 0):
        try:
            return path, int(line), None
        except (TypeError, ValueError):
            return None, None, f"line must be an integer — got {line!r}"
    if not symbol:
        return None, None, None
    return locate_symbol(path, symbol, language)


def line_from_symbol(
    path: str, line: Optional[int], symbol: Optional[str], language: Optional[str] = None,
) -> tuple[Optional[int], Optional[str]]:
    """Nur die Zeile — Bequemlichkeit fuer Aufrufer, die den Pfad schon haben."""
    _file, resolved, problem = resolve_target_line(path, line, symbol, language)
    if problem:
        return None, problem
    return resolved, None


def resolve_symbol_position(
    path: str, symbol: str, language: Optional[str] = None,
) -> tuple[Optional[int], Optional[int], Optional[str]]:
    """Position eines Symbols per Name — ``(line, character, error)``.

    R10-C7: ``rename``, ``call_hierarchy`` und ``diagram_symbol`` verlangten
    ``line``, obwohl das Symbol ueber den Namen eindeutig ist; der im Schema
    beworbene Aufruf scheiterte und kostete einen zweiten Versuch. ``line`` ist
    jetzt optional, und bei Mehrdeutigkeit kommt eine Kandidatenliste zurueck
    statt eines blinden Treffers.

    ``line`` ist 1-basiert, ``character`` bleibt ``None`` (Auto-Detect), weil
    die Spalte je nach Aufrufer anders gebraucht wird.
    """
    target = Path(path).expanduser()
    if target.is_dir():
        # R12-02: Der normale ``path`` der Graph-Ops ist das Projektverzeichnis.
        # Vorher endete jeder symbolbasierte Aufruf hier mit "Not a file".
        _file, line, problem = _resolve_symbol_in_tree(target, symbol, language)
        return line, None, problem
    if not target.is_file():
        return None, None, f"Not a file: {path}"
    lang = language
    if not lang:
        ext = target.suffix.lower()
        lang = next((lk for e, lk in _EXT_TO_LANG.items() if e == ext), None)
    if not lang:
        return None, None, f"Could not detect language for {target.name} — pass language="
    try:
        symbols, _total, skip = _symbols_extract_single(target, lang, None, None, False, None)
    except Exception as exc:  # noqa: BLE001 — Aufloesung darf nicht kippen
        return None, None, f"Could not parse {target.name}: {exc}"
    if skip == "too_large":
        return None, None, f"{target.name} is too large for symbol extraction — pass line="
    matches = [s for s in symbols if s.get("name") == symbol]
    if not matches:
        # 0.6.152 (Adoption B3): Kandidaten nennen statt nur "not found".
        # Gemessen: code_capsule mit falsch geratenem Symbol endete in
        # "nicht aufgeloest (… not found in … — pass line=)" ohne Hinweis,
        # welcher Name in der Datei steht.
        low = symbol.lower()
        near = [
            s for s in symbols
            if low in str(s.get("name") or "").lower()
            or str(s.get("name") or "").lower() in low
        ][:5]
        hint = ""
        if near:
            hint = " Meinten Sie: " + ", ".join(
                f"{n.get('name')} (line {n.get('line')})" for n in near
            ) + "."
        return None, None, f"Symbol '{symbol}' not found in {target.name} — pass line={hint}"
    if len(matches) > 1:
        listing = "; ".join(
            f"line {m.get('line')} ({m.get('kind')})" for m in matches[:8]
        )
        more = "" if len(matches) <= 8 else f" (+{len(matches) - 8} more)"
        return None, None, (
            f"Symbol '{symbol}' is ambiguous in {target.name}: {listing}{more} — pass line="
        )
    return int(matches[0].get("line") or 1), None, None


def _symbols_extract_single(
    target: Path, lang_key: str,
    pattern: Optional[str], kind: Optional[str], include_body: bool,
    max_results: Optional[int] = None,
    stats: Optional[dict] = None,
) -> tuple[List[dict], int, Optional[str]]:
    """Extract symbols from a single file with caching.

    Returns ``(symbols, total_lines, skip_reason)``. ``skip_reason`` ist
    ``"too_large"``, wenn der Groessendeckel gegriffen hat — ohne dieses Signal
    baute der Aufrufer ``"File is empty (0 bytes)."`` bei einer 5 MB grossen
    Datei (R10-4).
    """
    _problem = file_problem(target)
    if _problem is not None:
        if _problem == "too_large":
            logger.warning(
                "extract_symbols_from_file: %s ueberschreitet MAX_FILE_BYTES (%d) — "
                "uebersprungen", target, MAX_FILE_BYTES,
            )
        else:
            # R33-C1: FIFO/Device/fehlende Datei ist nicht "zu gross" — die
            # falsche Begruendung schickt den Agenten in die falsche Richtung.
            logger.warning(
                "extract_symbols_from_file: %s ist keine lesbare regulaere Datei "
                "(%s) — uebersprungen", target, _problem,
            )
        return [], 0, _problem
    # mtime_ns + Groesse: st_mtime hat je nach Dateisystem 1-s-Granularitaet,
    # und Zeitstempel-bewahrende Werkzeuge (rsync -t, cp -p, tar -x) erben die
    # alte mtime — dann lieferte der Cache alte Symbole (R7-13).
    _st = target.stat()
    mtime = _st.st_mtime_ns
    # R53-11: total_symbols zaehlt die Symbole VOR dem pattern-Filter. Vorher
    # lief extract_symbols(pattern_filter=pattern) und total_found war 0, sobald
    # der Filter nichts traf — die Datei hatte aber Symbole.
    cache_key = (f"{str(target)}|{mtime}|{_st.st_size}|{lang_key}|"
                 f"{pattern or ''}|{kind or ''}|{include_body}")
    _all_key = (f"{str(target)}|{mtime}|{_st.st_size}|{lang_key}||"
                f"{kind or ''}|{include_body}")

    # Einzelner dict-Zugriff statt "in" + "[]": dazwischen kann
    # clear_symbol_cache() aus einer anderen Session laufen (R7-10).
    _all_symbols = _SYMBOL_CACHE.get(_all_key)
    if _all_symbols is not None:
        total_lines = _count_lines(target.read_bytes())
    else:
        source = target.read_bytes()
        total_lines = _count_lines(source)
        _all_symbols = extract_symbols(
            source, lang_key,
            pattern_filter=None,
            kind_filter=kind,
            include_body=include_body,
        )
        _set_cache(_all_key, _all_symbols)
    total_found = len(_all_symbols)
    if pattern:
        _pf = pattern.lower()
        symbols = [s for s in _all_symbols if _pf in s.get("name", "").lower()]
    else:
        symbols = _all_symbols
    if cache_key != _all_key:
        _set_cache(cache_key, symbols)
    if max_results is not None and max_results > 0 and len(symbols) > max_results:
        symbols = symbols[:max_results or None]
    if stats is not None:
        stats["total"] = total_found
        stats["returned"] = len(symbols)
    return symbols, total_lines, None



def _dir_signature(target: Path) -> tuple:
    """(Pfad, mtime) aller Kandidatendateien — Basis fuer den Verzeichnis-Cache.

    Ein reiner Vergleich der bekannten mtimes erkennt neue Dateien nie; die
    Dateiliste faengt das ab, ohne dass geparst werden muss.
    """
    entries = []
    for ext in _EXT_TO_LANG:
        for path in iter_source_files(target, f"*{ext}"):
            try:
                if not path.is_file():
                    continue
                _st = path.stat()
                entries.append((str(path), _st.st_mtime_ns, _st.st_size))
            except OSError:
                continue
    return tuple(entries)


def _symbols_scan_directory(
    target: Path, language: Optional[str],
    pattern: Optional[str], kind: Optional[str],
    max_results: int = 200,
    _raw: bool = False,
) -> str:
    """Scan all supported files in a directory for symbols."""
    # --- Directory-level caching ---
    # _raw gehoert in den Key: sonst liefert der Cache nach einem _raw-Aufruf
    # auch fuer den Panel-Pfad (und umgekehrt) das falsche Format.
    dir_cache_key = (
        f"{str(target.resolve())}|{str(language)}|{str(pattern or '')}|"
        f"{str(kind or '')}|{max_results}|raw={_raw}"
    )

    signature = _dir_signature(target)
    if dir_cache_key in _DIR_SYMBOL_CACHE:
        entry = _DIR_SYMBOL_CACHE[dir_cache_key]
        # Vergleich der KOMPLETTEN Dateiliste, nicht nur der bekannten mtimes:
        # eine neu angelegte Datei war sonst unsichtbar, bis eine bekannte
        # Datei sich aenderte (Bughunt-Runde 5, F22).
        if entry.get("signature") == signature:
            return entry["result"]
        del _DIR_SYMBOL_CACHE[dir_cache_key]

    results = []
    all_symbols = []
    count = 0
    done = False
    # R55-09: stiller Abbruch bei max_results — jetzt scan_truncated.
    hit_limit = False
    dir_files = {}  # {file_path: mtime} for directory-level caching
    # R53-11: R52-09/12/25-Fixes aus dem Zwilling hierher geholt —
    # eine Traversierung mit Endungsfilter, nicht-regulaere und unlesbare
    # Dateien zaehlen statt still zu verschwinden.
    _skipped: list = []
    file_errors: list = []
    total_before_filter = 0
    exts = {ext.lower() for ext in _EXT_TO_LANG}

    def _wanted(p):
        if p.suffix.lower() in exts:
            return True
        return p.suffix == "" and not p.is_file()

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
        _problem = file_problem(file_path)
        if _problem:
            file_errors.append((str(file_path), _problem))
            logger.warning("symbols: %s uebersprungen (%s)", file_path, _problem)
            continue
        try:
            _st = file_path.stat()
            mtime = _st.st_mtime_ns
            _st_size = _st.st_size
        except OSError as exc:
            file_errors.append((str(file_path), f"unreadable: {exc}"))
            continue

        # Track for dir cache
        dir_files[str(file_path)] = mtime

        cache_key = (f"{str(file_path)}|{mtime}|{_st_size}|{file_lang}||"
                     f"{kind or ''}|False")
        _all_syms = _SYMBOL_CACHE.get(cache_key)
        if _all_syms is not None:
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
            _all_syms = extract_symbols(
                source, file_lang,
                pattern_filter=None,
                kind_filter=kind,
                include_body=False,
            )
            _set_cache(cache_key, _all_syms)

        # R53-11/C19: total_symbols zaehlt vor dem pattern-Filter.
        total_before_filter += len(_all_syms)
        if pattern:
            _pf = pattern.lower()
            syms = [s for s in _all_syms if _pf in s.get("name", "").lower()]
        else:
            syms = _all_syms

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
            "total_lines": _count_lines(source),
            "symbol_count": len(syms),
            "symbols": syms,
        })
        for s in syms:
            s["file"] = str(file_path)
            all_symbols.append(s)
        count += len(syms)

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
            payload["files_skipped"] = len(_skipped)
            payload["skipped"] = {"not_regular": len(_skipped)}
            payload["status"] = "partial"
        if file_errors:
            payload["file_errors"] = len(file_errors)
            payload["file_error_details"] = [
                f"{p}: {e}" for p, e in file_errors[:5]
            ]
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
        if pattern:
            message = (
                f"No symbol matched pattern {pattern!r}. "
                f"{total_before_filter} symbol(s) were found before the filter — "
                "drop the pattern to list them."
            )
        else:
            message = "No symbols found in directory scan."
        result_str = fmt_result(_with_status({
            "path": str(target),
            "message": message,
            "supported_extensions": sorted(set(_EXT_TO_LANG.values())),
            "total_symbols": total_before_filter,
        }), raw=_raw)
        if not _skipped and not file_errors:
            _set_dir_cache(dir_cache_key, {
                "files": dir_files,
                "signature": signature,
                "result": result_str,
            })
        return result_str

    lines = [f"Directory: {target} ({len(results)} files with symbols)"]
    for r in results:
        lines.append(f"\n{r['path']} ({r['total_lines']} lines, {r['language']})")
        for sym in r["symbols"]:
            sig = sym["signature"]
            if len(sig) > 100:
                sig = sig[:97] + "..."
            lines.append(f"  L{sym['line']:>4d}  [{sym['kind']}] {sym['name']}  {sig}")

    result_str = fmt_result(_with_status({
        "status": "ok",
        "path": str(target),
        "file_count": len(results),
        "total_symbols": total_before_filter,
        "results": results,
        "formatted": "\n".join(lines),
    }), raw=_raw)

    # --- Populate directory cache ---
    if not _skipped and not file_errors:
        _set_dir_cache(dir_cache_key, {
            "files": dir_files,
            "signature": signature,
            "result": result_str,
        })

    return result_str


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

# ---------------------------------------------------------------------------


def _handle_code_symbols(args, **kw):
    return code_symbols_tool(
        path=args.get("path", ""),
        pattern=args.get("pattern"),
        kind=args.get("kind"),
        include_body=args.get("include_body", False),
        language=args.get("language"),
        max_results=args.get("max_results", 200),
        # _raw durchreichen: ohne das liefert der Handler ein rich-Panel, das
        # programmatische Aufrufer (Scout, hooks) nicht per json.loads lesen
        # koennen — sie bekommen dann still 0 Symbole.
        _raw=bool(args.get("_raw", False)),
    )
