# Bughunt-Subsystem im code_intel-Plugin — Verbesserungsanalyse (2026-12-22)

Auftrag: „schau explizit den bughunt im code intel plugin an und analysiere was zu verbessern ist"
Modus: nur Analyse. Keine Fixes. Bestand 0.6.159.

Scope: `bughunt/` (38 Dateien, 14.201 Zeilen), `bughunt_hooks.py`, `bughunt_scanrunner.py`,
`bughunt_fix.py`, `bughunt_patterns.py`, die 14 Schemas in `bughunt/data/tool_schemas.json`
und der Namespace-Dispatcher (`namespaces.py`) soweit er die bughunt-Gruppe bedient.

Messumgebung: frische Python-Prozesse (`env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3`)
gegen die Live-Daten unter `~/.hermes/plugin-data/agentiker-code-intel/bughunt/`.

## Bestand (gemessen)

- 100 Session-Dateien, 10,1 MB, 55 davon `status=open`.
- 34 der 55 offenen Sessions haben **0 offene Findings** (Fertig, aber nie `op=close`).
- 21 offene Sessions mit offenen Findings; 28 Sessions fuer `/home/jo/unitos-planer`,
  23 fuer `/home/jo/dev/plugins/code_intel`.
- 100 ist genau `MAX_SESSIONS` — der Bestand steht am Limit.
- Testlage: `tests/test_bughunt` 1.181 Tests + 18 Top-Level-Dateien → 1.382 passed,
  2 skipped in 22,3 s (gruen).
- Muster: 67 Patterns (25x P0, 20x P1, 20x P2, 2x P3). Groesste Alt-Session (1003 Findings,
  aus der Zeit vor Fixture-Cap/Baseline): 927 P2 `code-quality`, davon C011 (assert) 795 und
  C007 (print) 130; 972 von 1003 endgueltig `false_positive`.

## Befunde (priorisiert)

### 1. Hilfe/Fehlertexte im bughunt-Dispatcher sind Code-Text (P1, Korrektheit)
`namespaces.py:364-369` (`_group_help`), `:1151` (`op=help query=` → `op_meta.help_text`),
`:1210` (Hint bei fehlendem Pflichtfeld), `:1312` (`caps_for`). `op_meta` kennt nur die
`code_*`-Gruppe. Nachweis ueber den echten Handler:
- `bughunt(op="help")` → `op=export  tier 3  required: path` (bughunt export braucht `session_id`).
- `bughunt(op="help", query="export")` → `op=export (tool code_meta, tier 3) required: path …`.
- `bughunt(op="list")` ohne session_id → Hinweistext `unbekannter op 'list'. Beispiele: search, symbols, …`.
Die `caps_for`-Defaults (max_items 50, max_tokens 2000) gelten fuer bughunt-Ops zufaellig gleich,
sind aber nicht aus den bughunt-Schemas abgeleitet.
Fix: Gruppen-Metadaten aus `tool_schemas.json` ableiten (required/description/enum stehen dort
vollstaendig) und `op_meta` nur fuer die `code`-Gruppe verwenden. Regressionstest fehlt.

### 2. Prompt-Block widerspricht dem Tool-Vertrag (P1, Korrektheit)
`bughunt_hooks.py:163-167`: „Ohne session_id nimmt das Tool die zuletzt gestartete Session"
und Verweis auf `bughunt(op="list")` ohne ID. Beide bughunt-Ops verlangen `session_id`
(Dispatcher: `op 'list' requires session_id`; `bug_hunt_list` → `session_id ist erforderlich`).
Der Block schickt den Agenten in einen Fehlerpfad und kostet ~506 Zeichen pro Turn.

### 3. `op=scan` mit relativem `path` scheitert (P1, Korrektheit/UX)
`scan.py:699-702`: `scan_path = args.path or session.project`, danach `expanduser`, aber keine
Aufloesung gegen `session.project`. Der Dispatcher versucht `resolve_session_relative_path` mit
der bughunt-`session_id` (`_paths.py:166`), die es in Hermes' Session-Tabelle nicht gibt → Rohwert.
Nachweis: Session mit Projekt `/home/jo/unitos-planer`, Aufruf `path="tests"` im Gateway-cwd
`~/.hermes` → `"Scan-Pfad existiert nicht: tests"`. Fix: relativen `path` zuerst gegen
`session.project` aufloesen (dann cwd, dann `~`), Fehlermeldung mit den probierten Kandidaten.

