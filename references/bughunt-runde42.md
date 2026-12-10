# Bughunt Runde 42 — code_intel 0.6.109

Datum: 2026-12-10 · Scout-Session: `941ff662-34b` · Arbeitskopie /home/jo/dev/plugins/code_intel
Methode: Preflight (Baseline-Suite + Live-Op-Probe) → Diff-first-Audit der R41-Fixwellen
(0.6.105–0.6.109, ~800 Zeilen Quellcode) → drei parallele Tiefen-Lanes → eigene Nachmessung
jedes P1 und der bestrittenen P2 im Frischprozess.

## Baseline

- Release-Suite: **4928 passed, 41 skipped, 105 deselected, 500.83 s, exit 0** (grün).
- Live-Op-Probe `scripts/debug_all_ops.py`: **70 Ops, 69 ok**, 1 Fehler = Matrix-Artefakt
  (`dependency_graph` bekommt `direction="both"`, Schema-Enum ist `LR|TD`), Worktree sauber.
- Repo == Live (`plugin.yaml` 0.6.109 auf beiden Seiten).

## Zahlen

45 gemessene Einzelbefunde aus vier Quellen (eigener Diff-Audit 7, Lane A 11, Lane B 8,
Lane C 22), nach Abzug von zwei Doppelmeldungen (UNC, type_hierarchy-Spalte).
Im Scout-Store als **26 Einträge**: **3 × P1**, **17 × P2**, **5 × P3** (drei Sammelposten
mit Verweis auf die Lane-Dateien), **1 × INFO**.

Belege: `scratch/r42/{preflight,diff-audit,verifiziert,laneA,laneB,laneC}.md`,
Messskripte `scratch/r42/probe1..7.py`, Op-Report `scratch/r42/ops_report.json`,
Baseline-Log `scratch/r42/baseline-suite.log`.

## P1 — Datenverlust (alle drei selbst nachgemessen)

1. **`code_refactor` mit `$$$`-Metavariablen zerstört Dateien** (`tools/refactor_extractor.py`,
   Store `007ef9ac`). `pattern="def $NAME($$$ARGS): $$$BODY"` schreibt
   `def renamed_alpha($$$ARGS): $$$BODY` in die Datei — auf einer Datei mit zwei Funktionen
   sind **beide Rümpfe weg**, `status ok`, `files_changed 1`, Datei nicht mehr kompilierbar.
   Das Schema bewirbt genau dieses Muster als Beispiel. Ursache: `_build_refactor_changes`
   liest nur `match.get_match()`; `$$$X` liegt in `get_multiple_matches`, `_ast_grep_rewrite`
   kennt nur `$`/`$$`.
2. **`replace_body` ohne `new_body` löscht das Symbol still** (`tools/ast_edit_tools/replace_body.py`,
   Store `36f9de36`). Leerer oder fehlender `new_body` → Funktion verschwindet, Antwort
   `status ok, success true`; der Rest parst, deshalb greift kein Gate. Dieselbe Klasse wie
   R41-A10 (leerer `rewrite`), hier nicht abgedeckt.
3. **`insert_after` strippt die Einrückung der Folgezeile** (`tools/ast_edit_tools/insert.py:209/233`,
   Store `3b52d753`). `_rest = _tail.lstrip(b" \t\r\n")` frisst die 4 Leerzeichen des nächsten
   Members: eine Methode rutscht aus der Klasse auf Modulebene, `_parse_check` akzeptiert das
   (syntaktisch valide), Antwort `status ok`.

## P2 — stille Falschaussagen (17)

**Schreibpfad**
- `replace_body` prüft mit `ast.parse` statt `compile` → `class A:\n        return 42` wird
  geschrieben, nicht importierbar, `status ok` (`574d4cde`).
- `batch_refactor`-`$1`-Guard feuert nur bei metavariablenfreiem Muster; `foo($A)` + `bar($1)`
  löscht das Argument (`bar()`), `status ok, total_matches 1` (`05f0c6f6`).
