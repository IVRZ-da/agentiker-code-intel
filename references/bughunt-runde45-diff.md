# Bughunt Runde 45 — Fixwellen-Audit (diff-first)

Datum: 2026-12-12 · HEAD `2d2b6ac` · VERSION 0.6.122 · Session `8d2d67f1-028`
Projekt: `/home/jo/dev/plugins/code_intel` · Diff-Basis: `v0.6.118..HEAD` (Wellen 1-4)

Methode: `git diff -U2 v0.6.118..HEAD` über die 15 angefassten Quelldateien (729 Diff-Zeilen),
je Fix eine Zeile *Fix | deklarierter Ort | Urteil*. Urteil heißt hier **Code-Lesung**;
die Messung führt die jeweilige Lane (`bughunt-runde45-laneA/B/C.md`) aus. Alle
Zeilenangaben gegen den Arbeitsbaum bei 0.6.122 geprüft.

## Messbasis dieser Runde

| Messung | Ergebnis |
|---|---|
| Baseline `pytest tests/ -q --no-cov` (Dev-venv 3.13.5) | **5152 passed, 40 skipped, 0 failed**, 163 s (R44: 5055) |
| Op-Screening `debug_all_ops --mode both` | 70 Ops: **66 ok, 4 error** — alle vier aus der Legit-Liste (`implementations`, `linked_editing` = JSON-RPC -32601; `call_hierarchy` mit `format='text'`; `dependency_graph` mit `direction='both'`) |
| Semantik-Screening | 4 Hinweise: `completion.character=None`, `blast_radius.depth_note=None`, `replace_body.would_write=None`, `insert_after.raw_code=None` |
| Query-Smoke (Skill-Kopie) | Exit 1, 5 rote Literale, alle klassifiziert (siehe unten), kein Produktiv-Query defekt |

Query-Smoke-Klassifikation (jedes rote Literal an der Fundstelle gelesen):

- `tests/test_type_hierarchy.py:63/73/551` — Test-Fixtures (TS-Quelltext als Query übergeben), 3×.
- `tools/export.py:340` `param_pattern` — **Regex**, kein tree-sitter-Query (Regel: Name enthält `pattern`), Fehlalarm.
- `tools/symbols_extractor.py:39` `query_text` — **sprachgemischter Fallback**: ein Text mit
  `function_definition` (Python/TS) *und* `function_declaration` (JS/Go) *und*
  `class_declaration` (TS) kompiliert in keiner Grammatik; erreichbar nur, wenn
  `_SYMBOL_QUERIES[lang]` leer ist, und loggt dann nur auf `debug` und gibt `None` zurück.
  Bekannter P3-Fall, unverändert.

## Fixwellen-Bilanz (Wellen 1-4, 0.6.119-0.6.122)

