# Bughunt Runde 57 — Preflight

Datum: 2027-01-01. Repo `/home/jo/dev/plugins/code_intel`, VERSION 0.6.177, HEAD `9ca2421`, Tag
`v0.6.177`. Letzte Fixwelle = 0.6.177 (Commit `9ca2421`, Runde 56). Hunt-only, kein Code-Fix.
Plan: `2027-01-01-bughunt-runde-57-auf-code-intel-0-6-177`. Bughunt-Session: siehe Rundenbericht.

## Baseline-Suite (GRUEN)

Kommando: `cd repo && TMPDIR=/dev/shm env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests/ -q --no-cov`
(repo-`addopts`: `-n auto --dist loadfile -m 'not integration'`; Log `/dev/shm/r57_baseline.log`).

- Dev-venv (3.13): **8142 passed, 42 skipped, 0 failed** in 213,65 s, RC 0.
  Identisch mit der Release-Zahl aus `references/release-0.6.177.md` (8142/42/0).
- Laufzeit-Env (Python 3.14, `~/.hermes/installs/33896eb758177f1b/environments/a9b537c4dce74a2e99b451b62b45ee8d/venv/bin/python3`):
  siehe `/dev/shm/r57_baseline_runtime.log` — Ergebnis am Ende dieser Datei.
- Kein Rot in der Baseline, keine Skips-Ursache zu klaeren (wie Vorrunde).

## Op-Screening

`scripts/debug_all_ops.py --mode both --out /dev/shm/r57_ops.json` (detached, Log `/dev/shm/r57_ops.log`).
Laufzeit ~8 Min; Ergebnis unten nachgetragen. Bekannt aus R56: `code_lsp.folding_range` (editor-only),
`code_graph.dependency_graph direction=both` (schema-fremd im Harness), ggf. `code_search.overview`
soft_error (Klassifizierer-FP `error:` im Symbolnamen). Neu in 0.6.177: das Screening bindet die
14 Bughunt-Ops ein (R56-22), `DIR_OPS` um `ui_gap`/`repo_map`/`framework` erweitert.

## Diff-first (Fixwelle 0.6.177: `v0.6.176..v0.6.177`)

`git diff v0.6.176..v0.6.177 --stat` ohne tests/references: **29 Dateien, +1096/-179**.
Grosse Quellen: `hooks.py` (+215), `projects_bridge.py` (116), `scripts/debug_all_ops.py` (121),
`__init__.py` (103), `bughunt/tools/session.py` (97), `_hints.py` (87, neu), `_limits.py` (72),
`_legacy_facade.py` (56), `namespaces.py` (53), `lsp/extra/completion.py` (45),
`tools/search_extractor.py` (43), `scripts/health_check.py` (31), `policy.py` (29),
`tools/batch.py` (24), `projects_cleanup.py` (16), `plugin.yaml` (15), `tools/overview.py` (14),
`lsp/heuristics.py` (12), `tools/review_assistant.py` (11), `lsp/extra/definition.py` (9),
`_atomic.py` (8), `tools/symbols.py`/`symbols_extractor.py` (−5 je), `dashboard/manifest.json` (2).

Fixes laut CHANGELOG [0.6.177] (t1–t16): R56-03 Guard-/Policy-Texte modusabhaengig (`_hints.py`);
R56-21/23 `format`-Alias + `_param_meta`; R56-01 `review_assistant` Leer-Pfad; R56-02 health_check
modusabhaengig; R56-06 batch-Text-Fallback CRLF/CR; R56-11 overview/search CR-only;
R56-04/05/07 projects_bridge `_write_fallback` (flock, O_EXCL, fsync, Modus); R56-08 `_atomic` Modus;
R56-09 projects_cleanup `-wal`/`-shm`; R56-10 `bug_hunt_export` Symlink+atomar;
R56-20/30 `eager_tools`-Schnitt + Steering-Text; R56-22 Screening-Harness; R56-26/27 `_limits`;
R56-24/28 Bughunt-Cap + plugin.yaml; R56-12/13/14/17 `symbols`-`hit_limit`, Such-Fallback,
`files_scanned`, `truncated`-Lookahead; R56-15/16/18/19 Read-Bereich, `_dir_has_source_near`,
`file_glob`, Nudge; R56-25/29/31 completion, Verzeichnis-Meldung, `context_lines`/`character`.

## Offene Punkte der Vorrunde (Hypothesen, keine Arbeitsliste)