- `code_refactor` (Einzeldatei) hat **keinen** `$1`-Schutz und schreibt `bar($1)` wörtlich (`e3286d32`).
- `_shift_body` verschiebt Zeilen in `"""…"""`-Literalen, Literalwert ändert sich, `status ok` (`8d8d145a`).
- `code_migration` Default `file_glob="**/*.ts"` → Nicht-TS-Projekte laufen still leer (`c950a5f5`).

**unused_finder** (vier unabhängige Defekte)
- TS/JS-Supplement erfasst nur den **ersten** Namen eines Imports, `line: 0` (`444e2a14`).
- Byte-Offsets der Import-Ranges gegen Char-Indizes: Dateien mit Umlauten liefern 0 Befunde (`d9ab54e2`).
- Verzeichnis-Scan kennt kein `.go/.rs/.java` (`f6ad75bb`).
- `timeout` im Schema, im Handler wirkungslos (`7119c38d`).
- Go: `field_identifier` fehlt im Referenzzähler → jede Methode „unbenutzt“ (`e7cba5f7`).

**LSP / Verträge**
- `type_hierarchy`-Payload liefert die Spalte der Folgezeile (`223cf598`).
- `workspace_symbols` mit Dateipfad findet nichts (`d3e67d40`).
- JSON-RPC-Fehler wird als „LSP server unavailable“ gemeldet, `diagnostics` erfindet AST-Hinweise (`326b28b2`).
- `batch`-Envelope meldet `ok`, auch wenn alle Sub-Ops `error` sind (`fe4ded3b`).

**Analyse**
- `type_hierarchy` findet anonyme Subtypen nie (`fee73723`).
- `impact` zählt nur per LSP, ohne Fallback: 0 Referenzen + `risk low` + `status ok` (`255a5e1a`).
- `capsule` auf Body-Zeile mischt Symbol und Definition (`8c84b16a`).

## P3 / INFO (5 + 1)

- `duplicates` bricht nach 60 s ab und meldet `status ok` ohne `partial` (`f46c3727`).
- UNC-URI-Roundtrip `//server/share` → relativ (`5caf47f5`).
- Sammelposten Lane A (`8753421e`, A6–A11), Lane B (`a49f1a36`, B4–B6 + B8), Lane C (`96300436`, 15 Punkte).
- CHANGELOG trägt die 0.6.108-Überschrift doppelt (`a00e43b0`).

## Fixwellen-Vorschlag

| Welle | Version | Inhalt | Gate |
|---|---|---|---|
| 1 | 0.6.110 | die drei P1: `$$$`-Rewrite (Absage oder `get_multiple_matches`), `replace_body`-Leerlauf-Absage, `insert_after`-Naht (`lstrip(b"\r\n")`) | neue Tests je Fall + Suite + `debug_all_ops` |
| 2 | 0.6.111 | Schreibpfad-P2: `compile()` statt `ast.parse`, `$1`-Guard unabhängig vom Muster (refactor + batch_refactor), `_shift_body` literal-sicher, `migration`-Glob pro Sprache | dito |
| 3 | 0.6.112 | `unused_finder`: Char- statt Byte-Ranges, vollständige Import-Namen inkl. `line`, Extension-Liste aus `langs.py`, `timeout` verdrahten, Go-`field_identifier` | dito |
| 4 | 0.6.113 | LSP/Verträge: `type_hierarchy`-Spalte, `workspace_symbols`-Wurzel, RPC-Fehler ≠ Timeout, `batch`-Envelope-Status, `capsule`-Mix, `impact`-Fallback | dito |
| 5 | 0.6.114 | P3-Sammelposten + CHANGELOG-Dublette | dito |

Regel für alle Wellen: jeder Fix bekommt einen Test, der ohne den Fix rot ist (`test_r42_*.py`),
anschließend Release-Suite, `debug_all_ops.py` (70 Ops, Worktree sauber), VERSION/CHANGELOG,
Deploy per `~/.hermes/bin/plugin-deploy`, danach Live-Gegenprobe der geänderten Ops.

## Umsetzungsstand Welle 1 — 0.6.110 (2026-12-10)

Umgesetzt und live, Commit `6a0b592`, Tag `v0.6.110`:

