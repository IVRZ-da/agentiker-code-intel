"""tools/pattern.py — Ast-grep Refactoring Utilities.

Extracted from code_tools.py for maintainability.
Provides ast-grep matching, rewrite interpolation, and change application.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from .._offsets import write_source
from .._write_guard import guard_write

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Ast-grep language mapping
# ---------------------------------------------------------------------------
_AST_GREP_LANG_MAP = {
    "python": "python",
    "javascript": "javascript",
    "typescript": "typescript",
    "tsx": "tsx",
    "rust": "rust",
    "go": "go",
    "java": "java",
    "c": "c",
    "cpp": "cpp",
}

# Reusable regex for extracting ast-grep meta variable names from a pattern
_AST_GREP_VAR_RE = re.compile(r'\$(\$)?([A-Z_][A-Z0-9_]*)')

# Platzhalter, die im Rewrite stehen bleiben koennen: $$$NAME, $$NAME, $NAME, $1.
_REWRITE_PLACEHOLDER_RE = re.compile(r"\$(\$*)(\d+|[A-Za-z_][A-Za-z0-9_]*)")


def _check_ast_grep_reqs() -> bool:
    """Always return True so the tool is visible, but fail gracefully."""
    return True


def _ast_grep_rewrite(src: str, rewrite_template: str, variables: dict) -> str:
    """Interpolate ast-grep meta variables into a rewrite template.

    ast-grep-py's commit_edits doesn't interpolate $VAR in replacement text,
    so we do it manually.
    """
    result = rewrite_template
    # Sort by key length descending to avoid partial replacements
    for var_name in sorted(variables, key=len, reverse=True):
        # $NAME and $$NAME are both used by ast-grep
        for prefix in ("$$", "$"):
            placeholder = f"{prefix}{var_name}"
            if placeholder in result:
                result = result.replace(placeholder, variables[var_name])
    return result


def _rewrite_placeholder_problem(pattern: str, rewrite: str) -> Optional[str]:
    """Rewrite-Vorlage pruefen, BEVOR irgendetwas geschrieben wird (R42-P1-01).

    ``_ast_grep_rewrite`` interpoliert nur Einzel-Captures (``$NAME``). ast-grep
    liefert Mehrfach-Captures (``$$BODY``, ``$$$ARGS``) ausschliesslich ueber
    ``get_multiple_matches``, und numerische Captures (``$1``) unterstuetzt es im
    Rewrite gar nicht. Beide landeten vorher woertlich in der Zieldatei — bei
    ``$$$BODY`` war damit der ganze Funktionsrumpf weg (Bughunt R42, 0.6.110).

    Rueckgabe: Fehlertext oder ``None`` (Vorlage ist schreibbar).
    """
    declared = {name for _multi, name in _AST_GREP_VAR_RE.findall(pattern or "")}
    for found in _REWRITE_PLACEHOLDER_RE.finditer(rewrite or ""):
        dollars, name = found.group(1), found.group(2)
        if dollars:
            return (
                f"'{found.group(0)}' ist ein Mehrfach-Capture und wird im Rewrite nicht "
                f"interpoliert (ast-grep liefert es nur als Knotenliste). Nutze einen "
                f"$NAME-Einzel-Capture oder code_batch_refactor. Nichts geschrieben."
            )
        if name.isdigit():
            return (
                f"'{found.group(0)}' (numerischer Capture) wird von ast-grep-Rewrites nicht "
                f"unterstuetzt. Nutze benannte Captures wie $ARG. Nichts geschrieben."
            )
        if name not in declared:
            return (
                f"'{found.group(0)}' steht nicht im Pattern — der Platzhalter bliebe woertlich "
                f"in der Datei stehen. Nichts geschrieben."
            )
    return None


def _build_refactor_changes(matches, source_lines, pattern, rewrite, context_lines):
    """Convert ast-grep matches to change dicts."""
    var_names = set(_AST_GREP_VAR_RE.findall(pattern))
    changes = []
    for match in matches:
        rng = match.range()
        start_row, start_col = rng.start.line, rng.start.column
        end_row, end_col = rng.end.line, rng.end.column

        # R10-C8: bei einem einzeiligen Match wurde der Match zweimal angehaengt
        # (Rest der Zeile ab start_col und dann noch [.. end_col]) —
        # "original": "return 1    return 1" im Diff-Beleg.
        if end_row == start_row:
            original = source_lines[start_row][start_col:end_col]
        else:
            original = source_lines[start_row][start_col:]
            original += "\n" + "\n".join(source_lines[start_row + 1:end_row])
            if end_row < len(source_lines):
                original += source_lines[end_row][:end_col]

        variables = {}
        for is_multi, var_name in var_names:
            try:
                var_node = match.get_match(var_name)
                if var_node is not None:
                    variables[var_name] = var_node.text()
            except Exception as exc:
                logger.debug("ast-grep: failed to extract variable %s: %s", var_name, exc)
                pass

        replacement = _ast_grep_rewrite("", rewrite, variables)
        ctx_start = max(0, start_row - context_lines)
        ctx_end = min(len(source_lines) - 1, end_row + context_lines)

        changes.append({
            "line": start_row + 1,
            "end_line": end_row + 1,
            "original": original[:300],
            # R41-P1-01: ``replacement`` wird von _apply_refactor_changes
            # geschrieben. Hier stand ein [:300]-Deckel fuer das Anzeigefeld —
            # jeder laengere Rewrite zerlegte die Zieldatei mitten im Ausdruck
            # und meldete trotzdem status ok. Der Deckel gehoert nur in die
            # Vorschau.
            "replacement": replacement,
            "replacement_preview": replacement[:300],
            "variables": variables,
            "context": {
                "start": ctx_start + 1, "end": ctx_end + 1,
                "before": "\n".join(source_lines[ctx_start:start_row]) if start_row > 0 else "",
                "after": "\n".join(source_lines[end_row + 1:ctx_end + 1]) if end_row < ctx_end else "",
            },
        })
    return changes


def _apply_refactor_changes(changes, matches, source_lines, target, dry_run, *, encoding="utf-8"):
    """Apply refactor changes. Returns bool or error dict.

    ``encoding`` kommt aus :func:`._offsets.read_source`; vorher schrieb dieser
    Pfad immer UTF-8 und machte aus einer latin-1-Datei still U+FFFD (R10-1).
    """
    if dry_run or not changes:
        return False
    denied = guard_write(target)
    if denied:
        return {"error": denied, "match_count": len(changes)}
    try:
        lines_out = source_lines[:]
        # R41-A8: ein mehrzeiliger Rewrite brachte LF in eine CRLF-Datei und
        # erzeugte gemischte Zeilenenden. In ``split("\n")`` traegt jede Zeile
        # der Datei ihr ``\r`` selbst — nur das Replacement muss mitziehen.
        _nl = "\r\n" if any(line.endswith("\r") for line in source_lines[:5]) else "\n"
        for change, match in zip(reversed(changes), reversed(matches)):
            rng = match.range()
            sr, sc = rng.start.line, rng.start.column
            er, ec = rng.end.line, rng.end.column
            replacement = change["replacement"]
            if _nl == "\r\n":
                replacement = replacement.replace("\r\n", "\n").replace("\n", "\r\n")
            first = lines_out[sr][:sc] + replacement
            last = lines_out[er][ec:] if er < len(lines_out) else ""
            lines_out[sr:er + 1] = [first + last]
        write_source(target, "\n".join(lines_out), encoding)
        return True
    except Exception as e:
        return {"error": f"Failed to apply: {e}", "match_count": len(changes)}


__all__ = [
    "_check_ast_grep_reqs",
    "_ast_grep_rewrite",
    "_rewrite_placeholder_problem",
    "_build_refactor_changes",
    "_apply_refactor_changes",
    "_AST_GREP_LANG_MAP",
    "_AST_GREP_VAR_RE",
]
