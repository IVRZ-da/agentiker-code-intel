# Scout-Konsolidierung — Baseline vor der Abgabe

Stand: 2026-12-21 · Quelle: Repos `/home/jo/dev/plugins/{scout,code_intel}`,
Live-Spiegel `~/.hermes/plugins/`, `scripts/tool_schema_audit.py --json`,
`~/.hermes/state.db` (read-only).

## Versionen

| Plugin | Repo | HEAD | Live (`~/.hermes/plugins/<p>/VERSION`) |
|---|---|---|---|
| scout | 0.6.66 | 8c1a701 | 0.6.66 |
| code_intel | 0.6.149 | d081c54 | 0.6.149 |

## Tool-Fläche (eager Schema, gemessen)

| Plugin | Tools | chars | tokens | Budget |
|---|---:|---:|---:|---|
| scout (3 Dispatcher) | 3 | 17.788 | 4.447 | – |
| code_intel (7 Dispatcher) | 7 | 19.511 | 4.878 | **4.900** (frei: 22) |

scout je Dispatcher: analysis 6.759 chars / 1.690 tok · bughunt 5.759 / 1.440 ·
research 5.270 / 1.318. Hooks: 8 Einträge (pre_llm_call, post_tool_call ×5,
on_session_finalize ×2).
code_intel je Dispatcher: code_edit 3.867/967 · code_search 3.363/841 ·
code_graph 3.001/750 · code_review 2.843/711 · code_lsp 2.443/611 ·
code_meta 2.296/574 · code_git 1.698/424. Hooks: 4 (on_session_end, pre_llm_call,
pre_tool_call, post_tool_call).

Registry `scout_tool_registry.json`: 51 Namen (analysis 20, bughunt 14,
research 17). Im Default-Betrieb sind das die 3 Namespace-Dispatcher; die
Einzeltools existieren nur mit `SCOUT_NAMESPACES=0`.

**Folge für die Abgabe:** analysis + research raus = −2 Dispatcher (−12.029 chars,
−3.008 tok) im Scout-Katalog; code_intel bekommt 2 neue Ops (framework, ui_gap) und
muss an anderer Stelle 22 Tokens + den neuen Op-Text einsparen (Budget 4.900 hart,
`tests/test_schema_budget*.py` / `scripts/tool_schema_audit.py`).

## Usage-Ist (state.db, alle Sessions)

| Bereich | Calls |
|---|---:|
| analysis_* | 420 |
| bughunt (bug_hunt_*) | 1.258 |
| research_* | 36 |
| code_search | 2.448 |
| code_lsp | 116 |
| code_graph | 56 |
| code_edit | 61 |
| code_review | 16 |
| code_git | 7 |
| code_meta | 22 |
| mcp__firecrawl_* (Firecrawl-MCP) | 1.963 |

Top-analysis-Ops (siehe `abgabe-mapping.md`): inspect 90, architecture 61,
deadcode 54, security 37, framework 35, performance 29, ask 22, test_insight 12,
report 11, ui_gap 10, risk 10, dependency_risk 6, pattern_discover 3, review 2,
diff_analysis/diff/graph/trend/watch je 1, ui_inspect 0.
research: start 11, save 9, status 5, search 4, stats 3, verify/tag/synthesize/export 1.
bughunt (Top): finding 762, scan 95, start 91, triage 81, close 57, stats 49,
report 43, list 35, pattern 28, history 11, export 3, verify 2, fix 1.

## Tests (collect-only, venv `~/.hermes/hermes-agent/venv`, `--no-cov`)

| Plugin | gesammelt | deselected |
|---|---:|---:|
| scout | 4.014 | – |
| code_intel | 5.565 | 105 (5.670 gesamt) |

Voller scout-Lauf vor der Abgabe: `/tmp/scout_baseline_tests.log`
(Ergebnis im Task-Protokoll; muss grün sein, bevor analysiert/entfernt wird).

## Datenbestand (`~/.hermes/plugin-data/agentiker-scout/`)

| Pfad | Inhalt |
|---|---|
| `research/results/` | 25 JSON |
| `research/plans/` | 12 JSON (+ `_tracker.json`) |
| `analysis/` | leer |
| `bughunt/{sessions,patterns,exports}/` | Sessions, Patterns, Exports (bleibt, Phase 2) |