| Befund | Fix | Beleg |
|---|---|---|
| R42-P1-01 `$$$`-Rewrite | `_rewrite_placeholder_problem(pattern, rewrite)` prüft vor dem ersten Match: Mehrfach-Capture (`$$`/`$$$`), numerischer Capture (`$1`) oder ein Platzhalter, der nicht im Pattern steht → Absage mit Hinweis. Schema-Beispiel nennt nur noch `$NAME`. | `tests/test_r42_welle1.py::test_refactor_lehnt_*`, Alt-Test `test_code_intel.py::TestCodeRefactor` auf den neuen Vertrag umgestellt |
| R42-P1-02 `replace_body` leer | leerer/fehlender `new_body` (auch reine Whitespaces) ist eine Absage mit Verweis auf `code_safe_delete`, vor jedem Schreiben | `test_replace_body_leerer_rumpf_abgelehnt` |
| R42-P1-03 `insert_after`-Naht | `_tail.lstrip(b"\r\n")` statt `b" \t\r\n"` — die Einrückung der Folgezeile bleibt, Methoden bleiben in der Klasse | `test_insert_after_haelt_folgemethode_in_der_klasse` |

Gate: Werkstatt-Suite **4938 passed / 41 skipped** (580 s), Pre-Commit-Hook **15/15 Checks**
(inkl. Release-Suite in der Laufzeit-Env: 4927 passed, Coverage 91 %), Deploy
`agentiker-code-intel 0.6.110` (7 Tools, 4 Hooks, 68 Plugins neu geladen), Live-Anker
**16/16 Erwartungen** gegen den deployten Stand (`scratch/r42w1/live-anchor.md`).

Nebenbei gefunden und mitgefixt: das Coverage-Gate des Pre-Commit-Hooks fragte
`pytest --help` mit dem geerbten Env ab, lief selbst aber mit `PYTHONPATH=~/.hermes/plugins`.
Brachte das geerbte Env `pytest-timeout` mit, beschloss die Probe `--timeout=180`, der Lauf
kannte das Argument nicht und pytest brach mit exit 4 ab — jeder Commit mit `.py`-Dateien
war blockiert. Probe und Lauf teilen jetzt dasselbe Env (`scripts/pre-commit-hook`).

## Umsetzungsstand Welle 2 — 0.6.111 (2026-12-10)

Umgesetzt und live, Commit `79820ce`, Tag `v0.6.111`:

| Befund | Fix | Beleg |
|---|---|---|
| R42-P2-01 `ast.parse` statt `compile` | `_syntax_error` kompiliert den Kandidaten (`compile(..., "exec")`, Warnungen stumm): `class A:` mit `return` im Rumpf ist grammatisch erlaubt, aber nicht kompilierbar — wurde vorher geschrieben, `status ok`. Deckt auch `break`/`continue`/`yield` im falschen Scope ab. | `test_replace_body_nimmt_nicht_kompilierbaren_rumpf_nicht` |
| R42-P2-02 `$1`-Guard im batch | Guard hängt nicht mehr an `_is_code_fragment` (`$` steht selbst in `_REGEX_HINT_RE`, jedes Muster mit Metavariable galt als Regex), sondern feuert bei Metavariable im Muster; nutzt denselben `_rewrite_placeholder_problem` wie `code_refactor` (deckt `$$`/`$$$`/unbekannte `$NAME` mit ab). Echte Regex-Muster bleiben erlaubt. | `test_batch_numeric_capture_mit_metavariable_abgelehnt`, `test_batch_regex_pattern_wird_nicht_blockiert` |
| R42-P2-03 `_shift_body` | Fortsetzungszeilen mehrzeiliger Literale (auch f-Strings) werden per `tokenize` erkannt und nicht verschoben; vorher bekam der String-Inhalt vier Leerzeichen, die Datei parste weiter. | `test_shift_body_laesst_literal_inhalt_stehen`, `test_literal_continuation_lines_erkennt_mehrzeilige_strings` |
| R42-P2-04 `code_migration`-Glob | `file_glob` fällt nicht mehr hart auf `**/*.ts` zurück: Glob aus Regel-`language` (alle Endungen der Sprache) bzw. aus der häufigsten Code-Endung im Baum; die Sprache für ast-grep kommt aus derselben Quelle. Unbekannte explizite Sprache = Regel-Fehler, ein Baum ohne Code-Dateien = ehrlicher Null-Lauf. Der Regel-Report nennt den benutzten Glob. | `test_migration_glob_aus_sprache`, `test_migration_glob_aus_projektbaum`, `test_migration_rule_report_nennt_den_glob` |