### 4. Session-Cleanup loescht ohne Status-Blick und ohne Rueckmeldung (P1, Datenverlust-Risiko)
`persistence.py:1045-1095`: Alter (30 Tage) und Anzahl (>100) entscheiden, `status` und offene
Findings spielen keine Rolle. Bei genau 100 Sessions ist der naechste `op=start` der Ausloeser;
in der aktuellen Liste gehoert zu den aeltesten 10 eine offene Session mit offenem Finding
(`588fd432-da5`, `6614cf08-dd7` hat 12 offene). `bug_hunt_start` (`tools/session.py:111-114`)
schluckt den Rueckgabewert und loggt nur `debug`. Fix: offene Sessions mit offenen Findings
nicht per Count entsorgen (oder erst nach Hinweis), geloeschte IDs im Start-Ergebnis nennen.

### 5. `session_context()` kostet 0,7 s pro Intent-Turn (P2, Performance)
Gemessen: 700 ms (zweiter Aufruf 661 ms — in diesem Zweig gibt es keinen Cache).
`_open_sessions` (`bughunt_hooks.py:78-100`) laedt `list_sessions()` (66 ms) und dann alle 100
Sessions komplett (`load_session` je Datei, 10,1 MB). Ausgeloest von der Keyword-Liste in
`_compat/intent.py:28-35` (`bug`, `error`, `fix`, `scan`, `audit`, `trace`, `debug`, `warning`,
`security`, …) — ein grosser Teil der Entwickler-Turns. Fix: nur Sessions mit offenen Findings
beruecksichtigen (Filter vor dem vollen Laden, z. B. Status/Counts leichtgewichtig lesen),
TTL-Cache wie beim `recent_sessions`-Zweig (`:169`), Block auf <=3 Zeilen kuerzen.

### 6. `op=list` ist bei grossen Sessions unbrauchbar (P2, Tool-Interface)
`77cb7bc5-290` (1003 Findings): `bug_hunt_list` liefert roh **720.359 Bytes**; der Dispatcher
kappt auf 7.321 Bytes = 10 Findings + `truncated {dropped: 993, of: 1003}`.
Der Hint sagt „narrow with session_id=, severity=, status=, category=" — es gibt aber **kein
limit/offset**. Das Schema (`tool_schemas.json`) verspricht „(id, title, severity, status, file,
line)", geliefert werden 16 Felder inkl. `description`, `evidence`, `suggested_fix`, zwei Timestamps
(rund 700 Bytes je Finding). Fix: `limit`/`offset` (oder Cursor) + kompaktes Default-Feldset
(`projection=full|compact`), `has_more`/`total` ausweisen.

### 7. Session-Hygiene: 55 offene Sessions, 28 fuer ein Projekt (P2, UX)
`op=start` legt blind eine neue Session an, auch wenn fuer `project` schon eine offene existiert
(7 Aufruf-Kandidaten in der Live-Liste). Fertige Sessions (0 offene Findings) bleiben ewig `open`,
weil `close` manuell ist. Folgen: Prompt-Rauschen, falsche Auswahl bei „letzte Session",
Cleanup-Druck. Fix: `start` meldet bestehende offene Sessions zum Projekt (oder uebernimmt sie mit
`resume`), abgeleiteter Status „erledigt" wenn keine offenen Findings, `session_context`/`history`
default auf Sessions mit offenen Findings.

### 8. Bulk-Triage fehlt (P2, Workflow)
`op=triage` (`tools/session.py:520-584`) nimmt nur `finding_ids`. 500 Auto-Findings eines
Preset-Scans bedeuten: erst `op=list` (siehe 6. — 10 Treffer pro Antwort), dann 5+ Triage-Calls
mit je 100 IDs. Ein Filter-Modus (`pattern_id`, `severity`, `status`, `path_glob`, `finding_class`)
auf „alle passenden" waere der eigentliche Hebel fuers Aufraeumen; der Baseline-Mechanismus
(`core/baseline.py`) ist die zweite Haelfte davon.

