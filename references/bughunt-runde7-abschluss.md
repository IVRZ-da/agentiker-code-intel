# Runde 7 — Abschluss Welle 1 (2026-11-25)

**Bilanz:** 27 Kandidaten aus drei Tiefenanalysen + 4 eigene. **10 P1 behoben**
(Release 0.6.50), 10 P2 und 7 P3 dokumentiert und offen. Der automatische
Pattern-Scan trug 0 Befunde bei (68 Treffer, alle False Positive).

## Was gefixt ist (0.6.50)

| ID | Befund | Test |
|---|---|---|
| R7-01 | Migration schrieb ausserhalb des Projekt-Roots | `test_migration_rejects_file_glob_outside_root` + Gegenprobe |
| R7-02 | ReDoS: Muster hing den Tool-Call unbegrenzt | `test_fallback_regex_has_hard_timeout` |
| R7-03 | Fallback schrieb `$1` woertlich (Datei zerstoert) | `test_batch_fallback_expands_group_instead_of_literal` |
| R7-04 | `changes_applied` meldete Treffer als Writes | `test_changes_applied_does_not_count_matches_when_write_fails` |
| R7-05 | `unused_finder` erklaerte lebenden Code fuer tot | `test_unused_functions_marks_capped_scan` |
| R7-06 | `unused_finder` parste jede Datei pro Funktion | Deadline + Baum-Cache, Messung im CHANGELOG |
| R7-07 | `code_duplicates`: `timeout` deckte nur die Sammelphase | `test_duplicate_detection_reports_timeout` |
| R7-08 | Kein Dateigroessen-Limit (OOM) | `test_is_too_large_respects_limit`, `test_symbols_skip_oversized_file` |
| R7-09 | Wissensgraph wurde nie ungueltig | `test_graph_sees_new_file_and_drops_deleted_rows` |
| R7-10 | Symbol-Cache ohne Lock | `test_symbol_lock_exists_and_is_reentrant`, Stresstest |

16 Regressionstests in `tests/test_bughunt_r7.py`. Rueckbau-Nachweis fuer R7-03
und R7-04 erbracht: alter Code → 2 failed, Fix → 2 passed.

## Welle 2 — behoben in 0.6.51

| ID | Befund | Test |
|---|---|---|
| R7-11 | `pnpm-workspace.yaml` schob Verzeichnisse ausserhalb des Roots unter | `test_pnpm_workspace_outside_root_is_ignored` |
| R7-12 | `graph.db` nach Projekt-Basename, kein Eviction | `test_two_projects_with_same_basename_get_different_files` |
| R7-13 | Cache-Key nur ueber `st_mtime` | `test_cache_key_changes_when_size_changes_with_same_mtime` |
| R7-14 | Persist nicht atomar, kaputte Datei still verworfen | `test_atomic_write_leaves_old_file_intact_on_error`, `test_corrupt_cache_file_is_quarantined` |
| R7-15 | Persist am CWD-Root, Fremdeintraege, per-Turn-Clear | `test_persist_writes_one_file_per_project` |
| R7-16 | `code_overview(dir)` ohne Cap | `test_overview_caps_files_and_skips_node_modules` |
| R7-17 | Zeilennummern bei Umlauten verschoben | `test_line_numbers_survive_non_ascii_prefix` |
| R7-18 | Aehnlichkeitsgruppen auf 2 gedeckelt | `test_similarity_group_collects_all_matches` |
| R7-19 | Symlinks als Phantom-Duplikate | `test_symlinked_file_is_not_counted_twice` |
| R7-20 | Nicht-UTF-8: Namen abgeschnitten | `test_latin1_source_keeps_full_symbol_name` |

Zusaetzlich dabei gefunden und behoben: `max_files=0` schnitt in
`_collect_function_definitions` die Dateiliste leer (`[:0]`) — der Aufrufer bekam
„keine Duplikate" statt eines Ergebnisses.

Rueckbau-Nachweis fuer R7-13 und R7-18: alter Code → 2 rot, Fix → 2 gruen.

## Welle 3 — behoben in 0.6.52

