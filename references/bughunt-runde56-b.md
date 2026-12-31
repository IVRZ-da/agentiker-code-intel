# Bughunt Runde 56 — Achse B: Regression (Fixwelle 0.6.165, offene P3, Rueckfallpfade)

Repo: `/home/jo/dev/plugins/code_intel` @ `ecf974b` (0.6.176, Tag `v0.6.176`),
Fixwelle 55 = `3538c35` (0.6.165). HUNT-ONLY: kein Repo-Code geaendert, nur Proben/Bericht.
Harness: `env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins
HERMES_HOME=$(mktemp -d) ~/.hermes/hermes-agent/venv/bin/python3 <probe>`; erste Zeile
`code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py`,
`_fmt.set_output_mode('json')`; Namespace-Dispatcher ueber
`ns.build_tool_specs(ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache, ci._register_bughunt))`.
Skripte/Logs: `~/.hermes/cache/scratch/r56/b/` (`probe_r55_write.py`, `probe_r55_read.py`,
`probe_bughunt_real.py`, `probe_p3.py`, `probe_fallback.py`, `probe_misc2.py`, `probe_fg.py`,
`probe_cgb.py`, `probe_compact_pattern.py`, jeweilige `.log`). Fixtures unter
`~/.hermes/cache/scratch/r56/b/{fix,p3,fb,m2,m3}`.
Zusatz: `tests/test_r55_*.py` auf HEAD: `27 passed in 1.41s` (eigene Fixtures unten ersetzen das nicht).

## 1. Fixwellen-Bilanz 0.6.165 (R55-01..R55-09, R55-11, R55-14)

| Fix | deklarierter Ort / Umfang | Messung mit eigenem Fixture | Urteil |
|---|---|---|---|
| R55-01 | CR-only Dekorator-Ersetzung in `replace_body` (`normalise_parser_source`) | CR-only `@old_dec`/`@new_dec_target` + `def target`; `code_replace_body_tool(..., include_decorators=True, new_body="@new_dec\ndef target...")` -> `status ok`; Datei `@old_dec=0`, `@new_dec=1`, 0 LF, 6 CR, kompiliert; Dry-Run laesst SHA unveraendert (`probe_r55_write.log` R55-01) | **haelt** |
| R55-02 | CR-only PEP-263-Cookie in Zeile 2 (`_offsets.py:136` Normalisierung) | Datei `\r# -*- coding: latin-1 -*-\rdef target...`; Ersetzung mit `'ä'` -> `status ok`, Byte `\xe4` vorhanden, `\xc3\xa4` nicht, CR-Zahl 4 bleibt (`probe_r55_write.log` R55-02) | **haelt** |
| R55-03 | `batch_refactor` lehnt Symlink-Wurzel ab (`reject_symlink_target`) | Ast-Grep- und Fallback-Pfad (`CODE_INTEL_NO_AST_GREP=1`): Symlink-Dir `dlink` und Eltern-Symlink `sub/plink/b.py` -> beide `status error` „is a symlink“, Ziele ausserhalb unveraendert, Link bleibt (`probe_r55_write.log` R55-03-astgrep/-fallback) | **haelt** |
| R55-04 | `repo_map` Shrink-Schleife unter `max_output_bytes`, `focus` gedeckelt | 15 Dateien/375 Funktionen: `max_tokens=20000` -> `ok`, 7857 B (<8192), `map` 6239, `est` 1560; zusaetzlich `focus='x'*9000` -> 8040 B, `focus_len=200`, `map` 6239; `max_tokens=500` -> map 2066, est 493 (`probe_r55_read.log`, `probe_misc2.log` repo_bigfocus) | **haelt** |
| R55-05 | Call-Graph ueberspringt Sprachen ohne `_SYMBOL_QUERIES` | `.c/.cpp/.h/.antt` + `ok.py` -> `files=1, unparsed=0, warning=null, calls=0`, `repo_map call_graph_truncated=false`; C-only-Projekt -> `files=0`, repo_map `ok`; Gegenprobe unterstuetzte Sprache mit kaputter Laufzeit (Monkeypatch `extract_file_call_graph` wirft `CallGraphParseUnavailable`) -> `unparsed=1` + sichtbare Warning (R54-03 bleibt) (`probe_r55_read.log`, `probe_cgb.py`) | **haelt** |
| R55-06 | CR-only Lesepfade: symbols, symbols_extractor, Call-Graph, `document_symbols` `location.range` | CR-only `m.py`: symbols/extractor `[('a',1,2),('b',4,5)]`; Call-Graph-DB `defs=[('a',1,2),('b',4,5)]`, `calls=[('a','b',2)]`; `document_symbols` (Fake-Bridge `location.range`) `[('a',1),('b',4)]`; LF/CRLF-Kontrollen unveraendert (`probe_r55_read.log` R55-06*) | **haelt** (Restluecke overview/search: B-01) |
| R55-07 | `_reconcile_count` findings/open_count/counts_by_severity | Echte Session (frisches HERMES_HOME), 60x P3 via `bughunt op=finding`, dann `bughunt op=list` durch Namespace: 21 geliefert (7760 B), `status partial`, `count=21`, `count_before_truncation=60`, `total=60`, `open_count=21`, `open_count_before_truncation=60`, `counts_by_severity.P3=21`, `*_before_truncation.P3=60`, `truncated={dropped:39,of:60}`; gemischtes Fixture (1 fixed/P2) -> `open_count=20`, P2=1/P3=20 (`probe_bughunt_real.log`, `probe_r55_read.log` R55-07) | **haelt** |
| R55-08 | Legacy-Fassade prueft `required`/Whitespace | `legacy_facade` mit `query="   ", path="/tmp"` -> `error: code_workspace_symbols: requires query (missing_field)`; `{}` -> requires query, path; `query="add", path="   "` -> eigener Pfadfehler; gueltig -> `ok`; Handler nur 1x aufgerufen (`probe_r55_write.log` R55-08) | **haelt** |
| R55-09 | symbols-Verzeichnis-Scan meldet `scan_truncated` | `tools/symbols.py` und `symbols_extractor.py` je 40 Dateien x 15 Symbole: `max_results=20` -> `partial`, `scan_truncated=true`, `files=2`, `total_symbols=20` (bzw. 30 im Extractor), Hint; `max_results=0` -> 40 Dateien/600 Symbole, keine Truncation (`probe_r55_read.log` R55-09*) | **haelt** (Randfall B-02) |
| R55-11 | CR-only Methodenrumpf + flacher `new_body` (`_shift_body`) | CR-only `class C` mit `def m`/`def other`; flacher Body `def m(self):\n    return 1` -> `status ok`, Datei `class C:\r    def m(self):\r        return 1\r\r    def other()...`, CR-only erhalten, kompiliert; LF-Kontrolle identisch (`probe_r55_write.log` R55-11) | **haelt** |
| R55-14 | history-truncated ueber beide Stufen zusammengefuehrt | `_reconcile_count`-Fixture und real: 60 Sessions, `bughunt op=history limit=50` via Namespace -> 30 geliefert, `status partial`, `count=30`, `count_before_truncation=50`, `total_sessions=60`, `truncated={dropped:30,of:60}`, `truncated_before_cap={dropped:10,of:60}` (`probe_r55_read.log` R55-14, `probe_misc2.log` history60) | **haelt** |

