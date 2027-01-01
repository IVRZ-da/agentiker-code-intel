# Bughunt Runde 57 — Achse B: Regression (Fixwelle 0.6.177, offene Punkte, Rueckfallpfade)

Repo: `/home/jo/dev/plugins/code_intel` @ `9ca2421` (0.6.177, Tag `v0.6.177`, Arbeitsbaum
sauber). HUNT-ONLY: kein Produktcode geaendert; nur Proben/Bericht. Andere Achsen laufen
parallel (fremde Datei `references/bughunt-runde57-preflight.md` nicht angefasst).

Harness (jede Probe erste Zeile `code_intel.__file__` =
`/home/jo/dev/plugins/code_intel/__init__.py`, Assert in `probe_common.setup()`):
`cd ~/.hermes/cache/scratch/r57/b && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins
/home/jo/.hermes/hermes-agent/venv/bin/python3 <probe>.py`
(`probe_common.py` setzt `HERMES_HOME`, `BUGHUNT_DATA_DIR`, `CODE_INTEL_*_DIR`,
`PLUGIN_USAGE_LOG` auf ein frisches Temp-Verzeichnis; Default-Flaeche = Einzeltools,
`CODE_INTEL_NAMESPACES=1` nur wo ausdruecklich getestet.)

Proben: `probe_t1_t6.py` (t1–t6), `probe_t7_t9.py` (t7–t9), `probe_t10_t13.py` +
`probe_dao.py` (t10–t13), `probe_t14_t16.py` (t14–t16), `probe_open.py` /
`probe_backlog2.py` (offene Punkte + Altbestand), `probe_dir_ops.py` /
`probe_dir_ops2.py` (R56-29-Restflaeche). Fixtures entstehen je Lauf unter
`~/.hermes/cache/scratch/r57b-*/...`.

## 1. Fixwellen-Bilanz 0.6.177 (R56-01..R56-32, Commit `9ca2421`, Diff `v0.6.176..v0.6.177`)

Basis: Diff-first gelesen (`git diff v0.6.176..v0.6.177 --stat` + Quelldateien); jede Zeile
mit eigenem Fixture am echten Pfad gemessen (Handler/Fassade/Dispatcher/Hook, nicht
gegen Fake-Bridge). `R56-32` steht nicht im CHANGELOG-Text (31 statt 32), ist aber im
Diff (`hooks.py`, `_LEGACY_REVIEW_TOOLS`/`_session_code_review_seen`/
`_commit_gate_message_for`) und in `tests/test_r56_guards_legacy_syntax.py` enthalten.