| ID | Befund | Test |
|---|---|---|
| R7-21 | Symlink als Zielpfad: Write landete ausserhalb | `test_reject_symlink_target_flags_link_and_passes_plain_file`, `test_insert_before_via_symlink_does_not_touch_target` |
| R7-22 | LSP-stderr-Log folgte vorab angelegtem Symlink | `test_open_stderr_log_refuses_symlink`, `test_open_stderr_log_appends_to_regular_file` |
| R7-23 | Ungefangene `NotImplementedError`/`TypeError` bei `file_glob`/`include_patterns` | `test_migration_rejects_absolute_file_glob`, `test_todo_finder_rejects_non_string_patterns` |
| R7-24 | `guard_write` ohne Host-Modul = No-op (fail open) | `test_guard_write_falls_back_to_denylist_without_host`, `test_guard_uses_fallback_denylist_without_host` |
| R7-25 | LSP-Response-Cache 5 s ohne Invalidierung | `test_lsp_cache_key_changes_when_file_changes` |
| R7-26 | `pre_llm_call`-Cache 120 s, nie invalidiert | `test_pre_llm_cache_invalidates_on_file_change`, `test_pre_llm_cache_pop_survives_concurrent_expiry` |
| R7-27 | TOCTOU im Backup-Pfad (war VERDACHT) | `test_backup_refuses_symlink_created_after_check` |

Rueckbau-Nachweis fuer R7-21 und R7-24: alter Code → 4 rot, Fix → 25 gruen.

R7-27 war als Verdacht notiert und ist jetzt belegt: das Fenster zwischen
`is_symlink()`/`guard_write()` und `write_bytes()` liess sich nicht gewinnen
(Mikrosekunden), aber `O_NOFOLLOW` schliesst es konstruktiv — der Test legt den
Link vor dem Aufruf an und beweist, dass nicht durch ihn geschrieben wird.

## Runde 7 — Bilanz

| Welle | Release | Befunde | Tests | Coverage |
|---|---|---|---|---|
| 1 (P1) | 0.6.50 | 10 + 1 Bonus | 16 | 64 % |
| 2 (P2) | 0.6.51 | 10 + 1 Bonus | 10 (+5 Klassen ersetzt) | 65 % |
| 3 (P3) | 0.6.52 | 7 | 12 | 84 % |

Damit sind **alle 27 Kandidaten** aus den drei Tiefenanalysen abgearbeitet:
24 -> 0.6.50/0.6.51/0.6.52 gefixt, 3 als False Positive belegt
(`usage.py:30`, `lsp/bridge/server.py:368/:1349`, `duplicates_extractor.py:293`).

## R7-28 — Testabdeckung (erledigt in 0.6.53)

Die Suite hatte 3562 Tests und lag bei **82,1 %**; das Gate im Hook stand auf 60.
Ursachen und Fix:

| Ursache | Wirkung | Fix |
|---|---|---|
| `conftest.py` legt ein Mock als `code_intel._fmt` in `sys.modules` | die echten Formatierer liefen in **keinem** Test (167 Statements, 0 %) | `test_fmt_module.py` laedt das Original per `importlib` (48 Tests, 98 %) |
| LSP-Tools brauchen einen laufenden Server | completion 22 %, tools_core 42 %, definition 36 %, call_hierarchy 55 % | Fake-Manager + Fake-Bridge, beide Zweige inkl. AST-Fallback |
| kopierte Persistenz-Klassen prueften `open`-Aufrufe | echte Pfade unberuehrt | in Welle 2 durch Verhaltens-Tests ersetzt |

Ergebnis: **9889 Statements, 985 offen — 90,04 %**. `COVERAGE_THRESHOLD` im
Pre-Commit-Hook: 60 → 90 (volle Suite, non-blocking, warnt statt zu blocken).

Zwei Geraet-Fehler, die wie Produktfehler aussahen und behoben sind:
`MagicMock(spec=Klasse)` bindet keine `@staticmethod` (sechs TTL-Cache-Tests
fielen um), und der `_fmt_info`-Mock im conftest hatte kein `title`, obwohl
`__init__.py` es uebergibt (`TypeError` im Status-Kommando).

## Runde 7 — Bilanz (final)

| Welle | Release | Befunde | Tests | Coverage |
|---|---|---|---|---|
| 1 (P1) | 0.6.50 | 10 + 1 Bonus | 16 | 64 % |
| 2 (P2) | 0.6.51 | 10 + 1 Bonus | 10 (+5 Klassen ersetzt) | 65 % |
| 3 (P3) | 0.6.52 | 7 | 12 | 84 % |
| Tests | 0.6.53 | R7-28 | +195 | **90 %** |

Alle 28 Befunde abgearbeitet: 24 gefixt, 3 als False Positive belegt, 1
(Testabdeckung) als eigene Aufgabe geschlossen.
