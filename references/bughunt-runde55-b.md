# Bughunt Runde 55 — Achse B: Regression + Fixwellen-Bilanz

Repo: `/home/jo/dev/plugins/code_intel` @ `263b851` (0.6.164), Fixwelle 54 = `26c6567`
(Basis `8466c8e` = 0.6.163). HUNT-ONLY: kein Code geaendert, nur Proben/Bericht.
Harness: `env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins
HERMES_HOME=$(mktemp -d) TMPDIR=/dev/shm ~/.hermes/hermes-agent/venv/bin/python3 <probe>`;
erste Zeile `code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py`,
`_fmt.set_output_mode('json')`, Dispatcher ueber
`ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)`.
Skripte/Ausgaben: `~/.hermes/cache/scratch/r55/b/` (`probe_*.py`, `out/*.txt`).

## Fixwellen-Bilanz (Fixwelle 54, R54-01..R54-13)

| Fix | deklarierter Ort / Umfang | Messung | Urteil |
|---|---|---|---|
| R54-01 | CR-only in AST-Ops, format, batch, migration, rename, refactor (`_offsets.py`, `base.py`, `insert/move/safe_delete/replace_body`, `batch.py`, `migration.py`, `refactor_extractor.py`, `pattern.py`, `lsp/bridge/server.py`, `lsp/tools_handler.py`) | CR-only replace/insert/delete/move + CRLF-Multibyte-Offsets + `line_starts`/`_apply_edits_by_file` korrekt (`probe_b01.py` Cases 2,4,5,6,7; `probe_b02b_move.py`); Read-Pfade s. B-06 | haelt (Schreibpfade) |
| R54-02 | Dekorator-Spanne aus `decorated_definition` (`decorator_start_byte`) fuer insert/delete/move; Triple-String/Backslash | insert_before/after, safe_delete, move mit Triple-String+Backslash und CR-only korrekt (`probe_b02_deco.py`, `probe_b02b_move.py`); **replace_body** nutzt weiter eigenen Roh-Parse → B-01 | haelt nicht (Rueckfallpfad replace_body CR-only) |
| R54-03 | Call-Graph Parser-Ausfall: `CallGraphParseUnavailable`, kein Digest-Persist, Marker-Heilung, `unparsed`/`warning`+repo_map | Missing-Parser-Pfad wirft/loescht/zaehlt (Tests + `probe_b03_cg.py`); **Regression** fuer .c/.cpp/.h/.antt → B-03, I/O-Luecke B-05 | haelt nicht (Regression) |
| R54-04 | `find` Umlaute: `\w+` + NFKD-Fold | `fördern/überprüfen/FÖRDERN` je 2 Treffer, Tokens `fordern`/`uberprufen`; ASCII-Fold matcht ebenfalls (`probe_b04_find.py`) | haelt |
| R54-05 | `code_action` Symlink-/Write-Guard vor Bridge | Symlink-Pfad `error Write denied: ... is a symlink to ...`; normale Datei und Datei ausserhalb Root weiter `ok` (`probe_b05_misc.py`) | haelt |
| R54-06 | `replace_body._body_starts_with_decorator` (Kommentarzeilen ueberspringen) | LF+Latin-1: Kommentar+`@new` mit `include_decorators=False` abgelehnt, `True` ersetzt `@old` durch Kommentar+`@new` (`probe_b02_deco.py`) | haelt (Kombination mit CR-only via R54-02-Luecke, s. B-01) |
| R54-07 | `search_by_error` Endungen aus `_EXT_TO_LANG` | 12-Dateien-Dir: `files_scanned=11` inkl. `.pyi/.mjs/.cjs/.mts/.cts/.js/.ts/.tsx/.rs/.rt`, `.txt` ausgeschlossen, keine Fehler (`probe_b05_misc.py`) | haelt |
| R54-08 | Import-Graph I/O: `unreadable` wirft, nicht cachen; fehlende Datei `[]` | chmod-000: `parse_imports_in_file`/`for_project` raise `ImportParseUnavailable`, keine DB; fehlende Datei `[]`; nach chmod zurueck Edges da (`probe_b08_import.py`); Nebenwirkung B-04 | haelt (mit Nebenwirkung B-04) |
| R54-09 | `find` language validiert+casenormalisiert, `candidate_count: 0`, name_hit foldet | `Python/PYTHON/python` ok, `ts`/`banana` error mit Liste, `markdown` ok, `candidate_count: 0` im Leer-Pfad (`probe_b04_find.py`) | haelt |
| R54-10 | repo_map rendert gegen echtes Ausgabelimit, Budget iterativ | Default `max_tokens=2000`: `ok`, 7511 B, `map` 6239 (kein 81-Zeichen-Schnitt). `max_tokens=20000`: `partial`, `map` 81 B, `truncated.strings=["map"]` → B-02 | haelt nicht (Randfall grosses max_tokens/focus) |
| R54-11 | framework categories validiert (lower/strip/dedupe, Fehlertext) | `bogus`/`1` error mit Liste inkl. `other`; `Backend`/` backend ` ok; Duplikate dedupliziert; `other` ok (`probe_b05_misc.py`); `[""]`→alle (Randnotiz) | haelt |
| R54-12 | `_reconcile_count` patterns/sessions/export; history-Kappung sichtbar | patterns: 187 total → 36 geliefert, `count=36`, `count_before=187`; export: 30/600 vor, 8/40 geliefert+Zaehler 8/40; history: `count=37=deliv`, `total_sessions=60` (`probe_b12*.py`, `probe_b13_p3.py`); `truncated`-Stufe s. B-07 | haelt (Randbefund B-07) |
| R54-13 | Whitespace-Pflichtfeld im Namespace-Required-Check | `find query="   "` → error `missing_field`; `workspace_symbols query="   "` → `missing_field`; `path="   "` weiter eigener „kein Ziel“-Check (`probe_b12b.py`) | haelt |

