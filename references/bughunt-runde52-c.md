# Runde 52 — Achse C (Grenzargumente & Vertraege) — Bericht

Basis: `/home/jo/dev/plugins/code_intel` HEAD `037f18d` (0.6.134). Keine Repo-Datei geaendert (`git status --porcelain` leer).
Harness: `env -u PYTHONPATH -u SCOUT_DATA_DIR TMPDIR=/dev/shm PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/cache/scratch/r52/c/<probe>`; Fixtures unter `/dev/shm/r52-c/` (`tree`, `clean`, `mix`, `manyerr`, `twoerr`, `refmany`, `repo`).

## Befunde

| ID | Sev | Titel | Datei:Zeile |
|---|---|---|---|
| R52-C-01 | P2 | `export fmt=markdown|summary` wird von der Legacy-Fassade als "unsupported fmt" abgelehnt (R50-Regression) | `_legacy_facade.py:131` |
| R52-C-02 | P3 | Namespace-Pfad: ungueltiges `format=` wird still ignoriert (JSON-Fallback) statt Fehler wie in der Fassade | `namespaces.py:736` |
| R52-C-03 | P2 | Verzeichnis-Scans verschlucken nicht lesbare regulaere Dateien still (export/symbols/duplicates/search_by_error/unused) | `tools/symbols.py:285` |
| R52-C-04 | P2 | `unused_finder kinds="banana"` (String statt Array) umgeht Array-/Enum-Validierung — status ok, 0 Dateien, stille Null | `namespaces.py:692` |
| R52-C-05 | P2 | `search_by_error max_files` kappt die Dateiliste still ohne `truncated`/`partial`/`files_available` | `tools/search_by_error.py:180` |
| R52-C-06 | P2 | Doppelter `cap_output` (Fassade + Namespace) ueberschreibt `truncated`; fehlende Mengen werden falsch berichtet | `namespaces.py:1038` (auch `_legacy_facade.py:216`) |
| R52-C-07 | P3 | `duplicates`/`search_by_error`: Timeout vor dem ersten Treffer liefert `status ok` + `timed_out`; negatives `timeout` ungeprueft | `tools/duplicates_extractor.py:479` |
| R52-C-08 | P3 | Zaehler nach Kuerzung nicht abgeglichen: `match_count`/`files_changed` vs `results`/`changes` (refactor), `size`/`total_duplicate_groups` vs Listen (duplicates) | `namespaces.py:378` |
| R52-C-09 | P3 | `skipped`-Dict etikettiert uebersprungene FIFOs als `"unreadable"` (export/unused/duplicates/search_by_error) | `tools/export.py:196` |
| R52-C-10 | P3 | `code_migration rules=123` (falscher Typ) wird still verworfen und als "Either rules or rules_file is required" gemeldet | `tools/migration.py:593` |
| R52-C-11 | P3 | `search_by_error language=<unbekannt>` liefert status ok mit `files_scanned=0`/`total=0` (stille Null) | `tools/search_by_error.py:194` |

---

### R52-C-01 — P2 — `export fmt=markdown|summary` abgelehnt (`_legacy_facade.py:131`)

**Root Cause.** `unsupported_fmt` kennt nur Ausgabemodus-Aliase (`json`, `panel`, `data`, `rich`, …) und wird in `legacy_facade` fuer *jedes* `fmt`-Argument aufgerufen. `code_export` deklariert aber `fmt` als eigenen Parameter mit Enum `json|markdown|summary` (Schema `CODE_EXPORT_SCHEMA`). Seit R49-C-14 laufen auch Namespace-Ops durch die legacy-gewrappten Handler; `markdown`/`summary` sind dort keine Output-Modi und werden deshalb als Fehler abgewiesen. `code_export_tool(fmt="markdown")` direkt funktioniert.

**Repro.** `p16`: `code_meta op=export path=/dev/shm/r52-c/clean/a.py fmt=markdown format=json` →
`{"status":"error","error":"unsupported fmt='markdown'; expected one of json, panel (aliases: ...)"}`; ebenso `fmt=summary`. Erwartet: Markdown- bzw. Summary-Ausgabe (`fmt_ok({"markdown": ...})`).