Gate: Werkstatt-Suite **4952 passed / 41 skipped** (491 s), Pre-Commit-Hook **15/15** (Release-Suite
in der Laufzeit-Env 4941 passed, Coverage 91 %), Deploy `agentiker-code-intel 0.6.111`, Live-Anker
**17/17** (`scratch/r42w2/live-anchor.md`). Repro-Baseline vor dem Fix: 9 Verletzungen
(`scratch/r42w2/probe-before.out`).

Zwei Struktur-Entscheidungen, die über den Einzelbefund hinausgehen:
- Beide Schreibpfade (`code_refactor`, `code_batch_refactor`) teilen jetzt **einen** Platzhalter-Guard;
  ein künftiger Capture-Typ muss nur noch an einer Stelle ergänzt werden.
- `code_migration` leitet die Sprache **einmal** aus der Regel-Dateiliste ab und benutzt sie für
  Scan-Glob *und* ast-grep — vorher riet ein Kandidaten-Array die Sprache und parste Go als TypeScript.

## Umsetzungsstand Welle 3 — 0.6.112 (2026-12-10)

Umgesetzt und live, Commit `f2ecadb`, Tag `v0.6.112`:

| Befund | Fix | Beleg |
|---|---|---|
| R42-P3-01 TS-Supplement | liest alle Namen einer Deklaration (Default, benannt, `x as y` → lokaler Name, `* as ns`), zieht mehrzeilige Importe zusammen und nimmt die Zeile aus der Deklaration statt aus `find("import {name}")` | `test_r42_welle3.py::test_ts_*`, Alt-Test `test_unused_and_move_paths.py` auf den neuen Vertrag umgestellt |
| R42-P3-02 Byte/Zeichen | `_byte_span_to_char_span` rechnet die Import-Ranges beim Erzeugen in Zeichen-Offsets um; vorher lag das Fenster in Umlaut-Dateien hinter dem Import und der Importname zählte als eigene Referenz | `test_umlaut_vor_dem_import_gilt_nicht_als_benutzung` |
| R42-P3-03 Endungsliste | `_scan_extensions()` leitet die Endungen aus `_IMPORT_QUERIES`/`_EXT_TO_LANG` ab — `.go`, `.rs`, `.java` sind dabei | `test_scan_extensions_deckt_go_rust_java`, `test_verzeichnis_scan_liest_go_rust_java` |
| R42-P3-04 `timeout` | Import-Scan führt dieselbe Deadline wie der Funktions-Zweig, liefert `(treffer, limit_reached, files_scanned, timed_out)`; das Tool setzt `timed_out: true`, `status: partial` und warnt | `test_scanner_meldet_timeout_im_tupel`, `test_tool_meldet_partial_bei_timeout` |
| R42-P3-05 Go-Methoden | `field_identifier` zählt im Referenzzähler mit (Go-Selektor, Rust-Feld) | `test_go_methode_mit_aufruf_ist_nicht_unbenutzt` |

Gate: Werkstatt-Suite **4965 passed / 40 skipped** (482 s), Pre-Commit-Hook **15/15** (Release-Suite
in der Laufzeit-Env 4953 passed, Coverage 91 %), Deploy `agentiker-code-intel 0.6.112`, Live-Anker
**16/16** (`scratch/r42w3/live-anchor.md`). Repro-Baseline vor dem Fix: 13 Verletzungen
(`scratch/r42w3/probe-before.out`).

Zwei Verträge haben sich hörbar geändert (nicht still):
- `_find_unused_imports_scan` gibt **vier** Werte zurück (Timeout-Zustand dazu) — einziger
  Aufrufer im Repo ist das Tool selbst, der Test wurde mitgezogen.
- Ein abgebrochener Scan meldet jetzt `status: partial` statt `ok`; „keine ungenutzten
  Importe“ ist damit nicht mehr für ungescannte Dateien behauptet.

## Umsetzungsstand Welle 4 — 0.6.113 (2026-12-10)