| Fix | deklarierter Ort / Umfang | Messung mit eigenem Fixture | Urteil |
|---|---|---|---|
| R56-01 (t3) | `review_assistant` Leer-Pfad `includes_working_tree` (`tools/review_assistant.py:209-221`) | Git-Repo sauber, `base=HEAD, head=HEAD`: Legacy + Dispatcher `status ok`, `files_changed 0`, Feld top-level und unter `summary` = `true`; `base=HEAD, head=alt` = `false` | **haelt** |
| R56-02 (t6) | `scripts/health_check.py:437-505` modusabhaengig + `CODE_INTEL_PLUGIN_DIR` | Eigene Fake-Registry (`model_tools` Names): Default mit 4 Eager-Tools -> `4/4 eager Einzeltools aktiv`, 0 critical; Dispatcher `CODE_INTEL_NAMESPACES=1` mit 7 Dispatchern -> `7/7 Dispatcher aktiv`, 0 critical; Dispatcher mit nur 4 Eager -> `critical MISSING TOOLS`; `PLUGIN_DIR` = `CODE_INTEL_PLUGIN_DIR` | **haelt** |
| R56-03 (t1) | `_hints.py`/`hooks.py`/`policy.py` Guard-/Policy-/Commit-Gate-Texte modusabhaengig | Default: grep-Guard `code_search(query="alpha", ...)`, read_file-/search_files-Guard, Policy-Execute-Text und Commit-Gate nennen `code_<op>(...)`, kein `op="..."`; alle genannten Toolnamen in der 79er-Registrierung vorhanden; Dispatcher: `code_search op="search" ...`, `code_review op="diff_analysis" ...` | **haelt** |
| R56-04 (t7) | `projects_bridge._write_fallback` Lock um Lesen-Aendern-Schreiben (`projects_bridge.py:368-390,488-546`) | 2 Runden x 6 parallele Prozesse `create_project` in eigenem `HERMES_HOME`: 12/12 Slugs vorhanden, 0 Fehler, keine `.tmp`-Reste, `projects.json.lock` da | **haelt** |
| R56-05 (t7) | `_write_fallback` Zufalls-Temp + `O_EXCL` + Modus (`projects_bridge.py:392-428`) | Gepflanzter Symlink `projects.json.tmp -> victim.txt`: Opfer bleibt `ORIGINAL`, Store regulaere Datei, Slug `alphaprobe`; Store selbst als Symlink -> ersetzt, `is_symlink=False`, Opfer `VICTIM2` unveraendert | **haelt** |
| R56-06 (t4) | `tools/batch.py:400-458` Text-Fallback normalisiert CRLF/CR wie Apply | Eigene CRLF- und CR-only-Datei (`def z():\r\n    return old()`), `CODE_INTEL_NO_AST_GREP=1`: Dry-Run `total_matches=1, files_changed=1`, Datei unveraendert; Apply gleiche Zahlen, Bytes `return new()`, Zeilenenden erhalten (CRLF 2x `\r\n`, CR 2x `\r`, kein `\n`) | **haelt** |
| R56-07 (t7) | `projects_bridge.py:410-416` Modus-Erhalt (Altmodus, neu 0600) | Default-umask 002: neu 0600, `chmod 0640` + `use_project` -> 0640, keine `.tmp`; **mit umask 022 wird 0664 -> 0644** (B-01) | **haelt teilweise** |
| R56-08 (t8) | `_atomic.py:24-41` `atomic_write_json` Modus-Erhalt via `fchmod` | Bestehende 0640-Datei -> nach Write 0640, Inhalt neu, kein `.tmp`; neue Datei 0600 | **haelt** |
| R56-09 (t8) | `projects_cleanup.py:170-185` `-wal`/`-shm` mitnehmen | Eigene Junk-Symidx + `search_<h>.db` + `-wal` + `-shm`: Dry-Run listet alle 4, `bytes` 151 = erwartet 151; Loeschen `deleted=4`, alle 4 weg; gesunder Symidx + `-wal` bleiben unberuehrt (`deleted=0`) | **haelt** |
| R56-10 (t9) | `bughunt/tools/session.py:819-903,943-966` Symlink-Guard vor `resolve()` + atomarer Write | Echte Bughunt-Session (eigenes `BUGHUNT_DATA_DIR`): Symlink-Datei im `EXPORTS_DIR` und Symlink-Unterverzeichnis -> `status error` „output darf kein Symlink sein“, Opfer `VICTIM` intakt, Ziel nicht angelegt; normaler Export `ok`, Inhalt `# Bug-Hunt Report`, keine `.tmp`, bestehender Modus 0640 bleibt | **haelt** |
| R56-11 (t5) | `tools/overview.py:95-99,416-432` + `tools/search_extractor.py:467-470,1026-1030` CR-only | Eigene CR-only vs LF-Datei: `code_overview` beide `total_lines=6`, Symbole `[('a',1,2),('b',4,5)]`; `code_search` Query `function_definition`: Zeilen `[1,1,4,4]` in CR und LF | **haelt** (Restluecken s. Abschnitt 2) |
| R56-12 (t14) | `tools/symbols.py:441-446` / `symbols_extractor.py:780-786` `hit_limit` nur bei echtem Cut | 2 Dateien x 5 Funktionen: `max_results=10` -> `ok`, kein `scan_truncated`, `total_symbols=10`; `9` -> `partial`, `scan_truncated=true`; `11` -> `ok` | **haelt** |
| R56-13 (t14) | `tools/search_extractor.py:716-758` Text-Fallback `.c/.h/.antt` | Nur `main.c` mit `foobar`: `code_search pattern=foobar` -> `mode=text-search`, Treffer in `main.c`; nur `defs.h` mit `wizard_value` -> Treffer; `README.md` + `main.c` -> `wizard` findet `README.md` | **haelt** |
| R56-14 (t14) | `tools/search_extractor.py:836-851,1052-1057` `files_scanned` zaehlt auch 0-Treffer-Dateien | 3 `.py`-Dateien: Muster `alpha` (1 Treffer) `files_scanned=3`; `zzz_nomatch` (0 Treffer) `files_scanned=3` | **haelt** |
| R56-15 (t15) | `hooks.py:1430-1450` `_is_real_read_range` + `policy.py:172-179` | Eigene 200-Zeilen-Quelle, `decide_read`-Matrix: `{}`/`offset=1`/`limit=100000`/`limit=2000`/`offset="0"`/`offset=-5`/`limit=True` -> `overview`; `limit=120`/`limit=1999`/`offset=1&limit=50` -> `passthrough`. Guards: `offset=1` blockt, kleines Fenster frei, `limit=100000` blockt | **haelt** |
| R56-16 (t15) | `hooks.py:1590-1609,1726-1733` + `policy.py:463-468` `_dir_has_source_near` | Root `r5616/src/app.py` + `src/data.json`, `search_files(pattern="detect_language", path=root)`: Hook `block`, `policy.decide_search="code_search"` | **haelt** |
| R56-17 (t14) | `tools/search_extractor.py:739-758` Lookahead bei Text-Fallback | `note.md` mit einem Treffer, `max_results=1` -> `match_count=1, truncated=false`; mit zwei Treffern -> `match_count=1, truncated=true` | **haelt** |
| R56-18 (t15) | `hooks.py:3249-3268` Nudge ignoriert fehlgeschlagene Ziele | Fehlendes `read_file`-Ziel 4x `result="Error: no such file"` -> `streak=0`, kein Pending; fehlendes `patch`-Ziel 3x -> kein Pending; bestehende Datei 3x normal gelesen -> Pending mit Pfad; **Inhalt mit Wort `error` wird ebenfalls verworfen** (B-04) | **haelt teilweise** |
| R56-19 (t15) | `hooks.py:1717-1719` search_files-Guard laesst `file_glob` durch | Dir mit `app.py` + `data.json`: `file_glob="*.json"` und `*.md` -> Hook `None` (kein Block); ohne `file_glob` blockt derselbe Aufruf | **haelt** |
| R56-20 (t10) | `__init__.py:1027-1095` `eager_tools` gegen aktive Flaeche | Default: `CODE_INTEL_EAGER_TOOLS=code_lsp` -> Default 4; gemischt `code_lsp,code_capsule,bughunt,bug_hunt_start` -> `('code_capsule','bug_hunt_start')`; `code_search,code_capsule` -> akzeptiert; `_eager_universe()` 79 == tatsaechlich registrierte 79 (Default), enthaelt kein `code_lsp`; Dispatcher: `code_lsp,code_capsule` -> `('code_lsp',)` | **haelt** |
| R56-21 (t2) | `namespaces.py:1433-1445`, `_legacy_facade.py:337-357` `format`-Alias | Dispatcher `code_graph op=dependency_graph format=text|panel|human` -> Text `graph LR` (kein Fehler); `call_hierarchy format=text` ok, `format=mermaid` -> error eigene Liste `json, tree`; `dependency_graph format=svg` -> error; Legacy `code_dependency_graph format=text|panel|mermaid` ok, `code_symbols format=json` ok | **haelt** |
| R56-22 (t11) | `scripts/debug_all_ops.py:73-111,320-395,431-466` Bughunt-Flow, `DIR_OPS`, `format` | Import: `DIR_OPS` enthaelt `ui_gap/repo_map/framework`, kein globales `format` in `FIELD_DEFAULTS`, `dependency_graph` Override `{format:mermaid,direction:TD}`, `build_args(repo_map)`=Plugin-Dir und `build_args(call_hierarchy)` ohne `format`; echter Lauf `--only bughunt --mode namespace --out …`: 14/14 Ops `ok`, 7,6 s, Report 14 Ops, `semantisch_auffaellig=1` (nur `bughunt.report` `None-Felder: closed_at`) | **haelt** |
| R56-23 (t2) | `namespaces.py:377-395` `_param_meta` kein Format-Union | `build_tool_specs` `code_graph`-Property `format`: kein `enum`, Description „op-eigenes format; Werte je Op: op=help query=<op>“; Einzel-Op-Gruppe behaelt Enum (Test-Fixture in `test_r56_format_alias.py`) | **haelt** |
| R56-24 (t13) | `__init__.py:605-612` + `_legacy_facade.py:319-324` Bughunt-Einzeltools durch Fassade | `bug_hunt_pattern {action:list}` ueber registrierten Legacy-Handler: 7768 B <= 8192, `status=partial`, `truncated={dropped:30,of:67}`; `bug_hunt_start {project:"   "}` -> `error: requires project (missing_field)`; `bug_hunt_list {session_id: …}` (Alias) `ok`; `severity="P9"` -> `error` mit `valid: P0…P4, INFO` | **haelt** |
| R56-25 (t16) | `lsp/extra/completion.py:69-81,130,151,162,186` `_char_fields` | Eigene Fake-Bridge am echten `code_lsp op=completion`: `completion()` liefert `None` ohne Failure -> `ok, character=1, character_defaulted=true`; `{"items":[]}` -> gleich; `None` + `last_failure(kind=timeout)` -> gleich; mit Item + `character=3` -> `character=3, character_defaulted=false` | **haelt** |
| R56-26 (t12) | `_limits.py:325-348` `export`-`of`/`dropped` ueber Geschwisterlisten | Eigene Nutzlast `symbols_by_file {large.py:150, small.py:7}`, `total=157`, `cap_output(limit=900)`: `truncated.of=157`, `dropped=133`, geliefert 24, `by_path.large.py={dropped:127,of:150}`, `small.py={dropped:6,of:7}` | **haelt** |
| R56-27 (t12) | `_limits.py:212-218,263-274,463-470` Randwerte `max_items`/Budget | `max_items=-1`, 60 Items -> `items=[]`, `dropped=60, of=60`; Matrix limit `0/1/10/100/255/256/8192/-1` x max_items `0/1/-1/None`: alle JSON parsebar, `dropped<=of`, `>=0`; fuer `limit>=256` immer `len<=limit`. Kleine Limits: 0->35 B, 10->35 B, 100->94 B, 255->182 B (minimaler Stub, vgl. Testgrenze >=256) | **haelt** |
| R56-28 (t13) | `plugin.yaml` Hooks/Kommentar/Version | YAML: `hooks` == `provides_hooks`, 7 Eintraege; Kommentar nennt „Default-Betrieb (seit 0.6.176) ist die Einzeltool-Flaeche“ und `CODE_INTEL_NAMESPACES=1`, nicht mehr die alte Dispatcher-Aussage; `version: 0.6.177` | **haelt** |
| R56-29 (t16) | `_limits.directory_message` in LSP-Datei-Ops/Heuristik + „is a directory“ | Definition, References, Implementierungen, Type-Definition, Completion, Prepare-Rename -> `error … is a directory, not a file`; Heuristik-Fallbacks Definition/References ebenso; `capsule`/`explain` weiter `error` mit `not_regular`-Text (bewusster Backlog); **Hover, Document-Symbols, Highlight, Signatures, Type-Hierarchy weiter falsch** (B-02) | **haelt teilweise** |
| R56-30 (t10) | `__init__.py:717-755` Steering-Text dynamisch | Default: `Always loaded (direct): code_search (text/AST search), code_symbols, code_overview, code_diagnostics`, `~75 more code tools`; Setting `code_search,code_capsule` -> `code_search, code_capsule`, `~77 more`, `code_symbols` nicht im Eager-Teil; **Doppelte** `code_search,code_search` -> doppelter Name und `~77` statt `~78` (B-03) | **haelt teilweise** |
| R56-31 (t16) | `namespaces.py:1273-1289` `context_lines >= 0`, `character >= 1` | Dispatcher `code_edit op=refactor context_lines=-1` -> error; `code_git op=git_diff_file context_lines=-1` -> error; `code_graph op=blast_radius character=-1` -> error; `diagram_symbol character=0` -> error; `blast_radius character=1` ok; `context_lines=0` ok; Legacy `code_blast_radius character=-1` -> error | **haelt** |
| R56-32 (t1, nicht im CHANGELOG) | `hooks.py:2898-2917,2820-2838` Legacy-Toolnamen im Commit-Gate + erledigt-Tags | Eigener Git-Repo mit geaenderter `a.py`: ohne Review `on_commit_gate` blockt; `usage.on_post_tool_call(tool_name="code_diff_analysis", session_id=…)` -> `session_ops={"code_diff_analysis"}`, Gate frei; Dispatcher `code_review:diff_analysis` -> frei; `_commit_gate_message_for` markiert `code_security_scan` und `code_unused_finder` mit `[erledigt]` | **haelt** |