**Fix.** `unsupported_fmt` nur anwenden, wenn der Tool-Schema-Parameter `fmt` die Pruefung als Ausgabemodus deklariert (bzw. Schema-Enum des Tools einbeziehen): `if fmt in tool_schema_enum: return None`. Alternativ `unsupported_fmt(args, kw, schema=...)` und in `legacy_facade` das Schema des Handlers uebergeben; Fixture-Test: `fmt in {json,markdown,summary}` akzeptiert, `fmt=bogus` weiter Fehler.

**Test.** `test_r50_export_fmt_enum`: `code_meta op=export ... fmt=markdown` → Antwort enthaelt `Symbol Export (Markdown)` / JSON `markdown`; `fmt=summary` → `total_symbols`; `fmt=bogus` → error.

---

### R52-C-02 — P3 — Namespace `format=` ungueltig still ignoriert (`namespaces.py:736`)

**Root Cause.** In `_handler` wird `format` nur dann als Modus-Pop behandelt, wenn `str(candidate).lower() in _OUTPUT_MODES`. Andernfalls bleibt `format` im Payload; die Gruppen-Properties deklarieren `format` nicht, `_validate_params` kennt es nicht → es landet als `ignored_fields: ["format"]` in der Antwort, der Handler laeuft im Default-JSON weiter. Die Fassade dagegen liefert bei `fmt=bogus` einen Fehler (R49-C-14) — genau die Asymmetrie, die der Fix schliessen sollte.

**Repro.** `p10`/`p16`: `code_search op=symbols path=.../a.py format=bogus` → `status ok`, JSON, `ignored_fields:["format"]`; `format=5` / `format=""` ebenso; `format=panel` schaltet korrekt. Legacy `code_export_tool`/`fmt=bogus` → `status error unsupported fmt='bogus'`.

**Fix.** Wenn `candidate is not None` und `candidate not in _OUTPUT_MODES` (und die Op `format` nicht selbst deklariert), Fehler `code_<group>: unsupported format='...'` zurueckgeben; zusaetzlich `format` mit Enum in die Gruppen-Schema-Properties aufnehmen (oder in `_validate_params` als known control mit Enum fuehren). Test: `format=bogus` → error; `format=panel`/`json` → ok; `format=""` → default ohne ignored_fields.

**Test.** `test_namespace_invalid_format_errors`.

---

### R52-C-03 — P2 — Unlesbare regulaere Dateien verschwinden still in Verzeichnis-Scans (`tools/symbols.py:285`)

**Root Cause.** `_limits.file_problem` unterscheidet `"unreadable"`, `"not_regular"`, `"too_large"`, aber `is_too_large()` faltet das in ein Bool. `_symbols_extract_single` prueft nur `if is_too_large(target): logger.warning("... ueberschreitet MAX_FILE_BYTES ..."); return [], 0` — fuer eine chmod-000-Datei ist das ein falscher Grund und vor allem kein Fehler. Die Verzeichnis-Loops in `export.py` (ruft `_symbols_extract_single`, `file_errors` nur bei Exception) und `symbols._symbols_scan_directory` (liest direkt, `except OSError: continue`) behandeln die Datei wie leer. Ebenso: `duplicates_extractor._collect_function_definitions:222` (`is_too_large` → debug+continue), `search_by_error.py:213-217` (`open` OSError → debug+continue), `unused.py` (Import-Scan, OSError still). `overview` dagegen markiert die Datei als `failed` und `status partial`.

**Repro.** Fixture `/dev/shm/r52-c/mix/{good.py, secret.py(chmod 000)}`:
- `code_meta op=export path=/dev/shm/r52-c/mix format=json` → `status ok, total_files 1, total_symbols 1`, kein `file_errors`/`files_skipped` (secret.py fehlt komplett).
- `code_search op=symbols path=/dev/shm/r52-c/mix` → `status ok, file_count 1, total_symbols 1`.
- `code_review op=duplicates path=.../mix min_lines=0` → `status ok, files_scanned 2, total_functions 1` (secret.py mitgezaehlt, aber leer).
- `code_search op=search_by_error ...` → `status ok, files_scanned 1, total 0`.
- `code_meta op=export path=.../mix/secret.py` (Einzelpfad) → korrekt `cannot read ... unreadable or permission denied`.
Log: `symbols: .../secret.py ueberschreitet MAX_FILE_BYTES (5242880)` — falsch fuer eine 26-Byte-Rechte-Datei.

