#!/usr/bin/env python3
"""tools/export.py — Export, Docstring, and Dependency Risk tools.

Extracted from code_tools.py for modularity.
Provides code_export_tool, code_docstring_generate_tool, code_dependency_risk_tool
with their schemas and handler functions.
"""

from __future__ import annotations

import re
from pathlib import Path

from .._fmt import fmt_err, fmt_json, fmt_ok, fmt_report
from .._import_graph import ImportGraph
from .._limits import file_problem
from .._logging import setup_logger as _setup_code_intel_logger
from .._paths import iter_source_files

# from ..code_tools import code_symbols_tool

logger = _setup_code_intel_logger(__name__)


# ---------------------------------------------------------------------------
# F1: code_export_tool — Export symbol index as JSON or Markdown
# ---------------------------------------------------------------------------


def code_export_tool(
    path: str = ".",
    fmt: str = "json",
    kind: str = "all",
    force_json: bool = False,
) -> str:
    """Export symbol index from a project as JSON or Markdown.

    Uses extract_symbols() for AST-based symbol extraction, then formats
    the result as JSON, Markdown, or a compact summary.

    Args:
        path: Project or file path to export symbols from.
        fmt: Output format: "json", "markdown", or "summary" (default: json).
        kind: Filter by symbol kind: "all", "function", "class", "method" (default: all).
        force_json: R28-03 — ``fmt="json"`` war wirkungslos, weil der json-Zweig
            nur nach dem globalen Ausgabe-Modus entschied. Explizit gesetzt gewinnt
            die Op (R10-13).

    Returns:
        Formatted symbol index output.

    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")
    # R53-12: die Fassade vergleicht `fmt` lower-case, der Handler verglich
    # exakt — `fmt="MARKDOWN"` landete still im JSON-Zweig.
    if isinstance(fmt, str):
        fmt = fmt.strip().lower()
    file_errors: list[tuple[str, str]] = []

    # Get symbols directly from internal function (not via code_symbols_tool
    # which returns rich-formatted output that breaks json.loads).
    # Get symbols directly from internal functions — code_symbols_tool
    # returns rich-formatted output that breaks json.loads.
    symbols = []
    # R50-01 (R49-13-Rest): nicht-regulaere Eintraege im Baum (FIFO/Socket/
    # Device) sammeln — der Scan lief je Endung, ein FIFO hat keine und war
    # damit nie Kandidat. Die Antwort sah vollstaendig aus.
    _skipped: list = []
    try:
        target_path = Path(path).expanduser().resolve()
        from ..tools.base import _EXT_TO_LANG, detect_language

        if target_path.is_file():
            lang_key = detect_language(str(target_path))
            if lang_key:
                _problem = file_problem(target_path)
                if _problem:
                    return fmt_err(f"Cannot read {path}: {_problem}")
                from ..tools.symbols import _symbols_extract_single

                raw_syms, _ = _symbols_extract_single(
                    target_path,
                    lang_key,
                    pattern=None,
                    kind=None if kind == "all" else kind,
                    include_body=False,
                )
                for s in raw_syms:
                    s["file"] = str(target_path)
                symbols = raw_syms
        elif target_path.is_dir():
            from ..tools.symbols import _symbols_extract_single

            seen_files = set()
            # R50-01: eine Traversierung mit Endungsfilter statt einer je
            # Endung. Nur so werden die uebersprungenen nicht-regulaeren
            # Eintraege ueberhaupt gesehen.
            _exts = {e.lower() for e in _EXT_TO_LANG}

            def _wanted(p):
                # R52-08/09: Endungsloser FIFO zaehlt, ``pipe.txt`` nicht;
                # regulaere Dateien ohne Quell-Endung bleiben aussen vor.
                if p.suffix.lower() in _exts:
                    return True
                return p.suffix == "" and not p.is_file()

            for file_path in iter_source_files(
                target_path, "*", skipped=_skipped, predicate=_wanted
            ):
                if file_path in seen_files:
                    continue
                if file_path.suffix.lower() not in _exts:
                    continue
                seen_files.add(file_path)
                file_lang = detect_language(str(file_path))
                if not file_lang:
                    continue
                # R52-12: unlesbare regulaere Dateien still zu verschlucken
                # machte aus einem halben Export ein "vollstaendiges" Ergebnis.
                _problem = file_problem(file_path)
                if _problem:
                    file_errors.append((str(file_path), _problem))
                    logger.warning("export: %s uebersprungen (%s)", file_path, _problem)
                    continue
                try:
                    raw_syms, _ = _symbols_extract_single(
                        file_path,
                        file_lang,
                        pattern=None,
                        kind=None if kind == "all" else kind,
                        include_body=False,
                    )
                    for s in raw_syms:
                        s["file"] = str(file_path)
                    symbols.extend(raw_syms)
                except Exception as exc:  # noqa: BLE001
                    # Nicht verschlucken: ohne Zaehler ist "0 Symbole"
                    # nicht von "alle Dateien kaputt" zu unterscheiden
                    # (R9C-09).
                    file_errors.append((str(file_path), str(exc)))
                    logger.debug("export: %s failed: %s", file_path, exc)
                    continue
    except Exception as exc:  # noqa: BLE001
        logger.warning("export: symbol collection failed: %s", exc)
        symbols = []
        file_errors.append((str(target), str(exc)))

    _skip_note = (
        f" ({len(_skipped)} nicht-regulaere Datei(en) wie FIFO/Socket uebersprungen — "
        "das Ergebnis ist NICHT vollstaendig)"
        if _skipped else ""
    )
    if not symbols:
        if file_errors:
            first_path, first_err = file_errors[0]
            return fmt_err(
                f"No symbols found — {len(file_errors)} file(s) failed, "
                f"first: {first_path}: {first_err}{_skip_note}"
            )
        return fmt_err(f"No symbols found{_skip_note}")

    # Group by file
    by_file = {}
    for sym in symbols:
        fpath = sym.get("file", "unknown")
        by_file.setdefault(fpath, []).append(sym)

    if fmt == "markdown":
        # R53-25: Markdown packt alle Symbole in EINEN String — der
        # op-eigene max_items-Deckel (export: 50) greift auf Strings nicht.
        # Hier dieselbe Zusage durchsetzen und die Kappung ausweisen.
        _max_items = 50
        try:
            from .op_meta import caps_for

            _cap = caps_for("export").get("max_items")
            if isinstance(_cap, int) and _cap > 0:
                _max_items = _cap
        except Exception:  # pragma: no cover — Importzyklus
            pass
        md_lines = [
            "# Project Symbol Index",
            f"Total: {len(symbols)} symbols across {len(by_file)} files",
            "",
        ]
        shown = 0
        listed_total = 0
        for fpath in sorted(by_file):
            syms = by_file[fpath]
            funcs = sorted(
                (s for s in syms if s.get("kind") in ("function", "method")),
                key=lambda x: x.get("line", 0),
            )
            classes = [s for s in syms if s.get("kind") == "class"]
            listed_total += len(funcs) + len(classes)
            room = max(0, _max_items - shown)
            _funcs = funcs[:room]
            room -= len(_funcs)
            _classes = classes[:room]
            shown += len(_funcs) + len(_classes)
            if not _funcs and not _classes:
                continue
            md_lines.append(f"## {fpath}")
            if _classes:
                md_lines.append(f"({len(_classes)} classes, {len(_funcs)} functions)")
            elif _funcs:
                md_lines.append(f"({len(_funcs)} functions)")
            if _funcs:
                md_lines.append("")
                md_lines.append("| Name | Line | Kind |")
                md_lines.append("|------|------|------|")
                for s in _funcs:
                    md_lines.append(f"| {s.get('name', '?')} | {s.get('line', 0)} | {s.get('kind', '')} |")
            if _classes:
                for s in _classes:
                    children = s.get("children", [])
                    n_methods = sum(1 for c in children if c.get("kind") == "method")
                    md_lines.append(f"- **{s.get('name', '?')}** (L{s.get('line', 0)}, {n_methods} methods)")
            md_lines.append("")
        dropped = listed_total - shown
        if dropped > 0:
            md_lines.insert(
                2,
                f"_Showing {shown} of {listed_total} listed symbols (truncated)._",
            )
        payload = {
            "markdown": "\n".join(md_lines),
            "total_symbols": len(symbols),
            "total_files": len(by_file),
        }
        if dropped > 0:
            payload["truncated"] = {
                "dropped": dropped,
                "of": listed_total,
                "hint": (
                    f"markdown lists at most {_max_items} functions/classes — "
                    "narrow path= or use fmt=json for the full index."
                ),
            }
            payload["status"] = "partial"
            payload["partial"] = True
            payload["warning"] = (
                f"Nur {shown} von {listed_total} auflistbaren Symbolen im "
                "Markdown — die Antwort ist NICHT vollstaendig."
            )
        return fmt_ok(payload, title="Symbol Export (Markdown)")

    elif fmt == "summary":
        lang_counts = {}
        for fpath in by_file:
            ext = Path(fpath).suffix
            lang_counts[ext] = lang_counts.get(ext, 0) + 1
        summary = {
            "total_symbols": len(symbols),
            "total_files": len(by_file),
            "files_by_extension": lang_counts,
            "top_files": sorted(by_file.keys(), key=lambda f: len(by_file[f]), reverse=True)[:10],
        }
        return fmt_ok(summary, title="Symbol Index Summary")

    # Default: JSON format
    result = {
        "project": str(target),
        "total_symbols": len(symbols),
        "total_files": len(by_file),
        "symbols_by_file": by_file,
    }
    if _skipped:
        # R50-01: uebersprungene nicht-regulaere Dateien nennen.
        # R52-25: FIFO/Socket sind nicht "unreadable", sondern not_regular.
        result["files_skipped"] = len(_skipped)
        result["skipped"] = {"not_regular": len(_skipped)}
        result["status"] = "partial"
        result["warning"] = _skip_note.strip()
    if file_errors:
        # Ein Teilausfall darf nicht wie ein vollstaendiger Export aussehen
        # (R9C-09). R52-12: unlesbare regulaere Dateien zaehlen und melden.
        result["file_errors"] = len(file_errors)
        result["file_error_details"] = [f"{p}: {e}" for p, e in file_errors[:5]]
        result["status"] = "partial"
        _err_note = (
            f"{len(file_errors)} Datei(en) nicht lesbar uebersprungen — "
            "das Ergebnis ist NICHT vollstaendig."
        )
        result["warning"] = (
            f"{result['warning']} {_err_note}".strip()
            if result.get("warning") else _err_note
        )
    if force_json:
        return fmt_json(result)
    return fmt_report(result, title="📦 Export")


CODE_EXPORT_SCHEMA = {
    "name": "code_export",
    "description": "Export symbol index as JSON or Markdown for documentation.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project or file path"},
            "fmt": {
                "type": "string",
                "enum": ["json", "markdown", "summary"],
                "description": "Output format (default: json)",
            },
            "kind": {
                "type": "string",
                # R10-B11: das Enum war enger als das Tool (kein interface),
                # dadurch meldete ein gueltiger Filter "No symbols found".
                # R35-07: `type` und `trait` fehlten — `symbols` kennt sie,
                # export/workspace_symbols lehnten denselben Filter ab (seit R33).
                "enum": [
                    "all", "class", "function", "method", "interface",
                    "type", "enum", "variable", "constant", "module",
                    "struct", "trait",
                ],
                "description": "Filter by symbol kind.",
            },
        },
        "required": ["path"],
    },
}


def _handle_code_export(args, **kw):
    _raw_fmt = args.get("fmt", "json")
    _fmt = _raw_fmt.strip().lower() if isinstance(_raw_fmt, str) else _raw_fmt
    _explicit = args.get("fmt")
    return code_export_tool(
        path=args.get("path", "."),
        fmt=_fmt,
        kind=args.get("kind", "all"),
        # R28-03: nur ein EXPLIZIT gesetztes fmt=json erzwingt JSON; ohne Angabe
        # entscheidet weiter der Ausgabe-Modus (Panel fuer Menschen).
        force_json=(isinstance(_explicit, str) and _explicit.strip().lower() == "json"),
    )


# ---------------------------------------------------------------------------
# D2: code_docstring_generate_tool — Generate docstring template from AST
# ---------------------------------------------------------------------------


def _split_top_level(params_str: str) -> list[str]:
    """Zerlegt eine Parameterliste an Kommas der obersten Ebene.

    R33-A7: ``split(",")`` zerlegte ``dict[str, int]`` in ``dict[str`` und
    ``int]``. Klammern, eckige Klammern, geschweifte Klammern und Quotes
    erhoehen die Tiefe und schuetzen ihr Komma.
    """
    parts: list[str] = []
    depth = 0
    quote: str | None = None
    current: list[str] = []
    for ch in params_str:
        if quote:
            current.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            current.append(ch)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    if current:
        parts.append("".join(current))
    return parts


def code_docstring_generate_tool(
    path: str,
    line: int,
    style: str = "google",
) -> str:
    """Generate a docstring template from a function's AST signature.

    Reads the function signature via AST, extracts parameters and return
    type annotations, and produces a structured docstring template.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    # Lazy import detect_language for language-aware docstring generation
    from ..code_tools import detect_language  # noqa: F401

    # Read the file and extract the function definition
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").split("\n")
    except Exception as e:
        return fmt_err(f"Cannot read file: {e}")

    # Find the function definition at or near the given line
    func_lines = []
    func_line = -1
    start_idx = max(0, line - 3)
    for i in range(start_idx, len(lines)):
        stripped = lines[i].strip()
        if any(
            stripped.startswith(kw)
            for kw in [
                "def ",
                "async def ",
                "func ",
                "func(",
                "function ",
                "function(",
                "fn ",
                "fn(",
                "pub fn ",
                "pub fn(",
            ]
        ):
            func_line = i + 1
            # Collect function lines (def + body until blank line or next def/class)
            depth = 0
            for j in range(i, len(lines)):
                func_lines.append(lines[j])
                # Count indentation depth
                if j == i:
                    continue
                s = lines[j].strip()
                if not s and depth == 0:
                    break
                if s.startswith("def ") or s.startswith("class ") or s.startswith("async def "):
                    break
                if s.startswith("fn ") or s.startswith("pub fn "):
                    break
            break

    if not func_lines:
        return fmt_err("No function definition found at or near the given line")

    func_text = "\n".join(func_lines)

    # Parse parameters using regex
    param_pattern = r"def\s+\w+\s*\((.*?)\)(?:\s*->\s*([^:]+))?\s*:"
    match = re.search(param_pattern, func_text, re.DOTALL)
    if not match:
        return fmt_err("Could not parse function signature")

    params_str = match.group(1)
    return_type = match.group(2).strip() if match.group(2) else "None"

    # Parse individual parameters
    params = []
    if params_str.strip():
        for p in _split_top_level(params_str):
            p = p.strip()
            if p == "self" or p == "cls" or p == "self," or not p:
                continue
            # Split on ':' to get name and type
            if ":" in p:
                name, ptype = p.split(":", 1)
                params.append({"name": name.strip(), "type": ptype.strip().split("=")[0].strip()})
            elif "=" in p:
                name = p.split("=")[0].strip()
                params.append({"name": name, "type": "Any"})
            else:
                params.append({"name": p.strip(), "type": "Any"})

    # Extract function name
    name_match = re.match(r"(?:async\s+)?def\s+(\w+)", func_text)
    func_name = name_match.group(1) if name_match else "unknown"

    style = style.lower()
    if style == "numpy":
        doc_lines = [
            f'"""{func_name}',
            "",
            "    Parameters",
            "    ----------",
        ]
        for p in params:
            doc_lines.append(f"    {p['name']} : {p['type']}")
            doc_lines.append(f"        Description of {p['name']}.")
        doc_lines.extend(
            [
                "",
                "    Returns",
                "    -------",
                f"    {return_type}",
                "        Description of return value.",
                '"""',
            ]
        )
    elif style == "sphinx":
        doc_lines = [
            f'"""{func_name}.',
            "",
            "    :param params: ...",
        ]
        for p in params:
            doc_lines.append(f"    :param {p['name']}: Description.")
            doc_lines.append(f"    :type {p['name']}: {p['type']}")
        doc_lines.extend(
            [
                "",
                "    :returns: Description.",
                f"    :rtype: {return_type}",
                '"""',
            ]
        )
    else:  # google (default)
        doc_lines = [
            f'"""{func_name}.',
            "",
        ]
        if params:
            doc_lines.append("    Args:")
            for p in params:
                doc_lines.append(f"        {p['name']} ({p['type']}): Description.")
            doc_lines.append("")
        doc_lines.extend(
            [
                "    Returns:",
                f"        {return_type}: Description.",
                '"""',
            ]
        )

    docstring = "\n".join(doc_lines)

    return fmt_ok(
        {
            "path": str(target),
            "function": func_name,
            "line": func_line,
            "parameters": params,
            "return_type": return_type,
            "style": style,
            "docstring": docstring,
        }
    )


