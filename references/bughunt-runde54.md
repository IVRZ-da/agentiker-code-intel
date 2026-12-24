# Bughunt Runde 54 — code_intel 0.6.163 (HEAD 8466c8e)

Hunt-only-Runde: kein Code-Fix, kein Commit. Datum 2026-12-24.
Baseline-Suite: **7005 passed / 42 skipped / 0 failed** (190,94 s, Dev-venv 3.13, `TMPDIR=/dev/shm`).
Achsen: A Schreibpfade (`references/bughunt-runde54-a.md`), B Regression der Fixwellen 0.6.136–0.6.163 (`bughunt-runde54-b.md`), C Grenzargumente/neue Ops (`bughunt-runde54-c.md`).
Bughunt-Session: `e26f8abc-038` — **34 Findings erfasst (4 P1 / 9 P2 / 21 P3)**, alle open.
Hauptprozess-Verifikation: `~/.hermes/cache/scratch/r54/verify.md` + `verify_r54.log`, `verify_r54_2.log`.

## Preflight

- **Op-Screening** `scripts/debug_all_ops.py --mode both`: 74 Ops, 61 ok, 13 error, 2 semantisch auffaellig.
  - 7 legacy-only LSP-Editor-Ops (`document_links`, `inlay_hints`, `inline_values`, `selection_range`, `folding_range`, `code_lens`, `linked_editing`) im Namespace = `unknown op` (Design 0.6.162, Legacy erreicht sie — aber Prompt/Ops-Uebersicht nennt sie weiter, siehe R54-20).
  - `call_hierarchy format=text`, `dependency_graph direction=both`: Testmatrix ausserhalb Schema (kein Befund).
  - `action end_line<start_line`: legitime Validierung.
  - `ui_gap`/`repo_map`/`framework` mit Dateipfad statt Verzeichnis: `ui_gap` meldet faelschlich „Path not found“ (R54-33), die anderen korrekt.
  - Semantik: `completion character:null`, `blast_radius depth_note:null` — Altlast R52/R53, nicht neu.
- **Query-Smoke**: 5 rot = 3 Test-Fragmente, 1 Regex-Literal (`tools/export.py:448`), 1 bekannter sprachgemischter Fallback (`tools/symbols_extractor.py:46`) — kein neuer Befund.
- **Diff-first v0.6.135..HEAD**: 137 Dateien, ~39k Zeilen; Schwerpunkte: bughunt-Dispatcher (0.6.154–160), Settings/Guard/Dashboard (0.6.157–159), Ops-Diaet + `find` + Call-Graph + `repo_map` + Status-Semantik (0.6.162), Import-Graph-Reparatur (0.6.163).
- Lane-Umfänge: A 157 gemessene Schreib-Op-Aufrufe (SHA/Modus/Symlink/Zeilenenden/Kodierung/Parse je Fall), B 8 Probe-Skripte + 162 Tests, C 807 dokumentierte Faelle (u. a. 739 CASE-Labels, 19 FIFO/Binary, 7 Legacy-Editor-Ops).

## P1 (4) — alle im Hauptprozess nachgestellt

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R54-01 | A (+B/C) | CR-only-Zeilenenden (`\r`): AST-Schreibops loeschen/verschieben fremden Code still (`replace_body`, `safe_delete`, `move`), `insert_after` haengt am EOF, `format`-CLI wandelt komplett in LF, `batch`/`migration` mischen LF ein, `rename` zaehlt 1 Zeile | `tools/ast_edit_tools/base.py:267,358,779`; `replace_body.py:232,303`; `safe_delete.py:88,163`; `move.py:98`; `insert.py:224`; `lsp/tools_handler.py:1423`; `tools/batch.py:288-291`; `tools/migration.py:48-55,510`; `lsp/bridge/server.py:398-408` |
| R54-02 | B | R53-01-Rueckfall: mehrzeiliger Dekorator mit Triple-String oder Backslash verliert Dekorator an den neuen Code | `tools/ast_edit_tools/base.py:282,340,358` |
| R54-03 | B | Call-Graph cacht bei fehlendem Sprachparser still 0 defs/0 calls und bleibt per SHA vergiftet; `repo_map` erbt das | `_call_graph.py:272,355` |
| R54-04 | C | `find` zerlegt Umlaut-Queries falsch (`fördern` -> `rdern`) und liefert still 0 Treffer | `tools/search_index.py:45,350-360` |