**Fix.** In `_symbols_extract_single` und den Verzeichnis-Loops `file_problem()` auswerten: `too_large` wie bisher (mit korrektem Log/Hinweis), `unreadable`/`not_regular` als Fehler erfassen (`file_errors`/`skipped` + `status partial` + Warnung) oder eine Exception werfen, die der Loop zaehlt. `symbols._symbols_scan_directory` und `duplicates/_collect_function_definitions`, `search_by_error`, `unused` analog: pro Datei `file_problem` pruefen und Zaehler/Warnung ergaenzen; Logtext an den echten Grund binden.

**Test.** `test_dir_scan_unreadable_visible`: chmod-000-Datei in Verzeichnis → export/symbols/duplicates/search_by_error melden `status partial` + `file_errors`/`files_skipped` (oder zumindest Warnung) und den Dateinamen; Einzelpfad-Fall unveraendert.

---

### R52-C-04 — P2 — `kinds` als String umgeht Array-/Enum-Validierung (`namespaces.py:692`)

**Root Cause.** `_validate_params` prueft Typen nur ueber `_TYPE_CHECKS` fuer `integer/number/boolean`; `expected == "array"` wird nicht geprueft. Das Item-Enum (`items.enum`) wird nur ausgewertet, wenn `isinstance(value, (list, tuple))`. Ein String `kinds="banana"` laeuft deshalb durch; der Handler testet `"imports" in kinds` / `"functions" in kinds` (Substring!) → beides false → keine Scan-Zweige, Antwort `status ok, total_unused 0, files_scanned 0`. `kinds="imports"` funktioniert zufaellig per Substring; `kinds=["banana"]` liefert korrekt Fehler.

**Repro.** `p16`: `code_review op=unused_finder path=/dev/shm/r52-c/clean kinds="banana" format=json` → `{"status":"ok","total_unused":0,"files_scanned":0}`. `kinds="imports"` → ok mit files_scanned 1. `kinds=["banana"]` → error `does not accept kinds='banana'`. `kinds=123`/`kinds={}` analog.

**Fix.** In `_validate_params`: `if expected == "array" and not isinstance(value, (list, tuple)): return f"... expects {key} to be an array ..."`; danach Item-Enum wie bisher. Optional fuer Backward-Compat `kinds`-String ablehnen (Schema sagt array) oder explizit in Liste wandeln und validieren; Handler-Mitgliedschaft als Menge (`set(kinds)`) statt Substring.

**Test.** `test_unused_kinds_wrong_type_rejected` (String/Dict/Int → error), `kinds=["imports"]` unveraendert.

---

### R52-C-05 — P2 — `search_by_error max_files` still gekappt (`tools/search_by_error.py:180`)

**Root Cause.** `files_to_search = files_to_search[:max_files or None]` schneidet die gesammelte Dateiliste, ohne `files_available`/`truncated`/`max_files_reached`/Warnung zu setzen. `max_files=0` ist korrekt unbegrenzt; `max_files=1` auf 3 Dateien liefert `files_scanned=1, total=1, status ok` ohne jeden Hinweis, dass 2 Dateien nie angesehen wurden. `unused`/`duplicates` melden vergleichbare Deckel explizit (`files_available`, `max_files_reached`, `warning`, `partial`).

**Repro.** Fixture `/dev/shm/r52-c/twoerr/{e0,e1,e2}.py` (je `raise ValueError`); `p16`: `code_search op=search_by_error path=/dev/shm/r52-c/twoerr error=ValueError max_files=1 format=json` → `{"status":"ok","total":1,"files_scanned":1,...}`, kein `truncated`/`warnings` — erwartet mindestens 3 Dateien gefunden.