**Bilanz: 10 halten / 3 halten nicht** (nicht: R54-02, R54-03, R54-10).
Zusaetzlich 7 neue Rand-/Nebenwirkungsbefunde B-01..B-07.

## Befunde

### B-01 — P2 — `replace_body` auf CR-only: `include_decorators=True` + neuer Dekorator doppelt dekoriert
- **Ort:** `tools/ast_edit_tools/replace_body.py:281-292` (Roh-Parse fuer `_decorator_span_start`), `:308-310`;
  `tools/ast_edit_tools/base.py:221-245` (`decorator_start_byte` vorhanden, aber hier ungenutzt).
- **Repro:** `probe_b01.py` CASE1 (Fixture im Skript, `/dev/shm/r55probe_b01/cr_dec.py`).
- **Messwerte:** Input `@old\rdef target(x):\r    return x\r\rdef after():...`; Aufruf
  `code_edit op=replace_body symbol=target new_body="@new\ndef target(x):\n    return 9"
  include_decorators=True dry_run=False` → `status ok`, Datei:
  `@old\r@new\rdef target(x):\r    return 9\r\rdef after():...` (alte+neue Dekoration).
  CRLF (`CASE2`) und Latin-1 (`CASE3`) ersetzen `@old` korrekt.
- **Root-Cause:** `replace_body` baut `_decorator_span_start` mit `_p2.parse(source_bytes)`
  auf Rohbytes/Original-`start_byte`; tree-sitter parst CR-only als eine Zeile, der
  Knoten bei `start_byte` hat keinen `decorated_definition`-Parent → `None`.
  `_find_symbol_in_ast` liefert dafuer `decorator_start_byte` (R54-02) aus dem
  normalisierten Parse, `replace_body` verwendet ihn nicht. Ergebnis parst (zwei
  gueltige Dekoratoren) → keine Syntax-Ablehnung, still falsche Semantik.

### B-02 — P2 — R54-10 haelt nicht: `repo_map` mit `max_tokens=20000` (oder langem `focus`) schneidet `map` wieder auf 81 Zeichen
- **Ort:** `tools/repo_map.py:410-422` (Shrink-Schleife), `:402` (`focus` roh im Payload),
  `namespaces.py:1616-1629` + `_limits.cap_output` (danach String-Schnitt).
- **Repro:** `probe_b10_repo.py`, `probe_b10b.py`, `probe_b10c.py` (15 Dateien/375 Funktionen in `/dev/shm/r55probe_b10/proj`).
- **Messwerte:** `max_tokens=2000` → `ok`, bytes 7511, map_len 6239, est 1560, budget 2000;
  `max_tokens=20000` → `partial`, bytes 1109, **map_len 81**, `truncated={"strings":["map"]}`,
  est 1910, budget 15552. Direkter `build_repo_map(..., max_output_bytes=7872)` liefert
  JSON 8982 B (>7872). Trace: 16 Render-Budgets 20000→15552, jedes Mal `(budget=..., est=1910, maplen=7639, size=8982)`;
  `focus='x'*9000` → `partial`, map_len 81, focus_len 81.
