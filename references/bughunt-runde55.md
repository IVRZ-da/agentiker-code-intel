# Bughunt Runde 55 — code_intel 0.6.164 (HEAD 263b851)

Datum: 2026-12-29. Hunt-only (kein Code-Fix, kein Commit).
Repo `/home/jo/dev/plugins/code_intel`; Fixwelle 54 = `26c6567` (Basis `8466c8e` = 0.6.163).
Bughunt-Session: **3a979211-a78** (17 Findings: 9 P2, 8 P3, 0 P1, alle offen).

## Vorgehen

1. Preflight (`references/bughunt-runde55-preflight.md`): Baseline-Suite 7065 passed / 43 skipped / 0 failed
   (204,9 s, RC 0), Op-Screening 74 Ops = 61 ok / 13 error / 2 semantisch (identisch zu R54),
   Diff-first ueber `8466c8e..HEAD` (48 Dateien, +3622/-212), Werkzeug-Probe im Frischprozess.
2. Drei parallele Hunt-Achsen (Subagenten):
   A Schreibpfade → `references/bughunt-runde55-a.md`
   B Regression R54-Fixes + offene P3 → `references/bughunt-runde55-b.md`
   C Grenzargumente/Vertraege/Screening → `references/bughunt-runde55-c.md`
3. Hauptprozess-Verifikation (`references/bughunt-runde55-verify.md`): alle 9 P2-Kandidaten
   im Frischprozess mit eigenem Namespace-Dispatcher nachgestellt (Skripte
   `~/.hermes/cache/scratch/r55/verify/`).

## Bilanz

- Rohbefunde der Lanes: 18 (A 5, B 7, C 6) → **17 unique** (A-01 = B-01, doppelt gleich beschrieben).
- **9 P2, 8 P3, 0 P1.** Alle 9 P2 im Hauptprozess REPRODUCED.
- Fixwelle 54 (13 Fixes): **10 halten, 3 halten nicht**
  - R54-02 → R55-01 (CR-only-Dekorator-Luecke in `replace_body`)
  - R54-03 → R55-05 (Regression: C/C++/.antt permanent `unparsed`)
  - R54-10 → R55-04 (`repo_map` schneidet `map` auf 81 Zeichen)
- Offene P3 R54-14..R54-34: alle 21 reproduziert, **keine Teilheilung** durch die Welle 54 (Lane B).
- Screening unveraendert; keine neuen Fallen in den 13 Test-Fehlerfaellen (alle bekannte Altlasten).

## P2-Befunde (alle REPRODUCED)

| ID | Lane | Titel | Ort |
|---|---|---|---|
| R55-01 | A-01 = B-01 | replace_body auf CR-only: neuer Dekorator ersetzt alten nicht — `@old_dec` + `@new_dec` gleichzeitig, status ok | `tools/ast_edit_tools/replace_body.py:281-292` |
| R55-02 | A-02 | PEP-263-Cookie in Zeile 2 einer CR-only-Datei nicht erkannt → UTF-8 unter latin-1-Cookie (Mojibake, status ok) | `_offsets.py:136` |
| R55-03 | A-04 | batch_refactor folgt Symlink-Wurzel (Dir oder Elternpfad) und schreibt ausserhalb des uebergebenen Baums, status ok | `tools/batch.py:1028,1125,411` |
| R55-04 | B-02 | R54-10 haelt nicht: `repo_map` mit `max_tokens=20000` (JSON > 7872 B) oder langem `focus` schneidet `map` auf 81 Zeichen, status partial | `tools/repo_map.py:410-422` |
| R55-05 | B-03 | Regression R54-03: jede gesunde Installation meldet C/C++/`.antt` als unparsed/„dependencies missing“, `repo_map call_graph_truncated=true` | `_call_graph.py:362-364,258-263` |
| R55-06 | B-06 | R54-01-Restluecke: Lesepfade (symbols, document_symbols, Call-Graph) liefern auf CR-only-Dateien ueberall Zeile 1 | `tools/symbols.py`, `_call_graph.py:250-309` |
| R55-07 | C-01 | bughunt op=list: `count`/`open_count`/`counts_by_severity` bleiben vor der Kappung (21/60 geliefert, count 60) | `namespaces.py:769-781`, `bughunt/tools/session.py:420-425` |
| R55-08 | C-02 | Legacy-Fassade prueft Pflichtfelder/Leerzeichen nicht (Namespace schon) | `_legacy_facade.py:283-309,353-355` |
| R55-09 | C-04 | code_search op=symbols: Verzeichnis-Scan stoppt still bei `max_results` (40 Dateien/600 Symbole → 2 Dateien/30, status ok) | `tools/symbols_extractor.py:745-768,829-836` |

## P3-Befunde (Lane-Belege, nicht im Hauptprozess nachgestellt)

