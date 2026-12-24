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

    R54-01: tree-sitter trennt Zeilen nur an ``\\n``. Eine CR-only-Datei
    (klassisches Mac, ``\\r``) parste deshalb als EINE Zeile — Symbole endeten
    am Dateiende und ``replace_body`` loeschte den Rest der Datei still. Wie bei
    der Kodierung wird der Zeilenenden-Stil fuer den Parse normalisiert und
    jeder Offset ueber eine Tabelle zurueckgerechnet.
    """
    encoding = detect_encoding(source)
    if encoding == "utf-8" and b"\r" not in source:
        return source, None
    if encoding == "utf-8-sig":
        bom = 3 if source.startswith(codecs.BOM_UTF8) else 0
    else:
        bom = 0
    if encoding == "utf-8-sig":
        text = source[bom:].decode("utf-8")
    elif encoding == "utf-8":
        text = source.decode("utf-8")
    else:
        text = source.decode(encoding)

    # Zeilenenden normalisieren (\r\n und \r -> \n) und Zeichengrenzen merken.
    if "\r" in text:
        nchars: List[str] = []
        bounds: List[int] = [0]
        i = 0
        length = len(text)
        while i < length:
            char = text[i]
            if char == "\r":
                i += 2 if (i + 1 < length and text[i + 1] == "\n") else 1
                nchars.append("\n")
            else:
                nchars.append(char)
                i += 1
            bounds.append(i)
        ntext = "".join(nchars)
    else:
        ntext = text
        bounds = list(range(len(text) + 1))

    parse_bytes = ntext.encode("utf-8")
    # Original-Byte-Offset je Zeichengrenze des Originaltexts. "utf-8-sig"
    # haengt bei JEDEM encode ein BOM an — fuer die Offsetrechnung zaehlt der
    # reine Codec, das BOM steckt schon in ``bom``.
    byte_codec = "utf-8" if encoding == "utf-8-sig" else encoding
    orig_prefix = [0]
    o = 0
    for char in text:
        o += len(char.encode(byte_codec))
        orig_prefix.append(o)
    # UTF-8-Byte-Offset je Zeichengrenze des Parse-Texts.
    u_prefix = [0]
    u = 0
    for char in ntext:
        u += len(char.encode("utf-8"))
        u_prefix.append(u)
    orig_bytes = [orig_prefix[j] + bom for j in bounds]

    def _map(pos: int, _starts=u_prefix, _originals=orig_bytes) -> int:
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
        # R54-02: mehrzeilige Dekoratoren (Triple-String, Backslash-Fortsetzung)
        # kann die rueckwaertslaufende Klammerbilanz in _expand_symbol_span nicht
        # sicher erkennen. tree-sitter kennt den decorated_definition-Knoten —
        # sein Startbyte ist der Anker fuer die Symbolspanne.
        decorator_start = None
        _parent = getattr(def_node, "parent", None)
        if _parent is not None and _parent.type == "decorated_definition":
            decorator_start = (
                offset_map(_parent.start_byte) if offset_map else _parent.start_byte
            )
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
            "decorator_start_byte": decorator_start,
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

    ext_list = [".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".rt", ".java", ".c", ".cpp", ".h"]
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
    """Dominantes Zeilenende einer Datei bestimmen (R32-A4, R54-01).

    CRLF gewinnt, sobald es mindestens halb so viele Vorkommen wie LF hat —
    so bleibt eine CRLF-Datei nach einem Insert eine CRLF-Datei. CR-only
    (klassisches Mac) gewinnt, wenn es beide anderen Stile strikt dominiert.
    """
    crlf = source.count(b"\r\n")
    lf = source.count(b"\n") - crlf
    cr = source.count(b"\r") - crlf
    if cr and cr > lf and cr >= crlf:
        return "\r"
    return "\r\n" if crlf and crlf >= lf else "\n"


def _line_start_of(source: bytes, pos: int) -> int:
    """Byte-Index des Zeilenanfangs, in dem *pos* liegt (R54-01).

    Erkennt ``\\n``, ``\\r\\n`` und CR-only (``\\r``).
    """
    lf = source.rfind(b"\n", 0, pos)
    cr = source.rfind(b"\r", 0, pos)
    cut = lf if lf > cr else cr
    return cut + 1 if cut != -1 else 0


def _line_end_of(source: bytes, start: int) -> int:
    """Byte-Index des ersten Zeilenumbruchs ab *start* (``len(source)`` falls keiner)."""
    end = len(source)
    for needle in (b"\r", b"\n"):
        k = source.find(needle, start)
        if k != -1 and k < end:
            end = k
    return end


def _prev_line_start(source: bytes, line_start: int) -> int:
    """Start der Zeile direkt vor *line_start* (0, wenn es keine gibt)."""
    if line_start <= 0:
        return 0
    pos = line_start
    if source[pos - 1:pos] == b"\n" and pos >= 2 and source[pos - 2:pos - 1] == b"\r":
        pos -= 2
    elif source[pos - 1:pos] in (b"\n", b"\r"):
        pos -= 1
    if pos <= 0:
        return 0
    lf = source.rfind(b"\n", 0, pos)
    cr = source.rfind(b"\r", 0, pos)
    cut = lf if lf > cr else cr
    return cut + 1 if cut != -1 else 0


_OPEN_BRACKETS = frozenset(b"([{")
_CLOSE_BRACKETS = frozenset(b")]}")


def _code_only_text(line: str, language: str) -> str:
    """Entfernt Kommentar- und Literalinhalt einer Zeile (R53-01).

    ``_bracket_counts`` zaehlte vorher jedes Byte aus ``([{`` / ``)]}`` — auch
    in Strings und Kommentaren. ``@dec(")")`` oder ``@dec()  # )`` hatte damit
    eine negative Bilanz, der Dekorator fiel aus der Symbolspanne und landete
    beim Einschub an der neuen Funktion.
    """
    line_comments, block_comment, literals = _literal_spec_for(language)
    out: List[str] = []
    i = 0
    n = len(line)
    while i < n:
        cands = []
        for lc in line_comments:
            k = line.find(lc, i)
            if k >= 0:
                cands.append((k, 0, "comment", lc))
        if block_comment:
            k = line.find(block_comment[0], i)
            if k >= 0:
                cands.append((k, 1, "block", block_comment))
        for od, cd, _ml, esc in literals:
            k = line.find(od, i)
            if k >= 0:
                cands.append((k, 2, "literal", (od, cd, esc)))
        if not cands:
            out.append(line[i:])
            break
        pos, _prio, kind, data = min(cands, key=lambda c: (c[0], c[1]))
        out.append(line[i:pos])
        if kind == "comment":
            break
        if kind == "block":
            j = line.find(data[1], pos + len(data[0]))
            if j < 0:
                break
            i = j + len(data[1])
            continue
        od, cd, esc = data
        j = pos + len(od)
        closed = False
        while j < n:
            if esc and line[j] == "\\":
                j += 2
                continue
            if line.startswith(cd, j):
                j += len(cd)
                closed = True
                break
            j += 1
        if not closed:
            break  # Literal reicht in die naechste Zeile — Rest ist Inhalt
        out.append(" ")
        i = j
    return "".join(out)


def _bracket_counts(line: bytes, language: str = "") -> tuple:
    """Klammer-Bilanz einer Zeile fuer die Dekorator-Spanne (R52-03).

    R53-01: Klammern in String-Literalen und Kommentaren zaehlen nicht.
    """
    if language:
        text = line.decode("utf-8", errors="replace") if isinstance(line, bytes) else str(line)
        code = _code_only_text(text, language)
        return (
            sum(1 for ch in code if ch in "([{"),
            sum(1 for ch in code if ch in ")]}"),
        )
    return (
        sum(1 for b in line if b in _OPEN_BRACKETS),
        sum(1 for b in line if b in _CLOSE_BRACKETS),
    )


def _expand_symbol_span(
    source: bytes, start_byte: int, language: str = "",
    known_start: Optional[int] = None,
) -> tuple:
    """Zieht *start_byte* ueber Dekorator- und Kommentarzeilen zurueck.

    R32-A1/A6/A8: ``_find_symbol_in_ast`` liefert den ``function_definition``-
    Knoten, nicht ``decorated_definition``. Ohne diese Erweiterung blieb bei
    ``insert_before`` der Dekorator ueber der eingeschobenen Funktion stehen
    und bei ``move``/``safe_delete`` als Waise zurueck.

    R41-A6: in einer BOM-Datei zaehlten die drei BOM-Bytes als Einrueckung, wenn
    das Symbol in Zeile 1 beginnt (``indent == 3``).

    R52-03/04: mehrzeilige Dekoratoren (``@dec(\\n    "x",\\n)``) und ein
    Dekorator/Kommentar auf Zeile 1 einer BOM-Datei gehoeren zur Spanne. Die
    rueckwaertslaufende Zeilenpruefung verfolgt dafuer eine Klammer-Bilanz und
    verwirft die Probe, wenn sie nicht auf einer ``@``-Zeile landet.

    R54-02: kennt der Aufrufer den AST-Start des ``decorated_definition``
    (*known_start*), ist dieser massgeblich — die Klammerbilanz scheitert an
    mehrzeiligen Triple-String- oder Backslash-Dekoratoren.

    R54-01: Zeilengrenzen werden ueber ``_line_start_of``/``_prev_line_start``
    bestimmt, damit auch CR-only-Dateien (``\\r``) getroffen werden.

    Returns:
        ``(start_byte, indent)`` — ``indent`` ist die Spalte der
        Definitionszeile, also die Einrueckung, die ein Einschub braucht.
    """
    line_start = _line_start_of(source, start_byte)
    has_bom = line_start == 0 and source.startswith(codecs.BOM_UTF8)
    indent = start_byte - line_start
    if has_bom:
        indent = max(0, indent - 3)
    # R43-P2 (A6): ``pos`` begann in einer BOM-Datei bei 0 — der Einschub lag
    # damit VOR dem BOM. ``insert_before`` verweigerte anschliessend mit
    # "invalid non-printable character U+FEFF", ``move``/``safe_delete`` haetten
    # das BOM geloescht. Die Spanne beginnt hinter dem BOM.
    pos = 3 if has_bom else line_start
    good_pos = pos
    if known_start is not None and 0 <= known_start < good_pos:
        good_pos = known_start
        pos = known_start
    need = 0  # Klammern, die aus tieferen Zeilen noch einen Oeffner suchen
    while pos > 0:
        prev_start = _prev_line_start(source, pos)
        raw_line = source[prev_start:pos]
        line = raw_line
        at_bom = prev_start == 0 and raw_line.startswith(codecs.BOM_UTF8)
        if at_bom:
            line = raw_line[3:]
        stripped = line.strip()
        next_pos = 3 if at_bom else prev_start
        is_decorator = stripped.startswith(b"@")
        is_comment = stripped.startswith(b"#")
        if is_comment:
            # Die Coding-Cookie (PEP 263) ist kein Kommentar des Symbols —
            # ein Einschub darueber oder eine Loeschung mit ihr macht die
            # Datei unlesbar. R35-W8: dasselbe gilt fuer die Shebang-Zeile
            # („#!/usr/bin/env python3") — sie ist kein Doc-Kommentar des
            # ersten Symbols, sondern Interpreter-Vertrag.
            if need == 0 and (_CODING_COOKIE_RE.match(line) or stripped.startswith(b"#!")):
                break
            pos = next_pos
            if need == 0:
                good_pos = pos
            continue
        opens, closes = _bracket_counts(stripped, language)
        if is_decorator:
            new_need = need - opens + closes
            if new_need <= 0:
                need = 0
                good_pos = next_pos
            else:
                need = new_need
            pos = next_pos
            continue
        if need > 0:
            new_need = need - opens + closes
            if new_need <= 0:
                # Gruppe ist ausgeglichen, aber die Oeffner-Zeile war kein
                # Dekorator -> die Probe war eine fremde Klammergruppe.
                break
            need = new_need
            pos = prev_start
            continue
        if closes > opens:
            # Koennte eine Fortsetzungszeile eines mehrzeiligen Dekorators
            # sein — vorlaeufig mitgehen, good_pos bleibt stehen.
            need = closes - opens
            pos = prev_start
            continue
        break
    return good_pos, indent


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
    line_start = _line_start_of(source, offset)
    prefix = source[line_start:offset]
    try:
        text = prefix.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    if text.strip():
        return ""
    return text


_STRING_QUOTES = ('"""', "'''")

