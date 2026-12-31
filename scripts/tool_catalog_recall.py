#!/usr/bin/env python3
"""Katalog-Recall-Eval fuer code_intel: Query -> tool_search-Treffer (Recall@5).

Misst mit Hermes' eigener Tool-Suche (``tools/tool_search_catalog.py``:
BM25 + Gate-Token + Coverage-Regel), ob eine realistische Suchanfrage das
richtige code_intel-Tool unter die Top-5 bringt. Gemessen wird der
Legacy-Einzelkatalog (``ns.build_catalog``), also genau der Werkzeugkasten,
der im Deferred-Modus (tool_search/tool_describe/tool_call) registriert wird.

Kein LLM, keine Kosten: deterministische Funktion ueber denselben Suchcode,
den Hermes live benutzt. Exit 1, wenn Recall < ``--min-recall``.

    env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 \
        scripts/tool_catalog_recall.py [--json] [--min-recall 0.9]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PLUGINS_DIR = PLUGIN_ROOT.parent
HERMES_AGENT_DIR = Path(
    os.environ.get("HERMES_AGENT_DIR") or (Path.home() / ".hermes" / "hermes-agent")
)
HOST_TOOLSET_LABEL = "agentiker_code_intel"

#: Tools, die t2 streichen darf (11 nie genutzte Ops). Fehlen sie im Katalog,
#: gelten Queries mit ihnen als uebersprungen statt als Fehler.
CANDIDATE_REMOVALS = frozenset({
    "code_action", "code_code_lens", "code_document_links", "code_inlay_hints",
    "code_inline_values", "code_linked_editing", "code_merge_conflict_finder",
    "code_metrics", "code_project", "code_projects", "code_selection_range",
})

# (query, erwartete Toolnamen, Sprache)
QUERIES: list[tuple[str, list[str], str]] = [
    # --- code_search / Symbole / Uebersicht --------------------------------
    ("type errors and lint diagnostics for a file", ["code_diagnostics"], "en"),
    ("fetch diagnostics warnings info for source file", ["code_diagnostics"], "en"),
    ("text search pattern in codebase", ["code_search"], "en"),
    ("structural ast search for function calls imports decorators", ["code_search"], "en"),
    ("symbols in a source file", ["code_symbols"], "en"),
    ("structured index of functions classes methods in file", ["code_symbols"], "en"),
    ("compact overview of symbols in file or directory", ["code_overview"], "en"),
    ("symbol capsule signature doc references", ["code_capsule"], "en"),
    ("structured explanation of a symbol", ["code_explain"], "en"),
    ("keyword natural language search over code chunks", ["code_find"], "en"),
    ("smart query router describe what to find", ["code_query"], "en"),
    ("search places handling an error type raise catch", ["code_search_by_error"], "en"),
    ("todo fixme hack workaround comments", ["code_todo_finder"], "en"),
    # --- LSP Navigation ----------------------------------------------------
    ("go to definition of symbol", ["code_definition"], "en"),
    ("find all references usages of a symbol", ["code_references"], "en"),
    ("who calls this function", ["code_references", "code_callers"], "en"),
    ("callers of a function call sites", ["code_callers"], "en"),
    ("callees called by a function", ["code_callees"], "en"),
    ("call hierarchy incoming outgoing calls", ["code_call_hierarchy"], "en"),
    ("hover type signature and docstring for symbol", ["code_hover"], "en"),
    ("all symbols in file via lsp document symbols", ["code_document_symbols"], "en"),
    ("type definition of a symbol interface", ["code_type_definition"], "en"),
    ("implementations of an interface symbol", ["code_implementations"], "en"),
    ("type hierarchy supertypes subtypes", ["code_type_hierarchy"], "en"),
    ("signature help at call site", ["code_signatures"], "en"),
    ("highlight occurrences of symbol in current file", ["code_highlight"], "en"),
    ("semantic tokens for document", ["code_semantic_tokens"], "en"),
    ("completion suggestions at cursor position", ["code_completion"], "en"),
    ("lsp code actions quickfix organize imports", ["code_action"], "en"),
    ("prepare rename check symbol safe to rename", ["code_prepare_rename"], "en"),
    ("fuzzy search symbols across the entire workspace", ["code_workspace_symbols"], "en"),
    ("foldable regions in a file", ["code_folding_range"], "en"),
    ("nested selection ranges at a position", ["code_selection_range"], "en"),
    ("inferred type hints inlay hints", ["code_inlay_hints"], "en"),
    ("inline variable values from lsp", ["code_inline_values"], "en"),
    ("linked editing ranges html jsx tags", ["code_linked_editing"], "en"),
    ("document links urls references", ["code_document_links"], "en"),
    ("code lens reference counts", ["code_code_lens"], "en"),
    # --- Graph / Analyse ---------------------------------------------------
    ("impact analysis before refactor affected files", ["code_impact"], "en"),
    ("blast radius what breaks if I change a symbol", ["code_blast_radius"], "en"),
    ("class diagram mermaid call graph symbol", ["code_diagram_symbol"], "en"),
    ("workspace summary monorepo apps packages structure", ["code_workspace_summary"], "en"),
    ("repo map token budget pagerank", ["code_repo_map"], "en"),
    ("cyclomatic complexity hotspots", ["code_complexity"], "en"),
    ("project metrics loc files per language comment ratio", ["code_metrics"], "en"),
    ("hot paths most imported files", ["code_hot_paths"], "en"),
    ("circular import cycles detection", ["code_cycle_detector"], "en"),
    ("dependency graph mermaid flowchart tree", ["code_dependency_graph"], "en"),
    ("query cached code knowledge graph callers cycles", ["code_graph_query"], "en"),
    ("build persist code knowledge graph index project", ["code_index"], "en"),
    ("dependency health risk score", ["code_dependency_risk"], "en"),
    ("export symbol index json markdown documentation", ["code_export"], "en"),
    ("detect project frameworks tooling language", ["code_framework"], "en"),
    ("generate docstring template from signature", ["code_docstring_generate"], "en"),
    ("generate unit test scaffolding for function", ["code_generate_tests"], "en"),
    ("tests that cover a symbol", ["code_tests_for_symbol"], "en"),
    ("ui gap backend modules frontend coverage", ["code_ui_gap"], "en"),
    # --- Edit --------------------------------------------------------------
    ("replace symbol body ast boundaries", ["code_replace_body"], "en"),
    ("rename symbol across files semantically lsp", ["code_rename"], "en"),
    ("insert code before function definition", ["code_insert_before"], "en"),
    ("insert code after symbol definition", ["code_insert_after"], "en"),
    ("safe delete symbol only if no references", ["code_safe_delete"], "en"),
    ("move symbol between files ast", ["code_move"], "en"),
    ("format file with lsp formatting", ["code_format"], "en"),
    ("ast-aware structural search and replace refactor", ["code_refactor"], "en"),
    ("batch refactor pattern rewrite across multiple files", ["code_batch_refactor"], "en"),
    ("apply yaml based pattern migrations codebase", ["code_migration"], "en"),
    # --- Review ------------------------------------------------------------
    ("diff analysis between git refs changed functions", ["code_diff_analysis"], "en"),
    ("code review assistant for changes between git refs", ["code_review_assistant"], "en"),
    ("pr impact pull request blast radius", ["code_pr_impact"], "en"),
    ("security vulnerabilities scan project secrets", ["code_security_scan"], "en"),
    ("unused imports and unused functions", ["code_unused_finder"], "en"),
    ("duplicate similar code blocks", ["code_duplicates"], "en"),
    # --- Git ---------------------------------------------------------------
    ("git blame line author whole file", ["code_git_blame"], "en"),
    ("uncommitted git diff for file", ["code_git_diff_file"], "en"),
    ("git log history of a symbol", ["code_git_log_symbol"], "en"),
    ("find unresolved merge conflict markers", ["code_merge_conflict_finder"], "en"),
    ("timeline evolution of a symbol across git history", ["code_timeline"], "en"),
    # --- Projekte ----------------------------------------------------------
    ("list registered coding projects status", ["code_projects"], "en"),
    ("project detail create use switch active project", ["code_project"], "en"),
    # --- bughunt -----------------------------------------------------------
    ("open a bug-hunt session for a project", ["bug_hunt_start"], "en"),
    ("record one bug finding severity", ["bug_hunt_finding"], "en"),
    ("run automated pattern scan against project findings", ["bug_hunt_scan"], "en"),
    ("list findings of a session filtered by severity status", ["bug_hunt_list"], "en"),
    ("triage findings set workflow status notes", ["bug_hunt_triage"], "en"),
    ("mark findings verified after reproduced", ["bug_hunt_verify"], "en"),
    ("build fix prompt for one finding", ["bug_hunt_fix"], "en"),
    ("render session report markdown json", ["bug_hunt_report"], "en"),
    ("export session report to file disk", ["bug_hunt_export"], "en"),
    ("summarise session findings statistics by severity", ["bug_hunt_stats"], "en"),
    ("list past bug-hunt sessions history project", ["bug_hunt_history"], "en"),
    ("close bug-hunt session with summary", ["bug_hunt_close"], "en"),
    ("delete bug-hunt session file", ["bug_hunt_delete"], "en"),
    ("manage bug pattern catalogue list categories", ["bug_hunt_pattern"], "en"),
    # --- Deutsch (Nutzer-Alltag; Snowball ist EN -> Keywords muessen in der
    #     Beschreibung stehen) ------------------------------------------------
    ("Typfehler und Linter-Diagnose fuer eine Datei", ["code_diagnostics"], "de"),
    ("wer ruft diese Funktion auf", ["code_callers", "code_references"], "de"),
    ("tote Funktionen und ungenutzter Code", ["code_unused_finder"], "de"),
    ("Sicherheitsluecken im Projekt suchen", ["code_security_scan"], "de"),
    ("Struktur des Projekts anzeigen", ["code_workspace_summary", "code_repo_map", "code_overview"], "de"),
    ("Symbol umbenennen", ["code_rename"], "de"),
    ("Code mit Muster umschreiben Refactoring", ["code_refactor"], "de"),
    ("Aufrufer einer Funktion finden", ["code_callers"], "de"),
    ("Tests fuer ein Symbol finden", ["code_tests_for_symbol"], "de"),
    ("Git-Historie eines Symbols", ["code_git_log_symbol", "code_timeline"], "de"),
    ("Aufbau einer Datei mit allen Symbolen", ["code_overview", "code_symbols"], "de"),
    ("Auswirkungen einer Aenderung analysieren", ["code_impact", "code_blast_radius", "code_pr_impact"], "de"),
    ("doppelte Codebloecke finden", ["code_duplicates"], "de"),
]


def load_search_module():
    """Hermes' tool_search_catalog per Dateipfad laden (unabhaengig von ``tools``)."""
    path = HERMES_AGENT_DIR / "tools" / "tool_search_catalog.py"
    if not path.is_file():
        raise FileNotFoundError(
            f"Hermes tool_search_catalog.py nicht gefunden: {path} "
            "(HERMES_AGENT_DIR setzen)"
        )
    spec = importlib.util.spec_from_file_location("code_intel_hermes_catalog", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    # Vor exec_module registrieren: @dataclass loest den Modulnamen ueber
    # sys.modules auf (sonst AttributeError in dataclasses._is_type).
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    # Host-Label nachstellen: live liefert tools.registry den Toolset-Namen.
    mod._registry_toolset = lambda _name: HOST_TOOLSET_LABEL  # type: ignore[attr-defined]
    return mod


def legacy_catalog() -> dict[str, dict[str, Any]]:
    """Legacy-Einzelkatalog des Plugins (Toolname -> {schema, handler})."""
    if str(PLUGINS_DIR) not in sys.path:
        sys.path.insert(0, str(PLUGINS_DIR))
    import code_intel  # noqa: PLC0415
    from code_intel import namespaces as ns  # noqa: PLC0415
    from code_intel.lsp_bridge import register_lsp_tools  # noqa: PLC0415

    return ns.build_catalog(
        code_intel._register_ast_tools, register_lsp_tools, code_intel._register_bughunt
    )


def tool_defs_from_catalog(catalog: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    defs = []
    for name in sorted(catalog):
        schema = catalog[name].get("schema") or {}
        defs.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": schema.get("description", "") or "",
                    "parameters": schema.get("parameters", {}) or {},
                },
            }
        )
    return defs