**Fix.** `files_available = len(files_to_search)` vor dem Slice merken; bei `files_available > len(files_to_search)` `payload["files_available"]`, `payload["max_files_reached"] = True`, `payload["truncated"] = {dropped, of, hint}` und ggf. `status partial`/Warnung setzen (wie `_format_duplicate_results`). Auch `max_findings`-Abbruch markieren (`truncated`/`hint`), damit ein Abbruch nicht wie "fertig" aussieht.

**Test.** `test_r52_search_by_error_max_files_truncated`.

---

### R52-C-06 — P2 — Doppelter `cap_output` macht `truncated` und Zaehler falsch (`namespaces.py:1038`, `_legacy_facade.py:216`)

**Root Cause.** Jeder Namespace-Aufruf geht durch den legacy-gewrappten Handler: `legacy_facade` ruft `cap_output(...)` (8 KB), danach ruft `_run` in `namespaces.py` nochmals `cap_output(..., max_items=op_meta.caps_for(op))` auf. `_annotate` schreibt `truncated` bei jedem Lauf neu (nur groesste Liste des *aktuellen* Stands). Die zweite Stufe sieht nur noch die bereits gekuerzte Liste und meldet deren Laenge als `of`; die erste Kuerzungsstufe verschwindet aus der Metadaten. Zusaetzlich bleiben Counter wie `size`, `total_duplicate_groups`, `total_symbols` auf dem Vor-Kuerzungsstand.

**Repro.** `p18`:
- `code_search op=symbols path=/dev/shm/r52-c/tree/huge.py format=json` → `status partial, total_symbols 900, symbol_count 50, symbol_count_before_truncation 200, truncated {"dropped":19,"of":69}` — tatsaechlich wurden 850 von 900 Symbolen nicht geliefert (von 200 auf 69 schon in Stufe 1, dann 69→50), nicht 19 von 69.
- `code_review op=duplicates path=/dev/shm/r52-c/tree min_lines=0` (Namespace): `total_duplicate_groups 2` aber `len(duplicates)=1`; Gruppe `size: 903` aber `len(functions)=50`; `truncated {"dropped":59,"of":109}`. Direkt ueber die Legacy-Fassade (`_fmt.set_output_mode("json")`) ist die Zwischenstufe sichtbar: `flens [109], truncated {"dropped":794,"of":903}`. Die Fassade allein ist konsistent, der Namespace-Aufruf ueberschreibt die 903/794-Metadaten mit 109/59.

**Fix.** Nur eine Kappungsstelle: entweder `_legacy_facade` cap entfernen (Namespace kappt bereits; Legacy-Aufrufer brauchen den Cap gemaess R49-C-15 — dann Cap-Option durchreichen, z.B. `_skip_cap=True` beim Namespace-Aufruf) oder in `_annotate` bereits vorhandene `truncated`-Metadaten erhalten/mergen und die hoehere Stufe nicht mit der Zwischenlaenge ueberschreiben. Zusaetzlich Counter (`size`, `total_duplicate_groups`, `total_symbols`, …) gegen gelieferte Listen abgleichen bzw. `*_before_truncation` fuehren.

**Test.** `test_single_cap_truncation_metadata`: 900 Funktionen → `truncated.of` entspricht der urspruenglichen Anzahl (bzw. `symbol_count_before_truncation` und `truncated` konsistent), `len(functions)==0`-Fall; `duplicates` `size == len(functions)` bzw. Original unter `size_before_truncation`.

---

### R52-C-07 — P3 — Timeout-Grenzen: `status ok` bei sofortigem Abbruch, negative Werte ungeprueft (`tools/duplicates_extractor.py:479`)

