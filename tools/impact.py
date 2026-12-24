"""tools/impact.py — Blast radius, PR impact, and impact analysis tools.

Extracted from code_tools.py to reduce module size.
Follows the same pattern as tools/unused.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from .._fmt import fmt_err, fmt_json, fmt_ok, fmt_report
from .._logging import setup_logger as _setup_code_intel_logger
from .language import _get_language, _get_parser, detect_language  # noqa: E402
from .symbol_tests import code_tests_for_symbol_tool  # noqa: E402

logger = _setup_code_intel_logger(__name__)


# ---------------------------------------------------------------------------
# B2: code_impact — Impact analysis for symbol or file changes
# ---------------------------------------------------------------------------

CODE_IMPACT_SCHEMA = {
    "name": "code_impact",
    "description": (
        "Impact analysis before refactors or API changes. For a symbol or file, shows "
        "affected files, reference counts, test coverage, and confidence level. "
        "Use BEFORE making changes to understand blast radius."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file or directory path"},
            "line": {"type": "integer", "description": "1-based line number of the symbol to analyze"},
            "symbol": {
                "type": "string",
                "description": "Symbol name — resolved when line= is omitted.",
            },
            "language": {"type": "string", "description": "Language override"},
        },
        "required": ["path"],
    },
}


def _impact_file_level(target, language, base_r, _json):
    """Analyze imports for file-level impact analysis.

    R33-A12: ``reference_count`` zaehlte die Import-Statements **in** der Datei
    und es gab kein ``files``-Feld — der Aufrufer las "x Referenzen" und hatte
    keine Liste. Impact einer Datei sind die Dateien, die sie importieren
    (Umkehrkanten des Import-Graphen); die eigenen Importe stehen getrennt in
    ``imports_in_file``.
    """
    try:
        lang = language or detect_language(str(target))
        from ..code_tools import code_search_tool  # lazy: avoid circular import

        search_json = code_search_tool(str(target), preset="imports", language=lang, _raw=True)
        search_data = _json.loads(search_json) if isinstance(search_json, str) else search_json
        if isinstance(search_data, dict):
            own_imports = len(search_data.get("results") or search_data.get("matches") or [])
        elif isinstance(search_data, list):
            own_imports = len(search_data)
        else:
            own_imports = 0

        importers: list[str] = []
        try:
            from .._import_graph import ImportGraph
            from ..lsp.bridge import _find_workspace_root

            root = _find_workspace_root(str(target))
            graph = ImportGraph(str(root))
            graph.scan(depth=3)
            graph.parse_all()
            key = str(Path(target).resolve())
            importers = sorted(node for node, deps in graph.graph.items() if key in (deps or ()))
        except Exception as exc:  # noqa: BLE001 — Umkehrsuche ist Bonus, kein Muss
            logger.debug("code_impact: reverse import lookup failed: %s", exc)

        base_r["reference_count"] = len(importers)
        base_r["reference_type"] = "file-level"
        base_r["imports_in_file"] = own_imports
        base_r["files"] = importers[:50]
        base_r["file_count"] = len(importers)
        base_r["note"] = (
            "Dateiebene ohne Symbol: 'files' sind Dateien, die diese Datei "
            "importieren (Import-Graph, Tiefe 3); 'imports_in_file' zaehlt ihre "
            "eigenen Importe. Fuer Aufrufer einer Funktion: symbol= mitgeben."
        )
        return fmt_json(base_r)
    except Exception as exc:
        return fmt_err(f"Unable to analyze imports: {exc}")


_IMPACT_SCAN_EXTS = (".py", ".pyi", ".ts", ".tsx", ".mts", ".cts", ".js", ".jsx",
                     ".mjs", ".cjs", ".go", ".rs", ".rt", ".java")


def _impact_ast_fallback(target: Path, name: str, line: int) -> tuple:
    """Textbasierter Notfall-Zaehler fuer impact (R42-P2-06).

    Reines Wort-Zaehlen im Nachbarverzeichnis, ohne LSP: findet jede Datei, in
    der ``name`` als ganzes Wort vorkommt. Das ist grob (Treffer in Kommentaren
    und Strings zaehlen mit), aber es ist die Wahrheit ueber den Aufruf statt
    eines blinden "0 Referenzen, risk low".
    """
    import re as _re

    # R43-W4-P2-03: die Suche lief nur unter ``target.parent`` — ein Aufrufer im
    # Schwesterverzeichnis (tests/) fehlte und die Zahl sah vollstaendig aus.
    # Jetzt ab der Projektwurzel (naechstes Verzeichnis mit .git/package.json/
    # pyproject.toml), hoechstens eine Ebene ueber ``target.parent``.
    from .._limits import file_problem as _file_problem
    from .base import _find_project_root

    try:
        root = Path(_find_project_root(str(target)))
        if not str(root) or root == Path(""):
            root = target.parent
    except Exception:  # noqa: BLE001 — Root ist Bonus
        root = target.parent
    pattern = _re.compile(r"(?<![\w$])" + _re.escape(name) + r"(?![\w$])")
    hits: dict = {}
    scanned = 0
    for ext in _IMPACT_SCAN_EXTS:
        for f in root.glob(f"**/*{ext}"):
            if scanned >= 400:
                return hits, scanned, True, str(root)
            if any(p in str(f) for p in ("node_modules", ".venv", "__pycache__", ".git")):
                continue
            scanned += 1
            # R45-B-01: ohne diesen Guard blockierte eine FIFO im Suchbaum den
            # ganzen Op (read_text oeffnet und wartet); sechste Lesestelle
            # derselben Klasse nach R44-03.
            if _file_problem(f) is not None:
                continue
            try:
                text = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for no, source_line in enumerate(text.splitlines(), start=1):
                if not pattern.search(source_line):
                    continue
                if f == target and no == line:
                    continue  # die Deklaration selbst
                hits.setdefault(str(f), []).append({"line": no})
    return hits, scanned, False, str(root)


def code_impact_tool(
    path: str, line: int = 0, language: Optional[str] = None,
    symbol: Optional[str] = None,
) -> str:
    """Impact analysis for a symbol or file. Returns affected files, reference counts, test coverage.

    R28-04: ``symbol`` stand im Gruppenschema (fuer callers/callees), wurde hier
    aber nicht gelesen. Der Aufruf kam als dateiweite Analyse mit
    ``risk_level: low`` und ``status: ok`` zurueck — eine falsche Antwort auf
    "was bricht, wenn ich X aendere".
    """
    import json as _json

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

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

    base_r = {
        "path": str(target),
        "files_affected": [],
        "test_files": [],
        "reference_count": 0,
        "direct_refs": 0,
        "indirect_refs": 0,
        "risk_level": "low",
        "confidence": "low",
    }

    # File-level: count imports via tree-sitter
    if line == 0:
        return _impact_file_level(target, language, base_r, _json)

    # Symbol-level: use LSP bridge directly (avoids fmt_ok wrapping)
    try:
        from ..lsp_bridge import (
            LSPBridge,
            _auto_detect_identifier_column,
            _detect_language_for_lsp,
            get_lsp_manager,
        )
    except ImportError:
        return fmt_err("lsp_bridge not available")

    lang = language or _detect_language_for_lsp(str(target)) or detect_language(str(target))
    by_file = {}
    lsp_error: Optional[str] = None
    try:
        manager = get_lsp_manager()
        bridge = manager.get_bridge(lang, str(target)) if lang else None
        if bridge and bridge.ensure_initialized():
            col = _auto_detect_identifier_column(str(target), int(line) - 1) or 1
            locations = bridge.find_references(str(target), line - 1, col - 1, include_declaration=False)
            if locations:
                for loc in locations:
                    fpath = LSPBridge._uri_to_path(loc.get("uri", ""))
                    if not fpath:
                        continue
                    rng = loc.get("range", {}) or {}
                    start = rng.get("start", {}) or {}
                    ref_line = start.get("line", 0) + 1
                    by_file.setdefault(fpath, []).append({"line": ref_line})
            else:
                lsp_error = f"{bridge.command} lieferte keine Referenz"
        else:
            lsp_error = f"kein LSP-Bridge fuer language={lang}"
    except Exception as exc:
        # R42-P2-06: vorher war ein LSP-Fehler ein harter fmt_err — ohne LSP gab
        # es aber gar keinen zweiten Weg, also war "0 Referenzen, risk low"
        # die einzige Antwort. Jetzt: Fehler merken, Text-Fallback rechnen.
        lsp_error = f"{type(exc).__name__}: {exc}"

    reference_type = "lsp"
    warnings: list = []
    if not by_file:
        # R42-P2-06: "0, risk low, ok" ohne Herkunft ist die falsche Antwort.
        reference_type = "ast_fallback"
        from ..lsp.heuristics import _extract_identifier

        try:
            name = symbol or _extract_identifier(str(target), int(line), None) or ""
        except Exception:  # noqa: BLE001 — Name ist Bonus
            name = symbol or ""
        if name:
            fallback_hits, _scanned, _capped, _root_hint = _impact_ast_fallback(
                target, name, int(line)
            )
            if fallback_hits:
                by_file = fallback_hits
            warnings.append(
                f"references counted by AST/text fallback ({lsp_error or 'LSP ohne Treffer'}) — "
                f"Treffer in Kommentaren und Strings zaehlen mit, die eigene "
                f"Deklarationszeile ist ausgenommen; Suchwurzel: {_root_hint}"
            )
        else:
            warnings.append(
                f"kein Symbolname bestimmbar ({lsp_error or 'LSP ohne Treffer'}) — "
                "reference_count ist NICHT belegt"
            )

    direct_refs = 0
    test_files = []
    files_affected = []
    for fpath, locations in sorted(by_file.items(), key=lambda kv: -len(kv[1])):
        cnt = len(locations)
        direct_refs += cnt
        is_test = "test" in fpath.lower() or "spec" in fpath.lower()
        files_affected.append({"path": fpath, "reference_count": cnt, "test": is_test})
        if is_test:
            test_files.append(fpath)

    b = {
        **base_r,
        "direct_refs": direct_refs,
        "reference_count": direct_refs,
        "files_affected": files_affected[:20],
        "test_files": test_files[:10],
        # R42-P2-06: die Herkunft der Zahl gehoert in den Payload — "0" aus
        # einem kaputten LSP ist nicht dasselbe wie "0" aus einer Zaehlung.
        "reference_type": reference_type,
    }
    if len(files_affected) > 20:
        b["truncated"] = {"dropped": len(files_affected) - 20, "of": len(files_affected)}
    if warnings:
        b["warning"] = " ".join(warnings)
    if reference_type != "lsp":
        b["confidence"] = "low"
        b["risk_level"] = "high" if direct_refs > 30 else ("medium" if direct_refs > 3 else "low")
        b["risk_basis"] = "ast_fallback"
    else:
        b["confidence"] = "high" if direct_refs > 10 else ("medium" if direct_refs > 3 else "low")
        b["risk_level"] = "high" if direct_refs > 30 else ("medium" if direct_refs > 10 else "low")

    cg_name = symbol or ""
    if not cg_name:
        try:
            cg_name = _symbol_name_at(target, lang, int(line)) or ""
        except Exception:  # noqa: BLE001 — Name ist Bonus
            cg_name = ""
    if not cg_name:
        try:
            from ..lsp.heuristics import _extract_identifier

            cg_name = _extract_identifier(str(target), int(line), None) or ""
        except Exception:  # noqa: BLE001 — Name ist Bonus
            cg_name = ""
    if cg_name:
        try:
            from .._call_graph import analyze_symbol_impact

            cg_data = analyze_symbol_impact(str(target), cg_name, depth=3)
            b["call_graph"] = {
                "symbol": cg_name,
                "direct_callers": cg_data.get("direct_callers"),
                "transitive_callers": cg_data.get("transitive_callers"),
                "implementers": cg_data.get("implementers"),
                "affected_tests": cg_data.get("affected_tests", []),
                "risk_score": cg_data.get("risk_score", 0),
                "risk_level": cg_data.get("risk_level", "low"),
                "index": cg_data.get("index"),
            }
        except Exception as exc:  # noqa: BLE001
            logger.debug("code_impact: call graph failed: %s", exc)
    return fmt_json(b)


def _handle_code_impact(args, **kw):
    return code_impact_tool(
        path=args.get("path", ""),
        line=args.get("line", 0),
        language=args.get("language"),
        symbol=args.get("symbol"),
    )


# ---------------------------------------------------------------------------
# B4: code_blast_radius — Blast Radius Analysis
# ---------------------------------------------------------------------------


def _symbol_name_at(target: Path, lang: str | None, line: int) -> Optional[str]:
    """Name des Symbols, das die Zeile enthaelt (naechste Definition davor).

    R17-09: ``blast_radius`` meldete als ``symbol`` den **Dateinamen**
    (``target.name``), was bei einer Datei mit mehreren Funktionen irrefuehrt.
    """
    try:
        from .symbols_extractor import _symbols_extract_single

        if not lang:
            return None
        symbols, _total, _skip = _symbols_extract_single(target, lang, None, None, False, None)
    except Exception as exc:  # noqa: BLE001 — Namensermittlung darf nicht kippen
        logger.debug("code_blast_radius: symbol name lookup failed: %s", exc)
        return None
    kinds = {"function", "method", "class", "interface", "struct", "trait", "type", "enum"}
    best: tuple[int, str] | None = None
    for sym in symbols:
        sym_line = sym.get("line")
        if not isinstance(sym_line, int) or sym_line > line:
            continue
        if sym.get("kind") not in kinds:
            continue
        if best is None or sym_line > best[0]:
            best = (sym_line, str(sym.get("name")))
    return best[1] if best else None


def code_blast_radius_tool(
    path: str,
    line: int = 0,
    character: int = 0,
    depth: int = 3,
    language: str = "",
    test_coverage: bool = True,
    symbol: str = "",
) -> str:
    """Analyze blast radius of a symbol — what breaks if you change it.

    Combines LSP callHierarchy (direct callers) + ImportGraph (transitive)
    + test coverage analysis to provide a complete impact report.

    Args:
        path: Absolute file path or project directory.
        line: 1-based line number (optional, siehe symbol).
        character: 1-based column (auto-detected if omitted).
        depth: Maximum transitive depth (default: 3, max: 5).
        language: Language override.
        symbol: Symbolname — Alternative zu line (R12-02).

    Returns:
        Formatted impact report.

    """
    import json as _json
    from pathlib import Path as _Path

    target = _Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    from .symbols_extractor import resolve_target_line

    resolved_path, resolved_line, symbol_problem = resolve_target_line(
        path, line, symbol or None, language or None,
    )
    if symbol_problem:
        return fmt_err(symbol_problem)
    if not resolved_line:
        return fmt_err("code_blast_radius: line or symbol required — pass symbol= or line=")
    path = resolved_path or path
    target = _Path(path).expanduser().resolve()
    line = int(resolved_line)

    lang = language
    if not lang:
        lang = detect_language(str(target))
    if not lang:
        return fmt_err("Could not detect language")

    depth = min(depth, 5)

    # Step 1: Direct callers via LSP callHierarchy
    from ..lsp_bridge import (
        LSPBridge,
        _auto_detect_identifier_column,
        _detect_language_for_lsp,
        get_lsp_manager,
    )

    col = character
    if not col:
        col = _auto_detect_identifier_column(str(target), int(line) - 1) or 1

    lsp_lang = language or _detect_language_for_lsp(str(target))
    direct_callers = []
    manager = get_lsp_manager()
    bridge = manager.get_bridge(lsp_lang, str(target)) if lsp_lang else None
    if bridge and bridge.ensure_initialized():
        try:
            items = bridge.incoming_calls(str(target), line - 1, col - 1)
            if items:
                for item in items:
                    file_path = LSPBridge._uri_to_path(item.get("uri", ""))
                    direct_callers.append(
                        {
                            "file": file_path,
                            "line": (item.get("range", {}) or {}).get("start", {}).get("line", 0) + 1,
                            "name": item.get("name", "?"),
                        }
                    )
        except Exception:
            logger.debug("code_blast_radius: LSP callHierarchy direct callers failed")

    # R17-09: Ohne Fallback blieb direct_callers bei 0 und der Op empfahl
    # "Low impact — appears unused or private", obwohl die Funktion aufgerufen
    # wird. callers hat diesen Fallback seit R12; blast_radius hatte ihn nicht.
    caller_method = "lsp_call_hierarchy" if direct_callers else None
    if not direct_callers:
        try:
            from ..lsp.call_hierarchy import _fallback_reference_callers

            for item in _fallback_reference_callers(target, line, col, lsp_lang) or []:
                direct_callers.append({
                    "file": item.get("file"),
                    "line": item.get("line"),
                    "text": item.get("text") or "?",
                })
            if direct_callers:
                caller_method = "references"
        except Exception as exc:  # noqa: BLE001
            logger.debug("code_blast_radius: reference fallback failed: %s", exc)

    # Step 2: Transitive callers via ImportGraph
    transitive = {}
    try:
        from .._import_graph import ImportGraph

        g = ImportGraph(str(target.parent))
        g.scan(depth=5)
        tr = g.analyze_blast_radius(str(target), depth=depth)
        if tr["total"] > 0:
            transitive = tr
    except Exception:
        logger.debug("code_blast_radius: ImportGraph transitive analysis failed")

    # Step 2b: Persistenter AST-Call-Graph (calls/implements, SHA-256-inkrementell)
    cg: dict = {}
    cg_symbol = _symbol_name_at(target, lang, line) or ""
    if cg_symbol:
        try:
            from .._call_graph import analyze_symbol_impact

            cg = analyze_symbol_impact(str(target), cg_symbol, depth=depth)
        except Exception as exc:  # noqa: BLE001
            logger.debug("code_blast_radius: call graph failed: %s", exc)
            cg = {}
    cg_direct = int((cg.get("direct_callers") or {}).get("count", 0) or 0)
    cg_trans = int((cg.get("transitive_callers") or {}).get("count", 0) or 0)
    cg_impl = int((cg.get("implementers") or {}).get("count", 0) or 0)
    cg_tests = list(cg.get("affected_tests") or [])

    # Step 3: Tests via code_tests_for_symbol_tool
    tests_found = []
    if test_coverage:
        try:
            tests_raw = code_tests_for_symbol_tool(
                path=str(target), line=line, language=lang, _raw=True
            )
            if tests_raw:
                try:
                    tests_data = _json.loads(tests_raw)
                    # Das Tool liefert "test_files"; "tests" war der alte,
                    # nie existierende Schluessel — deshalb blieb die
                    # Testabdeckung in blast_radius immer leer.
                    tests_found = tests_data.get("test_files") or tests_data.get("tests") or []
                except Exception:
                    logger.debug("code_blast_radius: tests_data parse failed")
        except Exception:
            logger.debug("code_blast_radius: code_tests_for_symbol_tool failed")

    if not tests_found and cg_tests:
        tests_found = [{"file": p, "source": "call_graph"} for p in cg_tests]

    # Step 4: Impact classification
    nc = len(direct_callers)
    tc = transitive.get("total", 0)
    if nc > 10 or tc > 20 or cg_direct > 10 or cg_trans > 20:
        impact = "HIGH"
    elif nc > 0 or tc > 0 or cg_direct > 0 or cg_trans > 0 or cg_impl > 0:
        impact = "MEDIUM"
    else:
        impact = "LOW"

    result = {
        "symbol": _symbol_name_at(target, lang, line) or target.name,
        "path": str(target),
        "line": line,
        "impact": impact,
        "depth": depth,
        "depth_note": (
            "depth 0: nur direkte Aufrufer — der transitive Anteil wurde nicht "
            "ausgewertet, 'impact' ist damit eine Untergrenze."
            if depth < 1 else None
        ),
        "direct_callers": {
            "count": len(direct_callers),
            "method": caller_method,
            "items": direct_callers[:50],
        },
        "transitive_importers": {
            # R30-01: das ist der Datei-Import-Graph (ImportGraph), nicht die
            # Aufrufkette. Vorher hiess das Feld "transitive_callers" und
            # lieferte Dateipfade, die ein Agent fuer Funktionen hielt.
            "count": tc,
            "unit": "files",
            "method": "import_graph",
            "levels": {str(k): v for k, v in transitive.get("levels", {}).items()},
            "hint": (
                "Dateien, die dieses Ziel transitiv importieren. Fuer transitive "
                "Aufrufer: code_graph op=call_hierarchy direction=incoming "
                "(braucht einen Language-Server)."
            ),
        },
        "test_coverage": {
            "count": len(tests_found),
            "items": tests_found[:20],
        },
        "call_graph": {
            "symbol": cg_symbol,
            "direct_callers": cg.get("direct_callers") or {"count": 0, "items": []},
            "transitive_callers": cg.get("transitive_callers") or {
                "count": 0, "levels": {}, "max_depth_reached": False,
            },
            "implementers": cg.get("implementers") or {"count": 0, "items": []},
            "affected_tests": cg_tests,
            "risk_score": int(cg.get("risk_score", 0) or 0),
            "risk_level": str(cg.get("risk_level", "low") or "low"),
            "index": cg.get("index"),
            "source": "ast_call_graph (calls/implements, .code_intel/callgraph.db)",
        },
        "risk_score": int(cg.get("risk_score", 0) or 0),
        "risk_level": str(cg.get("risk_level", "low") or "low"),
        "recommendation": "",
    }

    if impact == "HIGH":
        result["recommendation"] = "High impact — review all callers before making changes."
    elif tc > 0 and not tests_found:
        result["recommendation"] = "Untested transitive importers — add tests first."
    elif cg_direct > 0 and not direct_callers:
        result["recommendation"] = (
            "AST call graph found callers (no LSP callHierarchy) — "
            "review them before changes."
        )
    elif not direct_callers and cg_direct == 0 and cg_trans == 0 and cg_impl == 0:
        result["recommendation"] = "Low impact — appears unused or private."

    return fmt_report(result, title="💥 Blast Radius")


CODE_BLAST_RADIUS_SCHEMA = {
    "name": "code_blast_radius",
    "description": "Analyze blast radius — what breaks if you change a symbol."
    "Combines LSP callHierarchy (direct callers), ImportGraph (transitive), "
    "a persistent AST call graph (calls/implements, affects tests, risk score), "
    "and test coverage analysis.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path"},
            "line": {"type": "integer", "description": "1-based line number"},
            "character": {"type": "integer", "description": "1-based column (auto-detected if omitted)"},
            "depth": {"type": "integer", "description": "Max transitive depth (default: 3, max: 5)"},
            "language": {"type": "string", "description": "Language override"},
            "test_coverage": {"type": "boolean", "description": "Include test coverage analysis (default: true)"},
            "symbol": {"type": "string", "description": "Symbol name — resolves line= when omitted."},
        },
        "required": ["path"],
    },
}


def _handle_code_blast_radius(args, **kw):
    return code_blast_radius_tool(
        path=args.get("path", ""),
        # R12-02: Default war 1 — ohne line wurde still Zeile 1 analysiert,
        # statt symbol aufzuloesen oder line zu verlangen.
        line=args.get("line", 0),
        character=args.get("character", 0),
        depth=args.get("depth", 3),
        language=args.get("language", ""),
        test_coverage=args.get("test_coverage", True),
        symbol=args.get("symbol", ""),
    )


# ---------------------------------------------------------------------------
# C1: code_pr_impact — PR Impact Analysis (git diff + ImportGraph)
# ---------------------------------------------------------------------------


def _detect_base_branch(
    auto_detect: bool,
    base_branch: str,
    root: str,
) -> str:
    """Auto-detect the base git branch (main/develop/release).

    Returns the detected branch name, or the original base_branch if
    auto-detect is disabled or fails.
    """
    import subprocess as _sp
    from pathlib import Path as _Path

    if auto_detect:
        try:
            result = _sp.run(
                ["git", "branch", "-r"],
                capture_output=True,
                text=True,
                cwd=str(_Path(root).expanduser().resolve()),
                timeout=5,
            )
            if result.returncode == 0:
                for candidate in ["origin/main", "origin/develop", "origin/release", "origin/master"]:
                    if candidate in result.stdout:
                        base_branch = candidate.replace("origin/", "")
                        break
            # Fallback: check local branches (git branch --list)
            if not base_branch or base_branch == "main":
                local_result = _sp.run(
                    ["git", "branch", "--list", "main", "master", "develop", "release"],
                    capture_output=True,
                    text=True,
                    cwd=str(_Path(root).expanduser().resolve()),
                    timeout=5,
                )
                if local_result.returncode == 0:
                    for candidate in ["main", "master", "develop", "release"]:
                        if candidate in local_result.stdout:
                            base_branch = candidate
                            break
        except Exception:
            logger.debug("code_pr_impact: auto-detect base branch failed, using default")
    return base_branch


def _git_diff_changed_files(
    base_branch: str,
    root: Path,
    max_files: int,
) -> tuple:
    """Run git diff and parse changed source files.

    Returns ``(diff_output, changed_list, total_changed)`` on success.

    On git errors returns ``(None, None, 0, error_msg)``.
    On no changes returns ``("", [], 0, ok_msg)``.
    """
    import subprocess as _sp

    # --- git diff ---
    try:
        diff_result = _sp.run(
            [
                "git",
                "diff",
                base_branch,
                "--diff-filter=AMDR",
                "--",
                "*.py",
                "*.ts",
                "*.tsx",
                "*.js",
                "*.jsx",
                "*.go",
                "*.rs",
            ],
            capture_output=True,
            text=True,
            cwd=str(root),
            timeout=30,
        )
        if diff_result.returncode != 0:
            return None, None, 0, fmt_err(f"git diff failed: {diff_result.stderr.strip() or 'unknown error'}")
        diff_output = diff_result.stdout
    except FileNotFoundError:
        return None, None, 0, fmt_err("Not a git repository or git not installed")
    except _sp.TimeoutExpired:
        return None, None, 0, fmt_err("git diff timed out")

    if not diff_output.strip():
        return "", [], 0, fmt_ok({"message": f"No changes detected against {base_branch}", "changes": []})

    # --- parse changed files ---
    changed_files: set = set()
    pending_old: Optional[str] = None
    for line in diff_output.splitlines():
        if line.startswith("--- "):
            pending_old = line[4:].strip()
            continue
        if line.startswith("+++ "):
            rest = line[4:].strip()
            if rest == "/dev/null":
                # R32-B6: geloeschte Datei bleibt relevant fuer den Blast-Radius.
                if pending_old and pending_old.startswith("a/"):
                    changed_files.add(_unquote_git_path(pending_old[2:]))
                continue
            name = rest[2:] if rest.startswith("b/") else rest
            if name and not name.startswith("/dev"):
                changed_files.add(_unquote_git_path(name))

    if not changed_files:
        return "", [], 0, fmt_ok({"message": "No source files changed", "changes": []})

    changed_list = sorted(changed_files)[:max_files or None]
    total_changed = len(changed_files)
    return diff_output, changed_list, total_changed, None


def code_pr_impact_tool(
    base_branch: str = "main",
    auto_detect: bool = True,
    path: str = ".",
    max_files: int = 10,
) -> str:
    """Analyze the impact of a PR by combining git diff with ImportGraph.

    Shows changed functions, blast radius, test coverage, reviewers,
    and a suggested commit message.

    Args:
        base_branch: Git base branch to diff against (default: "main").
        auto_detect: Auto-detect base branch via git (main/develop/release) before falling back to base_branch. (default: True).
        path: Project root path (default: current dir).
        max_files: Max files to analyze in large diffs (default: 10).

    Returns:
        Formatted impact report.

    """
    from pathlib import Path as _Path

    # R43-W4-P3-09: max_files=0/-1 lief durch ("Large diff (1 files) - showing
    # top 0") und schnitt die letzte Datei weg, ohne Fehler.
    if not isinstance(max_files, int) or max_files < 1:
        return fmt_err(
            f"code_pr_impact: max_files must be >= 1 (got {max_files!r})."
        )

    # Step 1: Auto-detect base branch
    base_branch = _detect_base_branch(auto_detect, base_branch, path)

    root = _Path(path).expanduser().resolve()
    # R37-01: dieselbe Klasse wie R33-B2 (workspace_summary). ``exists()``
    # genuegt nicht — ImportGraph.iterdir() wirft bei einer Datei
    # NotADirectoryError als Traceback.
    if not root.exists():
        return fmt_err(f"Path not found: {path}")
    if not root.is_dir():
        return fmt_err(
            f"Not a directory: {path}. code_pr_impact diffing a project against "
            "a base branch; pass the project root."
        )

    # Step 2: Git diff + parse changed files
    diff_output, changed_list, total_changed, error = _git_diff_changed_files(base_branch, root, max_files)
    if error is not None:
        return error
    if not diff_output:
        return fmt_ok({"message": f"No changes detected against {base_branch}", "changes": []})

    # Step 3: Analyze each changed file
    from .._import_graph import ImportGraph

    g = ImportGraph(str(root))
    g.scan(depth=5)

    changed_functions = []
    total_blast = {"direct": 0, "transitive": 0}
    # R31-06: nur Zeilen aus dem Diff zaehlen — vorher landeten alle Funktionen
    # der geaenderten Datei in changed_functions, auch unveraenderte.
    changed_map = _changed_line_ranges(diff_output)

    for cf in changed_list:
        abs_path = str((root / cf).resolve())
        if not _Path(abs_path).exists():
            continue

        functions_in_file = _find_functions_in_file(abs_path)
        # R31-06: der Blast-Radius ist eine Eigenschaft der *Datei*. Wurde er je
        # Funktion neu summiert, zaehlte eine importierende Datei mehrfach.
        try:
            tr = g.analyze_blast_radius(abs_path, depth=2)
            file_transitive = tr.get("total", 0)
        except Exception:
            logger.debug("code_pr_impact: blast radius analysis failed for %s", cf)
            file_transitive = 0
        total_blast["transitive"] += file_transitive

        changed_lines = changed_map.get(cf)
        ordered = sorted(functions_in_file, key=lambda f: f.get("line", 0))
        for idx, func in enumerate(ordered):
            func["file"] = cf
            func["transitive_importers"] = file_transitive
            if changed_lines is not None:
                start = func.get("line", 0)
                next_start = (
                    ordered[idx + 1].get("line", 10**9) if idx + 1 < len(ordered) else 10**9
                )
                if not any(start <= ln < next_start for ln in changed_lines):
                    continue
            changed_functions.append(func)

        try:
            g.parse_all()
        except Exception:
            logger.debug("code_pr_impact: g.parse_all() failed")

    total_blast["direct"] = len(changed_functions)

    # Step 4: Test coverage gaps
    test_gaps = []
    for func in changed_functions:
        has_test = False
        for tf in root.rglob("*test*"):
            if tf.suffix in (".py", ".ts", ".tsx"):
                try:
                    content = tf.read_text()
                    if func.get("name") and func["name"] in content:
                        has_test = True
                        break
                except Exception:
                    logger.debug("code_pr_impact: test file read failed for %s", tf)
                    continue
        if not has_test:
            test_gaps.append(func)

    # Step 5: Suggested reviewers via git blame
    import subprocess as _sp

    reviewers: dict = {}
    for cf in changed_list[:5]:
        try:
            blame = _sp.run(
                ["git", "blame", "--line-porcelain", cf],
                capture_output=True,
                text=True,
                cwd=str(root),
                timeout=10,
            )
            if blame.returncode == 0:
                for line in blame.stdout.splitlines():
                    if line.startswith("author "):
                        author = line[7:].strip()
                        reviewers[author] = reviewers.get(author, 0) + 1
        except Exception as e:
            logger.debug("code_impact: git blame failed: %s", e)
            continue

    suggested_reviewers = sorted(reviewers.items(), key=lambda x: x[1], reverse=True)[:5]

    # Step 6: Build report
    total_added = sum(1 for line in diff_output.splitlines() if line.startswith("+") and not line.startswith("+++"))
    total_removed = sum(1 for line in diff_output.splitlines() if line.startswith("-") and not line.startswith("---"))

    result = {
        "base_branch": base_branch,
        "files_changed": total_changed,
        "files_analyzed": len(changed_list),
        "lines_added": total_added,
        "lines_removed": total_removed,
        "changed_functions": changed_functions[:50],
        "blast_radius": {
            "direct_callers": total_blast["direct"],
            "transitive_importers": total_blast["transitive"],
        },
        "test_gaps": len(test_gaps),
        "untested_functions": [
            {"name": f.get("name"), "file": f.get("file"), "line": f.get("line")} for f in test_gaps[:10]
        ],
        "suggested_reviewers": [{"name": name, "lines": count} for name, count in suggested_reviewers],
    }

    if total_changed > max_files:
        result["warning"] = f"Large diff ({total_changed} files) \u2014 showing top {max_files}"

    return fmt_report(result, title="🔀 PR Impact")


def _unquote_git_path(name: str) -> str:
    """R32-B5: git quotet Nicht-ASCII-Pfade als ``"b/gr\\303\\266.py"``.

    Ohne diese Umwandlung griff keiner der ``+++``-Parser und ``pr_impact``
    meldete „No source files changed" fuer einen reinen Umlaut-PR.
    """
    if len(name) < 2 or not (name.startswith('"') and name.endswith('"')):
        return name
    inner = name[1:-1]
    out = bytearray()
    i = 0
    simple = {"n": 10, "t": 9, "r": 13, "\\": 92, '"': 34, "a": 7, "b": 8, "f": 12, "v": 11}
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and i + 1 < len(inner):
            nxt = inner[i + 1]
            if nxt in "01234567" and i + 3 < len(inner):
                out.append(int(inner[i + 1:i + 4], 8) & 0xFF)
                i += 4
                continue
            if nxt in simple:
                out.append(simple[nxt])
                i += 2
                continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _changed_line_ranges(diff_text: str) -> dict:
    """R31-06/R32-B4: geaenderte Zeilen je Datei aus einem unified diff.

    Die fruehere Fassung nahm die Hunk-Kopfspanne ``+start,count`` — die
    enthaelt die drei Kontextzeilen und markierte damit unveraenderte
    Funktionen als geaendert. Jetzt zaehlen nur echte ``+``-Zeilen; eine reine
    Loeschung markiert die Zeile davor.
    """
    import re as _re

    out: dict = {}
    current: Optional[str] = None
    deleted_from: Optional[str] = None
    new_line = 0
    deletions: dict = {}
    for line in diff_text.splitlines():
        if line.startswith("--- "):
            deleted_from = line[4:].strip()
            continue
        if line.startswith("+++ "):
            rest = line[4:].strip()
            if rest == "/dev/null":
                # R32-B6: geloeschte Datei zaehlt als geaendert.
                if deleted_from and deleted_from.startswith("a/"):
                    out.setdefault(_unquote_git_path(deleted_from[2:]), set()).add(1)
                current = None
            else:
                name = rest[2:] if rest.startswith("b/") else rest
                current = _unquote_git_path(name)
                out.setdefault(current, set())
            continue
        if line.startswith("@@"):
            match = _re.search(r"\+(\d+)(?:,(\d+))?", line)
            new_line = int(match.group(1)) if match else 0
            continue
        if current is None:
            continue
        if line.startswith("+"):
            out[current].add(new_line)
            new_line += 1
        elif line.startswith("-"):
            # Ersatz (``-`` gefolgt von ``+``) ist ueber die ``+``-Zeile
            # abgedeckt; nur eine echte Loeschung braucht einen Anker.
            deletions.setdefault(current, set()).add(max(new_line - 1, 1))
        else:
            new_line += 1
    for fp, marks in deletions.items():
        if not out.get(fp):
            out[fp] = marks
    return out


def _find_functions_in_file(file_path: str) -> list:
    """Find all function names in a source file via tree-sitter."""
    from tree_sitter import Query, QueryCursor

    lang_key = detect_language(file_path)
    if not lang_key:
        return []

    fn_queries = {
        "python": "(function_definition name: (identifier) @name) @def",
        "typescript": "(function_declaration name: (identifier) @name) @def\n(method_definition name: (property_identifier) @name) @def",
        "tsx": "(function_declaration name: (identifier) @name) @def\n(method_definition name: (property_identifier) @name) @def",
        "go": "(function_declaration name: (identifier) @name) @def\n(method_declaration name: (field_identifier) @name) @def",
        "rust": "(function_item name: (identifier) @name) @def",
        "rattle": (
            "(function_item name: (identifier) @name) @def\n"
            "(function_signature_item name: (identifier) @name) @def\n"
            "(ghost_item name: (identifier) @name) @def\n"
            "(const_item name: (identifier) @name) @def\n"
            "(static_item name: (identifier) @name) @def\n"
            "(type_item name: (type_identifier) @name) @def\n"
            "(enum_variant name: (identifier) @name) @def\n"
            "(field_declaration name: (field_identifier) @name) @def\n"
            "(associated_type name: (type_identifier) @name) @def"
        ),
    }

    qs = fn_queries.get(lang_key)
    if not qs:
        return []

    lang_obj = _get_language(lang_key)
    parser = _get_parser(lang_key)
    if not parser or not lang_obj:
        return []

    try:
        q = Query(lang_obj, qs)
    except Exception:
        logger.debug("impact: Query creation failed for %s", file_path)
        return []

    try:
        with open(file_path, "rb") as f:
            src = f.read()
    except OSError:
        return []

    tree = parser.parse(src)
    if not tree:
        return []

    functions = []
    qc = QueryCursor(q)
    for _pi, cd in qc.matches(tree.root_node):
        name = ""
        for nn in cd.get("name", []):
            try:
                name = src[nn.start_byte : nn.end_byte].decode("utf-8", errors="replace")
            except Exception:
                logger.debug("impact: function name decode failed")
                name = "?"
            break
        for dn in cd.get("def", []):
            functions.append(
                {
                    "name": name,
                    "line": dn.start_point[0] + 1,
                }
            )
    return functions


CODE_PR_IMPACT_SCHEMA = {
    "name": "code_pr_impact",
    "description": "Analyze PR impact by combining git diff with ImportGraph."
    "Shows changed functions, blast radius, test coverage gaps, "
    "suggested reviewers, and a commit hint.",
    "parameters": {
        "type": "object",
        "properties": {
            "base_branch": {"type": "string", "description": "Git base branch (default: main)"},
            "auto_detect": {
                "type": "boolean",
                "description": "Auto-detect base branch via git (main/develop/release). Falls True, wird base_branch ignoriert. (default: True)",
            },
            "path": {"type": "string", "description": "Project root path (default: current dir)"},
            "max_files": {"type": "integer", "description": "Max files in large diffs (default: 10)"},
        },
        "required": [],
    },
}


def _handle_code_pr_impact(args, **kw):
    return code_pr_impact_tool(
        base_branch=args.get("base_branch", "main"),
        auto_detect=args.get("auto_detect", True),
        path=args.get("path", "."),
        max_files=args.get("max_files", 10),
    )