# Sprachspezifische Kommentar- und Literalregeln fuer _string_line_mask
# (R52-01/R52-02). Tupel: (open, close, multiline, backslash_escapes).
_JS_LITERALS = (
    ('"', '"', False, True),
    ("'", "'", False, True),
    ("`", "`", True, True),
)
_LANG_LEX: dict = {
    "default": (("#",), None, (
        ('"""', '"""', True, True),
        ("'''", "'''", True, True),
        ('"', '"', False, True),
        ("'", "'", False, True),
        ("`", "`", True, False),
    )),
    "python": (("#",), None, (
        ('"""', '"""', True, True),
        ("'''", "'''", True, True),
        ('"', '"', False, True),
        ("'", "'", False, True),
    )),
    "javascript": (("//",), ("/*", "*/"), _JS_LITERALS),
    "typescript": (("//",), ("/*", "*/"), _JS_LITERALS),
    "go": (("//",), ("/*", "*/"), (
        ('"', '"', False, True),
        ("'", "'", False, True),
        ("`", "`", True, False),
    )),
    "rust": (("//",), ("/*", "*/"), (
        ('"', '"', True, True),
        ("'", "'", False, True),
    )),
    "rattle": (("//",), ("/*", "*/"), (
        ('"', '"', True, True),
        ("'", "'", False, True),
    )),
    "java": (("//",), ("/*", "*/"), (
        ('"""', '"""', True, True),
        ('"', '"', False, True),
        ("'", "'", False, True),
    )),
}
_LANG_ALIASES = {
    "py": "python", "python3": "python",
    "js": "javascript", "jsx": "javascript",
    "ts": "typescript", "tsx": "typescript",
}


