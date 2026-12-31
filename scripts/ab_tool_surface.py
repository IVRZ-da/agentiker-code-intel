#!/usr/bin/env python3
"""A/B-Vergleich der code_intel-Tool-Flaechen (t4, 0.6.176).

Arm A: 8 Namespace-Dispatcher eager (CODE_INTEL_NAMESPACES=1).
Arm B: Default — 79 Einzeltools deferred, 4 eager
       (code_search/code_symbols/code_overview/code_diagnostics).

Deterministisch, ohne LLM: vergleicht die Schemata, den Katalog-Listing-Text
(erster Satz, 80 Zeichen — wie Hermes ``_short_desc``), die Tool-Breite, die
Zuege je Frage (1 eager vs. 2 deferred: tool_search + tool_call) und die
Parameter-Streuung der 24 festen Fragen (wie viele Schema-Properties der
Agent sehen muss, obwohl die Frage nur wenige braucht).

Aufruf:
    python3 scripts/ab_tool_surface.py [--dry-run] [--json OUT] [--repo PATH]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_DEFAULT = HERE.parent.parent
if str(REPO_DEFAULT.parent) not in sys.path:
    sys.path.insert(0, str(REPO_DEFAULT.parent))

CHARS_PER_TOKEN = 4
_CATALOG_SUMMARY_MAX_CHARS = 80
_SENTENCE_RE = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)[.!?](?=\s|$)")


def est_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def short_desc(description: str, max_chars: int = _CATALOG_SUMMARY_MAX_CHARS) -> str:
    """Erster Satz, gekuerzt wie Hermes tools/tool_search_catalog._short_desc."""
    text = " ".join((description or "").split())
    m = _SENTENCE_RE.search(text)
    if m:
        text = text[: m.end()]
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars]
    cut = clipped.rfind(" ")
    clipped = clipped[:cut] if cut > 0 else clipped
    return clipped.rstrip(",;: ") + "…"


def _questions() -> list[dict]:
    """24 feste Fragen: (id, group, op, args_keys, frage)."""
    def q(qid, group, op, keys, question):
        return {"id": qid, "group": group, "op": op, "args_keys": keys, "question": question}

    return [
        q("q01", "code_search", "search", ["path", "pattern"], "Wo steht reason_code?"),
        q("q02", "code_search", "symbols", ["path"], "Welche Symbole definiert tools/impact.py?"),
        q("q03", "code_search", "overview", ["path"], "Wie ist tools/search_index.py aufgebaut?"),
        q("q04", "code_search", "find", ["query", "path"], "Wo steckt die Hybridsuche?"),
        q("q05", "code_search", "capsule", ["path", "symbol"], "Signatur und Kontext von ensure_index?"),
        q("q06", "code_search", "todo_finder", ["path"], "Welche TODOs/FIXMEs offen?"),
        q("q07", "code_search", "search_by_error", ["path", "error"], "Wo wird ein ValueError behandelt?"),
        q("q08", "code_lsp", "definition", ["path", "line", "symbol"], "Wo ist ensure_index definiert?"),
        q("q09", "code_lsp", "references", ["path", "symbol"], "Wer referenziert ensure_index?"),
        q("q10", "code_lsp", "diagnostics", ["path"], "Typfehler in namespaces.py?"),
        q("q11", "code_lsp", "hover", ["path", "line"], "Typ von _CATALOG?"),
        q("q12", "code_graph", "callers", ["path", "symbol"], "Wer ruft ensure_call_graph auf?"),
        q("q13", "code_graph", "impact", ["path", "symbol"], "Impact von code_find_tool?"),
        q("q14", "code_graph", "blast_radius", ["path", "symbol"], "Blast radius von code_find_tool?"),
        q("q15", "code_graph", "hot_paths", ["path"], "Welche Dateien sind die Hot Paths?"),
        q("q16", "code_graph", "cycle_detector", ["path"], "Gibt es Import-Zyklen?"),
        q("q17", "code_edit", "rename", ["path", "symbol", "new_name"], "Symbol umbenennen"),
        q("q18", "code_edit", "replace_body", ["path", "symbol", "new_body"], "Funktionsrumpf ersetzen"),
        q("q19", "code_edit", "refactor", ["path", "pattern", "rewrite"], "Muster refaktorisieren"),
        q("q20", "code_review", "unused_finder", ["path"], "Tote Funktionen finden"),
        q("q21", "code_review", "duplicates", ["path"], "Doppelte Codebloecke finden"),
        q("q22", "code_review", "security_scan", ["path"], "Sicherheitsluecken suchen"),
        q("q23", "code_git", "git_blame", ["path", "line"], "Autor dieser Zeile?"),
        q("q24", "code_meta", "workspace_summary", ["path"], "Struktur des Projekts anzeigen"),
    ]


def _schema_chars(schema: dict) -> int:
    return len(json.dumps(schema, ensure_ascii=False, sort_keys=True))


def _props(schema: dict) -> int:
    return len(((schema.get("parameters") or {}).get("properties") or {}))


def _surface(mode: str) -> dict:
    """Misst eine Flaeche. mode='dispatcher' (Arm A) oder 'legacy' (Arm B)."""
    import code_intel as ci
    from code_intel import namespaces as ns
    from code_intel.lsp.handlers import register_lsp_tools

    previous = os.environ.get("CODE_INTEL_NAMESPACES")
    if mode == "dispatcher":
        os.environ["CODE_INTEL_NAMESPACES"] = "1"
    else:
        os.environ.pop("CODE_INTEL_NAMESPACES", None)
    try:
        ns.reset_catalog()
        catalog = ns.build_catalog(
            ci._register_ast_tools, register_lsp_tools, ci._register_bughunt
        )
        eager_names = list(ci._eager_tools())
        if mode == "dispatcher":
            specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}
            schemas = {n: s["schema"] for n, s in specs.items()}
            ops = {n: list(s.get("ops") or []) for n, s in specs.items()}
        else:
            schemas = {n: (catalog[n].get("schema") or {}) for n in catalog}
            ops = {}
    finally:
        if previous is None:
            os.environ.pop("CODE_INTEL_NAMESPACES", None)
        else:
            os.environ["CODE_INTEL_NAMESPACES"] = previous
        ns.reset_catalog()

    eager = [n for n in eager_names if n in schemas]
    deferred = [n for n in schemas if n not in eager]
    eager_chars = sum(_schema_chars(schemas[n]) for n in eager)
    deferred_schema_chars = sum(_schema_chars(schemas[n]) for n in deferred)
    listing_lines = [
        f"- {n}: {short_desc(str(schemas[n].get('description') or ''))}"
        for n in deferred
    ]
    listing_chars = sum(len(line) + 1 for line in listing_lines)
    return {
        "mode": mode,
        "tool_count": len(schemas),
        "eager": eager,
        "deferred": deferred,
        "schemas": schemas,
        "ops": ops,
        "eager_schema_chars": eager_chars,
        "eager_schema_tokens": est_tokens("x" * eager_chars),
        "deferred_schema_chars": deferred_schema_chars,
        "deferred_schema_tokens": est_tokens("x" * deferred_schema_chars),
        "listing_lines": len(deferred),
        "listing_chars": listing_chars,
        "listing_tokens": est_tokens("x" * listing_chars) if listing_chars else 0,
    }


def evaluate(repo: Path) -> dict:
    from code_intel import namespaces as ns

    arm_a = _surface("dispatcher")
    arm_b = _surface("legacy")
    rows = []
    prefixed = {}
    for item in _questions():
        group, op = item["group"], item["op"]
        try:
            single = ns._op_tool_name(group, op)
        except Exception:  # noqa: BLE001 — Mapping fehlt -> als nicht erreichbar zaehlen
            single = ""
        a_schema = arm_a["schemas"].get(group) or {}
        a_reachable = group in arm_a["schemas"] and op in (arm_a["ops"].get(group) or [])
        b_schema = arm_b["schemas"].get(single) or {}
        b_reachable = single in arm_b["schemas"]
        b_eager = single in arm_b["eager"]
        a_props = _props(a_schema)
        b_props = _props(b_schema)
        a_relevant = len(item["args_keys"]) + 1  # + op
        b_relevant = len(item["args_keys"])
        prefixed[op] = prefixed.get(op, 0) + 1
        rows.append({
            "id": item["id"],
            "question": item["question"],
            "arm_a": {"tool": group, "op": op, "reachable": a_reachable,
                      "props": a_props, "relevant": a_relevant,
                      "noise": max(0, a_props - a_relevant), "turns": 1},
            "arm_b": {"tool": single, "reachable": b_reachable, "eager": b_eager,
                      "props": b_props, "relevant": b_relevant,
                      "noise": max(0, b_props - b_relevant),
                      "turns": 1 if b_eager else 2},
        })

    n = len(rows)

    def _mean(key_row, key):
        return round(sum(r[key_row][key] for r in rows) / n, 2)

    summary = {
        "n_questions": n,
        "arm_a": {
            "tools_in_prompt": len(arm_a["eager"]) + arm_a["listing_lines"],
            "eager_tools": len(arm_a["eager"]),
            "deferred_tools": len(arm_a["deferred"]),
            "eager_schema_tokens": arm_a["eager_schema_tokens"],
            "listing_tokens": arm_a["listing_tokens"],
            "prompt_tokens_per_turn": arm_a["eager_schema_tokens"] + arm_a["listing_tokens"],
            "avg_props_offered": _mean("arm_a", "props"),
            "avg_noise_props": _mean("arm_a", "noise"),
            "avg_turns": _mean("arm_a", "turns"),
            "reachable": sum(1 for r in rows if r["arm_a"]["reachable"]),
        },
        "arm_b": {
            "tools_in_prompt": len(arm_b["eager"]) + arm_b["listing_lines"],
            "eager_tools": len(arm_b["eager"]),
            "deferred_tools": len(arm_b["deferred"]),
            "eager_schema_tokens": arm_b["eager_schema_tokens"],
            "listing_tokens": arm_b["listing_tokens"],
            "prompt_tokens_per_turn": arm_b["eager_schema_tokens"] + arm_b["listing_tokens"],
            "avg_props_offered": _mean("arm_b", "props"),
            "avg_noise_props": _mean("arm_b", "noise"),
            "avg_turns": _mean("arm_b", "turns"),
            "reachable": sum(1 for r in rows if r["arm_b"]["reachable"]),
        },
        "delta": {
            "prompt_tokens_per_turn_saved": (
                arm_a["eager_schema_tokens"] + arm_a["listing_tokens"]
                - arm_b["eager_schema_tokens"] - arm_b["listing_tokens"]
            ),
            "noise_props_saved_avg": round(
                _mean("arm_a", "noise") - _mean("arm_b", "noise"), 2
            ),
            "extra_turns_avg": round(_mean("arm_b", "turns") - _mean("arm_a", "turns"), 2),
        },
    }
    version = "?"
    try:
        version = (repo / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return {
        "repo": str(repo),
        "tool_version": version,
        "token_estimate": f"chars/{CHARS_PER_TOKEN}",
        "summary": summary,
        "questions": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=str(REPO_DEFAULT))
    parser.add_argument("--json", dest="json_out", default="")
    parser.add_argument("--dry-run", action="store_true",
                        help="nur Messung + Konsolen-Summary, kein JSON-Export")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    os.environ.setdefault("HERMES_HOME", tempfile.mkdtemp(prefix="ab_surface_"))
    result = evaluate(Path(args.repo).expanduser().resolve())
    s = result["summary"]
    a, b, d = s["arm_a"], s["arm_b"], s["delta"]
    print("=== A/B Tool-Surface (code_intel " + result["tool_version"] + ") ===")
    print(f"{'':34s} {'Arm A (8 Dispatcher)':>22s} {'Arm B (4+deferred)':>20s}")
    print(f"{'Tools im Prompt':34s} {a['tools_in_prompt']:>22d} {b['tools_in_prompt']:>20d}")
    print(f"{'  davon eager / deferred':34s} {str(a['eager_tools'])+' / '+str(a['deferred_tools']):>22s} {str(b['eager_tools'])+' / '+str(b['deferred_tools']):>20s}")
    print(f"{'Schema-Tokens eager':34s} {a['eager_schema_tokens']:>22d} {b['eager_schema_tokens']:>20d}")
    print(f"{'Listing-Tokens deferred':34s} {a['listing_tokens']:>22d} {b['listing_tokens']:>20d}")
    print(f"{'Prompt-Tokens / Turn':34s} {a['prompt_tokens_per_turn']:>22d} {b['prompt_tokens_per_turn']:>20d}")
    print(f"{'Props je Frage (avg)':34s} {a['avg_props_offered']:>22.1f} {b['avg_props_offered']:>20.1f}")
    print(f"{'irrelevante Props (avg)':34s} {a['avg_noise_props']:>22.1f} {b['avg_noise_props']:>20.1f}")
    print(f"{'Zuege je Frage (avg)':34s} {a['avg_turns']:>22.1f} {b['avg_turns']:>20.1f}")
    print(f"{'erreichbare Fragen (24)':34s} {a['reachable']:>22d} {b['reachable']:>20d}")
    print(f"Delta: {d['prompt_tokens_per_turn_saved']:+d} Tokens/Turn, "
          f"{d['noise_props_saved_avg']:+.1f} irrelevante Props, "
          f"{d['extra_turns_avg']:+.2f} Zuege")
    if args.verbose:
        for row in result["questions"]:
            ra, rb = row["arm_a"], row["arm_b"]
            print(f"{row['id']} A={ra['tool']}:{ra['op']} ({ra['props']}p,{ra['turns']}z) "
                  f"B={rb['tool']} ({rb['props']}p,{rb['turns']}z)")
    if args.json_out and not args.dry_run:
        Path(args.json_out).write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                       encoding="utf-8")
        print(f"JSON: {args.json_out}")
    return 0 if (a["reachable"] == s["n_questions"] and b["reachable"] == s["n_questions"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
