# Runde 53 — Achse C (Grenzargumente) — code_intel 0.6.135

Repo: `/home/jo/dev/plugins/code_intel` (HEAD `45daec8`, Arbeitsbaum sauber)
Harness: Frischprozess je Probe, `env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <skript>`, `_fmt.set_output_mode("json")`.
Fixture: `~/.hermes/cache/scratch/r53-code_intel/lane-c/fixture/` (git-Repo, `sample.py`, `big.py` 400 Symbole, `dup.py`/`dup_big.py`, `todos.py`/`todos_big.py`, `sec.py`, `unused.py`, `empty.py`, `whitespace.py`, `fake.py`, `binary.py`, `noperm.py` chmod 000, Symlinks, tiefe Pfade).
Probe-Skripte (ohne `.py`): `probe_validation`, `probe_counters`, `probe_paths`, `probe_edges_full`, `probe_panel`, `probe_counters2`, `probe_legacy`, `probe_special`, `probe_target`, `probe_lines`, `probe_misc`, `probe_blame` unter `~/.hermes/cache/scratch/r53-code_intel/lane-c/`.

---

### R53-C01 | P1 | Legacy-Fassade: ungültiger Enum-Wert (`kind="banana"`) liefert status ok + 0 Symbole mit falscher Leer-Diagnose
Datei:Zeile: `tools/symbols_extractor.py:180,256`; `_legacy_facade.py:225-250`; Validierung nur in `namespaces.py:699-777`
Root-Cause: Die Enum-/Typprüfung aus `_validate_params` sitzt nur im Namespace-Dispatcher. Im Legacy-Pfad (`CODE_INTEL_NAMESPACES=0` oder direkter Handler) filtert `kind_filter` gegen `kind`; ein unbekannter Wert filtert alles weg, danach greift die pauschale Meldung „No symbols found. File may be empty or language not supported." — die Datei hat 7 Symbole.
Repro: `probe_legacy` → `legacy_kind_bogus`: `code_symbols path=fixture/sample.py kind="banana"` → `{"status":"ok","symbol_count":0,"symbols":[],"message":"No symbols found. File may be empty or language not supported."}`.
Fix-Vorschlag: Schema-Enum/Typ auch in `legacy_facade` prüfen (gemeinsame Funktion mit `_validate_params`), und bei gesetztem `kind`/`pattern` ohne Treffer die Filter-Meldung aus `tools/symbols.py:185-190` verwenden.

### R53-C02 | P1 | `code_search op=search`: Query mit führendem `[`/`{` wird als Fehler-Payload fehlgedeutet → status ok mit rohem Query-Text
Datei:Zeile: `tools/search_extractor.py:132-147` (`_looks_like_error_payload`), Aufrufe `:271`, `:515`, `:668`; Wrapping `namespaces.py:1139-1140`
Root-Cause: `_looks_like_error_payload` hält jeden String, der mit `{` oder `[` beginnt, für JSON-Fehler. `query="["` (oder `"{foo"`) ist aber eine legitime Text-Suchanfrage. `_code_search_single_file` gibt dann den rohen Query-String zurück; der Dispatcher wertet ihn als Nicht-JSON und baut daraus `{"status":"ok","op":"search","text":"["}`.
Repro: `probe_target` → `search_bracket_file`: `code_search op=search path=fixture/sample.py query="["` → 45 Bytes `{"status":"ok","op":"search","text":"["}`; kein `match_count`, keine `results`, keine Warnung. `query="[a]"` identisch.
Fix-Vorschlag: `_looks_like_error_payload` nur auf echte `fmt_err`-Payloads (JSON-Objekt mit `status=="error"`/`error`-Feld) oder eine explizite `fmt_err`-Markierung prüfen lassen; rohe Query-Strings nie als Handler-Ergebnis zurückgeben.

