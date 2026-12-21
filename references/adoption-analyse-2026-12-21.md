# code_intel Adoption — Analyse D (Guard), E (tool_search), Ops (72) — 2026-12-21

Messbasis: `~/.hermes/state.db` (30 Tage bis 2026-12-21, 86.658 Tool-Calls),
`~/.hermes/logs/plugin-usage.jsonl`, `plugin-data/agentiker-code-intel/code_graph`,
Live-`tool_search`-Proben nach Deploy 0.6.152. Keine Datei geaendert ausser
diesem Bericht.

## D — Der grep-Guard: 2.019 Blocks in 30 Tagen, 437 Sessions

Quelle: pre_tool_call-Hook in `hooks.py` (`on_grep_guard`, `_read_file_guard`,
`_search_files_guard`). Gezaehlt ueber die Blockmeldung im Tool-Ergebnis.

Verteilung nach dem blockierten Tool:

| Tool | Blocks | Anteil |
|---|---:|---:|
| terminal                                                     | 1.379 | 68 % |
| search_files                                                 |   248 | 12 % |
| read_file                                                    |   197 | 10 % |
| execute_code (Guard feuert auch dort)                        |   172 |  9 % |
| uebrige (skill_view, patch, code_search)                     |    23 |  1 % |

- **504 Blocks (25 %)** enthielten bereits die `code_search op=overview`-Antwort
  im Blocktext ("Ergebnis schon hier, kein Turn noetig") — der Wert kommt an,
  aber ohne code_*-Call und damit ohne Adoption-Zaehlung.
- Naechstes Tool nach einem terminal-Block (n=1.376):
  terminal 536 (39 %), read_file 332 (24 %), search_files 202 (15 %),
  tool_call 74 (5 %), execute_code 71 (5 %), write_file 70 (5 %), patch 41 (3 %).
  -> Ganze 5 % fuehren auf die Bridge (code_*); 39 % nehmen gleich wieder ein
  Shell-Kommando (anderes Kommando, gleiche Familie).
- **Ausweichmuster:** von den 606 terminal-Folgeaufrufen nach einem Block
  enthalten **347 (57 %)** `python`/`python3`, `scratch/`, `awk`, `perl` oder ein
  `.sh`-Skript — also ein Skript-Workaround statt eines code_*-Aufrufs.
- read_file-Block: 152 von 197 (77 %) folgen mit einem zweiten read_file
  (jetzt mit offset/limit) — der Guard diszipliniert dieses Tool tatsaechlich.
- search_files-Block: 138 von 248 (56 %) -> read_file, 36 terminal, 34
  search_files; code_* praktisch null.
- Blocks pro Tag: ~67; 437 von 549 Sessions (80 %) begegnen ihm mindestens
  einmal. Er ist damit die haeufigste Interaktion des Agents mit code_intel —
  und die einzige, die er als Hindernis erlebt.

Bewertung:
1. Die Guards wirken auf **Leseverhalten** (weniger ganze Dateien), aber sie sind
   kein Adoptionshebel: die Umleitung in code_* passiert in 5 % der Faelle.
2. Das Ausweichmuster (Skript statt `grep`) ist dokumentiert (Memory-Eintrag,
   `.py`-Endung weglassen, dynamische Namen) — der Agent lernt, den Guard zu
   umgehen, nicht das bessere Werkzeug zu nutzen.
3. Der Payload im Block (Overview) lenkt den Agenten ab, ohne Spur fuer die
   Adoption-Messung (Datensatz-Auswertung unterbescht die Nutzung um 504).
4. Optionen: (a) Guard-Payload zusaetzlich eine "Gemeint ist code_search op=…"-
   Zeile mit dem fertigen Aufruf des konkreten Falls (nicht allgemein, sondern
   der zum Pfad passende; der Block baut overview schon mit dem Pfad).
   (b) terminal-Block auf Code-Pfade abmildern (nur einen Code-Pfad blocken,
   wenn ein code_*-Op die naechste Zeile ist), aber Retry-Quote 39 % spricht
   fuer (a) plus (c) workaround nicht mehr belohnen: ein Block, der mit
   `python -c` sofort umgehbar ist, erzieht zur Umgehung — entweder konsequent
   oder auf read_file/source_oversize beschraenken.
   (d) Adoption-Zaehlung: eine Block-`overview`-Zahl als "via guard" getrennt
   ausweisen (Spalte in `plugin-usage.jsonl`, z. B. `origin=guard`), sonst ist
   die Zahl aus dem Adoption-Skript dauerhaft zu niedrig.