| ID | Lane | Titel | Ort |
|---|---|---|---|
| R55-10 | A-03 | `_line_starts`-Delegation laesst eine Zeile hinter Dateiende zu; Edit still am EOF angehaengt | `lsp/bridge/server.py:377,403` |
| R55-11 | A-05 | CR-only Methodenrumpf + flacher `new_body`: `_shift_body`-Rettung scheitert sichtbar (LF-Kontrolle schreibt) | `tools/ast_edit_tools/replace_body.py:74,333` |
| R55-12 | B-04 | Nebenwirkung R54-08: eine unlesbare Datei bricht den gesamten Import-Graph (alle Kanten weg) | `_import_graph.py:408-428,606-610` |
| R55-13 | B-05 | R54-03-Restluecke: I/O-Fehler im Call-Graph still, alte Zeilen/Digest bleiben | `_call_graph.py:386-391` |
| R55-14 | B-07 | R54-12-Randfall: `history.truncated` meldet `of=50` obwohl `total_sessions=60` | `namespaces.py:1624`, `bughunt/tools/history.py:51-69` |
| R55-15 | C-03 | symbols Pattern-Filter erzeugt falsches truncated/partial | `tools/symbols_extractor.py:245-252,606-617,736-738` |
| R55-16 | C-05 | R54-11-Restluecke: `framework categories=[]` hebt den Filter still auf | `tools/framework_op.py:91-108`, `framework_detect/loader.py:94` |
| R55-17 | C-06 | workspace_symbols auf leerem Verzeichnis nennt falschen Grund | `lsp/tools_handler.py:472-488` |

## WIDERLEGT (Auszug; Details in den Achsenberichten)

- CR-only/CRLF/LF-Matrix der uebrigen Schreibpfade (safe_delete, insert, move, refactor, batch, migration, format, rename, action): korrekt, keine stillen Verluste.
- BOM + CRLF/CR, Multibyte, Dekorator in Zeile 1: genau ein BOM, keine Feff-Mitte, Spannen korrekt.
- Kodierungsmatrix (latin-1-Cookie Zeile 1, cp1252, UTF-8-BOM, UTF-16/32-Ablehnung): erhaltend bzw. sichtbarer Fehler.
- Offset-/Spannenmap `_prepare_parse`/`_find_symbol_in_ast`: 80 Zufallsfixtures, 0 Abweichungen.
- Modus 0600/0444, Dry-Run-Default aller 8 Write-Ops SHA-identisch.
- Datei-Symlinks in normalen Pfaden: Write denied/partial/skipped_symlinks (nur Symlink-Wurzel → R55-03).
- `bughunt`-Filter severity/status (`not allowed` nur im Fake-Core, im echten Core ok).
- Op-Screening: 13 Fehler = bekannte Altlasten (7 legacy-only Editor-Ops, Testmatrix ausserhalb Schema, `action`-Validierung, `ui_gap` R54-33).

## Fixwellen-Empfehlung (Runde 55 → 0.6.165)

Block 1 (Schreibpfad/Korruption, zuerst):
- R55-01 + R55-02 + R55-11 (alle `replace_body`/`_offsets.py`) — gemeinsamer Fix: CR-only durch die Normalisierung
  (`_prepare_parse`-Sicht auch fuer Dekorator-Erkennung und Encoding-Zeilen), Tests in `test_r55_*.py`.
- R55-06 CR-only Lesepfade (`line_starts` in symbols/document_symbols/Call-Graph).
- R55-03 batch_refactor Symlink-Wurzel-Guard (`guard_write_in_root` gegen `path`-Argument, nicht realpath-Ziel).

Block 2 (Regressionen):
- R55-05 Call-Graph: Sprachen ohne Grammatik/Query (`_setup_query is None`) ueberspringen statt `CallGraphParseUnavailable`.
- R55-04 repo_map: Shrink-Schleife bis unter `max_output_bytes` (oder est genau rechnen) + `focus`-Laenge deckeln.
- R55-07 + R55-14: `_reconcile_count` um `findings` erweitern; `history`-truncated ueber beide Stufen.

Block 3 (Vertraege):
- R55-08 Legacy `required`/Whitespace; R55-09 symbols-Scan `truncated` melden.
- P3 R55-10, R55-12, R55-13, R55-15, R55-16, R55-17 in den Backlog (zusammen mit R54-14..R54-34).

## Lehren fuer die Methodik

- `ns.build_catalog(ci._register_ast_tools, register_lsp_tools, ci._register_bughunt)` registriert die
  Namespaces NICHT („name claimed by another toolset“, 0/8) — fuer Namespaces `_register_lsp_and_cache`
  nutzen; `bughunt` liegt in CAT1, `code_workspace_symbols` nur im zweiten Katalog.
- pytest `-p no:xdist` kollidiert mit `addopts` (`-n auto --dist loadfile`) → rc 4; Baseline ohne Flag.
- `repo_map`-Cap (R55-04) haengt an der JSON-Groesse > `max_output_bytes` 7872: kleine Fixture (22×25)
  blieb mit 7197 B darunter → zunaechst NULL-REPRO; erst die Lane-Fixture (15 Dateien mit Docstrings,
  JSON 8982 B) reproduziert. Grenzbedingung im Bericht festhalten.
- Achsen uebergreifende Dublette A-01 = B-01: gemeinsame Datei `replace_body.py` — vor dem Fixwelle-Plan
  entdoppeln (geschehen).
