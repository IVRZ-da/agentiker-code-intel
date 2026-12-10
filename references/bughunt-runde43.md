# Bughunt Runde 43 — code_intel 0.6.114

Runde nach dem Abschluss von R42 (0.6.114, `adecfd7`). Diese Runde **misst und belegt**, sie
fixt nicht. Methode: Baseline → Op-Screening (`debug_all_ops --mode both`) → Query-Smoke →
Diff-first-Audit der R42-Wellen 1–5 (`bughunt-runde43-audit.md`) → drei Probenachsen
(`laneA.md`, `laneB.md`, `laneC.md`) → Nachmessen jedes P1/P2 im Hauptprozess
(`../scratch/r43-code-intel/verifiziert.md`).

Scratch mit allen Rohlogs: `/home/jo/.hermes/cache/scratch/r43-code-intel/`.

## Bilanz

| | |
|---|---|
| Bestätigt | 2 × P1, 21 × P2, 19 × P3 (Lane C eingerechnet: 337 Grenzfälle) |
| Widerlegt | 4 Verdachte aus dem Code-Lesen (siehe Audit §5 und `verifiziert.md`) |
| Baseline Dev-venv (3.13) | 4999 passed, 41 skipped, exit 0, Coverage 91 % |
| Baseline Gate-Env (3.14) | 4989 passed, 41 skipped, exit 0 — **11 Tests fehlen** |
| Aus dem Gate ausgeschlossen | 105 (`addopts -m 'not integration'`), davon **24 rot** |
| Op-Screening | 65 ok / 5 error (alle 5 legitim) / 1 semantisch (P3) |

## P1

### R43-P1-1 — Platzhalter-Guard lässt kaputten Refactor durch (`tools/pattern.py:62`)
Pattern `def $NAME($$$ARGS): $$$BODY`, Rewrite `def $NAME(x): $BODY` →
`status ok, applied true, match_count 2`, Datei enthält danach wörtlich
`def alpha(x): $BODY` und kompiliert nicht.
Ursache: `_rewrite_placeholder_problem` prüft nur **Namen**, nicht die Form. `$$$BODY` (multi)
und `$BODY` (single) gelten als derselbe Platzhalter; der Interpolator von `ast_grep_py` setzt
nur die deklarierte Form ein. Der Guard existiert genau für „Rewrite benutzt Platzhalter, den
das Pattern nicht liefert" — hier liefert das Pattern einen *anderen* Platzhalter.
Fix: pro Platzhalter die Multi-Form mitführen (`{(name, multi)}`) und Rewrite-Referenzen
gegen `(name, multi)` prüfen; zusätzlich den `compile`/`_syntax_error`-Nachlauf aus
`replace_body` auch hier fahren.

### R43-P1-2 — `code_explain` blockiert unbegrenzt auf FIFO/Device
`code_search op=explain path=<FIFO> line=1`: keine Antwort, `timeout 20` → **RC 124**.
`tools/explain_extractor.py:42` öffnet die Datei mit `target.open("rb")` ohne `file_problem()`-Guard;
`open()` auf einer FIFO blockiert, bis ein Writer kommt. R32-C1 sicherte nur die AST-/LSP-Pfade ab —
`symbols`, `overview`, `search`, `capsule`, `definition`, `diagnostics`, `git_blame` melden dagegen
sauber „is not a regular file (FIFO, socket or device)". Ein hängender Aufruf blockiert den
Agenten-Loop, nicht nur die Antwort.
Fix: `file_problem(path)` vor dem Öffnen.

### R43-P2-11 (Lane A, Sev P1 → **P2** kalibriert) — kein Syntax-Gate in den ast-grep-Schreibpfaden
`code_refactor` (`tools/pattern.py:177`), `code_migration` (`tools/migration.py:399/415`) und
`code_batch_refactor` (`tools/batch.py:220-241`) schreiben das Rewrite-Ergebnis ohne
Parse-/Compile-Prüfung. Gemessen: `rewrite="return $A +"` → drei Dateien mit `return x + 1 +`,
`compile()` SyntaxError, Antwort `status ok / applied true / errors 0`.
`code_replace_body` hat dieses Gate seit R42 (`_syntax_error` mit `compile()`), die drei
anderen nicht — der Unterschied ist reine Inkonsistenz, kein Design.
Fix: gemeinsame Nachlauf-Prüfung (`compile` für Python, tree-sitter sonst) vor dem Schreiben,
`status partial` + `skipped_files` bei Fehlschlag. Damit wird aus dem P1-Fall ein
abgelehnter Edit statt einer kaputten Datei.

