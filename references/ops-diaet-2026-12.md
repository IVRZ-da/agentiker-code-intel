# Ops-Diaet-Entwurf — code_intel (Task t1, Plan codeintel-verbesserung-2026-12-22)

Datum: 2026-12-22. Datenbasis: state.db (messages, 30 d bis 13:40), collect() aus
~/.hermes/scripts/code_intel_adoption.py, namespaces.py GROUPS (72 code_*-Ops; bughunt mit
14 Ops hier nicht bewertet), Schema-Token-Messung via scripts/tool_schema_audit.py (Stand
0.6.161). Bezug: references/adoption-nachmessung-2026-12-22.md.

## 1. Nutzungsmatrix 72 Ops (Calls 30 d / 7 d, bezogen auf `op`-Argument)

code_search (8): search 1245/350 · symbols 540/90 · overview 266/50 · capsule 113/20 ·
  todo_finder 9/1 · query 5/2 · explain 2/0 · search_by_error 0/0
code_lsp (20): references 38/3 · diagnostics 49/16 · definition 5/2 · hover 5/2 ·
  document_symbols 3/2 · implementations 1/1 · type_definition 1/1 · type_hierarchy 1/1 ·
  completion 1/1 · signatures 1/1 · highlight 1/1 · folding_range 1/1 · semantic_tokens 1/1 ·
  prepare_rename 1/1 · document_links 0/0 · inlay_hints 0/0 · inline_values 0/0 ·
  selection_range 0/0 · code_lens 0/0 · linked_editing 0/0
code_graph (12): callers 30/2 · dependency_graph 10/1 · blast_radius 4/0 · hot_paths 4/0 ·
  impact 3/0 · call_hierarchy 2/0 · callees 1/0 · graph_query 0/0 · cycle_detector 0/0 ·
  metrics 0/0 · complexity 0/0 · diagram_symbol 0/0
code_edit (11): rename 13/8 · replace_body 12/0 · insert_before 9/0 · refactor 5/4 ·
  batch_refactor 5/1 · format 4/0 · safe_delete 3/0 · migration 3/0 · move 2/0 ·
  insert_after 1/0 · action 0/0
code_review (8): diff_analysis 6/5 · unused_finder 3/0 · security_scan 1/0 · ui_gap 1/1 ·
  review_assistant 0/0 · pr_impact 0/0 · duplicates 0/0 · tests_for_symbol 0/0
code_git (5): git_blame 8/2 · timeline 2/0 · git_diff_file 0/0 · git_log_symbol 0/0 ·
  merge_conflict_finder 0/0
code_meta (8): index 9/0 · workspace_symbols 5/2 · export 3/0 · workspace_summary 2/1 ·
  framework 1/1 · dependency_risk 0/0 · docstring_generate 0/0 · generate_tests 0/0

Summe: 72 Ops deklariert, **49 in 30 d genutzt, 23 bei 0 Calls**.
Konzentration: search+symbols+overview+capsule = 2164 von 2475 code_*-Calls = 87,4 %.
Ein-Call-Ops (1/30 d) sind ganz ueberwiegend Smoke-Aufrufe (debug_all_ops / Tests), keine
Alltagsnutzung. Legacy-Rest: 6 Calls ohne op + 1x code_dependency_graph (Alt-Toolname).

## 2. Klassifikation (Vorschlag)

Kern-Ops (20; bleiben im Schema sichtbar):
  code_search: search, symbols, overview, capsule, todo_finder
  code_lsp: definition, references, hover, diagnostics
  code_graph: callers, dependency_graph
  code_edit: refactor, batch_refactor, rename, replace_body, insert_before
  code_review: diff_analysis
  code_git: git_blame
  code_meta: index, workspace_symbols
  Kriterium: >=5 Calls/30 d PLUS klare Alltagsrelevanz; Grenzfaelle (je 5) sind
  hover/definition/refactor/batch_refactor/workspace_symbols -> Kern, query (5, dafuer
  fehleranfaellig: ~50 tree-sitter-Query-Fehler/30 d) -> advanced.