**Bilanz Fixwelle 0.6.177: 32 gepruefte Fixpunkte (31 im CHANGELOG + R56-32 im selben
Commit): 28 halten / 4 halten nur teilweise (R56-07, R56-18, R56-29, R56-30) / 0 halten nicht.**
Die 4 Restluecken sind eigene neue Befunde B-01..B-04.

## 2. Bekannte offene Punkte (nicht als neuer Befund gezaehlt)

| Punkt | Status auf 0.6.177 | Beleg |
|---|---|---|
| R56-32 Commit-Gate Session-Ops (Legacy-Toolnamen) | **erledigt/verifiziert** | End-to-End oben; Code + `test_r56_guards_legacy_syntax.py`; Hinweis: CHANGELOG/Release-Liste fuehren R56-32 nicht (31 statt 32) |
| R56-11-Reste CR-Normalisierung in `type_hierarchy.py`, `complexity.py`, `unused.py`, `duplicates_extractor.py`, `search_by_error.py`, `impact.py`, `metrics.py` | **weiter offen** | Keine der 7 Dateien enthaelt `normalise_parser_source`; Verhalten mit CR-only vs LF: `complexity` `alpha` total 1 (CR) vs 2 (LF); `unused_finder` Import auf Zeile 3 -> CR `line=1`, LF `line=3`; `search_by_error` `raise ValueError` Zeile 6 -> CR `line=1`, LF `line=6` (`probe_open.py`) |
| `capsule`/`explain` auf Verzeichnis -> status error `not_regular` | **weiter offen (dokumentierter Backlog)** | `code_capsule(path=dir)`/`code_explain(path=dir)` -> `status=error`, Fehlertext `not_regular`/„not a regular file“ (R56-29-Grenze im CHANGELOG) |
| `scripts/version_check.py` prueft `dashboard/manifest.json` nicht | **weiter offen** | Kopie des Baums in `vc_repo` mit `manifest.json` version `9.9.9` (Drift) -> Skript meldet `0.6.177 konsistent in CHANGELOG.md, VERSION, plugin.yaml, pyproject.toml`, rc=0 (`probe_open.py`) |
| `CODE_INTEL_POLICY=0` als Kommando-Praefix wirkt nicht | **weiter offen** | `on_commit_gate(command="CODE_INTEL_POLICY=0 git -C <repo> commit -m prefix")` -> blockt; nur Env `CODE_INTEL_POLICY=0` -> Gate frei (`probe_open.py`) |
| Commit-Gate sieht Session-Ops nicht, wenn `code_*` via `tool_call` in anderem Prozess laufen (`usage._SESSION_OPS` prozesslokal) | **weiter offen** | Kindprozess `usage.on_post_tool_call(code_diff_analysis, session_id='s-cross')`, Elternprozess: `_session_code_review_seen('s-cross')=False`, Gate blockt trotz Review im Kind (`probe_open.py`) |
| `tests/test_lsp_gaps.py::test_no_completions` integration-Markierung | **weiter offen (Test, nicht Produktcode)** | Datei Zeile 120-121 `@pytest.mark.integration`; Lauf ohne Markerfilter `-o addopts=""` -> `TypeError: Object of type MagicMock is not JSON serializable` (`bridge.last_failure()` MagicMock); mit `-m 'not integration'` deselected (rc=5) |
| Altbestand R54/R55 (Stichprobe 6 von 27 offenen P3) | **5 reproduziert, 1 geheilt** | `probe_open.py`/`probe_backlog2.py`: R54-19 gequoteter Pfad (`grep -n alpha '<pfad>'`) **blockt jetzt** (geheilt); R54-21 `include_extensions=[]` -> `mod.py` statt leer (Defaults), `['.md']` -> `doc.md` (offen); R54-30 `find kind=function` -> `code_find does not accept kind`, `ignored_fields=['kind']` (offen); R54-33 `ui_gap` auf Datei -> `Path not found` (offen); R55-15 `symbols pattern=alpha` bei 4 Symbolen -> `partial, total_symbols=4, symbol_count=1, truncated {dropped:3,of:4}` (offen); R55-16 `framework categories=[]`/`["","  "]` -> dieselben Frameworks `fastapi/python/bash` wie ohne Filter (offen) |

