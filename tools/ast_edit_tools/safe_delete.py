"""ast-edit/ — AST-based code editing tools."""

import logging
from pathlib import Path
from typing import Optional

from ..._fmt import fmt_err, fmt_ok
from ..._offsets import detect_encoding
from .base import (
    _edit_encoding_problem,
    _detect_newline,
    _expand_symbol_span,
    _find_symbol_in_ast,
    _parse_check,
    _splice_out,
    _write_bytes,
)
from ..._write_guard import guard_write, reject_symlink_target

logger = logging.getLogger("agentiker_code_intel")


def _project_root(target: Path) -> Path:
    """Nächstes Verzeichnis mit ``.git`` oberhalb von *target*.

    Ohne Repo-Wurzel bleibt es beim Elternverzeichnis — dann ist die
    Referenzsuche bewusst konservativ eng und das Ergebnis nennt den Scope.
    """
    probe = target.parent
    while True:
        if (probe / ".git").exists():
            return probe
        if probe.parent == probe:
            return target.parent
        probe = probe.parent


def code_safe_delete_tool(
    path: str,
    symbol: str,
    language: Optional[str] = None,
    force: bool = False,
    dry_run: bool = True,
) -> str:
    """Delete a symbol ONLY if it has no external references.

    Uses AST-based reference search. Set force=True to bypass the check.

    Args:
        path: File containing the symbol.
        symbol: Symbol name or name_path.
        language: Language override.
        force: Delete even if referenced.
        dry_run: Preview without writing.

    Returns:
        JSON with result message and reference info.

    """
    try:
        import tree_sitter  # noqa: F401
    except ImportError:
        return fmt_err("Tree-sitter not available. Cannot perform AST editing.")

    from ...code_tools import _invalidate_cache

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

    start_byte = symbol_info["start_byte"]
    end_byte = symbol_info["end_byte"]
    leaf_name = symbol.strip().split("/")[-1]

    # --- Reference check ---
    from .base import _ast_search_references

    ext_refs = []
    # Früher nur target.parent — Referenzen aus Nachbarpaketen blieben unsichtbar
    # und die Löschung meldete "safe" (Bughunt-Runde 5, F7).
    ref_root = _project_root(target)
    if not force:
        refs = _ast_search_references(str(ref_root), leaf_name, language)
        definition_path = str(target)
        for ref in refs:
            # Skip self-references (the definition itself)
            if ref["file"] == definition_path and ref["line"] == symbol_info["start_line"]:
                continue
            # R32-A13: eine Namensnennung in einem Kommentar ist keine Referenz.
            ctx = (ref.get("context") or "").strip()
            if ctx.startswith("#") or ctx.startswith("//"):
                continue
            ext_refs.append(ref)

    if ext_refs and not force:
        ref_summary = "\n".join(
            f"  {r['file']}:{r['line']}  {r['context'][:80]}"
            for r in ext_refs[:20]
        )
        if len(ext_refs) > 20:
            ref_summary += f"\n  ... and {len(ext_refs) - 20} more"
        return fmt_ok({
            "safe": False,
            "symbol": leaf_name,
            "kind": symbol_info["kind"],
            "references_found": len(ext_refs),
            "reference_scope": str(ref_root),
            "message": (
                f"Cannot delete '{leaf_name}': {len(ext_refs)} external "
                f"reference(s) found. Use force=True to override."
            ),
            "references": ref_summary,
        })

    # --- Dry-run ---
    if dry_run:
        return fmt_ok({
            "dry_run": True,
            "symbol": leaf_name,
            "kind": symbol_info["kind"],
            "line": symbol_info["start_line"],
            "end_line": symbol_info["end_line"],
            "body_preview": symbol_info["body"][:200],
            "external_references": len(ext_refs),
            "reference_scope": str(ref_root),
            "references_found": len(ext_refs) > 0,
            # R44-04: der Dry-Run sagte nicht, dass das Ergebnis ungeprueft ist.
            # Das Gate laeuft erst beim Apply; `would_write` macht die Vorschau
            # eindeutig, `gate` sagt, was noch fehlt.
            "would_write": True,
            "gate": "not evaluated in dry_run — apply runs the syntax gate",
            "message": f"Would delete {symbol_info['kind']} '{leaf_name}' "
                       f"(lines {symbol_info['start_line']}-{symbol_info['end_line']})."
                       f" Set dry_run=False to apply.",
        })

    # --- Apply: delete symbol range including decorators and attached comments ---
    try:
        source_bytes = target.read_bytes()
    except (OSError, IOError) as e:
        return fmt_err(f"Cannot read file: {e}")

    encoding = detect_encoding(source_bytes)
    nl = _detect_newline(source_bytes)
    from ...code_tools import detect_language as _dl_span

    span_start, _indent = _expand_symbol_span(
        source_bytes, start_byte, language or _dl_span(str(target)) or "",
        symbol_info.get("decorator_start_byte"),
    )
    new_content = _splice_out(source_bytes, span_start, end_byte, nl)

    parse_err = _parse_check(source_bytes, new_content, str(target), language)
    if parse_err:
        return fmt_err(parse_err)

    write_err = _write_bytes(target, new_content, encoding)
    if write_err:
        return fmt_err(write_err)

    _invalidate_cache(str(target))

    return fmt_ok({
        "success": True,
        "symbol": leaf_name,
        "kind": symbol_info["kind"],
        "line": symbol_info["start_line"],
        "end_line": symbol_info["end_line"],
        "external_references": len(ext_refs),
        "reference_scope": str(ref_root),
        "message": f"Deleted {symbol_info['kind']} '{leaf_name}' "
                   f"(lines {symbol_info['start_line']}-{symbol_info['end_line']}).",
    })


def _handle_code_safe_delete(args, **kw):
    return code_safe_delete_tool(
        path=args.get("path", ""),
        symbol=args.get("symbol", ""),
        language=args.get("language"),
        force=args.get("force", False),
        dry_run=args.get("dry_run", True),
    )


# ---------------------------------------------------------------------------
# code_insert_before — Insert code before a symbol
# ---------------------------------------------------------------------------
