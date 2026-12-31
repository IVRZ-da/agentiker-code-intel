# Bughunt Runde 56 — Preflight

Datum: 2026-12-31. Repo `/home/jo/dev/plugins/code_intel`, VERSION 0.6.176, HEAD `ecf974b`, Tag
`v0.6.176`. Letzte Fixwelle = 0.6.165 (Commit `3538c35`, Runde 55). Hunt-only, kein Code-Fix.
Plan: `2026-12-31-bughunt-runde-56-auf-code-intel-0-6-176`.

## Baseline-Suite (ROT)

Kommando: `cd repo && TMPDIR=/dev/shm env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests/ -q --no-cov`
(repo-eigene `addopts`: `-n auto --dist loadfile -m 'not integration'`; Log `/dev/shm/r56_baseline.log`).

- Ergebnis: **8009 passed, 42 skipped, 2 FAILED** in 202,12 s, RC 1.
- Vorrunde R55 (0.6.164): 7065 passed / 43 skipped / 0 failed → Delta +944 passed / −1 skipped.
- Beide Fehler reproduzieren einzeln (`pytest -o addopts="" -q --no-cov <test>`), sind also keine
  Parallelitaets-Artefakte:
  1. `tests/test_bughunt_r28_fixes.py::TestGitRefs::test_head_equals_head_meint_arbeitsbaum[review_assistant]`
     → `{'status': 'ok', 'summary': {'files_changed': 0, 'message': 'No changes detected'}}` ohne
     `includes_working_tree`. Ursache: `tools/review_assistant.py:211-214` — der Leer-Pfad
     ("No changes detected") setzt das Feld nicht; `tools/diff_analysis.py:212-217` setzt es im selben
     Fall. (t6-Fix 0.6.171 nur im Nicht-Leer-Pfad nachgezogen.)
  2. `tests/test_r11_health_check.py::test_registry_alarmiert_nicht_mehr`
     → Live-Lauf `scripts/health_check.py` gegen die Installation meldet
     `🔴 DEGRADED — 1 critical, 3 warnings`, `🔴 registry: MISSING TOOLS: code_edit, code_git,
     code_graph, code_lsp, code_meta, code_review`, `🟡 registry: Erwartet 7 Dispatcher, gefunden 1`,
     `✅ registry — 1/7 tools active: code_search`.
     Ursache: `scripts/health_check.py:456-462` erwartet fest die 7 Dispatcher; seit 0.6.176 ist der
     Default die deferred Einzeltool-Flaeche (4 eager). Auch der Test selbst nagelt die
     Dispatcher-Flaeche fest (`tests/test_r11_health_check.py:26-29,60`).
  → Beide Kandidaten gehen in die Hauptprozess-Verifikation (Achse B/Screening-Neufunde).

## Op-Screening

`scripts/debug_all_ops.py --mode both --out /dev/shm/r56_ops.json` (detached, 65 Ops):
**58 ok, 1 soft_error, 6 error, 2 semantisch auffaellig** (`/dev/shm/r56_ops.json`).

- Kataloggroesse 65 (R55: 74). `tools/op_meta.py` fuehrt die 65 Code-Ops; bughunt-Ops stehen nicht
  darin; die 11 `DEPRECATED_TOOLS` sind aus der Flaeche (`__init__.py:241-245`).
- Fehlerfaelle:
  - `code_lsp.folding_range` (nur Namespace): `unknown op 'folding_range'` — Design
    (`namespaces.py:192-195 _EDITOR_ONLY_OPS`, bekannt seit 0.6.162).
  - `code_graph.call_hierarchy format=text` und `code_graph.dependency_graph direction=both`:
    Testmatrix ausserhalb Schema (bekannt).
  - `code_review.ui_gap` mit Dateipfad: `Path not found` (R54-33, offen).
  - `code_meta.repo_map` / `code_meta.framework` mit Dateipfad: `Not a directory` (Harness setzt
    `DIR_OPS` nicht fuer beide; kein Plugin-Fehler).