## P2

| ID | Datei:Zeile | Befund | Messung |
|---|---|---|---|
| R43-P2-1 | `namespaces.py:758/762/808/839` | batch-Envelope meldet `ok`, obwohl ein Eintrag ein Fehler ist: Fehler-Einträge haben kein `status`, die Statusbildung filtert sie weg | `ops=[{"op":"batch"}]` → `status ok`; `1 ok + 1 Fehler-Eintrag` → `ok`, Warnung zählt „1 of 1" bei 2 Einträgen |
| R43-P2-2 | `tests/test_property_based.py:26` | Gate-Env (facts.json) hat kein `hypothesis` → 11 Property-Tests werden nie gesammelt | `--collect-only`: 5040 (3.13) vs. 5029 (Gate) |
| R43-P2-3 | `pyproject.toml:59` | `addopts -m 'not integration'` schließt 105 Tests aus; davon sind **24 rot** | `pytest -m integration`: 24 failed, 81 passed, 1 skipped |
| R43-P2-4 | `tools/ast_edit_tools/replace_body.py:242-263` | `include_decorators` ist wirkungslos (Dekorator bleibt immer stehen, `True` == `False` byte-identisch) | `@property`-Methode, beide Läufe identisch, `status ok` |
| R43-P2-5 | `tools/ast_edit_tools/base.py:288-308` | `insert_before` auf das **erste** Symbol einer UTF-8-BOM-Datei: Dry-Run `ok`, Apply `SyntaxError U+FEFF`, Datei unverändert | Symbol `alpha` (Z. 1): dry ok / apply error; Symbol `beta`: beides ok |
| R43-P2-6 | `lsp/tools_handler.py:690-705` → `base.py:230` | `rename` bricht mit falscher `missing_files`-Behauptung ab (Substring-Suche, keine AST/Wortgrenzen) | `from alpha import Service` zählt als Referenz auf Symbol `alpha` → `status partial`, nichts geschrieben |
| R43-P2-7 | `tools/migration.py` (Regelfehler-Pfad) | `rule_error_count` doppelt gezählt | 3 Dateien / 3 Fehler → `rule_error_count 6`, `errors 0`, `status partial` |
| R43-P2-8 | `tools/unused.py` (functions-Walker) | `.mjs/.cjs` fehlen im Walker des functions-Zweigs, der imports-Zweig kennt sie | `files_scanned 1` vs. `2` im selben Verzeichnis |
| R43-P2-9 | `tools/unused.py` (Timeout) | Zeitbudget-Abbruch ist unsichtbar: `status ok`, `timed_out null`, `total_unused 306`, `partial null` | `timeout=1` auf 750 Funktionen, Log warnt, Antwort nicht |
| R43-P2-10 | `tools/batch.py` / Guard | `code_batch_refactor` mit Regex: `status ok, total_matches 0` — stiller Null-Lauf, während `code_refactor` denselben Fall laut abweist | Datei unverändert, keine Warnung |
| R43-P2-12 | `tools/impact.py:360` | `blast_radius` mit `line` hinter Dateiende antwortet über ein **anderes** Symbol: `line=100000` (Datei hat 13 Zeilen) → `symbol: "gamma"`, `impact: LOW`, `status ok`; `line=-1` → `symbol: "sample.py"`. `hover` auf dieselbe Zeile liefert korrekt „outside (1..13)". Ein Zeilenfehler gibt damit einen Lösch-Refactor frei | selbst nachgemessen |
| R43-P2-13 | `namespaces.py:391` | `symbol_count` passt nach dem Deckel nicht zur Liste: 300 gemeldet, 50 geliefert (kein `count_before_truncation`) | 300-def-Datei, `document_symbols`/`symbols`/batch |
| R43-P2-14 | `tools/search_extractor.py:557` | `files_scanned` im Verzeichnismodus zählt nur Dateien **mit Treffern** (6 Dateien → 1; 0 Treffer → 0), im selben Payload widersprüchlich zum Identifier-Fallback | `preset=imports` / `try_catch` |
| R43-P2-15 | `tools/git.py:334` | `git_log_symbol` klemmt `line` hinter Dateiende still auf die letzte Zeile (`symbol_line 11`, `status ok`) statt zu meckern | `line=100000` bei 12 Zeilen |
| R43-P2-16 | `lsp/extra/completion.py:452` | `folding_range` auf leerer Datei → `status error` mit falscher Ursache („requires an active LSP server"), obwohl pylsp aktiv ist und 0 Ranges legitim sind | leere vs. gefüllte Datei |
| R43-P2-17 | `tools/pattern.py:87-91` | Rewrite kann **kein Dollar-Literal** erzeugen: `"$HOME/" + $A` wird abgewiesen („Platzhalter bliebe wörtlich stehen"), `${A}` geht als Platzhalter durch, `$1` ebenso verboten; kein Escaping-Vertrag (`\$A` zerstört der Interpolator). Refactors in JS/PHP/Shell mit `$`-Literalen sind nicht ausdrückbar | Absage, kein Schaden — aber ganze Fallklasse blockiert |
| R43-P2-18 | `tools/migration.py:394-402` | Rewrite-/Commit-Fehler zählen nirgends: `rewrite="return $MISSING"` → `status ok`, `total_matches 0`, `rule_error_count 0`, `file_errors 0`, Datei unverändert | stiller Null-Lauf (gleiche Klasse wie P2-10) |
| R43-P2-19 | `tools/migration.py:145-154` | gemischtes Repo ohne `language`-Feld: 2 `.py` + 1 `.js`, Regel ohne Sprache → nur die Mehrheitssprache migriert, `c.js` still ausgelassen, `status ok`, `skipped_files []` | 2 von 3 Dateien |
| R43-P2-20 | `tools/impact.py:112` | Text-Fallback zählt nur unter `target.parent` (ein `tests/`-Aufrufer fehlt) und die Warnung behauptet, die eigene Deklarationszeile zähle mit | Lane-Messung (nicht eigenständig nachgemessen) |

## P3

| ID | Datei:Zeile | Befund |
|---|---|---|
| R43-P3-1 | `_limits.py:141` | Listenlabel ohne Namen (`truncated.paths` enthält `grouped_by_file{}`) |
| R43-P3-2 | `lsp/extra/completion.py` | leeres Ergebnis als `status error` („No completions at position"); 20 von 45 Treffern ohne `truncated`-Feld |
| R43-P3-3 | `tools/batch.py:961-975` | `dry_run` zeigt als Ersatztext `""`, Apply das Template (`new_is_template`) |
| R43-P3-4 | `tools/ast_edit_tools/insert.py:89-103` | `insert_before/after` Dry-Run zeigt unindentierten Text (`code` statt `_indent_block`), Apply schreibt anders |
| R43-P3-5 | `tools/ast_edit_tools/insert.py:213-217` | `insert_after` ohne Leerzeile vor dem Block, dafür zwei Schlussumbrüche am Dateiende |
| R43-P3-6 | `lsp/bridge/server.py:285/403` | Rename-Preview nennt Scheinzeilen bei Nicht-UTF-8 (Ersatzzeichen) und zählt anders als `total_edits` |
| R43-P3-7 | `tools/ast_edit_tools/move.py:172-190` | `code_move`-Diff dekodiert Nicht-UTF-8 als UTF-8 (`Gr��e`) |

Zusatz aus dem Screening: `code_create` existiert in 0.6.114 nicht (nur als LSP-Resource-Operation) —
Doku/Vertrag prüfen (P3).

## Fixwellen (Vorschlag für R44)

1. **Welle 1 — Schreibpfade + Hänger (P1):** Platzhalter-Guard mit Multi-Form; gemeinsames
   Syntax-Gate für `refactor`, `migration`, `batch_refactor`; `include_decorators` reparieren;
   BOM-Insertion; `rename`-Referenzprüfung auf AST/Wortgrenzen; `explain` mit `file_problem()`.
   Tests: je Fall ein `py_compile`-Nachlauf, ein FIFO-Fall mit `timeout`.
2. **Welle 2 — Ehrliche Zahlen (P2):** `rule_error_count`, `unused`-Timeout, `.mjs`-Walker,
   batch-Envelope-Status (`status` auch auf Fehler-Einträgen), Regex-Pfad in `batch_refactor`
   (Fehler statt Null-Lauf), `line`-Bounds zentral (`blast_radius`, `git_log_symbol`,
   `capsule`/`tests_for_symbol`/`action`), `symbol_count`/`files_scanned` gegen die Liste,
   leeres LSP-Ergebnis → `ok` + `total: 0` (`completion`, `folding_range`).
3. **Welle 3 — Gate-Hygiene (P2):** `hypothesis` in die Gate-Env + Sammelminimum im Hook;
   die 105 Integrationstests wieder lauffähig machen und in den Hook aufnehmen (oder die 24 roten
   einzeln abarbeiten und den Rest begründet stilllegen — stilllegen nur mit Eintrag in
   `references/`).
4. **Welle 4 — Kosmetik (P3):** die sieben P3 oben.

## Umsetzungsstand Welle 1 (0.6.115, Commit `ecaddd3`)

| Befund | Umsetzung | Test |
|---|---|---|
| R43-P1-1 Platzhalter-Guard | `declared_single` in `_rewrite_placeholder_problem`, eigene Meldung für multi→single | `test_r43_placeholder_*` |
| R43-P1-2 explain/FIFO | `file_problem()`-Guard vor `open()` | `test_r43_fifo_*` |
| R43-P2-11 Syntax-Gate | neues `_write_gate.syntax_problem`; eingebaut in `replace_body` (Shim), `code_refactor`, `code_migration`, `code_batch_refactor` (mit Snapshot-Rollback) | `test_r43_gate_*`, `test_r43_*_gate` |
| R43-P2-4 `include_decorators` | Zweig über `decorated_definition.parent`; ersetzt nur, wenn `new_body` selbst mit `@` beginnt | `test_r43_decorators_*` |
| R43-P2-5 BOM-`insert_before` | `_expand_symbol_span` startet hinter dem BOM | `test_r43_bom_*` |
| R43-P2-6 rename-Gegenprobe | `_module_only_reference` filtert Modulnamen im Import | `test_r43_rename_*` |
| R43-P2-7/18 rule_error_count | Doppelzählung raus, Rewrite-/Commit-Fehler zählen + `partial` | `test_code_migration.py::test_rewrite_failure` |

Nicht in dieser Welle (Welle 1): `hypothesis` in die Gate-Env, die 24 roten
Integrationstests, alle P3.

### Welle 2 (0.6.116)

| Befund | Umsetzung | Test |
|---|---|---|
| R43-P2-12/15/C14 line-Bounds | `_guards._line_range_problem` prüft jede `line` gegen die Dateilänge (optional auch `< 1`, Ausnahme `git_blame` 0) | `test_r43_line_*` |
| R43-P2-9/C13 unused-Timeout | functions-Zweig misst die Laufzeit und meldet `partial`/`timed_out`/`timed_out_branches`; `timeout < 0` ist ein Fehler | `test_r43_unused_*` |
| R43-P2-8 `.mjs`-Walker | `.mjs/.cjs/.mts/.cts/.pyi` im functions-Walker | `test_r43_unused_mjs_*` |
| R43-P2-1 batch-Envelope | Fehler-Einträge tragen `status: error` und zählen (auch der Deckel-Eintrag) | `test_r43_batch_envelope_*` |
| R43-P2-10/B3 Regex in batch_refactor | `$1` erzwingt den Text-Fallback statt 0 Treffer bei `ok` | `test_r43_batch_regex_*` |
| R43-P2-13 `symbol_count` | wird auf die gelieferte Liste gezogen, alter Wert nach `symbol_count_before_truncation` | `test_r43_counts_symbol_*` |
| R43-P2-14 `files_scanned` | zählt Dateien ohne Treffer mit; unlesbare nicht | `test_r43_counts_search_*` |
| R43-P3-2/C6 leeres LSP-Ergebnis | `ok` + `total: 0` bei `completion`/`folding_range` | `test_r43_lsp_empty_*` |

Offen bleiben Welle 3 (Gate-Hygiene: `hypothesis`, 24 Integrationstests) und
Welle 4 (P3-Sammelposten).

### Welle 3 (0.6.117)

| Befund | Umsetzung | Test |
|---|---|---|
| `f94ba215` Gate-Env ohne hypothesis | Paket in die Laufzeit-Env (6.170.40), pytest-Plugins in der facts.json-Env; beide Envs sammeln 5077 | `--collect-only` beide Envs |
| (neu) Sammelminimum | `scripts/collect_floor.py` + `.collect_minimum`, Hook-Check 16 | `test_r43_collect_floor_*` |
| `107bd707` 24 rote Integrationstests | Patch-Ziele auf `lsp/extra/*`, `symbol_tests` in conftests `_KEEP`, veraltete Verträge angepasst — 105/105 grün | `test_r43_lsp_tests_patch_real_modules` |

Offen bleibt Welle 4 (P3-Sammelposten) und die Reste aus Welle 1/2, die
ausdrücklich nicht angefasst wurden (`ca297268` Sprachmehrheit,
`550b68a3` impact-Text-Fallback, `095939da` cap_output-Label).

### Welle 4 (0.6.118)

| Befund | Umsetzung | Test |
|---|---|---|
| `f843f807` Dry-Run zeigt Loeschung | Template in beiden Zweigen + `new_is_template` | `test_r43_w4_dryrun_batch_shows_template_not_deletion` |
| `778ca5a6` insert-Dry-Run unindentiert, ohne Syntaxpruefung | `insertion` = geschriebener Text, Gate vor dem Dry-Run | `test_r43_w4_dryrun_insert_before_*` |
| `f06dd036` zwei Schlussumbrueche | `_body` gerstriped, R41-Vertrag bleibt | `test_r43_w4_dryrun_insert_after_*` |
| `fc734c59` Scheinzeilen im Rename-Preview | `_decode_like_file`, `lsp_edits`/`occurrences`, `total_occurrences` | `test_r43_w4_encoding_rename_preview_*` |
| `e34e0d49` move-Diff als UTF-8 | `_dec` mit erkannter Kodierung | `test_r43_w4_encoding_move_diff_keeps_latin1` |
| `c5edd815` Dollar-Literale nicht ausdrueckbar | `\$`-Escape, Batch erzwingt Text-Fallback | `test_r43_w4_escape_*` |
| `ca297268` Migration nur Mehrheitssprache | Globs aller Sprachen im Baum, Sprache je Datei | `test_r43_w4_scope_migration_covers_all_languages` |
| `550b68a3` impact-Fallback zu eng | Projektwurzel + ehrliche Warnung + `depth_note` | `test_r43_w4_scope_impact_fallback_scans_project_root` |
| `095939da` Label `{}` bei Root-Map | `<root>{}` | `test_r43_w4_surface_cap_output_labels_root_map` |
| `f4c2cc73` `code_create` fehlt | kein Tool, keine Doku behauptet es — Datei-Anlage laeuft ueber `write_file`; Befund als Vertrags-Korrektur geschlossen | — |
| `581da1bf` Regex-Refactor via `code_refactor` | Doku: Regex-Rewrites gehen ueber `code_batch_refactor`; Fehlermeldung nennt den Weg | `test_r43_w4_escape_unescaped_still_rejected_with_hint` |
| `f7ccdfcc` C7-C15 | C7/C8/C9/C12/C15 gefixt, C10/C11/C13/C14 bereits durch Welle 2 abgedeckt | `test_r43_w4_surface_*`, `test_r43_w4_edges_*` |

### Abschluss Runde 43

| Welle | Version | Commit | Findings |
|---|---|---|---|
| 1 | 0.6.115 | `ecaddd3` | 2 P1, 12 P2 |
| 2 | 0.6.116 | `1b07fd3` | 9 P2 |
| 3 | 0.6.117 | `01c9bd2` | 2 P2 (Gate) |
| 4 | 0.6.118 | siehe `git log` | 3 P2, 9 P3 |

Alle 34 Findings der Session `296af1a0-6e8` sind damit bearbeitet.

## Offen aus dieser Runde

- None offen in der Erhebung. Die 9 Lane-C-P3 (C7–C15) stehen als Sammelposten im Bericht und als
  eigenes Finding (`f7ccdfcc`) im Scout-Store; Details in `../scratch/r43-code-intel/laneC.md`.
- Der Befund „Scout-Session 848d7d6f-9fc leere Hülle" aus R42 ist **nicht** mehr relevant:
  R43 hat eine eigene Session (`296af1a0-6e8`, 30 Findings); die alten Hüllen stören nur `op=list`.