## 3. Rueckfallpfade der 0.6.176-Vertraege (ohne neuen Befund, ausser B-01..B-04)

- **Tool-Surface-Flip/Eager-Schnitt:** 0.6.176-Vertrag haelt: Default-Registrierung hat 79
  Tools, `_eager_universe()` deckt sich exakt mit der Registrierung; `eager_tools` filtert
  Dispatcher-Namen im Default weg und Legacy-Namen im Dispatcher-Modus weg; Setting bleibt
  CSV-Ersatz fuer den Modus-Default (siehe B-03 fuer Doppelte).
- **Steering-Text:** Default nennt die wirksamen 4 Eager-Tools + `~75 more`; eigenes Setting
  `code_search,code_capsule` -> `~77 more` und keine `code_symbols` im Direkt-Teil; Liste der
  Deferred-Namen (code_references … bug_hunt_start) unveraendert. Randfall B-03.
- **health_check modusabhaengig:** Default prueft 4 Eager-Tools, Dispatcher prueft 7
  Dispatcher, falsche Flaeche meldet `critical MISSING TOOLS`; `CODE_INTEL_PLUGIN_DIR`
  ueberschreibt den Plugin-Pfad.
- **plugin.yaml-Text:** 7 Hooks == `provides_hooks`; Kommentar beschreibt Default als
  Einzeltool-Flaeche mit 79 Tools/4 eager und `CODE_INTEL_NAMESPACES=1` fuer Dispatcher;
  `version: 0.6.177`; `dashboard/manifest.json` ebenfalls 0.6.177 (nur `version_check.py`
  ignoriert sie).