**Bilanz Fixwelle 0.6.165: 11/11 halten, 0 halten nicht.**
Zwei Rand-/Restluecken ausserhalb der deklarierten Pfade: **B-01** (R55-06-Klasse, overview/search)
und **B-02** (Randfall der R55-09-Scan-Kappung).

## 2. Offene P3 der Runden 54/55 auf 0.6.176

27 offene P3 (21 aus R54-14..R54-34, 6 aus R55-10/12/13/15/16/17). Ergebnis:
**25 reproduziert (davon R54-18 nur noch teilweise), 1 geheilt (R54-19), 1 bekannte Altlast
(R54-20, gemaess Auftrag nicht als Befund), 0 weitere Heilungen.**
Belege: `probe_p3.log`, `probe_misc2.log`, `probe_r55_read.log`, `probe_fallback.log`.

| ID | Status 0.6.176 | Messwert / Beleg |
|---|---|---|
| R54-14 | reproduziert | refactor dry `ok`, preview `neu('€')`; apply `error` latin-1 can't encode `\u20ac`; migration dry `ok` errors0/file_errors0, apply `partial` file_errors1 |
| R54-15 | reproduziert | migration dry: `status ok`, `errors 0`, `rule_error_count 0`, `file_errors 0`, aber `results[0].errors` = „dry-run wuerde schreiben scheitern — result would not parse (SyntaxError at line 2)“ |
| R54-16 | reproduziert | Symlink-only-Dir ohne `file_glob`: `ok`, matches 0, `skipped_symlinks_count 0` (mit explizitem `file_glob="**/*.py"`: `skipped_symlinks_count 1`) — Ursache im abgeleiteten Glob (`_rule_globs` ueberspringt Symlinks) |
| R54-17 | reproduziert | 3 geschuetzte Sessions, `max_sessions=1, max_age_days=0`: `protected_len=5` (`sess-2,sess-1,sess-0,sess-1,sess-0`), deleted 0 |
| R54-18 | teilweise geheilt | `classify_terminal_command` fuer `head -c 100000`, `tail -c 100000`, `tail -f`, `sed -n '1,99999p'` weiter `allow`; ohne Ticket `range_unlicensed=true` -> Block (t4/R6), **mit Ticket** `range_unlicensed=false`, `guard_block_with_ticket=false` -> Ganzdatei-Dump bleibt erlaubt |
| R54-19 | **geheilt** | `grep -n alpha 'pfad/app.py'` (einfach/double-quoted, relativ `'src/app.py'`): `classify=block`, `on_grep_guard` blockt (0.6.166 quoted-Pattern-Fix/0.6.171) |
| R54-20 | bekannte Altlast | 7 legacy-only Editor-Ops im Namespace (gemaess Auftrag kein Befund) |
| R54-21 | reproduziert | `include_extensions=[]` -> `a.py` (Default-Code-Endungen), README.md ausgeschlossen; explizit `[".md"]` -> README.md |
| R54-22 | reproduziert | `code_index` legt DB unter `plugin-data/.../code_graph/graph_<hash>.db` an (`cache_exists=true`); `search_index._graph_edges(root)` liefert `{}` (liest `<root>/.code_intel/graph.db`) |
| R54-23 | reproduziert | `a.py` geaendert + chmod 000: 2. `search_project` liefert weiter alten Treffer `uniquewordalpha`, `index.updated=0, removed=0` |
| R54-24 | reproduziert | `_MAX_FILES=1` (4 Dateien, Treffer nur in letzter): `status ok`, `hits 0`, `candidate_count 0`, `index.truncated=true`, `hint null` |
| R54-25 | reproduziert | `CODE_INTEL_BACKUP_DIR=relbackups`: `get_setting` = `relbackups`, `backup_file` schreibt `relbackups/2026...-x.py` relativ zum cwd (`exists=true`) |
| R54-26 | reproduziert | JS/TS Regex-Backtick: Maske `[false,true,true]` (Folgezeilen faelschlich maskiert); Go-Raw-String mit `${` ohne `}`: `[false,true,true,true,true]` (auch `func`-Zeile maskiert); Kontrollfixture korrekt `[false,true,false]` |
| R54-27 | reproduziert | `max_tokens=10` -> `ok`, `budget_tokens=50` (angehoben), `est=36`, Footer „... 2 more files omitted“ nicht in `estimated_tokens` |
| R54-28 | reproduziert | `focus="does_not_exist_xyz_zz"` und `focus="/etc/passwd"` -> `ok`, `personalized=true` |
| R54-29 | reproduziert (abgeschwaecht) | `repo_map max_tokens=0` -> error „must be >= 1“; `history limit=0` -> error „limit muss >= 1 sein“; Namespace-Fehlertext bei negativen Caps nennt weiter „0 means unlimited“; Schema-Beschreibung selbst neutralisiert |
| R54-30 | reproduziert | `code_search op=find kind=function`: error „op 'code_find' does not accept kind='function'“, `ignored_fields=['kind']` |
| R54-31 | reproduziert | unknown op: „One of: … batch“ ohne `help`/`advanced`; `op_name="find"` -> default `search` `ok`, `ignored_fields=['op_name']`; `op=advanced` ohne `subop` -> „Advanced: -“ |
| R54-32 | reproduziert | `op=pattern` mit top-level `action="list"` + verschachteltem `pattern`-Objekt: `ignored_fields=['action']`, `status partial`, `count 36` (nur top-action bzw. nur nested: kein ignored) |
| R54-33 | reproduziert | `code_ui_gap` auf existierende Datei `a.py` -> `error Path not found: .../a.py` |
| R54-34 | reproduziert | `finding line=-1` -> „code_finding: line must be >= 1“ (falscher Op-Name); `line=10000000` -> `ok`; `line=10000001` -> „ausserhalb des Bereichs [-1, 10000000]“ (widerspricht -1-Ablehnung) |
| R55-10 | reproduziert | 2-Zeilen-Datei `a = 1\nb = 2\n`: `starts=[0,6,12]` (len 3); Edit `line=2` (EOF-Sentinel) -> `status ok`, haengt `\n# appended\n` an; `line=3` -> error „file has 3 lines“ |
| R55-12 | reproduziert | `a.py` + `u.py` chmod 000: `ImportGraph.for_project` wirft `ImportParseUnavailable: cannot read .../u.py (unreadable)`, `graph.db` nicht angelegt |
| R55-13 | reproduziert | erst `foo` indexiert, dann Datei geaendert + chmod 000: 2. `ensure_call_graph` `files=1, unparsed=0, warning=null, changed=0`; DB `defs` weiter `[('foo',1)]` |
| R55-15 | reproduziert | Datei mit 3 Symbolen: `pattern='beta'` -> `symbol_count 1, total_symbols 3, truncated {dropped:2,of:3,hint Raise max_results}`; `pattern='zzzznope'` -> 0 Symbole, `truncated {dropped:3,of:3}`, via Namespace `status partial reason_code truncated`; Kompaktmodus (180 Symbole, pattern trifft 100): `reason compact_budget`, `missing_by_max_results=80`, Hint „max_results kappte 80“ obwohl `max_results=200` |
| R55-16 | reproduziert | `categories=[]` -> gleiches Profil (fastapi/nextjs/react, 89%) wie ohne Filter; `categories=["other"]` -> „Keine Frameworks erkannt.“ |
| R55-17 | reproduziert | leeres Verzeichnis: ohne Sprache „Could not auto-detect language. Pass language= explicitly.“; mit `language=python` „No LSP bridge available for language=python. Use search_files …“ (kein Empty-Dir-Grund) |

