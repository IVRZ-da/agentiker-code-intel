---
name: agentiker-code-intel
description: "agentiker-code-intel — Tool-Flaeche (Default deferred Einzeltools, 4 eager), Dispatcher-Opt-in, Trigger-Hooks, Gates, Env-Fallen"
version: 0.6.177
---

# Code-Intel Plugin — Betrieb, Tool-Wahl, Gates

> **Zuerst lesen bei Plugin-Arbeit:** `../references/standing-facts.md`
> (Plugin-Wurzel, neben `skills/`): Index-Befehle, Gates, Env-Fallen, Test-Kommandos.
> Historische Patterns (1–41) und lange Release-/Vertrags-Kapitel stehen in
> `references/patterns-legacy.md` und `references/contracts-and-operations.md`.

## 1. Tool-Flaeche (0.6.176) — was ist live

**Default = deferred Einzeltools.** 79 Tools sind registriert; **4 eager**:
`code_search`, `code_symbols`, `code_overview`, `code_diagnostics`. Die 75
uebrigen liegen im Hermes-Katalog hinter `tool_search`/`tool_describe`/`tool_call`
(Katalogzeile = Name + erster Satz der Description; Beschreibungen zentral in
`tools/catalog_texts.py`, Satz 1 ≤ 80 Zeichen, DE-ASCII + EN-Synonyme; Recall@5
100 % in t1-Eval). 11 nie genutzte Tools sind entfernt (DEPRECATED_TOOLS):
`code_action`, `code_code_lens`, `code_document_links`, `code_inlay_hints`,
`code_inline_values`, `code_linked_editing`, `code_merge_conflict_finder`,
`code_metrics`, `code_project`, `code_projects`, `code_selection_range`.

**Dispatcher = Opt-in** (`CODE_INTEL_NAMESPACES=1`): 8 Dispatcher eager
(`code_search`, `code_lsp`, `code_graph`, `code_edit`, `code_review`, `code_git`,
`code_meta`, `bughunt`), Ops per `op=` (79 sichtbare Ops). Namensbestand NIE aus
diesem Skill lesen, er ist die Driftquelle: live `namespaces.GROUPS` bzw.
`op="help"`. `op_meta.OP_META` hat 65 Eintraege.

A/B (t4, 24 Fragen): Arm B (Default) spart **3.674 Tok/Turn** (6.016 -> 2.342) und
**12,2 irrelevante Props pro Frage** (15,5 -> 3,2), kostet **+0,83 Zuege**
(deferred: `tool_search` -> `tool_call`; 4 Eager-Tools bleiben 1 Zug); Erreichbarkeit
24/24 in beiden Armen. Referenz: `../references/ab-tool-surface-2027-01.md`.

### Tool-Wahl (Frage -> Werkzeug)

| Frage | Werkzeug / Op |
|---|---|
| Wo ist X / Textsuche | `code_search op=search`; semantisch: `op=find`; Symbol: `op=symbols` |
| Datei erklaeren/aufbauen | `code_search op=overview`; Signatur + Kontext: `op=capsule`; `op=explain` |
| Definition/Referenz/Diagnose | `code_lsp op=definition|references|hover|diagnostics|document_symbols|implementations|type_definition|type_hierarchy|completion|signatures|highlight|folding_range|semantic_tokens|prepare_rename` |
| Aufrufer/Impact/Zyklen | `code_graph op=callers|callees|call_hierarchy|blast_radius|impact|dependency_graph|graph_query|cycle_detector|hot_paths|complexity|diagram_symbol` |
| Umbenennen/Refactor/Edit | `code_edit op=rename|replace_body|refactor|batch_refactor|insert_before|insert_after|move|safe_delete|format|migration` (`dry_run=true` zuerst; `name_path` fuer Methoden) |
| Review/Sicherheit/tote Importe | `code_review op=diff_analysis|review_assistant|security_scan|unused_finder|duplicates|pr_impact|tests_for_symbol|ui_gap` |
| Historie/Blame | `code_git op=git_blame|git_diff_file|git_log_symbol|timeline` |
| Index/Projekt/Map | `code_meta op=workspace_symbols|workspace_summary|repo_map|index|framework|dependency_risk|export|docstring_generate|generate_tests` |
| Bug-Hunt | `bughunt op=start|scan|triage|finding|verify|fix|report|export|history|pattern|stats|list|close|delete` |
| Fehlertext -> Stelle | `code_search op=search_by_error`; TODOs: `op=todo_finder` |

