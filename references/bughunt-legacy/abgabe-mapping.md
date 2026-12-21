# Scout-Konsolidierung — Op-Mapping und Streichliste

Stand: 2026-12-21 · Messbasis: `~/.hermes/state.db` (read-only, alle Sessions bis
2026-12-21), `scout_tool_registry.json` (20 analysis / 17 research / 14 bughunt Ops),
code_intel 0.6.149 (`op=help` aller 7 Dispatcher).

Entscheidungsregel (Plan-Task `mapping`): **analysis → code_intel nur echte Verluste**
(feature fehlt in code_intel UND wurde gebraucht). Alles andere wird gestrichen.
**research → Firecrawl**, Bestand → fts5_memory. **bughunt → code_intel** (Phase 2).

## 1. analysis → code_intel (20 Ops)

Aufrufzahlen = alle je registrierten Calls in state.db.

| Scout-Op | Calls | Ziel / Ersatz in code_intel | Entscheidung |
|---|---:|---|---|
| `analysis_inspect` | 90 | `code_search op=overview\|capsule` + `code_lsp op=diagnostics` (+ `op=batch` für Kombis) | streichen |
| `analysis_architecture` | 61 | `code_meta workspace_summary` + `code_graph dependency_graph\|cycle_detector\|hot_paths` | streichen |
| `analysis_deadcode` | 54 | `code_review op=unused_finder` | streichen |
| `analysis_security` | 37 | `code_review op=security_scan` | streichen |
| **`analysis_framework`** | **35** | **kein Äquivalent** (`tools/testgen.py` kennt nur Test-Frameworks) | **PORT: `code_meta op=framework`** |
| `analysis_performance` | 29 | `code_graph complexity\|hot_paths\|metrics` + `code_lsp inlay_hints` | streichen |
| `analysis_ask` | 22 | `code_search op=query\|explain` | streichen |
| `analysis_test_insight` | 12 | `code_review tests_for_symbol` + `code_meta generate_tests` | streichen |
| `analysis_report` | 11 | kein Op; Deliverable = Agent-Antwort (`format=panel\|json`); Report-Store ist leer | streichen |
| **`analysis_ui_gap`** | **10** | **kein Äquivalent** (Backend-Module ↔ UI-Layer-Coverage) | **PORT: `code_review op=ui_gap`** |
| `analysis_risk` | 10 | Komposition: `code_graph blast_radius` + `code_review tests_for_symbol` + `code_meta dependency_risk` (Rezept im Skill) | streichen |
| `analysis_dependency_risk` | 6 | `code_meta op=dependency_risk` | streichen |
| `analysis_pattern_discover` | 3 | gehört zum bughunt-Pattern-Katalog → wandert mit Phase 2 | entfällt (Phase 2) |
| `analysis_review` | 2 | `code_review review_assistant` + `diff_analysis` + `security_scan` | streichen |
| `analysis_diff` | 1 | hing am Report-Store (nie persistiert) | entfällt |
| `analysis_diff_analysis` | 1 | `code_review op=diff_analysis` | streichen |
| `analysis_graph` | 1 | `code_graph dependency_graph` + `diagram_symbol` (Mermaid) | streichen |
| `analysis_trend` | 1 | hing am Report-Store | entfällt |
| `analysis_watch` | 1 | hing am Report-Store | entfällt |
| `analysis_ui_inspect` | 0 | braucht chrome-devtools-MCP (fehlt); Browser-Tool deckt das ab | streichen |
| Legacy-Aliase (`analysis_code_query`, `analysis_duplicates`, `analysis_migration`, `analysis_code_move`, `analysis_timeline`) | 19/5/3/1/1 | schon `code_search query`, `code_review duplicates`, `code_edit migration\|move`, `code_git timeline` | entfällt mit analysis |

### Port-Umfang (in `mig-analysis-code-intel`)

**`analysis_framework` → `code_meta op=framework(path, fast=false)`**
Quelle: `scout/shared/framework_detector.py`, `scout/shared/detectors/*` (7 Module,
catalog 37 Detektoren), `scout/shared/yaml_rule_loader.py` + `scout/data/*.yaml`.
Verhalten unverändert: Profil mit Frameworks, Konfidenz, Evidenz (gekappt), Summary.
Kein Zustand, keine Scout-Imports nach dem Port.