- **Root-Cause:** Die Schleife senkt `budget` je Iteration nur um `over/4` (hier 278 Token),
  waehrend das Rendering bei Budgets weit ueber ~1910 unveraendert bleibt (7640-Zeichen-Map);
  nach 16 Schritten steht `budget=15552`, JSON 8982 B > `max_output_bytes` 7872.
  `cap_output` schneidet die Hauptzeichenkette dann auf 80/81 Zeichen. `focus` wird
  ungezaehlt in den Payload geschrieben und kann das Limit allein reissen.

### B-03 — P2 — Regression R54-03: jede gesunde Installation meldet C/C++/`.antt`-Dateien als „unparsed / dependencies missing“, repo_map `call_graph_truncated=true`
- **Ort:** `_call_graph.py:362-364` (Scan ueber `_EXT_TO_LANG`), `:258-263` (`_setup_query(lang) is None` → raise),
  `tools/repo_map.py:93` (`cg_truncated = truncated or unparsed`).
- **Repro:** `probe_b03_cg.py` (`/dev/shm/r55probe_b03/cproj` mit `main.c`, `main.cpp`, `x.antt`, `ok.py`).
- **Messwerte:** `ensure_call_graph` → `{"files":1,"defs":1,"calls":0,"changed":1,"unparsed":3,"warning":"3 file(s) could not be parsed (parser/dependency unavailable?) — not cached, retried next run: tree-sitter parser/query unavailable for language 'c' — code-intel dependencies missing in this Python runtime"}`;
  `files`-Tabelle enthaelt nur `ok.py`; `repo_map` → `status ok`, `call_graph_truncated=True`, `included=4,total=4`.
- **Root-Cause:** `_EXT_TO_LANG` fuehrt `.c/.cc/.cpp/.cxx/.h/.hpp/.antt`; dafuer existieren
  weder Grammatik in `_init_languages` noch Query in `_SYMBOL_QUERIES`/`_CALL_NODE_TYPES`
  (auch vorher nie unterstuetzt). Vor R54-03 wurden sie still als 0 defs/0 calls gecacht;
  jetzt wirft `CallGraphParseUnavailable` bei jedem Lauf, erzeugt eine falsche
  „dependencies missing“-Warnung und setzt in jedem C/C++-Repo `call_graph_truncated=true`.

### B-04 — P3 — Nebenwirkung R54-08: eine unlesbare Datei bricht den gesamten Import-Graph (alle Kanten weg), statt nur diese Datei zu ueberspringen
- **Ort:** `_import_graph.py:408-428` (`parse_all` propagiert ohne Per-Datei-Fang), `:606-610` (`for_project` ruft `parse_all()` vor `persist`);
  Konsumenten: `tools/repo_map.py:96-123` (faengt alles → `{}`), `code_graph dependency_graph` (Fehler).
- **Repro:** `probe_b08_import.py` (Projekt `a.py→b.py`, `c.py→b.py`, `u.py` chmod 000).
- **Messwerte:** gesund: `a.py→b.py`, `c.py→b.py`; mit `u.py` chmod 000:
  `ImportGraph.for_project` wirft `ImportParseUnavailable: cannot read .../u.py (unreadable)`,
  `g2.db` nicht angelegt; `code_graph op=dependency_graph` → `status error` (Gesamtfehler);
  `repo_map` → `status ok` (4 Dateien im Map) ohne Import-Kanten (Fehler nur debug).
- **Root-Cause:** Der R54-08-Fix wirft korrekt statt 0 zu cachen, behandelt den Fehler aber
  nicht dateiweise: `parse_all` bricht beim ersten unlesbaren File ab, `persist` laeuft nie,
  alle bereits geparsten Dateien verlieren ihre Kanten mit. Vorher blieben wenigstens die
  Kanten der lesbaren Dateien erhalten.

### B-05 — P3 — R54-03-Restluecke: I/O-Fehler im Call-Graph bleiben still, alte Zeilen/Digest werden weiter serviert
- **Ort:** `_call_graph.py:386-391` (`seen.add(rel)` vor `read_bytes`; `except OSError: continue`).
- **Repro:** `probe_b13_p3.py` (erst gesund indexieren, `chmod 000`, `utime`; zweites Projekt nur unlesbare Datei).
- **Messwerte:** danach `ensure_call_graph` → `{"files":1,"defs":1,"calls":0,"changed":0,"unparsed":0}`
  (keine Warnung), `files`-Tabelle weiter `('a.py',)`, `defs` weiter 1 (alte Werte); frisches Projekt
  mit nur chmod-000 `u.py` → `{"files":0,"defs":0,"calls":0,"unparsed":0}`, keine Warnung.