**Root Cause.** `_collect_function_definitions` setzt bei `time.time()-start_time > timeout` `collect_timed_out=True` und bricht ab. Der Early-Branch `len(functions)<2` (Zeile 462-489) setzt nur `hint`/`timed_out`, aber kein `status partial` — anders als `_format_duplicate_results` (Zeile 410-418), das fuer `timed_out` `status partial` + Warnung setzt. `timeout=0` (oder -1) bricht vor der ersten Datei ab (`files_scanned` wird aber als `len(source_files)=1` gemeldet) und liefert `status ok, total_functions 0`. `search_by_error` hat denselben Fehler: `if time.time()-start_time > timeout: break` (Zeile 190), `timed_out` wird berechnet (Zeile 278), aber Status bleibt `ok`; `timeout=-1` wird nicht abgelehnt. Der zentrale Validator prueft negativ nur `max_*`/`limit`/`top_n`; `unused` lehnt `timeout<0` explizit ab, `duplicates`/`search_by_error` nicht. `unused depth=-1` und `refactor context_lines=-1` werden ebenfalls still als "unbegrenzt" akzeptiert.

**Repro.** `p16`: `code_review op=duplicates path=/dev/shm/r52-c/clean timeout=0 format=json` → `{"status":"ok","timed_out":true,"total_functions":0,"files_scanned":1,...}`; `timeout=-1` identisch. `code_search op=search_by_error path=.../clean error=ValueError timeout=0` → `status ok, timed_out true, files_scanned 0, total 0`; `timeout=-1` identisch. Erwartet: `status partial` + Warnung bei abgebrochenem Lauf; `timeout<0` → Fehler (wie `unused_finder`).

**Fix.** Validator um `timeout`/`depth`/`context_lines` erweitern (`>= 0`, 0 = unbegrenzt nur wo dokumentiert) oder in jedem Handler explizit pruefen; im Duplicates-Early-Branch und in `search_by_error` bei `collect_timed_out`/`timed_out` `status = "partial"` + Warnung setzen. `files_scanned` im Timeout-Fall nur tatsaechlich begonnene Dateien zaehlen.

**Test.** `test_timeout_zero_marks_partial` (duplicates/search_by_error), `test_negative_timeout_rejected`.

---

### R52-C-08 — P3 — Zaehler nach Kuerzung nicht abgeglichen (`namespaces.py:378`)

**Root Cause.** `_reconcile_count` gleicht nur `files`/`count` und `symbols`/`symbol_count` ab, wenn `truncated` gesetzt ist. Andere Ops liefern Summen ueber die *ungeschnittenen* Daten weiter: `refactor_extractor._code_refactor_directory` setzt `match_count = total_matches` (600), `files_changed=30`, `files_scanned=30`, aber `cap_output` schneidet `results` auf 5 Dateien und `changes` auf 20 Eintraege; `truncated` sagt nur `dropped 25 of 30` (Dateien), nicht dass 580 Changes fehlen. `duplicates` laesst `size` 903 bei 50 gelieferten `functions` und `total_duplicate_groups 2` bei 1 gelieferter Gruppe.

**Repro.** `p18`: `code_edit op=refactor path=/dev/shm/r52-c/refmany pattern="print($A)" rewrite="log($A)" dry_run=true` → `status partial, match_count 600, files_scanned 30, files_changed 30`, `len(results)=5`, `sum(len(changes))=20`, `truncated {"dropped":25,"of":30}`. `code_review op=duplicates path=.../tree min_lines=0` → `total_duplicate_groups 2`, `len(duplicates)=1`, `size 903`, `len(functions)=50`.

**Fix.** `_reconcile_count` erweitern: `match_count` (und ggf. `files_changed`) bei gekuerzten `results`/`changes` auf gelieferte Werte setzen und Original unter `match_count_before_truncation`/`files_changed_before_truncation` sichern; `total_duplicate_groups`/`size` analog (`total_duplicate_groups_before_truncation`, `size_before_truncation`) oder `truncated` um gelieferte/fehlende Change-Zahlen ergaenzen.

**Test.** `test_reconcile_counts_after_cap` fuer refactor und duplicates.

---

### R52-C-09 — P3 — `skipped` etikettiert FIFOs als `unreadable` (`tools/export.py:196`)