- Bughunt-Session `60fff99d-f21` (R56): 32 Findings, Statusverteilung **22 open + 10 verified** —
  nie auf `fixed` triagiert. Fixwelle 0.6.177 deckt laut CHANGELOG 31 Befunde; R56-32 (P2
  Commit-Gate in Default-Flaeche) ist NICHT im CHANGELOG, aber `tests/test_r56_guards_legacy_syntax.py:166`
  testet `hooks._session_code_review_seen("s-legacy") is True` → vermutlich in t1 mitgeheilt.
  Achse B prueft R56-32 am echten Commit-Gate-Pfad.
- Backlog aus `references/release-0.6.177.md`:
  - R56-11-Reste: CR-Normalisierung fehlt in `tools/type_hierarchy.py`, `tools/complexity.py`,
    `tools/unused.py`, `tools/duplicates_extractor.py`, `tools/search_by_error.py`,
    `tools/impact.py`, `tools/metrics.py`.
  - `capsule`/`explain` auf ein Verzeichnis: status error `not_regular` (Vertrag r47 offen).
  - `tests/test_lsp_gaps.py::test_no_completions` ist `@pytest.mark.integration` und scheitert ohne
    den Filter (MagicMock im Test, nicht Produktcode).
- Aus der 0.6.177-Abnahme (Memory, ungeprueft):
  - `scripts/version_check.py` prueft `dashboard/manifest.json` nicht mit (Check-Skript).
  - `CODE_INTEL_POLICY=0` als Kommando-Praefix wirkt nicht (Guard/Policy).
  - Commit-Gate sieht Session-Ops nicht, wenn `code_*`-Tools via `tool_call` in anderem Prozess
    laufen (`usage._SESSION_OPS` prozesslokal).
- Altbestand R54/R55 (Session `e26f8abc-038` 21 P3, `3a979211-a78` 6 P3): nicht neu gezaehlt,
  Achse B prueft Stichproben.

## Werkzeug-Probe

- `~/.hermes/plugins/code_intel/VERSION` = 0.6.177 == Repo (HEAD `9ca2421`, Arbeitsbaum sauber).
- Dev-venv traegt `tree_sitter` + `ast_grep_py` (Import gegen `env -u PYTHONPATH` geprueft).

## Achsen dieser Runde (3 parallele Subagenten)

- A Schreibpfade (Ast-Edit-Ops + neue Schreiber: `_atomic`, `projects_bridge`, `projects_cleanup`,
  Ticket-Store, Bughunt-Export, Settings) → `references/bughunt-runde57-a.md`
- B Regression Fixwelle 0.6.177 (31 Fixes) + offene R56-Punkte/Backlog + Rueckfallpfade
  0.6.171/0.6.176/0.6.177 → `references/bughunt-runde57-b.md`
- C Grenzargumente/Vertraege/Screening/Tool-Surface → `references/bughunt-runde57-c.md`

## Nachtrag: Messwerte

- **Laufzeit-Env-Suite (Python 3.14)**: nicht fahrbar — die aktive Env
  (`33896eb758177f1b/environments/a9b537c4dce74a2e99b451b62b45ee8d/venv/bin/python3`) meldet
  `No module named pytest` (Log `/dev/shm/r57_baseline_runtime.log`, rc=1). Keine Aussage ueber den
  AST-Pfad in 3.14; die Dev-venv-Suite (3.13) ist gruen. Der Pre-Commit-Hook faehrt seine Suite mit
  `VENV_PYTHON` (Dev-venv), der Laufzeit-Env-Check ist ein Import-Test (`scripts/pre-commit-hook:948+`).
- **Op-Screening** (`/dev/shm/r57_ops.json`, 79 Ops = 65 Code-Ops + 14 Bughunt-Ops, der R56-22-Fix
  wirkt): **77 ok, 1 soft_error, 1 error, 3 semantisch auffaellig**.
  - error: `code_lsp.folding_range` (editor-only, bekannt).
  - soft_error: `code_search.overview` (Klassifizierer-FP `error:` im Symbolnamen, bekannt).
  - semantisch: `code_graph.blast_radius` `depth_note=None` (bekannt), `code_meta.repo_map`
    `focus=None`, `bughunt.report` `closed_at=None` (Leerfelder in offener Session).
  - kein `code_graph.dependency_graph direction=both`-Fehler mehr, kein `call_hierarchy format=text`.
- Worktree war waehrend des Screenings dirty nur durch diese Preflight-Datei (erwartet).