- **Root-Cause:** Der Parser-Fehlerpfad (R54-03) loescht Zeilen und zaehlt `unparsed`, der
  I/O-Fehlerpfad nicht; `seen.add` verhindert zusaetzlich die Complete-Bereinigung. Ein
  geaenderter, unlesbarer File behaelt so seinen alten Call-Graph still. Analog zu R54-08,
  aber nicht mitgezogen.

### B-06 — P2 — R54-01-Restluecke: Lesepfade (`symbols`, `document_symbols`, Call-Graph) liefern auf CR-only-Dateien ueberall Zeile 1
- **Ort:** `tools/symbols.py` (`extract_symbols`/Parser auf Rohbytes), `_call_graph.py:250-309`
  (`extract_file_call_graph`), `tools/lsp/tools_handler.py` document_symbols; Normalisierung
  existiert nur in `tools/ast_edit_tools/base.py:_prepare_parse` (Schreibops).
- **Repro:** `probe_cr_read.py` (`m.py` mit `\r`-Zeilen: `a()` ruft `b()`).
- **Messwerte:** `code_search op=symbols` → `[('a',1,1),('b',1,1)]`;
  `code_lsp op=document_symbols` → `[('a',1),('b',1)]`; Call-Graph-DB
  `defs=[('a',1,1),('b',1,1)]`, `calls=[('a','b',1)]`.
- **Root-Cause:** tree-sitter trennt nur an `\n`; CR-only-Datei = eine Zeile. R54-01 hat die
  Newline-Normalisierung nur in die AST-Schreibops und LSP-Bridge-Zeilenrechnung gelegt,
  nicht in Symbol-/Call-Graph-Extraktion. Zeilennummern in JSON/DB sind falsch (1 statt 1/4).

### B-07 — P3 — R54-12-Randfall: `history.truncated` meldet nach Byte-Cap `of: 50`, obwohl `total_sessions: 60`
- **Ort:** `namespaces.py:1624` (`_reconcile_count(cap_output(...))`), `bughunt/tools/history.py:51-69`;
  `cap_output` ueberschreibt `truncated` (Vorstufe landet in `truncated_before_cap`), `_reconcile_count`
  korrigiert nur `count`.
- **Repro:** `probe_b13_p3.py` (60 Sessions in Temp-HERMES_HOME, `bughunt op=history limit=1000`).
- **Messwerte:** geliefert 37, `count=37`, `count_before_truncation=50`, `total_sessions=60`,
  `truncated={"dropped":13,"of":50,...}`, `truncated_before_cap={"dropped":10,"of":60,"scope":"sessions"}`.
- **Root-Cause:** Top-level `truncated` beschreibt nur die zweite (cap_output-)Stufe
  (50→37); die erste Kappung (60→50 durch `limit=min(limit,50)`) steht nur in
  `truncated_before_cap`. 37+13=50≠60 — irrefuehrend, obwohl `total_sessions` die
  Aufloesung liefert.

## Offene P3 R54-14..R54-34 (Nebenwirkung/Teilheilung)

Alle 21 reproduziert bzw. per Diff-Hunk geprueft; **keine Teilheilung durch Fixwelle 54**.
`probe_p3_14.py`, `probe_p3_spot.py`, `probe_b13_p3.py` + `git diff 26c6567^ 26c6567 -- <datei>`.