def _pct(part: int, total: int) -> float:
    return round(100.0 * part / total, 1) if total else 0.0


def evaluate(queries: Iterable[tuple[str, list[str], str]] | None = None) -> dict[str, Any]:
    """Recall@5 ueber Hermes search_catalog. Deterministisch, kein LLM."""
    queries = list(QUERIES if queries is None else queries)
    catalog = legacy_catalog()
    known = set(catalog)
    mod = load_search_module()
    hcat = mod.build_catalog(tool_defs_from_catalog(catalog))

    rows: list[dict[str, Any]] = []
    unknown_expected: list[dict[str, Any]] = []
    skipped = 0
    for query, expect, lang in queries:
        missing = [e for e in expect if e not in known]
        if missing:
            unknown_expected.append({"query": query, "unknown": missing})
        usable = [e for e in expect if e in known]
        if not usable:
            skipped += 1
            continue
        hits = mod.search_catalog(hcat, query, limit=5)
        got = [getattr(h, "name", str(h)) for h in hits]
        rank = next((i + 1 for i, name in enumerate(got) if name in usable), None)
        rows.append(
            {
                "query": query,
                "lang": lang,
                "expect": usable,
                "got": got,
                "rank": rank,
                "hit": rank is not None,
            }
        )

    covered = {e for _, expect, _ in queries for e in expect}
    uncovered = sorted(known - covered)

    def _stats(lang: str | None) -> dict[str, Any]:
        sel = [r for r in rows if lang is None or r["lang"] == lang]
        hits = sum(1 for r in sel if r["hit"])
        top1 = sum(1 for r in sel if r["rank"] == 1)
        return {"n": len(sel), "hits": hits, "recall5": _pct(hits, len(sel)), "top1": _pct(top1, len(sel))}

    return {
        "catalog_tools": len(known),
        "queries_total": len(queries),
        "queries_skipped": skipped,
        "uncatalogued_in_queries": uncovered,
        "unknown_expected": unknown_expected,
        "overall": _stats(None),
        "en": _stats("en"),
        "de": _stats("de"),
        "misses": [r for r in rows if not r["hit"]],
        "rows": rows,
    }