## P2 (9) — alle im Hauptprozess nachgestellt

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R54-05 | A | `code_action` umgeht Symlink-Guard (schreibt Ziel ausserhalb, `status: ok`, `applied: true`) | `lsp/extra/actions.py:211` |
| R54-06 | A | `replace_body`: fuehrende Kommentarzeile versteckt Dekorator -> alter+neuer Dekorator (auch `include_decorators=False`) | `tools/ast_edit_tools/replace_body.py:281-290` |
| R54-07 | B | R53-05-Rueckfall: `search_by_error` ueberspringt `.mjs/.cjs/.mts/.cts/.pyi` im Verzeichnis-Scan still | `tools/search_by_error.py:227` |
| R54-08 | B | Import-Graph cacht unlesbare Datei als 0 Kanten dauerhaft (I/O-Fehler nicht wie Parser-Fehler behandelt) | `_import_graph.py:219,595` |
| R54-09 | C | `find`-Sprachfilter unvalidiert/case-sensitiv (`Python`/`ts`/`banana` -> ok 0 Treffer), `candidate_count` fehlt bei 0 | `tools/search_index.py:458-475,572-575` |
| R54-10 | C | `repo_map`: Output-Cap zerschneidet Map auf 81 Zeichen, Zaehler bleiben Vollwert; Help 2000 vs Schema 20000 | `namespaces.py:1565-1578`; `tools/op_meta.py:118`; `_limits.py:45-48,422-426` |
| R54-11 | C | `framework categories` unvalidiert: unbekannte Kategorie -> ok „Keine Frameworks erkannt“ | `tools/framework_op.py:82-86`; `tools/framework_detect/loader.py:100-101,135-137` |
| R54-12 | C | `_reconcile_count` deckt `pattern`/`history`/`export`-Zaehler nicht ab; `history` kappt still auf 50 | `namespaces.py:581-705`; `bughunt/tools/patterns.py:29-32`; `bughunt/tools/history.py:37-52`; `tools/export.py:264-269` |
| R54-13 | C | `workspace_symbols`: Whitspace-Query `"   "` umgeht Pflichtfeld (LSP liefert alle Symbole; AST-Fallback 0) | `namespaces.py:1418-1419`; `lsp/tools_handler.py:425-458,492` |

## P3 (21) — Lane-Belege (Detailtiefe in den Achsenberichten)

| ID | Achse | Titel | Ort |
|---|---|---|---|
| R54-14 | A | Dry-Run ignoriert Ziel-Kodierung (latin-1 + `€`: refactor `would_write: true`, migration ok) | `tools/pattern.py:338-364`; `tools/migration.py:545-557` |
| R54-15 | A | migration Dry-Run: Gate-/Guard-Fehler nur in `results[].errors`, Kopf ok/0 Fehler | `tools/migration.py:536-558` |
| R54-16 | A | migration ohne `file_glob`: symlink-only Verzeichnis -> ok/0 Treffer, `skipped_symlinks: []` | `tools/migration.py:164-191` |
| R54-17 | B | `cleanup_old_sessions` fuehrt geschuetzte Sessions doppelt in `protected`/`kept_count` | `bughunt/core/persistence.py:1101` |
| R54-18 | B | Guard-Zeilenbereich laesst `head -c`, `tail -c`, `tail -f`, `sed -n '1,99999p'` durch | `hooks.py:1387` |
| R54-19 | B | Guard-Grep mit gequotetem Pfad (`grep -n foo "src/app.py"`) bleibt frei | `hooks.py:1462` |
| R54-20 | B | 7 Editor-Ops im Prompt/Ops-Uebersicht, im Namespace weder direkt noch via `advanced` erreichbar | `__init__.py:582`; `namespaces.py:223` |
| R54-21 | B | `todo_finder include_extensions=[]` faellt still auf Defaults zurueck | `tools/git.py:171` |
| R54-22 | B | `search_index._graph_edges` liest falschen DB-Pfad -> Graph-RRF-Bonus immer leer | `tools/search_index.py:365` |
| R54-23 | B | `search_index` haelt unlesbare geaenderte Datei still auf Altstand | `tools/search_index.py:282` |
| R54-24 | B | leere Treffer bei `truncated`-Index -> `status ok` ohne Hint | `tools/search_index.py:468` |
| R54-25 | B | `backup_dir`-Validierung nur im Dashboard-Pfad; Env/Config relative Pfade schreiben ins cwd | `_settings.py:167`; `_offsets.py:316` |
| R54-26 | B | Lexical-Maske: Regex-Backtick (JS/TS) / Go-Raw-String `${` maskieren Folgezeilen falsch | `tools/ast_edit_tools/base.py:566,738` |
| R54-27 | C | `repo_map max_tokens<50` still auf 50, Footer nicht in `estimated_tokens` (Budget ueberschreitbar) | `tools/repo_map.py:327,378-393` |
| R54-28 | C | `repo_map focus`: unbekannter/absoluter Pfad wirkungslos, trotzdem `personalized: true` | `tools/repo_map.py:157-178,318-324,392-395` |
| R54-29 | C | „0 means unlimited“ fuer `max_*`/`limit` widerspricht Handlern (`repo_map.max_tokens=0`, `history.limit=0` abgelehnt) | `namespaces.py:1067-1076`; `tools/repo_map.py:452-453`; `bughunt/tools/history.py:37-38` |
| R54-30 | C | `find kind='function'`: Gruppen-Enum laesst Symbolkinds durch, Legacy lehnt mit `code_find` + falschem `ignored_fields` | `namespaces.py:1133,1461,1549-1554`; `_legacy_facade.py:285-309` |
| R54-31 | C | `advanced`-Sentinel nicht erzwungen; Fehlerliste ohne `help`/`advanced`; `op_name`-Alias als ignored gemeldet | `namespaces.py:1139,1237-1401,1591-1603` |
| R54-32 | C | `bughunt op=pattern`: `pattern`-Objekt ersetzt Tracking-Dict -> falsches `ignored_fields: ["action"]` | `bughunt/tools/patterns.py:217-221` |
| R54-33 | C | `ui_gap`: existierende Datei wird als „Path not found“ gemeldet | `tools/ui_gap.py:47-50` |
| R54-34 | C | `bughunt finding`: Fehler nennt `code_finding`; Bereichstext `[-1, 10000000]` widerspricht `line=-1`-Ablehnung | `namespaces.py:1522-1527`; `_guards.py:94-96`; `bughunt/tools/session.py:251-252` |