### R53-C03 | P1 | `todo_finder`: `include_patterns` unvalidiert — ungültige Regexe melden status ok „keine TODOs", leeres Muster erzeugt 1889 Treffer
Datei:Zeile: `tools/git.py:85-90`, `:140-148`, `:165-170`, `:180-184`
Root-Cause: Muster werden per `re.escape` in eine `git grep -E`-Alternation gebaut, aber nie als Regex/Liste validiert. `include_patterns=["[z-a]"]` lässt `git grep` mit Returncode 2 scheitern; Zeile 165 behandelt **jeden** Returncode != 0 wie „nichts gefunden" (`status ok`, `total=0`, „No TODO/FIXME/HACK comments found"). `include_patterns=["("]` liefert 519 `raw_hits`, die `_match_marker` mit `\b...\b` um ein Nicht-Wortzeichen alle verwirft (`total=0`, `filtered_out=519`). `include_patterns=[""]` erzeugt `\b()\b` und 1889 Treffer. `include_patterns=[]`/`include_extensions=[]` fallen still auf Defaults zurück (`or _TODO_PATTERNS`) statt „leere Auswahl" zu melden.
Repro: `probe_special`/`probe_target` → `todo_bad_regex2`: `{"status":"ok","total":0,"message":"No TODO/FIXME/HACK comments found"}`; `todo_bad_regex`: `{"status":"ok","total":0,"raw_hits":519,"filtered_out":519,"findings":[]}`; `todo_pattern_empty_str`: `total=1889`.
Fix-Vorschlag: `result.returncode not in (0,1)` als Fehler mit stderr melden; Muster vorab mit `re.compile` validieren (leere Strings ablehnen); `_match_marker` ohne Wortgrenzen für Nicht-Wort-Muster; explizit zwischen „leer = keine Muster" und „None = Default" unterscheiden.

### R53-C04 | P2 | `timeout=0` bricht `duplicates` und `search_by_error` sofort ab, obwohl die Fehlermeldung „0 disables the time budget" verspricht
Datei:Zeile: `tools/duplicates_extractor.py:220` und `:490-493`; `tools/search_by_error.py:163-166` und `:228`
Root-Cause: Die Handler lehnen negative Werte mit dem Text „0 disables the time budget" ab, prüfen aber in der Schleife `time.time() - start_time > timeout` ohne `timeout > 0`-Guard. Bei `timeout=0` ist die Bedingung sofort Wahr → 0 Dateien, `timed_out=true`. `unused.py:569,603` macht es richtig (`deadline = ... if timeout else 0.0`).
Repro: `probe_edges_full` → `dup_timeout0`: `{"status":"partial","timed_out":true,"total_functions":0,"files_scanned":0,"warning":"Zeitbudget (0s) vor dem Sammeln genuegender Funktionen ueberschritten …"}`; `sbe_timeout0`: `files_scanned:0`, `timed_out:true`, `status:partial`.
Fix-Vorschlag: `if timeout and time.time() - start_time > timeout:` (und `remaining = max(1.0, ...)` nur bei `timeout > 0`), oder 0 als ungültig ablehnen und den Fehlertext korrigieren.

### R53-C05 | P2 | `path_problem` lehnt Symlink auf Verzeichnis für ALLE Ops ab — auch für Directory-Scan-Ops
Datei:Zeile: `_legacy_facade.py:77-84`
Root-Cause: `path_problem` sitzt vor jedem Handler (Dispatcher und Legacy) und wirft bei `target.is_symlink() and target.is_dir()` „is a symlink to a directory, not a file." Auch `search`, `overview`, `metrics`, `dependency_graph`, `duplicates`, `unused_finder`, `security_scan`, `index`, `workspace_summary`, `export` etc., die Verzeichnisse legitimerweise scannen, werden abgewiesen.
Repro: `probe_paths` → alle 43 getesteten Ops mit `path=fixture/sym_dir`: `{"status":"error","error":"code_search: op 'search': …/sym_dir is a symlink to a directory, not a file."}`; 43/43 Error.
Fix-Vorschlag: Die Symlink-Verzeichnis-Ablehnung nur für Datei-Ops verwenden (Schema/Op-Flag) oder dem Handler überlassen; Directory-Ops sollten den Symlink auflösen oder als Verzeichnis akzeptieren.

### R53-C06 | P2 | `references max_results` wird im AST/Text-Fallback ignoriert
Datei:Zeile: `lsp/tools_core.py:470-476` (nur LSP-Zweig), `:521-527` (Fallback ohne `max_results`); `lsp/heuristics.py:343-410`
Root-Cause: `max_results` wird nur im erfolgreichen LSP-Zweig auf `refs` angewendet. Der Fallback `_ast_fallback_references` bekommt weder `max_results` noch `truncated`/`total_references` und gibt alle `rg`-Treffer zurück.
Repro: `probe_counters` → `references max_results=1`: `{"status":"ok","method":"fallback_text","reference_count":3,"references":[3 Einträge]}`; `max_results=0/1/2/5/10^9` alle mit 3 Einträgen, kein `truncated`.
Fix-Vorschlag: `max_results` an `_ast_fallback_references` durchreichen, dort `refs[:max_results]` schneiden und `total_references`/`truncated` wie im LSP-Zweig setzen.