## 3. Rueckfallpfade 0.6.170/0.6.171/0.6.176-t7 — neue Befunde

### B-01 — P2 — CR-only-Restluecke: `code_search op=overview` und `op=search` liefern ueberall Zeile 1
- **Ort:** `tools/overview.py:413-418` (liest Rohbytes, `total_lines = source.count(b"\n") + 1`,
  `_build_overview_tree(source, …)`), `tools/overview.py:95` (`parser.parse(source)`);
  `tools/search_extractor.py:1017` (`tree = parser.parse(source)` in `_search_single_file`),
  Zeilen aus `node.start_point` (`:1059-1076`). `normalise_parser_source` existiert in
  `_offsets.py:96-107`, wird hier aber nicht benutzt (R55-06 hat nur symbols/extractor/
  Call-Graph/document_symbols normalisiert).
- **Root-Cause:** tree-sitter zaehlt Zeilen nur an `\n`; CR-only-Quelle = eine Zeile. Beide
  Lesepfade parsen Rohbytes; `total_lines` zaehlt ebenfalls nur `\n`. Metadaten sind still falsch.
- **Repro:** `probe_fallback.log` `CR-read-paths` (Fixture `.../fb/cr/m.py` =
  `def a():\r    return b()\r\rdef b():\r    return 1\r`, identisch zu R55-06):
  `code_overview_tool` -> `status ok`, `total_lines=1`, `symbols=[('a',1,1),('b',1,1)]` (LF-Kontrolle:
  `total_lines=6`, `[('a',1,2),('b',4,5)]`);
  `code_search_tool(path=datei, query="(function_definition name: (identifier) @name) @func")`
  -> alle Treffer `line=1,end_line=1` (erwartet 1/4); `preset="function_calls"` -> `line=1`;
  Verzeichnis-Suche ebenso alle `line=1`.
