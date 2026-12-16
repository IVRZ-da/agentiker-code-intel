# Bughunt Runde 52 — code_intel 0.6.134 (Commit 037f18d)

Hunt-only-Runde: kein Fix, kein Commit. Basis-Baseline 5265 passed / 40 skipped / 0 failed (349 s, Dev-venv 3.13).

**Behoben in 0.6.135** (Commit fix(r52)): alle 27 Befunde — Details im CHANGELOG-Eintrag 0.6.135. Neue Regressionstests `tests/test_r52_a..d.py` (89).
Achsen: A Schreibpfade (`references/bughunt-runde52-a.md`), B Regression r49–r51 (`references/bughunt-runde52-b.md`), C Grenzargumente (`references/bughunt-runde52-c.md`).
Op-Screening `scripts/debug_all_ops.py --mode both`: 68 ok, 2 error (code_call_hierarchy format=text, dependency_graph direction=both — Testmatrix-Werte ausserhalb des Schemas), 2 semantisch auffaellig (completion `character: null`, blast_radius `depth_note: null`), kein neuer Befund.
Query-Smoke: rc 1 nur durch 3 Test-Fragmente, 1 Regex-Literal und den bekannten sprachgemischten Fallback (`symbols_extractor.py:39`).

## P1 (5) — alle im Hauptprozess nachgestellt

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R52-01 | A/B | `_string_line_mask`: `# note: """` oeffnet String-Zustand -> inserted `def` landet auf Spalte 0, `status ok`, `compile` OK | `tools/ast_edit_tools/base.py:366` |
| R52-02 | A | JS/TS-Template-Literal-Inhalt wird beim Einruecken still veraendert (Backtick-Literal, Parse-Gate gruen) | `tools/ast_edit_tools/base.py:351` |
| R52-03 | A | Mehrzeiliger Dekorator `@dec(\n "x",\n)` nicht in Symbolspanne -> `insert_before` haengt Dekorator an neuen Code, `safe_delete` laesst ihn stehen | `tools/ast_edit_tools/base.py:306` |
| R52-04 | A | BOM-Datei: Dekorator/Kommentar auf Zeile 1 wird von `_expand_symbol_span` nicht erkannt -> wandert an neuen Code | `tools/ast_edit_tools/base.py:305` |
| R52-05 | A | `replace_body` mit voreingeruecktem `new_body` verdoppelt Einrueckung -> Methode verschachtelt im Vorgaenger, Klasse verliert sie | `tools/ast_edit_tools/replace_body.py:236` |

## P2 (11)

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R52-06 | B/C | `unsupported_fmt` lehnt `export fmt=markdown\|summary` ab (Regression aus R50); kw-fmt neben args-dict ungeprueft | `_legacy_facade.py:111` |
| R52-07 | C | Doppelter `cap_output` (Fassade + Namespace) ueberschreibt `truncated`: 900 -> 50 Symbole, aber "dropped 19 of 69"; `size 903` vs 50 functions | `namespaces.py:1038` |
| R52-08 | B | `iter_source_files` sammelt `skipped` vor Generated-/Exclude-/Endungsfilter -> falsches `partial`/„NICHT vollstaendig" fuer FIFO in `node_modules`/`.git`, `pipe.txt`, Broken Symlinks | `_paths.py:102` |
| R52-09 | B/main | Endungsloser FIFO fehlt weiter in `duplicates`/`search_by_error`/`unused` (nur `export` auf `"*"`+Suffixfilter umgestellt); Test nutzt `weird.py` | `tools/duplicates_extractor.py:186` |
| R52-10 | B | `_module_only_reference` f-String-Regex scheitert an Format-Spec, Prefixen (`rf`/`F`), escaped/nested Quotes, Mehrzeilern | `lsp/tools_handler.py:744` |
| R52-11 | B | Batch-Snapshot-Zweig `files_changed = len(_broken) - restored` zaehlt nur kaputte Dateien (1 statt 2); Meldung verwechselt retained/pre_existing/restore_error | `tools/batch.py:1082` |
| R52-12 | C | Verzeichnis-Scans verschlucken unlesbare regulaere Dateien still (`status ok`, keine `file_errors`/`files_skipped`) — export, symbols, duplicates, search_by_error, unused | `tools/symbols.py:285` |
| R52-13 | C | `unused_finder kinds="banana"` (String statt Array) umgeht Array-/Enum-Validierung -> stille Null (`files_scanned 0`) | `namespaces.py:692` |
| R52-14 | C | `search_by_error max_files` kappt Dateiliste still ohne `truncated`/`partial` (1 von 3 Dateien gescannt, `status ok`) | `tools/search_by_error.py:180` |
| R52-15 | B | `_strip_columns` entfernt bei Teil-Schnitt den ganzen Tab (Spalte 4 geschnitten -> 4 statt 8 Restspalten) | `tools/ast_edit_tools/base.py:390` |
| R52-16 | A/B | `_indent_block` nutzt `expandtabs(4)` waehrend `_visual_width`/`_strip_columns` Tab=8 rechnen | `tools/ast_edit_tools/base.py:443` |

