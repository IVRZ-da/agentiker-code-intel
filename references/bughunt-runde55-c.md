# Bug-Hunt Runde 55 — Achse C (Grenzargumente, Vertraege, Op-Screening)

Basis: `code_intel` 0.6.164, HEAD `263b851`, Fixwelle 54 (`26c6567`, Basis `8466c8e`).
Hunt-only: kein Code geaendert. Alle Proben in Frischprozessen mit
`/home/jo/.hermes/hermes-agent/venv/bin/python3`,
`env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) TMPDIR=/dev/shm`,
`code_intel.__file == /home/jo/dev/plugins/code_intel/__init__.py`, `_fmt.set_output_mode('json')`.
Katalog: `build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)`
+ `build_tool_specs` (8 Gruppen, 74 Ops). Fixtures: `~/.hermes/cache/scratch/r55/c/fixtures/{proj,big,empty}`.
Zusaetzlich ausgewertet: `/dev/shm/r55_ops.json` (74 Ops, summary ok 61 / error 13 / semantisch 2;
alle Abweichungen sind bekannte Altlasten: 7 legacy-only LSP-Ops, `call_hierarchy format=text`,
`dependency_graph direction=both`, `completion character:null`, `blast_radius depth_note:null`,
`repo_map`/`framework` mit Datei-Pfad aus dem Screening-Fixture).

## Befunde

### C-01 — P2 — `bughunt op=list`: Zaehler nach cap_output nicht abgeglichen (R54-12-Restluecke)
**Datei:Zeile:** `namespaces.py:769-781` (`_reconcile_count` kennt nur `patterns`/`sessions`);
`bughunt/tools/session.py:420-425` (list zaehlt vor dem Deckel)
**Titel:** `bughunt op=list` liefert 21/46 von 60 Findings, meldet aber `count:60`, `open_count:60`, `counts_by_severity:{P3:60}` ohne Abgleich.
**Repro:** Echte Session in frischem `HERMES_HOME` anlegen (`op=start`, 60x `op=finding` mit
severity=P3, category=other, file=fN.py), dann `bughunt(op='list', session_id=...)`.
**Messwerte:** Antwort 7662 Bytes, `status:"partial"`, `findings_len:21`, `truncated:
{dropped:39, of:60}`, aber `count:60`, `total:60`, `open_count:60`,
`counts_by_severity:{"P0":0,"P1":0,"P2":0,"P3":60,"INFO":0}`,
`counts_by_severity_all:{"P3":60}`. Mit kompakteren Fake-Findings: 46 geliefert, weiter
`count:60`/`open_count:60`/`counts_by_severity:{P3:60}`. `severity`-/`status`-Filter wurden
bei Fake-Core faelschlich abgelehnt (`not allowed` in `_filter_error`, weil FakeCore keine
Konstanten hat — im echten Core vorhanden, kein Befund).
**Root-Cause:** `cap_output` kappt `findings` (Default-Deckel `max_items=50`/8 KB), aber
`_reconcile_count` hat keinen Zweig fuer `findings` und passt `count`/`open_count`/
`counts_by_severity*` nicht an. R54-12 hat nur `patterns` und `sessions` nachgezogen.

### C-02 — P2 — Legacy-Fassade prueft Pflichtfelder/Leerzeichen nicht (R54-13-Restluecke)
**Datei:Zeile:** `_legacy_facade.py:283-309` (`_arg_problem` reicht nur an `_validate_params`),
`_legacy_facade.py:353-355`; fehlender `required`-Check vgl. `namespaces.py:1457-1470`
**Titel:** R54-13 wirkt nur im Namespace-Dispatcher; direkte `code_*`-Tools (Legacy, `CODE_INTEL_NAMESPACES=0`) akzeptieren Leerzeichen-Pflichtfelder und fehlende Pflichtfelder.
**Repro/Messwerte (Legacy-Handler direkt, JSON-Modus, Fixture `proj`):**
- `code_workspace_symbols {"query":"   ","path":proj}` -> `status:"ok"`, `method:"lsp"`,
  liefert Symbol `greet` (1 Treffer) fuer eine Leerzeichen-Query. `query":"add"` -> 0 Symbole.
- `code_search_by_error {"error":"   ","path":proj}` -> `status:"ok"`, `total:0`,
  `files_scanned:4`.