### R53-C07 | P2 | `workspace_symbols`: `total_returned` und `total_found` after Output-Kappung falsch
Datei:Zeile: `lsp/tools_handler.py:355-370`, `:506-508`, `:529`; `namespaces.py:378-488` (`_reconcile_count` kennt `total_returned`/`total_found` nicht)
Root-Cause: `total_returned` wird vor `cap_output` auf `len(symbols)` (400) gesetzt. Danach kürzt `cap_output` `symbols` auf 30 und ergänzt `truncated.dropped=370/of=400`, aber `total_returned` bleibt 400. `total_found` ist im AST-Fallback nur `collect_cap` (`max(max_results*4,200)`), nicht die echte Gesamtzahl: bei `max_results=1` meldet es 200 statt 400.
Repro: `probe_counters2`/`probe2_out.json` → `workspace_symbols max_results=0`: `total_found:400`, `total_returned:400`, `symbols` len 30, `truncated:{dropped:370,of:400}`; `max_results=1`: `total_found:200`, `stopped_at_limit:false`, `files_scanned:1`, `symbols` len 1.
Fix-Vorschlag: `total_returned` nach dem Deckel neu setzen (oder in `_reconcile_count` um `total_returned` erweitern); `total_found` nur aus einem vollständigen Scan berichten, sonst `total_found_collected`/`total_found_complete:false`.

### R53-C08 | P2 | `search`: `match_count` ≠ Listenlänge nach Output-Kappung; `truncated.of` ist nur der max_results-Deckel; `max_results=0` behauptet „nicht gekappt"
Datei:Zeile: `tools/search_extractor.py:623-658` (`match_count=len(results)` vor Cap), `:238-243` (Note), `namespaces.py:449-459` (`_reconcile_count` korrigiert `match_count` nur für Refactor-`changes`, nicht für `results`)
Root-Cause: Nach `cap_output` bleiben z.B. 42 von 50 `results`, `match_count` bleibt 50; `truncated` entsteht erst durch `cap_output` mit `dropped=8/of=50` (of = max_results-Deckel, nicht 523 Vorkommen). Bei `max_results=0` wird `max_results_note` „diese Antwort ist nicht gekappt" gesetzt, obwohl der Output-Deckel die Liste von 523 auf 40 kürzt.
Repro: `probe_counters2` → `searchdir:return:max_results:None`: `match_count:50, results len 42, truncated:{dropped:8,of:50}`; `max_results:0`: `match_count:523, results len 40, truncated:{dropped:483,of:523}, max_results_note:"… nicht gekappt."`
Fix-Vorschlag: `match_count` nach dem Cap auf `len(results)` setzen und `match_count_before_truncation` analog `_reconcile_count`; bei `max_results=0` die Note nur ohne `truncated` setzen oder „nicht durch max_results gekappt" formulieren.

### R53-C09 | P2 | `overview` (Verzeichnis): `count`/`ok_count`/`failed_count` und `truncated.of`/`paths` widersprechen sich nach Kappung
Datei:Zeile: `tools/overview.py:320-328`; `namespaces.py:391-402` (`_reconcile_count` korrigiert nur `count`), `_limits.py:204-248` (`truncated` nimmt eine Liste mit größtem `total`)
Root-Cause: `files` wird von 16 auf 4 gekürzt; `_reconcile_count` setzt `count` auf 4 und `count_before_truncation` auf 16, lässt aber `ok_count=15`/`failed_count=1` stehen. `truncated.of=400/dropped=378` stammt aus der größten Liste (`files[].symbols`, 400), `paths` nennt zusätzlich `files` — für `files` fehlen die Zahlen (12 von 16 fehlen). Bei `max_files=2`: `count=1`, `ok_count=2`.
Repro: `probe_counters2` → `overview:max_files:None`: `count:4, ok_count:15, failed_count:1, len(files):4, count_before_truncation:16, truncated:{dropped:378,of:400,paths:["files","files.symbols"]}`; `max_files:2`: `count:1, ok_count:2, failed_count:0, skipped_by_limit:14`.
Fix-Vorschlag: `ok_count`/`failed_count` ebenfalls an die gelieferten `files` anpassen (plus `*_before_truncation`); `truncated` pro Liste mit `dropped/of/path` ausweisen statt eines Sammelblocks.