CODE_DOCSTRING_GENERATE_SCHEMA = {
    "name": "code_docstring_generate",
    "description": (
        "Generate a docstring template from a function's AST signature. "
        "Reads the function definition, extracts parameters and return type, "
        "and produces a structured docstring in Google, NumPy, or Sphinx style. "
        "Use this to quickly scaffold documentation for a function."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute file path."},
            "line": {"type": "integer", "description": "1-based line number inside the function."},
            "style": {
                "type": "string",
                "enum": ["google", "numpy", "sphinx"],
                "description": "Docstring style (default: google).",
                "default": "google",
            },
        },
        "required": ["path", "line"],
    },
}


def _handle_code_docstring_generate(args, **kw):
    return code_docstring_generate_tool(
        path=args.get("path", ""),
        line=args.get("line", 1),
        style=args.get("style", "google"),
    )


# ---------------------------------------------------------------------------
# F3: code_dependency_risk_tool — Dependency health analysis
# ---------------------------------------------------------------------------


def code_dependency_risk_tool(path: str) -> str:
    """Analyze code dependency health and produce a risk score (0-10).

    Factors: cyclic dependencies, import depth, hot paths, unused imports.
    Uses ImportGraph for project-level analysis.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    # R37-09: bei einem Dateipfad wurde still das Elternverzeichnis gescannt —
    # der Aufrufer hielt 338 gescannte Dateien fuer das Ergebnis "seiner" Datei.
    # Der Fallback bleibt (die Op ist projektweit), wird aber ausgewiesen.
    _file_input = target.is_file()
    if _file_input:
        project_root = target.parent
    else:
        project_root = target

    # Scan the project
    graph = ImportGraph(str(project_root))
    try:
        graph.scan(depth=3)
        graph.parse_all()
    except Exception as e:
        return fmt_err(f"Import scan failed: {e}")

    risk_factors = []
    risk_score = 0

    # 1. Cyclic dependencies
    cycles = graph.find_cycles()
    if cycles:
        n_cycles = len(cycles)
        risk_factors.append(
            {
                "factor": "cyclic_dependencies",
                "count": n_cycles,
                "severity": "high" if n_cycles > 5 else "medium" if n_cycles > 2 else "low",
                "details": [list(c) for c in cycles[:5]],
            }
        )
        risk_score += min(3, n_cycles * 0.5)

    # 2. Hot paths (most-imported files)
    hot_paths = graph.find_hot_paths(top_n=5)
    max_hot_path = hot_paths[0]["caller_count"] if hot_paths else 0
    if max_hot_path > 20:
        risk_factors.append(
            {
                "factor": "hot_paths",
                "count": max_hot_path,
                "severity": "medium",
                "details": [h["file"] for h in hot_paths[:3]],
            }
        )
        risk_score += 1.5

    # 3. Total import edges (complexity indicator)
    g = graph.graph
    # R33-A2: g ist {datei: set(importe)} — len(g) ist die Dateizahl, nicht die
    # Kantenzahl. 51 Dateien mit 203 Kanten wurden als "51 import relationships"
    # gemeldet und speisten import_complexity + risk_score.
    edge_count = (
        sum(len(v or ()) for v in g.values()) if isinstance(g, dict) else len(g)
    )
    if edge_count > 200:
        risk_factors.append(
            {
                "factor": "import_complexity",
                "count": edge_count,
                "severity": "medium",
                "details": [f"{edge_count} import relationships"],
            }
        )
        risk_score += min(2, edge_count / 200)

    # 4. File count vs import density
    file_count = len(list(graph.files))
    if file_count > 0:
        density = edge_count / file_count
        if density > 3:
            risk_factors.append(
                {
                    "factor": "import_density",
                    "count": round(density, 2),
                    "severity": "low",
                    "details": [f"{density:.1f} imports per file"],
                }
            )
            risk_score += min(1, density * 0.2)

    # Cap at 10
    risk_score = min(10, round(risk_score, 1))

    result = {
        "path": str(project_root),
        "files_scanned": file_count,
        "import_edges": edge_count,
        "risk_score": risk_score,
        "risk_level": "low" if risk_score < 3 else "medium" if risk_score < 6 else "high",
        "factors": risk_factors,
    }
    if _file_input:
        # R37-09: sagen, dass nicht die Datei, sondern ihr Verzeichnis analysiert wurde.
        result["input_was_file"] = str(target)
        result["note"] = (
            f"path war eine Datei; analysiert wurde das Projektverzeichnis "
            f"{project_root} (dependency_risk ist projektweit)."
        )
    return fmt_ok(result)


CODE_DEPENDENCY_RISK_SCHEMA = {
    "name": "code_dependency_risk",
    "description": (
        "Analyze code dependency health and produce a risk score (0-10). "
        "Factors considered: cyclic dependencies, hot import paths, import complexity/density. "
        "Returns structured breakdown with risk level (low/medium/high). "
        "Useful for technical debt assessment before major refactors."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "File or directory path to analyze.",
            },
        },
        "required": ["path"],
    },
}


def _handle_code_dependency_risk(args, **kw):
    return code_dependency_risk_tool(
        path=args.get("path", "."),
    )
