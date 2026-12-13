"""ast-edit/ — AST-based code editing tools."""

import bisect
import codecs
import logging
import re
from pathlib import Path
from typing import List, Optional

from ..._offsets import detect_encoding

logger = logging.getLogger("agentiker_code_intel")

# PEP 263: ``# -*- coding: latin-1 -*-`` in Zeile 1/2.
_CODING_COOKIE_RE = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")

def _prepare_parse(source: bytes) -> tuple:
    """Bringt *source* in eine Form, die tree-sitter parsen kann (R32-B2).

    tree-sitter erwartet UTF-8. Eine latin-1-Datei mit ``def größe`` liefert
    sonst ERROR-Knoten und das Symbol ist nicht auffindbar. Zurueck kommt
    ``(parse_bytes, offset_map)``; ``offset_map`` uebersetzt einen Byte-Offset
    aus dem Parse-Text in den Offset der Originaldatei (``None`` = identisch).
    """
    encoding = detect_encoding(source)
    if encoding == "utf-8":
        return source, None
    if encoding == "utf-8-sig":
        bom = 3 if source.startswith(codecs.BOM_UTF8) else 0
        return source[bom:], (lambda pos, _b=bom: pos + _b)

    text = source.decode(encoding)
    parse_bytes = text.encode("utf-8")
    starts = [0]
    originals = [0]
    u = 0
    o = 0
    for char in text:
        u += len(char.encode("utf-8"))
        o += len(char.encode(encoding))
        starts.append(u)
        originals.append(o)

    def _map(pos: int, _starts=starts, _originals=originals) -> int:
        idx = bisect.bisect_left(_starts, pos)
        return _originals[min(idx, len(_originals) - 1)]

    return parse_bytes, _map


def _find_symbol_in_ast(
    path: str,
    symbol_name: str,
    language: Optional[str] = None,
) -> Optional[dict]:
    """Find a symbol in a source file using tree-sitter AST.

    Returns a dict with byte-exact boundaries:

        {name, kind, start_byte, end_byte, start_line, end_line, body}

    Supports name_path syntax: ``"ClassName/method_name"``.
    Returns ``None`` if the symbol is not found.
    """
    # Lazy imports from code_tools for shared infrastructure
    from pathlib import Path as _Path

    from ...code_tools import (
        _classify_symbol_kind,
        _detect_if_method,
        _setup_query,
        detect_language,
    )

    target = _Path(path).expanduser().resolve()
    if not target.exists():
        return None

    lang_key = detect_language(str(target), language)
    if lang_key is None:
        return None

    # Parse name_path
    name_parts = symbol_name.strip().split("/")
    leaf_name = name_parts[-1]
    parent_filter = name_parts[:-1]

    try:
        source = target.read_bytes()
    except (OSError, IOError) as e:
        logger.debug("Cannot read file %s: %s", target, e)
        return None

    # R32-B2: Namen und Rumpf in der Datei-Kodierung dekodieren. Vorher lief
    # alles ueber ``utf-8/replace`` — in einer latin-1-Datei wurde aus
    # ``def größe`` ein ``gr��e`` und das Symbol war nicht auffindbar.
    source_encoding = detect_encoding(source)
    parse_source, offset_map = _prepare_parse(source)

    from tree_sitter import QueryCursor as _QC

    setup = _setup_query(lang_key)
    if setup is None:
        return None
    parser, lang, query = setup

    tree = parser.parse(parse_source)
    qc = _QC(query)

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
            name_text = (name_node.text or b"").decode("utf-8", errors="replace")
        except (UnicodeDecodeError, IndexError, AttributeError) as e:
            logger.debug('find_node_by_name decode name_text: %s', e)
            continue

        if name_text != leaf_name:
            continue

        # If parent_filter specified, check parent hierarchy
        if parent_filter:
            _cur = def_node.parent
            _depth = 0
            _matched_parents = []
            while _cur and _depth < 10:
                try:
                    pname_node = None
                    for child in _cur.children:
                        if child.type in (
                            "identifier", "type_identifier",
                            "property_identifier",
                        ):
                            pname_node = child
                            break
                    if pname_node:
                        pn = (pname_node.text or b"").decode("utf-8", errors="replace")
                        _matched_parents.insert(0, pn)
                except (UnicodeDecodeError, IndexError) as e:
                    logger.debug('find_node_by_name decode parent_name: %s', e)
                    pass
                _cur = _cur.parent
                _depth += 1

            # Check if parents match the filter
            expected = list(parent_filter)  # e.g., ["Outer", "Inner"]
            # R45-B-10: `_matched_parents` ist von aussen nach innen aufgebaut
            # ([0] = aeusserster, [-1] = naechster Elternknoten). Der Vergleich
            # las `[-1]` gegen das erste erwartete Segment — "Outer/Inner/m"
            # scheiterte an "Outer", und "Outer/Inner/m" traf faelschlich
            # "Inner/Outer/m" (Schreibfehler am falschen Symbol).
            match = True
            for i, exp in enumerate(expected):
                if i < len(_matched_parents):
                    if _matched_parents[i] != exp:
                        match = False
                        break
                else:
                    match = False
                    break
            if not match:
                continue

        # Found it — extract byte boundaries
        start_byte = offset_map(def_node.start_byte) if offset_map else def_node.start_byte
        end_byte = offset_map(def_node.end_byte) if offset_map else def_node.end_byte
        start_line = def_node.start_point[0] + 1
        end_line = def_node.end_point[0] + 1
        # R26-03: name_node mitgeben, sonst entscheidet der Statement-Knoten und
        # 'const a = 1, f = () => 2' liefert fuer jeden Deklarator function.
        kind = _classify_symbol_kind(def_node, name_node)
        kind = _detect_if_method(def_node, kind)
        body = source[start_byte:end_byte].decode(source_encoding, errors="replace")

        return {
            "name": name_text,
            "kind": kind,
            "start_byte": start_byte,
            "end_byte": end_byte,
            "start_line": start_line,
            "end_line": end_line,
            "body": body,
        }

    return None