- **Fixidee:** fuer das Parsen `normalise_parser_source(source)` verwenden (Byte-Laenge bleibt gleich,
  Spans stimmen); `total_lines` ueber `split_lines` bzw. CR-bewusste Zaehlung; `source` fuer
  Signatur-Slices weiter roh lassen oder auf normalisierten Text umstellen.
- **Test-Vorschlag:** `test_cr_only_overview_and_search_lines`: CR-only-Fixture -> overview
  `(1,2)/(4,5)`, search `line=1/4`; LF+CRLF-Kontrollen.

### B-02 — P3 — R55-09-Randfall: exakt erreichter `max_results`-Deckel meldet `scan_truncated=true`/`status partial`
- **Ort:** `tools/symbols.py:444-447` (`if max_results > 0 and count >= max_results: hit_limit=True; break`),
  `tools/symbols_extractor.py:783-786` (identisch); `_with_status` `symbols.py:471-479` / `extractor:811-819`.
- **Root-Cause:** `hit_limit` wird gesetzt, sobald die gelieferte Summe den Deckel erreicht — ohne zu
  pruefen, ob ueberhaupt noch weitere Dateien/Symbole existieren. Bei exakt `total == max_results`
  gibt es nichts Gekapptes, wird aber als Kappung gemeldet.