def _literal_spec_for(language: str) -> tuple:
    lang = (language or "").strip().lower()
    lang = _LANG_ALIASES.get(lang, lang)
    return _LANG_LEX.get(lang, _LANG_LEX["default"])


def _python_string_line_mask(lines: List[str]) -> List[bool]:
    """Python-Maske ueber ``tokenize`` — Kommentare, Escapes und f-Strings
    werden dabei korrekt behandelt (R52-01)."""
    import io
    import textwrap
    import tokenize

    mask = [False] * len(lines)
    src = textwrap.dedent("\n".join(lines))
    fstring_depth = 0
    fstring_start = None
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            name = tokenize.tok_name.get(tok.type, "")
            if name == "STRING":
                for idx in range(tok.start[0], tok.end[0]):
                    if 0 <= idx < len(mask):
                        mask[idx] = True
            elif name == "FSTRING_START":
                if fstring_depth == 0:
                    fstring_start = tok.start[0]
                fstring_depth += 1
            elif name == "FSTRING_END":
                fstring_depth = max(0, fstring_depth - 1)
                if fstring_depth == 0 and fstring_start is not None:
                    for idx in range(fstring_start, tok.end[0]):
                        if 0 <= idx < len(mask):
                            mask[idx] = True
                    fstring_start = None
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # Unvollstaendiges Fragment: lexikalischer Fallback (Kommentare und
        # Escapes bleiben auch dort beruecksichtigt).
        return _lexical_string_line_mask(lines, _LANG_LEX["python"])
    return mask


