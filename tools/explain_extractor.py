"""Extracted from code_tools.py — explain_extractor."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .._fmt import _strip_ansi, fmt_err, fmt_ok
from .._logging import setup_logger as _setup_code_intel_logger
from .capsule import code_capsule_tool
from .complexity import code_complexity_tool

logger = _setup_code_intel_logger(__name__)

# Combines capsule info + complexity into a single structured output.
# ---------------------------------------------------------------------------

def code_explain_tool(
    path: str,
    line: Optional[int] = None,
    language: Optional[str] = None,
    symbol: Optional[str] = None,
) -> str:
    """Get a structured explanation of a symbol.

    Combines: signature (from AST/code_symbols), docstring, complexity,
    caller count, and key references into a single structured output.

    R35-03: ``symbol`` war dokumentiert (``_REQUIRED_ANY``), aber nicht
    implementiert — der Dispatcher lehnte es ab, ein Direktaufruf ohne ``line``
    antwortete ``status: ok`` mit lauter Nullen. Jetzt loest derselbe Weg wie in
    ``capsule`` den Namen zur Zeile auf (``resolve_symbol_position``).
    """

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    # R33-A10: eine Zeile ausserhalb der Datei lieferte ein Ergebnis mit
    # symbol=null, complexity 1/"A" und status=ok — erfunden, nicht leer.
    # R43-P1-02: ``open()`` auf einer FIFO blockiert unbegrenzt, bis ein Writer
    # kommt — der Tool-Call hing, bis der Prozess abgeschossen wurde (RC 124).
    # Alle anderen Leser pruefen ``file_problem``; dieser Pfad nicht.
    from .._limits import file_problem

    _file_problem = file_problem(target)
    if _file_problem:
        return fmt_err(f"Cannot read {path}: {_file_problem}")

    try:
        with target.open("rb") as fh:
            total_lines = sum(1 for _ in fh)
    except OSError as exc:
        return fmt_err(f"Cannot read {path}: {exc}")
    if line and (line < 1 or line > total_lines):
        return fmt_err(
            f"line {line} is outside the file (1..{total_lines}): {path}"
        )

    # 1. Symbol capsule — signature, doc, references, definition
    capsule_raw = code_capsule_tool(path, line, language=language, symbol=symbol)
    capsule = {}
    try:
        plain = _strip_ansi(capsule_raw)
        capsule = json.loads(plain)
    except Exception:
        logger.debug("explain: capsule extraction failed")
        capsule = {}

    # R35-03: ohne aufloesbares Symbol keine Nullen ausliefern.
    resolved_line = capsule.get("line") or line
    if not capsule.get("symbol") or not resolved_line:
        return fmt_err(
            f"code_explain: kein Symbol an {symbol and f'symbol={symbol!r} ' or ''}"
            f"line={line!r} in {path}. Fertig: code_search op=\"symbols\" "
            f'path="{path}" pattern="<name>" zeigt die Treffer samt Zeile.'
        )

    # 2. Complexity analysis
    complexity_raw = code_complexity_tool(path, line=resolved_line, language=language or "")
    complexity = {}
    try:
        plain = _strip_ansi(complexity_raw)
        complexity = json.loads(plain)
    except Exception:
        logger.debug("explain: complexity extraction failed")
        complexity = {}

    # 3. Build structured output
    comp_data = complexity.get("breakdown", {}) if isinstance(complexity, dict) else {}
    explain = {
        # R35-03: Zeile und Pfad gehoeren in die Antwort — sie belegen, welche
        # Stelle aus `symbol` aufgeloest wurde (vorher war das unsichtbar).
        "path": capsule.get("path"),
        "line": capsule.get("line"),
        "symbol": capsule.get("symbol"),
        "kind": capsule.get("kind"),
        "signature": capsule.get("signature"),
        "doc_preview": capsule.get("doc_preview", ""),
        "definition": capsule.get("definition"),
        "reference_count": capsule.get("reference_count", 0),
        "files_affected": capsule.get("files_affected", 0),
        "top_references": capsule.get("top_references", []),
        "complexity": {
            "total": complexity.get("total", 0) if isinstance(complexity, dict) else 0,
            "rank": complexity.get("rank", "N/A") if isinstance(complexity, dict) else "N/A",
            "breakdown": {
                "base": comp_data.get("base", 1),
                "branches": comp_data.get("branches", 0),
                "loops": comp_data.get("loops", 0),
                "exceptions": comp_data.get("exceptions", 0),
                "early_returns": comp_data.get("early_returns", 0),
            },
        },
    }

    return fmt_ok(explain, title="📖 Symbol Explanation")


CODE_EXPLAIN_SCHEMA = {
    "name": "code_explain",
    "description": (
        "Get a structured explanation of a symbol at a given location. "
        "Combines signature, docstring, cyclomatic complexity, caller count, "
        "and key references into a single structured output."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path containing the symbol"},
            "line": {"type": "integer", "description": "1-based line number where the symbol appears (optional if symbol is given)"},
            "symbol": {"type": "string", "description": "Symbol name (resolves the line)"},
            "language": {
                "type": "string",
                "description": "Language override. Auto-detected from extension.",
            },
        },
        # R35-03: `line` ist nicht mehr Pflicht — `line` **oder** `symbol`.
        "required": ["path"],
    },
}


def _handle_code_explain(args, **kw):
    return code_explain_tool(
        path=args.get("path", ""),
        # Kein int()-Cast auf 0: "weggelassen" muss "weggelassen" bleiben,
        # sonst greift die symbol-Aufloesung nie (SKILL-Regel 14).
        line=args.get("line"),
        language=args.get("language"),
        symbol=args.get("symbol"),
    )