- **Repro:** `probe_misc2.log`/`probe_fallback.log` `scan-boundary`: Fixture 2 Dateien x 5 Funktionen
  (=10 Symbole). `max_results=10` -> beide Tools `status partial`, `scan_truncated=true`,
  `truncated={reason:max_results,limit:10}`, `total_symbols=10`, `files=2`; `max_results=11` ->
  `extractor ok`, keine Truncation; `max_results=9` -> partial (korrekt, 2 Symbole fehlen);
  `max_results=5` -> partial (korrekt, Datei 2 fehlt).
- **Fixidee:** `hit_limit` erst setzen, wenn tatsaechlich etwas verworfen wurde: `len(syms) > available`
  oder beim naechsten Kandidaten mit Symbolen; fuer den Gleichstand `count == max_results` am
  Dateiende den Iterator eine weitere Datei pruefen lassen (Lookahead) oder nur bei tatsaechlichem
  Cut markieren.
- **Test-Vorschlag:** `test_symbols_scan_exact_limit_not_truncated`: 2x5 Funktionen, `max_results=10`
  -> `status ok`/kein `scan_truncated`; `max_results=9` -> partial; `max_results=11` -> ok.

### B-03 — P3 — Textsuch-Fallback (t7) wird von nicht unterstuetzten Code-Endungen (`.c`) unterdrueckt
- **Ort:** `tools/search_extractor.py:828-831` (`supported_files += 1` bereits bei
  `detect_language(...) is not None`, auch fuer `.c/.cpp/.h/.antt` ohne Parser/Query),
  `:895-900` Fallback-Bedingung `supported_files == 0`; `_search_single_file` `:1007-1010` gibt bei
  fehlendem Parser `None`; `_noncode_directory_search` `:721-722` ueberspringt zusaetzlich alle
  `_EXT_TO_LANG`-Suffixe.
- **Root-Cause:** `.c` zaehlt als „unterstuetzte Quelldatei“, liefert aber keinen Parser; der
  Verzeichnis-Pfad bricht still mit 0 Treffern ab und der t7-Textfallback (fuer `.md/.txt`) wird
  wegen `supported_files>0` gar nicht erst versucht. Auch ein Docs-Ordner mit einer `.c`-Datei
  verliert die Textsuche ueber die `.md`.
- **Repro:** `probe_fallback.log` `text-fallback`: Verzeichnis nur `main.c` („int foobar …“) +
  `code_search(pattern="foobar")` -> `mode="text-filter"`, `files_scanned=0`,
  `match_count=0`, `message="No matches found in directory."` (statt Treffer oder ehrlichem
  Unsupported-Hinweis); `README.md` („foobar docs“) + `main.c` -> ebenfalls `match_count=0`,
  `files_scanned=0`; reine `.md`/`.rst`/endungslose Dirs funktionieren (`text-search`).
- **Fixidee:** `supported_files` nur fuer Dateien mit tatsaechlich verfuegbarer Query/Grammatik
  zaehlen (z. B. `lang in _CODE_SEARCH_PRESETS`-Sprachen bzw. `_get_language`/`_setup_query`),
  oder Fallback-Bedingung: Textsuche in Nicht-Code-Dateien auch wenn nur unparsebare Code-Endungen
  vorhanden sind; `_noncode_directory_search` sollte dann auch `.c/.h` als Text lesen duerfen.
- **Test-Vorschlag:** `test_c_only_directory_falls_back_to_text` und
  `test_md_plus_c_directory_still_searches_md`.

### B-04 — P3 — `code_search`-Verzeichnis: `files_scanned` zaehlt nur Dateien mit Treffern (R43-P2-C4-Fix wirkungslos)
- **Ort:** `tools/search_extractor.py:833-840` (`file_matches = _search_single_file(...)`;
  `if file_matches is None: continue` **vor** `files_scanned += 1`), `_search_single_file`
  `:1040-1041` gibt `None` auch fuer „0 Treffer“ zurueck (nicht nur unlesbar).
- **Root-Cause:** Der Kommentar `R43-P2 (C4)` will Dateien ohne Treffer mitzaehlen, aber der
  `None`-Early-Continue steht davor; `None` bedeutet sowohl „keine Treffer“ als auch
  „Parser/Sprache fehlt“. Ergebnis: `files_scanned` ist faktisch `files_with_matches`.
- **Repro:** `probe_misc2.log` `files_scanned`: Verzeichnis mit 2 Python-Dateien, Query ohne Treffer
  (`pattern="zzzz"` bzw. keine Treffer) -> `files_scanned=0`, `match_count=0`,
  `message="No matches found in directory."`; Query mit Treffern in 2 Dateien -> `files_scanned=2`,
  `pattern="alpha"` (nur in `a.py`) -> `files_scanned=1` obwohl beide Dateien gescannt wurden.