Umgesetzt und live, Commit `d909777`, Tag `v0.6.113`:

| Befund | Fix | Beleg |
|---|---|---|
| R42-P2-01 Spaltenbasis | `type_hierarchy` reichte die 1-basierte `line` an `resolve_character` (0-basiert); der `character` im Payload stammte aus der Folgezeile (gemessen 16 statt 9). Der Aufruf dekrementiert die Zeile jetzt | `test_r42_welle4.py::test_type_hierarchy_*` |
| R42-P2-02 `workspace_symbols`-Wurzel | `bridge.root_uri` ist ein Pfad, kein URI — der `file://`-Zweig war toter Code, ein Dateipfad als Anker wurde als Scanwurzel genommen (`files_scanned 0`). Jetzt `uri_to_path` + Datei → Elternverzeichnis, `workspace_root` nennt das Verzeichnis | `test_workspace_symbols_*` |
| R42-P2-03 RPC-Fehler | `_send_request` schreibt `-32601` als `unsupported_method`, andere als `rpc_error` in den Fehlerspeicher; die Diagnose behauptet nicht mehr „LSP server unavailable“, sondern nennt Code und Methode, und der Hinweis empfiehlt keinen sinnlosen Retry | `test_pull_diagnostics_meldet_json_rpc_fehler`, `test_diagnostics_bei_unsupported_method` |
| R42-P2-04 Batch-Envelope | Status wird aus den Sub-Ops abgeleitet: alle error → `error`, Mischung oder `truncated` → `partial`; vorher setzte `_ensure_status` blind `ok` | `test_batch_totalausfall_meldet_error`, `test_batch_teilausfall_meldet_partial` |
| R42-P2-05 anonyme Subtypen | Der Grammatikknoten für `export default class extends Base` ist `class` (Klassen-Ausdruck) und das Muster verlangte `name:` — der Fall wurde nie gefunden, Status blieb `ok`. Neue Query-Zweige ohne `name:`, Eintrag mit `anonymous: true`, `name: null` | `test_anonyme_subtyp_*` |
| R42-P2-06 impact ohne LSP | `impact` zählte nur über LSP: 0 Referenzen, `risk low`, `status ok`, keine Warnung. Jetzt Text-Fallback über `_IMPACT_SCAN_EXTS`, `reference_type: ast_fallback`, `confidence: low`, Warnung mit Herkunft und Grenze der Zahl | `test_impact_faellt_auf_textsuche_zurueck`, Alt-Tests `test_code_intel_gaps.py`/`test_impact_extended.py` auf den neuen Vertrag |
| R42-P2-07 capsule-Mix | `capsule` mischte Symbol- und Definitionszeile (`symbol: caller`, `definition: used_helper`). Die Definition wird an der Deklarationszeile aufgelöst, `definition_for` benennt sie; der Extraktor liefert `line`/`end_line` (nicht `start_line`), vorher traf die Symbolwahl immer den ersten Eintrag | `test_capsule_*` |

Nebenfund, der das Release-Gate blockierte: `build_catalog` cachte genau **einen** Katalog. Ein
Test, der nach `reset_catalog()` mit `lsp.handlers.register_lsp_tools` statt
`_register_lsp_and_cache` baute, überschrieb ihn für alle späteren Aufrufe — unter xdist fiel
dann je Lauf in einem anderen Worker `code_meta op=workspace_symbols` als „unknown op“ aus
(einzeln immer grün). Der Cache hängt jetzt am Registrar-Paar (`_CATALOGS`), `reset_catalog()`
leert alle.

Gate: Werkstatt-Suite **4981 passed / 40 skipped** (513 s), Pre-Commit-Hook **15/15**
(Release-Suite in der Laufzeit-Env 4969 passed, Coverage 91 %), Deploy
`agentiker-code-intel 0.6.113`, Live-Anker **20/20** (`scratch/r42w4/live-anchor.md`).
Repro-Baseline vor dem Fix: 14 Verletzungen (`scratch/r42w4/probe-before.out`).