editor-only (7; aus dem Schema streichen, Handler kann bleiben):
  inlay_hints, inline_values, selection_range, code_lens, linked_editing, document_links,
  folding_range (6 davon 0 Calls, folding_range 1 Smoke-Call). Fuer Agenten-Aufrufe in
  Hermes ohne Editor-UI wertlos, kosten Enum-Tokens und Auswahlrauschen.

advanced (45; uebrige Ops = alles, was weder Kern noch editor-only ist):
  code_search: query, explain, search_by_error
  code_lsp: implementations, type_definition, type_hierarchy, document_symbols, completion,
    signatures, highlight, semantic_tokens, prepare_rename
  code_graph: callees, call_hierarchy, blast_radius, impact, graph_query, cycle_detector,
    hot_paths, metrics, complexity, diagram_symbol
  code_edit: insert_after, move, safe_delete, format, action, migration
  code_review: review_assistant, pr_impact, security_scan, unused_finder, duplicates,
    tests_for_symbol, ui_gap
  code_git: git_diff_file, git_log_symbol, merge_conflict_finder, timeline
  code_meta: export, dependency_risk, workspace_summary, framework, docstring_generate,
    generate_tests
  Diese bleiben funktional erreichbar (Wert: impact/blast_radius/tests_for_symbol/security_scan
  sind fachlich wichtig, nur nicht im Alltag gerufen), aber nicht mehr im Schema-Enum.

## 3. Advanced-Gruppe — Mechanik (Empfehlung)

Zwangsbedingung: Der Host validiert `op` gegen das Enum (ein Wert ausserhalb wird vor dem
Handler abgelehnt). Ein Streichen aus dem Enum ohne Ersatz heisst also "nicht mehr aufrufbar".
Drei Moeglichkeiten:

A) Sentinel `op=advanced` je Gruppe + Parameter `subop` (Empfehlung):
   - enum = ["help", "batch", <Kern-Ops>, "advanced"]
   - neues Property `subop` (string, ohne Enum): "bei op=advanced: Name aus op=help"
   - Handler: op=="advanced" -> subop aufloesen, gegen die Advanced-Liste der Gruppe pruefen,
     dann an den bestehenden Handler durchleiten; op=help listet weiterhin ALLE Ops inkl.
     Advanced (Entdeckung per Hilfe bleibt).
   - op=help query=<op> zeigt Pflichtfelder/Beispiel fuer den Advanced-Op (vorhanden).
   - Token-Effekt: Enum schrumpft um 204 Tok (72 -> 20 Ops), dazu fallen Property-Felder,
     die nur Advanced-Ops brauchen, aus _param_meta; dagegen +7x "advanced"-Enum-Eintrag und
     +7x subop-Property (~150-250 Tok). Unterm Strich ~+-0 bis -200 Tok — nicht der Gewinn;
     der Gewinn ist Sichtbarkeit (20 statt 72 Ops im Schema) und kuerzere Union-Properties.

B) Neue Gruppe `code_adv` als 9. Dispatcher:
   - enum der 45 Advanced-Ops (~178 Tok Enum allein) + Union-Properties (gross, +~300-600 Tok).
   - Nur machbar, wenn anderswo gekuerzt wird; dafuer ein sauberes "selten"-Tool.
   - Risiko: neue Gruppe im Katalog + Diagnose/Bridge, mehr Flaechen-Code.

C) Nichts verstecken, stattdessen 23 Zero-Ops + 7 Editor-Ops komplett streichen:
   - kleinster Eingriff, ~250-300 Tok weniger (Enum + Properties), aber verliert die
     fachlich relevanten Null-Ops (impact, tests_for_symbol, security_scan ...) endgueltig.

Empfehlung: **A** (verstecken, nicht loeschen), editor-only streichen. B nur, wenn A nicht
sauber in `_make_handler` passt; C nicht, weil impact/tests_for_symbol/security_scan im
Alltag sonst nie entdeckt werden.

## 4. Token-Bilanz (Ist, 0.6.161; scripts/tool_schema_audit.py)

| Tool | Tok gesamt | eager |
|---|---|---|
| bughunt | 1.592 | nein |
| code_edit | 979 | nein |
| code_search | 870 | ja |
| code_graph | 752 | nein |
| code_review | 724 | nein |
| code_meta | 639 | nein |
| code_lsp | 589 | nein |
| code_git | 442 | nein |
| Summe | 6.588 | eager 870 |