| ID | Kurz | Status / Beleg |
|---|---|---|
| R54-14 | Dry-Run ignoriert Ziel-Kodierung | unveraendert (`probe_p3_14`: dry `ok` match 1/file_errors 0; apply `partial` file_errors 1 latin-1/€; Diff nur Newline) |
| R54-15 | migration Dry-Run Kopf 0 Fehler | unveraendert (`probe_p3_spot`: dry `ok` errors 0 rule_error_count 0, `results[0].errors` SyntaxError; Diff nur Newline) |
| R54-16 | migration Symlink-only-Dir | unveraendert (`probe_p3_spot`: `ok`, matches 0, skipped [] count 0; Diff nur Newline) |
| R54-17 | cleanup_old_sessions protected doppelt | unveraendert; `bughunt/core/persistence.py` nicht im Fix-Commit |
| R54-18 | Guard head/tail -c | unveraendert; `hooks.py` nicht im Fix-Commit |
| R54-19 | Guard grep gequoteter Pfad | unveraendert; `hooks.py` nicht im Fix-Commit |
| R54-20 | 7 Editor-Ops im Prompt unerreichbar | unveraendert; `__init__.py` nicht im Commit, `namespaces.py`-Hunks nur required/reconcile |
| R54-21 | todo `include_extensions=[]` | unveraendert; `tools/git.py` nicht im Fix-Commit |
| R54-22 | search_index `_graph_edges` falscher DB-Pfad | unveraendert; `search_index.py:375-377` vom Diff nicht beruehrt |
| R54-23 | search_index unlesbare Datei behaelt alte Chunks | unveraendert; `search_index.py:283-294` (`seen.add` vor `read_bytes`, OSError `continue`), Diff-Hunks nur Tokenizer/language/name/candidate |
| R54-24 | find leere Treffer bei truncated-Index ohne Hint | unveraendert; `search_index.py:487-496` unveraendert bis auf `candidate_count: 0` (Diff-Zeile 491) |
| R54-25 | backup_dir nur Dashboard validiert | unveraendert; `_offsets.py`-Diff nur neue Newline-Helfer (Z. 73-93), `_settings.py` nicht im Commit |
| R54-26 | Lexical-Maske Regex-Backtick/Go-Raw | unveraendert; `base.py`-Hunks (alt 21-66,178-191,265-315,355-386,459) treffen `_code_only_text` (566,738) nicht |
| R54-27 | repo_map max_tokens<50 + Footer | unveraendert (`probe_b10`: max_tokens=10 → `ok`, budget 50, est 0; map mit Footer 90 Zeichen ungezaehlt; 15-Dateien-Probe) |
| R54-28 | repo_map focus unbekannt/absolut personalized true | unveraendert (`probe_p3_spot`: focus `does_not_exist_xyz` und `/etc/passwd` → `ok`, `personalized=True`; zusaetzlich B-02) |
| R54-29 | „0 means unlimited“ widerspruechlich | unveraendert (probe_p3_spot: repo_map max_tokens=0 `max_tokens must be >= 1`; history limit=0 `limit muss >= 1 sein`; generische Doku bleibt) |
| R54-30 | find kind=function falscher Op-Name | unveraendert (`probe_p3_spot`: error `op 'code_find' does not accept kind='function'`, `ignored ['kind']`) |
| R54-31 | advanced-Sentinel/Fehlerliste | unveraendert; Namespaces-Diff-Hunks nur required/reconcile/path |
| R54-32 | bughunt pattern ignored `action` | unveraendert (`probe_p3_spot`: nested pattern → `ignored_fields:['action']`, status partial, count 36) |
| R54-33 | ui_gap Datei „Path not found“ | unveraendert (`probe_p3_spot`: existierende Datei → error `Path not found: .../a.py`; `ui_gap.py` nicht im Commit) |
| R54-34 | bughunt finding `code_finding`/Bereich | unveraendert; Namespace-Line-Guard-Zeilen nicht im Diff-Hunk; `_guards.py`/`session.py` nicht im Commit |

## WIDERLEGT

- **R54-04/09 Tokenizer/Sprachfilter**: NFKD-Fold vs. FTS5 `remove_diacritics 2` geprueft
  (ä/ö/ü/ß, Grossschreibung, ASCII-Gegenprobe, leeres Ergebnis mit `candidate_count: 0`);
  keine falsch-negativen Treffer, Sprachliste deckt Docs (`markdown/rst/text`) ab.
- **R54-01 CRLF-Offset-Map**: kein Off-by-one/Mojibake bei Multibyte (`äöü😀`) vor dem Symbol
  in replace/delete; CR-only bleibt CR-only; BOM+CR-Dekorator-Inject korrekt.
- **R54-02 Dekorator-Spanne** fuer `insert_before/after`, `safe_delete`, `move` mit
  Triple-String- und Backslash-Dekorator (LF und CR-only): Dekorator bleibt am Symbol,
  wandert mit bzw. wird geloescht; **nicht** widerlegt ist nur der `replace_body`-Pfad (B-01).
- **R54-05 Guard**: Read-only-List-Pfad von `code_action` wird nicht unnoetig geblockt
  (normale Datei `ok`; Datei ausserhalb Workspace `ok`; nur Symlink verweigert).
- **R54-11 `other`/Case/Dedupe**: `['other']` wird akzeptiert (kein falscher Reject),
  `['Backend']`, `[' backend ']`, Duplikate; Randfall `[""]`→alle Kategorien nur notiert.
- **R54-12 Zaehler**: patterns/export/history primaere Zaehler stimmen mit gelieferten Listen
  (B-07 betrifft nur die verschachtelte `truncated`-Stufe, nicht `count`).
- **R54-13 Pflichtfeld**: `find`/`workspace_symbols` mit Leerzeichen-Query abgelehnt;
  `path="   "` behaelt bewusst eigene „kein Ziel“-Meldung (R45-C-10-Vertrag).
- **Keine Regression durch `_prepare_parse`-Normalisierung fuer CRLF-UTF-8** in den
  getesteten Edit-Ops (Bytes und Zeilenenden erhalten).
