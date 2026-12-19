"""tools/symbol_tests.py — TestsForSymbol tool.

Extracted from code_tools.py to reduce module size.
Follows the same pattern as tools/impact.py.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .._fmt import fmt_err, fmt_result
from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)


# ---------------------------------------------------------------------------
# C6: code_tests_for_symbol — Find tests covering a specific symbol
# ---------------------------------------------------------------------------

CODE_TESTS_FOR_SYMBOL_SCHEMA = {
    "name": "code_tests_for_symbol",
    "description": (
        "Find tests that cover a specific symbol. "
        "Returns prioritized test files with relevance scores. "
        "Use before making changes to ensure safe refactoring."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File with symbol"},
            "line": {"type": "integer", "description": "1-based line (optional with symbol)"},
            "symbol": {"type": "string"},
            "language": {"type": "string", "description": "Language"},
        },
        "required": ["path"],
    },
}


def _tests_find_references(target: str, line: int, lang: Optional[str]) -> dict:
    """Hole LSP-References direkt aus der Bridge und gruppiere nach Datei.

    Frueher lief das ueber ``code_references_tool`` und ``json.loads`` auf dem
    Rueckgabestring. Der ist ein Rich-Panel, kein JSON — der ``except`` hat den
    Fehler geschluckt und es kamen *immer* null Referenzen zurueck (``symbol:
    None``, ``coverage: none``). Die Bridge liefert die Locations als dict.
    """
    try:
        from ..lsp.bridge import get_lsp_manager
        from ..lsp_bridge import _auto_detect_identifier_column

        manager = get_lsp_manager()
        bridge = manager.get_bridge(lang, target) if lang else None
        if bridge is None or not bridge.ensure_initialized():
            return {}
        col = _auto_detect_identifier_column(target, line - 1) or 1
        refs = bridge.find_references(target, line - 1, col - 1, include_declaration=False)
    except Exception as exc:
        logger.debug("code_tests_for_symbol: refs err: %s", exc)
        return {}

    if not refs:
        return {}

    by_file: dict = {}
    for loc in refs:
        fpath = loc.get("file") or loc.get("uri", "")
        if fpath:
            by_file.setdefault(fpath, []).append(loc)
    return by_file


def _tests_text_fallback(target_path: str, symbol_name: str, limit: int = 20) -> dict:
    """Textsuche in Testdateien, wenn der LSP keine Referenzen liefert (R33-A5)."""
    out: dict = {}
    # Wurzel: das naechste Elternverzeichnis mit tests/ (oder mit Projektmarker),
    # hoechstens 4 Ebenen ueber der Datei. Ohne Grenze lief rglob bei einem
    # tmp-Pfad bis /home/jo und lieferte fremde Testdateien als "Tests fuer orphan".
    try:
        start = Path(target_path).resolve().parent
        root = None
        chain = [start, *start.parents]
        for cand in chain[:5]:
            if (cand / "tests").is_dir() or (cand / "test").is_dir() or (cand / "spec").is_dir():
                root = cand
                break
        if root is None:
            for cand in chain[:5]:
                if (cand / ".git").exists() or (cand / "pyproject.toml").exists():
                    root = cand
                    break
        if root is None:
            return {}
    except Exception:  # noqa: BLE001
        return {}
    try:
        candidates = root.rglob("*")
        for p in candidates:
            try:
                if len(out) >= limit:
                    break
                if not p.is_file() or p.suffix not in (".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".rt"):
                    continue
                # Nur Testdateien: Name (test_x / x_test / x.spec) oder ein
                # Testverzeichnis im Pfad. NICHT der volle Pfad — sonst matcht
                # jedes tmp-Verzeichnis "test_..." und der Fallback findet sich
                # selbst.
                name_hit = bool(re.search(r"(^test_|_test\.|\.test\.|\.spec\.|(^|_)spec\.)", p.name, re.IGNORECASE))
                dir_hit = any(
                    part.lower() in ("tests", "test", "__tests__", "spec", "specs")
                    for part in p.parts[:-1]
                )
                if not (name_hit or dir_hit):
                    continue
                text = p.read_text("utf-8", errors="replace")
                if symbol_name not in text:
                    continue
                hits = [
                    {"file": str(p), "line": i + 1, "text": ln.strip()[:120]}
                    for i, ln in enumerate(text.splitlines())
                    if symbol_name in ln
                ]
                if hits:
                    out[str(p)] = hits
            except OSError:
                continue
    except OSError:
        return {}
    return out


def _tests_find_symbol_name(target: str, line: int, lang: Optional[str]) -> Optional[str]:
    """Ermittle den Symbol-Namen aus code_symbols.

    Zwei Fehler steckten hier: der Aufruf holte das Panel statt JSON
    (``_raw`` fehlte, der ``except`` schluckte den Fehler) und die Feldnamen
    waren ``start_line``/``end_line`` statt ``line``/``end_line`` — dadurch
    kam nie ein Treffer zurueck, auch mit korrektem JSON.
    """
    try:
        from ..code_tools import code_symbols_tool

        sym_data = json.loads(
            code_symbols_tool(
                target, pattern=None, kind=None, language=lang, include_body=True, _raw=True
            )
        )
        symbols = sym_data.get("symbols", []) if isinstance(sym_data, dict) else []
        for sym in symbols:
            start = sym.get("line") or sym.get("start_line") or 0
            end = sym.get("end_line") or start
            if start <= line <= end:
                return sym.get("name")
    except Exception as exc:  # noqa: BLE001 — darf das Tool nie killen
        logger.debug("code_tests_for_symbol: symbol name err: %s", exc)
    return None


def _calc_test_score(fpath: str, target: Path, symbol_name: Optional[str], ref_count: int) -> int:
    """Berechne Relevanz-Score einer Test-Datei für ein Symbol."""
    score = ref_count
    if str(target.parent) == str(Path(fpath).parent):
        score += 1
    if symbol_name:
        stem = Path(fpath).stem.lower()
        if symbol_name.lower() in stem or symbol_name.lower() in fpath.lower():
            score += 2
        try:
            if symbol_name in Path(fpath).read_text("utf-8", errors="replace"):
                score += 1
        except Exception:
            pass
    return score


def _tests_filter_and_score(by_file: dict, target: Path, symbol_name: Optional[str]) -> list:
    """Filtere by_file auf Test-Dateien und berechne Relevanz-Scores."""
    test_pat = re.compile(r'(?:test|spec|__tests__|\.test\.|\.spec\.)', re.IGNORECASE)
    test_entries = []
    for fpath, locations in sorted(by_file.items(), key=lambda kv: -len(kv[1])):
        if not test_pat.search(fpath):
            continue
        ref_count = len(locations)
        score = _calc_test_score(fpath, target, symbol_name, ref_count)
        # Describe-Blöcke lesen
        describe_blocks = []
        try:
            lines = Path(fpath).read_text("utf-8", errors="replace").split("\n")
            describe_blocks = [ln.strip() for ln in lines[:30]
                              if any(kw in ln.lower() for kw in ("describe", "it(", "test(", "context"))][:5]
        except Exception:
            pass
        test_entries.append({
            "path": fpath, "score": score,
            "relevance": "direct" if score >= 5 else ("high" if score >= 3 else ("medium" if score >= 2 else "low")),
            "test_count": ref_count,
            "describe_blocks": describe_blocks,
        })
    test_entries.sort(key=lambda t: -t["score"])
    return test_entries


def _tests_calc_coverage(test_entries: list) -> str:
    """Berechne Coverage-Estimate aus max Score."""
    if not test_entries:
        return "none"
    ms = test_entries[0]["score"]
    return "high" if ms >= 6 else ("medium" if ms >= 3 else "low")


def code_tests_for_symbol_tool(
    path: str, line: int = 0, language: Optional[str] = None, _raw: bool = False,
    symbol: Optional[str] = None,
) -> str:
    """Find and prioritize tests related to a symbol. Returns test files with relevance scores.

    ``symbol`` (R29-01): loest den Namen auf Datei/Zeile auf, damit die
    naheliegende Frage ``tests_for_symbol symbol=main`` ohne Zwischenschritt
    ueber ``code_search op=symbols`` funktioniert — gleiches Muster wie
    ``code_impact_tool`` (R28-04).
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    # R42-P3-C20: ohne ``line`` und ohne ``symbol`` blieb ``line = 0``, die
    # Referenzsuche lief ins Leere und der Payload meldete "0 Tests / status ok".
    # "Keine Position" ist ein Eingabefehler, kein Testergebnis.
    if not line and not symbol:
        return fmt_err(
            "code_tests_for_symbol: line or symbol required — without a position "
            "the tool cannot know which symbol to look for, and '0 tests' would "
            "not mean 'untested'"
        )

    if symbol and not line:
        from .symbols_extractor import locate_symbol

        resolved_file, resolved_line, resolve_error = locate_symbol(
            str(target), symbol, language,
        )
        if resolve_error:
            return fmt_err(resolve_error)
        if resolved_file:
            target = Path(resolved_file).expanduser().resolve()
        line = int(resolved_line or 0)
        if not line:
            return fmt_err(
                f"Symbol '{symbol}' konnte nicht auf eine Zeile aufgeloest werden — pass line="
            )

    try:
        from ..lsp_bridge import code_references_tool  # noqa: F401
    except ImportError:
        return fmt_err("lsp_bridge not available")

    from ..code_tools import detect_language

    lang = language or detect_language(str(target))

    # 1. Symbol zuerst bestimmen (AST), dann Referenzen (LSP)
    symbol_name = symbol or _tests_find_symbol_name(str(target), line, lang)

    # 2. Referenzen ueber den LSP
    by_file = _tests_find_references(str(target), line, lang)
    method = "lsp"

    # 3. R33-A5: pylsp meldet fuer Symbole aus anderen Modulen oft 0
    # Referenzen. Dann in den Testdateien der Projektwurzel nach dem Namen
    # suchen — sonst meldet das Tool "0 Tests" bei 56 Textstellen.
    if symbol_name and not _tests_filter_and_score(by_file, target, symbol_name):
        fallback = _tests_text_fallback(str(target), symbol_name)
        if fallback:
            by_file = fallback
            method = "text-fallback"

    # 4. Filter + score for test files
    test_entries = _tests_filter_and_score(by_file, target, symbol_name) if by_file else []

    # 5. Coverage estimate
    coverage = _tests_calc_coverage(test_entries)

    return fmt_result({
        "status": "ok",
        "symbol": symbol_name,
        "path": str(target),
        "method": method,
        "test_files": test_entries[:10],
        "total_tests_found": len(test_entries),
        "coverage_estimate": coverage,
    }, raw=_raw)


def _handle_code_tests_for_symbol(args, **kw):
    return code_tests_for_symbol_tool(
        path=args.get("path", ""),
        line=args.get("line") or 0,
        language=args.get("language"),
        # R29-01: symbol alternativ zu line (Aufloesung via locate_symbol)
        symbol=args.get("symbol"),
        # siehe _handle_code_symbols: maschinenlesbares JSON nur mit _raw
        _raw=bool(args.get("_raw", False)),
    )