- `code_query {"intent":"   ","path":proj}` -> `status:"ok"`.
- `code_insert_before {"path":app.py,"symbol":"add","code":"   "}` und `code_insert_after`
  -> `status:"ok"`, `dry_run:true`, Vorschau mit Leerzeichen-Einfuegung.
- `code_search_by_error {}` (required `path,error`) -> `status:"ok"`, `total:0`.
- `code_repo_map {}` -> `status:"ok"`, scannt cwd (54 Dateien); `code_symbols {}` -> `partial`,
  `count:14`; `code_overview {}` -> `partial`, `count:14`; `code_index {}` -> `ok`; auch
  `code_workspace_summary {}`, `code_impact {}`, `code_hot_paths {}`, `code_cycle_detector {}`,
  `code_unused_finder {}`, `code_duplicates {}`, `code_security_scan {}`, `code_dependency_risk {}`,
  `code_graph_query {}` liefern ohne Pflichtfelder `ok`/`partial` statt Fehler.
**Root-Cause:** `namespaces._validate_params` prueft nur Typ/Enum/negative Deckel, keine
`required`-Liste und kein `strip()`. R54-13 hat den `required`-Whitespace-Check nur in
`namespaces.py:_run` ergaenzt; `_legacy_facade._arg_problem` nutzt denselben Helfer ohne
`required`-Pruefung, weshalb fehlende/blanke Pflichtfelder bis in Handler (Defaults `"."`
bzw. cwd) durchlaufen.

### C-03 — P3 — `code_search op=symbols`: Pattern-Filter erzeugt falsches `truncated`/`partial`
**Datei:Zeile:** `tools/symbols_extractor.py:245-252` (`total > len(symbols)` -> `truncated`)
und `:606-617` (`stats["total"] = total_found` vor Pattern-Filter), Filter `:736-738`
**Titel:** Ein Pattern, das gar nichts trifft, meldet `status:"partial"`, `truncated: {dropped: 4, of: 4}` und Hinweis „Raise max_results to see the rest“.
**Repro:** `code_search(op='symbols', path='.../proj/src/app.py')` -> 4 Symbole,
`status:"ok"`, `total_symbols:4`. Mit `pattern:"add"` -> 1 Symbol, `total_symbols:4`,
`truncated:{dropped:3, of:4, hint:"Raise max_results to see the rest."}`, `status:"partial"`,
`reason_code:"truncated"`. Mit `pattern:"zzzznope"` -> 0 Symbole,
`message:"No symbol matched pattern 'zzzznope'..."`, `total_symbols:4`,
`truncated:{dropped:4, of:4,...}`, `status:"partial"`.
Kontrast: `kind:"function"` -> 2 Symbole, `total_symbols:2`, `status:"ok"` (Filter vor total).
**Root-Cause:** `_symbols_extract_single` setzt `stats["total"]` auf die Zahl *vor* dem
Pattern-Filter; `_format_symbols_output` interpretiert `total > len(symbols)` als Deckel-
Kuerzung. Der Agent bekommt eine falsche `partial`-Diagnose und den untauglichen Rat,
`max_results` zu erhoehen.

### C-04 — P2 — `code_search op=symbols` Verzeichnis-Scan stoppt still bei `max_results`
**Datei:Zeile:** `tools/symbols_extractor.py:745-768` (Bruch bei `count >= max_results`,
`done` nie gemeldet), Ausgabe `:829-836` ohne `truncated`/`scan_truncated`
**Titel:** Verzeichnis-Scan ueber 40 Dateien/600 Symbole liefert mit `max_results=20` nur 2 Dateien/30 Symbole als `status:"ok"` ohne Truncation-Hinweis.
**Repro:** Fixture `big`: 40 Python-Dateien x 15 Funktionen = 600 Symbole.
`code_search(op='symbols', path=big, max_results=20)`.
**Messwerte:** 4975 Bytes, `status:"ok"`, `file_count:2`, `total_symbols:30`,
`results` 2 Dateien (20 Symbole, im zweiten File auf 5 gekuerzt), **kein** `truncated`-Feld.
`max_results=200` (Default): `file_count:14`, `total_symbols:210` (nur 14 von 40 Dateien
besucht; der Rest fehlt still). Erst der Namespace-Byte-Deckel setzt in beiden Faellen ein
generisches `truncated` (bei `max_results=50`: 4806 Bytes, `status:"partial"`,
`truncated.dropped:2, of:4`, also nur bezogen auf die 4 besuchten Dateien).
Mit `max_results=0`: `file_count:40`, `total_symbols:600` (korrekt).
**Root-Cause:** Der Verzeichniszweig bricht bei `count >= max_results` ab, ohne einen
`truncated`-Block oder `scan_truncated` zu setzen, und `total_symbols` zaehlt nur die
tatsaechlich besuchten Dateien (`total_before_filter`). Der Aufrufer kann „Projekt hat
2 Dateien/30 Symbole“ nicht von „Scan abgebrochen“ unterscheiden.

