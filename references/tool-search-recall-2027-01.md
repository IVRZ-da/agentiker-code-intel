# Tool-Search-Recall-Eval — Baseline (t1, 2026-12-31)

Messobjekt: Findet Hermes' eigene Tool-Suche (`tools/tool_search_catalog.py`,
BM25 + Gate-Token + Coverage) das richtige code_intel-Tool, wenn ein Agent
natürlich formuliert sucht? Gemessen über den **Legacy-Einzelkatalog**
(90 Tools: 76 `code_*` + 14 `bug_hunt_*`) — genau den Werkzeugkasten, der im
Deferred-Modus (tool_search / tool_describe / tool_call) registriert wird.

Repro (deterministisch, kein LLM, keine Kosten):

```
cd /home/jo/dev/plugins/code_intel
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/tool_catalog_recall.py --limit-misses 100
```

## Baseline 2026-12-31 (Version 0.6.175, Katalog 90 Tools, 107 Queries)

| Gruppe   | n   | Recall@5 | Top-1 |
|----------|----:|---------:|------:|
| overall  | 107 | 77,6 %   | 75,7 % |
| englisch |  94 | 88,3 %   | 86,2 % |
| deutsch  |  13 |  0,0 %   |  0,0 % |

Die 13 deutschen Queries („Typfehler und Linter-Diagnose für eine Datei",
„tote Funktionen", „wer ruft diese Funktion auf", „Symbol umbenennen", …)
finden **nichts**. Ursache: Der Snowball-Stemmer von Hermes ist englisch und
die Description-Texte enthalten kein deutsches Stichwort — „Diagnose",
„Typprüfung", „Aufrufer", „umbenennen", „Übersicht" existieren im Suchtext
nicht (Suchtext = Name + Toolset-Label + Description + Parameter-**Namen**,
keine Parameter-Descriptions).

## Fehltreffer englisch (11 von 94)

| Query | erwartet | tatsächlich Top-5 |
|---|---|---|
| text search pattern in codebase | code_search | [] (Gate-Token fehlt) |
| go to definition of symbol | code_definition | code_type_definition, code_symbols, code_refactor |
| who calls this function | code_references/code_callers | code_diagram_symbol |
| signature help at call site | code_signatures | [] |
| lsp code actions quickfix organize imports | code_action | [] |
| blast radius what breaks if I change a symbol | code_blast_radius | [] |
| pr impact pull request blast radius | code_pr_impact | [] |
| git blame line author whole file | code_git_blame | [] |
| list registered coding projects status | code_projects | [] |
| project detail create use switch active project | code_project | [] |
| summarise session findings statistics by severity | bug_hunt_stats | [] |

Muster: (a) generische Füllwörter im Query treffen das Gate-Token nicht
(„signature help **at call site**" → „site" fehlt), (b) fehlende Synonyme in
der Description („call sites"/„callers" fehlt bei code_callers? trifft
stattdessen diagram_symbol), (c) zu lange/fachfremde Formulierungen.

## Nach t3 (2026-12-31, Version 0.6.176, 79 Tools, Description-Override)

Umsetzung: `tools/catalog_texts.py` (79 Texte: Satz 1 ≤ 80 Zeichen mit
Capability + Suchwort, Satz 2 deutsche Stichworte in ASCII-Transliteration —
Snowball-EN zerlegt Umlaute — plus EN-Synonyme fuers Gate-Token); angewandt bei
jeder Registrierung (`_register_ast_tools`, `_register_bughunt`,
`_register_lsp_tool`). Edit-Tools nennen `dry_run=true`/`name_path`.

| Gruppe   | n   | Recall@5 | Top-1 |
|----------|----:|---------:|------:|
| overall  |  96 | 100,0 %  | 100,0 % |
| englisch |  83 | 100,0 %  | 100,0 % |
| deutsch  |  13 | 100,0 %  | 100,0 % |

11 der 107 Queries entfallen, weil ihr erwartetes Tool in t2 deprecated ist
(code_action, …). Schema-Groesse: alle 79 Tools **86.936 → 66.752 Zeichen**
(≈ −5.046 Tokens); eager 4 Tools **5.658 → 3.832 Zeichen** (≈ 958 Tok/Turn).
Floors in `tests/test_tool_catalog_recall.py`: overall ≥ 0.98, EN ≥ 0.95,
DE ≥ 0.90; Regeln (Satzlaenge, Textform, Edit-Hinweis, Override-Wiring) prueft
`tests/test_tool_descriptions_catalog.py`.

## Konsequenz für t2/t3 (Akzeptanzwerte)

- tests/test_tool_catalog_recall.py pinnt Floor: overall ≥ 0.77, EN ≥ 0.88.
- t3 schreibt die Descriptions um (erster Satz ≤ 80 Zeichen + DE/EN-Stichworte,
  u. a. diagnose/type-check/lint, references/callers/usages, unused/dead code,
  security/secret, rename, overview, history). Ziel-Marke: DE ≥ 0.80,
  EN ≥ 0.95, overall ≥ 0.90; Floors danach anheben.
- Ab 4 Query-Termen greift Hermes' 50 %-Coverage-Regel — Description soll
  deshalb 2–4 Suchbegriffe des Alltags enthalten, nicht nur API-Jargon.