## P3 (11)

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R52-17 | A | `CODE_INTEL_NO_AST_GREP` im Verzeichnis-`refactor`: `status partial` mit errors statt `error` wie Einzeldatei/migration | `tools/refactor_extractor.py:238` |
| R52-18 | A | `batch_refactor` Einzeldatei-Dry-Run previewt gesamtes Elternverzeichnis (`_fallback_apply(directory…)` statt `scan_root`) | `tools/batch.py:1404` |
| R52-19 | B | `unused_finder` meldet `skipped` nur im imports-Zweig; `kinds=["functions"]` bleibt bei FIFO `ok` | `tools/unused.py:675` |
| R52-20 | B | `new_is_template` markiert literales `$` in Kommentar/String-Rewrite als Template | `tools/batch.py:1166` |
| R52-21 | B | `cap_output` Stufe 3 ersetzt grosse Skalar-Dicts im Legacy-Pfad durch Stub ohne `status` | `_limits.py:294` |
| R52-22 | C | Namespace-Pfad ignoriert ungueltiges `format=` still (JSON-Fallback, `ignored_fields`), Legacy wirft Fehler | `namespaces.py:736` |
| R52-23 | C | `duplicates`/`search_by_error timeout=0/-1` -> `status ok` + `timed_out`; negative Timeouts ungeprueft | `tools/duplicates_extractor.py:479` |
| R52-24 | C | Zaehler nach Kappung nicht abgeglichen: `match_count 600` vs 20 changes, `files_changed 30` vs 5 results, `size`/`total_duplicate_groups` | `namespaces.py:378` |
| R52-25 | C | `skipped`-Dict etikettiert FIFOs als `unreadable` (export/unused/duplicates/search_by_error) | `tools/export.py:196` |
| R52-26 | C | `migration rules=123` falscher Typ -> irrefuehrende Meldung „Either rules or rules_file is required" | `tools/migration.py:593` |
| R52-27 | C | `search_by_error language=<unbekannt>` -> `status ok`, `files_scanned 0` (stille Null) | `tools/search_by_error.py:194` |

## Zahlen

- 27 unique Befunde (30 Roh-Eintraege aus den Achsen, 3 Dubletten zusammengefuehrt: string_mask A/B, export-fmt B/C, expandtabs A/B)
- 5 P1 (alle Hauptprozess-bestaetigt), 11 P2 (5 Hauptprozess-bestaetigt), 11 P3
- Baseline 5265 passed / 40 skipped, 1:1 zu Runde 50 (5260 + 5 aus r51)
- Op-Screening 70 Calls: 68 ok, 2 Schema-fremde Werte
- Session: `4ff268d6-fd7`

## Lehre

Die P1s sitzen fast alle in der neuen Einrueckungslogik aus R50 (`_indent_block`/`_string_line_mask`) — der Fix hat den Python-Triplequote-Fall geheilt, aber der Handscanner ist kein Tokenizer: Kommentare, Escapes und Fremdsprachen-Literale sind offen. Zwei Fixe der letzten Welle (R49-13 skipped, R49-C-14 unsupported_fmt) haben ausserdem Geschwister/Rueckfallpfade offen gelassen, die genau im Diff-first-Verdacht lagen.
