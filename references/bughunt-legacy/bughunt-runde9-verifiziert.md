# Runde 9 — verifizierte Befunde (Stand v0.6.33, 2026-12-04)

Konsolidierung aus: 3 Tiefenanalysen (04a/04b/04c), 16 eigene Live-Proben (03-live-proben.md),
Baseline 3400 passed / 41 skipped, Diff-Inventur v0.6.29..HEAD.

**Verifikationsbasis je Befund** (was ich selbst gesehen habe, nicht nur der Subagent):
- `repro` — der Reproducer des Subagenten wurde von mir erneut im Frischprozess ausgeführt
  (isolierte `SCOUT_DATA_DIR`/`HERMES_HOME` unter `verify/`), Ausgabe deckt sich mit dem Bericht.
- `code` — Aussage am Quelltext nachgelesen (Datei:Zeile).
- `own` — eigener Reproducer, unabhängig vom Subagenten.
Repo nach allen Läufen unverändert (`git status --porcelain` leer).

---

## P2

### R9-01 — Ein kaputter Glob killt den ganzen Scan (unbehandelte `re.error`)
Dateien: `shared/grep_batch.py:58-121` (`_glob_regex`), `:124-142` (`_glob_is_valid`),
`shared/regex_scan.py`, `bughunt/bughunt_scanrunner.py:82`.
`_glob_is_valid("[]")` → True, `_glob_regex("[]")` → `re.PatternError: unterminated character set`,
`_glob_regex("[z-a]/*.py")` → `bad character range`. Keiner der drei Aufrufer fängt das ab.
Verifikation: own + repro (04a F1/F2/F3), Ausgabe identisch:
```
regex_batch glob '[]'            -> RAISE re.PatternError
grep_batch  glob '[z-a]/*.py'    -> RAISE re.PatternError   (Kontrolle '**/*.py': 1 Treffer)
batch_grep_scans glob '[]'       -> RAISE re.PatternError   (Tool-Ebene, kein Fehler-Dict)
```
Präzisierung: `grep_batch` crasht nur, wenn der `re`-Nachfilter überhaupt läuft (grep muss
Treffer liefern); `regex_batch`/`batch_grep_scans` crashen sofort.
Wirkung: ein einziges Custom-Pattern mit kaputtem Glob reißt den kompletten Hunt-Lauf ab.
Fix: `_glob_is_valid` um `try: re.compile(...)` erweitern (nicht nur Klammer-Zählung),
`_glob_regex`-Aufrufe in `try/except re.error` → Status `invalid_glob`.

### R9-02 — Session-Identität kommt aus dem Dateiinhalt, nicht aus dem Dateinamen
Dateien: `bughunt/core/persistence.py:455` (`from_dict`, kein `session_id = path.stem`),
`:389-390` (Zielpfad aus `session.session_id`), `:520` (`list_sessions` nutzt Payload-ID).
Verifikation: repro + code. `A.json` mit Payload-`session_id=victim000001` → ein
`bug_hunt_finding(session_id=A)` schreibt in `victim000001.json` (`A.counts: 0->0`,
`victim: 1->2`), überschreibt dort `project`; `list_sessions` listet die ID doppelt,
`delete` entfernt nur eine der beiden Dateien.
Wirkung: Cross-Session-Overwrite bei kopierten/restaurierten/umbenannten Session-Dateien.
Fix: nach `from_dict` hart `session.session_id = path.stem`; Mismatch als `loadable:false`.

### R9-03 — `list_sessions` sortiert nach Dateiname, nicht nach Zeit
Datei: `bughunt/core/persistence.py:510` `sorted(SESSIONS_DIR.glob("*.json"), reverse=True)`
gegen den eigenen Docstring „neueste zuerst" (`:503`). IDs sind `uuid4()[:12]` → zufällig.
Verifikation: repro + code. Zwei Sessions (`zzz-old` 2020, `aaa-new` 2026) →
`list_order ['zzz-old','aaa-new']`, `history(limit=1) → zzz-old`.
Wirkung: `history`, `stats`, und der Kontext-Banner (`hooks.session_context` nimmt `[:3]`)
zeigen eine zufällige Auswahl; `limit=1` liefert nie garantiert die neueste Session.
Fix: nach `started_at` (Fallback `st_mtime`) sortieren.

