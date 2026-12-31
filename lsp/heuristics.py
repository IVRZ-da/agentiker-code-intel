"""lsp/heuristics.py — AST fallback heuristics for LSP tools.

Extracted from tools_core.py.
"""

from __future__ import annotations

import json as _json
import re as _re
from pathlib import Path
from typing import Dict, List, Optional

from .._fmt import fmt_err, fmt_ok
from .._limits import directory_message, file_problem
from .langs import is_tsjs
from .bridge import (
    _cached_read_lines,
    logger,
)


def empty_lsp_answer(bridge, label: str, path, line: int, **extra) -> str:
    """R35-L5: leeres LSP-Ergebnis ist ein Erfolg — ein Fehlschlag ist keiner.

    Die Bridge laeuft non-strict: bei Timeout oder JSON-RPC-Fehler liefert sie
    ``None``, das sieht in ``implementations``/``type_definition``/
    ``linked_editing`` wie "nichts gefunden" aus. Vorher antworteten diese drei
    Ops auf ein legitimes Leerergebnis mit ``status: error`` — und ein echter
    Timeout bekam dieselbe Meldung ("it may not be an interface").
    """
    note = None
    if bridge is not None:
        try:
            note = bridge.last_failure(max_age=10.0)
        except Exception:  # noqa: BLE001 — Diagnose darf den Call nicht kippen
            note = None
    if isinstance(note, dict) and note:
        return fmt_err(
            f"{label}: LSP request failed ({note.get('kind')}): {note.get('message')} — "
            "an empty answer here means 'not checked', not 'nothing found'."
        )
    payload = {
        "path": str(path),
        "line": line,
        "method": "lsp",
        "lsp_server": getattr(bridge, "command", None),
        "count": 0,
        "results": [],
        "note": f"{label}: the language server returned no locations — valid empty result.",
    }
    payload.update(extra)
    return fmt_ok(payload)


# =========================================================================
# Column detection helpers
# =========================================================================


