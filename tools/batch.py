"""tools/batch.py — Bulk refactoring via ast-grep across multiple files.

Tools in this module:
    - code_batch_refactor: Apply ast-grep patterns across many files with
      dry-run, preview, and apply modes.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .._fmt import fmt_err, fmt_ok
from .._logging import setup_logger as _setup_code_intel_logger
from .._offsets import backup_file, read_source, write_source
from .._write_guard import guard_write, guard_write_in_root, reject_symlink_target
from .._limits import is_too_large
from .ast_grep_dynamic import (
    custom_language_cli_args,
    dynamic_language_unavailable_reason,
)

logger = _setup_code_intel_logger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _snapshot_files(file_results: Any) -> dict:
    """Inhalt der Write-Kandidaten vor dem ast-grep-Lauf merken (R35-W1).

    R36-03: War eine Datei schon vorher nicht lesbar, wurde sie uebersprungen und
    konnte danach nie als geaendert erkannt werden — obwohl der Lauf sie
    theoretisch schreiben kann (nur Schreibrecht, kein Leserecht). Solche
    Kandidaten werden mit ``None`` als "Zustand unbekannt" vermerkt.
    """
    state: dict = {}
    for entry in file_results or []:
        if not isinstance(entry, dict):
            continue
        candidate = entry.get("path", "")
        if not candidate:
            continue
        try:
            state[candidate] = Path(candidate).read_bytes()
        except FileNotFoundError:
            # Existierte vorher nicht — kein Kandidat, nichts zu vergleichen.
            continue
        except OSError:
            # Existiert, ist aber nicht lesbar: Zustand unbekannt, nicht "leer".
            state[candidate] = None
    return state


def _files_changed_since(state: dict) -> list:
    """Kandidaten, deren Inhalt sich seit *state* geaendert hat (R35-W1).

    R36-03: ein ``OSError`` hiess vorher "unveraendert" — eine im Lauf
    geloeschte Datei war damit unsichtbar, und ein unbekannter Vorher-Zustand
    (``None``) galt als gleich. Beides wird jetzt als Aenderung gemeldet: die
    Antwort darf nicht "nichts passiert" behaupten, wo sie es nicht weiss.
    """
    changed = []
    for candidate, before in (state or {}).items():
        try:
            after = Path(candidate).read_bytes()
        except OSError:
            changed.append(candidate)
            continue
        if before is None or after != before:
            changed.append(candidate)
    return changed


def _find_ast_grep() -> Optional[str]:
    """ast-grep-CLI auf PATH — geprüft am Versionsausdruck.

    ``shutil.which("sg")`` allein reicht nicht: auf Debian/Ubuntu ist
    ``/usr/bin/sg`` das setgid-Werkzeug aus util-linux. Es antwortet auf
    ``--version`` mit rc=0 und wurde bisher als ast-grep verwendet — der Scan
    scheiterte danach still und der Aufruf meldete „success" mit 0 Treffern
    (Bughunt-Runde 5, F4).

    ``CODE_INTEL_NO_AST_GREP=1`` erzwingt den Text-Fallback. Den braucht, wer
    Dateien ausserhalb von UTF-8 bearbeiten will — der AST-Pfad ueberspringt
    sie (R11-11). Ein Prozess-Schalter statt eines Monkeypatch-Attributs, weil
    der Patch unter xdist nicht zuverlaessig greift (R11-12).
    """
    if os.environ.get("CODE_INTEL_NO_AST_GREP"):
        return None
    candidates: List[str] = []
    for name in ("ast-grep", "sg"):
        exe = shutil.which(name)
        if exe and exe not in candidates:
            candidates.append(exe)
    for exe in candidates:
        try:
            result = subprocess.run(
                [exe, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as e:
            logger.debug("_find_ast_grep: %s unbrauchbar: %s", exe, e)
            continue
        banner = f"{result.stdout or ''}{result.stderr or ''}".lower()
        if result.returncode == 0 and "ast-grep" in banner:
            return exe
        logger.debug("_find_ast_grep: %s ist kein ast-grep (%s)", exe, banner.strip()[:60])
    return None


def _inline_rule_yaml(rule: dict, language: str, fix: Optional[str] = None) -> str:
    """Baut den YAML-Text fuer ``ast-grep scan --inline-rules``."""
    import yaml

    doc: Dict[str, Any] = {
        "id": "code-intel-rule",
        "language": language,
        "severity": "info",
        "message": "code_intel rule",
        "rule": rule,
    }
    if fix is not None:
        doc["fix"] = fix
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def _ast_grep_scan(
    sg_path: str,
    directory: str,
    pattern: str,
    file_glob: str,
    language: str,
    rule: Optional[dict] = None,
    rule_language: Optional[str] = None,
) -> Optional[List[Dict[str, Any]]]:
    """Sucht mit der ast-grep-CLI und gruppiert die Treffer nach Datei.

    Liefert ``[{"path": …, "matches": [{"line": …, "old": …}]}]`` oder ``None``
    bei einem Fehler. Ein Fehler wird bewusst NICHT als leere Trefferliste
    gemeldet — sonst kann der Aufrufer den Write-Guard nicht anwenden
    (Bughunt-Runde 5, F5).

    ``ast-grep scan`` akzeptiert ``--pattern`` nicht (das Subkommando ist fuer
    Regeldateien); die Einmal-Suche laeuft ueber ``run``. Mit ``--json`` gibt
    ast-grep eine flache Trefferliste zurueck, nicht Datei-Gruppen.

    Custom Languages (rattle) brauchen ``-c <sgconfig.yml>``; die Library
    kommt aus ``.ast_grep_dynamic``. Fehlt sie, ist das kein „keine Treffer",
    sondern ein Fehler (``None``).
    """
    _unavailable = dynamic_language_unavailable_reason(language)
    if _unavailable:
        logger.warning("ast-grep scan: %s", _unavailable)
        return None

    if rule is not None:
        inline = _inline_rule_yaml(rule, rule_language or language)
        cmd = [
            sg_path, "scan",
            "--inline-rules", inline,
            "--globs", file_glob,
            *custom_language_cli_args(sg_path, rule_language or language),
            "--json=compact",
            directory,
        ]
    else:
        cmd = [
            sg_path, "run",
            "--pattern", pattern,
            "--globs", file_glob,
            "--lang", language,
            *custom_language_cli_args(sg_path, language),
            "--json=compact",
            directory,
        ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        logger.warning("ast-grep scan failed: %s", e)
        return None

    if result.returncode not in (0, 1):
        # 1 ist bei ast-grep „keine Treffer", nicht „Fehler".
        logger.warning(
            "ast-grep scan failed (rc=%s): %s",
            result.returncode,
            (result.stderr or "").strip()[:200],
        )
        return None

    raw = (result.stdout or "").strip()
    if result.returncode == 1 or not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        logger.warning("ast-grep scan: unlesbares JSON (%s)", e)
        return None
    if not isinstance(data, list):
        logger.warning("ast-grep scan: unerwartetes Format %s", type(data).__name__)
        return None

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for match in data:
        if not isinstance(match, dict):
            continue
        fpath = match.get("file") or match.get("path") or ""
        if not fpath:
            continue
        start = (match.get("range") or {}).get("start") or {}
        line = start.get("line", 0)
        grouped.setdefault(fpath, []).append({
            "line": int(line) + 1 if isinstance(line, int) else 0,
            "old": match.get("text", ""),
        })
    return [{"path": p, "matches": ms} for p, ms in grouped.items()]


def _snapshot_bytes(paths) -> dict:
    """Bytes der Kandidaten vor dem ast-grep-Lauf (R43-P2-11).

    ast-grep schreibt selbst und prueft nicht, ob das Ergebnis noch parst.
    Ohne diese Kopie laesst sich ein kaputter Rewrite nicht zuruecknehmen.
    Gedeckelt (Einzeldatei 5 MB, gesamt 64 MB), damit ein Riesenbaum nicht den
    Speicher fuellt — was nicht im Snapshot steht, wird nicht zurueckgerollt.
    """
    from .._limits import MAX_FILE_BYTES

    snap: dict = {}
    total = 0
    for item in paths or []:
        fp = item.get("path") if isinstance(item, dict) else str(item)
        if not fp:
            continue
        try:
            p = Path(fp)
            if not p.is_file():
                continue
            size = p.stat().st_size
            if size > MAX_FILE_BYTES or total + size > 64 * 1024 * 1024:
                continue
            snap[str(p)] = p.read_bytes()
            total += size
        except OSError:
            continue
    return snap


def _restore_uniform_line_endings(pre_bytes: dict) -> None:
    """Stellt nach dem ast-grep-CLI-Lauf das einheitliche Zeilenende her (R53-09).

    Die CLI setzt das Rewrite-Template woertlich ein: ein mehrzeiliges Rewrite
    mit LF brachte in einer CRLF-Datei gemischte Zeilenenden. Dateien mit
    einheitlichem Enden werden wieder auf dieses Ending gebracht; gemischte
    Originale bleiben unangetastet.
    """
    for fp, old in (pre_bytes or {}).items():
        try:
            p = Path(fp)
            now = p.read_bytes()
        except OSError:
            continue
        if now == old:
            continue
        # R54-01: auch CR-only ist ein einheitliches Zeilenende.
        old_without_crlf = old.replace(b"\r\n", b"")
        if b"\r\n" in old and b"\n" not in old_without_crlf and b"\r" not in old_without_crlf:
            _target = b"\r\n"
        elif b"\n" in old and b"\r" not in old:
            _target = b"\n"
        elif b"\r" in old and b"\n" not in old:
            _target = b"\r"
        else:
            continue
        fixed = now.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        if _target != b"\n":
            fixed = fixed.replace(b"\n", _target)
        if fixed != now:
            try:
                p.write_bytes(fixed)
            except OSError:
                continue


def _ast_grep_apply(
    sg_path: str,
    directory: str,
    pattern: str,
    rewrite: str,
    file_glob: str,
    language: str,
    detail_out: Optional[list] = None,
    pre_bytes: Optional[dict] = None,
    rule: Optional[dict] = None,
    rule_language: Optional[str] = None,
) -> Optional[bool]:
    """Schreibt die Rewrites über die ast-grep-CLI.

    ``True`` = angewendet, ``None`` = Fehler. ``--update-all`` ist Pflicht:
    ohne das Flag ist ``run`` ein Dry-Run und die Dateien bleiben unverändert,
    während der Report Änderungen meldet (Bughunt-Runde 5, F4). ``--json``
    verträgt sich nicht mit ``--update-all`` — die Trefferliste kommt daher aus
    dem Vorab-Scan des Aufrufers.

    R37-12: der Fehlergrund ging bisher nur ins Log; der Agent sah „Details
    stehen im Plugin-Log". ``detail_out`` ist eine optionale Liste, die im
    Fehlerfall den stderr-Text bekommt (Rückgabe bleibt True/None, damit
    bestehende Aufrufer unverändert funktionieren).

    R53-09: ``pre_bytes`` sind die Dateibytes vor dem Lauf; danach werden
    Dateien mit einheitlichem Zeilenende wieder darauf normalisiert.
    """
    def _fail(detail: str) -> None:
        logger.warning("ast-grep rewrite failed: %s", detail)
        if detail_out is not None:
            detail_out.append(detail)
        return None

    _unavailable = dynamic_language_unavailable_reason(language)
    if _unavailable:
        return _fail(_unavailable)

    if rule is not None:
        inline = _inline_rule_yaml(rule, rule_language or language, fix=rewrite)
        cmd = [
            sg_path, "scan",
            "--inline-rules", inline,
            "--globs", file_glob,
            *custom_language_cli_args(sg_path, rule_language or language),
            "--update-all",
            directory,
        ]
    else:
        cmd = [
            sg_path, "run",
            "--pattern", pattern,
            "--rewrite", rewrite,
            "--globs", file_glob,
            "--lang", language,
            *custom_language_cli_args(sg_path, language),
            "--update-all",
            directory,
        ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return _fail(f"{type(e).__name__}: {e}")

    if result.returncode not in (0, 1):
        # 1 = keine Treffer (nichts zu schreiben), >=2 = echter Fehler.
        _stderr = (result.stderr or "").strip()
        return _fail(f"rc={result.returncode}: {_stderr[:300] or '(kein stderr)'}")
    if pre_bytes:
        _restore_uniform_line_endings(pre_bytes)
    return True


def _compile_fallback_pattern(pattern: str) -> Optional[re.Pattern]:
    """Dieselbe Kompilierung fuer Dry-Run und Apply (R9A-05).

    Vorher kuerzte ``_fallback_scan`` nur ``re.compile``/``re.escape``, waehrend
    ``_fallback_apply`` zusaetzlich ast-grep-Metavariablen ablehnte und
    Codefragmente woertlich nahm. Der Dry-Run meldete damit Treffer, die der
    Apply-Lauf anschliessend verweigerte (oder umgekehrt).

    ``None`` heisst: dieses Muster kann der Text-Fallback nicht auswerten —
    beide Pfade liefern dann 0 Treffer, statt sich zu widersprechen.
    """
    if _astgrep_var_in_pattern(pattern):
        return None
    if _is_code_fragment(pattern):
        return re.compile(re.escape(pattern))
    try:
        return re.compile(pattern)
    except re.error:
        return re.compile(re.escape(pattern))


def _normalise_for_text_scan(text: str) -> tuple[str, Optional[str]]:
    """LF-Form fuer ``$``/``^``-Anchors in einheitlichen CRLF/CR-Dateien (R56-06).

    Dieselbe Regel wie in ``_fallback_apply`` (R48-A-06/R54-01): einheitliche
    CRLF- oder CR-only-Dateien werden gegen die LF-Form gematcht, gemischte
    Zeilenenden nicht umgeschrieben. Rueckgabe ``(text, uniform_nl)``.
    """
    from .._offsets import detect_newline_text as _detect_nl_text

    crlf_count = text.count("\r\n")
    lf_only = text.count("\n") - crlf_count
    cr_only = text.count("\r") - crlf_count
    mixed = sum(1 for c in (crlf_count, lf_only, cr_only) if c) > 1
    uniform_nl = None if mixed else _detect_nl_text(text)
    if uniform_nl is not None and uniform_nl != "\n":
        return text.replace("\r\n", "\n").replace("\r", "\n"), uniform_nl
    return text, uniform_nl


def _fallback_scan(
    directory: str,
    pattern: str,
    file_glob: str,
) -> List[Dict[str, Any]]:
    """Fallback pattern matching: use Python glob + re.sub to find matches.

    This is a best-effort plain-text fallback when ast-grep is not
    available.  It does NOT understand AST structure.
    """
    results: List[Dict[str, Any]] = []
    root = Path(directory).expanduser().resolve()
    if root.is_file():
        # R39-P2-01: Einzeldatei-Modus — nur diese Datei, nicht die Geschwister.
        candidates = [root]
    elif root.is_dir():
        candidates = sorted(root.rglob("*"))
    else:
        return results

    # Convert a glob like **/*.ts to a simple suffix check
    # We'll just match by file extension from the glob pattern
    # R45-A-03: nur im Verzeichnis-Modus gilt der Quellcode-Default.
    valid_extensions = set() if root.is_file() else _fallback_extensions(file_glob)

    for filepath in candidates:
        if not filepath.is_file():
            continue
        if valid_extensions and filepath.suffix not in valid_extensions:
            continue
        if is_too_large(filepath):
            logger.debug("_fallback_scan: %s ueberschreitet MAX_FILE_BYTES", filepath)
            continue
        try:
            text, _text_encoding = read_source(filepath)
        except (OSError, UnicodeDecodeError) as e:
            logger.debug("_ast_grep_scan: reading file: %s", e)
            continue

        # R56-06: gleiche Zeilenenden-Normalisierung wie _fallback_apply —
        # sonst meldet der Dry-Run in CRLF/CR-only-Dateien 0 Treffer, waehrend
        # der Apply dieselben Dateien schreibt.
        text, _uniform_nl = _normalise_for_text_scan(text)

        compiled = _compile_fallback_pattern(pattern)
        if compiled is None:
            logger.debug(
                "_fallback_scan: Muster %r nutzt ast-grep-Metavariablen — "
                "der Text-Fallback wertet nichts aus", pattern,
            )
            return results

        file_matches: List[Dict[str, Any]] = []
        for m in compiled.finditer(text):
            line_num = text[: m.start()].count("\n") + 1
            start = max(0, m.start() - 40)
            end = min(len(text), m.end() + 40)
            context = text[start:end].replace("\n", " ").strip()
            file_matches.append({
                "line": line_num,
                "old": m.group(0),
                "new": None,
                "context": context,
                "start": m.start(),
                "end": m.end(),
            })

        if file_matches:
            results.append({
                "path": str(filepath),
                "matches": file_matches,
            })

    return results


#: Metavariablen im ast-grep-Rewrite: ``$1``, ``$NAME``, ``${NAME}``, ``$$``
#: (Literal-Dollar). ``$$$NAME`` (mehrere Knoten) laesst sich mit ``re`` nicht
#: abbilden und wird abgelehnt.
_ASTGREP_VAR_RE = re.compile(
    r"\$\$\$[A-Za-z_][A-Za-z0-9_]*"
    r"|\$\$"
    r"|\$\{[A-Za-z_][A-Za-z0-9_]*\}"
    r"|\$[A-Za-z_][A-Za-z0-9_]*"
    r"|\$\d+"
)


def _rewrite_to_python_template(rewrite: str) -> Optional[str]:
    """ast-grep-Rewrite in eine Python-``re``-Vorlage uebersetzen.

    ``$1`` wird zu ``\\g<1>``, ``$$`` zu ``$``. Rueckgabe ``None``, wenn das
    Template ``$$$NAME`` enthaelt: das kann der Text-Fallback nicht ausdruecken,
    und ein woertlich eingesetztes ``$1`` hat in Runde 7 Dateien zerstoert
    (R7-03).
    """
    if not rewrite:
        return rewrite
    if "$$$" in rewrite:
        return None
    out: List[str] = []
    pos = 0
    for m in _ASTGREP_VAR_RE.finditer(rewrite):
        chunk = rewrite[pos:m.start()]
        tok = m.group(0)
        # R44-09: ``\$NAME`` ist ein woertliches Dollar, kein Capture. Der
        # Backslash faellt weg, sonst macht re.sub daraus "\" + "\g<NAME>"
        # und der Worker stirbt mit IndexError: unknown group name.
        escaped = chunk.endswith("\\")
        if escaped:
            chunk = chunk[:-1]
        out.append(chunk)
        if escaped:
            out.append("$" + tok[1:])
            pos = m.end()
            continue
        if tok == "$$":
            out.append("$")
        elif tok.startswith("${"):
            out.append("\\g<%s>" % tok[2:-1])
        else:
            out.append("\\g<%s>" % tok[1:])
        pos = m.end()
    out.append(rewrite[pos:])
    return "".join(out)


def _rewrite_has_metavar(rewrite: str) -> bool:
    """True, wenn *rewrite* eine echte ast-grep-Metavariable referenziert.

    R52-20: ``$`` in Kommentaren/Strings (``# $``) ist literal; ``$$`` ist der
    ast-grep-Escape fuer ein literales Dollar, kein Platzhalter. Nur ``$NAME``,
    ``${NAME}``, ``$1`` und ``$$$NAME`` sind Templates, die das Ergebnis nicht
    zeigen.
    """
    text = rewrite or ""
    for m in _ASTGREP_VAR_RE.finditer(text):
        tok = m.group(0)
        if tok == "$$":
            continue
        if m.start() > 0 and text[m.start() - 1] == "\\":
            continue
        return True
    return False


#: Metavariablen im *Suchmuster*. Nur unescapte Dollar zaehlen: ``\$ARG`` ist
#: ein literales Regex-Dollar und bleibt erlaubt.
_ASTGREP_PATTERN_VAR_RE = re.compile(
    r"(?<!\\)\$\{[A-Za-z_][A-Za-z0-9_]*\}"
    r"|(?<!\\)\$+[A-Za-z_][A-Za-z0-9_]*"
    r"|(?<!\\)\$+\d+"
)


#: Regex-Metazeichen, die ein Muster eindeutig als Regex kennzeichnen.
#: Klammern fehlen absichtlich: ``old_fn()`` ist ein Codefragment im
#: ast-grep-Stil, kein Regex.
# Ein Punkt allein ist kein Regex-Hinweis: "console.log(x)" ist ein
# Methodenaufruf, kein Muster. Als Regex gelesen matchte er "console.logx"
# und fand nichts (R10-A7). Regex-Absicht zeigt sich an Quantoren,
# Zeichenklassen, Ankern, an ".*"/".+" und am Backslash von
# "console\.log".
_REGEX_HINT_RE = re.compile(r"[\\^$|*+?\[\]]|\.\s*[*+?]")


def _is_code_fragment(pattern: str) -> bool:
    """True, wenn das Muster wie ein Codefragment aussieht (ast-grep-Stil).

    ``old_fn()`` ist als Regex eine leere Gruppe und matcht nur ``old_fn`` —
    der Rewrite wurde dann angehaengt (``new_fn()()``, R8-02). Ein Muster ohne
    Regex-Metazeichen wird deshalb woertlich ersetzt, nicht als Regex gelesen.
    """
    return not _REGEX_HINT_RE.search(pattern or "")


def _astgrep_var_in_pattern(pattern: str) -> Optional[str]:
    """Erste ast-grep-Metavariable im Suchmuster, sonst ``None`` (R8-02).

    ``re`` kennt keine ast-grep-Semantik: ``$ARG`` ist dort ein Endanker und
    matcht nie, ``old_fn()`` ist eine leere Gruppe und matcht nur ``old_fn`` —
    der Rewrite wurde dann angehaengt (``new_fn()()``) und trotzdem als
    ``status: ok`` gemeldet.
    """
    match = _ASTGREP_PATTERN_VAR_RE.search(pattern or "")
    return match.group(0) if match else None


#: Hartes Zeitbudget fuer den Text-Fallback. Ein katastrophales Regex-
#: Backtracking laesst sich im eigenen Prozess nicht abbrechen: ``re`` haelt die
#: GIL, SIGALRM wird erst nach der Rueckkehr verarbeitet. Gemessen an
#: ``(\w+\w?)+$``: 16 Zeichen 0,14 s, 18 Zeichen 0,83 s, 20 Zeichen 5,2 s — der
#: Aufruf haengt sonst unbegrenzt (R7-02).
_FALLBACK_TIMEOUT = 20


def _run_fallback_subprocess(
    mode: str,
    directory: str,
    pattern: str,
    file_glob: str,
    rewrite: str = "",
    timeout: int = _FALLBACK_TIMEOUT,
) -> tuple:
    """Fallback in einem Kindprozess mit hartem Timeout ausfuehren.

    Returns ``(results, error)``. Bei ``error`` wurde nichts geschrieben.
    """
    payload = {
        "mode": mode,
        "directory": directory,
        "pattern": pattern,
        "file_glob": file_glob,
        "rewrite": rewrite,
    }
    plugin_root = str(Path(__file__).resolve().parents[2])
    worker = Path(__file__).with_name("_fallback_worker.py")
    if not worker.exists():
        return None, "Fallback-Worker fehlt — es wurde nichts geaendert."

    # R48-A-05: der Guard stand nur im apply-Zweig — der Dry-Run lief in
    # `_fallback_scan`, wo ein nicht auswertbares Muster still `[]` ergab und
    # der Aufruf "0 Treffer / ok" meldete, während apply hart abgelehnt wurde.
    var = _astgrep_var_in_pattern(pattern)
    if var:
        return None, (
            f"Das Muster {pattern!r} nutzt die ast-grep-Metavariable {var!r}. "
            "Der Text-Fallback (ast-grep-py nicht installiert) kann ast-grep-Muster "
            "nicht auswerten und wuerde Code beschaedigen — es wurde nichts "
            "geaendert. Installiere ast-grep-py (hermes pm repair) oder nutze ein "
            "reines Regex-Muster."
        )

    import tempfile

    with tempfile.TemporaryDirectory(prefix="code_intel_fb_") as td:
        inp = Path(td) / "in.json"
        out = Path(td) / "out.json"
        inp.write_text(json.dumps(payload), encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = plugin_root + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        try:
            proc = subprocess.run(
                [sys.executable, str(worker), str(inp), str(out)],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                start_new_session=True,
            )
        except subprocess.TimeoutExpired:
            return None, (
                f"Text-Fallback nach {timeout}s abgebrochen — das Muster "
                f"{pattern!r} ist fuer die Regex-Engine zu teuer "
                "(katastrophales Backtracking). Es wurde nichts geaendert; "
                "nutze ein einfacheres Muster oder installiere ast-grep."
            )
        except OSError as e:
            return None, f"Text-Fallback konnte nicht gestartet werden: {e}"

        if proc.returncode != 0 or not out.exists():
            tail = (proc.stderr or "").strip().splitlines()[-3:]
            return None, (
                "Text-Fallback im Kindprozess fehlgeschlagen "
                f"(rc={proc.returncode}): {' | '.join(tail) or 'kein stderr'}"
            )
        try:
            return json.loads(out.read_text(encoding="utf-8")), None
        except (OSError, ValueError) as e:
            return None, f"Text-Fallback lieferte kein lesbares Ergebnis: {e}"


def _fallback_apply(
    directory: str,
    pattern: str,
    rewrite: str,
    file_glob: str,
) -> List[Dict[str, Any]]:
    """Fallback apply: use Python re.sub to perform replacements.

    Returns list of changed file results.
    """
    results: List[Dict[str, Any]] = []
    root = Path(directory).expanduser().resolve()
    if root.is_file():
        # R39-P2-01: Einzeldatei-Modus — nur diese Datei schreiben.
        candidates = [root]
    elif root.is_dir():
        candidates = sorted(root.rglob("*"))
    else:
        return results

    # R45-A-03: der Quellcode-Default gilt nur fuer Verzeichnisse; eine bewusst
    # uebergebene Einzeldatei (.txt in den Regex-Tests) bleibt zulaessig.
    valid_extensions = set() if root.is_file() else _fallback_extensions(file_glob)

    # ast-grep-Muster sind kein Python-Regex (R8-02). Vorher wurde "$ARG" als
    # Endanker kompiliert (matcht nie) und "old_fn()" als leere Gruppe (matcht
    # nur "old_fn"), wonach der Rewrite angehaengt wurde: "new_fn()()".
    var = _astgrep_var_in_pattern(pattern)
    if var:
        logger.warning(
            "_fallback_apply: Muster %r nutzt die ast-grep-Metavariable %r — der "
            "Text-Fallback kann sie nicht auswerten, es wurde nichts geaendert",
            pattern, var,
        )
        return results

    # Ein Muster ohne Regex-Metazeichen ist ein Codefragment im ast-grep-Stil
    # ("old_fn()"). Als Regex gelesen waere "()" eine leere Gruppe: es matcht
    # nur "old_fn", der Rewrite wurde angehaengt -> "new_fn()()" (R8-02).
    if _is_code_fragment(pattern):
        if _ASTGREP_VAR_RE.search(rewrite or ""):
            logger.warning(
                "_fallback_apply: Muster %r wird woertlich ersetzt, der Rewrite %r "
                "verweist aber auf Gruppen — es wurde nichts geaendert",
                pattern, rewrite,
            )
            return results
        compiled = _compile_fallback_pattern(pattern)
        if compiled is None:
            return results
        # Woertlich einsetzen: unescaped wuerde re.sub Backslashes als
        # Backreferences lesen.
        template = (rewrite or "").replace("\\", "\\\\")
    else:
        # Dieselbe Kompilierung wie der Dry-Run (R9A-05).
        compiled = _compile_fallback_pattern(pattern)
        if compiled is None:
            logger.warning(
                "_fallback_apply: Muster %r nutzt eine ast-grep-Metavariable — "
                "der Text-Fallback wertet sie nicht aus, es wurde nichts geaendert",
                pattern,
            )
            return results

        # ast-grep-Rewrite ($1 …) in Python-Ersatzsyntax uebersetzen; vorher
        # wurde das Template woertlich eingesetzt und zerstoerte die Datei (R7-03).
        template = _rewrite_to_python_template(rewrite)
        if template is None:
            logger.warning(
                "_fallback_apply: rewrite %r enthaelt '$$$NAME' — der Text-Fallback "
                "kann Mehrfach-Metavariablen nicht ersetzen; es wurde nichts geaendert",
                rewrite,
            )
            return results

    for filepath in candidates:
        if not filepath.is_file():
            continue
        if valid_extensions and filepath.suffix not in valid_extensions:
            continue
        if is_too_large(filepath):
            logger.debug("_fallback_apply: %s ueberschreitet MAX_FILE_BYTES", filepath)
            continue
        try:
            text, text_encoding = read_source(filepath)
        except (OSError, UnicodeDecodeError) as e:
            logger.debug("_code_batch_refactor: reading file: %s", e)
            continue

        # R48-A-06: `$`/`^` (MULTILINE) treffen nur vor "\n", nicht vor "\r\n".
        # In einer reinen CRLF-Datei fand derselbe Aufruf deshalb 0 Treffer und
        # meldete "ok". Gegen die LF-Form matchen, das Zeilenende beim
        # Schreiben wiederherstellen; gemischte Dateien nicht umschreiben,
        # aber den Grund nennen. R54-01: dasselbe fuer CR-only.
        from .._offsets import detect_newline_text as _detect_nl_text

        crlf_count = text.count("\r\n")
        lf_only = text.count("\n") - crlf_count
        cr_only = text.count("\r") - crlf_count
        mixed_endings = sum(1 for c in (crlf_count, lf_only, cr_only) if c) > 1
        uniform_nl = None if mixed_endings else _detect_nl_text(text)
        normalised = (
            text.replace("\r\n", "\n").replace("\r", "\n")
            if (uniform_nl is not None and uniform_nl != "\n")
            else text
        )

        try:
            new_text, count = compiled.subn(template, normalised)
        except re.error as e:
            logger.warning(
                "_fallback_apply: rewrite %r passt nicht zum Pattern %r (%s) — "
                "es wurde nichts geaendert", rewrite, pattern, e,
            )
            return results
        if count == 0:
            continue

        entry: Dict[str, Any] = {"path": str(filepath), "encoding": text_encoding}
        if uniform_nl is not None and uniform_nl != "\n":
            new_text = new_text.replace("\n", uniform_nl)
            entry["line_endings"] = {
                "\r\n": "crlf", "\r": "cr",
            }[uniform_nl]
        elif mixed_endings:
            entry["line_endings"] = "mixed"
            entry["warning"] = (
                "file mixes CRLF and LF line ends; `$`/`^` anchors only match "
                "LF — normalise the file if every line should match"
            )

        # Collect individual changes for the report
        file_matches: List[Dict[str, Any]] = []
        for m in compiled.finditer(normalised):
            line_num = normalised[: m.start()].count("\n") + 1
            old_val = m.group(0)
            new_val = compiled.sub(template, old_val)
            file_matches.append({
                "line": line_num,
                "old": old_val,
                "new": new_val,
            })

        entry.update({"matches": file_matches, "count": count, "new_text": new_text})
        results.append(entry)

    return results


_BRACE_RE = re.compile(r"\{([^{}]*)\}")


def _glob_to_extensions(file_glob: str) -> set:
    """Extract valid extensions from a glob pattern like **/*.ts.

    Brace-Globs werden expandiert: ``**/*.{ts,tsx}`` → ``{.ts, .tsx}``.
    Vorher entstand daraus ``.{ts,tsx}`` — ein Filter, der **keine** Datei
    erfasst und trotzdem „keine Treffer" meldet (Runde-6-Befund 42d46c4c).
    """
    # Expand braces recursively (innermost first), so {a,{b,c}} works too.
    candidates = [file_glob]
    while any(_BRACE_RE.search(c) for c in candidates):
        expanded: List[str] = []
        for cand in candidates:
            match = _BRACE_RE.search(cand)
            if not match:
                expanded.append(cand)
                continue
            for option in match.group(1).split(","):
                expanded.append(
                    cand[: match.start()] + option.strip() + cand[match.end():]
                )
        candidates = expanded

    exts: set = set()
    for cand in candidates:
        parts = cand.split(".")
        if len(parts) > 1:
            ext = "." + parts[-1].rstrip("*?")
            if len(ext) > 1:
                exts.add(ext)
    return exts


def _fallback_extensions(file_glob: Optional[str]) -> set:
    """Extension-Filter des Text-Fallbacks (R45-A-03).

    Ohne ``file_glob`` war der Filter leer und der Fallback schrieb in **jede**
    Datei des Baums — gemessen wurden ``NOTES.md`` und ``.git/config``. Der
    ast-grep-Zweig fasst nur Quellcode an; der Fallback zieht jetzt nach und
    nimmt die Menge der unterstuetzten Quelldateien als Default.
    """
    exts = _glob_to_extensions(file_glob) if file_glob else set()
    if exts:
        return exts
    from .base import _EXT_TO_LANG as _SOURCE_EXTS

    return {str(ext).lower() for ext in _SOURCE_EXTS}


# ---------------------------------------------------------------------------
# code_batch_refactor_tool
# ---------------------------------------------------------------------------


def _probe_candidate_files(
    directory: str, file_glob: str, read_check: bool = True
) -> tuple[set, List[Dict[str, str]]]:
    """Kandidatendateien zaehlen und nicht-dekodierbare einzeln benennen.

    ``ast-grep`` liest UTF-8. Eine Datei in anderer Kodierung erscheint in
    seiner Trefferliste nicht — ohne diese Probe meldet der Aufruf dann
    ``files_scanned: 0`` samt ``status: ok``, obwohl Kandidaten vorhanden waren
    und nichts geschrieben wurde (Bughunt Runde 11, R11-11). Der Text-Fallback
    zaehlt dagegen aus dem Dateisystem; die beiden Pfade liefen auseinander.

    Rueckgabe: (lesbare Pfade, Liste ``{"file", "reason"}`` der uebersprungenen).
    """
    root = Path(directory)
    if not root.is_dir():
        return set(), []
    valid_extensions = _fallback_extensions(file_glob)
    readable: set = set()
    skipped: List[Dict[str, str]] = []
    for filepath in sorted(root.rglob("*")):
        if not filepath.is_file():
            continue
        if valid_extensions and filepath.suffix not in valid_extensions:
            continue
        if is_too_large(filepath):
            skipped.append({"file": str(filepath), "reason": "file too large"})
            continue
        if not read_check:
            # R45-A-02: der Text-Fallback dekodiert selbst (auch latin-1) —
            # fuer seine Zaehlung zaehlt nur die Kandidatenmenge, nicht UTF-8.
            readable.add(str(filepath))
            continue
        try:
            filepath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            skipped.append(
                {"file": str(filepath), "reason": "not utf-8 decodable — ast-grep skipped it"}
            )
            continue
        except OSError as exc:
            skipped.append({"file": str(filepath), "reason": f"unreadable: {exc}"})
            continue
        readable.add(str(filepath))
    return readable, skipped


def code_batch_refactor_tool(
    path: str,
    pattern: Optional[str] = None,
    rewrite: str = "",
    file_glob: str = "",
    dry_run: bool = True,
    language: str = "",
    rule: Optional[dict] = None,
) -> str:
    """Apply an ast-grep pattern + rewrite across multiple files.

    Scans *path* recursively for files matching *file_glob*, runs ast-grep
    (or a plain-text fallback) to find matches, and returns structured
    results.  When *dry_run* is True (default) the changes are only
    previewed.  When False, the changed files are backed up **in the central
    backup directory** (not as ``.bak`` files in the tree — R33-C4); the
    number of backups is reported as ``backups_created``.

    Parameters
    ----------
    path : str
        Directory or file to scan.
    pattern : str
        ast-grep pattern (e.g. ``console.log($ARG)``).
    rewrite : str
        Replacement template (e.g. ``console.info($ARG)``).
    file_glob : str, optional
        Glob pattern for files (default ``**/*.ts``).
    dry_run : bool, optional
        When True, preview only (default True).
    language : str, optional
        Target language for ast-grep (default ``ts``).

    Returns
    -------
    str
        Formatted result (rich Panel via `fmt_ok` / `fmt_err`).
    """
    target = Path(path).expanduser()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")
    # R33-C5: kein resolve(). Ein Symlink-Pfad wurde auf das Link-Ziel
    # aufgeloest; gescannt und geschrieben wurde dann im FREMDEN Verzeichnis,
    # und guard_write_in_root(filepath, directory) prueft gegen genau dieses
    # Fremdverzeichnis. abspath normalisiert nur ".." und ".".
    target = Path(os.path.abspath(str(target)))
    # R55-03: eine Symlink-Wurzel (``path`` ist ein Link-Verzeichnis) oder ein
    # Link im Elternpfad fuehrte dazu, dass ast-grep/fscks die Ziele aufloesten
    # und guard_write_in_root(candidate, directory) gegen das aufgeloeste
    # Fremdverzeichnis verglich — geschrieben wurde ausserhalb des uebergebenen
    # Baums (status ok). Die Fassade lehnt Link-Pfade wie ueberall explizit ab.
    _symlink_denied = reject_symlink_target(target, verb="code_batch_refactor")
    if _symlink_denied:
        return fmt_err(_symlink_denied)

    # R41-P1-05: `$1` ist keine ast-grep-Metavariable. Bei einem Codefragment-
    # Muster (kein Regex) deutet der ast-grep-Zweig `$1` als fehlende Capture
    # und loescht den Inhalt ("foo(1)" -> "bar()"), der Text-Fallback setzt
    # Codefragmente woertlich ein und aendert dann gar nichts. Beides ist
    # still: der Dry-Run meldet Treffer, der Apply 0 oder verstuemmelten Text.
    # Bei einem echten Regex-Muster bleibt `$1` erlaubt — dort ist es eine
    # Regex-Gruppe und der Fallback uebersetzt es korrekt.
    # R41-A10: ein leerer Rewrite hat Treffer "ersetzt" — also geloescht, mit
    # status ok. Loeschen ist eine eigene Absicht (code_safe_delete).
    if not rewrite or not rewrite.strip():
        return fmt_err(
            "code_batch_refactor: rewrite is empty. An empty rewrite deletes every "
            "match — use code_safe_delete for deletion."
        )

    pattern = pattern or ""
    rule_obj = None
    if rule is not None:
        from .pattern import normalize_ast_grep_rule

        rule_obj, _rule_err = normalize_ast_grep_rule(rule)
        if _rule_err:
            return fmt_err(f"code_batch_refactor: {_rule_err}")
        if pattern:
            return fmt_err(
                "code_batch_refactor: entweder pattern oder rule angeben, nicht beides."
            )
    elif not pattern:
        return fmt_err("code_batch_refactor: pattern oder rule ist erforderlich.")

    # R42-P2: der Guard hing an ``_is_code_fragment(pattern)``. "$" steht aber
    # selbst in ``_REGEX_HINT_RE`` — ein Muster mit Metavariable ("foo($A)") galt
    # damit als Regex und der Guard fiel aus: "foo($A)" + "bar($1)" loeschte das
    # Argument ("bar()"), status ok. Ein ast-grep-Muster erkennt man am sicheren
    # Merkmal (Metavariable im Muster), nicht am Fehlen von Regex-Zeichen.
    # ``$N`` ist in Python-Ersetzungen keine Rueckreferenz (dort ``\1``/``\g<1>``);
    # als ast-grep-Rewrite deletet es die Capture. Beides ist Textverlust, also
    # gilt der Platzhalter-Guard fuer jedes ast-grep-artige Muster — und der
    # deckt zusaetzlich ``$$``/``$$$`` und unbekannte ``$NAME`` ab.
    if rule_obj is not None:
        from .pattern import _rewrite_placeholder_problem, rule_pattern_text

        _placeholder_problem = _rewrite_placeholder_problem(
            rule_pattern_text(rule_obj), rewrite
        )
        if _placeholder_problem:
            return fmt_err(f"code_batch_refactor: {_placeholder_problem}")
    elif _astgrep_var_in_pattern(pattern) or _is_code_fragment(pattern):
        from .pattern import _rewrite_placeholder_problem

        _placeholder_problem = _rewrite_placeholder_problem(pattern, rewrite)
        if _placeholder_problem:
            return fmt_err(f"code_batch_refactor: {_placeholder_problem}")

    # Determine scan root
    # R39-P2-01: `path=<Datei>` schrieb bisher das ganze Elternverzeichnis um —
    # `directory` wurde auf `target.parent` verbreitert und floss danach in Scan
    # UND Apply (`--update-all`). Jetzt gibt es zwei Rollen: `directory` bleibt
    # der Baum fuer den Write-Guard, `scan_root` ist das, was ast-grep/Fallback
    # tatsaechlich durchsucht und schreibt.
    single_file = target.is_file()
    directory = str(target) if target.is_dir() else str(target.parent)
    scan_root = str(target) if single_file else directory

    # R10-22: Sprache ableiten statt per Default "ts" zu unterstellen. Ohne
    # Sprache kann ast-grep nicht arbeiten, und der Text-Fallback versteht keine
    # ast-grep-Muster — der Aufruf endete dann in 0 Treffern bei status ok.
    if not language:
        from .base import _EXT_TO_LANG as _E2L
        from .pattern import resolve_ast_grep_language

        if file_glob and "." in file_glob:
            language = _E2L.get("." + file_glob.rsplit(".", 1)[-1], "")
        if not language:
            _cands = [target] if single_file else sorted(target.rglob("*"))
            for _cand in _cands:
                if _cand.is_file():
                    _lk = _E2L.get(_cand.suffix)
                    if _lk and resolve_ast_grep_language(_lk):
                        language = _lk
                        break

    # Dynamische Sprachen (rattle): fehlt die mitgelieferte ast-grep-Library,
    # ist das ein ehrlicher Fehler — der Text-Fallback versteht keine
    # AST-Muster und wuerde sonst still 0 Treffer melden.
    _dyn_unavailable = (
        dynamic_language_unavailable_reason(language) if language else None
    )
    if _dyn_unavailable:
        return fmt_err(f"code_batch_refactor: {_dyn_unavailable}")

    # Hermes-Review #157345: kein Schreibzugriff ausserhalb des uebergebenen Baums.
    _denied = guard_write(directory)
    if _denied:
        return fmt_err(_denied)

    # --- Try ast-grep first ---
    # Ohne Sprache kann ast-grep nicht arbeiten (-l ist Pflicht); der
    # sprachfreie Text-Fallback uebernimmt. Vorher stand hier ein Default "ts",
    # der in einem Python-Repo 0 Treffer bei status ok lieferte (R10-22).
    # R43-P2 (B3): ein Muster mit numerischer Rueckreferenz ist kein
    # ast-grep-Muster — der Lauf endete mit ``total_matches 0`` und ``status ok``,
    # weil nur der Scan-Pfad das Muster verstand. Der Text-Fallback kann Regex
    # (``_compile_fallback_pattern``); die Op erzwingt ihn jetzt, statt still
    # nichts zu finden.
    _regex_capture = bool(re.search(r"\$\d", pattern or "")) or bool(
        re.search(r"\$\d", rewrite or "")
    )
    # R43-W4-P2-01: dasselbe fuer den Dollar-Escape ``\$`` (woertliches "$").
    # Python-``re.sub`` versteht ihn, ast-grep nicht — der Text-Fallback
    # uebernimmt, damit "logger.info('\$HOME')" ausdrueckbar ist.
    _dollar_escape = "\\$" in (pattern or "") or "\\$" in (rewrite or "")
    _rule_ag_lang = ""
    if rule_obj is not None:
        from .pattern import resolve_ast_grep_language

        if not language:
            return fmt_err("code_batch_refactor: rule braucht eine Sprache (language=...).")
        _rule_ag_lang = resolve_ast_grep_language(language) or language
        sg_path = _find_ast_grep()
        if not sg_path:
            return fmt_err(
                "code_batch_refactor: ast-grep CLI ist fuer rule-Objekte erforderlich."
            )
    else:
        sg_path = _find_ast_grep() if language and not _regex_capture and not _dollar_escape else None
    used_fallback = False
    matches: Any = None
    pre_state: dict[str, bytes] = {}
    backups: list[str] = []

    if sg_path:
        if dry_run:
            matches = _ast_grep_scan(
                sg_path, scan_root, pattern, file_glob, language,
                rule=rule_obj, rule_language=_rule_ag_lang or None,
            )
        else:
            # Hermes-Review #157345: erst scannen und jeden zu schreibenden Pfad
            # pruefen — ast-grep schreibt selbst, ein Guard danach kaeme zu spaet.
            preview = _ast_grep_scan(
                sg_path, scan_root, pattern, file_glob, language,
                rule=rule_obj, rule_language=_rule_ag_lang or None,
            )
            if preview is None:
                # Ohne Trefferliste ist keine Pfadpruefung moeglich. Frueher lief
                # die Schleife ueber [] und der Write wurde trotzdem ausgefuehrt
                # (fail open, Bughunt-Runde 5 F5).
                return fmt_err(
                    "ast-grep scan failed — Schreibvorgang abgebrochen (fail closed). "
                    "Der Write-Guard braucht die Trefferliste; ohne sie wird nichts geaendert."
                )
            for file_result in preview:
                if not isinstance(file_result, dict):
                    continue
                candidate = file_result.get("path", "")
                if not candidate:
                    continue
                _denied = guard_write_in_root(candidate, directory)
                if _denied:
                    return fmt_err(_denied)
            if not preview:
                matches = []
            else:
                # R35-W1: ast-grep schreibt selbst und kann mitten im Lauf
                # scheitern (0444-Datei, voller Datentraeger). Vorher lautete
                # der Fehlertext "es wurde nichts geaendert", obwohl die ersten
                # Dateien bereits geaendert waren. Deshalb vorher den Zustand
                # der Kandidaten merken und danach am Dateisystem messen.
                pre_state = _snapshot_files(preview)
                pre_bytes = _snapshot_bytes(preview)
                # R35-W12 (R38-05): ast-grep schreibt selbst und kennt unser
                # Backup-Verzeichnis nicht. Vorher sichern, sonst ist der Lauf
                # die einzige Kopie des Originals. backups_created meldet es.
                for _item in preview:
                    try:
                        _fp = _item.get("path") if isinstance(_item, dict) else str(_item)
                        _target = Path(_fp) if _fp else None
                        if not _target or not _target.is_file():
                            continue
                        _bak = backup_file(_target)
                        if _bak:
                            backups.append(_bak)
                    except OSError as _e:
                        logger.warning("Backup fehlgeschlagen: %s", _e)
                _apply_error: list = []
                applied = _ast_grep_apply(
                    sg_path, scan_root, pattern, rewrite, file_glob, language,
                    detail_out=_apply_error, pre_bytes=pre_bytes,
                    rule=rule_obj, rule_language=_rule_ag_lang or None,
                )
                _reason = _apply_error[0] if _apply_error else "ast-grep brach ohne Meldung ab"
                if applied is None:
                    changed = _files_changed_since(pre_state)
                    _backup_payload: dict = {"backups_created": len(backups)}
                    if backups:
                        _backup_payload["backup_files"] = backups[:50]
                    if changed:
                        return fmt_ok({
                            "status": "partial",
                            "path": directory,
                            "pattern": pattern,
                            "rewrite": rewrite,
                            "dry_run": False,
                            "used_ast_grep": True,
                            "files_actually_changed": len(changed),
                            "files_changed_by_failed_run": changed[:50],
                            **_backup_payload,
                            "error": (
                                f"ast-grep rewrite failed halfway: {len(changed)} Datei(en) "
                                f"wurden bereits geschrieben und bleiben geaendert. "
                                f"Ursache: {_reason}"
                            ),
                            "hint": (
                                "files_changed_by_failed_run pruefen, bevor der Lauf "
                                "wiederholt wird — ein zweiter Lauf findet dort nichts mehr."
                            ),
                        })
                    # R39-P2-02: die Sicherungen liegen bereits auf der Platte —
                    # der Fehlerzweig verschwieg sie (backups_created fehlte).
                    _suffix = ""
                    if backups:
                        _suffix = (f" Backups: {len(backups)} — "
                                   f"{backups[0]} …")
                    return fmt_err(
                        "ast-grep rewrite failed — keine Datei wurde geaendert. "
                        f"Ursache: {_reason}.{_suffix}"
                    )
                matches = preview

                # R43-P2-11: Nachlauf-Gate. ast-grep schreibt selbst und prueft
                # nicht, ob das Ergebnis noch parst: ein Rewrite ``return $A +``
                # zerlegte acht Dateien und der Report nannte keinen Grund.
                # Kaputte Ergebnisse werden aus dem Snapshot zurueckgenommen.
                from .._write_gate import syntax_problem
                from ..code_tools import detect_language as _detect_lang

                _broken: List[Dict[str, Any]] = []
                for _fp, _old_bytes in pre_bytes.items():
                    try:
                        _now_bytes = Path(_fp).read_bytes()
                    except OSError:
                        continue
                    if _now_bytes == _old_bytes:
                        continue
                    # R45-A-04: bei gemischtsprachigen Baeumen pruefte das Gate
                    # alle Dateien mit der einen `language`-Angabe — falsch gruen
                    # oder falsch rot. Sprache je Datei aus dem Pfad.
                    _lang_i = _detect_lang(_fp) or language
                    _problem = syntax_problem(_now_bytes, _fp, _lang_i)
                    if not _problem:
                        continue
                    # R44-10: war die Datei vorher schon kaputt, ist der Rewrite
                    # nicht schuld — nicht zurueckrollen, aber ehrlich melden.
                    if syntax_problem(_old_bytes, _fp, _lang_i) is not None:
                        _broken.append({
                            "path": _fp, "error": _problem,
                            "restored": False, "pre_existing": True,
                        })
                        continue
                    try:
                        Path(_fp).write_bytes(_old_bytes)
                        _broken.append({"path": _fp, "error": _problem, "restored": True})
                    except OSError as _exc:
                        _broken.append({
                            "path": _fp, "error": _problem, "restored": False,
                            "restore_error": str(_exc),
                        })
                if _broken:
                    _restored_n = sum(1 for _b in _broken if _b["restored"])
                    _pre_n = sum(1 for _b in _broken if _b.get("pre_existing"))
                    # R52-11 (Meldung): Restore-Fehler sind weder restauriert
                    # noch pre_existing — eigener Zaehler/Text.
                    _restore_err_n = sum(
                        1 for _b in _broken if _b.get("restore_error")
                    )
                    # R52-11: files_changed zaehlte nur kaputte Nicht-Restaurierte.
                    # Gesunde umgeschriebene Dateien fehlten; am Dateisystem
                    # messen wie im Fallback-Zweig (restaurierte sind byte-gleich).
                    _changed_n = len(_files_changed_since(pre_state))
                    _err = (
                        f"{len(_broken)} Datei(en) haetten nach dem Rewrite nicht mehr "
                        "geparst."
                    )
                    if _restored_n:
                        _err += f" {_restored_n} wurden aus dem Snapshot zurueckgenommen."
                    if _pre_n:
                        _err += (
                            f" {_pre_n} waren schon vor dem Rewrite nicht parsebar "
                            "(pre_existing, nicht zurueckgenommen)."
                        )
                    if _restore_err_n:
                        _err += (
                            f" {_restore_err_n} konnten nicht aus dem Snapshot "
                            "zurueckgenommen werden (restore_error)."
                        )
                    # R49-A-08: "so nicht anwendbar" stand auch dann da, wenn
                    # Dateien die Aenderung behielten (inkl. gesunder Dateien).
                    if _changed_n:
                        _err += (
                            f" {_changed_n} Datei(en) behielten die Aenderung; der "
                            "Rewrite ist teilweise anwendbar."
                        )
                    else:
                        _err += " Der Rewrite ist so nicht anwendbar."
                    return fmt_ok({
                        "status": "partial",
                        "path": directory,
                        "pattern": pattern,
                        "rewrite": rewrite,
                        "dry_run": False,
                        "used_ast_grep": True,
                        "files_restored": _restored_n,
                        # R49-C-15: der Snapshot-Zweig meldete gar keinen Zaehler
                        # — der Aufrufer sah nicht, wie viele Dateien den Rewrite
                        # behalten haben (pre_existing, nicht zurueckgenommen).
                        "files_changed": _changed_n,
                        "files_pre_existing": _pre_n,
                        "parse_errors": _broken[:50],
                        "error": _err,
                        "hint": (
                            "Rewrite begrenzen (z. B. die def-Zeile mit aufnehmen) oder "
                            "code_replace_body nutzen."
                        ),
                    })

        if matches is None:
            if rule_obj is not None:
                return fmt_err(
                    "code_batch_refactor: ast-grep rule scan failed — kein "
                    "Text-Fallback fuer rule-Objekte."
                )
            # ast-grep failed — fall back
            logging.getLogger("agentiker_code_intel").info(
                "ast-grep failed, falling back to Python re.sub"
            )
            used_fallback = True
    else:
        used_fallback = True

    if used_fallback:
        # Kindprozess mit hartem Zeitbudget: ein katastrophales Regex-Muster
        # wuerde den Tool-Call sonst unbegrenzt blockieren (R7-02).
        matches, _fb_err = _run_fallback_subprocess(
            "scan" if dry_run else "apply",
            scan_root,
            pattern,
            file_glob,
            rewrite,
        )
        if _fb_err:
            return fmt_err(_fb_err)
        if matches is None:
            return fmt_err("Text-Fallback lieferte kein Ergebnis — nichts geaendert.")

    # --- Normalise results ---
    files_scanned: set = set()
    files_changed: set = set()
    total_matches: int = 0
    changes: List[Dict[str, Any]] = []

    for file_result in (matches or []):
        if not isinstance(file_result, dict):
            continue
        fpath = file_result.get("path", "")
        if not fpath:
            continue
        files_scanned.add(fpath)

        file_matches = file_result.get("matches", [])
        if not file_matches:
            continue

        files_changed.add(fpath)

        for m in file_matches:
            line = m.get("line", 0)
            old = m.get("old", "")
            new_hint = m.get("new", "")
            from_template = False
            if not new_hint and rewrite:
                if used_fallback:
                    # R44-06: im Text-Fallback stand hier das Rewrite-Template
                    # statt des Ergebnisses ("return (\\1 or 0)"), obwohl das
                    # Muster ein Regex und die getroffene Zeile bekannt ist.
                    try:
                        _tpl = rewrite or ""
                        if "$" in _tpl:
                            _tpl = _rewrite_to_python_template(_tpl)
                        _preview = re.sub(pattern, _tpl, old, count=1)
                        if _preview != old:
                            new_hint = _preview
                    except (re.error, IndexError, ValueError):
                        new_hint = ""
                # R37-11: hier stand das Rewrite-TEMPLATE als "new" in der
                # Antwort ("$A = $B + 1" statt "q = 1 + 1"). Das Feld wird
                # jetzt als Template markiert, statt das Ergebnis zu
                # behaupten.
                # R43-W4-P3-02: das galt nur im Apply-Zweig. Der Dry-Run zeigte
                # deshalb "new: ''" — eine Loeschung, die nie stattfindet.
                if not new_hint:
                    new_hint = rewrite
                    # R49-B-15: ein literales Rewrite ohne Metavariable *ist*
                    # das Ergebnis — "new_is_template" war dort eine Falschaussage
                    # und der Agent verwarf den einzigen Beleg.
                    # R52-20: nur echte Metavariablen zaehlen, nicht $ in
                    # Kommentaren/Strings oder das Escape $$.
                    from_template = _rewrite_has_metavar(str(rewrite))
            entry = {
                "file": fpath,
                "line": line,
                "old": old,
                "new": new_hint,
            }
            if from_template:
                entry["new_is_template"] = True
                entry["hint"] = (
                    "ast-grep lieferte den neuen Text nicht zurueck; 'new' zeigt "
                    "das Rewrite-Template, nicht das Ergebnis."
                )
            changes.append(entry)
            total_matches += 1

    # --- Ehrlichkeit ueber nicht gelesene Dateien (R11-11) ---
    # ast-grep liefert nur Dateien mit Treffern zurueck. Eine Datei, die es
    # nicht parsen kann (z. B. latin-1), fehlt damit still und der Lauf meldete
    # "0 gescannt, status ok". Der Text-Fallback zaehlt dagegen aus dem
    # Dateisystem — hier wird der ast-grep-Pfad an ihn angeglichen.
    skipped_files: List[Dict[str, str]] = []
    if sg_path and not used_fallback:
        if single_file:
            # R40-A2: im Einzeldatei-Modus ist nur die Zieldatei Kandidat —
            # vorher zaehlte der ganze Elternbaum (files_scanned/skipped_files).
            files_scanned = {scan_root}
        else:
            readable, skipped_files = _probe_candidate_files(directory, file_glob)
            files_scanned = readable
    elif used_fallback and not single_file:
        # R45-A-02: der Text-Fallback meldet nur Dateien *mit Treffern* — vorher
        # war `files_scanned` deshalb die Trefferzahl (ein Lauf ohne Treffer
        # behauptete "0 gescannt"). Dieselbe Kandidatenprobe wie oben, ohne
        # UTF-8-Zwang: der Fallback dekodiert selbst auch latin-1.
        readable, skipped_files = _probe_candidate_files(
            directory, file_glob, read_check=False
        )
        files_scanned = readable

    # --- Apply changes (non-dry-run, fallback path) ---
    changes_applied = 0
    files_actually_changed = 0
    write_errors: list[dict] = []
    # R44-01: der Text-Fallback schrieb ohne Nachlauf-Gate. Der ast-grep-Zweig
    # prueft seit R43-P2-11 und rollt aus dem Snapshot zurueck; hier fehlte die
    # Pruefung komplett — ein Rewrite wie ``return ((\1)`` zerlegte drei Dateien
    # und der Payload sagte ``status ok``. Vor dem Schreiben die Bytes merken,
    # damit der Rueckweg ohne zweiten Scan moeglich ist.
    written_originals: list[tuple[str, bytes]] = []

    if not dry_run and used_fallback and matches:
        for file_result in matches:
            fpath = file_result.get("path", "")
            new_text = file_result.get("new_text")
            if not fpath:
                continue
            if new_text is None:
                continue
            # R40-A6: ein Rewrite auf den leeren String ist ein bewusstes
            # Leeren der Datei und wird geschrieben. Vorher hiess `if not
            # new_text: continue` stilles Ueberspringen bei status ok.
            filepath = Path(fpath)
            if not filepath.exists():
                continue
            try:
                _old_bytes = filepath.read_bytes()
            except OSError:
                _old_bytes = None
            _denied = guard_write_in_root(filepath, directory)
            if _denied:
                # R40-A1: nicht mitten in der Schleife abbrechen. Vorherige
                # Dateien sind bereits geschrieben und gesichert; ein nacktes
                # Error-Panel verschwieg sie und ihre Backups.
                write_errors.append({"path": str(filepath), "error": _denied, "kind": "guard"})
                continue
            try:
                # R33-C4: kein ".bak" im Baum. shutil.copy2 folgt einem
                # haengenden Symlink und schreibt ausserhalb des Root;
                # guard_write_in_root kennt nur filepath, nicht bak_path.
                # write_source(backup=True) legt die Kopie im zentralen
                # Backup-Verzeichnis ab (dort mit O_NOFOLLOW).
                _bak = write_source(
                    filepath, new_text, file_result.get("encoding", "utf-8"), backup=True
                )
                if _bak:
                    backups.append(_bak)
                if _old_bytes is not None:
                    written_originals.append((str(filepath), _old_bytes))
                changes_applied += file_result.get("count", 0)
                files_actually_changed += 1
            except (OSError, UnicodeEncodeError) as e:
                # R33-C6: ein Schreibfehler ist kein Erfolg. Vorher landete er
                # nur als WARNING im Log, das Result blieb "ok" mit
                # files_changed aus den Treffern.
                write_errors.append({"path": str(filepath), "error": str(e)})
                logging.getLogger("agentiker_code_intel").warning(
                    "Failed to write %s: %s", fpath, e
                )

    # R44-01: Nachlauf-Gate auch fuer den Text-Fallback. Er schreibt selbst
    # (write_source je Datei) und prueft nicht, ob das Ergebnis noch parst.
    # Kaputte Ergebnisse werden aus dem gemerkten Vorher-Zustand zurueckgenommen,
    # damit ein Rewrite keinen Schaden hinterlaesst, den niemand mehr sieht.
    if written_originals:
        from .._write_gate import syntax_problem
        from ..code_tools import detect_language as _detect_lang

        fb_broken: list[dict] = []
        for _fp, _old in written_originals:
            try:
                _now = Path(_fp).read_bytes()
            except OSError:
                continue
            if _now == _old:
                continue
            # R45-A-04: Sprache je Datei, nicht die eine Lauf-Angabe.
            _lang_i = _detect_lang(_fp) or language
            _problem = syntax_problem(_now, _fp, _lang_i)
            if not _problem:
                continue
            # R44-10: pre-existing Fehler nicht dem Rewrite anlasten.
            if syntax_problem(_old, _fp, _lang_i) is not None:
                fb_broken.append({
                    "path": _fp, "error": _problem,
                    "restored": False, "pre_existing": True,
                })
                continue
            try:
                Path(_fp).write_bytes(_old)
                fb_broken.append({"path": _fp, "error": _problem, "restored": True})
            except OSError as _exc:
                fb_broken.append({
                    "path": _fp,
                    "error": _problem,
                    "restored": False,
                    "restore_error": str(_exc),
                })
        if fb_broken:
            _restored = sum(1 for _b in fb_broken if _b["restored"])
            _pre_n = sum(1 for _b in fb_broken if _b.get("pre_existing"))
            # R45-B-08: die Zaehler widersprachen sich (files_changed 3,
            # files_actually_changed 0). Dateien, die zurueckgenommen wurden,
            # zaehlen weder als geaendert noch mit ihren Treffern.
            _restored_paths = {_b["path"] for _b in fb_broken if _b["restored"]}
            _files_changed_out = len(set(files_changed) - _restored_paths)
            _changes_out = sum(
                1 for _c in changes if str(_c.get("file", "")) not in _restored_paths
            )
            _err = (
                f"{len(fb_broken)} Datei(en) haetten nach dem Rewrite nicht mehr "
                "geparst."
            )
            if _restored:
                _err += f" {_restored} wurden aus dem Vorher-Zustand zurueckgenommen."
            if _pre_n:
                _err += (
                    f" {_pre_n} waren schon vor dem Rewrite nicht parsebar "
                    "(pre_existing, nicht zurueckgenommen)."
                )
            _kept = max(0, files_actually_changed - _restored)
            # R49-A-08: die Meldung sprach von "nicht anwendbar", obwohl
            # Dateien die Aenderung behalten hatten.
            if _kept:
                _err += (
                    f" {_kept} Datei(en) behielten die Aenderung; der Rewrite ist "
                    "teilweise anwendbar."
                )
            else:
                _err += " Der Rewrite ist so nicht anwendbar."
            _payload = {
                "status": "partial",
                "path": scan_root if single_file else directory,
                "pattern": pattern,
                "rewrite": rewrite,
                "file_glob": file_glob,
                "language": language,
                "dry_run": False,
                "used_ast_grep": False,
                "files_scanned": len(files_scanned),
                "files_changed": _files_changed_out,
                "changes_applied": _changes_out,
                "files_restored": _restored,
                "files_pre_existing": _pre_n,
                "files_actually_changed": max(0, files_actually_changed - _restored),
                "parse_errors": fb_broken[:50],
                # R49-A-07: der Early-Return baute sein eigenes Dict und liess
                # write_errors weg — eine dort abgewiesene Datei verschwand still.
                "write_errors": write_errors[:50],
                "write_error_count": len(write_errors),
                "backups_created": len(backups),
                "error": _err,
                "hint": (
                    "Rewrite begrenzen (z. B. die def-Zeile mit aufnehmen) oder "
                    "code_replace_body nutzen."
                ),
            }
            if backups:
                _payload["backup_files"] = backups[:50]
            return fmt_ok(_payload)

    # For ast-grep apply (non-fallback), the tool already wrote changes.
    # R35-W1: nicht aus dem Vorab-Scan zaehlen, sondern am Dateisystem messen —
    # ast-grep kann einzelne Dateien ueberspringen (Rechte, Kodierung).
    if not dry_run and sg_path and not used_fallback:
        files_actually_changed = (
            len(_files_changed_since(pre_state)) if pre_state else len(files_changed)
        )

    # --- Build result ---
    result = {
        # R40-A2: im Einzeldatei-Modus ist die Zieldatei der Pfad, nicht der
        # Elternbaum — sonst behauptet der Payload einen breiteren Lauf.
        "path": scan_root if single_file else directory,
        "pattern": pattern,
        "rewrite": rewrite,
        "file_glob": file_glob,
        "language": language,
        "dry_run": dry_run,
        "used_ast_grep": sg_path is not None and not used_fallback,
        "files_scanned": len(files_scanned),
        "files_changed": len(files_changed),
        "total_matches": total_matches,
        # R53-22: kein stiller Pre-Cap changes[:200] mehr. cap_output kuerzt
        # die volle Liste und rechnet truncated.dropped/of dagegen; changes_total
        # bleibt als Zaehler auch nach der Kappung sichtbar.
        "changes": changes,
        "changes_total": len(changes),
    }

    # Ein Lauf, der Kandidaten uebersprungen hat, ist kein voller Erfolg.
    # ``fmt_ok`` laesst ein mitgebrachtes ``status`` gewinnen.
    # R48-B-07: der Dry-Run meldete "3 Dateien geaendert", waehrend derselbe
    # Rewrite beim Apply mit "would not parse" zurueckgerollt wurde. Preview
    # heisst: denselben Kandidaten bauen (ohne zu schreiben) und durch das
    # Syntax-Gate schicken.
    if dry_run and rewrite and used_fallback:
        from .._write_gate import encode_for_gate, syntax_problem
        from ..code_tools import detect_language as _detect_lang

        _previews: List[Dict[str, Any]] = []
        try:
            # R52-18: im Einzeldatei-Modus ist scan_root die Zieldatei; vorher
            # wurde directory (das Elternverzeichnis) gepreviewt.
            _previews = _fallback_apply(
                scan_root if single_file else directory, pattern, rewrite, file_glob
            )
        except Exception as _exc:  # noqa: BLE001 — Preview darf den Lauf nicht kippen
            logging.getLogger("agentiker_code_intel").debug(
                "dry-run preview failed: %s", _exc
            )
        _ok_files: List[Dict[str, Any]] = []
        _broken: List[Dict[str, Any]] = []
        _blocked: List[Dict[str, Any]] = []
        for _p in _previews:
            _fp = _p.get("path")
            _new = _p.get("new_text")
            if not _fp or not isinstance(_new, str):
                continue
            # R57-04: derselbe Pfad-Guard wie im Apply (Z. 1475) — sonst meldete
            # der Dry-Run eine Symlink-Datei (Ziel ausserhalb) als would_write,
            # die der Apply anschliessend verweigert.
            _blocked_why = guard_write_in_root(_fp, directory) or reject_symlink_target(
                _fp, verb="code_batch_refactor"
            )
            if _blocked_why:
                _blocked.append({
                    "path": str(_fp), "error": _blocked_why, "kind": "guard",
                })
                continue
            _lang_i = _detect_lang(str(_fp)) or language
            _gate = encode_for_gate(_new, _p.get("encoding") or "utf-8")
            # R44-10 wie im Apply: eine Datei, die schon vor dem Rewrite nicht
            # parste (Test-Fixture mit `return` auf Modulebene), nicht dem
            # Rewrite anlasten.
            try:
                _orig_bytes = Path(str(_fp)).read_bytes()
            except OSError:
                _orig_bytes = None
            _problem = (
                syntax_problem(_gate, str(_fp), _lang_i, original=_orig_bytes)
                if _gate is not None else None
            )
            if _problem:
                _broken.append({"path": str(_fp), "error": _problem, "would_write": False})
            else:
                _ok_files.append({"path": str(_fp), "count": _p.get("count", 0)})
        result["preview"] = _ok_files[:50]
        result["would_write"] = bool(_ok_files) and not _broken and not _blocked
        result["preview_scope"] = "fallback (text rewrite, nothing written)"
        if _broken:
            result["status"] = "partial"
            result["parse_errors"] = _broken[:50]
            result["error"] = (
                f"{len(_broken)} Datei(en) wuerden nach dem Rewrite nicht mehr parsen — "
                "dry_run=false wuerde sie zuruecknehmen. Es wurde nichts geschrieben."
            )
        if _blocked:
            result["blocked_files"] = _blocked[:50]
            result["status"] = "partial"
            result["error"] = (
                f"{len(_blocked)} Datei(en) wuerden abgewiesen (Guard/Symlink) — "
                "dry_run=false wuerde sie nicht schreiben. Es wurde nichts geschrieben."
            )

    if skipped_files:
        result["status"] = "partial"
        result["skipped_files"] = skipped_files[:50]
        result["skipped_count"] = len(skipped_files)
        result["hint"] = (
            f"{len(skipped_files)} Datei(en) wurden nicht gelesen und daher nicht "
            "bearbeitet — siehe skipped_files. Meist liegt es an einer Kodierung "
            "ausserhalb von UTF-8; fuer diese Dateien den Text-Fallback nutzen "
            "(ast-grep deaktivieren oder die Datei nach UTF-8 wandeln)."
        )

    if not dry_run:
        result["files_actually_changed"] = files_actually_changed
        # ast-grep schreibt selbst; im Fallback zaehlen ausschliesslich echte
        # Writes. Vorher stand hier ``changes_applied or total_matches`` — damit
        # meldete ein Lauf mit 0 geschriebenen Dateien die Trefferzahl als
        # angewandt (Bughunt-Runde 7, R7-04).
        result["changes_applied"] = changes_applied if used_fallback else total_matches
        # R33-C4: Backups liegen im zentralen Backup-Verzeichnis, nicht als .bak
        # im Baum; die Pfade sind nachvollziehbar.
        result["backups_created"] = len(backups)
        # R39-P3-01: die Zahl zaehlt die Scan-Kandidaten (vor dem Lauf gesichert),
        # nicht die tatsaechlich geaenderten Dateien — das gehoert benannt.
        result["backups_scope"] = "all scan candidates, created before the run"
        if backups:
            result["backup_files"] = backups[:50]
        if write_errors:
            # R33-C6: ein fehlgeschlagener Write ist kein "ok".
            result["status"] = "partial"
            result["write_errors"] = write_errors[:50]
            result["write_error_count"] = len(write_errors)
            result["hint"] = (
                f"{len(write_errors)} Datei(en) konnten nicht geschrieben werden "
                "(Rechte, Symlink, Encoding) — siehe write_errors. files_changed "
                "zaehlt die Treffer, files_actually_changed die echten Writes."
            )

    return fmt_ok(result)


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

CODE_BATCH_REFACTOR_SCHEMA = {
    "name": "code_batch_refactor",
    "description": (
        "Apply an ast-grep pattern + rewrite across multiple files. Scans "
        "by glob, runs ast-grep (or plain-text fallback) and returns files "
        "scanned/changed, total matches, and per-file details. dry_run=False "
        "writes; previous content goes to the central backup directory."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Directory or file path to scan for refactoring.",
            },
            "pattern": {
                "type": "string",
                "description": "ast-grep pattern (e.g. 'console.log($ARG)').",
            },
            "rule": {
                "type": "object",
                "description": "ast-grep rule object instead of pattern (kind/has/inside/regex/all/any/not)",
            },
            "rewrite": {
                "type": "string",
                "description": "Replacement template (e.g. 'console.info($ARG)').",
            },
            "file_glob": {
                "type": "string",
                "description": "Glob pattern (default: all source files, auto-detected).",
            },
            "dry_run": {
                "type": "boolean",
                "description": "True (default): preview. False: write; backup goes to backup_files.",
                "default": True,
            },
            "language": {
                "type": "string",
                "description": "Target language for ast-grep (optional, auto-detected).",
            },
        },
        "required": ["path", "rewrite"],
    },
}


# ---------------------------------------------------------------------------
# Handler functions for registry dispatch
# ---------------------------------------------------------------------------


def _handle_code_batch_refactor(args: dict, **kwargs: Any) -> str:
    """Handler wrapper for ctx.register_tool()."""
    return code_batch_refactor_tool(
        path=args.get("path", ""),
        pattern=args.get("pattern", ""),
        rewrite=args.get("rewrite", ""),
        file_glob=args.get("file_glob", ""),
        dry_run=args.get("dry_run", True),
        language=args.get("language", ""),
        rule=args.get("rule"),
    )


__all__ = [
    "code_batch_refactor_tool",
    "CODE_BATCH_REFACTOR_SCHEMA",
    "_handle_code_batch_refactor",
]