def _print_report(res: dict[str, Any], limit_misses: int = 30) -> None:
    print("Katalog-Recall-Eval (Hermes search_catalog, Legacy-Katalog)")
    print(f"  Tools im Katalog          {res['catalog_tools']}")
    print(f"  Queries                   {res['queries_total']}  ({res['queries_skipped']} uebersprungen)")
    for key in ("overall", "en", "de"):
        s = res[key]
        print(
            f"  Recall@5 {key:8}         {s['recall5']:5.1f} %  "
            f"({s['hits']}/{s['n']})   Top-1 {s['top1']:5.1f} %"
        )
    if res["uncatalogued_in_queries"]:
        print(f"  WARNUNG ungetestete Tools {res['uncatalogued_in_queries']}")
    if res["unknown_expected"]:
        print(f"  WARNUNG unbekannte Erwartungen: {res['unknown_expected'][:5]}")
    misses = res["misses"]
    if misses:
        print(f"  Fehltreffer ({len(misses)}):")
        for r in misses[:limit_misses]:
            print(f"    [{r['lang']}] {r['query']!r} erwartet {r['expect']} got {r['got'][:5]}")
        if len(misses) > limit_misses:
            print(f"    … {len(misses) - limit_misses} weitere")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Katalog-Recall-Eval code_intel x Hermes tool_search")
    ap.add_argument("--json", action="store_true", help="Rohdaten als JSON")
    ap.add_argument("--min-recall", type=float, default=0.0,
                    help="Mindest-Recall@5 (0..1); Exit 1 darunter (Default 0.0 = nur Bericht)")
    ap.add_argument("--limit-misses", type=int, default=30)
    args = ap.parse_args(argv)

    res = evaluate()
    if args.json:
        payload = {k: res[k] for k in res if k != "rows"}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_report(res, limit_misses=args.limit_misses)

    recall = res["overall"]["recall5"] / 100.0
    if recall < args.min_recall - 1e-9:
        print(
            f"FAIL: Recall@5 {recall:.3f} < --min-recall {args.min_recall:.3f}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
