"""ast-edit/ — AST-based code editing tools."""

import logging
from pathlib import Path
from typing import Optional

from ..._fmt import fmt_err, fmt_ok
from ..._offsets import detect_encoding
from .base import (
    _encode_fragment,
    _edit_encoding_problem,
    _detect_newline,
    _expand_symbol_span,
    _find_symbol_in_ast,
    _indent_block,
    _indent_prefix_at,
    _parse_check,
    _write_bytes,
)
from ..._write_guard import guard_write, reject_symlink_target

logger = logging.getLogger("agentiker_code_intel")

def code_insert_before_tool(
    path: str,
    symbol: str,
    code: str,
    language: Optional[str] = None,
    dry_run: bool = True,
    newline: bool = True,
) -> str:
    """Insert code before a symbol's definition using AST boundaries.

    Args:
        path: Absolute file path.
        symbol: Symbol name or name_path.
        code: Source code to insert.
        language: Language override.
        dry_run: Preview without writing.
        newline: Add newline after inserted code.

    Returns:
        JSON result.

    """
    from ...code_tools import _invalidate_cache

    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err("Tree-sitter not available.")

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

    try:
        source_bytes = target.read_bytes()
    except (OSError, IOError) as e:
        return fmt_err(f"Cannot read file: {e}")

    encoding = detect_encoding(source_bytes)
    nl = _detect_newline(source_bytes)
    from ...code_tools import detect_language

    # R32-A1/A3: Dekoratoren gehoeren zum Symbol, Methoden brauchen Einrueckung.
    insert_at, indent = _expand_symbol_span(
        source_bytes, symbol_info["start_byte"],
        language or detect_language(str(target)) or "",
        symbol_info.get("decorator_start_byte"),
    )
    # R45-B-09: die Tab-/Space-Einrueckung des Ankers uebernehmen, sonst
    # entsteht in tab-indentierten Dateien gemischte Einrueckung (SyntaxError).
    block = _indent_block(
        code, indent, nl, _indent_prefix_at(source_bytes, symbol_info["start_byte"]),
        language or detect_language(str(target)) or "",
    )
    if newline:
        block += nl
    try:
        code_bytes = _encode_fragment(block, encoding)
    except UnicodeEncodeError as e:
        return fmt_err(f"Cannot encode code in file encoding '{encoding}': {e}")

    new_content = source_bytes[:insert_at] + code_bytes + source_bytes[insert_at:]

    # R43-W4-P3-03: der Dry-Run lief vor dieser Pruefung und meldete "ok", wo
    # der Apply verweigert — und er zeigte den Roh-code statt des eingerueckten
    # Blocks, den der Apply schreibt. Beides jetzt derselbe Weg.
    parse_err = _parse_check(source_bytes, new_content, str(target), language)
    if parse_err:
        return fmt_err(parse_err)

    if dry_run:
        preview = source_bytes[max(0, insert_at - 200):insert_at].decode(
            encoding, errors="replace"
        )
        return fmt_ok({
            "dry_run": True,
            "symbol": symbol_info["name"],
            "kind": symbol_info["kind"],
            "insert_before_line": symbol_info["start_line"],
            "indent": indent,
            "encoding": encoding,
            "insertion": block,
            # R49-C-17: `raw_code: null` stand in jeder Antwort, auch wenn der
            # Aufrufer keinen Code uebergeben hatte.
            **({"raw_code": code} if code != block else {}),
            "preview_context": preview,
            "message": "Dry-run mode. Set dry_run=False to apply.",
        })

    write_err = _write_bytes(target, new_content, encoding)
    if write_err:
        return fmt_err(write_err)

    _invalidate_cache(str(target))

    return fmt_ok({
        "success": True,
        "symbol": symbol_info["name"],
        "kind": symbol_info["kind"],
        "insert_before_line": symbol_info["start_line"],
        "indent": indent,
        "encoding": encoding,
        "message": f"Inserted code before {symbol_info['kind']} "
                   f"'{symbol_info['name']}' (line {symbol_info['start_line']}).",
    })


def _handle_code_insert_before(args, **kw):
    return code_insert_before_tool(
        path=args.get("path", ""),
        symbol=args.get("symbol", ""),
        code=args.get("code", ""),
        language=args.get("language"),
        dry_run=args.get("dry_run", True),
        newline=args.get("newline", True),
    )


# ---------------------------------------------------------------------------
# code_insert_after — Insert code after a symbol
# ---------------------------------------------------------------------------