| Fix | Deklarierter Ort | Urteil (Code-Lesung) |
|---|---|---|
| R44-01 Syntax-Gate im Text-Fallback | `tools/batch.py:1191-1266` (Marker :1193) | **hält strukturell**: `written_originals` wird vor dem Write gefüllt (:1181/:1197), das Gate läuft über alle geschriebenen Dateien, kaputte werden aus den Vorher-Bytes zurückgenommen (:1219), `pre_existing` bleibt stehen und wird gezählt. Offene Meßpunkte: Restore per `Path.write_bytes` (kein Modus-/Atomaritäts-Erhalt wie `write_source`), `changes_applied` und `files_changed` werden bei Restore **nicht** korrigiert (nur `files_actually_changed`, :1256), `language=None` als Gate-Sprache. → Lane A |
| R44-02 `_indent_block` dedentet vor | `tools/ast_edit_tools/base.py:329-345` | **hält für `indent > 0`**, aber die Dedent-Logik sitzt hinter `if indent:` (:340). Bei `indent == 0` (Insert auf Modulebene) mit eingerückt übergebenem Code bleibt die Einrückung stehen → Hypothese P2. → Lane B |
| R44-03 FIFO-Guard | `_import_graph.py:180`, `lsp/extra/completion.py:204/430/584`, `lsp/extra/tokens.py:28`, `lsp/tools_handler.py:308` | **an den fünf genannten Stellen hält es** (Guard vor `read_bytes`/`open`). Zwei Lücken sichtbar: (a) `tools/blame.py:194-205` (neu, R44-14) liest die Datei mit `open(target,"rb")` in :200 **ohne** `file_problem` — eine FIFO blockiert dort weiter; (b) `_import_graph` gibt bei `file_problem` still `[]` zurück, ohne Skip-Zähler im Index-Payload. → Lane B |
| R44-04 Dry-Run-Gate | `tools/pattern.py:194-253`, `tools/migration.py:441-465`, `tools/ast_edit_tools/safe_delete.py:141-148` | **teilweise**: `refactor` baut den Kandidaten, prüft ihn und liefert `would_write`/`preview` (bis 20 000 Zeichen); `migration` prüft im Dry-Run denselben Kandidaten und schreibt den Grund nach `rule_errors`; `safe_delete` erhält **nur Flags** (`would_write: true`, `gate: "not evaluated in dry_run"`) — **kein Zieltext**, der Dry-Run bleibt also keine Vorschau. → Lane A |
| R44-05 verschachtelte Treffer | `tools/pattern.py` | **nicht angefasst** in 0.6.119-0.6.122 (kein Diff-Hunk) → offen. → Lane B |
| R44-06 latin-1 stille Null | `tools/batch.py:1082-1096` | Der Hunk betrifft nur die **Vorschau** (`new_hint`), nicht den stillen Nulllauf (`status ok` + leere Änderungsliste auf latin-1). → Lane A |
| R44-07 rename-Gegenprobe | `lsp/tools_handler.py:719-770` | **hält für die vier gemeldeten Muster**: String-Literale werden vor der Prüfung entfernt, jede `import`-Zeile gilt als Modulnennung, `from <pfad> import …` prüft nur das Importziel, `pkg.NAME.` ist Modulpfad. Neue Lücken laut Code: Kommentarzeilen (`# alpha`) gelten weiter als Referenz, und mehrzeilige Strings/Docstrings werden nicht erkannt (das Entfernen arbeitet zeilenweise). → Lane B |
| R44-08 LSP-Timeout ehrlich | `lsp/extra/completion.py:98-125, 485-520` (`last_failure` in :106/:490) | **hält**, Voraussetzung erfüllt: `last_failure(max_age)` existiert in `lsp/bridge/server.py:1103`. Verdacht: `except Exception` verschluckt einen Signature-Fehler still (dann ist der Fix wirkungslos, ohne dass ein Test fällt). → Lane B prüft den echten Timeout |
| R44-09 `\$`-Escape | `tools/batch.py:390-410`, `tools/pattern.py:62-66` | **hält strukturell**: `_protect_escaped_dollars` existiert (`pattern.py:48`) und wird im Rewrite-Template angewandt, der Batch-Template-Umbau behandelt `\$NAME` vor dem Capture-Zweig. Meßpunkt: Muster mit *mehreren* `\$` und gemischt `\$` + `$CAP`. → Lane A |
| R44-10 Gate-Ausgangszustand | `_write_gate.py:74-106` (:99) + drei Aufrufer | **hält**: `syntax_problem(..., original=)` liefert `None`, wenn das Original schon unparsbar war; `batch`, `migration`, `pattern` reichen die Original-Bytes durch. Nebenwirkung (dokumentierte Absicht, aber ungetestet): in einer kaputten Datei wird auch eine **Verschlechterung** nicht mehr blockiert — es gibt keinen Fortschritts-Vergleich. → Lane A |
| R44-11 Integrationstests der Schreibpfade | `tests/test_r44_w1..w13.py` (13 Dateien, +1011 Zeilen) | **existiert**, aber die Lehre der Vorrunde ist, ob sie den Fallback fahren. Prüfung: `CODE_INTEL_NO_AST_GREP=1 pytest -k r44` im Vergleich zum Normallauf. → Lane A |
| R44-12 LSP stille Null bei unlesbarer Datei | — | **nicht im Diff**; nur der FIFO-Fall (`tools_handler.py:308`) wurde adressiert → offen. → Lane B |
| R44-13 Deckelfelder | `namespaces.py:663-673` (:671) + `tools/search_by_error.py:253-261` (:260) | **teilweise**: der Schema-Guard lehnt negative Werte jetzt für jedes `max_*` und `top_n` ab, `search_by_error` behandelt `max_findings=0` als unbegrenzt. **Nicht angefasst**: die Handler-Semantik von `0` bei `duplicates.max_files` und `graph_query.top_n` — wenn dort `>= 0` geprüft wird, bleibt `0` ein stiller Nulllauf, obwohl der Guard „0 = unbegrenzt" behauptet. → Lane C (höchste Priorität) |
| R44-14 blame-Clamp | `tools/blame.py:194-210, 265-290` | **hält**: `file_lines` wird gezählt, `line` geklemmt, `line_requested` behält den Wunschwert, `note` + `line_used` + `file_lines` kommen in den Payload. Randfälle (line=0, leere Datei, ohne Schluss-Newline) und FIFO siehe oben. → Lane B |