- **Fixidee:** Zaehler vor/unabhaengig vom Ergebnis erhoehen; `_search_single_file` sollte
  „gescannt, 0 Treffer“ (`{"results": [], "remaining": …}`) von „nicht lesbar/kein Parser“ trennen;
  `files_scanned` dann in jedem verarbeiteten Fall inkrementieren.
- **Test-Vorschlag:** `test_files_scanned_counts_no_match_files`: 2 Dateien ohne Treffer ->
  `files_scanned=2`.
- **Hinweis:** derselbe Zaehlerfehler laesst den `.c`-Fall (B-03) zusaetzlich wie „nichts gescannt“
  aussehen.

### B-05 — P3 — read_file-Bereichs-Regel: `offset=1` allein (oder `limit=100000`/`offset="0"`/negativ) umgeht Policy und Guard fuer Voll-Reads
- **Ort:** `policy.py:175-177` (`has_range = bool(args.get("offset")) or bool(args.get("limit"))`);
  `hooks.py:1453-1454` (gleiche Truthiness-Pruefung in `_read_file_guard`);
  Middleware-Passthrough `policy.py:499-508` + `_read_file_replacement:409-419`.
- **Root-Cause:** Jeder truthy `offset`/`limit`-Wert gilt als „Zeilenbereich“. `offset=1` ohne `limit`
  laesst Hermes `read_file` mit Default-Limit 2000 ab Zeile 1 laufen = kompletter Datei-Read ohne
  Overview/Ticket (der Guard-Hinweis selbst empfiehlt `offset=1, limit=120`). `limit=100000` ist
  ebenfalls Voll-Read trotz „Bereich“; `"0"`/`-5` sind truthy und werden durchgelassen.
- **Repro:** `probe_fallback.log` `read_file-ranges`: 200-Zeilen-Source `big.py`:
  `decide_read(path, {"offset":1}) == "passthrough"`; `{"limit":100000}` -> `"passthrough"`;
  `{"offset":"0"}` -> `"passthrough"`; `{"offset":-5}` -> `"passthrough"`;
  `{}` -> `"overview"`. Middleware `on_tool_execution("read_file", {"path":…, "offset":1}, nxt)`
  ruft `next_call` 1x und liefert `"NATIVE-READ-RESULT"` (Passthrough). `hooks._read_file_guard`
  blockt ohne Args (`true`), mit `offset=1`/`limit=1`/`offset="0"` (`false`, Hook-Guard aus).
- **Fixidee:** echten Bereich definieren: `offset`/`limit` muessen `int` (nicht bool/String) sein,
  `offset >= 1`, `limit >= 1`, und der Bereich muss das Datei-Maximum nicht abdecken (z. B.
  `limit <= _READ_FILE_GUARD_MIN_LINES` oder `offset+limit <= 250`); sonst `overview`
  (Policy) bzw. Hook-Block. Fuer `limit` allein ab Zeile 1 gilt dasselbe Limit.
- **Test-Vorschlag:** `test_decide_read_rejects_full_file_range_bypass`: 200-Zeilen-Source,
  `offset=1`, `limit=100000`, `offset="0"`, `offset=-5` -> `overview`/Block; `offset=1, limit=120`
  -> passthrough.

### B-06 — P3 — search_files-Guard/Policy greift auf Projektwurzeln mit `src/` nicht (nur eine Verzeichnisebene)
- **Ort:** `hooks.py:1645-1647` nutzt `_dir_has_source` (`hooks.py:1499-1509`, nur direkte
  Kinddateien); `policy.py:464-466` nutzt denselben Helper; `_dir_has_source_near`
  (`hooks.py:1511-1526`) existiert, wird aber nur in `_grep_hit_payload` (`hooks.py:2618`) benutzt.
- **Root-Cause:** Projektwurzeln (`.`, `/repo`) haben selten Quelldateien direkt, sondern unter
  `src/`/`packages/`. Beide Guards steigen deshalb vor der Ersetzung aus; `decide_search`
  (`policy.py:181-198`) sagt zwar `"code_search"`, Hook und `_search_files_replacement` liefern
  aber `None` -> nativer `search_files`-Lauf ohne code_search-Payload/Block.
