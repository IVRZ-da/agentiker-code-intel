# Adoption von code_intel: Analyse A–D, Umsetzung in 0.6.142

Datum: 2026-12-19 · Quelle der Zahlen: `~/.hermes/state.db` (read-only) via
`~/.hermes/scripts/code_intel_adoption.py` · Bezugszeitraum 30 Tage bis 2026-12-19.

## Ausgangslage (gemessen)

| Kennzahl | Wert 30 d | Wert 7 d |
|---|---|---|
| `code_*` Calls | 2000 | 209 |
| davon `code_search` | 1758 (88 %) | |
| `code_lsp` / `code_edit` / `code_graph` / `code_meta` / `code_git` / `code_review` | 97 / 53 / 52 / 22 / 10 / 7 | |
| code-naher Anteil (Ziel ≥25 %, Skill) | 8,4 % | 4,8 % |
| Fehlerquote der Calls | 21 % (8,8 % error, 12,3 % partial) | |
| `read_file` auf Source | 14.491 (2.170 ganze Datei, 12.321 Zeilenbereiche) | |
| `search_files` | 5.136 | |
| Grep-Guard-Blocks | 1.564 | |
| Patch-Sessions ohne einen einzigen `code_*`-Call | 190 von 383 = 50 % | 37 von 55 = 67 % |
| Subagenten mit `code_*` | 137 von 360 Sessions, 829 Calls | |
| `tool_describe` für `code_*` | 28 auf 1996 Calls (~1,4 %) | |

