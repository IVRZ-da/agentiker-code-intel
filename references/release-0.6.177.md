# Release 0.6.177 — Bughunt Runde 56 Fixwelle

Datum: 2026-12-31. Basis 0.6.176 (`ecf974b`), Plan
`2026-12-31-fixwelle-runde-56-code-intel-0-6-177-10` (17 Tasks, 16 Fix-Tasks + Release).
Bericht der Runde: `references/bughunt-runde56.md` (31 Befunde: 10 P2, 21 P3, 0 P1).

## Umfang

- 16 Fix-Tasks (t1–t16), 15/16 mit Stage-Gates (understand → implement → verify → review,
  NOTES.md/REVIEW.md/VERIFY.log unter
  `~/.hermes/plugin-data/agentiker-stage/2026-12-31-fixwelle-runde-56-code-intel-0-6-177-10/`).
- 14 neue Testdateien `tests/test_r56_*.py`; 22 Bestandstests an die korrigierten Vertraege
  angepasst.
- Volle Suite: **8142 passed, 42 skipped, 0 failed** (244 s).

## Befund-Abdeckung

| Task | Befunde | Kern |
|---|---|---|
| t1 | R56-03 | Guard-/Policy-Texte modusabhaengig (`_hints.py`) |
| t2 | R56-21, R56-23 | `format`-Alias, `_param_meta` |
| t3 | R56-01 | `review_assistant` `includes_working_tree` im Leer-Pfad |
| t4 | R56-06 | `batch_refactor` Scan-Normalisierung CRLF/CR |
| t5 | R56-11 | `overview`/`search` CR-only |
| t6 | R56-02 | `health_check` modusabhaengig |
| t7 | R56-04/05/07 | `projects_bridge._write_fallback` Lock + O_EXCL + Modus |
| t8 | R56-08/09 | `_atomic` Modus, `projects_cleanup` -wal/-shm |
| t9 | R56-10 | `bug_hunt_export` Symlink-Guard + atomar |
| t10 | R56-20/30 | `eager_tools`-Schnitt, Steering-Text |
| t11 | R56-22 | `debug_all_ops` Bughunt-Flow, DIR_OPS |
| t12 | R56-26/27 | `_limits` Geschwister-Summe, Randwerte |
| t13 | R56-24/28 | Bughunt-Cap, `plugin.yaml`-Vertrag |
| t14 | R56-12/13/14/17 | `symbols`-`hit_limit`, Such-Fallback, `files_scanned` |
| t15 | R56-15/16/18/19 | Read-Bereich, `_dir_has_source_near`, `file_glob`, Nudge |
| t16 | R56-25/29/31 | `completion`-Leerpfade, Verzeichnis-Meldung, `context_lines`/`character` |

## Bewusste Grenzen / Backlog

- `R56-29`: `path_problem` bleibt fuer Verzeichnisse offen (bestehender Vertrag r47;
  `code_overview`, `dependency_graph`, `workspace_symbols`, `bughunt scan` arbeiten auf
  Ordnern). Stattdessen melden die LSP-Datei-Ops und Heuristik-Fallbacks „is a directory,
  not a file“; `capsule`/`explain` melden weiter `not_regular` (status error).
- `R56-11`: weitere Tools ohne CR-Normalisierung (`type_hierarchy.py`, `complexity.py`,
  `unused.py`, `duplicates_extractor.py`, `search_by_error.py`, `impact.py`, `metrics.py`)
  als Backlog notiert.
- `tests/test_lsp_gaps.py::test_no_completions` ist `@pytest.mark.integration` und scheitert
  ohne den `-m 'not integration'`-Filter an einem MagicMock im Test (nicht Produktcode).

## Ablauf

1. VERSION / `plugin.yaml` / `pyproject.toml` / `skills/SKILL.md` → 0.6.177.
2. CHANGELOG-Eintrag `## [0.6.177]`, README via `scripts/generate_readme.py`.
3. Volle Suite gruen (8142 passed).
4. Commit, Tag `v0.6.177`, Push origin + github, GitHub-Release
   (`~/.hermes/scripts/github-release.sh --tag v0.6.177 --repo agentiker-code-intel`),
   `plugin-deploy code_intel`, Smoke.