### R9-04 — Custom-Pattern-Store ist nicht parallelfest
Datei: `bughunt/core/patterns.py:61-68` (`_atomic_write_json` nutzt festen `path.with_suffix(".tmp")`,
entgegen dem eigenen Docstring „tempfile + rename"), `:81-92` (`_next_custom_id` liest nur den
In-Memory-Index), `:119-198` (Append ohne Dublettenprüfung).
Verifikation: repro + code. 20 parallele Saves im **selben Prozess**: 11 ×
`FileNotFoundError: custom_patterns.tmp -> custom_patterns.json`, 9 gespeicherte IDs mit nur
7 eindeutigen, Datei 6 Einträge. Zwei Prozesse A/B erzeugen beide `CUSTOM_001` (eigener Lauf,
`verify_id2proc.sh`): Datei enthält `[('CUSTOM_001','Pattern B'), ('CUSTOM_001','Pattern A')]`,
`list_custom` zeigt B, `get_pattern` liefert A, `delete` entfernt beide Einträge.
Wirkung: Pattern-Verluste, doppelte IDs, falsche Scan-Muster trotz Anzeige.
Fix: mkstemp + `os.replace` wie in der Session-Persistenz, ID-Allokation aus der Datei unter Lock.

### R9-05 — `analysis_trend`: Schema-Enum verweigert die selbst geschriebenen Intents
Dateien: `analysis/tools/diff_trend_watch.py:202-208` (`_TREND_INTENTS`),
`analysis/tools/schemas_data.json:554-562`, `namespaces.py:366-392`.
Verifikation: own + repro. `analysis(op="trend", intent="db")` bzw. `"security"` →
`trend: Wertfehler: intent: 'db' nicht erlaubt (erlaubt: code, architecture, deadcode, report, )`;
`intent="code"` → ok. Der Handler akzeptiert alle zehn Werte, `analysis_core.py:147-155` schreibt
`db`/`performance`/`security` selbst in die Historie.
Wirkung: die eigene Analyse-Historie ist über den gefilterten Op nicht abfragbar.
Fix: Enum aus `_TREND_INTENTS` generieren (eine Quelle), Test über den Dispatcher.

### R9-06 — `analysis_diff` stürzt am eigenen Report-Format ab
Datei: `analysis/tools/diff_trend_watch.py:140-146` (`_diff_dicts` erwartet Dicts);
`analysis/tools/report.py:26-33` liefert `findings` als **Liste**.
Verifikation: own + repro. `analysis_diff` mit zwei echten Reports →
`analysis_diff fehlgeschlagen: AttributeError: 'list' object has no attribute 'keys'`.
Wirkung: Diff zwischen zwei Analyse-Reports ist unbenutzbar.
Fix: Typ prüfen, Listen elementweise vergleichen.