def _lexical_string_line_mask(lines: List[str], spec: tuple) -> List[bool]:
    """Zustandsscanner fuer mehrzeilige Literale (R52-01/R52-02).

    ``spec`` ist ``(line_comments, block_comment, literals)`` aus
    :data:`_LANG_LEX`. Zeilen im Inneren eines mehrzeiligen Literals (inkl.
    Schlusszeile) werden ``True``. Einzeilige Literale und Kommentare togglen
    keinen Mehrzeilen-Zustand.
    """
    line_comments, block_comment, literals = spec
    mask = [False] * len(lines)
    open_lit = None  # (close_delim, multiline, escapes)
    in_block = False
    # R53-03: JS/TS-Template-Literale duerfen in ``${...}`` weitere Literale
    # und Templates enthalten. ``tmpl`` ist der Stapel offener
    # Template-Ausdruecke mit ihrer Klammer-Tiefe; solange er nicht leer ist,
    # wird Code statt Template-Inhalt gelesen. Vorher schloss ein Backtick
    # INNERHALB von ``${}`` fuer den Scanner das aeussere Template, und
    # ``_indent_block`` veraenderte den Literalinhalt still.
    tmpl: List[int] = []
    tmpl_lit = next((lit for lit in literals if lit[0] == "`"), None)
    for idx, line in enumerate(lines):
        if (open_lit is not None and open_lit[1]) or tmpl:
            mask[idx] = True
        i = 0
        n = len(line)
        while i < n:
            if in_block:
                j = line.find(block_comment[1], i)
                if j < 0:
                    break
                in_block = False
                i = j + len(block_comment[1])
                continue
            if open_lit is not None:
                close, multiline, escapes = open_lit
                is_template = tmpl_lit is not None and close == tmpl_lit[1]
                j = i
                closed = False
                while j < n:
                    ch = line[j]
                    if escapes and ch == "\\":
                        j += 2
                        continue
                    if is_template and line.startswith("${", j):
                        # Ausdruck im Template: ab hier wieder Code
                        tmpl.append(0)
                        open_lit = None
                        j += 2
                        closed = True
                        break
                    if line.startswith(close, j):
                        j += len(close)
                        closed = True
                        break
                    j += 1
                if closed:
                    open_lit = None
                    i = j
                    continue
                if not multiline:
                    open_lit = None
                break
            cands = []
            if tmpl and tmpl_lit is not None:
                for brace in ("{", "}"):
                    k = line.find(brace, i)
                    if k >= 0:
                        cands.append((k, -1, "brace", brace))
            for lc in line_comments:
                k = line.find(lc, i)
                if k >= 0:
                    cands.append((k, -len(lc), "comment", lc))
            if block_comment:
                k = line.find(block_comment[0], i)
                if k >= 0:
                    cands.append((k, -len(block_comment[0]), "block", block_comment))
            for od, cd, ml, esc in literals:
                k = line.find(od, i)
                if k >= 0:
                    cands.append((k, -len(od), "literal", (od, cd, ml, esc)))
            if not cands:
                break
            cands.sort(key=lambda c: (c[0], c[1]))
            pos, _prio, kind, data = cands[0]
            if kind == "brace":
                if data == "{":
                    tmpl[-1] += 1
                elif tmpl[-1] > 0:
                    tmpl[-1] -= 1
                else:
                    tmpl.pop()
                    open_lit = (tmpl_lit[1], tmpl_lit[2], tmpl_lit[3])
                i = pos + 1
                continue
            if kind == "comment":
                break
            if kind == "block":
                in_block = True
                i = pos + len(data[0])
                continue
            od, cd, ml, esc = data
            open_lit = (cd, ml, esc)
            i = pos + len(od)
    return mask