- **Guard-/Ersatztexte:** Default- und Dispatcher-Variante aus `_hints.call_hint` konsistent;
  jeder im Legacy-Menue genannte `code_*`-Name existiert in der Default-Registrierung.
  Commit-Gate/Policy/read_file-/search_files-/terminal-Guard geprueft.
- **LSP-Verzeichnis-Verhalten:** gepatchte Datei-Ops melden „is a directory, not a file“;
  `code_search` (Verzeichnis-Op) weiter erlaubt; `workspace_symbols` arbeitet auf Ordner
  (`ast_fallback`); Restflaeche siehe B-02.
- **`_limits`-Rueckfall:** `cap_output` 32 Randkombinationen parsebar, `dropped<=of`;
  `limit<256` liefert den minimalen JSON-Stub (35/35/94/182 B fuer 0/10/100/255) — das
  Limit ist dort technisch nicht unterschreitbar, kein neuer Befund (Tests grenzen auf
  `limit>=256` ab).
- **`debug_all_ops`:** Namespace-Lauf deckt 14 Bughunt-Ops ab; `--mode handler --only
  bughunt` meldet „bughunt-Dispatcher fehlt im Katalog“ und prueft 0 Ops (sichtbare
  Warnung, kein stiller Fehler; Randnotiz).

