"""Extracted from code_tools.py — refactor_extractor."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .._dep_hint import install_hint
from .._fmt import fmt_err, fmt_ok
from .._logging import setup_logger as _setup_code_intel_logger
from .._offsets import read_source
from .._write_guard import reject_symlink_target
from .base import (
    _EXT_TO_LANG,
    detect_language,
)
from .ast_grep_dynamic import (
    dynamic_language_unavailable_reason,
    ensure_dynamic_languages,
)
from .pattern import (
    _apply_refactor_changes,
    _build_refactor_changes,
    _rewrite_placeholder_problem,
    _select_outermost,
    find_ast_grep_matches,
    normalize_ast_grep_rule,
    resolve_ast_grep_language,
    rule_pattern_text,
)

logger = _setup_code_intel_logger(__name__)

def _code_refactor_single_file(
    target: Path,
    pattern: Optional[str],
    rewrite: str,
    lang_key: str,
    dry_run: bool,
    context_lines: int,
    rule: Optional[dict] = None,
) -> dict:
    """Run ast-grep on a single file. Returns result dict (never raises)."""
    rule_meta = {"rule": rule} if rule is not None else {}
    ag_lang = resolve_ast_grep_language(lang_key)
    if ag_lang is None:
        return {"path": str(target), "language": lang_key, "error": f"ast-grep does not support {lang_key}"}

    if os.environ.get("CODE_INTEL_NO_AST_GREP"):
        # R49-A-10: der Schalter galt bisher nur fuer code_batch_refactor und
        # wurde hier still ignoriert — obwohl es keinen Text-Fallback gibt.
        return {
            "path": str(target),
            "language": lang_key,
            "error": (
                "CODE_INTEL_NO_AST_GREP is set, but code_refactor has no text "
                "fallback — only code_batch_refactor does. Unset it to use ast-grep."
            ),
        }

    try:
        import ast_grep_py as sg
    except ImportError:
        return {"path": str(target), "error": f"ast-grep-py not installed. {install_hint()}"}

    _unavailable = dynamic_language_unavailable_reason(ag_lang)
    if _unavailable:
        return {"path": str(target), "language": lang_key, "error": _unavailable}
    ensure_dynamic_languages(sg)

    try:
        source, source_encoding = read_source(target)
    except (OSError, UnicodeError) as e:
        # R41-P1-04: stand ausserhalb des try, obwohl der Docstring "never
        # raises" behauptet — eine unlesbare Datei brach den ganzen
        # Verzeichnis-Lauf ab, nachdem andere Dateien schon geschrieben waren.
        return {"path": str(target), "language": lang_key,
                "error": f"Could not read {target.name}: {e}"}
    from .._offsets import detect_newline_text as _detect_nl_text

    # R54-01: ast-grep/tree-sitter trennt Zeilen nur an \n. Bei einheitlichem
    # CR-only- oder CRLF-Dateiende wird fuer den Lauf auf LF normalisiert und
    # das Ergebnis beim Schreiben zurueckgewandelt; gemischte Dateien laufen
    # wie bisher durch den Altpfad (newline=None).
    _crlf = source.count("\r\n")
    _lf = source.count("\n") - _crlf
    _cr = source.count("\r") - _crlf
    if sum(1 for c in (_crlf, _lf, _cr) if c) <= 1:
        _source_nl = _detect_nl_text(source)
        work_source = (
            source.replace("\r\n", "\n").replace("\r", "\n")
            if _source_nl != "\n" else source
        )
    else:
        _source_nl = None
        work_source = source
    source_lines = work_source.split("\n")

    try:
        root = sg.SgRoot(work_source, ag_lang)
    except Exception as e:
        return {"path": str(target), "language": lang_key, "error": f"Failed to parse source: {e}"}

    matches, match_error = find_ast_grep_matches(root.root(), pattern=pattern, rule=rule)
    if match_error:
        return {"path": str(target), "language": lang_key, "error": match_error}

    if not matches:
        return {
            "path": str(target),
            "language": lang_key,
            "pattern": pattern,
            **rule_meta,
            "match_count": 0,
            "changes": [],
        }

    _vars_source = pattern or rule_pattern_text(rule)
    changes = _build_refactor_changes(matches, source_lines, _vars_source, rewrite, context_lines)
    # R45-A-01: verschachtelte Treffer ueberlappen sich; angewandt wird nur die
    # aeusserste Menge. Die Antwort nennt die wirksamen Aenderungen und macht den
    # Rest als `nested_skipped` sichtbar (vorher: 2 gemeldet, 1 angewandt, ohne Hinweis).
    _keep, _nested_skipped = _select_outermost(matches)
    _applied_changes = [changes[i] for i in _keep]
    _counts: dict = {"match_count": len(_applied_changes), "matches_found": len(changes)}
    if _nested_skipped:
        _counts["nested_skipped"] = _nested_skipped
    # R45-B-02: in einer Datei, die schon vor dem Edit nicht parste, prueft das
    # Gate bewusst nicht (Reparaturpfad). Der Vorbehalt gehoert in die Antwort,
    # sonst ist eine Verschlechterung unsichtbar.
    from .._write_gate import encode_for_gate as _encode_gate, gate_skipped_reason

    _gate_skip = gate_skipped_reason(
        _encode_gate(source, source_encoding), str(target), lang_key
    )
    if _gate_skip:
        _counts["gate_skipped"] = _gate_skip
        # Der Vorbehalt ist kein voller Erfolg: status bleibt sichtbar.
        _counts.setdefault("status", "partial")
    applied = _apply_refactor_changes(
        changes, matches, source_lines, target, dry_run, encoding=source_encoding,
        newline=_source_nl,
    )
    if isinstance(applied, dict):
        # R44-04: im Dry-Run liefert _apply_refactor_changes jetzt eine
        # Vorschau (`would_write`/`preview`) statt False. Die Antwort behaelt
        # die gewohnte Struktur (changes/match_count) — nur ohne Write.
        if "would_write" in applied:
            base = {
                "path": str(target),
                "language": lang_key,
                "pattern": pattern,
                **rule_meta,
                "rewrite": rewrite,
                "dry_run": dry_run,
                **_counts,
                "applied": False,
                "changes": _applied_changes,
            }
            base.update(applied)
            return base
        # R41-P1-03: die Fehlerdicts aus _apply_refactor_changes (Guard,
        # Exception) tragen kein "path"; die Verzeichnis-Summary griff mit
        # r["path"] zu und warf KeyError, nachdem schon geschrieben war.
        return {"path": str(target), "language": lang_key, **applied}

    # Apply changes if not dry-run
    return {
        "path": str(target),
        "language": lang_key,
        "pattern": pattern,
        **rule_meta,
        "rewrite": rewrite,
        "dry_run": dry_run,
        **_counts,
        "applied": applied,
        "changes": _applied_changes,
    }


def _code_refactor_directory(
    target: Path,
    pattern: Optional[str],
    rewrite: str,
    language: Optional[str],
    dry_run: bool,
    context_lines: int,
    file_glob: Optional[str] = None,
    rule: Optional[dict] = None,
) -> str:
    """Recursively refactor files in a directory."""
    files_scanned = 0
    files_changed = 0
    total_matches = 0
    errors = []
    file_results = []

    # Collect files — grouped by language key for efficiency
    ext_lang_map = {}
    for ext, lang in _EXT_TO_LANG.items():
        ext_lang_map.setdefault(lang, []).append(f"*{ext}")

    if file_glob:
        # Drei Formen, die alle vorkommen (R10-20):
        #   "**/*.py"/"*.service.ts"  vollstaendig  -> direkt
        #   "*.service"               Praefix ohne Endung -> + bekannte Endungen
        #   "py"                      nackte Endung  -> "*.py"
        # Vorher wurde immer glob_pat angehaengt: aus "**/*.py" wurde "**/*.py.py"
        # (0 Dateien, status ok), und "*.service" mehrfach je Sprache gezaehlt.
        known = set(_EXT_TO_LANG)
        last = "." + file_glob.rsplit(".", 1)[-1] if "." in file_glob else ""
        if last and last in known:
            patterns = [file_glob]                    # "**/*.py", "*.service.ts"
        else:
            patterns = [file_glob + ext for ext in sorted(known)]   # "*.service", "*test"
            if "." not in file_glob and ("." + file_glob) in known:
                patterns.append(f"*.{file_glob}")     # "py"

        found = sorted({
            f for pat in patterns for f in target.rglob(pat) if f.is_file()
        })
        for f in found:
            lang_key = _EXT_TO_LANG.get(f.suffix)
            if lang_key is None or resolve_ast_grep_language(lang_key) is None:
                continue
            if language and lang_key != language:
                continue  # R10-21: language wirkt jetzt auch im Verzeichnis-Modus
            result = _code_refactor_single_file(
                f, pattern, rewrite, lang_key, dry_run, context_lines, rule,
            )
            files_scanned += 1
            file_results.append(result)
    else:
        for lang_key, globs in ext_lang_map.items():
            ag_lang = resolve_ast_grep_language(lang_key)
            if ag_lang is None:
                continue  # Skip languages ast-grep doesn't support
            if language and lang_key != language:
                continue  # R10-21: language wirkt jetzt auch im Verzeichnis-Modus
            for glob_pat in globs:
                for f in sorted(target.rglob(glob_pat)):
                    if f.is_file():
                        result = _code_refactor_single_file(
                            f, pattern, rewrite, lang_key, dry_run, context_lines, rule,
                        )
                        files_scanned += 1
                        file_results.append(result)

    # Summarize results
    for r in file_results:
        if "error" in r:
            errors.append({"path": r.get("path") or str(target), "error": r["error"]})
        else:
            # R49-A-09: der Zaehler je Datei stand fest auf 0, auch wenn
            # `changes` Treffer listete — die Summe oben war richtig, die
            # Einzelzeile widersprach ihr.
            mc = r.get("match_count") or len(r.get("changes") or [])
            total_matches += mc
            if mc > 0:
                files_changed += 1

    payload = {
        "path": str(target),
        "pattern": pattern,
        **({"rule": rule} if rule is not None else {}),
        "rewrite": rewrite,
        "dry_run": dry_run,
        "files_scanned": files_scanned,
        "files_changed": files_changed,
        "match_count": total_matches,
        "errors": len(errors),
        "results": file_results,
    }
    # "status: ok" neben "errors: 2" war ein leerer Erfolg (R9B-04).
    if errors:
        payload["status"] = "partial"
        payload["error_details"] = errors[:5]
        # R52-17: fehlende Abhaengigkeit oder gesetzter Schalter ist kein
        # "teilweise gelungen" — wie Einzeldatei/migration ist das ein error.
        _dep_msgs = [
            str(e.get("error", ""))
            for e in errors
            if "ast-grep-py not installed" in str(e.get("error", ""))
            or "CODE_INTEL_NO_AST_GREP" in str(e.get("error", ""))
        ]
        if _dep_msgs and len(_dep_msgs) == len(errors) == len(file_results):
            payload["status"] = "error"
            _unique_msgs = list(dict.fromkeys(_dep_msgs))
            payload["error"] = (
                _unique_msgs[0] if len(_unique_msgs) == 1 else "; ".join(_unique_msgs)
            )
            payload["hint"] = (
                "Nothing was migrated. Install ast-grep-py (or unset "
                "CODE_INTEL_NO_AST_GREP) and run again."
            )
    return fmt_ok(payload)


def code_refactor_tool(
    path: str,
    pattern: Optional[str] = None,
    rewrite: str = "",
    language: Optional[str] = None,
    dry_run: bool = True,
    context_lines: int = 1,
    file_glob: Optional[str] = None,
    rule: Optional[dict] = None,
) -> str:
    """Structural search and replace using ast-grep.

    Matches AST patterns (not text) and replaces them. Dry-run by default.
    Supports ast-grep meta variables: $NAME for single nodes, $$BODY for multiple nodes.
    Supports both files and directories (recursive scan across supported languages).
    """
    raw_target = Path(path).expanduser()
    # R41-P1-02: ``resolve()`` loeste den Symlink auf, bevor _offsets.write_source
    # ihn sehen konnte — der Guard greift nur auf dem Pfad, der noch der Symlink
    # ist. Damit schrieb diese Op als einzige ausserhalb des Baums.
    # Verzeichnisse bleiben erlaubt: ein Symlink auf ein Projektverzeichnis ist
    # die Arbeitswurzel, kein Schreibziel (die Dateien darin prueft write_source).
    if not raw_target.is_dir():
        _denied = reject_symlink_target(raw_target)
        if _denied:
            return fmt_err(_denied)
    target = raw_target.resolve()

    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    # R42-P1-01: Platzhalter, die der Rewrite nicht aufloesen kann ($$$BODY, $1,
    # $TIppfehler), landeten vorher woertlich in der Datei — bei $$$BODY war der
    # ganze Funktionsrumpf weg, bei $1 das Argument. Absage vor jedem Schreiben.
    rule_obj = None
    if rule is not None:
        rule_obj, rule_error = normalize_ast_grep_rule(rule)
        if rule_error:
            return fmt_err(rule_error)
        if pattern:
            return fmt_err("code_refactor: entweder pattern oder rule angeben, nicht beides.")
    elif not pattern:
        return fmt_err("code_refactor: pattern oder rule ist erforderlich.")
    _vars_source = pattern or rule_pattern_text(rule_obj)
    _placeholder_problem = _rewrite_placeholder_problem(_vars_source, rewrite)
    if _placeholder_problem:
        return fmt_err(_placeholder_problem)

    if target.is_dir():
        if language:
            # Language override with directory — warn but proceed (applied per-file)
            pass
        return _code_refactor_directory(
            target, pattern, rewrite, language, dry_run, context_lines, file_glob, rule_obj,
        )

    # Single file path
    lang_key = detect_language(str(target), language)
    if lang_key is None:
        return fmt_err(f"Unsupported language for '{path}'. "
                f"Supported: {', '.join(sorted(set(_EXT_TO_LANG.values())))}"
            )

    result = _code_refactor_single_file(
        target, pattern, rewrite, lang_key, dry_run, context_lines, rule_obj
    )
    # R41-A9: Fehlerdicts (Guard, Encode, Parse) kamen durch ``fmt_ok`` heraus —
    # ein nicht schreibbarer Rumpf sah aus wie ein Erfolg mit 0 Aenderungen.
    if isinstance(result, dict) and result.get("error"):
        return fmt_err(str(result["error"]))
    return fmt_ok(result)


CODE_REFACTOR_SCHEMA = {
    "name": "code_refactor",
    "description": (
        "AST-aware structural search and replace — matches code by syntax tree structure, "
        "not raw text. Use this INSTEAD of patch when doing bulk refactoring across files or directories "
        "(rename patterns, wrap functions, add parameters, change decorators, etc.). "
        "Supports meta variables: $NAME for single nodes, $$BODY for multi-node captures. "
        "DRY-RUN by default — set dry_run=false to apply. "
        "Supports both files and directories (recursive scan across all supported languages). "
        "Supports Python, TypeScript, TSX, JavaScript, Rust, Go, Java, C, C++."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "pattern": {"type": "string", "description": "ast-grep pattern (e.g. 'console.log($ARG)', 'def $NAME($ARG)')"},
            "rule": {
                "type": "object",
                "description": "ast-grep rule object instead of pattern (kind/has/inside/regex/all/any/not)",
            },
            "rewrite": {"type": "string", "description": "Replacement template with meta variables (e.g. 'console.info($ARG)')"},
            "language": {"type": "string", "description": "Override language auto-detection (single file only)"},
            "dry_run": {"type": "boolean", "description": "Preview changes without writing (default: true)"},
            "context_lines": {"type": "integer", "description": "Lines of context around each match (default: 1)"},
            "file_glob": {"type": "string", "description": "Filter files by glob pattern in directory mode (e.g. '*.service.ts', '*_test.py')"},
        },
        "required": ["path", "rewrite"],
    },
}


def _handle_code_refactor(args, **kw):
    return code_refactor_tool(
        path=args.get("path", ""),
        pattern=args.get("pattern", ""),
        rewrite=args.get("rewrite", ""),
        language=args.get("language"),
        dry_run=args.get("dry_run", True),
        context_lines=args.get("context_lines", 1),
        file_glob=args.get("file_glob"),
        rule=args.get("rule"),
    )


# ---------------------------------------------------------------------------
# Composite tools — code_capsule (one-shot symbol summary)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# code_explain_tool — Structured symbol explanation
