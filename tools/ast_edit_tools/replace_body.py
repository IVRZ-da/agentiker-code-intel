"""ast-edit/ — AST-based code editing tools."""

import logging
from pathlib import Path
from typing import Optional

from ..._fmt import fmt_err, fmt_ok
from ..._offsets import write_source
from ..._write_guard import guard_write, reject_symlink_target
from ._backup import (
    create_backup,
    drop_backup,
    restore_from_backup,
)
from .base import (
    _detect_newline,
    _edit_encoding_problem,
    _find_symbol_in_ast,
    _line_end_of,
    _line_start_of,
    _strip_columns,
    _visual_width,
)

logger = logging.getLogger("agentiker_code_intel")


def _body_starts_with_decorator(body: str) -> bool:
    """R54-06: erste Code-Zeile (Kommentare/Leerzeilen uebersprungen) beginnt mit '@'."""
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", "/*", "*")):
            continue
        return stripped.startswith("@")
    return False


def _first_error_node(node):
    """Erster ERROR-/MISSING-Knoten unter ``node`` (oder ``None``)."""
    if node.type == "ERROR" or node.is_missing:
        return node
    for child in node.children:
        if child.has_error or child.is_missing:
            found = _first_error_node(child)
            if found is not None:
                return found
    return None


def _detect_source_encoding(data: bytes) -> str:
    """R31-03/R41-A5: Kodierung einer Quelldatei fuer das Rueckschreiben bestimmen.

    Fragt ``_offsets.detect_encoding`` (BOM + PEP-263-Cookie). Vorher galt eine
    ASCII-only Datei mit ``# -*- coding: latin-1 -*-`` als UTF-8; der Rumpf wurde
    dann als UTF-8 eingeschrieben und Python las ihn laut Cookie als latin-1
    (Mojibake). BOM-Codecs bleiben aussen vor: das BOM steht bereits im Prefix
    von ``source_bytes``, ein ``utf-8-sig``-Encode wuerde ein zweites einsetzen.
    """
    from ..._offsets import detect_encoding

    enc = detect_encoding(data)
    return {"utf-8-sig": "utf-8"}.get(enc, enc)


def _shift_body(text: str, prefix: str) -> str:
    """Hebt die Folgezeilen eines Blocks um ``prefix`` an (R41-A7).

    ``new_body`` wird ab dem Symbol-Byte eingesetzt; die Einrückung der
    *ersten* Zeile steckt schon im Prefix der Datei, die Folgezeilen nicht. Ein
    flacher Methodenrumpf (``return`` auf Spalte 4) endet damit auf Spalte 4
    statt 8 — "expected an indented block". Angehoben wird erst, wenn der erste
    Versuch nicht parst, damit ein bereits korrekt eingerückter Block bleibt.
    """
    from ..._offsets import detect_newline_text, normalise_newlines

    # R55-11: CR-only-Dateien bringen ``\r`` mit; ``split("\n")`` lieferte
    # eine einzige Zeile, die R41-A7-Rettung scheiterte sichtbar. Auf LF
    # normalisieren, mit dem Dateiende wieder zusammensetzen.
    newline = detect_newline_text(text)
    original = text
    if newline != "\n":
        text = normalise_newlines(text)
    lines = text.split("\n")
    if len(lines) < 2:
        return original
    # R42-P2: Zeilen INNERHALB eines mehrzeiligen Literals gehoeren zum
    # Literalwert. ``prefix + line`` schob dort vier Leerzeichen hinein: die
    # Datei parste weiter, der String-Inhalt war aber veraendert (status ok).
    protected = _literal_continuation_lines(text)
    out = [lines[0]]
    for idx, line in enumerate(lines[1:], start=2):
        if idx in protected:
            out.append(line)
        else:
            out.append(prefix + line if line.strip() else "")
    return newline.join(out)


def _literal_continuation_lines(text: str) -> set:
    """Zeilennummern (1-basiert), die als Fortsetzung IN einem Literal liegen.

    Die Oeffnungszeile bleibt aussen vor: sie ist Code und darf verschoben
    werden. Alles ab der zweiten Zeile eines mehrzeiligen Strings ist Inhalt und
    muss unveraendert bleiben — inklusive f-Strings.
    """
    import io
    import tokenize

    protected: set = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            name = tokenize.tok_name.get(tok.type, "")
            if name != "STRING" and not name.startswith("FSTRING"):
                continue
            if tok.end[0] > tok.start[0]:
                protected.update(range(tok.start[0] + 1, tok.end[0] + 1))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # Unlesbarer Zwischenstand: dann lieber gar nicht schuetzen, der
        # Parse-Check am Ende entscheidet ohnehin.
        return set()
    return protected


def _normalize_preindented(new_body: str, sym_indent: str) -> str:
    """R52-05: voreingerueckten ``new_body`` auf die Symbolspalte bringen.

    ``new_body`` wird ab dem Symbol-Byte eingesetzt — die Einrueckung der
    ersten Zeile steckt schon im Prefix der Datei. Bringt der Aufrufer den
    Block bereits fuer die Datei eingerueckt mit, verdoppelte sich die
    Einrueckung und die Methode landete still im Rumpf des Vorgaengers. Hier
    wird die gemeinsame Vor-Einrueckung entfernt und nur die Folgezeilen an
    die Symbol-Einrueckung angepasst.

    Liegt die erste Zeile auf Spalte 0 (der bisherige, korrekte Aufruf), bleibt
    der Text unveraendert.
    """
    if not sym_indent or not new_body.strip():
        return new_body
    from ..._offsets import detect_newline_text, normalise_newlines

    # R55-11: dieselbe CR-only-Falle wie in _shift_body — auf LF normalisieren,
    # mit dem Dateiende wieder zusammensetzen. Frueh-Ausgaenge geben das
    # ORIGINAL zurueck (sonst schlich sich LF in eine CR-only-Datei).
    original = new_body
    newline = detect_newline_text(new_body)
    if newline != "\n":
        new_body = normalise_newlines(new_body)
    lines = new_body.split("\n")
    protected = _literal_continuation_lines(new_body)
    widths = [
        _visual_width(line)
        for idx, line in enumerate(lines, start=1)
        if line.strip() and idx not in protected
    ]
    if not widths:
        return original
    common = min(widths)
    if common <= 0:
        return original
    out = []
    anchor_done = False
    for idx, line in enumerate(lines, start=1):
        if not line.strip() or idx in protected:
            out.append(line)
            continue
        stripped = _strip_columns(line, common)
        if not anchor_done:
            # Einrueckung der Definitionszeile steckt im Quelltext-Prefix.
            anchor_done = True
            out.append(stripped)
        else:
            out.append(sym_indent + stripped)
    return newline.join(out)


def _syntax_error(content: bytes, path: str, language: Optional[str]) -> Optional[str]:
    """Kompatibilitaets-Shim auf :func:`code_intel._write_gate.syntax_problem`.

    R43-P2-11: die Pruefung lag nur hier, waehrend ``code_refactor``,
    ``code_migration`` und ``code_batch_refactor`` ungeprueft schrieben. Sie
    sitzt jetzt in ``_write_gate`` und wird von allen Schreibpfaden benutzt;
    der Name bleibt, weil Tests und Aufrufer ihn importieren.
    """
    from ..._write_gate import syntax_problem

    return syntax_problem(content, path, language)



def code_replace_body_tool(
    path: str,
    symbol: str,
    new_body: str,
    language: Optional[str] = None,
    dry_run: bool = True,
    include_decorators: bool = True,
) -> str:
    """Replace the full definition of a symbol using AST-accurate boundaries.

    Args:
        path: Absolute file path.
        symbol: Symbol name or name_path (e.g. 'MyClass/my_method').
        new_body: Replacement source code.
        language: Language override.
        dry_run: When True, return diff without writing.
        include_decorators: True (default) replaces existing decorators when
            new_body starts with a decorator line; without '@' in new_body the
            existing decorators stay. False keeps existing decorators and
            rejects a new_body that starts with '@' (no duplicate decoration).

    Returns:
        JSON result with success/error message and optional diff.

    """
    from ...code_tools import (
        _get_parser,
        _invalidate_cache,
        detect_language,
    )

    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err("Tree-sitter not available. Cannot perform AST editing.")

    target = Path(path).expanduser().resolve()
    _symlink_denied = reject_symlink_target(path)
    if _symlink_denied:
        return fmt_err(_symlink_denied)
    _denied = guard_write(target)
    if _denied:
        return fmt_err(_denied)
    if not target.exists():
        return fmt_err(f"File not found: {path}")

    if not target.is_file():
        return fmt_err(f"Not a file: {path}")

    _enc_problem = _edit_encoding_problem(target)
    if _enc_problem:
        return fmt_err(_enc_problem)

    symbol_info = _find_symbol_in_ast(str(target), symbol, language)
    if symbol_info is None:
        return fmt_err(f"Symbol '{symbol}' not found in {path}")

    # R42-P1-02: ein leerer new_body loeschte die Definition komplett und meldete
    # status ok (der Rest der Datei parst weiter, deshalb griff kein Gate). Die
    # Absage steht vor dem ersten Schreiben — dieselbe Klasse wie R41-A10.
    if not new_body or not new_body.strip():
        return fmt_err(
            "new_body is empty — an empty replacement deletes the whole definition. "
            "Pass the complete definition (def/decorator line included), or use "
            "code_safe_delete for a deletion. Nothing was written."
        )

    try:
        source_bytes = target.read_bytes()
    except (OSError, IOError) as e:
        return fmt_err(f"Cannot read file: {e}")

    start_byte = symbol_info["start_byte"]
    end_byte = symbol_info["end_byte"]
    # R10-C9: new_body wurde roh als UTF-8 angehaengt — in einer CRLF-Datei
    # ergab das gemischte Zeilenenden (2 LF-only zwischen CRLF-Zeilen).
    # Die Zeilenenden der Datei gewinnen; fehlt am Ende ein Umbruch, bleibt es so.
    _newline = _detect_newline(source_bytes)
    if _newline != "\n":
        new_body = (
            new_body.replace("\r\n", "\n").replace("\r", "\n").replace("\n", _newline)
        )
    _encoding = _detect_source_encoding(source_bytes)
    # R41-A7: Einrueckung der Symbolzeile fuer den zweiten Versuch merken.
    # R54-01: Zeilengrenzen ueber die gemeinsamen Helfer — CR-only-Dateien
    # kennen kein ``\n``.
    _line_start = _line_start_of(source_bytes, start_byte)
    _line_end = _line_end_of(source_bytes, _line_start)
    _line = source_bytes[_line_start:_line_end]
    _sym_indent = _line[: len(_line) - len(_line.lstrip())].decode("utf-8", errors="replace")
    # R52-05: ein bereits fuer die Datei eingerueckter Block verdoppelte die
    # Einrueckung an der Einfuegestelle (die erste Zeile bekommt ihr Prefix
    # aus der Datei). Nur Definitionsbloecke normalisieren — ein nackter Rumpf
    # laeuft weiter durch die Parse-Absage.
    if _sym_indent and new_body.lstrip().startswith(("@", "def ", "async def ", "class ")):
        new_body = _normalize_preindented(new_body, _sym_indent)
    try:
        new_body_bytes = new_body.encode(_encoding)
    except (UnicodeEncodeError, LookupError):
        return fmt_err(
            f"new_body cannot be encoded as {_encoding} (the file's encoding). "
            "Nothing was written."
        )

    # R43-P2 (A5): ``include_decorators`` war wirkungslos. Der frueherer Zweig
    # lief nur bei ``False`` und suchte einen ``decorated_definition``-Knoten an
    # ``start_byte`` — dort steht aber immer die ``function_definition``
    # (``decorated_definition`` beginnt am '@'). ``True`` und ``False`` lieferten
    # deshalb byte-identische Dateien, ``@property`` blieb immer stehen.
    _decorator_span_start = None
    _lang_key2 = detect_language(str(target), language)
    if _lang_key2:
        _p2 = _get_parser(_lang_key2)
        if _p2 is not None:
            # R55-01: CR-only-Quellen parst tree-sitter als EINE Zeile — der
            # Knoten an ``start_byte`` hatte keinen ``decorated_definition``-
            # Elternteil, ``@old_dec`` blieb stehen und der neue Dekorator
            # wurde davorgesetzt. Erst die normalisierte Quelle parsen; die
            # Byte-Spannen bleiben gleich (CR->LF ist laengengleich).
            from ..._offsets import normalise_parser_source

            _tree2 = _p2.parse(normalise_parser_source(source_bytes))
            _node_at = _tree2.root_node.named_descendant_for_byte_range(
                start_byte, start_byte + 1
            )
            _parent = getattr(_node_at, "parent", None)
            if _parent is not None and _parent.type == "decorated_definition":
                _decorator_span_start = _parent.start_byte
    # R53-26: Vertrag praezisiert. True mit '@'-Zeile im new_body ersetzt die
    # alten Dekoratoren; ohne '@'-Zeile bleiben sie stehen (R43-Verhalten, damit
    # @property nicht still verloren geht). False haelt die alten Dekoratoren
    # und lehnt '@'-Zeilen im new_body ab — vorher entstand @old gefolgt von
    # @new (Doppel-Dekoration, status ok).
    # R54-06: eine fuehrende Kommentarzeile im new_body versteckte '@' vor der
    # Dekorator-Erkennung — alter UND neuer Dekorator landeten in der Datei.
    _body_has_decorator = _body_starts_with_decorator(new_body)
    if not include_decorators and _body_has_decorator:
        return fmt_err(
            "include_decorators=False keeps the existing decorators; new_body "
            "must not start with a decorator line ('@') — that would duplicate "
            "them. Remove the decorator from new_body or set "
            "include_decorators=True. Nothing was written."
        )
    if include_decorators and _decorator_span_start is not None:
        if _body_has_decorator:
            start_byte = _decorator_span_start

    old_text = source_bytes[start_byte:end_byte].decode(_encoding, errors="replace")

    # --- Apply ---
    # R31-12: der Rumpf bringt seinen eigenen abschliessenden Umbruch mit; der
    # alte blieb stehen und wurde zur Leerzeile (Datei wuchs je Aufruf um eine).
    if new_body_bytes.endswith((b"\n", b"\r")):
        if source_bytes.startswith(b"\r\n", end_byte):
            end_byte += 2
        elif source_bytes.startswith((b"\n", b"\r"), end_byte):
            end_byte += 1
    new_content = source_bytes[:start_byte] + new_body_bytes + source_bytes[end_byte:]

    # R19-05: ``new_body`` ersetzt die *komplette* Definition (inkl. def-Zeile).
    # Wurde nur der Rumpf geliefert, entstand eine Datei, die nicht mehr parst —
    # die Antwort war trotzdem status: ok. Deshalb: vor dem Schreiben parsen.
    _syntax = _syntax_error(new_content, str(target), language)
    _starts_with_definition = new_body.lstrip().startswith(("@", "def ", "async def ", "class "))
    if _syntax and _sym_indent and _starts_with_definition:
        # R41-A7: erst beim Fehlschlag anheben — ein korrekt eingerueckter
        # Block bleibt unangetastet, ein flacher Methodenrumpf wird gerettet.
        # Nur mit def/class-Zeile: ein nackter Rumpf bleibt eine Absage.
        _shifted = _shift_body(new_body, _sym_indent)
        if _shifted != new_body:
            try:
                _shifted_bytes = _shifted.encode(_encoding)
            except (UnicodeEncodeError, LookupError):
                _shifted_bytes = None
            if _shifted_bytes is not None:
                _cand = source_bytes[:start_byte] + _shifted_bytes + source_bytes[end_byte:]
                if _syntax_error(_cand, str(target), language) is None:
                    new_content, new_body_bytes, _syntax = _cand, _shifted_bytes, None
    if _syntax:
        return fmt_err(
            f"Refused, result would not parse ({_syntax}). new_body must contain the "
            "complete definition with its own def/decorator line and indentation, "
            "not just the body. Nothing was written."
        )

    # R42-P3-A10: der dry_run-Zweig kehrte VOR Syntaxpruefung, ``_shift_body``-
    # Rettung und Umbruch-Anpassung zurueck. Der gezeigte Diff war damit weder
    # der geschriebene Text noch sagte er, dass abgelehnt wird.
    if dry_run:
        import difflib as _dl

        _would_write = new_content.decode(_encoding, errors="replace")
        _new_slice = new_content[
            start_byte:start_byte + len(new_body_bytes)
        ].decode(_encoding, errors="replace")
        _diff_lines = list(_dl.unified_diff(
            old_text.splitlines(keepends=True),
            _new_slice.splitlines(keepends=True),
            fromfile=f"a/{target.name}",
            tofile=f"b/{target.name}",
            n=3,
        ))
        return fmt_ok({
            "dry_run": True,
            "symbol": symbol_info["name"],
            "kind": symbol_info["kind"],
            "line": symbol_info["start_line"],
            "diff": "".join(_diff_lines),
            "would_write": _would_write if len(_would_write) <= 4000 else None,
            "validated": True,
            "message": (
                "Dry-run: the diff shows exactly what would be written "
                "(syntax checked). Set dry_run=False to apply."
            ),
        })

    # Create backup (guard_write + Symlink-Schutz, siehe _backup.py)
    backup_error = create_backup(target, source_bytes)
    if backup_error:
        return fmt_err(backup_error)

    try:
        # R31-13: derselbe Schreibpfad wie rename/refactor — atomar und mit
        # Modus-Erhalt. Vorher schrieb replace_body per write_bytes und scheiterte
        # an 0444-Dateien, waehrend rename sie still ueberschrieb.
        write_source(target, new_content.decode(_encoding), _encoding)
    except (OSError, IOError, UnicodeDecodeError) as e:
        # Restore backup
        restore_from_backup(target, source_bytes)
        return fmt_err(f"Cannot write file: {e}")

    # Clean up backup on success
    drop_backup(target)

    # Invalidate symbol cache for this file
    _invalidate_cache(str(target))

    return fmt_ok({
        "success": True,
        "symbol": symbol_info["name"],
        "kind": symbol_info["kind"],
        "line": symbol_info["start_line"],
        "end_line": symbol_info["end_line"],
        "message": f"Replaced {symbol_info['kind']} '{symbol_info['name']}' "
                   f"(lines {symbol_info['start_line']}-{symbol_info['end_line']}).",
    })


def _handle_code_replace_body(args, **kw):
    return code_replace_body_tool(
        path=args.get("path", ""),
        symbol=args.get("symbol", ""),
        new_body=args.get("new_body", ""),
        language=args.get("language"),
        dry_run=args.get("dry_run", True),
        include_decorators=args.get("include_decorators", True),
    )


# ---------------------------------------------------------------------------
# code_safe_delete — Delete symbol if unreferenced
# ---------------------------------------------------------------------------