Regeln: Source-Code-Fragen ueber `code_*` (nicht `terminal | grep`, nicht
`search_files` auf Source — Guard blockt mit konkretem Ersatzaufruf). `read_file`
nur fuer Zeilenbereiche/Nicht-Code. `patch`/`write_file` fuer Nicht-Code und
Multi-Symbol-Aenderungen; sonst `code_edit`. `diagnostics` liefert nur echte
LSP/tsc-Antworten (AST-Heuristik zaehlt nicht). Fuer `bughunt`: mehrere ops in
EINEM `tool_call` buendeln, `hunt_id` aus dem Plugin-Kontext (56 offene Sessions)
immer explizit mitgeben — Fehler nur von severity/category/session_id-Klassen
siehe `references/contracts-and-operations.md`.

## 2. Trigger-Hooks (t5)

- **Auto-Diagnostics nach Edit:** `on_transform_tool_result` haengt fuer
  `patch`/`write_file` UND die 10 `code_edit`-Einzeltools (`path` auf Source,
  Setting `transform_enabled`) bis zu zwei Zeilen an: Diagnostics (nur
  `method` lsp/tsc, 0 errors/0 warnings -> nichts) und unused-Imports
  (`code_review op=unused_finder path=...`). Budget 320 Zeichen, 1,2 s/0,8 s
  Timeout, fail-open. Nudge (3 code-lose Read/Search/Edit-Calls in Folge -> eine
  Zeile) haengt nicht an `code_*`-Ergebnissen.
- **Commit-Gate (Pre-Commit-Hinweis):** `terminal` mit `git commit` und
  Source-Aenderungen ohne `code_review`-Op in der Session -> Block; Message
  nennt `diff_analysis`, `review_assistant`, `security_scan` und `unused_finder`
  mit Status `[erledigt]`/`[offen]` aus `usage.session_ops`. Docs-only und
  `CODE_INTEL_POLICY=0` (Setting `policy_enforce`) sind frei.
- **Session-Start-Uebersicht:** `on_pre_llm_call` haengt in der ersten
  User-Nachricht einer Eltern-Session (Projekt-Marker `.git`, `pyproject.toml`,
  `package.json`, `Cargo.toml`, `go.mod`, `setup.py`) eine Zeile an: Dateien ~,
  Sprachen Top 3, Top-Ordner 5, Verweis `code_meta op="workspace_summary"`.
  Einmal je (Session, Root), ≤ 400 Zeichen, bounded `os.walk` (600 Dateien,
  0,6 s); `CODE_INTEL_SESSION_OVERVIEW=0` schaltet aus.
- **Guard/Steering:** `pre_tool_call`-Guards fuer `terminal` (grep/tail/read auf
  Source), `read_file` (Ganzdatei) und `search_files` (Source-Suche) antworten
  mit `{"action":"block"}` + fertigem `code_*`-Aufruf; `pre_llm_call` injiziert
  Intent-Hinweise (Code/Bug-Hunt/Subagent-Steering) mit Modus-Erkennung; der
  Hint-Cache (60 s) invalidert beim Moduswechsel (`bughunt/_compat/intent.py`).
- **Auto-Index:** erster `code_graph`/`capsule`-Bedarf baut/aktualisiert die
  Callgraph-DB (`~/.hermes/code_graph/…`) unter Zeitbudget; Index-Befehle in
  `../references/standing-facts.md`.

## 3. Settings / Env

| Schalter | Default | Wirkung |
|---|---|---|
| `CODE_INTEL_NAMESPACES` | aus | `1\|true\|yes\|on\|dispatcher\|namespaces` = 8 Dispatcher statt 79 Einzeltools |
| `CODE_INTEL_EAGER_TOOLS` | leer (Modus-Default) | Komma-Liste, ueberschreibt die 4 Eager-Tools |
| `CODE_INTEL_SESSION_OVERVIEW` | an | `0/false/off/no` = keine Workspace-Zeile |
| `CODE_INTEL_POLICY` | an | `0` = Commit-Gate/Guards aus; Setting `policy_enforce` |
| Setting `transform_enabled` | an | Diagnostics/unused-Anhang nach Edit |
| Setting `project_context_line` | aus | Projekt-Zeile in `pre_llm_call` (Projects-Bridge) |
| Setting `project_default_path` | leer | Default-Projektpfad |

## 4. Entwicklung, Tests, Gates

