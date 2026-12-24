"""tools/migration.py — YAML-based bulk pattern migration tool.

Applies multiple ast-grep patterns sequentially from a YAML config.
Each rule has: pattern + rewrite + optional file_glob + language.
Supports dry-run and per-rule status reporting.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .._fmt import fmt_err, fmt_ok
from .._logging import setup_logger as _setup_code_intel_logger
from .._offsets import read_source, write_source
from .._write_guard import guard_write, guard_write_in_root
from .ast_grep_dynamic import (
    dynamic_language_unavailable_reason,
    ensure_dynamic_languages,
)
from .pattern import (
    find_ast_grep_matches,
    normalize_ast_grep_rule,
    resolve_ast_grep_language,
)

logger = _setup_code_intel_logger(__name__)

__all__ = ["code_migration_tool", "CODE_MIGRATION_SCHEMA"]

#: ``$VAR`` / ``$$VAR`` — genau ein Knoten. ``get_match`` liefert ihn.
_META_SINGLE = re.compile(r"\$\$?([A-Z_][A-Z0-9_]*)")
#: ``$$$VAR`` — beliebig viele Knoten; von ``replace()`` nicht abgedeckt.
_META_MULTI = re.compile(r"\$\$\$([A-Z_][A-Z0-9_]*)")
#: Platzhalter, die ``_expand_rewrite`` nicht aufloest und die deshalb nicht
#: in der Datei landen duerfen (R53-02): ``$1``/``${X}``.
_LEFTOVER_META = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}|\$[0-9]+")
#: Placeholder fuer ein escaped ``\$`` im Rewrite (R53-10).
_DOLLAR_SENTINEL = "\x00code_intel_dollar\x00"

#: Verzeichnisse, die nie migriert werden.
_SKIP_DIRS = ("node_modules", ".git", "__pycache__", "build", "dist", ".venv", ".next")


def _file_newline(text: str) -> str:
    """Dominantes Zeilenende einer Datei (R53-09, R54-01).

    Ein mehrzeiliges Rewrite bringt ``\\n`` mit; in einer CRLF-Datei entstanden
    sonst gemischte Zeilenenden. Wie im Refactor-Fallback (``pattern.py``)
    wird das Rewrite auf das Dateiende umgesetzt. Erkennt auch CR-only.
    """
    from .._offsets import detect_newline_text

    return detect_newline_text(text)


def _expand_rewrite(template: str, match: Any) -> str:
    """Ersetzt ``$VAR``/``$$VAR`` im Rewrite durch den Treffertext.

    ``SgNode.replace()`` setzt seinen Text wörtlich ein — Metavariablen werden
    von der Bibliothek nicht expandiert. Ohne diesen Schritt landet ``$A``
    buchstäblich in der Datei (Syntaxfehler), während der Report Erfolg meldet.

    ``$$$VAR`` (Multi-Node) bleibt bewusst unsupported: der Knotenbereich ist
    in ast-grep-py nicht verlässlich abgrenzbar (bei einem Argument liefert
    ``get_multiple_matches`` den Klammer-Knoten). Lieber ein klarer Regel-Fehler
    als stiller Dateischaden.
    """
    multi = _META_MULTI.search(template)
    if multi:
        raise ValueError(f"$$${multi.group(1)} (multi-node) wird nicht unterstützt — bitte $VAR verwenden")

    # R53-10: ``\$`` ist ein literales Dollarzeichen (z.B. ``\\$HOME`` in einer
    # Shell-Zeile) — vor der Metavariablen-Ersetzung schuetzen.
    protected = template.replace("\\$", _DOLLAR_SENTINEL)

    def _sub(m: re.Match) -> str:
        name = m.group(1)
        node = match.get_match(name)
        if node is None:
            raise ValueError(f"Metavariable ${name} kommt im Treffer nicht vor")
        return node.text()

    expanded = _META_SINGLE.sub(_sub, protected)
    # R53-02: ``$1``/``${X}`` kennt ast-grep nicht — vorher landete der
    # Platzhalter woertlich in der Datei (in JS ist ``$1`` ein gueltiger
    # Identifier, das Syntax-Gate blieb gruen) und der Report meldete ok.
    leftover = _LEFTOVER_META.search(expanded)
    if leftover:
        raise ValueError(
            f"Platzhalter {leftover.group(0)!r} im Rewrite wird nicht unterstützt — "
            "nur benannte Metavariablen $NAME; ein literales Dollar als \\$ schreiben"
        )
    return expanded.replace(_DOLLAR_SENTINEL, "$")

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
CODE_MIGRATION_SCHEMA = {
    "name": "code_migration",
    "description": (
        "Apply YAML-based bulk pattern migrations across a codebase. "
        "Each rule defines a pattern (ast-grep meta-variable syntax) and its replacement. "
        "Supports dry-run mode (default: true) and per-rule status reporting."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Project root or directory to apply migrations to.",
            },
            "rules": {
                "type": "string",
                "description": (
                    "JSON-encoded list of migration rule dicts. Each rule has: "
                    "pattern (required), rewrite (required), "
                    "file_glob (optional, abgeleitet aus language bzw. dem Projekt), "
                    "language (optional, auto-detected), "
                    "name (optional rule name for reporting). "
                    "Example: '[{\"pattern\":\"old\",\"rewrite\":\"new\"}]'"
                ),
            },
            "rules_file": {
                "type": "string",
                "description": "Path to YAML file with rules (alternative to inline 'rules').",
            },
            "dry_run": {
                "type": "boolean",
                "description": "Preview changes without writing (default: true).",
                "default": True,
            },
        },
        # R33-B7: der Handler akzeptiert rules ODER rules_file. JSON-Schema
        # kann "eins von beiden" nicht in required ausdruecken — required=[rules]
        # zwang Schema-Clients zu einem Dummy-Argument.
        "required": ["path"],
        "anyOf": [{"required": ["rules"]}, {"required": ["rules_file"]}],
    },
}


# ---------------------------------------------------------------------------
# YAML file loader
# ---------------------------------------------------------------------------
#: Kanonische Endungen je Sprache — Grundlage fuer den abgeleiteten file_glob.
_LANG_PRIMARY_EXTS = {
    "python": [".py", ".pyi"],
    "javascript": [".js", ".jsx", ".mjs", ".cjs"],
    "typescript": [".ts", ".mts", ".cts"],
    "tsx": [".tsx"],
    "go": [".go"],
    "rust": [".rs"],
    "rattle": [".rt"],
    "java": [".java"],
    "c": [".c", ".h"],
    "cpp": [".cpp", ".cc", ".cxx", ".hpp"],
}


def _rule_globs(file_glob: str, language: str, target: Path) -> List[str]:
    """Globs fuer eine Regel (R42-P2).

    Ohne explizites ``file_glob`` stand vorher hart ``**/*.ts`` im Code: ein
    Python- oder Go-Projekt lief still leer (0 Treffer, ``status ok``). Jetzt
    entscheidet die Regel-Sprache, sonst die haeufigste Code-Endung im Baum.
    Leere Liste = nicht bestimmbar; der Aufrufer meldet das als Regel-Fehler,
    statt einen Null-Lauf als Erfolg zu verkaufen.
    """
    if file_glob:
        return [file_glob]

    if language and language in _LANG_PRIMARY_EXTS:
        return [f"**/*{ext}" for ext in _LANG_PRIMARY_EXTS[language]]

    from .base import _EXT_TO_LANG as _ext_map

    counts: Dict[str, int] = {}
    for path in target.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        ext = path.suffix.lower()
        if ext in _ext_map:
            counts[ext] = counts.get(ext, 0) + 1
    if not counts:
        return []

    common = max(counts, key=lambda e: counts[e])
    detected_lang = _ext_map[common]
    _ = detected_lang
    # R43-W4-P2-02: hier kamen nur die Endungen der MEHRHEITSSPRACHE zurueck.
    # In einem Baum mit a.py, b.py, c.js lief die Regel ohne ``language`` nur
    # auf Python — c.js blieb still unveraendert (status ok, skipped_files
    # leer, keine Warnung). Jetzt zaehlt jede Sprache, die im Baum vorkommt
    # (mit ihrer ganzen Endungsfamilie); die Sprache wird je Datei bestimmt.
    languages: List[str] = []
    for ext in counts:
        _lang = _ext_map.get(ext)
        if _lang and _lang not in languages:
            languages.append(_lang)
    globs: List[str] = []
    for _lang in languages:
        for ext in _LANG_PRIMARY_EXTS.get(_lang, []):
            candidate = f"**/*{ext}"
            if candidate not in globs:
                globs.append(candidate)
    if not globs:
        globs = [f"**/*{ext}" for ext in sorted(counts)]
    return sorted(globs)