- **Repro:** `probe_fg.log`: `src/app.py` + `src/data.json`, Root `/…/fb2`:
  `hooks._search_files_guard({"pattern":"alpha","path":root})` -> `None`;
  `policy._search_files_replacement(...)` -> `False`; auf `path=…/fb2/src` dagegen
  `hook_block=true`/`policy_repl=true`. `decide_search` = `"code_search"` in beiden Faellen.
- **Fixidee:** in `_search_files_guard` und `_search_files_replacement` `_dir_has_source_near`
  (oder bounded recursive Suche) statt `_dir_has_source` verwenden.
- **Test-Vorschlag:** `test_search_files_guard_hits_project_root_with_src`: Root mit nur
  `src/app.py` -> Hook blockt, Policy-Ersatz gesetzt.

### B-07 — P3 — Textsuch-Fallback (t7): exakt `max_results` Treffer meldet `truncated=true`
- **Ort:** `tools/search_extractor.py:743-746` (`remaining -= 1; if remaining <= 0: truncated=True; break`)
  und `:716-718`; im Gegensatz zu `boundary_room` ohne weitere Matches.
- **Root-Cause:** Auch der letzte erlaubte Treffer setzt `truncated=True` und bricht ab, ohne zu
  pruefen, ob eine weitere Zeile/Datei ueberhaupt einen Treffer haette. (Konservativ, aber falsche
  Diagnose bei genau einem Treffer und `max_results=1`.)
- **Repro:** `probe_fallback.log` `text-fallback`: Dir mit `note.md` („foobar only match“):
  `pattern="foobar", max_results=1` -> `mode text-search`, `match_count=1`, `truncated=true`;
  `max_results=2` -> `truncated=false` (gleiches Ergebnis, nur Deckel anders).
- **Fixidee:** `truncated` erst setzen, wenn der Deckel erreicht **und** noch ein weiterer Treffer
  existiert (weiterlesen bis naechster Match oder Dateiende), oder `truncated` in
  `match_count_is_capped` umbenennen; mindestens `truncated` nur bei tatsaechlichem Cut.
- **Test-Vorschlag:** `test_text_fallback_exact_limit_not_truncated`: eine Datei/ein Treffer,
  `max_results=1` -> `truncated=false`; zwei Treffer, `max_results=1` -> `true`.

### B-08 — P3 — Nudge-Filter zaehlt fehlgeschlagene/fehlende `read_file`-Aufrufe und empfiehlt ein nicht existierendes Ziel
- **Ort:** `hooks.py:3101-3145` (`on_nudge_post_tool_call` wertet weder Ergebnis noch Existenz aus),
  `hooks.py:3056-3071` (`_is_code_losing_call` akzeptiert jeden Pfad mit Source-Endung).
- **Root-Cause:** `post_tool_call` zaehlt jeden `read_file`-Call mit `.py`-Pfad, auch wenn die Datei
  nicht existiert/der Read fehlschlaegt; der Nudge nennt dann `last_path` der fehlenden Datei.
- **Repro:** `probe_misc2.log` `nudge_docsdir`: 3x
  `on_nudge_post_tool_call(tool_name="read_file", args={"path": ".../docs/nope.py"})` ->
  `_NUDGE_STATE["nm"]["pending"]` gesetzt („3 code-lose Aufrufe … code_search op=overview path=…nope.py“),
  obwohl die Datei nie gelesen wurde; 3x `read_file` auf `.md` -> kein Pending (Filter wirkt).
  Kontrollen: `write_file` ohne Definition zaehlt nicht; neue Source-Datei erst ab 2. Write;
  `code_search` verwirft Pending ohne `emitted`-Verbrauch; max 3/Session (`emitted=3`).
- **Fixidee:** in `on_nudge_post_tool_call` fuer `read_file` (und `patch`) Ergebnis/Existenz pruefen
  (`kwargs.get("result")` Fehler erkennen oder `Path(path).is_file()`), bei Fehler/fehlender Datei
  nicht zaehlen; Nudge-Line nur mit existierendem Pfad bauen.
- **Test-Vorschlag:** `test_nudge_ignores_failed_read`: 3x read_file auf fehlende `.py` -> kein
  Pending; 3x auf existierende `.py` -> Pending.

### B-09 — P3 — search_files-Guard blockt trotz `file_glob` (Policy laesst durch): falscher Block fuer `.json`/`.md`-Filter
- **Ort:** `hooks.py:1627-1640` (`_search_files_guard` prueft `target`/`pattern`, aber nie
  `file_glob`); `policy.py:193-194` (`if args.get("file_glob"): return "passthrough"`).