**Root Cause.** `iter_source_files(..., skipped=_skipped)` sammelt nicht-regulaere Eintraege (FIFO/Socket/Device). Die Antworten setzen danach pauschal `skipped = {"unreadable": len(_skipped)}` — `"unreadable"` ist aber der Grund fuer Rechte-/Lese-Fehler, nicht fuer FIFOs. Betroffen: `export.py:196`, `unused.py:1160`, `duplicates_extractor.py:434,487`, `search_by_error.py:283`. Die Warnung sagt zwar korrekt "nicht-regulaere Datei(en)", das Feld widerspricht ihr.

**Repro.** `p02`: `code_meta op=export path=/dev/shm/r52-c/tree format=json` (Baum enthaelt `fifo` und `fifo.py`) → `files_skipped 2`, `skipped {"unreadable": 2}`, Warning "nicht-regulaere Datei(en) wie FIFO/Socket uebersprungen". `unused_finder`/`search_by_error`/`duplicates` ebenso `{"unreadable": 1}` fuer `fifo.py`.

**Fix.** Grundbasiert zaehlen: `{"not_regular": n}` (oder `{"skipped_non_regular": n}`) aus einem strukturierten `skipped`-Rueckgabewert; `unreadable` nur fuer echte Lesefehler. Test: FIFO in Baum → `skipped.not_regular` statt `unreadable`.

**Test.** `test_skipped_reason_not_regular`.

---

### R52-C-10 — P3 — `migration rules=123` falscher Typ → irrefuehrender Pflichtfeldfehler (`tools/migration.py:593`)

**Root Cause.** `rules` steht in `_LENIENT_STRING_FIELDS` (weil `rules` auch als JSON-String oder Liste erlaubt ist). `_validate_params` ueberspringt fuer diese Felder jede Typ pruefung; `_handle_code_migration` setzt bei nicht-`str`/nicht-`list` still `args["rules"] = None` (Zeile 593-594). Der Aufruf endet dann mit `Either 'rules' or 'rules_file' is required` — obwohl `rules` uebergeben wurde; die eigentliche Ursache (falscher Typ) wird verschwiegen.

**Repro.** `p16`: `code_edit op=migration path=/dev/shm/r52-c/clean/a.py rules=123 format=json` → `{"status":"error","error":"Either 'rules' or 'rules_file' is required"}`; `rules={"pattern":"x"}` ebenso. Erwartet: Fehler "rules must be a JSON array or list", nicht "fehlt".

**Fix.** In `_validate_params` fuer `_LENIENT_STRING_FIELDS` nur `(str, list)` zulassen (je Feld konfigurierbar) und andere Typen ablehnen; im Handler bei nicht parsebarem/nicht-list Wert eine Typmeldung zurueckgeben statt auf `None` zu setzen.

**Test.** `test_migration_rules_wrong_type_message`.

---

### R52-C-11 — P3 — `search_by_error language` unbekannt → stille Null (`tools/search_by_error.py:194`)

**Root Cause.** `lang_key = language or detect_language(str(f))`; danach `if not lang_key or lang_key not in _ERROR_SUPPORTED_LANGS: continue`. Ein unbekannter Filter (`language="klingon"`, `"py"`, `"python3"`) fuehrt dazu, dass jede Datei uebersprungen wird; Ergebnis `status ok, files_scanned 0, total 0` — ununterscheidbar von "keine Fehlerbehandlung im Projekt". Kein Schema-Enum fuer `language` (nur string), keine Validierung gegen `_ERROR_SUPPORTED_LANGS`.

**Repro.** `p16`: `code_search op=search_by_error path=/dev/shm/r52-c/clean error=ValueError language=klingon format=json` → `{"status":"ok","total":0,"files_scanned":0,...}`, obwohl `a.py` ein `raise ValueError` enthaelt.

**Fix.** Zu Beginn `if language and language not in _ERROR_SUPPORTED_LANGS: return fmt_err(...)` (oder Alias-Mapping `py→python`, `ts→typescript`); Test: unbekannte Sprache → Fehler, nicht ok/0.

**Test.** `test_search_by_error_unknown_language_errors`.

---

## WIDERLEGT / geprueft ohne Befund