### C-05 — P3 — `framework categories=[]` (oder nur Leerstrings) hebt den Filter still auf (R54-11-Restluecke)
**Datei:Zeile:** `tools/framework_op.py:91-108` (`cleaned or None`), vgl. `tools/framework_detect/loader.py:94`
**Titel:** Eine explizit leere Kategorienliste wird als „kein Filter“ behandelt und liefert das volle Framework-Profil mit `status:"ok"`.
**Repro:** `code_meta(op='framework', path=proj, categories=[])` und
`categories:["","  "]` auf Fixture mit `package.json` (react).
**Messwerte:** beide `status:"ok"`, `profile.frameworks` enthaelt
`frontend/language/package_manager` (identisch zu Aufruf ohne `categories`); auch
`detect_frameworks(path, categories=[])` liefert alle Kategorien. Unbekannte Kategorien
werden dagegen korrekt abgelehnt (`["bogus"]` -> error „Unknown category“); `["BACKEND"]`
wird akzeptiert und filtert. `categories=["backend","backend"]` dedupliziert korrekt.
**Root-Cause:** `cleaned` wird nach dem Entfernen leerer Eintraege mit `or None` auf
„nicht gesetzt“ abgebildet; R54-11 validiert nur nicht-leere unbekannte Kategorien.
Ein explizites `[]` sollte entweder Fehler (`missing_field`/`invalid_param`) oder ein
leeres Profil ergeben, nicht den Filter still entfernen (gleiche Klasse wie R54-21
`todo_finder include_extensions=[]`).

### C-06 — P3 — `workspace_symbols` auf leerem Verzeichnis nennt falschen Grund
**Datei:Zeile:** `lsp/tools_handler.py:472-488` (`_wss_find_anchor_file` -> `_detect_language_for_lsp` -> `fmt_err`)
**Titel:** `workspace_symbols` auf einem Projekt ohne Quelldateien meldet „Could not auto-detect language. Pass language= explicitly.“; mit `language=python` folgt „No LSP bridge available …“.
**Repro:** `code_meta(op='workspace_symbols', path='.../fixtures/empty', query='add')`.
**Messwerte:** ohne `language`: `status:"error"`,
`error:"Could not auto-detect language. Pass language= explicitly."`;
mit `language:"python"`: `status:"error"`,
`error:"No LSP bridge available for language=python. Use search_files ..."`;
mit `language:"typescript"`/`"bogus"` ebenso. Verzeichnis mit nur `.xyz`-Datei identisch.
**Root-Cause:** Der gewaehlte Anker ist das leere Verzeichnis; `_detect_language_for_lsp`
findet keine Sprache und schliesst faelschlich auf eine fehlende Sprachangabe. Die
empfohlene Abhilfe (`language=` setzen) fuehrt nicht zu einem Ergebnis; korrekt waere
„keine Quelldateien“ bzw. `status:"ok"` mit `total_returned:0`/`files_scanned:0`.

## WIDERLEGT / gepruefte, unauffaellige Bereiche

- **Namespace-Grenzmatrix 512 Calls** ueber alle 8 Gruppen/74 Ops: unbekannter/leerer
  `op`, `advanced` ohne/mit falschem `subop`, `help`/`help query` ohne Auffaelligkeit;
  Pflichtfelder fehlend -> Fehler (ausser Ops ohne deklarierte Pflichtfelder:
  `metrics` dokumentiert cwd-Default, `bughunt history/pattern` haben optionale Defaults);
  **required-Whitespace 33/33 Faelle** -> `error`/`reason_code:missing_field` (R54-13 im
  Namespace wirkt); falsche Typen fuer Pflichtfelder (94 int/str-Faelle) und optionale
  Integer/Boolean-Felder (102 Faelle) -> alle `error`/`invalid_param`; Enum-Bogus
  (30 Faelle) und Item-Enum-Bogus -> `error`; keine Handler-Exception in 512 Calls.