- Dev-Repo `/home/jo/dev/plugins/code_intel`; Installation
  `~/.hermes/plugins/code_intel` (Deploy ueber `~/.hermes/bin/plugin-deploy code_intel`
  + Gateway-Restart durch Johannes von aussen; Gateway-Session kann sich nicht
  selbst restarten — Modul-Aenderungen sind erst nach Restart live).
- Tests IMMER `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest …`
  (PYTHONPATH des Hermes-Kernels vergiftet sonst die venv-losen tree_sitter-Imports;
  `tests/conftest.py` stubbt das Hermes-`tools`-Modul).
- Gates: `scripts/validate_gate.py` (16/16), `scripts/version_check.py` (Version
  konsistent in CHANGELOG/VERSION/plugin.yaml/pyproject), `ruff check --select
  F,E,T,W --ignore E501,F403,F405`, `scripts/tool_schema_audit.py` +
  `scripts/assert_audit.py` mit zwei Budget-Zweigen (Default: `--max-eager 2000
  --max-total 25000 --max-tool-tokens code_search=600`; Dispatcher:
  `CODE_INTEL_NAMESPACES=1 … --max-eager 7200 --max-total 7200
  --max-tool-tokens code_edit=1100`), Recall-Eval `scripts/tool_catalog_recall.py
  --min-recall 0.98` (Floors overall 0.98 / EN 0.95 / DE 0.90).
- Pre-Commit-Hook (~13–15 Min bei vollem Lauf: Ruff, Schema-/Token-Budget,
  Validate, Tests, Coverage ≥ 90 %, Laufzeit-Env-Release-Suite, Sammelminimum):
  `git commit` als Hintergrundprozess starten (`terminal background=true`,
  notify), Foreground bricht nach 420 s ab. **Niemals `--no-verify`.** Neue
  Tests, die die Dispatcher-Flaeche brauchen, pinnen den Modus selbst
  (Fixture setzt `CODE_INTEL_NAMESPACES=1` + `ns.reset_catalog()`).
- Release-Ablauf: Tests → VERSION/plugin.yaml/pyproject/CHANGELOG/dashboard-
  manifest.json bumpen → `README` regenerieren (Marker `<!-- README_AUTO -->`)
  → Commit → Tag `vX` → Push origin+github → GitHub-Release → plugin-deploy →
  Smoke/Log pruefen.
- Versionierung 0.00.01-Schritte (0.6.175 → 0.6.176), keine Major-Spruenge.
- Hermes-Hook-Reihenfolge: `transform_tool_result` feuert VOR `post_tool_call`
  bei `code_*`-Tools — Zustand aus `post_tool_call` (Nudge-pending) darf dort
  nicht ausgeliefert werden (sonst haengt er am falschen Ergebnis).

## 5. Verweise

- **Laufend gepflegte Fakten (zuerst):** `../references/standing-facts.md`
- Tool-Suche/Deferral: `../references/tool-search-recall-2027-01.md`,
  `../references/ab-tool-surface-2027-01.md`,
  `references/tool-reference.md`, `references/output-mode.md`,
  `references/write-paths.md`, `references/verification.md`,
  `references/runtime-env-and-self-checks.md`,
  `references/self-check-inventory.md`, `references/handler-raw-contract.md`,
  `references/lsp-bridge-wire-contract.md`, `references/language-packs.md`,
  `references/adding-a-language.md`, `references/phase5-roadmap.md`
- **Bug-Hunt:** `references/bughunt.md` (grosse Referenz: Workflow, Patterns,
  Sessions, Exports)
- **Historie (gross, nur bei Bedarf):** `references/patterns-legacy.md`
  (Patterns 1–41 aus v0.3–v0.6.25, Tool-Namen dort sind historisch!),
  `references/contracts-and-operations.md` (Release-Gates, v0.4-Tool-Tabellen,
  ast-grep-/LSP-Wire-Vertraege, Grenzen des Plugins, bughunt-Dispatcher,
  Adoption 0.6.168, Fehlerklassen)
- **Externe Skills:** `codebase-audit`, `codebase-intelligence`,
  `pre-commit-workflow-code-intel`, `skill-preflight`.

> ⚠️ Alte Tool-Namen (`code_symbols`, `code_definition`, …) sind in den
> historischen Patterns noch haeufig; im Default-Modus existieren sie als
> deferred Einzeltools (per `tool_search` auffindbar), im Dispatcher-Modus nur
> als `op=`. Bei Zweifel: Katalog/`op=help` fragen, nicht raten.
