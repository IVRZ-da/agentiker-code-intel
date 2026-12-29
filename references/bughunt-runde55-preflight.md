# Bughunt Runde 55 — Preflight

Datum: 2026-12-29. Repo `/home/jo/dev/plugins/code_intel`, VERSION 0.6.164, HEAD `263b851`.
Letzter Fix-Commit `26c6567` (Fixwelle 54, Basis `8466c8e` = 0.6.163). Hunt-only, kein Code-Fix.

## Baseline-Suite

- Kommando: `cd repo && TMPDIR=/dev/shm env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests/ -q --no-cov`
  (mit dem repo-eigenen `addopts`: `-n auto --dist loadfile -m 'not integration'`; `-p no:xdist` NICHT anhaengen — kollidiert mit `-n`/`--dist`, rc 4).
- Ergebnis: **7065 passed, 43 skipped, 0 failed** in 204,94 s, RC 0 (`/dev/shm/r55_baseline.log`).
- Vorrunde R54 (0.6.163): 7005 passed / 42 skipped — Delta +60 passed / +1 skipped = die 7 Testdateien der Fixwelle 54 (test_r54_*).

## Op-Screening

- `scripts/debug_all_ops.py --mode both --out /dev/shm/r55_ops.json` (detached), 74 Ops:
  **61 ok, 13 error, 2 semantisch auffaellig** — identisch zu R54.
  - 7 legacy-only Editor-Ops im Namespace `unknown op` (Design 0.6.162).
  - `call_hierarchy format=text`, `dependency_graph direction=both`: Testmatrix ausserhalb Schema.
  - `action end_line<start_line`: legitime Validierung.
  - `ui_gap` mit Dateipfad: „Path not found" (bekannt R54-33, weiter offen).
  - Semantik: `completion character:null`, `blast_radius depth_note:null` (Altlast R52/R53).

## Werkzeug-Probe

- `code_search(op=overview, path=namespaces.py)`: ok (275 Symbole, truncated wie erwartet).
- Zuvor `tools/search_tools.py` → „Path not found" — Datei existiert nicht (Modulname geraten, kein Befund).

## Diff-first: Fixwelle 54 (`8466c8e..HEAD`, 48 Dateien, +3622/-212)

Quell-/Testdateien (ohne references/tests/Doku):
- `_call_graph.py` (+127/-), `_import_graph.py` (15), `_offsets.py` (20), `_write_gate.py` (5)
- `bughunt/tools/history.py` (12), `lsp/bridge/server.py` (21), `lsp/extra/actions.py` (6), `lsp/tools_handler.py` (15)
- `namespaces.py` (53), `tools/ast_edit_tools/{base.py 141, insert.py 2, move.py 7, replace_body.py 37, safe_delete.py 3}`
- `tools/batch.py` (38), `tools/framework_detect/loader.py` (16), `tools/framework_op.py` (24), `tools/impact.py` (2),
  `tools/knowledge_graph.py` (2), `tools/migration.py` (12), `tools/pattern.py` (26), `tools/refactor_extractor.py` (25),
  `tools/repo_map.py` (186), `tools/search_by_error.py` (10), `tools/search_index.py` (30)
- Separat `263b851`: `scripts/pre-commit-hook` (+100), `scripts/run_runtime_suite.sh`, `tests/test_runtime_testtools.py` (290)

Fix-Zuordnung (CHANGELOG 0.6.164): R54-01 CR-only (`base.py`, `insert/move/replace_body/safe_delete`, `lsp/tools_handler.py`, `lsp/bridge/server.py`, `batch.py`, `migration.py`, `refactor_extractor.py`, `pattern.py`, `_offsets.py`, `_write_gate.py`), R54-02 Dekorator-Spanne (`base.py` `_find_symbol_in_ast` decorated_definition), R54-03 Call-Graph (`_call_graph.py`, `impact.py`, `knowledge_graph.py`, `repo_map.py`), R54-04 Umlaut-Tokenizer (`search_index.py`), R54-05 `code_action` Symlink-Guard (`lsp/extra/actions.py`), R54-06 `replace_body` Kommentar+Dekorator, R54-07 `search_by_error` Extension-Liste, R54-08 ImportGraph I/O, R54-09 `find`-Sprachfilter, R54-10 `repo_map`-Cap, R54-11 `framework categories`, R54-12 `_reconcile_count`/`history`, R54-13 Whitespace-Pflichtfeld (`namespaces.py`).

## Offene Findings der Vorrunde

Bughunt-Session `e26f8abc-038`: 34 Findings, davon 13 `fixed` (P1+P2 der Welle 54), **21 P3 offen (R54-14..R54-34)**. Die Offen-Liste ist Hypothese: Lane B prueft, ob Welle-54-Code einen P3 nebenbei geheilt hat.

## Achsen dieser Runde

- A Schreibpfade (Fix-Eingriffe + CR-only/BOM/Kodierung/Dekorator/Spanne) → `references/bughunt-runde55-a.md`
- B Regression R54-Fixes + P3-Bestand → `references/bughunt-runde55-b.md`
- C Grenzargumente/Vertraege/Screening → `references/bughunt-runde55-c.md`