- **Limits 0/-1/String/Float** (Validator): `max_results=0` bei `symbols`/`max_files=0` bei `search_by_error`/`duplicates`/`unused` wirken als "unbegrenzt" (dokumentiert); negative `max_*`/`limit`/`top_n` werden zentral abgelehnt (`experts max_* >= 0` in `namespaces.py:670`); `"5"`/`5.0`/`True` als `max_results`/`line`/`max_files` → Fehler (bool wird ausgeschlossen). `symbols max_results=-1` → Fehler.
- **Line/Character**: `capsule`/`git_blame`/`git_log_symbol` lehnen `line=0` (ausser dokumentiertes `git_blame`), `-1`, `100000`, `1e9`, `"2"`, `2.0`, `True` korrekt ab bzw. liefern `line=0` nur bei `git_blame`; `capsule`-Grenze `16` ok, `17` Fehler; `blame` in echtem Repo `line=0`/`1` ok, `4`/`5` ausserhalb bei 3 Zeilen Fehler. `character` an `impact` wird als ignored_field gemeldet (nicht still verwendet).
- **Path-Varianten**: `path=""` → Fehler `path='' ist kein Ziel` (Dispatcher und Fassade); nicht existent → `Path not found`; Verzeichnis an `symbols`/`overview` funktioniert; FIFO/Socket an Einzelpfad → "not a regular file"; chmod 000 an Einzelpfad → "cannot read ... unreadable"; leere Datei (`empty.py`) an `export` → `No symbols found`, `capsule line=1` → "outside empty.py (1..0)"; `binary.py` (NUL, ungueltiges UTF-8) und `latin1.py` werden mit `errors="replace"` verarbeitet, kein Crash. `capsule path=<Verzeichnis>` → Fehler `Cannot read ...: not_regular` (Text irrefuehrend, aber Fehler statt stiller Null — nicht gezaehlt).
- **Format-Wechsel im selben Prozess**: `format=panel` → Paneltext, danach Aufruf ohne/`format=json` → JSON; kein Leck des Ausgabemodus (`reset_output_mode` im finally, `p15`). `format=panel` bei `export`/`symbols` funktioniert; `fmt` der Op ist getrennt.
- **Case/Enum**: `kind=bogus` bei `export`/`symbols`, `kinds=["banana"]`, `direction=both` (ausserhalb Auftrag), `op` unbekannt/leer/int/None → klare Fehler; `batch` nested → `'batch' cannot nest`.
- **Batch-Envelope**: leere/fehlende/nicht-Liste `ops` → Fehler; `item_nondict`/`item_no_op` → Entry-Fehler, Envelope `error` bei Totalausfall; gemischt (1 Fehler, 1 ok) → `status partial` + Warning; alle ok → `ok`; `truncated`-Subop → Envelope `partial`; `>10` Subs → nur erste 10 + Overflow-Entry + `partial`; Basis-`path` wird an Subs vererbt; Sub-Fehler `max_results="5"`/`kind=banana` korrekt als Entry-Fehler. `per_op_budget` haelt 10 Subs unter 8 KB (gemessen 6103 B); kein eigenes Finding. Sub-`format` wird als `ignored_fields:["format"]` gemeldet (kein Fehler, aber kein eigener Modus pro Sub — Hinweis, nicht gezaehlt).
- **`cap_output`**: `limit=0/-5` intern ohne Wirkung (nur interne Aufrufer mit positivem Limit; kein Tool-Parameter), Stufe-3-Stub bei reinen Skalar-Dicts setzt `truncated:true` + `bytes/hint/keys` (ehrlich), Panel-Text wird byteweise mit Marker gekuerzt. Legacy-`export` grosse Antwort >8 KB wird geschrumpft statt ersetzt (7803 B, `truncated` vorhanden) — Problem ist nur die Doppelung/Metadaten (R52-C-06).
- **FIFO-Endungsluecke** (`duplicates`/`search_by_error`/`unused` sehen `fifo` ohne Endung nicht, nur `fifo.py`): in `diff-first.md` bereits als Lane-B-Verdacht notiert; hier nicht als C-Finding gezaehlt (`files_skipped=1` statt 2).