### R53-C10 | P2 | `git_blame`: `blamed_lines` bleibt Vor-Deckel-Zähler, `lines` ist gekappt
Datei:Zeile: `tools/blame.py:272-280`; `namespaces.py:378-488` (`_reconcile_count` kennt `blamed_lines` nicht)
Root-Cause: `blamed_lines = len(result)` wird vor `cap_output` gesetzt. `cap_output` kürzt die Liste `lines` (z.B. 50 → 31, `truncated.dropped=19/of=50`), `blamed_lines` bleibt 50 bzw. 200 bei `limit=0`.
Repro: `probe_blame` → default `git_blame line=8`: `blamed_lines:50, truncated:{dropped:19,of:50}` → `lines` nur 31; `limit=0`: `blamed_lines:200, truncated:{dropped:169,of:200}`.
Fix-Vorschlag: `blamed_lines` in `_reconcile_count` aufnehmen oder nach dem Cap setzen (`blamed_lines_before_truncation` erhalten).

### R53-C11 | P2 | `todo_finder`: stiller Pre-Cap bei `findings[:200]` und `grouped_by_file[:10]`; `total`/`truncated.of` passen nicht zusammen
Datei:Zeile: `tools/git.py:200-207`
Root-Cause: `total=len(findings)` (330), aber `findings` wird auf `[:200]` geschnitten, `grouped_by_file` je Datei auf `[:10]`. Danach kürzt `cap_output` die 200 weiter auf 58 und meldet `dropped=142, of=200`. Die 130 Treffer zwischen 330 und 200 tauchen in keiner Metadatenzahl auf; das zusätzliche Kürzen von `grouped_by_file` erzeugt nur den Pfad-Eintrag, keine Zahl.
Repro: `probe_counters2` → `todo_big` (`path=fixture/todos_big.py`): `total:330, findings len 58, truncated:{dropped:142,of:200}`.
Fix-Vorschlag: Nicht vorab auf 200 schneiden (oder `findings_dropped=len(findings)-200` und `truncated.of=total` melden); `grouped_by_file`-Kürzung separat ausweisen.

### R53-C12 | P2 | `batch_refactor` kappt `changes[:200]` still; `total_matches` 400 vs `changes` 26, `truncated.of` 200
Datei:Zeile: `tools/batch.py:1422-1424`; `namespaces.py:449-459` (kein `match_count`/`total_matches`-Abgleich für dieses Shape)
Root-Cause: `changes` wird auf 200 geschnitten, `total_matches` bleibt 400. `cap_output` kürzt danach 200 → 26 und meldet `dropped=174/of=200`; die restlichen 200 Changes sind nicht als fehlend ausgewiesen.
Repro: `probe_counters2` → `batch_refactor_match`: `total_matches:400, files_changed:1, changes len 26, truncated:{dropped:174,of:200}`.
Fix-Vorschlag: `changes_total`/`changes_before_truncation` ergänzen und `truncated.of=total_matches` oder Pre-Cap entfernen und `cap_output` den Schnitt machen lassen.

### R53-C13 | P2 | Legacy-Fassade kappt per `cap_output` ohne `_reconcile_count` → veraltete Zähler
Datei:Zeile: `_legacy_facade.py:258-261`; `namespaces.py:1153-1158` (Reconcile nur im Dispatcher)
Root-Cause: `legacy_facade` ruft `cap_output` direkt auf. Die Zählerkorrektur (`symbol_count`, `files_changed` etc.) sitzt aber nur im Namespace-Handler. Im Legacy-Pfad bleibt `symbol_count=400`, obwohl `symbols` auf 61 gekürzt wurde.
Repro: `probe_legacy` → `legacy_maxres_neg` (`code_symbols path=fixture/big.py max_results=-1`): `status:"ok", symbol_count:400, total_symbols:400, symbols len 61, truncated:{dropped:339,of:400}`.
Fix-Vorschlag: `_reconcile_count` aus `namespaces.py` in `_limits.py` verschieben und in der Legacy-Fassade nach `cap_output` genauso aufrufen.

