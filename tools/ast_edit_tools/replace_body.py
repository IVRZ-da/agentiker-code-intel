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
from .base import _edit_encoding_problem, _find_symbol_in_ast

logger = logging.getLogger("agentiker_code_intel")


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
    lines = text.split("\n")
    if len(lines) < 2:
        return text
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
    return "\n".join(out)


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


def _syntax_error(content: bytes, path: str, language: Optional[str]) -> Optional[str]:
    """R19-05: Parse-Fehler im Ergebnis, ``None`` wenn sauber.

    Nur eine Plausibilitaetspruefung: fehlt der Parser (Sprache unbekannt,
    tree-sitter nicht installiert), wird bewusst nicht blockiert.

    Fuer Python entscheidet ``ast.parse`` — tree-sitter-python akzeptiert
    ``class K:`` mit einem ``return`` im Klassenrumpf fehlerfrei, obwohl
    CPython das ablehnt.
    """
    import warnings

    from ...code_tools import _get_language, _get_parser, detect_language

    lang_key = detect_language(path, language)
    if not lang_key:
        return None

    if lang_key == "python":
        try:
            # R26-16: Dateien mit UTF-8-BOM (Windows-Editoren) scheiterten an
            # ``U+FEFF`` — utf-8-sig entfernt das BOM vor dem Parsen.
            # R32-B1: die Datei kann latin-1 sein; hartes UTF-8 machte aus
            # ``größe`` ein Ersatzzeichen-Paar und blockierte legitime Edits.
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = content.decode("latin-1")
            # R42-P2: ``ast.parse`` prueft nur die Grammatik. ``return`` ausserhalb
            # einer Funktion ist grammatisch erlaubt, aber nicht kompilierbar —
            # ``code_replace_body`` schrieb ``class A:\n        return 42`` und
            # meldete status ok. ``compile`` lehnt das ab und deckt damit auch
            # ``break``/``continue``/``yield`` im falschen Scope ab.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(text, str(path or "<replace_body>"), "exec")
        except SyntaxError as exc:
            return f"SyntaxError at line {exc.lineno}: {exc.msg}"
        except ValueError as exc:  # z. B. Nullbytes im Quelltext
            return f"SyntaxError: {exc}"
        return None

    parser = _get_parser(lang_key)
    if parser is None or _get_language(lang_key) is None:
        return None
    tree = parser.parse(content)
    if not tree.root_node.has_error:
        return None
    node = _first_error_node(tree.root_node)
    line = (node.start_point[0] + 1) if node is not None else 1
    return f"parse error near line {line}"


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
        include_decorators: When True, replace decorators too.

    Returns:
        JSON result with success/error message and optional diff.

    """
    from ...code_tools import (
        _get_language,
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
    _newline = "\r\n" if b"\r\n" in source_bytes else "\n"
    if _newline == "\r\n":
        new_body = new_body.replace("\r\n", "\n").replace("\n", "\r\n")
    _encoding = _detect_source_encoding(source_bytes)
    # R41-A7: Einrueckung der Symbolzeile fuer den zweiten Versuch merken.
    _line_start = source_bytes.rfind(b"\n", 0, start_byte) + 1
    _line_end = source_bytes.find(b"\n", _line_start)
    _line = source_bytes[_line_start: _line_end if _line_end != -1 else len(source_bytes)]
    _sym_indent = _line[: len(_line) - len(_line.lstrip())].decode("utf-8", errors="replace")
    try:
        new_body_bytes = new_body.encode(_encoding)
    except (UnicodeEncodeError, LookupError):
        return fmt_err(
            f"new_body cannot be encoded as {_encoding} (the file's encoding). "
            "Nothing was written."
        )

    if not include_decorators:
        lang_key2 = detect_language(str(target), language)
        if lang_key2:
            # imports not needed — _get_parser/_get_language handles this
            _p2 = _get_parser(lang_key2)
            _l2 = _get_language(lang_key2)
            if _p2 and _l2:
                _tree2 = _p2.parse(source_bytes)
            # Walk from root to find the exact node at start_byte
            _node_at = _tree2.root_node.named_descendant_for_byte_range(
                start_byte, start_byte + 1
            )
            # If it's a decorated_definition, find the inner definition
            if _node_at and _node_at.type == "decorated_definition":
                for _child in _node_at.children:
                    if _child.type in (
                        "function_definition", "class_definition",
                        "function_declaration", "class_declaration",
                        "method_definition",
                    ):
                        start_byte = _child.start_byte
                        break

    old_text = source_bytes[start_byte:end_byte].decode(_encoding, errors="replace")

    # --- Apply ---
    # R31-12: der Rumpf bringt seinen eigenen abschliessenden Umbruch mit; der
    # alte blieb stehen und wurde zur Leerzeile (Datei wuchs je Aufruf um eine).
    if new_body_bytes.endswith(b"\n"):
        if source_bytes.startswith(b"\r\n", end_byte):
            end_byte += 2
        elif source_bytes.startswith(b"\n", end_byte):
            end_byte += 1
    new_content = source_bytes[:start_byte] + new_body_bytes + source_bytes[end_byte:]

    # R19-05: ``new_body`` ersetzt die *komplette* Definition (inkl. def-Zeile).
    # Wurde nur der Rumpf geliefert, entstand eine Datei, die nicht mehr parst —
    # die Antwort war trotzdem status: ok. Deshalb: vor dem Schreiben parsen.
    _syntax = _syntax_error(new_content, str(target), language)
    _starts_with_definition = new_body.lstrip().startswith(("def ", "async def ", "class "))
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