## 4. Neue Befunde Achse B

### R57-B-01 — P3 — R56-07 haelt nur unter gleicher umask: `_write_fallback` verliert Gruppenrechte (0664 -> 0644 bei umask 022)

- **Ort:** `projects_bridge.py:410-416` (`mode = path.stat().st_mode & 0o777`;
  `os.open(tmp, O_WRONLY|O_CREAT|O_EXCL, mode)`). Kein `os.fchmod(fd, mode)` nach dem Open.
- **Root-Cause:** `os.open`-Modus wird von der Prozess-umask maskiert (Kommentar Zeile 411
  nennt es, behebt es aber nicht). Bei Default-umask 002 faellt es nicht auf; unter umask 022
  (systemd/Dienste/CI) verliert eine bestehende 0664-Datei das Gruppen-Schreibrecht und wird
  0644. `atomic_write_json` und `bug_hunt_export` nutzen dagegen `fchmod` und erhalten den
  Modus exakt.
- **Repro:** `probe_t7_t9.py` (Abschnitt `R57.mode_0664_umask022`): Store anlegen, `chmod
  0o664`, `os.umask(0o022)`, `use_project("gammaprobe")`, danach `stat().st_mode & 0o777`.
- **Beleg (Ist):** `got=0o644 expected=0o664`; unter umask 002 bestanden `new_0600` und
  `existing_0640`.