def _load_rules_from_yaml(yaml_path: str) -> List[Dict]:
    """Load migration rules from a YAML file.

    YAML coerct unquotierte Skalare: ``pattern: 1`` wird ``int``,
    ``rewrite: true`` wird ``bool``. Ohne Normalisierung bricht der Lauf
    später mit ``TypeError: 'int' object is not subscriptable`` ab — ohne
    Regelindex, ohne Zeile (Runde-6-Befund 3f92c322). Deshalb: Textfelder als
    String erzwingen, ``None`` ablehnen, Fehler mit Regelindex melden.
    """
    path = Path(yaml_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Rules file not found: {yaml_path}")
    with open(path) as f:
        data = yaml.safe_load(f)
    if not data or "rules" not in data:
        raise ValueError("YAML file must contain a 'rules' list")

    raw_rules = data["rules"]
    if not isinstance(raw_rules, list):
        raise ValueError("'rules' muss eine Liste sein")

    rules: List[Dict] = []
    for index, rule in enumerate(raw_rules):
        if not isinstance(rule, dict):
            raise ValueError(f"Regel {index}: erwartet ein Mapping, bekam {type(rule).__name__}")
        normalized = dict(rule)
        for key in ("pattern", "rewrite", "file_glob", "language", "name"):
            if key not in normalized or normalized[key] is None:
                continue
            value = normalized[key]
            if isinstance(value, bool):
                # YAML liest unquotiertes `true` als Boolean. Für Such- und
                # Ersetzungstext ist die YAML-Schreibweise gemeint, nicht
                # Pythons "True" — sonst sucht ast-grep nach dem falschen Wort.
                normalized[key] = "true" if value else "false"
            else:
                normalized[key] = str(value)
        for key in ("pattern", "rewrite"):
            if not normalized.get(key):
                raise ValueError(f"Regel {index}: '{key}' fehlt oder ist leer")
        if not isinstance(normalized.get("file_glob", ""), str):
            raise ValueError(f"Regel {index}: 'file_glob' muss Text sein")
        rules.append(normalized)
    return rules


# ---------------------------------------------------------------------------
# Core tool function
# ---------------------------------------------------------------------------
def code_migration_tool(
    path: str,
    rules: Optional[List[Dict]] = None,
    rules_file: str = "",
    dry_run: bool = True,
) -> str:
    """Apply YAML-based bulk pattern migrations.

    Args:
        path: Project root or directory to apply migrations to.
        rules: Inline list of rule dicts (pattern + rewrite + optional params).
        rules_file: Path to YAML file with rules (alternative to inline 'rules').
        dry_run: When True (default), preview changes without writing.

    Returns:
        Formatted JSON with per-rule results (files_changed, total_matches, errors).
    """
    # Resolve rules
    if rules_file:
        try:
            resolved_rules = _load_rules_from_yaml(rules_file)
        except (FileNotFoundError, ValueError) as e:
            return fmt_err(str(e))
    elif rules is None:
        return fmt_err("Either 'rules' or 'rules_file' is required")
    elif not isinstance(rules, list):
        # R52-26: falscher Typ war bisher "Either rules or rules_file is required"
        # (None-Fallback im Handler) bzw. TypeError beim Iterieren.
        return fmt_err(
            f"'rules' must be a JSON array or list of rule objects "
            f"(got {type(rules).__name__})"
        )
    elif not rules:
        return fmt_err("Either 'rules' or 'rules_file' is required")
    else:
        resolved_rules = rules
    for _index, _rule in enumerate(resolved_rules):
        if not isinstance(_rule, dict):
            return fmt_err(
                f"Rule {_index + 1} must be an object (got {type(_rule).__name__})"
            )

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")
    # R41-A11: mit einem Dateipfad statt einem Verzeichnis lief rglob leer und
    # die Antwort war status ok mit 0 Treffern — ein stiller Null-Lauf.
    if not target.is_dir():
        return fmt_err(
            f"code_migration: target must be a directory (got file {target}). "
            "Use code_batch_refactor for a single file."
        )

    # Apply each rule
    results = []
    total_files_changed = 0
    total_matches = 0
    total_file_errors = 0
    errors = []
    skipped_symlinks: list = []
    # R42-P3-A8: Dateien, die nicht gelesen werden konnten (Rechte, Groesse,
    # Kodierung). Vorher nur im Debug-Log — der Report blieb "ok" mit 0 Fehlern.
    skipped_files: list = []
    backup_files: list = []
    total_rule_errors = 0

    for idx, rule in enumerate(resolved_rules):
        pattern = rule.get("pattern", "")
        rewrite = rule.get("rewrite", "")
        # R42-P2: hier stand hart "**/*.ts". In einem Python- oder Go-Projekt
        # lief code_migration damit still leer (0 Treffer, status ok). Ohne
        # file_glob wird der Glob jetzt aus der Regel-Sprache bzw. aus dem
        # Dateibaum abgeleitet; laesst sich nichts bestimmen, ist das ein Fehler.
        file_glob = rule.get("file_glob", "") or ""
        language = rule.get("language", "") or ""
        # R43-W4-P2-02: ohne language-Feld entscheidet die Endung JE DATEI.
        language_given = bool(language)
        rule_name = rule.get("name", f"rule-{idx + 1}")
        rule_obj = None
        if rule.get("rule") is not None:
            rule_obj, _rule_err = normalize_ast_grep_rule(rule.get("rule"))
            if _rule_err:
                errors.append(f"Rule '{rule_name}': {_rule_err}")
                continue
            if pattern:
                errors.append(
                    f"Rule '{rule_name}': pattern und rule schliessen sich aus."
                )
                continue

        # Typ und Form am Eingang pruefen: ein Absolute-Pfad oder ".." liess
        # ``rglob`` mit NotImplementedError abstuerzen und riss den Turn ab
        # (R7-23); ein Nicht-String loeste TypeError aus.
        if not isinstance(file_glob, str):
            errors.append(
                f"Rule '{rule_name}': file_glob must be a string."
            )
            continue
        if file_glob and (Path(file_glob).is_absolute() or ".." in Path(file_glob).parts):
            errors.append(
                f"Rule '{rule_name}': file_glob must stay inside the project "
                f"(got {file_glob!r})."
            )
            continue
        rule_globs = _rule_globs(file_glob, language, target)
        if not rule_globs and language:
            # Explizit genannte, unbekannte Sprache: Eingabefehler, nicht "nichts zu tun".
            errors.append(
                f"Rule '{rule_name}': unbekannte Sprache {language!r} — file_glob laesst sich "
                f"daraus nicht ableiten. Setze file_glob explizit."
            )
            continue
        # Ohne Sprache und ohne Code-Dateien im Baum ist ein Null-Lauf ehrlich:
        # es gibt nichts zu migrieren. ``rule_globs`` bleibt dann leer.
        # Die Dateiliste ist zugleich die Sprachquelle: ohne ``language`` leitete
        # ast-grep die Sprache vorher aus einem festen Kandidaten-Array ab und
        # parste Go-Dateien als TypeScript — 0 Treffer, status ok. Die Endung der
        # ersten Regel-Datei entscheidet jetzt.
        rule_files = {p for _glob in rule_globs for p in target.rglob(_glob)}
        if not language and rule_files:
            from .base import _EXT_TO_LANG as _ext_map

            # R43-W4-P2-02: nur noch fuer Report und Sprach-Ableitung je Datei.
            language = _ext_map.get(sorted(rule_files)[0].suffix.lower(), "")

        if not rewrite or (not pattern and rule_obj is None):
            errors.append(f"Rule '{rule_name}': missing pattern or rewrite")
            continue

        # Determine ast-grep language (je Datei im Loop; R43-W4-P2-02)
        _ = resolve_ast_grep_language(language) if language else None

        if os.environ.get("CODE_INTEL_NO_AST_GREP"):
            # R49-A-10: der Schalter wurde hier still ignoriert; migration hat
            # keinen Text-Fallback, also wird der Lauf ehrlich abgebrochen.
            errors.append(
                "CODE_INTEL_NO_AST_GREP is set, but code_migration has no text "
                "fallback — only code_batch_refactor does."
            )
            continue

        try:
            import ast_grep_py as sg
        except ImportError:
            errors.append("ast-grep-py not installed")
            continue
        ensure_dynamic_languages(sg)

        file_matches = 0
        file_changes = 0
        # R35-W9: Schreib-/Guard-Fehler je Datei zaehlen (vorher nur als Text
        # in rule_errors, ohne Wirkung auf status).
        file_errors = 0
        rule_errors = []

        # Scan files (mehrere Globs fuer eine Sprache, z. B. .js/.jsx/.mjs)
        for fpath in sorted(rule_files):
            # R53-27: Symlink-Check VOR der Root-Pruefung. Ein Link auf ein
            # Ziel ausserhalb des Roots landete vorher als "ausserhalb"
            # uebersprungen in results.errors, waehrend der Kopfbericht
            # errors=0/rule_error_count=0/status ok meldete. Jetzt zaehlt er
            # wie der andere Symlink-Zweig als skipped_symlinks.
            if fpath.is_symlink():
                skipped_symlinks.append(str(fpath))
                continue

            # file_glob kann aus dem Root ausbrechen ("../../*.py"). Solche
            # Treffer werden gemeldet, aber nie geschrieben (Bughunt R7-01).
            try:
                fpath.resolve().relative_to(target)
            except ValueError:
                rule_errors.append(
                    f"  {fpath}: liegt ausserhalb von {target} — uebersprungen"
                )
                total_rule_errors += 1
                continue

            # Skip excluded dirs
            parts = fpath.parts
            if any(p in parts for p in _SKIP_DIRS):
                continue

            try:
                source, source_encoding = read_source(fpath)
            except Exception as e:
                logger.debug("code_migration: reading %s: %s", fpath, e)
                skipped_files.append({
                    "file": str(fpath),
                    "reason": f"{type(e).__name__}: {e}",
                })
                continue

            # R43-W4-P2-02: Sprache je Datei. Vorher galt fuer den ganzen Lauf
            # die Sprache der ersten Regel-Datei; c.js fiel still heraus.
            from .base import _EXT_TO_LANG as _ext_lang_map

            file_lang = language if language_given else _ext_lang_map.get(
                fpath.suffix.lower(), ""
            )
            file_ag = resolve_ast_grep_language(file_lang) or ""
            if not file_ag:
                skipped_files.append({
                    "file": str(fpath),
                    "reason": (
                        f"Sprache fuer '{fpath.suffix}' nicht bestimmbar — "
                        f"language in der Regel setzen"
                    ),
                })
                continue

            _dyn_unavailable = dynamic_language_unavailable_reason(file_ag)
            if _dyn_unavailable:
                skipped_files.append({"file": str(fpath), "reason": _dyn_unavailable})
                continue

            try:
                root = sg.SgRoot(source, file_ag)
            except Exception:
                logger.debug("migration: SgRoot(%s) failed for %s", file_ag, fpath)
                rule_errors.append(f"  {fpath}: parse failed ({file_ag})")
                continue

            # R42-P3-A9: ``find_all`` stand ausserhalb jedes try. Ein
            # mehrdeutiges Muster (``cannot get matcher``) riss den Lauf nach
            # bereits geschriebenen Dateien ab, ohne Report.
            matches, match_error = find_ast_grep_matches(
                root.root(), pattern=pattern or None, rule=rule_obj
            )
            if match_error:
                _kind_err = "pattern rejected" if rule_obj is None else "rule rejected"
                rule_errors.append(f"  {fpath}: {_kind_err}: {match_error}")
                total_rule_errors += 1
                continue
            if not matches:
                continue

            # Rewrite je Treffer expandieren, dann alle Edits gemeinsam committen.
            # Vorher wurde m.replace() ohne commit_edits aufgerufen und das
            # unveränderte `source` geschrieben — Migration war ein stiller
            # No-op, der Erfolg meldete (Bughunt-Runde 5, F2).
            edits = []
            # R53-09: mehrzeiliges Rewrite mit LF in eine CRLF-Datei schrieb
            # gemischte Zeilenenden. Das dominante Dateiende gilt fuer den
            # gesamten Rewrite-Text.
            _nl = _file_newline(source)
            for m in reversed(matches):
                try:
                    _replacement = _expand_rewrite(rewrite, m)
                    if _nl != "\n":
                        _replacement = (
                            _replacement.replace("\r\n", "\n").replace("\r", "\n").replace("\n", _nl)
                        )
                    edits.append(m.replace(_replacement))
                    file_matches += 1
                except Exception as e:  # noqa: BLE001 — Bibliothek wirft beliebig
                    rule_errors.append(f"  {fpath}: rewrite failed: {e}")
                    # R43-P2 (B6): ein fehlgeschlagener Rewrite erhoehte keinen
                    # Zaehler — der Lauf sah aus wie "0 Treffer, alles ok".
                    total_rule_errors += 1
            if not edits:
                continue
            try:
                new_source = root.root().commit_edits(edits)
            except Exception as e:  # noqa: BLE001 — Bibliotheksfehler, Regel melden
                rule_errors.append(f"  {fpath}: commit failed: {e}")
                total_rule_errors += 1
                continue
            if new_source == source:
                continue

            if dry_run:
                # R44-04: Guard und Gate liefen nur beim Schreiben — der Dry-Run
                # meldete einen Regel-Lauf als ok, den der Apply abgelehnt
                # haette. Hier wird derselbe Kandidat geprueft, nur ohne Write.
                _denied_dry = guard_write(fpath) or guard_write_in_root(fpath, target)
                _problem_dry = None
                if not _denied_dry:
                    from .._write_gate import encode_for_gate as _efg, syntax_problem as _sp

                    _gb = _efg(new_source, source_encoding)
                    try:
                        _ob = fpath.read_bytes()
                    except OSError:
                        _ob = None
                    _problem_dry = _sp(_gb, str(fpath), file_ag, original=_ob) if _gb is not None else None
                if _denied_dry or _problem_dry:
                    # Hinweis, kein Fehler: im Dry-Run wurde nichts geschrieben,
                    # der Lauf bleibt "ok" — aber der Apply wuerde hier scheitern.
                    rule_errors.append(
                        f"  {fpath}: dry-run würde schreiben scheitern — "
                        + (_denied_dry or f"result would not parse ({_problem_dry})")
                    )
                continue
            if not dry_run:
                # Root-Grenze zusaetzlich zur Host-Policy (R7-01).
                _denied = guard_write(fpath) or guard_write_in_root(fpath, target)
                if _denied:
                    rule_errors.append(f"  {fpath}: {_denied}")
                    file_errors += 1
                    continue
                # R43-P2-11: Nachlauf-Gate wie in code_replace_body/refactor.
                # Vorher schrieb die Migration das Rewrite ungeprueft — eine
                # Regel mit ``return $A +`` zerlegte drei Dateien und der
                # Report sagte ``errors 0``.
                from .._write_gate import encode_for_gate, syntax_problem

                _gate_bytes = encode_for_gate(new_source, source_encoding)
                # R44-10: war die Datei vorher schon nicht parsebar, darf das
                # Gate die Reparatur nicht sperren.
                try:
                    _original_bytes = fpath.read_bytes()
                except OSError:
                    _original_bytes = None
                _problem = (
                    syntax_problem(_gate_bytes, str(fpath), file_ag, original=_original_bytes)
                    if _gate_bytes is not None else None
                )
                if _problem:
                    rule_errors.append(
                        f"  {fpath}: refused, result would not parse ({_problem})"
                    )
                    file_errors += 1
                    continue
                try:
                    # R32-A12: Migration sicherte vorher nichts. write_source
                    # legt die Kopie im Backup-Verzeichnis ab (nicht als .bak
                    # im Repo) und gibt den Pfad zurueck.
                    backup_path = write_source(fpath, new_source, source_encoding, backup=True)
                    if backup_path:
                        backup_files.append(backup_path)
                    file_changes += 1
                except Exception as e:
                    # R35-W9: ein Schreibfehler landete nur in `rule_errors` und
                    # der Report blieb `status: ok` mit `errors: 0`.
                    rule_errors.append(f"  {fpath}: write failed: {e}")
                    file_errors += 1

        total_matches += file_matches
        total_files_changed += file_changes
        total_file_errors += file_errors
        # R43-P2 (B5): ``pattern rejected`` wurde hier ein zweites Mal gezaehlt
        # (der Zweig oben erhoeht total_rule_errors bereits) — drei Fehler in
        # drei Dateien ergaben rule_error_count 6 bei errors 0.

        results.append({
            "rule": rule_name,
            "pattern": pattern[:60] if pattern else "<rule>",
            # R42-P2: sichtbar machen, mit welchem Glob die Regel gelaufen ist —
            # sonst ist ein Null-Lauf nicht von "falscher Glob" zu unterscheiden.
            "file_glob": rule_globs[0] if len(rule_globs) == 1 else list(rule_globs),
            "matches": file_matches,
            "files_changed": file_changes,
            "errors": rule_errors[:5],  # Cap error reporting
        })

    report = {
        "mode": "dry_run" if dry_run else "applied",
        # R35-W9: Schreibfehler je Datei sind Fehler, keine Randnotiz.
        "file_errors": total_file_errors,
        "path": str(target),
        "rules_processed": len(resolved_rules),
        "total_matches": total_matches,
        "total_files_changed": total_files_changed,
        "errors": len(errors),
        # Text mit ausgeben: vorher sah der Agent nur eine Zahl und konnte
        # den abgelehnten file_glob nicht korrigieren (R7-23).
        "error_messages": errors[:5],
        # R42-P3-A8: "nicht migriert, weil unlesbar" ist eine Aussage, die der
        # Aufrufer braucht — vorher fehlte sie komplett.
        "skipped_files": skipped_files[:10],
        "skipped_files_count": len(skipped_files),
        "rule_error_count": total_rule_errors,
        "skipped_symlinks": skipped_symlinks[:10],
        "skipped_symlinks_count": len(skipped_symlinks),
        "backup_files": backup_files[:10],
        "results": results,
    }

    # Inkonsistenz der Familie R9B-04: "status: ok" neben "errors: 3".
    if errors or total_file_errors or total_rule_errors or skipped_files:
        report["status"] = "partial"
    # R49-A-11: eine fehlende Pflicht-Abhaengigkeit ist kein "teilweise
    # gelungen" — der Lauf hat nichts getan. `partial` las sich wie ein Erfolg.
    if any("ast-grep-py not installed" in str(e) or "CODE_INTEL_NO_AST_GREP" in str(e) for e in errors):
        if not results:
            report["status"] = "error"
            report["error"] = "; ".join(str(e) for e in errors)
            report["hint"] = (
                "Nothing was migrated. Install ast-grep-py (or unset "
                "CODE_INTEL_NO_AST_GREP) and run again."
            )

    return fmt_ok(report)


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------
def _handle_code_migration(args: dict, **kw: Any) -> str:
    """Handler for code_migration tool."""
    import json as _json

    from ..code_tools import code_migration_tool as _real
    rules = args.get("rules", "")
    if isinstance(rules, str):
        if rules.strip():
            try:
                parsed = _json.loads(rules)
                if isinstance(parsed, list):
                    args["rules"] = parsed
                else:
                    return fmt_err(
                        "'rules' must be a JSON array or list of rule objects"
                    )
            except _json.JSONDecodeError as e:
                return fmt_err(f"Invalid JSON in 'rules': {e}")
        else:
            args["rules"] = None
    elif isinstance(rules, list):
        args["rules"] = rules
    elif rules is None:
        args["rules"] = None
    else:
        # R52-26: falscher Typ wurde still zu None und endete als
        # "Either rules or rules_file is required" (Pflichtfeld fehlt).
        return fmt_err(
            f"'rules' must be a JSON array or list of rule objects "
            f"(got {type(rules).__name__})"
        )
    return _real(
        path=args.get("path", "."),
        rules=args.get("rules") if isinstance(args.get("rules"), list) else None,
        rules_file=args.get("rules_file", ""),
        dry_run=args.get("dry_run", True),
    )