- **`find` (R54-09/R54-04):** `language` case-insensitiv (`Python`, `PYTHON`),
  `language="banana"` -> Fehler mit gueltiger Liste; 0 Treffer -> `status:"ok"`,
  `hits:[]`, `candidate_count:0`; leere/`"   "`-Sprache wird als Auto behandelt (liefert
  gueltige Treffer, kein stiller Null-Lauf). `path` fehlt/leer/whitespace -> Fehler;
  nicht existenter Pfad -> Fehler. Umlaut-Query bleibt ueber `_query_tokens` abgedeckt.
- **`search_by_error` (R54-07):** Fixture mit `.mjs/.cjs/.mts/.cts/.pyi/.jsx/.tsx`:
  `files_scanned:7`, `total:5` fuer `RangeError`, `.pyi`-`ValueError` gefunden.
  Kein Treffer -> `status:"ok"`, `total:0`; leeres Verzeichnis -> Fehler
  „No source files found“ (sichtbar).
- **`repo_map` (R54-10):** Fixture 40 Dateien/600 Symbole: `max_tokens` 50/51/2000/20000/1e9
  (Clamp auf 20000) liefern 7512-7662 Bytes <= 7872-Budget, `status:"ok"`, `map` intakt,
  `included_files+dropped_files==total_files` (13+27=40). `max_tokens=2000` ->
  `budget_tokens:1702`, `estimated_tokens:1609`. Sehr grosse Werte 1e9 sind geklemmt,
  Loop terminiert. Der bekannte P3 R54-27 (Footer nicht in `estimated_tokens`) bleibt
  offen, wird hier nicht neu gezaehlt.
- **`export` (R54-12):** JSON (`big`): `status:"partial"`, `total_files:9` ==
  `len(symbols_by_file)`, `total_symbols:27` == Summe gelieferter Symbole,
  `total_files_before_truncation:40`, `total_symbols_before_truncation:600`.
  Markdown: `total_symbols:600` + `truncated.dropped:550/of:600` + Warnung
  „Showing 50 of 600“/`partial:true` — vollstaendig offengelegt, kein stiller Zaehler.
- **`history`/`pattern` (R54-12):** Fake-Core mit 60 Sessions: `limit=10` -> 10 delivered,
  `count:10`, `total_sessions:60`, `truncated:{dropped:50,of:60,scope:"sessions"}`;
  `limit=100` -> 50 delivered + `truncated` (nicht mehr still). 120 Patterns:
  Kurzform 37 delivered/`count:37`/`count_before_truncation:120`; `full=True` 31/`count:31`;
  `list_custom` 0/`count:0`. (`history` mit sehr langen Sessions verschiebt den
  Handler-Truncation-Block nach `truncated_before_cap` und setzt ein Byte-Cap-`truncated`
  mit `of:50`; `total_sessions:60` und `count` sind konsistent — als Beobachtung notiert,
  kein eigener Befund.)
- **`workspace_symbols` (R54-13):** Namespace `query="   "`/`""` -> `status:"error"`,
  `reason_code:"missing_field"`; `query="\u00a0"` (NBSP) ebenfalls, `"\u200b"` (Zero-Width)
  ist kein Whitespace und liefert `ok` 0 Treffer. Cap-Abgleich auf `big`: 32 delivered,
  `total_returned:32`, `total_returned_before_truncation:600`, `truncated.of:600`.
- **Enum/Typ/Format:** Namensraum lehnt `format="bogus"`, Op-eigene Format-Violation
  (`call_hierarchy format=text`), falsche Pfadtypen und negative `max_*`/`limit`/`top_n`/
  `depth`/`min_lines`/`similarity_threshold>1` ab; `format="JSON"`/`panel` normalisiert.
- **Bekannte Altlasten aus R54 (nicht neu gezaehlt):** `R54-14..34` sind P3 und blieben
  unberuehrt (u. a. advanced-Ops direkt aufrufbar ohne `advanced`, `find kind`-Enum,
  `repo_map`-Footer/`focus`, `history` `limit=0`). Das Op-Screening bestaetigt nur diese
  bekannten Abweichungen.

## Reproduktion

Skripte/Logs: `~/.hermes/cache/scratch/r55/c/{matrix.py,matrix_results.json,targeted.py,
targeted.log,probe2.py,probe2.log,probe3.py,probe3.log,repro_c01.py,itemenum.py}`;
Fixtures: `~/.hermes/cache/scratch/r55/c/fixtures/{proj,big,empty,ext,unsup}`.
