# Bughunt Runde 50 — die 12 offenen P3 aus Runde 49

Basis `0.6.132` (Commit `5b1377a`), Release `0.6.133`.

## Behoben (11 von 12)

| R49-ID | R45 | Fix | Test |
|---|---|---|---|
| R49-07 | B-11 | String-Inhalt bleibt bei seiner Spalte (`_string_line_mask`) | `test_r50_welle_a` |
| R49-08 | B-12 | Tabs zählen als 8 Spalten, Rest-Tabs → Ziel-Einrückung | `test_r50_welle_a` |
| R49-04 | A-10 | `CODE_INTEL_NO_AST_GREP` wird von `refactor`/`migration` respektiert (klarer Abbruch statt stillem Ignorieren) | `test_r50_welle_a` |
| R49-05 | A-11 | `migration` ohne ast-grep-py → `status: error` statt `partial` | `test_depth_migration` (Alt-Test umgestellt) |
| R49-17 | C-14 | `unsupported_fmt` in der Fassade | `test_r50_welle_a` |
| R49-15 | C-12 | `cap_output` auch im Legacy-Pfad | `test_r50_welle_b` |
| R49-10 | B-14 | f-String-Ausdrücke sind Referenzen | `test_r50_welle_b` |
| R49-11 | B-15 | `new_is_template` nur bei `$`-Rewrite | `test_r50_welle_b` |
| R49-18 | C-15 | Snapshot-Zweig meldet `files_changed` | Code-Review (kein Test: Zweig braucht vollen Mixed-Apply) |
| R49-12 | B-17 | `_with_lsp_note` 30 s statt 10 s | Alt-Test `test_old_failure_is_not_attached` auf 45 s |
| R49-13 | B-18 | `iter_source_files(skipped=…)`; `unused`, `duplicates`, `search_by_error` melden `files_skipped` + `partial` | `test_r50_skipped` |
| R49-06 | A-12 | Testlücke: `_ast_grep_apply` wird jetzt gefahren (Apply + Dry-Run) | `test_r50_astgrep_cli` |

## Nachtrag 0.6.134

**`export` (Teil von R49-13) ist jetzt ebenfalls behoben** (neu: R50-01). Der
Scan lief je Endung (`for ext in _EXT_TO_LANG: rglob(f"*{ext}")`) — ein FIFO
hat keine Endung und war nie Kandidat. Jetzt eine Traversierung über `*` mit
Endungsfilter; `files_skipped`/`skipped` und `status: partial` gehen in die
JSON-Antwort, den Fehlertext und den Summary-Kontext.
Test: `tests/test_r51_export_skipped.py` (3).

Damit ist R49-13 vollständig: alle vier genannten Sammel-Ops melden
übersprungene nicht-reguläre Dateien.

## Zahlen

- Suite: 5260 passed / 40 skipped / 0 failed
- Neue Tests: 13 (Welle A) + 6 (Welle B) + 5 (skipped) + 2 (CLI) = 26
- Drei Alt-Tests hielten das alte Verhalten fest und wurden umgestellt:
  `test_code_migration::test_import_error` (partial → error),
  `test_r10_p3_lsp_journal::test_old_failure_is_not_attached` (30 → 45 s),
  `test_bughunt_r7_welle2`/`test_empty_success` (5er- → 6er-Tupel).

## Lehre

Zwei der zwölf waren keine Produktfehler, sondern Vertragsdetails, die eine
spätere Welle verschoben hatte (B-13 nicht reproduzierbar, C-15 nur ein
fehlender Zähler). Die drei Tupel-Entpackungen in Alt-Tests sind der Preis
dafür, eine Rückgabe um ein Feld zu erweitern — beim nächsten Umbau lieber
ein benanntes Ergebnisobjekt.