- **Fix-Vorschlag:** nach `os.open` `os.fchmod(fd, mode)` (bzw. `mode | 0o600` fuer Neuanlage)
  aufrufen, wie in `_atomic.py`/`bug_hunt_export`; zusaetzlich Test mit
  `umask 0o022` + `chmod 0o664`.
- **Status:** REPRODUCED.

### R57-B-02 — P3 — R56-29 unvollstaendig: `hover`/`document_symbols`/`highlight`/`signatures`/`type_hierarchy` melden auf Verzeichnissen weiter Sprachfehler bzw. `status ok` + leer

- **Ort:** `lsp/tools_handler.py:1323-1325` (`code_hover_tool`: „Could not auto-detect
  language“), `lsp/tools_core.py:350-352` (`code_document_symbols_tool`: „Could not
  auto-detect language“), `lsp/tools_core.py:176,238-246` (`code_highlight_tool`: kein
  `lang` -> `fmt_ok(method=none, highlights=[])` ohne Verzeichnispruefung),
  `lsp/extra/signatures.py:61-65` (`code_signatures_tool`: „Cannot detect language for
  <dir>“), `lsp/tools_core.py:965-967` (`code_type_hierarchy_tool`: „Could not auto-detect
  language for <dir>“); `code_diagnostics` meldet auf Verzeichnis `error: cannot read …` mit
  `warning: not a regular file` (falscher Grund).
- **Root-Cause:** R56-29 hat `directory_message` nur in `lsp/extra/completion.py` und
  `lsp/extra/definition.py` sowie in den Heuristik-Fallbacks von Definition/References
  eingebaut; die uebrigen Datei-Ops in `lsp/tools_core.py`, `lsp/tools_handler.py` und
  `lsp/extra/signatures.py` pruefen `Path(path).is_dir()` nie. `highlight` behandelt
  fehlende Sprache als legitimen `ok`-Leerfall.
- **Repro:** `probe_dir_ops.py` (Dispatcher `code_lsp` mit `path=<dir>`), `probe_dir_ops2.py`
  (Default-Legacy-Tools `code_hover`, `code_document_symbols`, `code_highlight`,
  `code_signatures`, `code_type_hierarchy`, `code_diagnostics` mit `path=<dir>`).
- **Beleg (Ist):**
  - `code_lsp op=hover` -> `{"status":"error","error":"Could not auto-detect language",…}`
  - `code_lsp op=document_symbols` -> `{"status":"error","error":"Could not auto-detect language",…}`
  - `code_lsp op=signatures` -> `error: "Cannot detect language for …/dirprobe"`
  - `code_lsp op=type_hierarchy` -> `error: "Could not auto-detect language for dirprobe"`
  - `code_lsp op=highlight` -> `{"status":"ok","method":"none","highlight_count":0,"highlights":[],"note":"documentHighlight requires LSP — no AST fallback available"}`
  - gepatchte Ops derselben Fixture (`definition`/`references`/`completion`/`type_definition`/`prepare_rename`) -> korrekt `… is a directory, not a file`.
- **Fix-Vorschlag:** zentrale Verzeichnispruefung `directory_message(str(target))` vor der
  Sprach-/Bridge-Pruefung in `code_hover_tool`, `code_document_symbols_tool`,
  `code_highlight_tool`, `code_signatures_tool`, `code_type_hierarchy_tool` (und
  `code_diagnostics`); `highlight` darf fuer Verzeichnisse nicht in den `ok`-Leerpfad laufen.
  Test: alle Datei-Ops des `code_lsp`-Dispatchers gegen ein Verzeichnis -> `error
  is a directory, not a file`; Directory-Ops (`workspace_symbols`, `overview`, `search`)
  bleiben erlaubt.
- **Status:** REPRODUCED.

### R57-B-03 — P3 — R56-30-Randfall: doppelte `eager_tools`-Eintraege werden nicht dedupliziert (Steering-Text doppelt, Deferred-Zahl falsch)

- **Ort:** `__init__.py:1092-1095` (`valid = tuple(name for name in names if name in
  universe)` — keine Deduplizierung); `__init__.py:733` (`deferred = max(total - len(eager), 0)`).
