# Bughunt Runde 53 — code_intel 0.6.135 (Commit 45daec8)

Hunt-only-Runde: kein Fix, kein Commit. Baseline 5354 passed / 40 skipped / 0 failed (382,82 s, Dev-venv 3.13).

Achsen: A Schreibpfade (`references/bughunt-runde53-a.md`), B Regression der R52-Fixwelle (`references/bughunt-runde53-b.md`), C Grenzargumente (`references/bughunt-runde53-c.md`).
Op-Screening `scripts/debug_all_ops.py --mode both`: 68 ok, 2 error (code_call_hierarchy format=text, dependency_graph direction=both — Testmatrix ausserhalb des Schemas), 2 semantisch auffaellig (completion `character: null`, blast_radius `depth_note: null`), identisch zu R52.
Query-Smoke: 5 rot — 3 Test-Fragmente, 1 Regex-Literal, 1 bekannter sprachgemischter Fallback (`symbols_extractor.py:39`), kein neuer Befund.
Scout-Session: `e646b886-28e` — 33 Findings erfasst (8 P1 / 14 P2 / 11 P3), alle open.

Fix-Bilanz der R52-Welle (Achse B): **14 / 27 Fixe halten, 13 / 27 halten nicht** (Tabelle in `bughunt-runde53-b.md` Abschnitt 1).
Wieder offen: R52-02 (JS-Template, R53-03), R52-03 (Dekorator, R53-01), R52-06 (fmt, R53-12), R52-07 (annotate, R53-14), R52-09/12/25 (symbols-Zwilling, R53-11), R52-10 (f-String, R53-04), R52-13 (kinds, R53-06), R52-21 (Stub, R53-15), R52-23 (timeout=0, R53-13), R52-24 (Zaehler, R53-16), R52-27 (JS-Default, R53-05).

## P1 (8) — alle im Hauptprozess nachgestellt

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R53-01 | A/B | Dekorator-Spanne zaehlt Klammern in Strings/Kommentaren -> Dekorator wandert still an neuen Code | `tools/ast_edit_tools/base.py:282` |
| R53-02 | A | code_migration schreibt unaufgeloeste Platzhalter (`$1`, `${X}`) woertlich, status ok | `tools/migration.py:35` |
| R53-03 | B | JS/TS-Template mit Backtick in `${}` aendert Literal-Inhalt still | `tools/ast_edit_tools/base.py:494` |
| R53-04 | B | f-String-Scanner verliert Referenzen bei `:` in `()`/`[]` (Walrus/Slice/Lambda) | `lsp/tools_handler.py:781` |
| R53-05 | B | search_by_error liefert fuer JS/JSX-Verzeichnisse status ok, files_scanned 0, total 0 | `tools/search_by_error.py:194` |
| R53-06 | C/A | Legacy-Fassade umgeht Typ-/Enum-Validierung (kind=banana -> ok 0 Symbole, TypeError, kinds=[]) | `_legacy_facade.py:225` |
| R53-07 | C | search-Query mit fuehrendem `[`/`{` liefert status ok mit rohem Query-Text | `tools/search_extractor.py:132` |
| R53-08 | C | todo_finder include_patterns unvalidiert — kaputte Regex meldet "keine TODOs", leeres Muster matcht alles | `tools/git.py:85` |

## P2 (14)

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R53-09 | A | Mehrzeiliges Rewrite mischt Zeilenenden in CRLF-Dateien (migration, batch_refactor-CLI) | `tools/migration.py:444`, `tools/batch.py:221` |
| R53-10 | A | code_migration lehnt escaped Dollar (`\$HOME`) als unbekannte Metavariable ab | `tools/migration.py:51` |
| R53-11 | B/C | R52-Fixes landeten im toten Zwilling tools/symbols.py — live symbols_extractor meldet skipped/unlesbar nicht, pattern-Meldung falsch, total_symbols 0 | `tools/symbols_extractor.py:180,631` |
| R53-12 | B/C | fmt/format: Legacy liefert bei MARKDOWN still JSON, Namespace akzeptiert markdown/summary ohne Wirkung | `_legacy_facade.py:111`, `namespaces.py:39` |
| R53-13 | B/C | timeout=0 bricht duplicates und search_by_error sofort ab trotz "0 disables the time budget" | `tools/duplicates_extractor.py:214`, `tools/search_by_error.py:226` |
| R53-14 | B | _annotate verrechnet Handler-truncated: dropped 110 of 101 | `_limits.py:222` |
| R53-15 | B | cap_output Stufe 3 verliert partial/timed_out, _cut zerschneidet grosses error zu ungueltigem JSON | `_limits.py:65,330` |
| R53-16 | B/C | _reconcile_count gleicht total/returned/blamed_lines/total_returned nicht ab | `namespaces.py:378` |
| R53-17 | C | overview ok_count/failed_count und truncated.of widersprechen den gelieferten files | `tools/overview.py:320` |
| R53-18 | B/C | Legacy-Fassade kappt ohne _reconcile_count/_ensure_status — veraltete Zaehler, status ok | `_legacy_facade.py:251` |
| R53-19 | C | path_problem lehnt Symlink auf Verzeichnis fuer alle Ops ab (auch Directory-Scans) | `_legacy_facade.py:77` |
| R53-20 | C | references max_results im AST/Text-Fallback ignoriert | `lsp/tools_core.py:470` |
| R53-21 | C | todo_finder stiller Pre-Cap findings[:200]/grouped[:10], total/truncated.of passen nicht | `tools/git.py:200` |
| R53-22 | C | batch_refactor stiller Pre-Cap changes[:200], total_matches/truncated.of passen nicht | `tools/batch.py:1422` |