### R53-C14 | P2 | Legacy-Fassade validiert Typen nicht: uncaught `TypeError` und stille Koerzierung
Datei:Zeile: `_legacy_facade.py:243-250` (keine Typprüfung, kein Exception-Catch), `tools/symbols_extractor.py:569`; `tools/blame.py:362-363` (`int()`-Cast); `lsp/tools_handler.py:449-453` (nicht-int `max_results` → 1e9)
Root-Cause: Der Dispatcher prüft Typen/Enum (`namespaces._validate_params`), die Legacy-Fassade nicht. `code_symbols max_results="5"` wirft `TypeError: '>' not supported between instances of 'str' and 'int'` aus dem Handler heraus (Traceback bricht den Prozess/Call ab); `True` wird als 1 akzeptiert, `-1` bedeutet still „unlimited"; `git_blame line=8.5/"8"/True` wird zu 8/8/1 ohne Fehler.
Repro: `probe_legacy` → `legacy_maxres_str` Traceback `tools/symbols_extractor.py:569`; `legacy_maxres_bool` (`True`): `symbol_count:1`; `probe_lines`/`probe10_out.txt`: `LEGACY_BLAME 8.5` → `line_requested:8`, `LEGACY_BLAME True` → `line_requested:1`, jeweils `status:"ok"`.
Fix-Vorschlag: In der Legacy-Fassade dieselbe Schema-Typprüfung wie `_validate_params` anwenden; Handler-Aufrufe in `try/except Exception` in JSON-Fehler wandeln; `git_blame`-Sonderfall nur für `line==0`, nicht für ungültige Typen/Bereiche.

### R53-C15 | P3 | `duplicates`: `max_files_reached: true` bei unlesbarer Datei trotz `max_files=200` und 16 Dateien; `truncated` überschrieben
Datei:Zeile: `tools/duplicates_extractor.py:437-444` (vergleicht `files_available > files_scanned`), `:213` (`files_available = len(source_files)`)
Root-Cause: `files_scanned` zählt nur erfolgreich gelesene Dateien; eine unlesbare Datei (`noperm.py`) macht `files_available > files_scanned` wahr. Dadurch wird `max_files_reached=True` gemeldet, obwohl gar kein max_files-Schnitt stattfand; die eigentliche Info „1 Datei unlesbar" steht separat in `file_errors`. Der von dort gesetzte `truncated`-Block (dropped 1 of 16) wird später von `cap_output` mit der Listenkappung überschrieben.
Repro: `probe_counters2` → `dupdir:max_files:None`: `files_available:16, files_scanned:15, max_files_reached:true, truncated:{dropped:62,of:112}, file_errors:1`.
Fix-Vorschlag: `max_files_reached` nur setzen, wenn die Quelldateiliste tatsächlich auf `max_files` gekürzt wurde (z.B. `files_available > len(source_files_after_slice)`); unlesbare Dateien ausschließlich über `file_errors`/`status=partial` melden.