## Fixwellen-Bilanz (Achse B, Detail: `bughunt-runde54-b.md`)

28 gepruefte Fix-Zeilen aus 0.6.136–0.6.163: **18 ohne Abweichung, 10 mit Rueckfall oder Randluecke**.
- Vollstaendig gehalten u. a.: R53-04 (44-Fall-Matrix), R53-06 Legacy-Validierung, R53-07, R53-12, R53-18, R53-32, bughunt-8.-Dispatcher, `bughunt scan`-Pfadauflösung, `bughunt_hooks` session_context, `_settings.validate` (Schreibpfad), Config-Cache-Key, `_offsets.backup_file`, dashboard Teil-Write, ImportGraph `ImportParseUnavailable` + Marker, `for_project`-Persistenz, `knowledge_graph` fmt_err, `search_index` Normalpfad + geloeschte Dateien.
- Rueckfaelle/Luecken: R53-01 → **R54-02 (P1)**, `_call_graph` → **R54-03 (P1)**, R53-05 → R54-07 (P2), Import-Graph I/O → R54-08 (P2), Guard `_grep_unit_replaceable`/`_range_read_only` → R54-18/19, `search_index` Fehlerpfade/Graph-Bonus → R54-22/23/24, `backup_dir`-Lesepfad → R54-25, Prompt-Ops-Liste → R54-20, `include_extensions=[]` → R54-21.

## WIDERLEGT (geprueft und verworfen)

- **Finder-Aussagen der Vorrunden gelten**: `completion character:null` und `blast_radius depth_note:null` sind Altlast, keine neuen Befunde; die 2 Schema-/Matrix-Fehler (`call_hierarchy format=text`, `dependency_graph direction=both`) ebenfalls nicht.
- **7 Editor-Ops**: im Legacy-Modus registriert und ausfuehrbar; im Namespace direkt `unknown op` und via `advanced` abgelehnt (Lane B/C). Bleibt nur die irrefuehrende Prompt-Nennung (R54-20).
- **R53-06 Legacy-Validierung haelt** (kind=banana, max_results=1.0, fmt=123 -> error), **R53-18 Zaehlerabgleich haelt**, **R53-32 Status bei error haelt**.
- **FTS5-Sonderzeichen/Kontrollzeichen**, `max_results`/`limit`-Enum-/Typ-Grenzen, leere/fehlende Pfade, Symlink-Pfadfaelle, `format`-Matrix, FIFO/Binary, bughunt-Pflicht-/Session-/Enum-Validierung — alle ohne weitere Abweichung (Lane C, 807 Faelle).
- **R53-04 f-String-Scanner** hielt 44 Varianten (Slice/Walrus/Lambda/dict/Nested/Format-Spec/`!r`/PEP701) — kein Rueckfall.
- **Guard `grep --`**: blockt korrekt (Lane B).

## Zusammenfuehrung (Roh 37 -> 34 unique)