## P3 (11)

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R53-23 | B/C | duplicates max_files: kein warning/partial, max_files_reached auch bei unlesbarer Datei | `tools/duplicates_extractor.py:437` |
| R53-24 | B | search_by_error verliert skipped/file_errors bei FIFO-only-Verzeichnis | `tools/search_by_error.py:211` |
| R53-25 | B | export fmt=markdown umgeht max_items=50 (80 Symbole, kein truncated) | `tools/export.py:166` |
| R53-26 | A | replace_body include_decorators Vertrag widerspricht Verhalten/Schematext | `tools/ast_edit_tools/replace_body.py:273` |
| R53-27 | A | migration: Symlink ausserhalb Root in results.errors, aber top-level errors=0 status ok | `tools/migration.py:373` |
| R53-28 | A | move entfernt Trailing-Leerzeilen der Zieldatei still | `tools/ast_edit_tools/move.py:104` |
| R53-29 | C | depth<0 unvalidiert und widerspruechlich interpretiert (depth_note behauptet depth 0) | `namespaces.py:746` |
| R53-30 | C | duplicates min_lines<0 und similarity_threshold ausserhalb [0,1] ungeprueft | `namespaces.py:746` |
| R53-31 | C | todo_finder ignoriert path-Bereich (ganzer git-root), missing path meldet "Not inside a git repository" | `tools/git.py:136` |
| R53-32 | C | Legacy normalise_payload: Fehler-Payloads mit error bleiben ohne status | `_legacy_facade.py:198` |
| R53-33 | C | character/start_line/end_line: fehlende/inkonsistente Bereichsvalidierung | `lsp/tools_core.py:103` |

## Zahlen

- Roh: 8 (A) + 15 (B) + 23 (C) = 46 Eintraege
- 33 unique Befunde nach Zusammenfuehrung (A01+B02; A03+A04; B05+C19; B06+C01+C14+C21; B07+C18; B08+C04; B10+C07+C08+C10; B11+C13; B12+C15)
- 8 P1 (alle Hauptprozess-bestaetigt), 14 P2 (6 Hauptprozess-bestaetigt, 8 Lane-Belege), 11 P3
- Verifikation: `/home/jo/.hermes/cache/scratch/r53-code_intel/verify.md`
- Repo unveraendert (nur diese Referenzdateien ergaenzt)

## Lehre

1. Der R52-Fix in `tools/symbols.py` traf den toten Zwilling — registriert ist `symbols_extractor.py`. Bevor ein Fix in einem Sammel-Tool landet: pruefen, welche Funktion `__init__.py`/`code_tools.py` tatsaechlich bindet (R53-11, R52-09/12/25/19-Reste).
2. Der Legacy-Pfad (`_legacy_facade.py`, `CODE_INTEL_NAMESPACES=0`) umgeht die gesamte Validierung und den Zaehlerabgleich des Namespace-Dispatchers. Fixes, die in `namespaces._validate_params`/`_reconcile_count` landen, erreichen ihn nicht (R53-06/12/18/32).
3. Handscanner statt Tokenizer bleiben die P1-Quelle: Klammerbilanz (`_bracket_counts`), JS-Template-`${}`-Nesting, f-String-`:` in `()`/`[]`. Sprachentreue kann nicht per Zeichenzaehlung entstehen.
4. Leerwerte und Defaults sind ein eigener Fehlerkanal: `kinds=[]`, `timeout=0`, `include_patterns=[]`/`""`/kaputte Regex, `kind=banana` — alle "ok" mit 0 Ergebnissen.