def _auto_detect_paren_column(file_path: str, lsp_line: int) -> int:
    """Auto-detect column to land cursor inside the first '(' on the given line."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        src_line = lines[lsp_line] if 0 <= lsp_line < len(lines) else ""
    except Exception:
        logger.debug("heuristics: source line read failed")
        src_line = ""
    idx = src_line.find("(")
    return (idx + 2) if idx >= 0 else 1


def resolve_character(file_path: str, line: int, character: Optional[int]) -> int:
    """1-basierte Spalte fuer einen LSP-Request bestimmen (R41-F12).

    ``_auto_detect_identifier_column`` liefert eine **0-basierte** Spalte; hier
    wird daraus die 1-basierte, damit Aufrufer nicht zweimal rechnen. Vorher
    ergab ``(character or 1) - 1`` ein Zeichen links vom Identifier.
    """
    if character is not None:
        return character
    col1 = _auto_detect_identifier_column(file_path, line)
    return col1 if col1 is not None else 1


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def lsp_arg_problem(
    op: str,
    *,
    path=None,
    line=None,
    character=None,
    start_line=None,
    end_line=None,
) -> Optional[str]:
    """R53-33: zentrale 1-basierte Positions-/Bereichsvalidierung fuer LSP-Ops.

    Vorher liefen ``character=0``/``-1``/``10**9`` und ``start_line=-1`` bis in
    den LSP-Request oder AST-Fallback und kamen als ``status: ok`` mit
    irrefuehrenden Meldungen wie "Could not extract an identifier" zurueck.
    """
    if line is not None:
        line_val = _int_or_none(line)
        if line_val is None or line_val < 1:
            return fmt_err(f"code_{op}: line must be >= 1 (got {line!r}).")

    if character is not None:
        char_val = _int_or_none(character)
        if char_val is None or char_val < 1:
            return fmt_err(f"code_{op}: character must be >= 1 (got {character!r}).")
        line_val = _int_or_none(line)
        if path and line_val is not None and line_val >= 1:
            try:
                lines = _cached_read_lines(str(path))
            except OSError:
                lines = None
            if lines is not None and 0 <= line_val - 1 < len(lines):
                line_text = lines[line_val - 1]
                width = max(len(line_text), 1)
                if char_val > width:
                    return fmt_err(
                        f"code_{op}: character {char_val} is outside line {line_val} "
                        f"(1..{width}) — the line has {len(line_text)} characters."
                    )

    start_val = None
    if start_line is not None:
        start_val = _int_or_none(start_line)
        if start_val is None or start_val < 1:
            return fmt_err(
                f"code_{op}: start_line must be >= 1 (got {start_line!r})."
            )

    if end_line is not None:
        end_val = _int_or_none(end_line)
        if end_val is None:
            return fmt_err(f"code_{op}: end_line must be an integer (got {end_line!r}).")
        if end_val != 0:
            if end_val < 1:
                return fmt_err(
                    f"code_{op}: end_line must be >= 1 or 0 for the whole file "
                    f"(got {end_line!r})."
                )
            ref_start = start_val if start_val is not None else _int_or_none(line)
            if ref_start is not None and ref_start >= 1 and end_val < ref_start:
                return fmt_err(
                    f"code_{op}: end_line must be >= start_line {ref_start} "
                    f"(got {end_line!r})."
                )
    return None


def _auto_detect_identifier_column(file_path: str, line: int) -> Optional[int]:
    """1-based column of the first meaningful identifier on *line*.

    ``return start + 1`` — der Docstring behauptete lange "0-based", und
    Aufrufer mit ``(wert or 0) - 1`` landeten ein Zeichen links (R41-F12).

    Skips common language keywords (import, export, from, const, etc.) to land
    on actual symbol names like ``createLogger`` or ``PropertyService``.
    """
    _KEYWORDS = frozenset({
        # TS/JS
        "import", "export", "from", "const", "let", "var", "class", "function",
        "return", "async", "await", "type", "interface", "if", "else", "for",
        "while", "new", "throw", "try", "catch", "finally", "switch", "case",
        "break", "continue", "default", "extends", "implements", "super",
        "this", "static", "public", "private", "protected", "readonly",
        "declare", "enum", "namespace", "module", "require", "as",
        "void", "null", "undefined", "true", "false", "of", "in",
        # Python — fehlten komplett: in Python zeigt die Erkennung sonst
        # immer auf "def" (Spalte 1) statt auf den Symbolnamen, wodurch
        # references/rename/hover/implementations auf dem falschen Token
        # arbeiteten und scheinbar "nichts fanden".
        "def", "lambda", "yield", "global", "nonlocal", "assert", "del",
        "raise", "with", "except", "elif", "and", "or", "not", "is", "pass",
        "None", "True", "False", "self", "cls", "print",
        # Go
        "func", "package", "struct", "map", "range", "go", "defer", "chan",
        "select", "fallthrough", "goto",
        # Rust / Rattle — sonst landet z.B. ``pub fn shared`` auf ``pub``
        # (Spalte 1) und symbolbasierte Requests (rename/hover/references mit
        # symbol=) rennen ins Leere.
        "pub", "fn", "impl", "trait", "mut", "use", "mod", "crate", "unsafe",
        "where", "dyn", "move", "ref", "loop", "match", "enum", "extern",
        "union", "ghost", "requires", "ensures", "prove", "asm", "safe",
        "macro_rules",
    })

    try:
        lines = _cached_read_lines(file_path)
        if line < 0 or line >= len(lines):
            return None
        text = lines[line]
        # Extract word-like tokens and skip keywords
        i = 0
        while i < len(text):
            ch = text[i]
            if ch.isalpha() or ch == '_':
                # Found start of a word
                start = i
                while i < len(text) and (text[i].isalnum() or text[i] == '_'):
                    i += 1
                word = text[start:i]
                if word not in _KEYWORDS:
                    return start + 1  # 1-based
                # else: skip this keyword, continue scanning
            elif ch in ('"', "'", '`'):
                # Skip string literals
                quote = ch
                i += 1
                while i < len(text) and text[i] != quote:
                    if text[i] == '\\':
                        i += 1
                    i += 1
                i += 1  # skip closing quote
            else:
                i += 1
    except OSError as e:
        logger.debug("_extract_identifier: reading file: %s", e)
        pass
    return None


# =========================================================================
# Language detection (via tools_core facade)
# =========================================================================
# Language detection (delegates to tools_core)
# =========================================================================


def _import_detect_language():
    """4-stage import fallback for detect_language from code_intel.

    Direct import (not via tools_core) to avoid circular imports.
    """
    try:
        from ..code_tools import detect_language as _detect
        return _detect
    except ImportError as e:
        logger.debug("_import_detect_language: import ..code_tools failed: %s", e)
        pass
    try:
        from tools.code_tools import detect_language as _detect
        return _detect
    except ImportError as e:
        logger.debug("_import_detect_language: import tools.code_tools failed: %s", e)
        pass
    try:
        from hermes_plugins.code_intel.code_tools import detect_language as _detect
        return _detect
    except ImportError as e:
        logger.debug("_import_detect_language: import hermes_plugins.code_intel failed: %s", e)
        pass
    try:
        import importlib.util as _ilu
        _mod_path = str(Path(__file__).parent / "code_tools.py")
        _spec = _ilu.spec_from_file_location("code_intel_standalone", _mod_path)
        if _spec is None or _spec.loader is None:
            logger.debug("_import_detect_language: spec_from_file_location failed for %s", _mod_path)
            return None
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        return _mod.detect_language
    except Exception as e:
        logger.debug("_import_detect_language: spec_from_file_location failed: %s", e)
        pass
    return None

# =========================================================================
# Identifier extraction
# =========================================================================


def _extract_identifier(file_path: str, line: int, character: Optional[int]) -> str:
    """Extrahiere Identifier aus einer bestimmten Zeile/Spalte."""
    try:
        lines = _cached_read_lines(file_path)
        text_line = lines[int(line) - 1] if 0 < line <= len(lines) else ""
    except (OSError, IndexError):
        text_line = ""
    if not character or not text_line or character > len(text_line):
        return ""
    idx = character - 1
    start = idx
    while start > 0 and (text_line[start - 1].isalnum() or text_line[start - 1] == '_'):
        start -= 1
    end = idx
    while end < len(text_line) and (text_line[end].isalnum() or text_line[end] == '_'):
        end += 1
    return text_line[start:end]


# =========================================================================
# ripgrep search
# =========================================================================


def _rg_search(identifier: str, root: str) -> list:
    """Führe ripgrep-Suche aus und parse Ergebnisse."""
    import subprocess as _sp
    try:
        result = _sp.run(
            ["rg", "--no-heading", "--line-number", "-n", "-w", identifier, root],
            capture_output=True, text=True, timeout=15,
        )
        refs = []
        for match_line in result.stdout.strip().split("\n"):
            if not match_line:
                continue
            # R41-F4: ``split(":", 2)`` zerlegte "C:\\x\\y.py:12:text" in
            # ("C", "\x\y.py:text") — int() warf, der except schluckte die
            # gesamte Suche. Non-greedy bis zur letzten ":<zahl>:"-Form.
            m = _re.match(r"^(.+?):(\d+):(.*)$", match_line)
            if m:
                refs.append({
                    "file": m.group(1),
                    "line": int(m.group(2)),
                    "text": m.group(3).strip()[:200],
                })
        return refs
    except Exception:
        logger.debug("heuristics: method resolution failed")
        return []


# =========================================================================
# AST fallback: definition
# =========================================================================


def _ast_fallback_definition(
    file_path: str, line: int, character: Optional[int], lang: Optional[str]
) -> str:
    """Fallback: use tree-sitter AST to find a definition."""
    from .tools_core import _import_detect_language as _idl
    _detect = _idl()
    if _detect is None:
        return fmt_ok({
            "path": file_path,
            "method": "fallback",
            "warning": "detect_language not available — LSP server unavailable and code_intel import failed.",
            "suggestion": "Install a language server: pip install pyright or npm i -g typescript-language-server",
        })

    detected = lang or _detect(file_path)
    if not detected:
        # R56-29: ein Verzeichnis ist keine "unbekannte Sprache" — sonst las
        # der Agent status ok + results:[] als "keine Treffer".
        _dirm = directory_message(file_path)
        if _dirm:
            return fmt_err(_dirm)
        # R39-P3-11: status ok ohne Ergebnisfeld sah wie "keine Treffer" aus.
        return fmt_ok({
            "path": file_path,
            "method": "fallback",
            "results": [],
            "warning": f"Unsupported language for {file_path}",
            "hint": "Ohne Language-Server und ohne Grammatik gibt es hier keine Ergebnisse.",
        })

    # Read the identifier at the cursor position
    identifier = _extract_identifier(file_path, line, character)
    if not identifier:
        return fmt_ok({
            "path": file_path,
            "query": {"line": line, "character": character},
            "method": "fallback",
            "warning": "Could not extract an identifier at the given position.",
            "suggestion": "Ensure line and character point to a valid identifier.",
        })

    # R29-06: nur das Verzeichnis der Datei durchsuchen. Frueher war die
    # „Workspace-Wurzel“ das Suchziel; fuer eine Datei ohne Projektmarker ist
    # das ein Elternverzeichnis (z.B. TMPDIR) mit Tausenden Dateien und der
    # Scan blockierte minutenlang. Der Fallback ist ohnehin eine Naeherung —
    # das ``warning`` in der Antwort sagt das.
    root = str(Path(file_path).resolve().parent)
    from ..code_tools import code_search_tool  # late import: avoids circular import at module load
    result_str = code_search_tool(
        path=root,
        query="(function_definition name: (identifier) @name) @def\n(class_definition name: (identifier) @name) @def",
        pattern=identifier,
        language=detected,
        max_results=20,
        _raw=True,
    )

    try:
        result = _json.loads(result_str)
    except _json.JSONDecodeError:
        return fmt_ok({
            "path": file_path,
            "method": "fallback",
            "raw_search_result": result_str,
        })

    defs = []
    for r in result.get("results", []):
        defs.append({
            "file": r.get("file", file_path),
            "line": r.get("line"),
            "kind": r.get("kind", "unknown"),
            "text": r.get("text", ""),
        })

    return fmt_ok({
        "path": file_path,
        "query": {"line": line, "character": character, "identifier": identifier},
        "method": "fallback_ast",
        "warning": "LSP server unavailable, using AST-based search. Results may be incomplete.",
        "definition_count": len(defs),
        "definitions": defs,
    })


# =========================================================================
# AST fallback: references
# =========================================================================


def _ast_fallback_references(
    file_path: str,
    line: int,
    character: Optional[int],
    lang: Optional[str],
    include_declaration: bool = True,
    max_results: int = 0,
) -> str:
    """Fallback: use grep-style search for references."""

    _detect = _import_detect_language()
    if _detect is None:
        return fmt_ok({
            "path": file_path,
            "method": "fallback",
            "warning": "detect_language not available — LSP server unavailable and code_intel import failed.",
            "suggestion": "Install a language server: pip install pyright or npm i -g typescript-language-server",
        })

    detected = lang or _detect(file_path)
    if not detected:
        # R56-29: ein Verzeichnis ist keine "unbekannte Sprache" — sonst las
        # der Agent status ok + results:[] als "keine Treffer".
        _dirm = directory_message(file_path)
        if _dirm:
            return fmt_err(_dirm)
        # R39-P3-11: status ok ohne Ergebnisfeld sah wie "keine Treffer" aus.
        return fmt_ok({
            "path": file_path,
            "method": "fallback",
            "results": [],
            "warning": f"Unsupported language for {file_path}",
            "hint": "Ohne Language-Server und ohne Grammatik gibt es hier keine Ergebnisse.",
        })

    identifier = _extract_identifier(file_path, line, character)
    if not identifier:
        return fmt_ok({
            "path": file_path,
            "query": {"line": line, "character": character},
            "method": "fallback",
            "warning": "Could not extract an identifier at the given position.",
        })

    # R31-01: Scan-Wurzel ist das Verzeichnis der Datei. `_find_workspace_root`
    # steigt am Elternbaum hoch und nimmt jeden Marker — in einem Sammelverzeichnis
    # (Hermes-Scratch mit package.json) wurde daraus ein Scan ueber 5470 Eintraege
    # mit 1109 Fremdtreffern; fuer dieselbe Datei lieferten callers/impact/capsule
    # danach still 0. R29-06 hat dieselbe Klasse in `_ast_fallback_definition`
    # behoben (``Path(file_path).parent``); hier fehlte sie.
    root = str(Path(file_path).resolve().parent)
    refs = _rg_search(identifier, root)

    # R41-F9: der Definitionsort ist die Deklaration — vorher wurde der Parameter
    # in der Tool-Signatur ignoriert und immer mitgezaehlt.
    if not include_declaration:
        _self = str(Path(file_path).resolve())
        def _is_decl(r: dict) -> bool:
            f = r.get("file") or ""
            same = str(Path(f).resolve()) == _self if Path(f).is_absolute() else f == file_path
            return same and r.get("line") == int(line)
        refs = [r for r in refs if not _is_decl(r)]

    # R53-20: max_results gilt auch im Text-Fallback, mit demselben
    # total/truncated-Vertrag wie im LSP-Zweig (0 = unbegrenzt).
    total_refs = len(refs)
    truncated = None
    if max_results > 0 and total_refs > max_results:
        truncated = {
            "dropped": total_refs - max_results,
            "of": total_refs,
            "hint": "Raise max_results to see the rest.",
        }
        refs = refs[:max_results]

    by_file: Dict[str, List[dict]] = {}
    for r in refs:
        by_file.setdefault(r["file"], []).append(r)

    payload = {
        "path": file_path,
        "query": {"line": line, "character": character, "identifier": identifier},
        "method": "fallback_text",
        "warning": "LSP server unavailable, using text-based search. May include false positives.",
        "scan_root": root,
        "reference_count": len(refs),
        "total_references": total_refs,
        "files_affected": len(by_file),
        "references": refs,
        "by_file": by_file,
    }
    if truncated:
        payload["truncated"] = truncated
    return fmt_ok(payload)


# =========================================================================
# File reading
# =========================================================================


def _read_file_safe(file_path: str):
    """Read file content, returning ``(content, None)`` or ``(None, error_json)``.

    R29-03: Der Fehler stand nur im ``warning``-Feld, der Dispatcher setzte
    deshalb ``status: ok`` — eine Diagnostics-Antwort auf ein Verzeichnis sah
    wie „0 Diagnostics“ aus. Der ``error``-Schluessel macht daraus einen
    Fehlerstatus; ``warning`` bleibt fuer bestehende Aufrufer erhalten.
    """
    try:
        # R33-C1a: read_text() auf einer FIFO blockiert im open() unbegrenzt,
        # ein try/except kann das nicht abfangen. Der Regulaer-Check muss davor.
        _problem = file_problem(file_path)
        if _problem == "not_regular":
            raise OSError(f"not a regular file: {file_path}")
        if _problem == "too_large":
            raise OSError(f"file exceeds MAX_FILE_BYTES: {file_path}")
        content = Path(file_path).read_text("utf-8", errors="replace")
        return content, None
    except Exception as exc:
        message = f"cannot read {file_path}: {exc}"
        return None, _json.dumps({
            "path": file_path,
            "method": "fallback",
            "warning": str(exc),
            "error": message,
        })


# =========================================================================
# Python AST analysis
# =========================================================================


def _python_ast_analyze(content: str):
    """Walk Python AST, collect imported/used/defined names.

    Returns ``(imported, used, defined)`` sets, or ``None`` on syntax error.
    """
    import ast
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return None
    except Exception:
        logger.debug("heuristics: import lookup failed")
        return None
    imported: set[str] = set()
    used: set[str] = set()
    defined: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            # R25-07: ``from __future__ import annotations`` ist nie "unbenutzt".
            if node.module == "__future__":
                continue
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                defined.add(node.id)
            elif isinstance(node.ctx, ast.Load):
                used.add(node.id)
    return imported, used, defined


def _build_unused_import_diags(
    imported: set, used: set, defined: set, content: str,
) -> list[dict]:
    """Build diagnostics for imports that are neither used nor re-defined."""
    diagnostics: list[dict] = []
    for name in sorted(imported - used - defined):
        for i, line_text in enumerate(content.split("\n"), 1):
            # R41-F11: "os" matchte "from host import x" — Wortgrenze statt Substring.
            if _re.search(r"\b" + _re.escape(name) + r"\b", line_text) and (
                "import" in line_text or "from " in line_text
            ):
                diagnostics.append({
                    "severity": 2,
                    "message": f"Possibly unused import: {name}",
                    "range": {"start": {"line": i - 1, "character": 0},
                              "end":   {"line": i - 1, "character": len(line_text)}},
                    "source": "ast_heuristic",
                })
                break
    return diagnostics


def _tsjs_import_heuristic(content: str) -> list[dict]:
    """Token-based import-unused heuristic for TypeScript / JavaScript."""
    diagnostics: list[dict] = []
    lines = content.split("\n")
    for i, line_text in enumerate(lines, 1):
        stripped = line_text.strip()
        if stripped.startswith("import ") and "from " in stripped:
            imp = stripped.split("from")[0].split("{")[-1].split("}")[0]
            imp = imp.replace("import ", "").replace("* as ", "").strip()
            if imp and not any(imp in ln for ln in lines[i:]):
                diagnostics.append({
                    "severity": 2,
                    "message": f"Possibly unused import: {imp}",
                    "range": {"start": {"line": i - 1, "character": 0},
                              "end":   {"line": i - 1, "character": len(line_text)}},
                    "source": "ast_heuristic",
                })
    return diagnostics


def one_based_diagnostics(diagnostics: list) -> list:
    """R35-L16: LSP-Ranges sind 0-basiert, jede andere Zeilenangabe hier ist 1-basiert.

    Ohne diese Umrechnung meldete `code_diagnostics` einen Syntaxfehler in Zeile 2
    als ``range.start.line: 1``, waehrend `code_search`/`code_lsp` dieselbe Stelle
    als Zeile 2 fuehren — ein Agent, der der Zahl folgt, landet eine Zeile zu frueh.
    """
    out: list = []
    for entry in diagnostics:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        rng = entry.get("range") or {}
        start = rng.get("start") or {}
        raw = start.get("line")
        if not isinstance(raw, int):
            out.append(entry)
            continue
        fixed = dict(entry)
        fixed["line"] = raw + 1
        fixed["line_base"] = "1-based"
        new_range = dict(rng)
        new_range["start"] = {**start, "line": raw + 1}
        end = dict(rng.get("end") or {})
        if isinstance(end.get("line"), int):
            end["line"] = end["line"] + 1
        if end:
            new_range["end"] = end
        fixed["range"] = new_range
        out.append(fixed)
    return out


def _format_diagnostics_result(
    file_path: str, diagnostics: list[dict], lsp_rpc_error: Optional[dict] = None
) -> str:
    """Build the final JSON string for a diagnostics response.

    R42-P2-03: der Satz stand fest auf "LSP server unavailable". Hat der Server
    geantwortet und nur die Methode abgelehnt (-32601), war das eine erfundene
    Diagnose — und die ebenfalls erfundene Empfehlung, den Server zu pruefen.
    """
    payload: dict = {
        "path": file_path,
        "method": "ast_heuristic",
        # Befund Runde 3: 0 diagnostics aus der Heuristik sah wie "geprueft und
        # sauber" aus. degradiert + Hinweis machen die Grenze maschinenlesbar.
        "degraded": True,
        "hint": (
            "AST heuristic only (no LSP): 0 diagnostics means 'not checked', "
            "not 'clean'."
        ),
        "diagnostic_count": len(diagnostics),
        "errors": len([d for d in diagnostics if d.get("severity", 1) == 1]),
        "warnings": len([d for d in diagnostics if d.get("severity", 2) == 2]),
        "diagnostics": one_based_diagnostics(diagnostics),
    }
    if lsp_rpc_error:
        _code = lsp_rpc_error.get("code")
        _msg = lsp_rpc_error.get("message") or ""
        payload["lsp_error"] = lsp_rpc_error
        payload["warning"] = (
            f"LSP server answered but does not support {lsp_rpc_error.get('method')} "
            f"(JSON-RPC {_code} {_msg}). Diagnostics below come from a lightweight "
            "AST heuristic and are incomplete — do not report them as LSP diagnostics."
        )
    else:
        payload["warning"] = (
            "LSP server unavailable. Using lightweight AST heuristic."
        )
    return fmt_ok(payload)


def _ast_fallback_diagnostics(
    file_path: str, lang: Optional[str], lsp_rpc_error: Optional[dict] = None
) -> str:
    """Lightweight AST-based heuristic for common issues: unused imports, undefined names."""
    content, error = _read_file_safe(file_path)
    if error:
        return error
    assert content is not None  # help pyright narrow the type
    diagnostics: list[dict] = []
    if lang == "python":
        result = _python_ast_analyze(content)
        if result is not None:
            imported, used, defined = result
            diagnostics = _build_unused_import_diags(imported, used, defined, content)
        else:
            try:
                import ast as _ast_mod
                _ast_mod.parse(content)  # raises SyntaxError
            except SyntaxError as exc:
                diagnostics.append({
                    "severity": 1,
                    "message": f"Syntax error: {exc.msg}",
                    "range": {"start": {"line": (exc.lineno or 1) - 1, "character": 0},
                              "end":   {"line": (exc.lineno or 1) - 1, "character": 0}},
                    "source": "ast_heuristic",
                })
            except Exception as e:
                logger.debug("_python_import_miss_heuristic: AST parse failed: %s", e)
                pass
    elif is_tsjs(lang):
        diagnostics = _tsjs_import_heuristic(content)
    return _format_diagnostics_result(file_path, diagnostics, lsp_rpc_error=lsp_rpc_error)


def _tsc_diagnostics(file_path: str) -> Optional[list[dict]]:
    """Echte TS/JS-Diagnostics ueber ``tsc --noEmit``.

    ``typescript-language-server`` kann weder Pull (``textDocument/diagnostic``
    → -32601) noch Push (kein ``publishDiagnostics`` in 10 s; siehe
    ``references/adoption-restpunkte.md``). Statt der erfundenen
    "Possibly unused import"-Heuristik laeuft deshalb der echte Typechecker mit.

    Rueckgabe: Liste (auch leer = geprueft, keine Fehler) oder ``None``, wenn
    kein ``tsconfig.json`` oder kein ``tsc`` gefunden wurde.
    """
    import subprocess as _sp

    p = Path(file_path).resolve()
    root = None
    for candidate in [p.parent, *p.parents]:
        if (candidate / "tsconfig.json").is_file():
            root = candidate
            break
    if root is None:
        return None
    local = root / "node_modules" / ".bin" / "tsc"
    exe = str(local) if local.exists() else "tsc"
    try:
        r = _sp.run(
            [exe, "--noEmit", "--pretty", "false", "-p", str(root / "tsconfig.json")],
            cwd=str(root), capture_output=True, text=True, timeout=60,
        )
    except (OSError, _sp.SubprocessError):
        return None
    pat = _re.compile(r"^(.*?)\((\d+),(\d+)\):\s+(error|warning)\s+(TS\d+):\s+(.*)$")
    out = (r.stdout or "") + "\n" + (r.stderr or "")
    diags: list[dict] = []
    for line in out.splitlines():
        m = pat.match(line.strip())
        if not m:
            continue
        fpath, ln, col, lvl, code, msg = m.groups()
        try:
            if Path(fpath).resolve() != p:
                continue
        except OSError:
            continue
        diags.append({
            "severity": 1 if lvl == "error" else 2,
            "message": f"{code}: {msg}",
            "range": {"start": {"line": int(ln) - 1, "character": int(col) - 1},
                      "end": {"line": int(ln) - 1, "character": int(col) - 1}},
            "source": "tsc",
        })
    return diags


# =========================================================================
# AST fallback: callees
# =========================================================================


def _ast_fallback_callees(file_path: str, line: int, lang: Optional[str]) -> str:
    """AST fallback: extract call expressions from the function/method at *line*."""
    content, error = _read_file_safe(file_path)
    if error:
        return error
    assert content is not None

    callees: list[dict] = []

    if lang == "python":
        callees = _extract_python_callees(content, line)
    elif is_tsjs(lang):
        callees = _extract_ts_callees(content, line)

    if not callees:
        return fmt_ok({
            "path": file_path,
            "query": {"line": line},
            "method": "ast_heuristic",
            "warning": "Could not extract callees via AST. Ensure line points to a function/method.",
            "callees": [],
        })

    return fmt_ok({
        "path": file_path,
        "query": {"line": line},
        "method": "ast_heuristic",
        "callee_count": len(callees),
        "callees": callees,
    })


def _extract_python_callees(content: str, line: int) -> list:
    """Extract function calls from a Python function/method at given line."""
    import ast as _ast
    callees = []
    try:
        tree = _ast.parse(content)
        for node in _ast.walk(tree):
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                func_start = getattr(node, "lineno", 1)
                func_end = getattr(node, "end_lineno", func_start)
                if func_start <= line <= func_end:
                    for child in _ast.walk(node):
                        if isinstance(child, _ast.Call):
                            name = ""
                            if isinstance(child.func, _ast.Name):
                                name = child.func.id
                            elif isinstance(child.func, _ast.Attribute):
                                name = child.func.attr
                            if name:
                                callees.append({
                                    "name": name,
                                    "line": getattr(child, "lineno", func_start),
                                    "type": "call",
                                })
                    break
    except SyntaxError as e:
        logger.debug("_python_callee_heuristic: syntax error: %s", e)
        pass
    except Exception as e:
        logger.debug("_python_callee_heuristic: unexpected error: %s", e)
        pass
    return callees


def _extract_ts_callees(content: str, line: int) -> list:
    """Extract function calls from a TypeScript/JS function region."""
    import re as _re
    callees = []
    lines = content.split("\n")
    if 0 < line <= len(lines):
        for i in range(int(line) - 1, min(len(lines), line + 200)):
            ln = lines[i]
            for mtch in _re.finditer(r'([A-Za-z_]\w*)\s*\(', ln):
                cname = mtch.group(1)
                if cname not in {"if", "while", "for", "switch", "catch", "function", "return", "new"}:
                    callees.append({
                        "name": cname,
                        "line": i + 1,
                        "type": "call",
                    })
    return callees


# =========================================================================
# Formatters
# =========================================================================


def _format_definitions(defs: List[dict]) -> str:
    """Format definition results for display."""
    if not defs:
        return "No definition found."

    lines = []
    for i, d in enumerate(defs, 1):
        if not isinstance(d, dict):
            lines.append(f"{i}. <malformed entry>")
            continue
        file_path = d.get("file", d.get("path", "<unknown>"))
        line_no = d.get("line", d.get("row", 0))
        lines.append(f"{i}. {file_path}:{line_no}")
        if d.get("text"):
            lines.append(f"   {d['text']}")
        if d.get("context"):
            for ctx_line in d["context"]:
                if ctx_line.strip():
                    lines.append(f"   {ctx_line}")
    return "\n".join(lines)


def _format_references(refs: List[dict], by_file: Dict[str, List[dict]]) -> str:
    """Format references results for display."""
    if not refs:
        return "No references found."

    lines = [f"Found {len(refs)} references across {len(by_file)} file(s):"]

    for file_path, file_refs in sorted(by_file.items()):
        # Shorten path if it's within the workspace
        short = file_path
        lines.append(f"\n  {short} ({len(file_refs)} ref(s))")
        for r in file_refs:
            text = r.get("text", "") if isinstance(r, dict) else str(r)[:120]
            if not isinstance(r, dict):
                lines.append("    <malformed ref>")
                continue
            line_no = r.get("line", r.get("row", 0))
            if len(text) > 120:
                text = text[:117] + "..."
            lines.append(f"    L{line_no:>4d}  {text}")

    return "\n".join(lines)


# =========================================================================
# Exports
# =========================================================================

__all__ = [
    "_auto_detect_paren_column",
    "_auto_detect_identifier_column",
    "_ast_fallback_definition",
    "_import_detect_language",
    "_extract_identifier",
    "_rg_search",
    "_ast_fallback_references",
    "_read_file_safe",
    "_python_ast_analyze",
    "_build_unused_import_diags",
    "_tsjs_import_heuristic",
    "_format_diagnostics_result",
    "_ast_fallback_diagnostics",
    "_ast_fallback_callees",
    "_extract_python_callees",
    "_extract_ts_callees",
    "_format_definitions",
    "_format_references",
]
