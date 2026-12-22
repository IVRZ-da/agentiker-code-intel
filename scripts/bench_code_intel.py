#!/usr/bin/env python3
"""Benchmark: code_intel (Namespace-Dispatcher) vs. read_file+search_files.

Misst fuer 24 feste Repo-Fragen an DIESEM Repository:
  - Tokens der Antwort (geschaetzt: Zeichen / 4),
  - Latenz in ms,
  - Erfolg (alle erwarteten Belege stecken in der Antwort).

Baseline simuliert den Alltag ohne code_intel: ganze Dateien lesen (read_file)
und/oder grep-aehnliche Trefferzeilen mit Kontext (search_files). Fragen, die
eine semantische Analyse verlangen (Call-Graph, PageRank, Zyklus-Erkennung),
kann die Baseline nicht beantworten — das zaehlt ehrlich als Misserfolg.

Aufruf:
    python3 scripts/bench_code_intel.py [--repo PATH] [--json OUT] [--verbose]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_DEFAULT = HERE.parent.parent
if str(REPO_DEFAULT.parent) not in sys.path:
    sys.path.insert(0, str(REPO_DEFAULT.parent))

CHARS_PER_TOKEN = 4
READ_CAP_CHARS = 200_000
GREP_MAX_LINES = 200
GREP_CONTEXT = 2
GREP_TIME_BUDGET_S = 8.0


def est_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def _questions() -> list[dict]:
    """24 Fragen mit CI-Aufruf, Baseline-Plan und erwarteten Belegen."""
    def q(qid, question, group, args, base, expect):
        return {
            "id": qid, "question": question, "group": group,
            "args": args, "base": base, "expect": expect,
        }

    return [
        q("q01_symbols_impact", "Welche Funktionen/Klassen definiert tools/impact.py?",
          "code_search", {"op": "symbols", "path": "tools/impact.py"},
          {"read": ["tools/impact.py"]},
          ["_impact_file_level", "code_impact_tool"]),
        q("q02_overview_search_index", "Wie ist tools/search_index.py aufgebaut?",
          "code_search", {"op": "overview", "path": "tools/search_index.py"},
          {"read": ["tools/search_index.py"]},
          ["_chunk_lines"]),
        q("q03_capsule_ensure_index", "Signatur und Kontext von ensure_index?",
          "code_search", {"op": "capsule", "path": "tools/search_index.py",
                          "symbol": "ensure_index"},
          {"read": ["tools/search_index.py"]},
          ["ensure_index"]),
        q("q04_capsule_import_graph", "Signatur/Kontext der Klasse ImportGraph?",
          "code_search", {"op": "capsule", "path": "_import_graph.py",
                          "symbol": "ImportGraph"},
          {"read": ["_import_graph.py"]},
          ["ImportGraph"]),
        q("q05_find_hybrid", "Wo steckt die Hybridsuche (FTS5/BM25/Graph-Rerank)?",
          "code_search", {"op": "find",
                          "query": "hybrid search fts5 bm25 graph rerank",
                          "path": ".", "max_results": 3},
          {"grep": ["hybridsuche|fts5|bm25"]},
          ["hybridsuche-design.md"]),
        q("q06_find_repo_map", "Wo ist die PageRank-Repo-Map mit Tokenbudget?",
          "code_search", {"op": "find",
                          "query": "pagerank repo map token budget elision",
                          "path": ".", "max_results": 3},
          {"grep": ["pagerank|repo_map"]},
          ["repo_map.py"]),
        q("q07_find_call_graph", "Wo wird der persistente Call-Graph inkrementell gebaut?",
          "code_search", {"op": "find",
                          "query": "persistent call graph incremental sha256 sqlite",
                          "path": ".", "max_results": 3},
          {"grep": ["callgraph|call_graph"]},
          ["_call_graph.py"]),
        q("q08_search_reason_code", "Wo kommt reason_code ins Ergebnis?",
          "code_search", {"op": "search", "path": ".", "pattern": "reason_code",
                          "max_results": 20},
          {"grep": ["reason_code"]},
          ["namespaces.py"]),
        q("q09_search_ensure_call_graph", "Wo wird ensure_call_graph definiert?",
          "code_search", {"op": "search", "path": ".", "pattern": "ensure_call_graph",
                          "max_results": 20},
          {"grep": ["ensure_call_graph"]},
          ["_call_graph.py"]),
        q("q10_symbols_repo_map", "Welche Funktionen baut die Repo-Map?",
          "code_search", {"op": "symbols", "path": "tools/repo_map.py",
                          "kind": "function"},
          {"read": ["tools/repo_map.py"]},
          ["build_repo_map", "_pagerank"]),
        q("q11_repo_map_focus", "Repo-Map mit Fokus 'hybrid search index'?",
          "code_meta", {"op": "repo_map", "path": ".", "max_tokens": 600,
                        "focus": "hybrid search index"},
          {"grep": ["repo_map|pagerank"]},
          ["search_index.py"]),
        q("q12_callers_ensure_call_graph", "Wer ruft ensure_call_graph auf?",
          "code_graph", {"op": "callers", "path": "_call_graph.py",
                         "symbol": "ensure_call_graph"},
          {"grep": ["ensure_call_graph"]},
          ["impact.py", "repo_map.py"]),
        q("q13_impact_code_find", "Impact von code_find_tool?",
          "code_graph", {"op": "advanced", "subop": "impact",
                         "path": "tools/search_index.py", "symbol": "code_find_tool"},
          {"grep": ["code_find_tool"]},
          ["files_affected", "risk_level"]),
        q("q14_blast_ensure_index", "Blast radius von ensure_index (Zeile 256)?",
          "code_graph", {"op": "advanced", "subop": "blast_radius",
                         "path": "tools/search_index.py", "line": 256},
          {"grep": ["ensure_index"]},
          ["impact", "test_coverage"]),
        q("q15_hot_paths", "Welche Dateien/Funktionen sind die Hot Paths?",
          "code_graph", {"op": "advanced", "subop": "hot_paths", "path": ".", "top_n": 5},
          {"none": True},
          ["hot_paths"]),
        q("q16_cycle_detector", "Gibt es Import-Zyklen im Projekt?",
          "code_graph", {"op": "advanced", "subop": "cycle_detector", "path": "."},
          {"none": True},
          ["cycles_found"]),
        q("q17_graph_query_summary", "Import-Graph-Uebersicht (Dateien/Kanten/Zyklen)?",
          "code_graph", {"op": "advanced", "subop": "graph_query", "path": ".",
                         "query": "summary"},
          {"none": True},
          ["files", "edges"]),
        q("q18_metrics_tools", "Wie gross sind die tools-Module (Zeilen/Funktionen)?",
          "code_graph", {"op": "advanced", "subop": "metrics", "path": "tools"},
          {"none": True},
          ["functions_analyzed", "total_lines"]),
        q("q19_complexity", "Komplexitaets-Hotspot in tools/search_index.py?",
          "code_graph", {"op": "advanced", "subop": "complexity",
                         "path": "tools/search_index.py"},
          {"read": ["tools/search_index.py"]},
          ["breakdown"]),
        q("q20_find_reason_code", "Wo werden partial-Gruende definiert (infer_reason_code)?",
          "code_search", {"op": "find",
                          "query": "infer reason code partial degraded heuristic truncated",
                          "path": ".", "max_results": 3},
          {"grep": ["infer_reason_code|reason_code|truncated"]},
          ["_limits.py"]),
        q("q21_overview_call_graph", "Aufbau von _call_graph.py?",
          "code_search", {"op": "overview", "path": "_call_graph.py"},
          {"read": ["_call_graph.py"]},
          ["_project_root_for", "call_graph_db_path"]),
        q("q22_find_partial_reasons", "Wo werden partial-Gruende (truncated/heuristic) bestimmt?",
          "code_search", {"op": "find",
                          "query": "partial reason code truncated degraded heuristic query example",
                          "path": ".", "max_results": 3},
          {"grep": ["infer_reason_code|reason_code|truncated"]},
          ["_limits.py"]),
        q("q23_capsule_hot_paths", "Signatur/Kontext von code_hot_paths_tool?",
          "code_search", {"op": "capsule", "path": "tools/graph_analysis.py",
                          "symbol": "code_hot_paths_tool"},
          {"read": ["tools/graph_analysis.py"]},
          ["code_hot_paths_tool"]),
        q("q24_callers_chunk_lines", "Wer ruft _chunk_lines auf?",
          "code_graph", {"op": "callers", "path": "tools/search_index.py",
                         "symbol": "_chunk_lines"},
          {"grep": ["_chunk_lines"]},
          ["search_index.py"]),
    ]


def _resolve_payload(args: dict, repo: Path) -> dict:
    out = {}
    for key, value in args.items():
        if key == "path" and isinstance(value, str) and not os.path.isabs(value):
            out[key] = str((repo / value).resolve()) if value != "." else str(repo)
        else:
            out[key] = value
    return out


def _baseline_read(repo: Path, rels: list[str]) -> str:
    parts: list[str] = []
    total = 0
    for rel in rels:
        path = repo / rel
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = f"<unreadable: {exc}>"
        chunk = f"# file: {rel}\n{text}"
        if total + len(chunk) > READ_CAP_CHARS:
            chunk = chunk[: max(0, READ_CAP_CHARS - total)] + "\n... [read cap]\n"
            parts.append(chunk)
            break
        parts.append(chunk)
        total += len(chunk)
    return "\n".join(parts)


def _baseline_grep(repo: Path, patterns: list[str]) -> str:
    from code_intel._paths import iter_source_files
    from code_intel.tools.base import _EXT_TO_LANG

    files = iter_source_files(
        repo, predicate=lambda p: p.suffix.lower() in _EXT_TO_LANG
    )
    compiled = [re.compile(p) for p in patterns]
    lines_out: list[str] = []
    started = time.monotonic()
    for f in files:
        if time.monotonic() - started > GREP_TIME_BUDGET_S:
            lines_out.append("... [grep time budget]")
            break
        try:
            src = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        try:
            rel = f.relative_to(repo).as_posix()
        except ValueError:
            continue
        for idx, line in enumerate(src):
            if any(rx.search(line) for rx in compiled):
                lo = max(0, idx - GREP_CONTEXT)
                hi = min(len(src), idx + GREP_CONTEXT + 1)
                for j in range(lo, hi):
                    lines_out.append(f"{rel}:{j + 1}: {src[j].rstrip()}")
                lines_out.append("--")
            if len(lines_out) >= GREP_MAX_LINES:
                lines_out.append("... [grep cap]")
                break
        if len(lines_out) >= GREP_MAX_LINES:
            break
    return "\n".join(lines_out[:GREP_MAX_LINES])


def _baseline(repo: Path, plan: dict) -> str:
    if plan.get("none"):
        return "(keine direkte Textantwort — read_file/search_files als Baseline)"
    parts: list[str] = []
    if plan.get("read"):
        parts.append(_baseline_read(repo, list(plan["read"])))
    if plan.get("grep"):
        parts.append(_baseline_grep(repo, list(plan["grep"])))
    return "\n".join(p for p in parts if p)


def run_benchmark(repo: Path, verbose: bool = False) -> dict:
    import code_intel
    from code_intel._fmt import set_output_mode
    from code_intel.lsp_bridge import register_lsp_tools
    from code_intel import namespaces as ns

    os.environ.setdefault(
        "CODE_INTEL_CALLGRAPH_DIR", tempfile.mkdtemp(prefix="bench_ci_")
    )
    set_output_mode("json")
    ns.reset_catalog()
    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}

    results = []
    for item in _questions():
        expect = item["expect"]
        # code_intel
        payload = _resolve_payload(item["args"], repo)
        t0 = time.monotonic()
        try:
            ci_out = specs[item["group"]]["handler"](payload)
        except Exception as exc:  # noqa: BLE001 — Fehler zaehlt als Misserfolg
            ci_out = json.dumps({"status": "error", "error": str(exc)})
        ci_ms = (time.monotonic() - t0) * 1000.0
        ci_tok = est_tokens(ci_out)
        ci_ok = all(e in ci_out for e in expect)
        status = "ok"
        try:
            status = json.loads(ci_out).get("status", "ok")
        except (TypeError, ValueError):
            pass

        # baseline
        t1 = time.monotonic()
        base_out = _baseline(repo, item["base"])
        base_ms = (time.monotonic() - t1) * 1000.0
        base_tok = est_tokens(base_out)
        base_ok = all(e in base_out for e in expect)

        savings = 0.0
        if base_tok > 0:
            savings = (1.0 - ci_tok / base_tok) * 100.0
        row = {
            "id": item["id"],
            "question": item["question"],
            "ci": {"tokens": ci_tok, "ms": round(ci_ms, 1), "ok": ci_ok,
                   "status": status},
            "baseline": {"tokens": base_tok, "ms": round(base_ms, 1),
                         "ok": base_ok},
            "savings_pct": round(savings, 1),
        }
        results.append(row)
        if verbose:
            print(f"{row['id']:32s} ci={ci_tok:5d} tok {ci_ms:7.1f} ms "
                  f"ok={str(ci_ok):5s} | base={base_tok:6d} tok "
                  f"{base_ms:6.1f} ms ok={str(base_ok):5s} | save={savings:5.1f}%")

    n = len(results)
    ci_total = sum(r["ci"]["tokens"] for r in results)
    base_total = sum(r["baseline"]["tokens"] for r in results)
    ci_ok_n = sum(1 for r in results if r["ci"]["ok"])
    base_ok_n = sum(1 for r in results if r["baseline"]["ok"])
    savings_list = sorted(r["savings_pct"] for r in results)
    median_savings = savings_list[n // 2] if n % 2 else (
        savings_list[n // 2 - 1] + savings_list[n // 2]
    ) / 2
    version = "?"
    try:
        version = (repo / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    summary = {
        "n_questions": n,
        "ci_tokens_total": ci_total,
        "baseline_tokens_total": base_total,
        "token_savings_pct": round((1.0 - ci_total / base_total) * 100.0, 1),
        "median_token_savings_pct": round(median_savings, 1),
        "ci_erfolgsquote_pct": round(100.0 * ci_ok_n / n, 1),
        "baseline_erfolgsquote_pct": round(100.0 * base_ok_n / n, 1),
        "ci_mean_ms": round(sum(r["ci"]["ms"] for r in results) / n, 1),
        "baseline_mean_ms": round(
            sum(r["baseline"]["ms"] for r in results) / n, 1
        ),
        "ci_errors": sum(1 for r in results if not r["ci"]["ok"]),
    }
    return {
        "repo": str(repo),
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tool_version": version,
        "token_estimate": "chars/4",
        "summary": summary,
        "questions": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=str(REPO_DEFAULT),
                        help="Ziel-Repository (default: dieses Plugin-Repo)")
    parser.add_argument("--json", dest="json_out", default="",
                        help="Ergebnis als JSON in diese Datei schreiben")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    repo = Path(args.repo).expanduser().resolve()
    result = run_benchmark(repo, verbose=args.verbose)
    summary = result["summary"]
    print("\n=== Benchmark code_intel vs read_file+search_files ===")
    print(f"Repo: {result['repo']}  Version: {result['tool_version']}  "
          f"Fragen: {summary['n_questions']}")
    print(f"Tokens:  code_intel {summary['ci_tokens_total']} vs "
          f"Baseline {summary['baseline_tokens_total']} -> "
          f"Ersparnis {summary['token_savings_pct']}% "
          f"(Median {summary['median_token_savings_pct']}%)")
    print(f"Erfolgsquote: code_intel {summary['ci_erfolgsquote_pct']}% vs "
          f"Baseline {summary['baseline_erfolgsquote_pct']}%")
    print(f"Latenz: code_intel {summary['ci_mean_ms']} ms vs "
          f"Baseline {summary['baseline_mean_ms']} ms (Mittel)")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"JSON: {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