- Enum-Anteil je Gruppe (geschaetzt Tok, 4 Zeichen/Tok): Search 29, LSP 85, Graph 48, Edit 40,
  Review 36, Git 26, Meta 38 = 302 Tok. Nach Kern-Diaet: 204 Tok gespart (Rest 98).
- Editor-only entfernen = 34 Enum-Tok; Advanced verstecken (Option A) = 178 Enum-Tok minus
  Sentinel/subop-Kosten.
- **Nebenbefund Gate:** .githooks/pre-commit ruft `assert_audit.py . --max-eager 6600` —
  `--max-eager` prueft aber nur `eager_tokens` (870), nicht `total_tokens` (6.588). Das
  in standing-facts genannte "Gate 6.600" greift fuer die Gesamt-Summe bislang NICHT.
  Vorschlag fuer t2: zusaetzlich `--max-total` setzen (nach Diaet z. B. 6.500) und
  `--max-eager` an die echte Eager-Menge anpassen (nach t3 ~1.600).

## 5. Umsetzungshinweise fuer t2

1. GROUPS-Basis: je Gruppe `ops` (Kern) + neue ADVANCED_OPS-Map; `build_tool_specs`: enum =
   ["help","batch",*core,"advanced"] (nur Gruppen mit Advanced-Ops), Handler bekommt
   core+advanced, `_param_meta` ueber core (Advanced-Felder ueber op=help/query).
2. op=help: ALLE Ops (core+advanced) listen, mit Markierung `(advanced)`; `_foreign_group_hints`
   unveraendert lassen; Gruppen-Description: Kern-Op-Saetze bleiben, Advanced nicht erwaehnen.
3. Tests: tests/test_namespaces.py (help/Message/Enum), test_manifest_capabilities.py,
   test_assert_audit.py; Smoke ueber tests/test_all_ops_registered oder analog.
4. Verify: pytest tests/test_namespaces.py tests/test_manifest_capabilities.py tests/test_assert_audit.py -q -x
   + assert_audit . --max-eager 6600 --max-tool-tokens code_edit=1000 (+ neu --max-total 6500).
5. Nach dem Diaet-Lauf erneut messen und die tatsaechliche Tok-Bilanz in den CHANGELOG-Eintrag.

## 6. Offene Fragen

- Sentinel-Name: "advanced" vs. "more" vs. "ext" (kurz, selbsterklaerend; advanced empfohlen).
- Bleibt `query` (5 Calls, fehleranfaellig) advanced oder Kern? Entwurf: advanced.
- Soll `op=help` ohne query nach Gruppen die Advanced-Namen nennen (Token nur on-demand, ja)?

## 7. Nachtrag — Umsetzung t2 (2026-12-22)

Option A umgesetzt (namespaces.py: _EDITOR_ONLY_OPS, _CORE_OPS, _advanced_ops;
op=advanced + subop=<op>; Help markiert "(advanced)"). Editor-Ops entfernt, Advanced
versteckt, jedoch ueber den Sentinel und direkt weiter erreichbar (Handler-Liste
unveraendert fuer Tests/Altaufrufe). Fuer Advanced-Ops validiert die Gruppenpruefung
weiter gegen die alte Union (all_props) — sonst wuerde z. B. call_hierarchy mit
direction=incoming am Kern-Enum LR|TD scheitern.

Gemessen (assert_audit.py, 0.6.161 -> nach t2):
- gesamt 6.588 -> 5.277 Tokens (-1.311, -19,9 %), eager 870 -> 786 Tokens (-84).
- pro Tool: code_search 870->786, code_lsp 589->482, code_graph 752->540,
  code_edit 979->715, code_meta 639->462, code_review 724->366, code_git 442->333,
  bughunt 1.592 unveraendert.
- Enum saemtlicher code-Gruppen: 72 deklarierte Ops sichtbar 20 Kern + advanced-Sentinel;
  bughunt unveraendert (14 Ops, kein Sentinel).
- Tests: 6.939 passed, 43 skipped (Volllauf); neu tests/test_namespaces.py::TestOpsDiaet.
