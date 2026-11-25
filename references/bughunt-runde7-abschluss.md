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

## Was offen bleibt (Welle 3)

| ID | Befund | Sev |
|---|---|---|
| R7-11 | `pnpm-workspace.yaml` schiebt `../../../..` als LSP-WorkspaceFolder unter | P2 |
| R7-12 | `graph.db` nach Projekt-Basename, kein Eviction (68 Dateien / 2 MB) | P2 |
| R7-13 | Symbol-Cache-Key = Pfad + mtime ohne Groesse/Inhalt | P2 |
| R7-14 | `persist_symbol_cache` nicht atomar (SIGKILL → Fragment, load still leer) | P2 |
| R7-15 | Persist-Datei am CWD-Root, relative Keys ohne Projekt-Praefix | P2 |
| R7-16 | `code_overview(dir)` ohne Cap: 40k Dateien → 120 s, inkl. `node_modules` | P2 |
| R7-17 | Zeilennummern um Nicht-ASCII-Anzahl verschoben | P2 |
| R7-18 | Aehnlichkeitsgruppen per `break` auf Groesse 2 gedeckelt | P2 |
| R7-19 | Datei-Symlinks gelten als Duplikat ihrer selbst | P2 |
| R7-20 | Nicht-UTF-8: Symbolname stumm abgeschnitten | P2 |
| R7-21 | Symlink im Repo als Zielpfad: Write landet ausserhalb | P3 |
| R7-22 | LSP-stderr-Log: vorhersagbarer Name, `open("ab")` folgt Symlink | P3 |
| R7-23 | Ungefangene `NotImplementedError`/`TypeError` bei `file_glob`/`include_patterns` | P3 |
| R7-24 | `guard_write` ohne Host-Modul = No-op (fail open) | P3 |
| R7-25 | LSP-Response-Cache 5 s ohne Invalidierung | P3 |
| R7-26 | `pre_llm_call`-Cache 120 s, nie invalidiert | P3 |
| R7-27 | TOCTOU im Backup-Pfad — VERDACHT, nicht gewonnen | P3 |
| R7-28 | Coverage-Gate im Pre-Commit-Hook: 60 % statt zugesagter 90 % | — |

Die Details stehen in `references/runde7-security.md`, `runde7-state.md` und
`runde7-perf.md`.

## Grenzen dieser Runde

- **R7-07** liess sich im eigenen Setup (40 Dateien/160 Funktionen) nicht
  nachstellen — 0,1 s. Der Code-Beleg bleibt (Deadline nur in der Sammelphase)
  und ist jetzt behoben; die Reproduktion mit 116 s stammt aus dem Analyse-Lauf.
- **R7-08** wurde nicht mit 30 MB nachgefahren (Speicher), sondern ueber
  `st_size`-Pruefung und einen Test an der 5-MB-Grenze belegt.
- **R7-27** ist ein Verdacht ohne gewonnenes Rennen und bleibt bewusst offen.
- Der LSP-Pfad (`lsp/extra/*`, `lsp/heuristics.py`) hat weiterhin ungeschuetzte
  `read_text`-Stellen. `lsp/tools_handler.py` begrenzt bereits, die Extras nicht.

## Werkzeug-Befund (scout-Plugin, nicht code_intel)

`bughunt(op="finding")` vergab beim Masseneintrag IDs wieder, die bereits
vergeben waren: R7-03 und R7-05 verschwanden aus der Session, stattdessen trugen
`0188f2c7` und `b34281b5` anschliessend die Titel von R7-08 und R7-06. Der
Eintrag meldete trotzdem `status: ok` und eine steigende `total_findings`-Zahl.
Nach 12 Eintraegen waren nur 8 vorhanden. Fuer die Session-Buchhaltung ist das
ein stiller Datenverlust; der maßgebliche Bericht dieser Runde ist deshalb diese
Markdown-Datei, nicht die Session.

## Methodik-Notiz

Zwei Parent-Proben liefen zunaechst falsch, weil der geerbte `PYTHONPATH` aus dem
Hermes-Gateway Python-3.14-Pakete in den 3.13-Interpreter zog
(`ModuleNotFoundError: tree_sitter._binding`). Alle Verifikationslaeufe brauchen
`env -u PYTHONPATH PYTHONPATH=/home/jo/.hermes/plugins`. Ausserdem waren
`ImportGraph.persist/load/for_project` anders signiert als im ersten Probelauf
angenommen (`db_path`, `project_root`); die verifizierten Laeufe stehen in
`/tmp/r7verify/probe_a2.py`, `probe_c2.py`.