## E — tool_search: 30 Calls in 30 Tagen, deutsche Queries treffen null

- 30 `tool_search`-Calls mit 44 Queries in 30 Tagen (0,03 % aller Calls).
- 29 davon `tool_describe` auf code_*; 202 `tool_describe` insgesamt.
- Von den 44 Queries enthielten die meisten ein englisches Op-Wort
  ("references", "impact", "rename", "blame") und trafen damit; die drei
  **rein deutschen** Queries dieser Session (Live-Probe 21.12.2026):
  "Quellcode analysieren Datei Symbole", "wer ruft diese Funktion auf Aufrufer",
  "Codebasis Abhaengigkeiten Zyklen" -> **0 Treffer** (Ergebnis: `matches: []`,
  Hinweis „Retry with the service name plus a concrete action").
- Englisch zum Vergleich: "code search symbols overview" -> 1 Treffer
  (`code_meta`), "callers references graph impact" -> 1 Treffer (`code_graph`).
  tool_search matcht lexikalisch auf die Einzeilen-Beschreibung; die deutsche
  Formulierung kommt dort nicht vor.
- Nach dem Eager-Deploy (0.6.152) fuehrt der Katalog `agentiker_code_intel`
  nur noch **6 Tools** (`tool_search` liefert `tool_count: 6`); `code_search`
  ist nicht mehr deferred. Der Eintrag in der Steering-Sektion
  ("Deutsch -> Dispatcher") bleibt als Umgehung: 7/7 deutsche Queries mit dem
  Dispatcher-Namen als Suchbegriff treffen.
- Katalog: `total_available` 82 deferred Tools; das Budget `listing_max_tokens`
  (4.000 Tokens) und das Schema-Budget (4.849/4.900 Tokens gesamt) lassen
  keine deutschen Aliase in die Tool-Beschreibungen zu. Die deutsche Zuordnung
  muss im Prompt bleiben (Steering-Sektion, 2.549 Zeichen) — oder als
  Werkzeugtabelle in die Sektion, sobald Platz ist.
- Fazit E: tool_search ist kein Hauptweg (30 Calls); es verliert nur bei
  deutschen Queries. Wirksamer als Schema-Texte: der per-Turn-Hint (C) und die
  deutsche Mapping-Zeile in der Sektion. Empfehlung: in der Sektion
  "Deutsch -> Dispatcher" um die 28 Null-Ops-Konzepte erweitern (siehe Ops)
  und die tool_search-Antwort im Agenten nicht als Pflichtuebung behandeln.

## Ops — Nutzungsmatrix aller 72 Ops (30 Tage, plugin-usage.jsonl)

Von 72 Ops (ohne help/batch; 7 Dispatcher) wurden **44 genutzt, 28 nie** (0 Calls).
Verteilung: code_search 8/8 benutzt, code_lsp 10/20, code_graph 7/12,
code_edit 10/11, code_review 4/8, code_git 1/5, code_meta 5/8.

Genutzt (Calls, 30 d):

| Dispatcher | genutzt |
|---|---|
| code_search | search 919, symbols 428, overview 311, capsule 91, todo_finder 7, query 5, explain 1 |
| code_lsp | diagnostics 43, references 37, definition 4, hover 4, document_symbols 2, completion 1, highlight 1, folding_range 1, semantic_tokens 1, prepare_rename 1 |
| code_graph | callers 24, dependency_graph 6, blast_radius 3, impact 3, hot_paths 3, call_hierarchy 2, callees 1 |
| code_edit | rename 11, insert_before 7, refactor 5, batch_refactor 4, replace_body 4, format 4, move 2, safe_delete 2, migration 2, insert_after 1 |
| code_review | diff_analysis 5, security_scan 1, unused_finder 1, ui_gap 1 |
| code_git | git_blame 5 |
| code_meta | index 7, workspace_symbols 5, export 3, workspace_summary 2, framework 1 |

28 Ops mit 0 Calls:

- code_search: `search_by_error`
- code_lsp: `implementations`, `type_definition`, `type_hierarchy`,
  `document_links`, `signatures`, `inlay_hints`, `inline_values`,
  `selection_range`, `code_lens`, `linked_editing`
- code_graph: `graph_query`, `cycle_detector`, `metrics`, `complexity`,
  `diagram_symbol`
- code_edit: `action`
- code_review: `review_assistant`, `pr_impact`, `duplicates`,
  `tests_for_symbol`
- code_git: `git_diff_file`, `git_log_symbol`, `merge_conflict_finder`, `timeline`
- code_meta: `dependency_risk`, `docstring_generate`, `generate_tests`

Einordnung (welche Ops ueberhaupt Agenten-Nutzen haben):

- Reine IDE-/Editor-Ops, die eine Oberflaeche mit Cursor und Auswahl
  voraussetzen: `inlay_hints`, `inline_values`, `selection_range`, `code_lens`,
  `linked_editing`, `document_links`, `folding_range`. Sie sind im
  Agentenkontext fast wertlos; 5 von ihnen stehen deshalb zu Recht bei 0.
  Vorschlag: als "editor-only" markieren (nicht als Zielgroesse zaehlen).
- Abfrage-Ops mit klarer Frage: `implementations` (wer implementiert ein
  Interface), `type_definition`, `type_hierarchy`, `signatures`,
  `search_by_error` (Stacktrace → Stelle), `git_diff_file`, `git_log_symbol`,
  `timeline`, `merge_conflict_finder`, `review_assistant`, `pr_impact`,
  `duplicates`, `tests_for_symbol`, `unused_finder`, `security_scan`,
  `cycle_detector`, `metrics`, `complexity`, `hot_paths`, `dependency_risk`,
  `graph_query`, `diagram_symbol`, `docstring_generate`, `generate_tests`,
  `action`.
- Diese 25 sind erreichbar, sobald die Frage im Intent-Hint oder in der
  Sektion einen Trigger hat. `_INTENT_OPS` deckt bisher 15 Muster ab; es fehlen
  u. a.: "stacktrace/error/warum stuerzt" (`search_by_error`),
  "interface/implementiert" (`implementations`), "typen/signatur"
  (`type_definition`/`signatures`), "was hat sich geaendert/diff"
  (`git_diff_file`/`timeline`), "merge-konflikt" (`merge_conflict_finder`),
  "reicht/abhaengigkeitsrisiko" (`dependency_risk`), "komplexitaet"
  (teilw.), "tests fuer" (`tests_for_symbol`), "review gegen main"
  (`pr_impact`/`review_assistant`), "doppelte/duplikat" (teilw.),
  "toten code" (`unused_finder`), "sicherheit/schwachstelle" (vorhanden),
  "zyklus/abhängigkeitsgraph" (vorhanden als dependency_graph).
- Umsetzung: `_INTENT_OPS` um diese Begriffe erweitern (je ein Muster), die
  Ops-Liste in der Sektion bleibt (`_dispatcher_ops_line`), und die
  Fehlerquoten der Ops mit 0 Calls vorher probemessen (z. B. `review_assistant`
  vs `diff_analysis` — letzteres 60 % Fehler). Zielgroesse realistisch:
  48–50 von 72 (ohne die 7 Editor-Ops und ohne `action` = kein erwarteter
  Bug); nicht 72/72.

## Umsetzungsstand 0.6.153 (21.12.2026)

- **Ops-Empfehlung umgesetzt**: `hooks._INTENT_OPS` um die fehlenden Konzepte
  erweitert (search_by_error, implementations, type_definition, signatures,
  git_diff_file, timeline, merge_conflict_finder, dependency_risk,
  docstring_generate, generate_tests, graph_query; cycle_detector und
  pr_impact in bestehenden Zeilen). Jeder Op vorher live geprobt (erste
  Fehlerquoten-Probe: alle ok mit den genannten Pflicht-Argumenten).
  `tests/test_intent_ops_space.py`.
- **D (Guard) umgesetzt**: Blockmeldung nennt den fallbezogenen Aufruf mit
  echtem Pfad/Suchbegriff (`_guard_concrete_call`, `_guard_source_path`);
  Glob/unaufloesbar -> alte Platzhalterform. Die Guard-Verhaltensaenderung
  (Option b/c: terminal-Guard einschraenken, Umgehung nicht belohnen) ist
  offen — sie braucht eine eigene Messung. `tests/test_guard_concrete_call.py`.
- **E offen**: deutsche Aliase in der Steering-Sektion wurden noch nicht um
  die Null-Ops erweitert; tool_search bleibt lexikalisch (6 deferred
  code_intel-Tools nach Eager code_search).
- Nebenfund behoben: xdist-Flake in `tests/conftest.py` (toolsets-Import vor
  dem `_HERMES_CORE_TOOLS`-Snapshot).