Achse A 9 + B 14 + C 14 = 37 Eintraege. Zusammengefuehrt: A-02, A-03, A-04 in **R54-01** (gemeinsame Wurzel: kein Helfer kennt CR-only `\r`; vier Stellen). Alles andere bleibt eigenstaendig (unterschiedliche Wurzeln/Dateien). Zuordnung: A-01→R54-01, A-02→R54-01, A-03→R54-01, A-04→R54-01, A-05→R54-05, A-06→R54-06, A-07→R54-14, A-08→R54-15, A-09→R54-16; B-01→R54-02, B-02→R54-03, B-03→R54-07, B-04→R54-08, B-05→R54-17 … B-14→R54-26; C-01→R54-04, C-02→R54-09, C-03→R54-10, C-04→R54-11, C-05→R54-12, C-06→R54-13, C-07→R54-27 … C-14→R54-34.

## Zahlen

- Roh 37 (A 9, B 14, C 14) -> **34 unique**: 4 P1, 9 P2, 21 P3.
- Hauptprozess-nachgestellt: **alle 4 P1 und alle 9 P2** (R54-13 mit Backend-Nuance: AST-Fallback 0 Treffer, LSP-Pfad alle Symbole), P3 = Lane-Belege.
- Bughunt-Session `e26f8abc-038`: 34 open (4 P1 / 9 P2 / 21 P3).
- Repo unveraendert: nur diese Referenzdateien ergaenzt (`references/bughunt-runde54{,-a,-b,-c}.md`), kein Commit.

## Empfehlung fuer die Fixwelle 54

1. **Block 1 (P1, zuerst)**: R54-01 CR-only (zentrale Newline-Erkennung inkl. `\r`, Parser-Normalisierung 1:1, Tests fuer alle Schreib-Ops + format/batch/migration/rename), R54-02 Dekorator-Spanne (AST-`decorated_definition`-Startbyte statt Rueckwaertslauf oder Lexer-Zustand), R54-03 Call-Graph-Parser-Ausfall (Exception + kein Digest-Persist + Graph-Marker), R54-04 Umlaut-Tokenizer (Unicode-Regex + `remove_diacritics` angleichen).
2. **Block 2 (P2)**: R54-05 Symlink-Guard in `code_action`, R54-06 Dekorator-Erkennung `new_body`, R54-07 Extension-Liste aus `detect_language`, R54-08 I/O-Fehler im Import-Graph, R54-09/10/11 (find-language, repo_map-Cap, framework categories), R54-12 `_reconcile_count` erweitern, R54-13 Required-Check `.strip()`.
3. **Block 3 (P3)**: gebuendelt nach Modul (search_index 22-24, Guard 18-19, repo_map 27-28, migration 14-16, Doku/Fehlertexte 20/29/33/34).

## Lehren

1. **CR-only (`\r`) ist die dritte Zeilenenden-Art und fehlt in allen vier Helfern** (AST-Basis, batch, migration, format-Fallback; zusaetzlich `bridge/server.py` splittet nur `\n`). Neuer Helper-Test muss CRLF, LF **und** CR-only als Matrix fuehren — sonst wiederholt sich R52-06/R53-09 als P1.
2. **Neue Module uebernehmen die Fixmuster der Nachbarn nicht**: `ImportParseUnavailable` wurde fuer `_import_graph` gebaut, aber der gleichzeitig entstandene `_call_graph` blieb still; I/O-Fehler sind in beiden ein eigener Kanal. Schema-/Marker-Heilung (`graph_meta`) muss fuer Call-Graph mitgedacht werden.
3. **Neue Ops (`find`, `repo_map`, `framework`) sind an die zentralen Vertraege nicht angeschlossen**: unvalidierte Enum-/String-Parameter (`language`, `categories`), String-Hauptnutzlast im 80-Zeichen-`cap_output`-Schnitt, `_reconcile_count` ohne Kenntnis der neuen Zaehler (`pattern`/`history`/`export`). Pruefliste fuer neue Ops: Validierung, Cap-Verhalten, Reconcile, Status-Semantik bei 0 Treffern.
4. **Handspanner/ASCII-Regex bleiben die P1-Quelle** (R53 Lehre 3): jetzt `_TOKEN_RE=[A-Za-z0-9_]+` gegen FTS5 `unicode61 remove_diacritics 2`. Tokenisierung immer aus derselben Normalisierung wie der Index.
5. **Prompt/Ops-Uebersicht nach der Ops-Diaet nicht mitgezogen**: 7 Ops stehen weiter im Prompt, sind aber im Namespace entfernt — Prompt-Text und Handler-Enum aus einer Quelle generieren.
