"""tools/pattern.py — Ast-grep Refactoring Utilities.

Extracted from code_tools.py for maintainability.
Provides ast-grep matching, rewrite interpolation, and change application.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from .._offsets import write_source
from .._write_guard import guard_write
from .ast_grep_languages import get_pack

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


def resolve_ast_grep_language(lang_key: Optional[str]) -> Optional[str]:
    """Mappt ein code_intel-Sprachkuerzel auf den ast-grep-Sprachnamen.

    Built-in-Sprachen kommen aus ``_AST_GREP_LANG_MAP``; jeder Name mit einem
    installierten Language-Pack (manifest.json) wird ebenfalls akzeptiert.
    """
    if not lang_key:
        return None
    mapped = _AST_GREP_LANG_MAP.get(lang_key)
    if mapped is not None:
        return mapped
    if get_pack(lang_key) is not None:
        return lang_key
    return None

def normalize_ast_grep_rule(rule):
    """Normalisiert ein ast-grep-Regelobjekt (dict oder JSON-String).

    Rueckgabe ``(rule_dict, error)``. Erlaubt sind die Top-Level-Felder, die
    ast-grep-Regeln im ``rule:``-Block kennen; verschachtelte Regeln prueft
    ast-grep selbst beim Matchen.
    """
    if isinstance(rule, str):
        try:
            rule = json.loads(rule)
        except json.JSONDecodeError as exc:
            return None, f"rule ist kein gueltiges JSON: {exc}"
    if not isinstance(rule, dict) or not rule:
        return None, "rule muss ein nicht-leeres JSON-Objekt sein"
    unknown = sorted(k for k in rule if k not in _AST_GREP_RULE_KEYS)
    if unknown:
        return None, (
            f"rule enthaelt unbekannte Schluessel: {', '.join(unknown)} "
            f"(erlaubt: {', '.join(sorted(_AST_GREP_RULE_KEYS))})"
        )
    return rule, None


def rule_pattern_text(rule) -> str:
    """Sammelt alle verschachtelten ``pattern``-Strings einer Regel."""
    found = []

    def walk(value):
        if isinstance(value, dict):
            for key, sub in value.items():
                if key == "pattern" and isinstance(sub, str):
                    found.append(sub)
                else:
                    walk(sub)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(rule)
    return "\n".join(found)


def find_ast_grep_matches(root_node, *, pattern=None, rule=None):
    """Fuehrt pattern- oder regelbasiertes find_all aus.

    Rueckgabe ``(matches, error)``. Der Pattern-Fehlertext bleibt wie bisher
    ("Invalid pattern or no matches"); Regel-Fehler nennen die Ursache.
    """
    if rule is not None:
        try:
            return list(root_node.find_all(**rule)), None
        except TypeError as exc:
            return [], f"Invalid ast-grep rule: {exc}"
        except Exception as exc:  # noqa: BLE001
            return [], f"ast-grep rule rejected: {exc}"
    try:
        return list(root_node.find_all(pattern=pattern)), None
    except Exception as exc:  # noqa: BLE001
        return [], f"Invalid pattern or no matches: {exc}"


_AST_GREP_RULE_KEYS = frozenset({
    "pattern", "kind", "regex", "nthChild", "range", "inside", "has",
    "precedes", "follows", "all", "any", "not", "matches",
})

# Reusable regex for extracting ast-grep meta variable names from a pattern
_AST_GREP_VAR_RE = re.compile(r'\$(\$)?([A-Z_][A-Z0-9_]*)')

# Platzhalter, die im Rewrite stehen bleiben koennen: $$$NAME, $$NAME, $NAME, $1.
_REWRITE_PLACEHOLDER_RE = re.compile(r"\$(\$*)(\d+|[A-Za-z_][A-Za-z0-9_]*)")


def _check_ast_grep_reqs() -> bool:
    """Always return True so the tool is visible, but fail gracefully."""
    return True


_DOLLAR_ESCAPE = "\x00DOLLAR\x00"


def _protect_escaped_dollars(text: str) -> str:
    """``\\$`` als woertliches Dollar-Zeichen schuetzen (R43-W4-P2-01)."""
    return (text or "").replace("\\$", _DOLLAR_ESCAPE)


def _unescape_dollars(text: str) -> str:
    """Geschuetzte ``\\$`` in ein woertliches ``$`` zurueckwandeln."""
    return (text or "").replace(_DOLLAR_ESCAPE, "$")


def _ast_grep_rewrite(src: str, rewrite_template: str, variables: dict) -> str:
    """Interpolate ast-grep meta variables into a rewrite template.

    ast-grep-py's commit_edits doesn't interpolate $VAR in replacement text,
    so we do it manually.
    """
    # R44-09: ``\$`` ist ein woertliches Dollar. Ohne Schutz landete der
    # Backslash in der Datei ("log(\"\\$HOME\")"), weil ihn niemand entfernte.
    result = _protect_escaped_dollars(rewrite_template)
    # Sort by key length descending to avoid partial replacements
    for var_name in sorted(variables, key=len, reverse=True):
        # $NAME and $$NAME are both used by ast-grep
        for prefix in ("$$", "$"):
            placeholder = f"{prefix}{var_name}"
            if placeholder in result:
                result = result.replace(placeholder, variables[var_name])
    return _unescape_dollars(result)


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
    # R43-P1-01: die FORM gehoert zur Deklaration. ``$$$BODY`` im Pattern ist ein
    # Mehrfach-Capture; ein ``$BODY`` im Rewrite interpoliert
    # ``_ast_grep_rewrite`` nicht (``get_match`` liefert dafuer None) und liess
    # den Platzhalter woertlich in der Datei stehen — ``status ok``,
    # ``applied: true``, Datei kompiliert nicht.
    declared_single = {
        name for multi, name in _AST_GREP_VAR_RE.findall(pattern or "") if not multi
    }
    # R43-W4-P2-01: ``\$`` ist der Escaping-Vertrag fuer ein woertliches
    # Dollar-Zeichen ("$HOME" in JS/PHP/Shell). Vor der Platzhalterpruefung
    # schuetzen, sonst gilt "$HOME" als unbekannter Platzhalter und der Rewrite
    # ist nicht ausdrueckbar.
    protected = _protect_escaped_dollars(rewrite)
    for found in _REWRITE_PLACEHOLDER_RE.finditer(protected):
        dollars, name = found.group(1), found.group(2)
        shown = _unescape_dollars(found.group(0))
        if dollars:
            return (
                f"'{shown}' ist ein Mehrfach-Capture und wird im Rewrite nicht "
                f"interpoliert (ast-grep liefert es nur als Knotenliste). Nutze einen "
                f"$NAME-Einzel-Capture oder code_batch_refactor. Nichts geschrieben."
            )
        if name.isdigit():
            return (
                f"'{shown}' (numerischer Capture) wird von ast-grep-Rewrites nicht "
                f"unterstuetzt. Nutze benannte Captures wie $ARG oder "
                f"code_batch_refactor (Regex + $1). Nichts geschrieben."
            )
        if name in declared_single:
            continue
        if name in declared:
            return (
                f"'{shown}' greift auf einen Mehrfach-Capture aus dem Pattern zu "
                f"(dort steht '$$${name}'). Der Rewrite-Pfad interpoliert nur Einzel-Captures "
                f"— nutze '$NAME' im Pattern oder code_batch_refactor. Nichts geschrieben."
            )
        return (
            f"'{shown}' steht nicht im Pattern — der Platzhalter bliebe woertlich "
            f"in der Datei stehen. Nichts geschrieben. (Fuer ein woertliches "
            f"Dollar-Zeichen schreibe '\\$', z. B. '\\$HOME'.)"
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


def _select_outermost(matches) -> tuple:
    """Indizes der aeussersten, nicht ueberlappenden Treffer (R45-A-01).

    ``_apply_refactor_changes`` setzt die Treffer rueckwaerts in ein Zeilen-Array.
    Ueberlappen sich zwei Treffer (``foo(foo(1))``), zeigte der ``er``-Index des
    aeusseren nach der inneren Ersetzung hinter das Dateiende; ``lines_out[sr:er+1]``
    schluckte dann Folgezeilen und meldete trotzdem ``status ok`` (Datenverlust).

    Rueckgabe ``(keep, skipped)``: ``keep`` sind die aufsteigenden Indizes der
    anzuwendenden Treffer, bei gleichem Start gewinnt der laengere.
    """
    spans = []
    for match in matches:
        rng = match.range()
        spans.append((rng.start.line, rng.start.column, rng.end.line, rng.end.column))
    order = sorted(
        range(len(spans)),
        key=lambda i: (spans[i][0], spans[i][1], -spans[i][2], -spans[i][3]),
    )
    keep = []
    last_end = (-1, -1)
    for i in order:
        if (spans[i][0], spans[i][1]) < last_end:
            continue
        keep.append(i)
        last_end = (spans[i][2], spans[i][3])
    return keep, len(spans) - len(keep)


def _apply_refactor_changes(changes, matches, source_lines, target, dry_run, *, encoding="utf-8", newline=None):
    """Apply refactor changes. Returns bool or error dict.

    ``encoding`` kommt aus :func:`._offsets.read_source`; vorher schrieb dieser
    Pfad immer UTF-8 und machte aus einer latin-1-Datei still U+FFFD (R10-1).

    ``newline`` (R54-01): ``source_lines`` sind bereits LF-normalisiert; das
    Ergebnis wird auf dieses Zeilenende gebracht. ``None`` = Altverhalten fuer
    gemischte Dateien und direkte Aufrufer.
    """
    if not changes:
        return False
    # R45-A-01: nur aeusserste, nicht ueberlappende Treffer anwenden — und genau
    # diese Zahl nach aussen melden (vorher: 2 gemeldet, 1 angewandt).
    _keep, _nested = _select_outermost(matches)
    denied = guard_write(target)
    if denied:
        return {"error": denied, "match_count": len(_keep)}
    try:
        lines_out = source_lines[:]
        if newline is not None:
            # Normalisierter Modus: Zeilen sind LF; Endkonvertierung unten.
            _nl = "\n"
            _normalized = True
        else:
            _normalized = False
            # R41-A8: ein mehrzeiliger Rewrite brachte LF in eine CRLF-Datei und
            # erzeugte gemischte Zeilenenden. In ``split("\n")`` traegt jede Zeile
            # der Datei ihr ``\r`` selbst — nur das Replacement muss mitziehen.
            _nl = "\r\n" if any(line.endswith("\r") for line in source_lines[:5]) else "\n"
        for _i in reversed(_keep):
            change, match = changes[_i], matches[_i]
            rng = match.range()
            sr, sc = rng.start.line, rng.start.column
            er, ec = rng.end.line, rng.end.column
            replacement = change["replacement"]
            if _normalized:
                replacement = replacement.replace("\r\n", "\n").replace("\r", "\n")
            elif _nl == "\r\n":
                replacement = replacement.replace("\r\n", "\n").replace("\n", "\r\n")
            first = lines_out[sr][:sc] + replacement
            last = lines_out[er][ec:] if er < len(lines_out) else ""
            lines_out[sr:er + 1] = [first + last]
        candidate = "\n".join(lines_out)
        if _normalized and newline != "\n":
            candidate = candidate.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)
        # R43-P2-11: derselbe Nachlauf wie in code_replace_body. Vorher schrieb
        # dieser Pfad das Rewrite ungeprueft: ``return $A +`` machte aus drei
        # Dateien ``return x + 1 +`` und meldete ``status ok``.
        from .._write_gate import encode_for_gate, syntax_problem

        _gate_bytes = encode_for_gate(candidate, encoding)
        # R44-10: die Datei steht noch im Vorher-Zustand (write_source kommt
        # erst danach) — war sie vorher schon kaputt, blockiert das Gate nicht.
        try:
            _original_bytes = target.read_bytes()
        except OSError:
            _original_bytes = None
        _problem = (
            syntax_problem(_gate_bytes, str(target), original=_original_bytes)
            if _gate_bytes is not None else None
        )
        if _problem:
            return {
                "error": (
                    f"Refused, result would not parse ({_problem}). The rewrite would have "
                    f"produced broken code in {target} — nothing was written."
                ),
                "match_count": len(_keep),
                "would_write": False,
            }
        if dry_run:
            # R44-04: der Dry-Run war keine Vorschau des Apply — das Gate lief
            # nur beim Schreiben. Ein Rewrite, der Code bricht, kam als "ok"
            # zurueck und wurde erst beim Apply abgelehnt. Jetzt wird derselbe
            # Kandidat gebaut und geprueft; `preview` zeigt, was geschrieben
            # wuerde.
            out = {"would_write": True, "match_count": len(_keep)}
            if len(candidate) <= 20000:
                out["preview"] = candidate
            else:
                out["preview_truncated"] = True
                out["preview_bytes"] = len(candidate.encode("utf-8", "replace"))
            return out
        write_source(target, candidate, encoding)
        return True
    except Exception as e:
        return {"error": f"Failed to apply: {e}", "match_count": len(changes)}


__all__ = [
    "_check_ast_grep_reqs",
    "_ast_grep_rewrite",
    "_rewrite_placeholder_problem",
    "_build_refactor_changes",
    "_apply_refactor_changes",
    "_select_outermost",
    "_AST_GREP_LANG_MAP",
    "resolve_ast_grep_language",
    "normalize_ast_grep_rule",
    "rule_pattern_text",
    "find_ast_grep_matches",
    "_AST_GREP_RULE_KEYS",
    "_AST_GREP_VAR_RE",
]