### R53-C16 | P3 | `depth<0` wird nicht validiert; Semantik widersprüchlich, `blast_radius depth=-1` behauptet „depth 0"
Datei:Zeile: `namespaces.py:746-755` (Negative-Check nur `max_*`/`limit`/`max_results`/`top_n`); `tools/overview.py:181,228` (`depth>0` → -1 wie 0); `_import_graph.py:324` (`depth >= 0 and len(parts) > depth+1` → -1 = unbegrenzt); `tools/graph_analysis.py:61` (hot_paths lehnt <1 ab), `:239` dependency_graph prüft nicht; `tools/impact.py:498-502` (`if depth < 1` setzt Text „depth 0: …" auch für -1)
Root-Cause: Kein zentraler Bereichscheck für `depth`; die Handler interpretieren negativ unterschiedlich (overview = top-level, dependency_graph = unbegrenzt, hot_paths = Fehler). `depth_note` nennt fest „depth 0", auch wenn `depth=-1` durchgereicht wird.
Repro: `probe2_out.txt`: `dependency_graph depth=0` → `{"status":"ok","text":"graph LR"}` (keine Kante), `depth=-1` → `{"status":"ok","text":"graph LR\n    mod_b.py --> mod_a.py"}` (edge_count 1); `probe_edges_full` `br_depthneg`: `"depth":-1, "depth_note":"depth 0: nur direkte Aufrufer …"`.
Fix-Vorschlag: zentral `depth >= 0` bzw. `>= 1` je Schema prüfen; `-1` entweder explizit als „unlimited" dokumentieren und überall gleich behandeln oder ablehnen; `depth_note` mit dem tatsächlichen Wert formulieren.

### R53-C17 | P3 | `duplicates`: `min_lines<0` und `similarity_threshold` außerhalb `[0,1]` werden ungeprüft akzeptiert
Datei:Zeile: `namespaces.py:746-755` (nur max_*/limit/top_n); `tools/duplicates_extractor.py:474-480` (keine Bereichsprüfung für `min_lines`/`similarity_threshold`/`top_n`)
Root-Cause: `min_lines=-1`/`0` werden wie 1/0 behandelt; `similarity_threshold=-1`, `0`, `1.5`, `1e9` laufen bis in `difflib`-Vergleiche. Ein Wert >1 liefert still 0 Gruppen (`status ok`), ohne Hinweis auf den ungültigen Bereich.
Repro: `probe_counters2` → `duplicates:min_lines:-1` `{"status":"partial","total_duplicate_groups":3}` (identisch zu 0), `duplicates:similarity:1e9` `{"status":"ok","total_duplicate_groups":0}`; `similarity_threshold=1.0` ebenfalls 0 Gruppen.
Fix-Vorschlag: `min_lines >= 1` (oder >=0), `0 <= similarity_threshold <= 1` prüfen und ungültige Werte als `error` mit Grenzen melden; `top_n=0` = unlimited dokumentieren/validieren.

### R53-C18 | P3 | `format="markdown"`/`"summary"` wird als Ausgabemodus akzeptiert, aber still auf JSON abgebildet; Legacy lehnt markdown ab
Datei:Zeile: `namespaces.py:39-43` (`_OUTPUT_MODES` enthält `markdown`, `summary`); `_fmt.py:45-60` (`normalize_mode` kennt nur json/panel; unbekannt → `"json"`); `_legacy_facade.py:111-117` (`_ALLOWED_FMT` ohne markdown/summary)
Root-Cause: Der Dispatcher nimmt `format="markdown"`/`"summary"` als Output-Modus an und schluckt das Feld; `normalize_mode` fällt aber auf `"json"` zurück. Der Aufrufer bekommt status ok + JSON, nicht Markdown/Summary und keine Warnung. Die Legacy-Fassade lehnt denselben Wert als „unsupported fmt" ab.
Repro: `probe_edges_full` → `fmt_markdown`/`fmt_summary` (overview sample.py): beide `bytes:1475`, `status:"ok"`, identisches JSON wie `format="json"`; `probe_legacy` → `legacy_fmt_markdown`: `{"status":"error","error":"unsupported fmt='markdown'; …"}`.
Fix-Vorschlag: Entweder markdown/summary in `normalize_mode` wirklich implementieren (Formatter-Ausgabe) oder aus `_OUTPUT_MODES` entfernen und als ungültig ablehnen; Verhalten von Dispatcher und Legacy-Fassade angleichen.

### R53-C19 | P3 | `symbols pattern`: falscher Leer-Hinweis (alter Code in `symbols_extractor.py`; R49-C-16-Fix in `symbols.py` nicht verdrahtet), `total_symbols: 0`
Datei:Zeile: `tools/symbols_extractor.py:180,220-259` (registrierter Handler, alte Meldung); `tools/symbols.py:185-190` enthält die korrigierte Meldung, wird von `__init__.py:296-300` aber nicht als `_handle_code_symbols` registriert
Root-Cause: Es gibt zwei `code_symbols`-Implementierungen. Der Katalog nutzt `symbols_extractor._handle_code_symbols`; dort fehlt die R49-C-16-Unterscheidung zwischen „Datei leer" und „pattern traf nichts" und `total_symbols` wird aus der gefilterten Liste (0) statt aus allen Symbolen (7) berechnet.
Repro: `probe_target` → `symbols_pattern_missing`/`symbols_pattern_meta` (sample.py, 7 Symbole): `{"status":"ok","symbol_count":0,"total_symbols":0,"symbols":[],"message":"No symbols found. File may be empty or language not supported."}`; `pattern=".*"`/`"alpha|beta"`/`"🚀"` ebenso.
Fix-Vorschlag: `symbols_extractor._format_symbols_output` mit `pattern`-Parameter erweitern (Meldung wie `symbols.py:185-190`) und `total_symbols` vor dem Filter zählen; oder den registrierten Handler auf `tools/symbols.py` umstellen und Duplikat entfernen.

### R53-C20 | P3 | `todo_finder` ignoriert den path-Bereich (scannt ganzen git-root) und meldet bei fehlendem Pfad „Not inside a git repository"
Datei:Zeile: `tools/git.py:136-161`, `:200-207` (git grep `cwd=git_root` ohne Pfad-Pathspec), `:40-51` (`_find_git_root` mit nicht existentem Ziel)
Root-Cause: `path` wird nur zum Finden des git-root benutzt; `git grep` läuft immer über das ganze Repo. `path=fixture/empty.py` liefert alle TODOs aus `todos.py`/`todos_big.py` (330), obwohl die Datei leer ist; `path=fixture/nope.py` meldet „Not inside a git repository" statt „Pfad existiert nicht".
Repro: `probe_edges_full` → `todo_file`: `path:"…/fixture/empty.py"` → `{"status":"ok","path":"…/fixture","total":330,"findings":[…]}`; `probe_paths` → `code_search.todo_finder|missing`: `{"status":"error","error":"Not inside a git repository: …/nope.py"}`.
Fix-Vorschlag: Relative Pfad-Pathspec an `git grep` übergeben (Datei oder Unterverzeichnis), Scope im Payload ausweisen; fehlende Pfade vor dem git-root-Check als „Path not found" melden.

### R53-C21 | P3 | Legacy-Fassade `expand_limits`: `False`/`0.0` werden als 0 erkannt und zu 1_000_000 („unlimited")
Datei:Zeile: `_legacy_facade.py:41-51` (`payload.get(k) == 0`, `if out.get(key) == 0`)
Root-Cause: Python-Vergleich `False == 0` und `0.0 == 0` ist wahr; `max_count=False` oder `max_count=0.0` wird still auf `1_000_000` gesetzt (unbegrenzt), statt als Typfehler abgelehnt zu werden. Auch `-1` bleibt unverändert und unvalidiert.
Repro: `probe_legacy` → `EXPAND {'false': {'max_count': 1000000}, 'zero_float': {'max_count': 1000000}, 'str0': {'max_count': '0'}, 'neg': {'max_count': -1}}`.
Fix-Vorschlag: strikt `isinstance(v, int) and not isinstance(v, bool) and v == 0` prüfen; negative/ungültige Typen in der Fassade ablehnen.

### R53-C22 | P3 | Legacy-Fassade `normalise_payload`: Fehler-Payloads mit `error` bleiben ohne `status`
Datei:Zeile: `_legacy_facade.py:198-203`
Root-Cause: `if "status" not in payload and "error" not in payload: payload["status"]="ok"` — bei vorhandenem `error` wird kein `status:"error"` ergänzt. Handler, die `fmt_json({"error": ...})` liefern (z.B. `code_duplicates` bei fehlendem Pfad), kommen im Legacy-Pfad ohne `status` heraus; im Dispatcher setzt `_ensure_status` (namespaces.py:520-521) das Feld.
Repro: `probe_legacy` → `LEGACY_DUP_MISSING_FULL`: `{"error": "Path not found: /no/such/path", "duplicates": [], "total": 0}`; `normalise_payload('{"error":"boom"}')` → unverändert ohne `status`.
Fix-Vorschlag: In `normalise_payload` `elif "error" in payload and "status" not in payload: payload["status"]="error"` setzen.

### R53-C23 | P3 | `character`/`start_line`/`end_line`: fehlende bzw. inkonsistente Bereichsvalidierung
Datei:Zeile: `lsp/tools_core.py:103,173,440` (`max(0, resolve_character(...) - 1)`), `lsp/heuristics.py:208` (`if not character …`), `lsp/tools_core.py:240-306` (`inlay_hints` start/end ungeprüft), Schema-Guards `namespaces.py:1085-1107` prüfen nur `line`
Root-Cause: `line` wird zentral geprüft, `character`, `start_line`, `end_line` nicht. `hover character=0/-1/10^9` liefert Fehler („outside line 8"), `definition/references character=0/-1/10^9` liefern `status:"ok"` mit Warning „Could not extract identifier" statt Fehler; `completion character=10^9` liefert `status:"ok", total:0`; `inlay_hints start_line=-1/999` liefert „No inlay hints returned (server may not support)" ohne Hinweis auf den ungültigen Bereich.
Repro: `probe_validation`/`probe_special`/`probe_lines`: `char_zero`/`char_neg`/`char_huge` (definition) `{"status":"ok","warning":"Could not extract an identifier at the given position."}`; `lsp_hover_char0` `{"status":"error","error":"character 0 is outside line 8 …"}`; `lsp_completion_charhuge` `{"status":"ok","total":0,"note":"no completions at this position"}`; `inlay_hints:start_line=-1` `{"status":"ok","note":"No inlay hints returned (LSP server may not support textDocument/inlayHint)"}`.
Fix-Vorschlag: zentrale Validierung `character >= 1` (bei gesetztem Wert), `start_line >= 0`/`>=1`, `end_line >= start_line` (oder `0` = EOF) in `_validate_params`/Guards; einheitliche Fehlermeldung für alle LSP-Ops.

---

## WIDERLEGT / geprüft ohne Befund

- **Unbekannter op, fehlender op, leerer op, Pflichtparameter fehlen, unbekannte Zusatzfelder**: ehrlich als `status:error` bzw. `ignored_fields` gemeldet (`probe_validation`: `op_bogus`, `req_missing`, `req_path_empty`, `extra_unknown` → `ignored_fields:["banana"]`, `extra_foreign_depth` → `["depth"]`). Nur `expand_limits`-Kopie (C15/C21) und der Pattern-Filter (C19) brechen das Muster.
- **Typen im Dispatcher**: `limit/max_results/top_n/max_*` als String/Float/Bool, `path` als int/list/dict/bool, `query` als int usw. werden von `_validate_params` mit klarer Fehlermeldung abgelehnt (`probe_validation`). Negative Deckel (`-1`) werden für `limit/max_results/top_n/max_*` mit „0 means unlimited" abgelehnt; `0` bleibt für search/symbols/graph_query/hot_paths/git_blame als unlimited funktionsfähig (Ausnahmen: C04 timeout, C16 depth, C17 min_lines/similarity).
- **`path=""`, `path="   "`, nicht existender Pfad**: `path=""`/`"   "` → `status:error` (Kosmetik: Meldung zitiert `path=''` statt des Leerstrings); 42/43 Lese-Ops melden bei `nope.py` ehrlich `Path not found`/`File not found`; `code_search.query` liefert nur Router-Intents (`status:partial`) und liest die Datei nicht — kein stilles Leerresultat eines Datei-Ops.
- **Symlink auf Datei, relative Pfade, sehr tiefe Pfade**: funktionieren (`probe_paths`: `sym_file`/`rel`/`deep` status ok/partial wie Baseline). Broken Symlink (`sym_broken.py`) und `chmod 000` werden bei 42/43 Ops als Fehler gemeldet; einzige Ausnahme ist `code_search.query`, das `path` nicht liest und `status:partial` mit Router-Intents liefert (kein Datei-Op). Binary/Empty/Whitespace/Fake-Dateien liefern bei `overview`/`symbols` `syntax_errors`/`total_lines`/`status ok` mit Hinweisen (nur `hover` auf Binary gibt `hover:""` ohne Warnung, identisch zu Hover auf Leerzeile/Kommentar — als „kein Hover an Position" gewertet).
- **Negative/ungültige Formatwerte**: `format="bogus"`/`123` → `status:error` „unsupported format"; `format="panel"` liefert Panel, `format="json"` JSON, Modus wird nach jedem Call zurückgesetzt (Panel-Call gefolgt von Default-Call → JSON; `probe_validation switch_*`).
- **Panel-Deckel**: 48 Ops × json/panel geprüft (`probe_panel`): alle Antworten ≤ 8192 Bytes; Panel-Antworten mit Überschreitung tragen `… truncated (N bytes)`; `max_tokens`-Deckel (6000/8000) werden eingehalten. `capsule`, `impact`, `complexity`, `search_by_error`, `export (fmt=json)` liefern auch bei `format=panel` absichtlich JSON (in `_fmt.fmt_report`-Docstring `:391-394` als Chain-Contract-Ausnahme dokumentiert) — kein Befund.
- **Doppelte/überzählige Batch-Einträge**: `ops` >10 wird mit Fehlereintrag „only first 10 ops executed" und `status:partial` gemeldet; `ops` leer ohne `calls` → Fehler; verschachteltes `batch` → Fehlereintrag; pro Sub-Op-Budget bleibt jeder Eintrag erhalten. Nur `ops=[]` + gleichzeitiges `calls` fällt still auf `calls` zurück (Kleinigkeit, nicht als Befund aufgenommen).
- **`references` im echten LSP-Zweig**: `max_results=1` kappt dort korrekt und setzt `total_references`/`truncated` (`tools_core.py:470-496`); der Befund C06 betrifft nur den hier aktiven Text/AST-Fallback.
- **R52-Fixes wirken**: `refactor` `match_count`/`files_changed` werden nach Cap auf gelieferte Changes korrigiert (`probe_counters2 refactor_match`: `match_count:30`, `changes` len 30, `truncated:{dropped:370,of:400}`, `match_count_before_truncation:400`); `duplicates` `size`/`total_duplicate_groups` werden korrekt auf Listenlänge gesetzt (`probe_counters2 dupbig`: `size:50`, `functions` len 50, `dropped:50 of100`).
- **Rückwärts-/Legacy-Fehlerpfade**: `line` 0/-1/außerhalb/float/bool werden im Dispatcher zentral abgelehnt (`probe_lines`); im Legacy-Pfad nur für `git_blame` lückenhaft (C14).