**`analysis_ui_gap` → `code_review op=ui_gap(path, output_format=json|text|mermaid)`**
Quelle: `scout/analysis/tools/ui_discovery.py` (524 Z.), `mapping.py` (392 Z.),
`ui_gap.py` (242 Z.). Übernommen: Layererkennung (Next.js, Medusa Admin/API, Vite,
Go-Handler), Coverage-Matrix, Gap-Liste, Mermaid, Summary.
**Nicht** übernommen: `_try_generate_plan_from_gaps` (plan_follow-Registry-Hook —
Plan-Anlage ist Sache des Agenten über `plan_create`).
Pflichtfeld `path` = Projektwurzel; `path` muss ein Verzeichnis sein.

### Gestrichen, weil ersatzlos/veraltet — mit Begründung

- **Report-Store** (`analysis_report`, `analysis_diff`, `analysis_trend`, `analysis_watch`):
  `~/.hermes/plugin-data/agentiker-scout/analysis/` ist leer, kein Report wurde je
  persistiert; die vier Ops sind zusammen 14 Calls in 90+ Tagen.
- **`analysis_risk`**: 0–10-Score = Funktion der drei vorhandenen Ops; kein eigenes
  Feature nötig (Rezept im Skill `agentiker-code-intel` / `bug-hunt`).
- **`analysis_ask`**: `code_search op=query` (intent) + `explain` sind der Nachfolger.
- **`analysis_ui_inspect`**: 0 Calls, Voraussetzung chrome-devtools-MCP existiert im
  Host nicht.

## 2. research → Firecrawl + fts5_memory (17 Ops)

Neue Recherche läuft über die Firecrawl-MCP-Tools (lokal, `mcp__firecrawl__*`):
`firecrawl_search` (Suche + optionale Extraktion), `firecrawl_scrape`,
`firecrawl_map`, `firecrawl_crawl`, `firecrawl_extract`, `firecrawl_agent`
(+ `firecrawl_research_*` für Papers). research-Domain wird danach aus Scout
entfernt.

| Scout-Op | Calls | Nachfolger |
|---|---:|---|
| `research_start` | 11 | `mcp__firecrawl__firecrawl_search` (+ `firecrawl_extract`/`firecrawl_agent` für Tiefe) |
| `research_save` | 9 | `fts5_memory_add` (`scope=research`, `origin=scout-research/<id>`) |
| `research_status` | 5 | `firecrawl_check_crawl_status` / `firecrawl_agent_status` |
| `research_search` | 4 | `fts5_memory_search(scope=research)` für Bestand, `firecrawl_search` für neu |
| `research_stats` | 3 | `fts5_memory_stats` (Scope-Zählung) |
| `research_verify` | 1 | `firecrawl_scrape` auf die Quellen |
| `research_tag` / `research_synthesize` / `research_export` | 1 je | `fts5_memory_add` (Tag im Text) / Agent-Synthese / Agent-Ausgabe |
| `research_auto`, `research_cleanup`, `research_compare`, `research_delete`, `research_export_all`, `research_merge`, `research_schedule`, `research_update` | 0 | gestrichen; `research_delete` ≈ `fts5_memory_forget` |

**Bestand (muss erhalten bleiben):** `~/.hermes/plugin-data/agentiker-scout/research/`
enthält **25 results** und **12 plans** (Stand heute) plus `_tracker.json`.
Überführung: ein fts5-Eintrag pro Result — Query, Summary, Findings (gekappt),
Sources-URLs, Tags, `status`, `created_at`; `scope=research`,
`origin=scout-research/<id>`. Plans nur als Kurzeintrag (Query, Sub-Queries,
Runden), `origin=scout-research-plan/<id>`. Quelle bleibt als Datei liegen, bis die
Übernahme geprüft ist (test: 25 + 12 Einträge im Scope).

## 3. bughunt → code_intel (Phase 2, 14 Ops)