def _ast_search_references(
    project_root: str,
    symbol_name: str,
    language: Optional[str] = None,
) -> List[dict]:
    """Search for references to a symbol across a project.

    Returns a list of {file, line, context} for each reference found.
    Uses grep -rn with code-file extensions.
    """
    import re
    import subprocess as _sp

    references = []
    root = Path(project_root)
    if not root.is_dir():
        root = root.parent
    if not root.exists():
        return references

    ext_list = [".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".c", ".cpp", ".h"]
    if language:
        # R10-11: language wurde angenommen und nie benutzt — eine JS-Referenz
        # blockierte damit das Loeschen eines Python-Symbols.
        from ...tools.base import _EXT_TO_LANG as _EXT_MAP

        _lang_exts = [ext for ext, lang in _EXT_MAP.items() if lang == language]
        if _lang_exts:
            ext_list = _lang_exts
    include_args = []
    for ext in ext_list:
        include_args.extend(["--include", f"*{ext}"])
    escaped = re.escape(symbol_name)

    try:
        cmd = ["grep", "-rn", "-C", "1"] + include_args + ["-e", escaped, str(root)]
        result = _sp.run(
            cmd, capture_output=True, text=True, timeout=30
        )
        for line in result.stdout.splitlines():
            if not line.strip() or line.startswith("--"):
                continue
            parts = line.split(":", 2)
            if len(parts) >= 2:
                fpath = parts[0]
                try:
                    linenum = int(parts[1])
                except ValueError as e:
                    logger.debug('parse_ref_line int(linenum): %s', e)
                    continue
                context = parts[2] if len(parts) > 2 else ""
                references.append({
                    "file": fpath,
                    "line": linenum,
                    "context": context.strip(),
                })
    except (_sp.TimeoutExpired, OSError) as e:
        logger.debug("Reference search failed for %s: %s", symbol_name, e)

    return references


# ---------------------------------------------------------------------------
# R32: gemeinsame Schreib-Helfer fuer insert/move/safe_delete/replace_body
# ---------------------------------------------------------------------------


def _detect_newline(source: bytes) -> str:
    """Dominantes Zeilenende einer Datei bestimmen (R32-A4).

    CRLF gewinnt, sobald es mindestens halb so viele Vorkommen wie LF hat —
    so bleibt eine CRLF-Datei nach einem Insert eine CRLF-Datei.
    """
    crlf = source.count(b"\r\n")
    lf = source.count(b"\n") - crlf
    return "\r\n" if crlf and crlf >= lf else "\n"


def _expand_symbol_span(source: bytes, start_byte: int) -> tuple:
    """Zieht *start_byte* ueber Dekorator- und Kommentarzeilen zurueck.

    R32-A1/A6/A8: ``_find_symbol_in_ast`` liefert den ``function_definition``-
    Knoten, nicht ``decorated_definition``. Ohne diese Erweiterung blieb bei
    ``insert_before`` der Dekorator ueber der eingeschobenen Funktion stehen
    und bei ``move``/``safe_delete`` als Waise zurueck.

    R41-A6: in einer BOM-Datei zaehlten die drei BOM-Bytes als Einrueckung, wenn
    das Symbol in Zeile 1 beginnt (``indent == 3``).

    Returns:
        ``(start_byte, indent)`` — ``indent`` ist die Spalte der
        Definitionszeile, also die Einrueckung, die ein Einschub braucht.
    """
    line_start = source.rfind(b"\n", 0, start_byte) + 1
    indent = start_byte - line_start
    if line_start == 0 and source.startswith(b"\xef\xbb\xbf"):
        indent = max(0, indent - 3)
    # R43-P2 (A6): ``pos`` begann in einer BOM-Datei bei 0 — der Einschub lag
    # damit VOR dem BOM. ``insert_before`` verweigerte anschliessend mit
    # "invalid non-printable character U+FEFF", ``move``/``safe_delete`` haetten
    # das BOM geloescht. Die Spanne beginnt hinter dem BOM.
    pos = 3 if (line_start == 0 and source.startswith(b"\xef\xbb\xbf")) else line_start
    while pos > 0:
        prev_start = source.rfind(b"\n", 0, pos - 1) + 1
        raw_line = source[prev_start:pos]
        line = raw_line.strip()
        if line.startswith(b"@") or line.startswith(b"#"):
            # Die Coding-Cookie (PEP 263) ist kein Kommentar des Symbols —
            # ein Einschub darueber oder eine Loeschung mit ihr macht die
            # Datei unlesbar. R35-W8: dasselbe gilt fuer die Shebang-Zeile
            # („#!/usr/bin/env python3") — sie ist kein Doc-Kommentar des
            # ersten Symbols, sondern Interpreter-Vertrag.
            if _CODING_COOKIE_RE.match(raw_line) or raw_line.startswith(b"#!"):
                break
            pos = prev_start
            continue
        break
    return pos, indent


def _encode_fragment(text: str, encoding: str) -> bytes:
    """R35-W5: kodiert ein *Fragment* ohne BOM.

    ``utf-8-sig`` haengt bei jedem ``encode``-Aufruf ein BOM an. Ein zweites BOM
    landet damit in der Dateimitte, und ``ast.parse`` bricht ab („invalid
    non-printable character U+FEFF") — ``insert_before``/``insert_after``
    scheiterten deshalb auf jeder UTF-8-BOM-Datei mit „Refused, result would not
    parse", obwohl ``replace_body``/``move``/``safe_delete`` dort funktionierten.
    """
    if encoding.replace("_", "-").lower() == "utf-8-sig":
        return text.encode("utf-8")
    return text.encode(encoding)


def _indent_prefix_at(source: bytes, offset: int) -> str:
    """Einrueckung der Zeile, in der *offset* liegt (R45-B-09).

    Tab-indentierte Dateien bekamen ``pad = " " * indent`` — gemischt mit Tabs
    parste das Ergebnis nicht (3 von 34 Faellen der Insert-Matrix).
    """
    line_start = source.rfind(b"\n", 0, offset) + 1
    prefix = source[line_start:offset]
    try:
        text = prefix.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    if text.strip():
        return ""
    return text


_STRING_QUOTES = ('"""', "'''")


def _string_line_mask(lines: List[str]) -> List[bool]:
    """True fuer Zeilen, die im Inneren eines Triple-Quoted-Strings liegen (R45-B-11).

    ``_indent_block`` reindentete auch String-Inhalt: ein Doc-String mit
    ``TEXT AT COLUMN 0`` landete als ``    TEXT AT COLUMN 0`` in der Datei — der
    eingefuegte Code war nicht der uebergebene, ``compile`` blieb gruen.
    """
    mask: List[bool] = []
    inside: Optional[str] = None
    for line in lines:
        mask.append(inside is not None)
        i = 0
        while i < len(line):
            if inside is not None:
                j = line.find(inside, i)
                if j < 0:
                    break
                inside = None
                i = j + 3
            else:
                hits = [(line.find(q, i), q) for q in _STRING_QUOTES]
                hits = [(j, q) for j, q in hits if j >= 0]
                if not hits:
                    break
                j, q = min(hits)
                inside = q
                i = j + 3
    return mask


def _visual_width(line: str) -> int:
    """Spalten der Vor-Einrueckung, Tab = 8 (R45-B-12)."""
    body = line.lstrip(" \t")
    return len(line[: len(line) - len(body)].expandtabs(8))


def _strip_columns(line: str, columns: int) -> str:
    """Entfernt *columns* Spalten Vor-Einrueckung; Tabs zaehlen als 8 Spalten."""
    i = 0
    col = 0
    while i < len(line) and col < columns and line[i] in " \t":
        col += 1 if line[i] == " " else 8 - (col % 8)
        i += 1
    return line[i:]


def _indent_block(
    code: str, indent: int, newline: str = "\n", pad_override: str = ""
) -> str:
    """Setzt *code* auf *indent* Spalten und vereinheitlicht das Zeilenende.

    R44-02: die gemeinsame Vor-Einrueckung des uebergebenen Codes wird vorher
    entfernt. Vorher wurde stumpf ``pad + line`` gerechnet: ein Aufrufer, der
    den Code so uebergibt, wie er in der Datei stehen muesste (4 Spaces fuer eine
    Methode), bekam 8 — die neue Methode landete im Rumpf der Nachbarmethode,
    ``status: ok`` und ``compile`` fehlerfrei. Code ab Spalte 0 bleibt unveraendert.

    R45-B-11: Zeilen innerhalb von Triple-Quoted-Strings behalten ihre Spalten.
    R45-B-12: Tabs zaehlen als 8 Spalten, und in einer Space-Datei werden
    Rest-Tabs in Spaces uebersetzt (vorher ``4 Spaces + Tab`` = Spalte 12).
    """
    body = code.replace("\r\n", "\n").replace("\r", "\n")
    lines = body.split("\n")
    if indent:
        mask = _string_line_mask(lines)
        existing = min(
            (
                _visual_width(line)
                for idx, line in enumerate(lines)
                if line.strip() and not mask[idx]
            ),
            default=0,
        )
        if existing:
            lines = [
                line
                if not line.strip() or mask[idx]
                else _strip_columns(line, existing)
                for idx, line in enumerate(lines)
            ]
        # R45-B-09: die Einrueckung des Ankers ist die Wahrheit, wenn sie genau
        # `indent` Zeichen lang ist — sonst bleibt es bei Leerzeichen.
        pad = (
            pad_override
            if pad_override and len(pad_override) == indent
            else " " * indent
        )
        if pad and "\t" not in pad:
            # R45-B-12: Rest-Tabs relativ zur neuen Basis in Spaces uebersetzen.
            tab_to_spaces = lambda m: m.group().expandtabs(4)  # noqa: E731
            lines = [
                line
                if not line.strip() or mask[idx]
                else pad + re.sub(r"^[ \t]+", tab_to_spaces, line)
                for idx, line in enumerate(lines)
            ]
        else:
            lines = [
                line if not line.strip() or mask[idx] else pad + line
                for idx, line in enumerate(lines)
            ]
    return newline.join(lines)


def _splice_out(source: bytes, start: int, end: int, newline: str = "\n") -> bytes:
    """Entfernt ``[start, end)`` und zieht die Naht zusammen (R32-A13/A16).

    Vorher blieben bis zu sieben Leerzeilen oder eine Waise-Kommentarzeile
    stehen. Jetzt bleibt hoechstens eine Leerzeile zwischen den Nachbarn.
    """
    before = source[:start].rstrip(b"\r\n")
    after = source[end:].lstrip(b"\r\n")
    nl = newline.encode()
    if not before:
        return after
    if not after:
        return before + nl
    return before + nl * 2 + after


def _write_bytes(target: Path, data: bytes, encoding: str):
    """Schreibt *data* atomar in der Datei-Kodierung; Fehlertext oder ``None``."""
    from ..._offsets import write_source

    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as exc:  # pragma: no cover — defensiv
        return f"Cannot decode result as {encoding}: {exc}"
    try:
        write_source(str(target), text, encoding)
    except (OSError, UnicodeEncodeError, ValueError) as exc:
        return f"Cannot write file: {exc}"
    return None


def _edit_encoding_problem(target: Path) -> Optional[str]:
    """R35-W4: byteweise Edits auf BOM-Codecs verweigern.

    ``write_source`` kann UTF-16/UTF-32 korrekt schreiben (der ganze Text wird
    einmal kodiert). Korrupt wird es erst beim byteweisen Schneiden: die
    Offset-Map in :func:`_prepare_parse` rechnet ``len(char.encode(encoding))``
    und BOM-Codecs liefern pro Aufruf ein BOM, also zeigt jeder Offset daneben.
    Der Guard gehoert deshalb hierher — nicht in den Schreibpfad, sonst
    verliert ``format`` eine Kodierung, die es korrekt bedienen kann.
    """
    from ..._offsets import check_edit_encoding, detect_encoding

    try:
        head = target.read_bytes()[:8]
    except OSError:
        return None
    return check_edit_encoding(detect_encoding(head))



def _parse_check(
    original: bytes, new: bytes, path: str, language: Optional[str]
) -> Optional[str]:
    """R32-A15: verweigert das Schreiben, wenn *new* nicht mehr parst.

    Nur wenn das Original parsbar war — eine schon kaputte Datei soll nicht
    jede Reparatur blockieren. Fehlt der Parser, wird bewusst nicht blockiert.
    """
    from .replace_body import _syntax_error  # lazy: replace_body importiert base

    if _syntax_error(original, path, language) is not None:
        return None
    err = _syntax_error(new, path, language)
    return f"Refused, result would not parse ({err})" if err else None


# ---------------------------------------------------------------------------
# code_replace_body — Replace symbol body via AST
# ---------------------------------------------------------------------------