def _string_line_mask(lines: List[str], language: str = "") -> List[bool]:
    """True fuer Zeilen, die im Inneren eines mehrzeiligen Literals liegen.

    ``_indent_block`` reindentete auch String-Inhalt: ein Doc-String mit
    ``TEXT AT COLUMN 0`` landete als ``    TEXT AT COLUMN 0`` in der Datei — der
    eingefuegte Code war nicht der uebergebene, ``compile`` blieb gruen.

    R52-01/R52-02: sprachbewusst. Fuer Python entscheidet ``tokenize`` (damit
    sind Kommentare mit ``\"\"\"``, Escapes, Prefixe und f-Strings korrekt);
    fuer JS/TS/Go/Rust/Java laeuft ein Zustandsscanner mit den Kommentar- und
    Literalregeln der Sprache.
    """
    if not lines:
        return []
    lang = (language or "").strip().lower()
    lang = _LANG_ALIASES.get(lang, lang)
    if lang == "python":
        return _python_string_line_mask(lines)
    return _lexical_string_line_mask(lines, _literal_spec_for(lang))


def _visual_width(line: str) -> int:
    """Spalten der Vor-Einrueckung, Tab = 8 (R45-B-12)."""
    body = line.lstrip(" \t")
    return len(line[: len(line) - len(body)].expandtabs(8))


