# R41 Diff-Audit — R40-Fixwelle 0.6.104 (b18ab7d → b06d491)

Methode: `git diff --stat b18ab7d..b06d491` (24 Dateien, +1026/−180), dann je Fix die
Quelldatei gelesen und die Zusage an der Codestelle geprüft. Laufzeitproben der
Schreibpfade liegen in `laneA`, der LSP-Fälle in `laneB`; hier geht es um die Frage
**sagt der Code, was der CHANGELOG verspricht**.

| # | Fix (CHANGELOG) | Ort | Urteil |
|---|---|---|---|
| 1 | R40-01 kein globales `pkill` | `scripts/health_check.py:205-246` | **hält** |
| 2 | R40-02 `_patch_lsp_manager` | 3 LSP-Testdateien | **hält** |
| 3 | R40-03 Suite/Tag | `VERSION`, Tag `v0.6.104` | **hält** |
| 4 | R40-A1 Guard-Teilausfall | `tools/batch.py:994`, `:1071` | **hält** |
| 5 | R40-A2 Einzeldatei-Payload | `tools/batch.py:963-965`, `:1030` | **hält** |
| 6 | R40-A5/C06 `.tsx` scannt `.ts` | `tools/type_hierarchy.py:410` | **hält** |
| 7 | R40-A6 leerer Rewrite wird geschrieben | `tools/batch.py:981`, `:1002` | **hält** |
| 8 | R40-B01 URI dekodieren | `lsp/bridge/server.py:2299` | **hält nur hier — 2 Stellen offen** |
| 9 | R40-B02 0-basierte Zeile | `lsp/tools_core.py:604-607` | **hält** |
| 10 | R40-B04 Meldung nennt die Sprache | `lsp/extra/actions.py:209` | **hält** |
| 11 | R40-C08 Budget-Test 2100 Dateien | `tests/test_r39_fixes.py:324` | **hält** |
| 12 | R40-C09/C11 Query-Gate | `tests/test_query_smoke.py:117-129` | **hält** |

## Belege je Fix

1. `_kill_process_group` killt `os.getpgid(proc.pid)`; `_run_isolated` startet mit
   `start_new_session=True` (`:241`), Aufrufer `:300` und `:409`. `pkill` kommt nur noch
   in zwei Kommentaren vor (`:229`, `:257`). Die dritte `subprocess.run`-Stelle (`:84`)
   ist der 10-Sekunden-Import-Probe (`python -c "import tree_sitter"`) — kein Language-
   Server, kein Gruppen-Kill nötig.
2. `_patch_lsp_manager` ist in `tests/test_lsp_bridge_tools.py:50`,
   `tests/test_lsp_bridge_ops.py:33`, `tests/test_lsp_bridge_readloop.py:32` definiert und
   je 26-mal benutzt. (Der Diff an `tests/test_helpers.py` enthält etwas anderes — der
   Helfer liegt bewusst in den drei Dateien, die ihn brauchen.)
3. `git tag` → `v0.6.104`; Baseline 4847 passed / 0 failed (Preflight).
4. Guard-Verstoss sammelt `write_errors` mit `kind: "guard"` und `continue` (`:990-995`),
   der Payload bekommt bei Fehlern `status: partial` (`:1071`), `backups_created` steht in
   `_backup_payload` (`:845`) und im Fehlerzweig (`:870`). Test
   `tests/test_r40_batch.py:77`.
5. `single_file` → `files_scanned = {scan_root}` (`:965`) und `path = scan_root` (`:1030`).
   Test `tests/test_r40_batch.py:33`.
6. `_TS_SUBTYPE_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")`,
   Kommentar nennt die R40-ID. Test deckt `Kid` in `.ts` bei 2100 Füll-Dateien.
7. `if new_text is None: continue` (`:981`) — der leere String fällt durch und wird
   geschrieben (`write_source(..., new_text, ...)` `:1002`). Test `:64`.
9. `character_resolved = _auto_detect_identifier_column(str(target), line - 1)` (`:607`),
   `type_supertypes/subtypes(..., line - 1, col - 1)` (`:880-881`).
10. Die alte Meldung `"No LSP bridge for None"` existiert nicht mehr (0 Treffer);
    `:209` trägt den R40-B04-Kommentar.
11. `range(2100)` + `"Kid" in names` für ein `.ts`-Kind (`:324-331`).
12. Schwelle `len(queries) >= 45` (`:117`), ein Test je statischem Modul (`:120`),
    dynamische Module werden importiert (`:126`). Restrisiko: `checked >= 30` (`:159`)
    prüft nur die Kompilier-Schleife und bleibt weicher als die 45 des Sammlers.

## Nicht gehalten

### R41-D01 (P2) R40-B01 ist nur am Bridge-Helfer gefixt — zwei Lesepfade bleiben kodiert

`lsp/bridge/server.py:2299` dekodiert (`unquote(uri[7:])`, Test `tests/test_r40_lsp.py:18`).
Der R40-Befund nannte aber ausdrücklich auch `lsp/tools_handler.py:373` und `:470`; beide
machen weiter `uri[7:]` **ohne** `unquote`:

- `:373` `file_path = uri[7:] ...` in `_wss_format_symbol_results` — jedes `workspace/symbol`-
  Ergebnis auf einem Pfad mit Leerzeichen/Umlaut (`my%20file.py`) zeigt auf eine Datei, die
  es nicht gibt.
- `:470` `root = Path(root_uri[7:]) ...` — die Wurzel des AST-Fallbacks für `workspace/symbol`
  ist kodiert; ein Projektpfad mit Leerzeichen lässt den Fallback ins Leere scannen.

`:648` in derselben Datei dekodiert korrekt — die Datei ist also inkonsistent gegen sich
selbst. Beleg: Repo-weite Suche nach `uri[7:]` (ohne tests) liefert genau diese vier
lebenden Stellen plus den Kommentar; `_uris.py:20` ist der zentrale Helfer.

### R41-D02 (P3) Toter, sprachgemischter Fallback-Query in `tools/base.py:466-471`

`_setup_query` fällt auf einen Text zurück, der python- **und** TS-Node-Typen in einer
Query mischt (`function_definition` + `function_declaration` + `class_declaration`). Er
kompiliert für keine der sieben Grammatiken (Query-Smoke: „Invalid node type
function_declaration" für python, „function_definition" für TS/JS/go/rust/java). Erreichbar
ist er heute nicht (`_SYMBOL_QUERIES` in `tools/symbol_queries.py` deckt alle Keys, die
`_init_languages` lädt), aber der Fehlerzweig loggt nur auf `debug` und gibt `None` zurück —
eine künftige Sprache bekommt damit stumm null Symbole statt einer Meldung.

## Bilanz

10 von 12 Fixes halten vollständig, 1 hält nur am genannten Ort (R40-B01), 1 ist die
Suite/Tag-Buchhaltung. Kein Fix ist wirkungslos. Der Teilfix ist die Ursache dafür, dass
der Befund in R41 erneut auftaucht — als *anderer* Codepfad, nicht als derselbe.

Hinweis zur Zählung: Commit und CHANGELOG nennen „14 Befunde", der CHANGELOG listet 12
Einträge (C11 ist in C09 mitgeführt). Kosmetik, keine Lücke — die im Bericht als offen
geführten Fälle (A3, A4, B03, C01-C04, C05/C07, A7-A9, B05-B09, C10) sind in 0.6.104
nachweislich nicht angefasst (kein Diff an `tools/unused.py`, `_import_graph.py` teilweise,
`lsp/heuristics.py`, `lsp/_uris.py`).
