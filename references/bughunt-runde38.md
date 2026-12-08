# Bughunt Runde 38 — code_intel 0.6.101

Datum: 2026-12-08 · Session `a4a18fa7-aee` · Repo `/home/jo/dev/plugins/code_intel`
Auftrag: die acht in R37 vertagten Punkte („Runde 38 — Ausblick") abarbeiten.
Baseline: 4776 passed, 41 skipped (Werkstatt, Python 3.13.5).

## Ergebnis

| Befund | Klasse | Befund | Fix | Beleg |
|---|---|---|---|---|
| R38-01 | P2 | `type_hierarchy` TS-Query war **unmoeglich** — `class_heritage` traegt keine `identifier`, sondern `extends_clause`/`implements_clause`; Interfaces nutzen `extends_type_clause`. Der `except` schluckte den QueryError: fuer **jede** TS-Datei kam None. | Query neu, 4 Patterns | `probe_ts_ast.py`, `probe_ts_fix.py` (4/4), `test_typescript_*` |
| R38-02 (R37-06) | P3 | Qualifizierte Basen (`class X(collections.abc.Sized)`) fehlten: die Python-Query matchte nur `identifier`, nicht `attribute`. | zweites Pattern | `probe_r37_06.py`: `Qual -> None` vs. `Qual <- collections.abc.Sized` |
| R38-03 (R37-13) | P2 | Zehn Ops deuteten `line=0/-1` still als erste Zeile: `prepare_rename`, `selection_range`, `type_definition`, `implementations`, `linked_editing`, `signatures`, `timeline` (erfand „symbol at line 0"), `git_log_symbol`, `action`, `docstring_generate`. Fuenf Ops hatten den Guard schon. | zentraler `line_guard` an der Registrierung | `semantik.csv`/`semantik2.csv`, `guard_e2e.csv` (17/17 geschuetzt) |
| R38-04 (R37-16) | P3 | `action(apply_index=N)` meldete `"applied": true` **unbedingt** — auch wenn jede Datei scheiterte (Symlink-Guard, Range out of file). | `applied_files`/`failed_files`, `partial` + Warnung, Totalausfall = `fmt_err` | `test_action_partial_write_is_not_success` |
| R38-05 (R35-W12) | P3 | `batch_refactor` sicherte im ast-grep-Pfad nichts: ast-grep schreibt selbst, `backups` blieb leer, obwohl der Docstring Backups zusagte. | `backup_file()` fuer jeden Kandidaten vor dem Lauf | `test_batch_refactor_backs_up_before_ast_grep` |
| R38-06 (R37-12) | P3 | `_ast_grep_apply` gab bei Fehler `None` ohne Text — der Agent sah nur „Details stehen im Plugin-Log". | `detail_out` + `Ursache: …` im Payload | `test_ast_grep_apply_reports_cause` |
| R38-07 | P3 | Auch der **JavaScript**-Fallback war tot: tree-sitter-javascript fuehrt `class_heritage` mit direktem `identifier` und `identifier` als Klassennamen; die TS-Query ist dort unmoeglich. Verdeckt durch eine tautologische Assertion (`result is None or result is not None`) — und `test_typescript_graceful_fallback` schrieb den QueryError als Soll fest, obwohl sein Docstring die Loesung nannte. | eigene `_JS_CLASS_EXTENDS`-Query, Auswahl nach `lang_key`; beide Tests pruefen jetzt Verhalten | `test_javascript_supertype_resolved`, `test_typescript_supertype_resolved` |

## Die Semantik-Matrix (R37-13/15)

Zwei Durchlaeufe waren noetig. Der erste (`semantik.csv`, 94 Zeilen) ueberbewertete:
er meldete 72 „inkonsistent", weil er Ops mit **optionalem** `line` mitschleppte, denen
der Aufruf zugleich ein `symbol` gab — dort ist `line` zu Recht egal.

Der zweite Durchlauf (`semantik2.csv`, 51 Zeilen) prueft nur Ops, bei denen `line`
**required** ist und kein `symbol` konkurriert:

    5 mit Guard   definition, highlight, hover, references, type_hierarchy
    10 ohne       action, docstring_generate, git_log_symbol, implementations,
                  linked_editing, prepare_rename, selection_range, signatures,
                  timeline, type_definition
    2 Sonderfall  completion ("No completions at position"), generate_tests

`character` ist **nie** required — `character=0` heisst dokumentiert „Spalte
automatisch ableiten" (`references(character=0)` liefert `query.character=5`).
Das ist korrekt, nur undokumentiert; aus Budgetgruenden keine Schema-Aenderung.

## Der Guard

`_guards.line_guard(schema, handler)` sitzt an der **Registrierung** (`__init__.py`
fuer die AST-Tools, `lsp/handlers.py` fuer die LSP-Tools) und greift nur, wenn das
Schema `line` als Pflichtfeld fuehrt. `git_blame` ist ausgenommen: dort ist
`line=0` dokumentiert „ganze Datei".

Anker gegen die echte Registrierung (`probe_guard_e2e.py`, FakeCtx wie der Loader):
**70 Tools registriert, 17 mit Guard, 0 ohne Schutz.**

## Nicht umgesetzt (begruendet)

- **R37-14 Schema-Budget**: 7 Dispatcher, 19.551 Zeichen ≈ 4.888 Tokens eager bei
  4.900 Limit. Ein Split wuerde Tools 7 → 11 treiben; die Feldsammelbecken sind
  der Preis fuer die Dispatcher-Architektur. Entscheidung: kein Split, `op=help`
  bleibt der Ort fuer die wirksamen Felder.
- **`rename` mit `line=0` ohne `symbol`**: `line` ist dort optional, der Guard
  greift bewusst nicht. Der Lauf meldet `partial` mit Begruendung.

## Lehren

1. **Ein `except` um `Query(...)` verbirgt tote Grammatik-Queries.** Der TS-Fallback
   war seit dem Grammatik-Update tot, ohne eine einzige Warnung. Ein Query-Smoke-Test
   haette es beim ersten Lauf gezeigt (`test_query_compiles_for_both_grammars`).
2. **Messt die Messung.** 72 „Befunde" wurden zu 10, weil der erste Harness Ops mit
   optionalem Feld mitzaehlte. Der zweite Durchlauf filterte auf `required`.
3. **0444 ist kein Schreibschutz.** `write_source` schreibt per tempfile+replace;
   ein Test auf Dateirechte beweist nichts. Der Symlink-Guard ist der harte Fall.
4. **Ein grüner Test kann den Fehler enthalten.** Zwei Tests haben den toten
   TS/JS-Fallback jahrelang als Soll festgeschrieben: der eine mit
   `assert result is None` und einem Docstring, der die Lösung nannte, der andere
   mit einer Assertion, die immer wahr ist. Ein Test, der nicht scheitern kann,
   ist keine Abdeckung.