- **Root-Cause:** 0.6.171 hat den `file_glob`-Passthrough nur in `decide_search`/Policy ergaenzt;
  der parallele pre_tool_call-Hook kennt das Feld nicht und blockt auch Suchen, die auf Nicht-Code
  Dateien (z.B. `*.json`, `*.md`) eingeschraenkt sind und die `code_search` nicht ersetzen kann.
- **Repro:** `probe_fg.log` `fb2`: `path=…/fb2/src` (enthaelt `app.py` + `data.json`),
  `search_files(pattern="alpha", target="content", file_glob="*.json")`:
  `policy.decide_search = "passthrough"`, `policy._search_files_replacement = false`,
  aber `hooks._search_files_guard` -> `{"action":"block", ...}`; ebenso `*.md`. Ohne `file_glob`
  blockt der Hook korrekt.
- **Fixidee:** in `_search_files_guard` frueh `if args.get("file_glob"): return None` (analog
  `decide_search`), oder dieselbe Funktion `decide_search` im Hook verwenden.
- **Test-Vorschlag:** `test_search_files_guard_honours_file_glob`: `file_glob="*.json"` -> kein
  Block; ohne `file_glob` -> Block.

## 4. Weitere gepruefte Rueckfallpfade (ohne neuen Befund)

- **Guards:** grep gequoteter Pfad blockt jetzt (R54-19 geheilt); `head -n`/`sed -n` ohne Ticket
  blocken (t4/R6), Template-/Pipeline-Faelle nicht erneut beanstandet. Read-only-Policy:
  `read_file` ohne Args -> `overview`, Hook blockt 200-Zeilen-Datei ohne Args; Bereichs-Loecher s. B-05.
- **Nudge-Filter:** `.md`-Read zaehlt nicht; `write_file` ohne Symbole zaehlt nicht; neu angelegte
  Source-Datei zaehlt erst ab zweitem Write; Pending-Anhang an Ergebnis funktioniert; `code_*`
  verwirft Pending ohne Session-Slot (`emitted=0`); Cooldown/max 3 (`emitted=3`) korrekt.
- **Kompakte symbols/overview:** `COMPACT_TRIGGER_CHARS=5500`; compact symbols liefert
  `symbol_count=57` von 180 mit `reason=compact_budget`, `missing_by_max_results=0`,
  `missing_by_budget=123`, Prefix ohne Loch; `max_results=5` normal (kein Compact);
  overview compact 153 von 160 mit `dropped=7`, omitted_variables, depth=0 wirkt,
  variables-only 500 -> `symbol_count=0`, `omitted_variables=500`, `status ok`, kein Crash;
  Syntax-Warnung bleibt (Tests + eigene Probe). Einziger Fehler im Zusammenspiel mit `pattern`:
  R55-15 (Kompaktmodus meldet faelschlich `max_results`-Kappung, in R55-15-Zeile dokumentiert).
- **Query-Hints:** kaputte Query in Datei/Verzeichnis/leerem Verzeichnis -> Fehler mit
  Zeile/Spalte/Beispiel/`op=symbols/search`; gueltige TS-Query im TS-Verzeichnis ohne Treffer ->
  `No matches`, kein falscher Syntaxfehler; Textdatei-Verzeichnis mit `query="foo(bar)"` -> Syntaxfehler
  (gewollt, `(`/`@` = TS-Syntax); `validate_query_syntax` gegen Default `python` bei reiner
  TS-Query in Docs-Ordner meldet „Invalid node type“ (Randnotiz, kein Datenfehler).
- **Textsuch-Fallback:** reine `.md`/`.txt`/`.rst`/endungslos -> `mode text-search`; grosse Datei >
  512 KB und NUL-Bytes werden uebersprungen; `max_results` greift; Randfaelle s. B-03/B-06/B-07/B-04.
- **R55-04/R55-05-Fallback:** `max_tokens=20000` + `focus=9000` bleibt unter 8192 B; kaputte
  Laufzeit einer unterstuetzten Sprache bleibt sichtbar `unparsed`/Warning.

## Bilanz

- **Fixwelle 0.6.165 (11 Fixes): 11 halten / 0 halten nicht.** Restluecken: B-01, B-02.
- **Offene P3 R54/R55 (27): 25 reproduziert (R54-18 teilweise), 1 geheilt (R54-19),
  1 bekannte Altlast (R54-20).**
- **Neue Rohbefunde Achse B: 9** = 1 P2 (B-01) + 8 P3 (B-02..B-09).
- Keine P1, kein Codebruch; alle neuen Befunde sind stille/falsche Diagnose- oder Guard-Rueckfallpfade
  mit eigenem Fixture-Nachweis.