Ziel: 8. Dispatcher `bughunt` (deferred) in code_intel, Op-Namen = Kurzform der
heute registrierten Funktionen, 1:1:

| Scout-Tool | Dispatcher-Op |
|---|---|
| `bug_hunt_start` | `bughunt op=start` |
| `bug_hunt_finding` | `bughunt op=finding` |
| `bug_hunt_list` | `bughunt op=list` |
| `bug_hunt_close` | `bughunt op=close` |
| `bug_hunt_delete` | `bughunt op=delete` |
| `bug_hunt_scan` | `bughunt op=scan` |
| `bug_hunt_triage` | `bughunt op=triage` |
| `bug_hunt_verify` | `bughunt op=verify` |
| `bug_hunt_fix` | `bughunt op=fix` |
| `bug_hunt_report` | `bughunt op=report` |
| `bug_hunt_export` | `bughunt op=export` |
| `bug_hunt_history` | `bughunt op=history` |
| `bug_hunt_pattern` | `bughunt op=pattern` |
| `bug_hunt_stats` | `bughunt op=stats` |

Datenpfad bleibt kompatibel:
`~/.hermes/plugin-data/agentiker-scout/bughunt/{sessions,patterns,exports}` wird
weiter gelesen/geschrieben (kein Umzug, Pfad-Konstante zentral; Env-Override
`BUGHUNT_DATA_DIR` optional). `analysis_pattern_discover` wandert mit dem
Pattern-Katalog in Phase 2 (als `bughunt op=pattern_discover`).

## 4. Bestand — wohin

| Quelle | Inhalt | Ziel |
|---|---|---|
| `plugin-data/agentiker-scout/research/results/` | 25 JSON | fts5_memory, `scope=research` |
| `plugin-data/agentiker-scout/research/plans/` | 12 JSON | fts5_memory, `origin=scout-research-plan/<id>` |
| `plugin-data/agentiker-scout/analysis/` | leer | nichts zu tun |
| `plugin-data/agentiker-scout/bughunt/` | Sessions, Patterns, Exports | bleibt (Phase 2, gleicher Pfad) |

## 5. Streichliste — Dateien/Teile die mit der Abgabe verschwinden

- Scout `analysis/` (Module `analysis_core.py`, `analysis_profiles.py`,
  `analysis_session.py`, `analysis_tools.py`, `intent_helpers.py`, `tools/*` inkl.
  `schemas_data.json`), `tests/test_analysis*`, `tests/test_coverage_analysis*`.
- Scout `research/` (Module, `tools/`, `data/tool_schemas.json`), research-Tests.
- Scout `shared/framework_detector.py`, `shared/detectors/`, `shared/yaml_rule_loader.py`
  **nur** soweit sie nach dem Port nicht mehr von bughunt genutzt werden (vor dem
  Entfernen Referenzen prüfen; `bughunt` verwendete `patterns`/`regex_scan`, nicht
  den Framework-Detektor).
- `scout_tool_registry.json`: Domains `analysis` und `research` entfernt.
- SKILL.md/README/plugin.yaml: analysis/research-Abschnitte raus, bughunt bleibt.

Nicht streichen: `shared/patterns.py`, `shared/regex_scan.py`, `shared/registry.py`,
`shared/memory.py`, `_fmt.py`, `shared/usage.py` — von bughunt weiter gebraucht.

## 6. Token-/Budget-Nachweis (vor Umsetzung festgehalten)

- Scout analysis-Dispatcher + research-Dispatcher Schema (`op`-Enum + Ops) fallen aus
  dem Scout-Katalog (~2 Dispatcher), code_intel bekommt 2 Ops dazu
  (`code_meta.framework`, `code_review.ui_gap`).
- code_intel-Schema-Budget ist laut `tests/` auf 4.900 eager Tokens gedeckelt und
  aktuell ausgeschöpft → beim Port muss Text an anderer Stelle gekürzt werden
  (Enum-Union nur über `_ENUM_CONFLICT_FIELDS` in `namespaces.py`).
- Scout verliert per Saldo 2 Dispatcher + deren Hooks; die Sektion der
  System-Prompt-Sektion (Task `a-section`) wandert später in code_intel.