### R9-07 — Dispatcher blockt JSON-String-Reports (der R8-D-12-Fix ist unerreichbar)
Dateien: `namespaces.py:306-329` (Typ-Prüfung gegen Ziel-Schema),
`analysis/tools/schemas_data.json:192-194, 248-250` (`object`), Handler parsen Strings
(`diff_trend_watch.py:105-113`, `graph_patterns.py:80-103`).
Verifikation: own + repro. `analysis(op="diff", report_a="<json>", …)` →
`diff: Typfehler: report_a (object erwartet, str erhalten)`; direkt am Handler `ok`.
Wirkung: die dokumentierte Aufrufkonvention („der Aufrufer schickt den vorherigen Tool-Output")
ist über den Dispatcher nicht benutzbar.
Fix: Schema-Typ `["object","string"]` für `report_a`/`report_b`/`report`.

### R9-08 — `analysis_graph` erzeugt für keine reale code_intel-Form einen Graphen
Datei: `analysis/tools/graph_patterns.py:25-50, 53-72, 127-152`.
Verifikation: repro. `code_dependency_graph(format="json")` liefert `edges: [{from,to}]` und ein
fertiges `mermaid`-Feld; `code_cycle_detector` liefert `cycles: [{cycle:[…], length, edges}]`.
Beides wird ignoriert → `no_data` / `no_cycles`; ein übergebener Mermaid-String wird als Klartext
neu geparst und ergibt kaputte Knoten (`a_- --> b`); `analysis_architecture` meldet
`no_data[No dependency data to graph]`.
Wirkung: die Graph-Ops sind gegen die tatsächlichen code_intel-Ausgaben blind.
Fix: Dict-Formen unterstützen, `mermaid`-Feld durchreichen statt Strings zu parsen.

### R9-09 — Analysis→BugHunt-Integration erzeugt nie ein Finding
Dateien: `analysis/tools/arch_deadcode.py:91-103, 210-216`, `analysis/tools/base.py:540-569`,
`bughunt/tools/session.py:89-108`.
Verifikation: repro (echter Handler). Drei Fehler zugleich: `severity="high"/"medium"`
(nicht erlaubt, nur P0..P3/INFO), keine `session_id` übergeben (→
`{"error": "session_id ist erforderlich"}`), und `file/line/description/evidence` würden leer
bleiben. Fehlerantwort wird verworfen (nur `logger.debug`).
Gegenprobe: derselbe Aufruf mit `P2` + vorhandener Session-ID legt ein Finding an
(`valid_severity: open`).
Wirkung: Befunde aus Architektur-/Deadcode-Analysen landen nie im Hunt — stiller Totalverlust.
Fix: Severity abbilden (P2/P3), aktive Session auflösen oder `session_id` durchreichen,
Felder aus dem Report füllen, Fehlerantwort in den Report schreiben.

### R9-10 — `research_update(append)` umgeht die Sources-Normalisierung
Datei: `research/tools/crud.py:659-673` (`_append_findings` iteriert `f.get("sources")` roh),
`_append_sources:676-691`; Vergleich `:279-357` (Save-Pfad normalisiert).
Verifikation: repro + code. `append={"findings":[{"sources":"https://b.example"}]}` →
17 Ein-Buchstaben-Quellen (`["h","t","t","p","s",…]`) werden so **persistiert**;
`relevance="hoch"` → `ValueError: could not convert string to float: 'hoch'` bricht das Update ab.
Wirkung: stiller Datenverlust/-korruption im Append-Pfad.
Fix: `_normalize_tags(f.get("sources"))` und `_as_relevance(...)` auch hier verwenden.

### R9-11 — `_parallel_dispatch` maskiert Totalausfall als `ok` mit vier leeren Sektionen
Dateien: `analysis/tools/base.py:336-382`; Aufrufer `arch_deadcode.py:74-76`,
`perf_sec.py:99, 117-119`; Kontrast `_call_tool:145-155`.
Verifikation: repro. Fehlt code_intel (oder im Legacy-Panel-Modus), liefert
`analysis_architecture` `status=ok`, vier `null`-Sektionen und `sections_completed: 4`;
`format="json"` wird nicht mitgesendet (`format_sent` zeigt nur `path`),
`legacy_panel_type: "str"`.
Wirkung: Totalausfall sieht wie ein erfolgreicher Lauf ohne Befunde aus.
Fix: `format="json"` mit Retry wie `_call_tool`, `sections_completed` aus echten Ergebnissen
zählen, `None`/String als `*_error` markieren.

### R9-12 — Framework-Erkennung meldet `fastapi` für das eigene Repo (String-Treffer in Tests)
Dateien: `shared/detectors/catalog.py:84` `("**/*.py", "from fastapi import", "high")`,
`shared/detectors/base.py:142-145` (`_FileIndex._ignored` kennt `tests/` und `data/` nicht),
Treffer-Prüfung ist Substring im Datei-Inhalt (auch String-Literal, auch die eigene Markertabelle).
Verifikation: own. `detect_frameworks("/home/jo/dev/plugins/scout")` →
`backend: [fastapi] confidence: high`, Evidenz `tests/test_performance.py`,
`tests/test_framework_detector.py`, `shared/detectors/catalog.py`.
Minimalfall: Projekt mit nur `tests/test_x.py: example = 'from fastapi import FastAPI'` →
`backend: ["fastapi"]`.
Wirkung: `scan` wählt das fastapi-Pattern-Set (`framework_warning: "1 Patterns aktiv für
erkannten Stack"`) — falsche Scans, ohne dass es auffällt.
Fix: `tests/`, `data/` und die Detektor-Daten selbst aus dem Marker-Walk nehmen; Marker nur auf
Import-Zeilen am Zeilenanfang matchen.

---

## P3

### R9-13 — `delete` nimmt den Session-Lock nicht (paralleler Save resurrectet die Session)
Datei: `bughunt/core/persistence.py:467-488` (kein `_session_lock`, nur `path.unlink()`);
`save_session` hält den Lock `:391-418`.
Verifikation: repro + code. Writer hält den Lock, `delete` meldet in 0,000 s `deleted: true`,
danach existiert die Datei wieder **inklusive** des neuen Findings.
Wirkung: „gelöscht" ist keine stabile Zusage. Neuer Pfad aus 0.6.33.
Fix: Delete unter demselben `_session_lock` ausführen.

### R9-14 — Kategorie-Report verschluckt nicht-kanonische Kategorien
Datei: `bughunt/core/tracking.py:185-191` (iteriert nur `FINDING_CATEGORIES`), obwohl
`patterns.py:113-115` `category="custom"` erlaubt.
Verifikation: repro. Kopfzeile „2 offen", Report zeigt 1 Finding; Kategorie `custom` fehlt.
Fix: analog `severity_buckets` alle vorkommenden Kategorien sammeln.

### R9-15 — `from_dict` setzt beliebige Keys — eine Datei legt alle Session-Tools lahm
Datei: `bughunt/core/model.py:212-217` (`setattr` über alle Keys); `_payload_defect`
(`persistence.py:320-324`) prüft nur `findings`.
Verifikation: repro + code. Datei mit `"to_dict": "boom"` ist „ladbar"; `finding`, `close`,
`history`, `export` werfen `TypeError: 'str' object is not callable`. Unhashbare
`id`/`status`-Werte (`"id": []`) → `TypeError: unhashable type: 'list'`.
Fix: Feld-Whitelist in `from_dict`, `_payload_defect` um Typen erweitern.

### R9-16 — Kategorie-Index driftet bei Update und Delete
Datei: `bughunt/core/patterns.py:160-164` (Update hängt Listen nicht um), `:342-343`
(`PATTERNS_BY_CATEGORY.update` teilt Listenobjekte), `:293-298` (Delete ersetzt nur lokal).
Verifikation: repro + code. Pattern auf `performance` umgestellt → steht weiter unter `security`
(`list_categories` kennt `performance` nicht); nach Delete + Re-Init geistert die ID in der
Kategorieliste, `get_pattern` liefert `None`.
Fix: Listen beim Update umhängen, beim Init kopieren (`{k: list(v)}`), Index aus `PATTERNS_BY_ID` neu bauen.

### R9-17 — Kaputte `custom_patterns.json`: Save dauerhaft blockiert / stiller Totalverlust
Datei: `bughunt/core/patterns.py:238-255` (fängt nur `JSONDecodeError`/`OSError`),
`:244-246` (Nicht-Array → `[]` ohne Backup), `:348-353` (`debug` statt `warning`).
Verifikation: repro + code. Nicht-UTF-8 → `UnicodeDecodeError` läuft aus dem Tool;
gültiges Objekt (kein Array) → `[]`, nächster Save überschreibt die Datei, **kein** `.bak`.
Fix: `UnicodeDecodeError` mitfangen, Nicht-Array als Korruption mit Backup behandeln.

### R9-18 — `cleanup_old_sessions` hat keinen Produktionsaufrufer
Datei: `bughunt/core/persistence.py:593-632`; nur Re-Export in `bughunt_core.py:43`.
Verifikation: repro + code. Drei Sessions mit mtime 40 Tage in der Vergangenheit überleben
`start`/`finding`/`close`/`history`; `SESSION_TTL_DAYS=30`, `MAX_SESSIONS=100` sind Doku.
Fix: opportunistisch in `bug_hunt_start` aufrufen.

### R9-19 — `invalid_glob` wird von `partial` überschrieben; `regex_batch` kennt es gar nicht
Dateien: `shared/grep_batch.py:696-712` (Status-Praezedenz), `shared/regex_scan.py`.
Verifikation: repro. Mit Lücke im Baum `{'P': 'partial'}` statt `invalid_glob` (R5-10-Vertrag
verletzt); `regex_batch` mit Glob `[a-` liefert `{}` (stumm 0 Treffer, grep-Engine meldet dort
`invalid_glob`); `_glob_is_valid` akzeptiert zusätzlich `[]`.
Fix: `invalid_glob` als höchste Präzedenz, gleiche Validierung in beiden Engines.

### R9-20 — Vorab-Prüfung ignoriert die Ausschlussliste → Dauer-`partial`
Datei: `shared/grep_batch.py:338-380` (`_scan_unreadable`) vs. grep-Ausschlüsse.
Verifikation: repro. Unlesbare Datei in `node_modules` bzw. per `--exclude` übersprungene
`*.min.js` erzeugen `partial`, obwohl grep `rc=0` ohne stderr liefert.
Wirkung: jeder Lauf in einem Projekt mit `node_modules` meldet „unvollständig".
Fix: Vorab-Walk über dieselben Ausschlüsse laufen lassen.

### R9-21 — `regex_batch` liest Symlink-Ziele außerhalb der Projektwurzel
Datei: `shared/regex_scan.py` (Pfad-Filter), Kontrast `grep_batch` (R7-05 verwirft sie).
Verifikation: repro. Symlink auf eine Datei außerhalb: `grep` → `['a.py']`,
`regex_batch` → `['a.py', 'link.py']` — ein Fund außerhalb des Projekts.
Fix: aufgelösten Pfad gegen die Wurzel prüfen (wie grep_batch).

### R9-22 — Phantom-Recherche: fehlender Plan lässt den Tracker stehen
Datei: `research/research_hooks.py:273-305, 335-343` (frühe Returns ohne `reset_tracker`),
`_load_tracker` beim Import.
Verifikation: repro. Nach `on_session_end` mit fehlendem Plan bleibt `research_started="ghost-id"`
auf Platte, `on_pre_llm_call` injiziert weiter „Aktive Research-Session" (überlebt Neustart).
Auslöser alltäglich: `research_cleanup(action="plans")`.
Fix: in allen frühen Returns `reset_tracker(None)`.

### R9-23 — `null`-`research_id`/`query` stürzen in fünf Legacy-Handlern ab
Datei: `research/tools/crud.py:183, 481, 576, 735, 859` (`.strip()` auf Rohwert).
Verifikation: repro. Im Legacy-Modus (`SCOUT_NAMESPACES=0`) →
`AttributeError: 'NoneType' object has no attribute 'strip'` für delete/tag/verify/update/start;
`research_save` ist bereits abgesichert.
Fix: `str(args.get(...) or "").strip()` überall.

### R9-24 — `analysis_ask` meldet negative Diagnostic-Warnungen
Datei: `analysis/tools/perf_sec.py:286-289` (`diag.get("warnings",0) or diagnostic_count - errors`).
Verifikation: repro. `diag_errors=3` ohne `warnings` → `diag_warnings: -3`.
Fix: `max(0, …)`.

### R9-25 — Trend warnt „keine Historie", obwohl Treffer existieren
Datei: `analysis/tools/diff_trend_watch.py:295-299`.
Verifikation: repro. 2 deadcode-Treffer, Filter `code` → `history_available: false` +
„Keine Analyse-Historie im fts5-memory".
Fix: zwischen „keine Treffer" und „kein Treffer für intent" unterscheiden.

### R9-26 — `research_delete` lässt den Schedule-Eintrag stehen
Datei: `research/tools/crud.py:41-67, 479-511`; Leser `research/tools/search.py:361-367`.
Verifikation: repro. `research_start(schedule="1h")` + `delete` → `due_schedules()` führt die
gelöschte Recherche weiter als fällig (sichtbar in `research_status(show_orphans=true)`).
Fix: Schedule-Schlüssel beim Delete entfernen.

### R9-27 — `history(limit<0)` liefert negativen `count`
Datei: `bughunt/tools/history.py:32` (`min(args.get("limit",10), 50)` ohne Untergrenze), `:45`.
Verifikation: own. `history(limit=-5)` → `count: -5` bei `sessions: []`.
Fix: `max(0, min(limit, 50))`.

### R9-28 — Findings in eine bereits geschlossene Session sind erlaubt
Dateien: `bughunt/tools/session.py` (finding-Handler), `bughunt/core/persistence.py:283-285`
(Merge hält `status=closed`).
Verifikation: own. `start` → `close` → `finding` → Session bleibt `closed`, Report zeigt
`status: closed` mit 1 offenen Finding.
Fix: entweder ablehnen („Session ist geschlossen") oder beim Schreiben wieder öffnen.

### R9-29 — Kaputtes `package.json` wird still verschluckt
Dateien: `shared/detectors/base.py` (Manifest-Parser), Rückgabe `errors: []`.
Verifikation: own. Projekt mit `package.json = "{ kaputt"` → `frameworks: {}`, `errors: []`;
der Parser-Fehler erscheint nur auf stderr.
Wirkung: unlesbares Manifest sieht aus wie „keine Dependencies".
Fix: Fehler in `errors` der Antwort aufnehmen.

---

## P4

### R9-30 — `start` validiert den Projektpfad nicht
`bug_hunt_start(project="/gibt/es/nicht")` und `project="a\x00b"` legen eine Session an
(`persistence.validate_path` existiert, wird aber nicht aufgerufen). Verifikation: own.

### R9-31 — Intent-Keyword `prüf` ist tot
`bughunt/bughunt_hooks.py:29-43`: Text wird NFKD/ASCII-normalisiert, die Keyword-Liste nicht.
`'bitte prüfen'` → False, `'bitte pruefen'` → False, `'security check'` → True. Verifikation: repro.

### R9-32 — Kontext-Banner empfiehlt `bug_hunt_list()` ohne `session_id`
`bughunt/bughunt_hooks.py:92` gegen `bug_hunt_list.required = ['session_id']` → der Vorschlag
läuft in `list: Pflichtparameter fehlt: session_id`. Verifikation: own.

### R9-33 — `triage` mit unbekannten IDs meldet `ok/updated 0`
Kontrast: `verify`/`fix` melden bei unbekannter ID sauber `error`. Verifikation: own.

### R9-34 — `scan`-Antwort widerspricht sich in der Beschriftung
Bei vollständigem Erfolg: `manual_scan_instructions: ["✅ S002 … 2 Treffer automatisch erfasst"]`
und `instruction: "… Manuelle Scans: 1 offen."` Verifikation: own.

### R9-35 — `validate_path` existiert doppelt und verhält sich unterschiedlich
`bughunt/core/tracking.py:95-126` und `bughunt/core/persistence.py:555-585`. Kein
Produktionsaufrufer (nur Re-Export + Tests); `tracking` erkennt `C:\..\win` und `..\..\win.ini`
**nicht**, `persistence` schon. Verifikation: own. Divergenz + toter Code.

### R9-36 — `BugHuntSession.close()` ist nicht idempotent
`bughunt/core/model.py:305-309`: zweiter Close setzt ein neues `closed_at`
(`close2 status: closed | closed_at changed: True`). Verifikation: repro.

### R9-37 — Dangling Symlink im Session-Verzeichnis ist per Tool nicht räumbar
`list_sessions(include_broken=True)` listet ihn, `bug_hunt_delete` lehnt ab
(`session_id verlaesst das Session-Verzeichnis`), weil das nicht existierende Ziel aufgelöst wird.
Verifikation: repro (04b, Beobachtung).

### R9-38 — Doku-Drift „42 Tools"
`namespaces.py:1-3`, `__init__.py:31,61`, `shared/intent.py:81,162` sprechen von 42 Einzel-Tools,
die Registry hat 51. Verifikation: repro (`collect=51, json=51, same=true, schema_diffs=0`).

---

## Verworfen (geprüft, kein Befund)

| Kandidat | Warum verworfen |
|---|---|
| `DependencyVersionScanner.scan("str")` → `TypeError` | Docstring und alle Produktionsaufrufer übergeben `Path`; nur Defensiv-Nit ohne Pfad. |
| `scan` auf totem Pfad liefert `status=ok` | Antwort trägt `incomplete: true`, `scan_status: {P:"missing_path"}` und eine Warnung — ausreichend. |
| Finding-Dublette verliert Daten | Verhalten ist jetzt korrekt: `created:false`, `duplicate:true`, `total_findings` unverändert, uuid4-IDs. |
| `scanner.validate_path` in `tracking` erkennt `../` nicht | Falsch — beide erkennen `../`; die echte Abweichung ist Windows-Traversal → R9-35. |
| `bughunt_scanrunner`-Extractoren ungeschützt gegen `None` | Nicht mit realem Host-Output reproduziert → als Risiko notiert, kein Befund. |
| `save_custom_pattern` ignoriert unbekannte Keys | Im aktuellen Schema sind alle Felder vorhanden; stilles Teil-Update nicht auslösbar. |

## Zahlen

38 Befunde: **12 × P2, 17 × P3, 9 × P4**, 0 × P0/P1. Verworfen: 6 Kandidaten.
Positiv bestätigt (keine Regression): Session-Schreibpfad atomar + gelockt, Delete-Pfadschutz
(`..`, absolut, Symlink), `history`/`list` melden unlesbare Dateien, Export-Ziel-Begrenzung,
`is_error_result`-Präzedenz (27/27), Registry 51/51 deckungsgleich,
`analysis_watch`, `analysis_diff.format`, fetcher-`statusCode`, `_write_json` (Modus/Symlink/NaN),
`research_save`-Normalisierung.