def code_insert_after_tool(
    path: str,
    symbol: str,
    code: str,
    language: Optional[str] = None,
    dry_run: bool = True,
    newline: bool = True,
) -> str:
    """Insert code after a symbol's definition using AST boundaries.

    Args:
        path: Absolute file path.
        symbol: Symbol name or name_path.
        code: Source code to insert.
        language: Language override.
        dry_run: Preview without writing.
        newline: Add newline before inserted code.

    Returns:
        JSON result.

    """
    from ...code_tools import _invalidate_cache

    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err("Tree-sitter not available.")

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

    try:
        source_bytes = target.read_bytes()
    except (OSError, IOError) as e:
        return fmt_err(f"Cannot read file: {e}")

    encoding = detect_encoding(source_bytes)
    nl = _detect_newline(source_bytes)
    from ...code_tools import detect_language

    _span_start, indent = _expand_symbol_span(
        source_bytes, symbol_info["start_byte"],
        language or detect_language(str(target)) or "",
        symbol_info.get("decorator_start_byte"),
    )
    insert_at = symbol_info["end_byte"]
    # R45-B-09: Einrueckung der Symbolzeile (nicht der Einfuegeposition) —
    # insert_at liegt am Zeilenende, dort ist kein Prefix zu holen.
    block = _indent_block(
        code, indent, nl, _indent_prefix_at(source_bytes, symbol_info["start_byte"]),
        language or detect_language(str(target)) or "",
    )
    # R41-A12: das Symbol endet vor seinem Zeilenumbruch. Der Block bekommt
    # genau eine Leerzeile davor; der abschliessende Umbruch haengt davon ab,
    # ob danach noch Inhalt folgt. Vorher sammelten sich am Dateiende bzw. vor
    # einem Tail bis zu drei Umbruchzeichen.
    _tail = source_bytes[insert_at:]
    # R42-P1-03: der Strip darf nur die Umbruchzeichen nach dem Symbol fressen.
    # Mit ``b" \t\r\n"`` verschwand auch die Einrueckung der Folgezeile — eine
    # Methode rutschte damit aus ihrer Klasse auf Modulebene (syntaktisch
    # valide, semantisch zerstoert, status ok).
    _rest = _tail.lstrip(b"\r\n") if newline else _tail
    # R43-W4-P3-04: hier stand ``nl + block + (nl + nl if _rest else nl)`` mit
    # ``block``, das selbst schon mit einem Umbruch endet — am Dateiende standen
    # dadurch zwei Schlussumbrueche. Der Vertrag aus R41 bleibt: der Block folgt
    # direkt auf die Symbolzeile, die Leerzeile trennt ihn vom folgenden Tail.
    _body = block.rstrip("\r\n")
    if newline:
        text_block = nl + _body + (nl + nl if _rest else nl)
    else:
        text_block = nl + block
    try:
        code_bytes = _encode_fragment(text_block, encoding)
    except UnicodeEncodeError as e:
        return fmt_err(f"Cannot encode code in file encoding '{encoding}': {e}")

    new_content = source_bytes[:insert_at] + code_bytes + _rest

    # R43-W4-P3-03: Dry-Run erst nach der Syntaxpruefung — sonst meldet er "ok",
    # wo der Apply verweigert, und zeigt den Roh-code statt des Blocks.
    parse_err = _parse_check(source_bytes, new_content, str(target), language)
    if parse_err:
        return fmt_err(parse_err)

    if dry_run:
        preview = source_bytes[insert_at:insert_at + 200].decode(encoding, errors="replace")
        return fmt_ok({
            "dry_run": True,
            "symbol": symbol_info["name"],
            "kind": symbol_info["kind"],
            "insert_after_line": symbol_info["end_line"],
            "indent": indent,
            "encoding": encoding,
            "insertion": text_block,
            # R49-C-17: `raw_code: null` stand in jeder Antwort, auch wenn der
            # Aufrufer keinen Code uebergeben hatte.
            **({"raw_code": code} if code != block else {}),
            "preview_context": preview,
            "message": "Dry-run mode. Set dry_run=False to apply.",
        })

    write_err = _write_bytes(target, new_content, encoding)
    if write_err:
        return fmt_err(write_err)

    _invalidate_cache(str(target))

    return fmt_ok({
        "success": True,
        "symbol": symbol_info["name"],
        "kind": symbol_info["kind"],
        "insert_after_line": symbol_info["end_line"],
        "indent": indent,
        "encoding": encoding,
        "message": f"Inserted code after {symbol_info['kind']} "
                   f"'{symbol_info['name']}' (line {symbol_info['end_line']}).",
    })


def _handle_code_insert_after(args, **kw):
    return code_insert_after_tool(
        path=args.get("path", ""),
        symbol=args.get("symbol", ""),
        code=args.get("code", ""),
        language=args.get("language"),
        dry_run=args.get("dry_run", True),
        newline=args.get("newline", True),
    )


# ---------------------------------------------------------------------------
# code_move_tool — Move a symbol between files via AST extraction
# ---------------------------------------------------------------------------