Drei Verträge haben sich hörbar geändert (nicht still):
- `_pull_lsp_diagnostics` liefert **drei** Werte (Diagnosen, Antwort-Status, RPC-Fehler).
- `impact` ohne LSP meldet `reference_type: ast_fallback` statt `lsp` und trägt eine Warnung.
- Ein Batch mit nur fehlgeschlagenen oder gekürzten Sub-Ops meldet `error`/`partial`, nicht `ok`.

## Umsetzungsstand Welle 5 — 0.6.114 (2026-12-10)

Der P3-Sammelposten, live in 0.6.114. 26 Einzelbefunde, gruppiert:

| Gruppe | Fix | Beleg |
|---|---|---|
| Status-Ehrlichkeit | A7 `create` auf existierender Datei → `skipped` statt `ok`; A8 `skipped_files` + `partial` in `code_migration`; A9 `find_all` in `try` → `rule_errors`/`rule_error_count`; duplicates nach Zeitbudget → `partial`; C20 `tests_for_symbol` ohne Position → Fehler | `test_r42_welle5.py` (19) |
| unused_finder | C14 `files_scanned` + `scan_files` je Zweig, C15 `depth` im functions-Zweig, C16 `seen_defs` auf `(name, line)` + Definitionsnamen zaehlen nicht als Referenz, C17 `kind` aus der Quellzeile (`struct`/`type`/`method`) | `test_unused_functions_*`, `test_same_name_*`, `test_go_types_*` |
| Payload-Vertraege | C10 Supertype mit `file` + Deklarationszeile, C11 Klassenausdruck nicht `interface`, C12 `direction` filtert JSON, C13 Warnung ohne Fallback-Sprache, C18 `capsule.file` als Pfad, C19 `definition_error`, C21 `format` deklariert+ausgewertet, C22 `dropped_base_fields` | `test_anonymous_supertype_*`, `test_type_hierarchy_*`, `test_call_hierarchy_*`, `test_batch_drops_*` |
| Spalten | B4 `max(0, …)` gegen `-1`, B5 `prepare_rename` 1-basiert (LSP + AST-Fallback), B6 Auto-Spalte in `completion`/`selection_range`/`linked_editing`/`prepare_rename` | `test_r42_welle5.py` + Probe `probe_lsp.py` |
| Schreibpfad/URI | A10 `dry_run` ueber denselben Pfad (`would_write`, Absage sichtbar), A11 UNC-Roundtrip `//server/share`, B8 `capsule` ein Referenzabruf, CHANGELOG-Dublette entfernt | `test_replace_body_dry_run_*`, `test_unc_roundtrip_*` |

Nicht mehr zu fixen (beim Nachmessen schon erledigt): A6 (Zeilenenden werden seit
`_indent_block` in beide Richtungen normalisiert), C8 (`impact` traegt
`truncated`/`file_count` seit dem Welle-4-Umbau), C9 (identisch mit R42-P2-01).

Gate: Werkstatt-Suite **4981+ passed**, Pre-Commit 15/15 (Release-Suite in der
Laufzeit-Env), Deploy `agentiker-code-intel 0.6.114`, Live-Anker
`scratch/r42w5/live-anchor.md`. Repro-Baseline vor dem Fix: 12 Verletzungen in
`probe_core.py` und 8 in `probe_lsp.py`.

## Offen für R43

- Aus R42 unangetastet: die drei P3-Sammelposten (A6–A11, B4–B8, Lane-C-Liste), UNC-Roundtrip,
  `duplicates`-`partial`.
- Neu notiert: `.mjs/.cjs` fehlen im `unused_finder`-Walker (Einzeldatei geht), Scout-Session
  `848d7d6f-9fc` ist eine leere Hülle (0-Byte-JSON mit .lock), und das registrierte
  Install-Env `29497d62…/venv` hat weiterhin **kein pytest** — der Pre-Commit-Release-Gate
  würde dort mit „exit 3“ abbrechen.
- Neu notiert: `tests/test_code_intel_gaps.py::…::test_tests_describe_blocks_read_error` ist
  ordnungsabhängig (einzeln rot auch auf HEAD ohne Welle 4, in der vollen Suite grün) —
  Kandidat für R43-Testhygiene.
- Nicht messbar in dieser Runde: Spaltenverhalten mit echten Language-Servern (pyright/tsserver
  liefen nur als Attrappe), Windows-spezifische Pfade.
