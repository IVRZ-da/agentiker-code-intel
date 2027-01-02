# Release 0.6.178 — Bughunt Runde 57 Fixwelle

Datum: 2027-01-02. Basis 0.6.177 (`9ca2421`), Plan
`2027-01-01-fixwelle-runde-57-code-intel-0-6-178` (13 Tasks: 12 Fix-Tasks + Release).
Bericht der Runde: `references/bughunt-runde57.md` (13 Befunde: 1 P2, 12 P3, 0 P1;
Hunt-Session `4da82123-ed9`).

## Umfang

- 12 Fix-Tasks (t1–t12) mit Stage-Gates (understand → implement → verify → review),
  NOTES.md/REVIEW.md/VERIFY.log unter
  `~/.hermes/plugin-data/agentiker-stage/2027-01-01-fixwelle-runde-57-code-intel-0-6-178/`.
- Je Fix ein unabhaengiges unit-test-Review (delegate_task-Subagent); 2 Nachbesserungen:
  t7 (Negativtests durch exists-Guard maskiert → Test nutzt existierende Datei),
  t9 (Diff-Coverage 80 % → Cache-Hit-Zweig getestet, Nachreview pass).
- 12 neue Testdateien `tests/test_r57_*.py` (44 Tests).
- Volle Suite: **8187 passed, 42 skipped, 0 failed** (265 s).
- Pre-Commit: 16/16 Checks bestanden (711 s).

## Befund-Abdeckung

| Task | Befunde | Kern |
|---|---|---|
| t1 | R57-02 (P2) | `_limits.cap_output` Stufe 2b `_fit_long_strings` — lange Strings budgetbezogen kuerzen |
| t2 | R57-01 | `projects_bridge._write_fallback` `os.fchmod(fd, mode)` nach `os.open` |
| t3 | R57-03 | `projects_cleanup` findet verwaiste `-wal`/`-shm`/`-journal` ohne `.db` |
| t4 | R57-04 | `batch_refactor` Dry-Run-Guard (`blocked_files`, `would_write: false`) |
| t5 | R57-05 | `directory_message` in hover/highlight/inlay_hints/document_symbols/type_hierarchy/signatures |
| t6 | R57-06 | `_eager_tools()` dedupliziert (`dict.fromkeys`) |
| t7 | R57-07 | Nudge-Filter `_READ_FAIL_RE` (Meldung am Anfang, nicht Substring) |
| t8 | R57-12 | Legacy-Flaeche meldet unbekannte Argumente (`ignored_fields`) |
| t9 | R57-08 | `_count_lines` universelle Newlines, `symbols.py` nutzt sie (3 Stellen) |
| t10 | R57-09, R57-10 | batch-Envelope-Budget (`per_op_budget` + Nachkappung), `_param_meta` format-Enum nur bei Einstimmigkeit |
| t11 | R57-11 | Leerzeichen-`query`: "query is empty (whitespace only)" statt ok/0; preset/pattern-Fallback; Fehlervertrag bleibt |
| t12 | R57-13 | `debug_all_ops` raeumt `debug-ops-bughunt-*` auf |

## Bewusste Grenzen / Backlog

- R57-11: Leerzeichen-Query in einem Verzeichnis OHNE passende Dateien bleibt ok/0
  (Pruefung sitzt im Datei-Pfad `_search_single_file`).
- R57-13: `debug_all_ops` raeumt nur im Normalfall auf; eine Exception nach `mkdtemp`
  laesst den Ordner liegen (kein try/finally).
- Weiter offen (nicht in dieser Welle): R56-11-Reste (CR-Normalisierung in 7 Tools,
  `tools/overview.py:424`), `capsule`/`explain` auf Verzeichnis, `scripts/version_check.py`
  prueft `dashboard/manifest.json` nicht, `CODE_INTEL_POLICY=0`-Praefix,
  Cross-Prozess-Session-Ops, `tests/test_lsp_gaps.py::test_no_completions`.

## Ablauf

1. VERSION / `plugin.yaml` / `pyproject.toml` / `dashboard/manifest.json` /
   `skills/SKILL.md` → 0.6.178.
2. CHANGELOG-Eintrag `## [0.6.178]`, README via `scripts/generate_readme.py` (8334 Tests).
3. Volle Suite gruen (8187 passed, 0 failed).
4. Commit `2fa1caa` (39 Dateien, +1944/-69), Tag `v0.6.178`, Push origin + github,
   GitHub-Release (`~/.hermes/scripts/github-release.sh --tag v0.6.178 --repo ...`),
   `plugin-deploy code_intel` (live 0.6.178, 79 Tools), Bughunt-Session `4da82123-ed9`
   13/13 `fixed` triagiert.