Tool-Prompt (system_prompts rowid 587): 31 Tools, **kein** `code_*` — alle sieben
Dispatcher sind deferred (`tool_search` an, Katalog-Eintrag „agentiker_code_intel
tools (7)"); `tool_describe` wird praktisch nur für die Analyse gebraucht.

## Ursachen

**A — Hinweis beschreibt den falschen Kanal.** Der Intent-Hint (hooks.py) und die
System-Sektion behaupteten `code_search op="overview" (eager)` und „All seven are
in the tool set". Real: alle sieben deferred → ein direkter `code_search`-Aufruf
schlägt fehl, der Agent muss den Umweg `tool_search` → `tool_describe` →
`tool_call` gehen. Drei von sechs kopierfertigen Beispiel-Blöcken scheiterten live
(`code_git git_blame` und `code_review diff_analysis` außerhalb eines Git-Repos,
`code_review` mit Dateipfad statt Repo-Verzeichnis).

**B — drei Defekte in den empfohlenen Ops.**
1. `code_lsp diagnostics`: der LSP-Bridge-Warte-Sleep war zu kurz — live kam
   `None`, obwohl pylsp kurz danach pushed (probe: auch nach 20 s leer).
2. `code_review diff_analysis`: prüfte `(path / ".git")` — mit einem Dateipfad
   (wie der Hint ihn liefert) immer „Not a git repository".
3. `code_edit rename`: brach mit `partial — Rename aborted` ab, wenn Referenzen in
   `dist/`-Build-Ausgaben oder `.code_intel.prev`-Backup-Kopien lagen (live in
   unitos-planer und im Plugin-Repo).

**C — Op-Entdeckung.** 70 Ops in 7 Dispatchern; je Dispatcher steht im Katalog
nur eine abgeschnittene Ein-Zeilen-Beschreibung. Nur ~20 der 70 Ops wurden in 30
Tagen überhaupt genutzt (impact, callees, blast_radius, security_scan,
tests_for_symbol, unused_finder, duplicates, complexity … nie).

**D — read_file-Guard-Lücke.** Der Guard blockte nur ganze Source-Reads >300
Zeilen. Gemessen: 1.380 Voll-Reads auf Source ≤300 Zeilen (Median 128, zusammen
190.626 Zeilen Kontext), 726 davon im Bereich 121–300.

## Umsetzung 0.6.142

| Task | Änderung | Datei |
|---|---|---|
| a1 | `_tool_search_defers_code_tools()` fragt den Host; Hint mit 7 Bridge-Blöcken (`code_search` inkl.) im deferred Modus, direkte Aufrufe im eager; Override `CODE_INTEL_BRIDGE_MODE=0/1`; Subagent-Steering und System-Sektion behaupten nicht mehr eager | hooks.py, __init__.py |
| a2 | `_git_root_status()`: `diff_analysis path=<repo>`, git-Blöcke nur in Git-Repos, diagnostics-Hinweis | hooks.py |
| b1 | `_wait_for_cached_diagnostics()` pollt bis 1,5 s auf `publishDiagnostics` | lsp/tools_core.py |
| b2 | `_repo_root()` (Aufwärtssuche nach `.git`, Datei- und Verzeichnispfad) | tools/diff_analysis.py |
| b3 | `_is_build_or_backup_path()` filtert dist/build/.next/node_modules/.prev/.bak aus der Rename-Abbruchprüfung | lsp/tools_handler.py |
| c1 | `_ops_uebersicht()`: alle Ops je Dispatcher (939 Zeichen) in der System-Sektion, kein Schema-Budget | __init__.py |
| c2 | `_intent_ops_hinweis()`: 15 Muster (rename → `code_edit`, references → `code_lsp`, blame → `code_git`, impact/callees → `code_graph`, security_scan → `code_review`, index → `code_meta`, …) | hooks.py |
| d1 | read_file-Guard-Schwelle 300 → 120 (kleine Dateien ≤120 bleiben frei) | hooks.py |

Out of scope (bewusst): `tools.tool_search = off` global (würde 36 plan_follow- und
26 firecrawl-Tools eager machen) — Config-Entscheidung, nicht Plugin-Task.

## Messung nach Deploy (2026-12-19, live 0.6.143)

Deploy: `plugin-deploy code_intel` — `live had 0.6.141` → 0.6.143, doctor 7 Tools/4 Hooks,
Reload 69 Plugins ok (die „0/7 Tools erreichbar"-Warnung ist das bekannte Frischprozess-Artefakt).

Lebendprobe:

| Probe | Ergebnis |
|---|---|
| Hinweisblock (`on_pre_llm_call`, Frischprozess gegen Live-Code) | 1668 Zeichen, deferred Bridge-Form mit 7 `tool_call`-Blöcken, `code_search` inklusive, `Passende Ops zur Frage: code_edit op=rename`; keine eager-Behauptung mehr |
| `_ops_uebersicht()` | 939 Zeichen, enthält `blast_radius`, `security_scan`, `workspace_symbols` (alle 70 Ops) |
| `code_review op=diff_analysis` auf `unitos-planer/src/config.ts` | Repo jetzt erkannt (b2 wirkt) — **neuer Fehler**: `unknown base ref 'main'`, das Repo steht auf `master` und hat kein `origin/HEAD` |
| `code_lsp op=diagnostics` auf `config.ts` | weiter `ast_heuristic` (3 „Possibly unused import"), `lsp_error: -32601 Unhandled method textDocument/diagnostic` — typescript-language-server unterstützt keine Pull-Diagnostics; der 1,5-s-Push-Wait aus b1 greift hier nicht; die Warnung kennzeichnet die Heuristik ehrlich |
| `code_edit op=rename` `scryptHashProblem` → `scryptHashFault` (dry_run) | `dist/config.js` nicht mehr in `missing_files` (b3 wirkt) — **Rest**: `test/r5-r4-reste.ts (9 refs)` fehlt weiter, Rename bleibt `partial — Rename aborted` |

In 0.6.144 geloest (Lebendprobe 2026-12-19, live 0.6.144):

- `code_review op=diff_analysis` auf `unitos-planer/src/config.ts` → `status: ok`,
  „No changes detected" (base automatisch `master` statt hart `main`; Helper
  `_default_base_ref`, auch im `review_assistant`).
- `code_lsp op=diagnostics` auf `config.ts` → `method: "tsc"`, 0 Diagnostics (vorher
  3 erfundene „Possibly unused import"-Warnungen). TS-LSP kann weder pull noch push;
  stattdessen `tsc --noEmit --pretty false -p tsconfig.json`; nur wo tsconfig+tsc
  fehlen, bleibt die AST-Heuristik.
- `code_edit op=rename` dry_run → Hinweis nennt die tsconfig-`include`-Ursache
  (`test/r5-r4-reste.ts` ausserhalb von `include: ["src"]`) + `op=refactor`.
- 0.6.145: die Hint-Zeile nennt den tsc-Weg jetzt mit — `diagnostics: … TS/JS:
  tsc --noEmit, wenn tsconfig da; sonst AST-Heuristik (keine Fakten)` (Frischprozess
  gegen die Live-Kopie: Hint 1647 Zeichen, tsc-Zeile enthalten).
- Diagnose der drei Punkte: `references/adoption-restpunkte.md`.

## Adoption-Messung nach A–D

_folgt — `code_intel_adoption.py --last 30` und `--last 7` nach einigen Tagen Nutzung._