### 9. Baseline-Rebuild nach jeder Session-Aenderung (P2, Performance)
`core/baseline.py:235-277`: Signatur ueber Datei-mtimes; jeder Triage-/Finding-Write invalidiert
den Cache des Projekts. Gemessen `/home/jo/unitos-planer`: Signatur 65 ms, Rebuild 511 ms
(712 Eintraege), `load_lookup` kalt 589 ms — und der Pfad laeuft auch im `post_tool_call`-Hook
(`bughunt_hooks.py:316-323`, nach jedem `code_review op=security_scan` bei aktivem Tracker).
Fix: Signatur nur ueber Session-Dateien mit Endzustaenden/Fingerprints, Index inkrementell
fortschreiben oder Rebuild in den Scan selbst legen (nicht in den Hook).

### 10. `_try_create_bughunt_plan` ist im Gateway toter Code (P3, Wartbarkeit)
`tools/base.py:130-162` laedt `registry.get_entry("plan_create")`; `_compat/registry.py:170-171`
liest nur die lokale `_entries`-Map, in die niemand `plan_create` registriert (Host-Tools gehen
ueber `hermes_registry`/`dispatch_tool`, vgl. Kommentar in `_compat/memory.py:157-159`).
Ergebnis: `plan_created` in der `start`-Antwort entsteht nie; die 157 `bug-hunt*`-Plaene in
`~/.hermes/plans` stammen aus Agenten-Aufrufen. Entweder an `dispatch_tool("plan_create", …)`
binden oder entfernen und den Antwortpfad bereinigen.

### 11. Drei atomare Writer, zwei Pattern-Stores, irrefuehrender `_compat`-Name (P3, Wartbarkeit)
- `_atomic_write_json`/`_create_temp_file`/`_sweep_orphan_tmps` existieren dreifach:
  `core/persistence.py:212`, `core/patterns.py:112`, `_compat/patterns.py` (653 Zeilen).
- Zwei Pattern-Stores mit getrennten Dateien und gespiegelter CRUD-/Lock-Logik:
  `core/patterns.py` (676 Z., bughunt-Custom) und `_compat/patterns.py` (653 Z.,
  `~/.hermes/patterns/shared_patterns.json`), plus `_sync_custom_pattern_to_memory`.
- `_compat` ist kein Compat-Shim, sondern Live-Code; `_compat/grep_batch.py` und
  `_compat/regex_scan.py` importieren `from scan_paths import …` als Top-Level-Modul — das
  traegt nur, solange das Verzeichnis zufaellig im `sys.path` steht.
Fix: einen Writer-Helper (`core/atomic_json.py`), relative Imports, `_compat` umbenennen oder
die gemeinsame Pattern-Schicht als eigene Abhaengigkeit der bughunt-Domain fuehren.

### 12. Musterqualitaet (P3, Signal/Rauschen)
25 von 67 Patterns tragen P0. Die zwei lautesten Qualitaetsmuster (`C011 \bassert\b` P2,
`C007 \bprint\(` P2) stecken in jedem Preset mit `code-quality` und haben den Altbestand
dominiert (927 von 1003 P2, 972/1003 false_positive). Fixture-Cap (`scan.py:65`) und Baseline
fangen das heute ab — die Pattern-Definition selbst ist unveraendert. Kandidaten: `confidence`/
`noise`-Feld je Pattern, Default-Severity fuer reine Stil-Muster senken, Preset „python-backend"
ohne Stil-Muster anbieten, `scan_notes` mit „X Kandidaten wegen Frische/Baseline unterdrueckt"
groesser ausweisen (Baseline-Zahlen sind vorhanden, aber nicht in jeder Antwort sichtbar).

## Empfehlung (Reihenfolge)

Welle 1 (klein, hoher Nutzen, alle ohne Verhaltensumbau der Daten):
  1 (Hilfe-Leak), 2 (Prompt-Falschaussage), 3 (Scan-Pfad), 4 (Cleanup-Schutz).
Welle 2: 6 (list Paging + kompakt), 8 (Triage-Filter), 5+7 (Session-Hygiene, Context-Cache).
Welle 3: 9 (Baseline), 10 (toter Plan-Pfad), 11 (Deduplizierung).
Welle 4: 12 (Pattern-Qualitaet, braucht Entscheidung ueber Severity-Politik).

## Nicht geprueft / offen

- Ob `op=close` → fts5-Memory tatsaechlich schreibt (`_compat/memory.py`), wurde nicht live
  getestet (wuerde in die Produktions-DB schreiben).
- Legacy-Modus `CODE_INTEL_NAMESPACES=0` (14 Einzeltools) nicht separat gemessen; dort fehlt
  der 8-KB-Deckel des Dispatchers, `list` waere 720 KB im Kontext.