def _strip_columns(line: str, columns: int) -> str:
    """Entfernt *columns* Spalten Vor-Einrueckung; Tabs zaehlen als 8 Spalten.

    R52-15: endet der Schnitt mitten in einem Tab, bleiben die Restspalten als
    Leerzeichen stehen (sonst verlor die Zeile bis zu 7 Spalten).
    """
    i = 0
    col = 0
    while i < len(line) and col < columns and line[i] in " \t":
        ch = line[i]
        width = 1 if ch == " " else 8 - (col % 8)
        if ch == "\t" and col + width > columns:
            return " " * (col + width - columns) + line[i + 1:]
        col += width
        i += 1
    return line[i:]


def _indent_block(
    code: str, indent: int, newline: str = "\n", pad_override: str = "",
    language: str = "",
) -> str:
    """Setzt *code* auf *indent* Spalten und vereinheitlicht das Zeilenende.

    R44-02: die gemeinsame Vor-Einrueckung des uebergebenen Codes wird vorher
    entfernt. Vorher wurde stumpf ``pad + line`` gerechnet: ein Aufrufer, der
    den Code so uebergibt, wie er in der Datei stehen muesste (4 Spaces fuer eine
    Methode), bekam 8 — die neue Methode landete im Rumpf der Nachbarmethode,
    ``status: ok`` und ``compile`` fehlerfrei. Code ab Spalte 0 bleibt unveraendert.

    R45-B-11: Zeilen innerhalb mehrzeiliger Literale behalten ihre Spalten.
    R45-B-12: Tabs zaehlen als 8 Spalten, und in einer Space-Datei werden
    Rest-Tabs in Spaces uebersetzt (vorher ``4 Spaces + Tab`` = Spalte 12).
    R52-01/02/16: Literal-Erkennung ist sprachbewusst (``language``), und die
    Tab-Umrechnung rechnet wie ``_visual_width`` mit Tab = 8.
    """
    body = code.replace("\r\n", "\n").replace("\r", "\n")
    lines = body.split("\n")
    if indent:
        mask = _string_line_mask(lines, language)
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
            # R45-B-12/R52-16: Rest-Tabs relativ zur neuen Basis in Spaces
            # uebersetzen — mit demselben Tab=8 wie _visual_width.
            tab_to_spaces = lambda m: m.group().expandtabs(8)  # noqa: E731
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