## Befunde aus dem Diff-Audit (Code-Lesung, im Hauptprozess zu belegen)

### R45-D1 `would_write` hat drei Semantiken — Boolean, Zieltext und `None`
`tools/ast_edit_tools/replace_body.py:270/287`, `tools/pattern.py:239/247`,
`tools/ast_edit_tools/safe_delete.py:146`.

- `code_refactor`: `would_write` ist ein **Boolean** (`True`/`False`).
- `code_replace_body`: `would_write` ist der **Zieltext** — und `None`, sobald der Body
  länger als 4 000 Zeichen ist (`_would_write if len(_would_write) <= 4000 else None`).
- `code_safe_delete`: `would_write` ist konstant `True`, `gate` trägt den Vorbehalt.

Ein Agent, der das Feld generisch auswertet (`if payload["would_write"]:`), liest bei
`replace_body` den Text als Wahrheit und bei einem großen Body `None` als „nichts würde
geschrieben" — obwohl der Apply genau diesen Body schreibt. Der Deckel sitzt im Feld,
statt in einem eigenen `preview_truncated`-Flag. Severity-Kandidat P2 (irreführendes
Feld, kein Datenverlust), zu bestätigen im Hauptprozess.

### R45-D2 Batch-Fallback-Zähler nach Restore inkonsistent
`tools/batch.py:1254-1258`. Nach einem Restore wird `files_actually_changed` auf
`max(0, files_actually_changed - _restored)` gesetzt; `changes_applied` und `files_changed`
bleiben auf dem Vorher-Wert. Bei 3 kaputten Dateien meldet der Payload danach
`files_changed 3`, `files_actually_changed 0`, `changes_applied 3`. Das ist derselbe
Zähler-gegen-Wirklichkeit-Vertrag, den R44-11 prüfen sollte. → Lane C, Feld `changes_applied`.

### R45-D3 Der Restore im Fallback-Gate schreibt nicht atomar
`tools/batch.py:1215-1226` (`Path(_fp).write_bytes(_old)` in :1219). Der reguläre Schreibpfad
nutzt `write_source` (Temp + `os.replace`, Modus- und Kodierungserhalt); der Rückweg
nicht. Ein `0444`-Ziel oder ein abgebrochener Restore hinterlässt eine halbe Datei.
Gleiches Muster in den Fehlerzweigen von `pattern.py`. → Lane A (Dateimodus nach Restore messen).

## Offene Punkte, die im Diff fehlen

- R44-05 (verschachtelte Treffer), R44-06 (stille Null auf latin-1), R44-12 (LSP stille
  Null bei unlesbarer Datei) und die 40 P3-Sammelposten sind in 0.6.119-0.6.122 **nicht**
  angefasst worden. Sie stehen weiter offen; der R44-Bericht führt sie in seiner
  „Offen"-Liste, die Umsetzungstabelle sagt für Welle 3/4 nur „zweite Hälfte widerlegt".
- Die Scout-Session `296af1a0-6e8` (R43, 34 Findings) steht laut Store weiter auf `open`,
  obwohl 0.6.115-0.6.118 sie abgearbeitet haben. Triage gehört in diese Runde, sonst
  zählt der nächste Hunt sie als Altlast.