- `code_search.overview` soft_error (nur Handler-Ebene): Klassifizierer-Fehlalarm — der Kompakt-Text
  (`📄 namespaces.py (python, 2022 lines, kompakt)`) enthaelt in den ersten 600 Zeichen einen
  Symbolnamen mit `error:`; Namespace-Ebene liefert sauber JSON.
- Semantik-Altlasten: `code_lsp.completion character=None`, `code_graph.blast_radius depth_note=None`.
- Log-Hinweis: `code_intel namespaces: bughunt has no ops in catalog, skipped` — das Screening baut
  den Katalog mit zwei Registrern (`build_catalog(_reg_ast, register_lsp_tools)`) ohne
  `_register_bughunt`; im Betrieb registriert der Plugin-Entry bughunt mit. Achse C prueft den
  Bughunt-Pfad im Namespace-Modus gesondert.
- `worktree_dirty: false` (kein dry_run-Verstoss).

## Diff-first (Fixwelle 0.6.165 → 0.6.176)

`git diff v0.6.165..HEAD --stat` gesamt: 175 Dateien, +22291/-2077; ohne tests/references/docs:
57 Dateien, +11001/-1888. Groesste Quellen:

- `hooks.py` +1635 (Policy-Middleware, Commit-Gate, auto-index, Nudge, transform_tool_result)
- `policy.py` 687 (neu, 0.6.166 Ticket-Store + Entscheidungslogik)
- `dashboard/plugin_api.py` +642, `dashboard/app.js` +707, `desktop/plugin.js` 779 (neu, 0.6.172)
- `projects_bridge.py` 495, `projects_status.py` 663, `projects_discover.py` 124,
  `projects_cleanup.py` 191, `tools/projects_tool.py` 215 (neu, 0.6.173-175)
- `namespaces.py` +297 (Tool-Surface-Flip), `_limits.py` 163 (neu, aus `_fmt` extrahiert),
  `_settings.py` 73 (neu), `lsp/call_hierarchy.py` 123 (neu), `tools/catalog_texts.py` 122 (neu),
  `tools/search_extractor.py` +291, `tools/overview.py` 63, `tools/path_hints.py` 41, `usage.py` 61,
  `lsp/tools_handler.py` 80, `bughunt/*` 66.
- Releases dazwischen: 0.6.166 Policy · 0.6.167 bughunt hunt_id · 0.6.168 Auto-Begleiter-Hooks ·
  0.6.169 Oekonomie · 0.6.170/0.6.171 Adoption-P1/P2 · 0.6.172 Dashboard · 0.6.173-175 Projekte ·
  0.6.176 Tool-Surface-Flip (Default deferred Einzeltools), Trigger-Hooks, Textsuch-Fallback.

## Offene Findings der Vorrunden

- R54-Session `e26f8abc-038`: 21 P3 offen (R54-14..R54-34).
- R55-Session `3a979211-a78`: 6 P3 offen (R55-10, R55-12, R55-13, R55-15, R55-16, R55-17);
  11 Findings `fixed` in 0.6.165.
- Volle Open-Liste (Titel/Ort): `/dev/shm/r56_open_findings.json`.

## Werkzeug-Probe

- `code_search` (Textsuche) liefert Bezeichnertreffer mit Symbolkontext; ein ungueltiges
  tree-sitter-Pattern faellt auf Textsuche zurueck und meldet `query_error` (kein Fehlschlag).
- `~/.hermes/plugins/code_intel/VERSION` = 0.6.176; `scripts/health_check.py` und
  `tools/review_assistant.py` sind repo- und live-identisch (diff -q).

## Achsen dieser Runde (3 parallele Subagenten)

- A Schreibpfade (Ast-Edit-Ops + neue Schreiber: Settings, Projekte, Cleanup, Ticket-Store, Bughunt)
  → `references/bughunt-runde56-a.md` (Subagent)
- B Regression 0.6.165-Fixwelle + offene P3 + Rueckfallpfade 0.6.170/171/176
  → `references/bughunt-runde56-b.md` (Subagent)
- C Grenzargumente/Vertraege/Screening/Tool-Surface-Flip
  → `references/bughunt-runde56-c.md` (Subagent)