- **Root-Cause:** Ein Setting `eager_tools="code_search,code_search"` erzeugt ein Tupel mit
  Duplikat; die Steering-Sektion listet `code_search` zweimal und zieht die Deferred-Zahl
  um 1 zu niedrig (`~77` statt `~78`). `_eager_universe()`/`_eager_tools()` sonst korrekt.
- **Repro:** `probe_t10_t13.py` (`R57.steering_duplicate_eager`):
  `CODE_INTEL_EAGER_TOOLS=code_search,code_search`, dann
  `code_intel._deferred_steering_text("standing-facts.md")`.
- **Beleg (Ist):** `Always loaded (direct): \`code_search\` (text/AST search), \`code_search\`
  (text/AST search).` und `~77 more code tools are deferred`; erwartet ein Eintrag und
  `~78` (79 - 1).
- **Fix-Vorschlag:** in `_eager_tools` Reihenfolge erhalten, aber deduplizieren
  (`dict.fromkeys(...)`), und `deferred = max(total - len(eager), 0)` mit der deduplizierten
  Liste bilden; Test mit doppeltem/mehrfachem Setting.
- **Status:** REPRODUCED.

### R57-B-04 — P3 — R56-18-Filter verwechselt Inhalt mit Fehler: erfolgreiche `read_file`-Ergebnisse mit „error“/„not found“ in den ersten 300 Zeichen werden nie gezaehlt

- **Ort:** `hooks.py:3255-3266` (`head = result_text[:300].lower(); failed = "error" in head
  or "no such file" in head or "not found" in head …`).
- **Root-Cause:** Der R56-18-Filter prueft nur Substrings im Ergebnis-Text, ohne den
  Hermes-Fehlervertrag (`status`/`error_type`/`is_error`) oder eine Fehlerpraefix-Grenze zu
  verwenden. Jeder erfolgreiche `read_file`/`patch`-Inhalt, dessen erste 300 Zeichen das
  Wort `error` (oder `not found`/`does not exist`) enthalten — z.B. Code mit
  `error_count = 1` — wird als fehlgeschlagen verworfen; Streak bleibt 0, Nudge feuert nie.
- **Repro:** `probe_t14_t16.py` (`R57.nudge_content_with_error_word`): Datei
  `errfile.py` mit `error_count = 1` anlegen, 3x
  `hooks.on_nudge_post_tool_call(tool_name="read_file", args={"path": str(errfile)},
  result="1|error_count = 1\n2|x = 1", session_id="s-errword")`.
- **Beleg (Ist):** `_NUDGE_STATE['s-errword']` ohne `pending`, `streak=0`; Kontrolle:
  gleiche Datei ohne das Wort `error` 3x gelesen -> `pending=True`, `last_path` gesetzt.
- **Fix-Vorschlag:** Fehler nur am Anfang/Format erkennen (z.B. `result_text.lstrip()` beginnt
  mit `Error:`/`error:`/`status: error`/`is_error`, oder besser die strukturierten
  Fehlerfelder aus `kwargs` wie `usage._is_error` nutzen); Inhalt nicht per Substring
  scannen. Test: erfolgreicher Read mit `error` im Inhalt zaehlt, `Error: no such file`
  zaehlt nicht.
- **Status:** REPRODUCED.

## Bilanz Achse B

- **Fixwelle 0.6.177:** 32 gepruefte Fixpunkte (31 CHANGELOG + R56-32): **28 halten,
  4 halten teilweise (R56-07, R56-18, R56-29, R56-30), 0 halten nicht.**
- **Bekannte offene Punkte:** R56-32 verifiziert erledigt; R56-11-Reste, capsule/explain-
  Verzeichnis, `version_check.py`/manifest, `CODE_INTEL_POLICY=0`-Praefix, Cross-Prozess-
  Session-Ops und `test_no_completions`-Marker **weiter offen**; Altbestand-Stichprobe 6:
  5 reproduziert, 1 geheilt (R54-19).
- **Neue Rohbefunde Achse B: 4; unique (Titel-Dedupe): 4** — R57-B-01..R57-B-04, alle P3,
  keine P1/P2, kein Codebruch. Alle mit eigenem Fixture und exakter Ist-Ausgabe.
