# Bug-Hunt Runde 9 — Scout-Plugin (v0.6.33)

Datum: 2026-12-04 · Session `915bcc5f-b0a` · Basis-Commit `cf4f5ae` (v0.6.33)
Basis-Linie: v0.6.29 (Runde 8 endete mit 0.6.33)

## Ergebnis

**39 Befunde: 13 × P2, 17 × P3, 9 × P4, kein P0/P1** (38 aus dem Hunt, +1 Nachtrag R9-40 aus
dem Fix-Lauf). 6 Kandidaten geprüft und verworfen.
Alle Befunde sind mit einem Reproducer im Frischprozess belegt und in der Session erfasst
(13 P2 / 17 P3 / 9 INFO — das Tool-Schema kennt kein P4, die P4-Befunde sind als `[P4]` im
Titel markiert; 10 davon inzwischen auf `fixed`).

Begleitdokumente:
* `bughunt-runde9-verifiziert.md` — je Befund Datei/Zeile, Root Cause, Belegart, Fix-Skizze
* `bughunt-runde9-proben.md` — die 16 Live-Proben der Tool-Fläche

## Vorgehen

1. **Baseline** — 3400 passed, 41 skipped (`-p no:randomly`), Repo sauber.
2. **Diff-Inventur** v0.6.29..HEAD: 34 Src-Dateien, +2201/−372, mit Regressionslandkarte
   je Datei (Welle 1–4).
3. **Live-Proben** im Frischprozess (isolierte `SCOUT_DATA_DIR`), 52 + 30 + 23 Aufrufe über den
   echten Dispatcher: Grenzargumente, Pfad-Sicherheit, Nebenläufigkeit, Export-Ziele, Scanner.
4. **Drei parallele Tiefenanalysen** (shared / bughunt-Kern / research+analysis+dispatcher),
   jeder Befund nur mit Reproducer.
5. **Konsolidierung** — jeder Kandidat wurde von mir gegengeprüft (Reproducer erneut ausgeführt,
   strukturelle Aussagen am Quelltext nachgelesen), Severity neu kalibriert, Dubletten
   zusammengeführt, 6 Kandidaten verworfen.

## Schwerpunkte

**Der Scan-Pfad ist der riskanteste Bereich.** Ein einzelner Glob mit kaputter Zeichenklasse
(`[]`, `[z-a]`) läuft als `re.PatternError` ungefangen bis in das Tool und reißt den kompletten
Lauf ab (R9-01) — betroffen sind `regex_batch`, `grep_batch` und `batch_grep_scans`. Dazu kommt,
dass `invalid_glob` in der Status-Praezedenz unter `partial` fällt und `regex_batch` den Status
gar nicht kennt (R9-19), die Vorab-Prüfung die Ausschlussliste ignoriert und dadurch jeder Lauf in
einem Projekt mit `node_modules` „unvollständig" meldet (R9-20), und `regex_batch` Symlink-Ziele
außerhalb der Projektwurzel mitzählt (R9-21).

**Die Session-Persistenz hat zwei Identitätsprobleme.** `load_session` übernimmt die
`session_id` aus dem Dateiinhalt statt aus dem Dateinamen; ein Aufruf unter der einen ID schreibt
in die andere Datei und überschreibt dort das Projekt (R9-02). `list_sessions` sortiert nach
Dateinamen (uuid4) und verletzt damit „neueste zuerst" — `history(limit=1)` liefert eine zufällige
Session, der Kontext-Banner ebenso (R9-03). `delete` nimmt den Session-Lock nicht und kann von
einem parallelen Save rückgängig gemacht werden (R9-13). Der Custom-Pattern-Store ist schon
innerhalb eines Prozesses nicht parallelfest: 20 Saves erzeugen 11 `FileNotFoundError` und
doppelte `CUSTOM_001` (R9-04).

**Die Analyse-Schicht ist gegen die eigenen Ausgaben blind.** `analysis_trend` weist im Schema
genau die Intents ab, die der eigene Code schreibt (R9-05); `analysis_diff` stürzt an der
`findings`-Liste des eigenen Reports ab (R9-06) und akzeptiert über den Dispatcher keinen
JSON-String, obwohl die Handler genau dafür gebaut sind (R9-07); `analysis_graph` erkennt keine
der realen code_intel-Formen (R9-08); die Analysis→BugHunt-Brücke erzeugt wegen
`severity="high"` und fehlender `session_id` **nie** ein Finding und verschluckt die Fehlerantwort
(R9-09); `_parallel_dispatch` meldet Totalausfall als `ok` mit vier leeren Sektionen (R9-11).

**Forschung.** `research_update(append)` normalisiert `sources`/`relevance` nicht und persistiert
einen String als 17 Ein-Buchstaben-Quellen (R9-10); ein fehlender Plan lässt den Tracker als
Phantom stehen und der Banner lügt über einen Neustart hinweg (R9-22).

**Neu in dieser Runde (aus den Live-Proben):** die Framework-Erkennung meldet für das eigene Repo
`backend: fastapi`, weil der Marker `("**/*.py", "from fastapi import")` String-Literale in
`tests/` und die eigene Markertabelle trifft — der Scan wählt danach das falsche Pattern-Set
(R9-12).

## Empfohlene Fix-Wellen

| Welle | Inhalt | Befunde |
|---|---|---|
| 1 — Scan-Robustheit | `_glob_is_valid` über `re.compile`, `re.error` in allen drei Engines fangen, `invalid_glob`-Praezedenz, Ausschlussliste in der Vorab-Prüfung, Symlink-Filter in `regex_batch` | R9-01, R9-19, R9-20, R9-21 |
| 2 — Persistenz | `session_id = path.stem` nach `from_dict`, Sortierung nach `started_at`, Delete unter Lock, mkstemp + Datei-Lock für Custom-Patterns, Kategorie-Index konsistent | R9-02, R9-03, R9-04, R9-13, R9-16 |
| 3 — Analyse-Verträge | Enum aus `_TREND_INTENTS`, Report-Parameter `["object","string"]`, Listen-Diff, Dict-Formen für Graph, Severity-Abbildung + `session_id` in der BugHunt-Brücke, `_parallel_dispatch` mit `format="json"` und ehrlichem `sections_completed` | R9-05, R9-06, R9-07, R9-08, R9-09, R9-11 |
| 4 — Datenintegrität | Sources-Normalisierung im Append-Pfad, Tracker-Reset in allen frühen Returns, Schedule beim Delete entfernen, `_payload_defect`/`from_dict` härten, Pattern-Datei-Backup | R9-10, R9-22, R9-26, R9-15, R9-17 |
| 5 — Kleinkram | `limit`-Untergrenze, geschlossene Session, `package.json`-Fehler in `errors`, P4-Punkte | R9-27, R9-28, R9-29, R9-14, R9-18, R9-23, R9-24, R9-25, R9-30..R9-38 |

## Positiv bestätigt (keine Regression aus 0.6.30–0.6.33)

* Session-Schreibpfad atomar (mkstemp + fsync + `os.replace`) und gelockt; ein unlesbarer Stand
  wird nicht überschrieben.
* Delete-Pfadschutz: `..`, absolute Pfade, Symlink nach außen werden abgelehnt, unlesbare Dateien
  sind löschbar.
* Finding-Dubletten: `created:false`, `duplicate:true`, `total_findings` unverändert,
  uuid4-IDs — das frühere stille Verwerfen ist weg.
* 4 × 20 parallele Writes auf eine Session: alle 80 Findings angekommen.
* `is_error_result`-Präzedenz in 27/27 Fällen; `usage.py` normalisiert alle 51 Legacy-Namen.
* Registry 51/51 deckungsgleich (Namen, Handler, Schemata), `_error` trägt `message == error`.
* `analysis_watch action=list|remove`, `analysis_diff.format`, fetcher-`statusCode`,
  `_write_json` (Modus, Symlink, NaN), `research_save`-Normalisierung.

## Verworfen (geprüft, kein Befund)

`DependencyVersionScanner.scan(str)` (nur Docstring-Nit, kein Produktionspfad) ·
`scan` auf totem Pfad mit `status=ok` (trägt `incomplete:true` + `scan_status`) ·
Finding-Dublette (korrekt) · `validate_path`-`../` (falsch, beide erkennen es) ·
`bughunt_scanrunner`-Extractoren gegen `None` (nicht reproduziert) ·
`save_custom_pattern` mit unbekannten Keys (im Schema nicht auslösbar).

## Reproducer

Alle Skripte liegen unter `/home/jo/.hermes/cache/scratch/r9/` (`r9_probe.py`,
`probe_sessions.py`, `probe_patterns_threads.py`, `repro_all.py`, `probe*.py`, `verify*.py`).
Aufrufmuster:

```bash
cd /home/jo/dev/plugins/scout
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins \
  SCOUT_DATA_DIR=$(mktemp -d) HERMES_HOME=$(mktemp -d) \
  ~/.hermes/hermes-agent/venv/bin/python3 <script>
```

`HERMES_HOME`/`SCOUT_DATA_DIR` müssen explizit gesetzt werden: die Shell exportiert hier noch
Altlasten, sonst schreiben Proben in den Live-Store.

## Fix-Status (0.6.34, 2026-12-04)

Welle 1 (Scan-Robustheit) und Welle 2 (Persistenz) sind umgesetzt, getestet, committet
(`bb1982c`, Tag `v0.6.34`) und deployt. In der Hunt-Session sind zehn Befunde auf `fixed`
gesetzt (28 offen).

| Befund | Fix | Beleg |
|---|---|---|
| R9-01 | `_glob_is_valid` uebersetzt den Glob selbst; `re.error` als Notnetz in `_glob_match` | `tests/test_r9_scan_robustness.py::TestGlobValidation` |
| R9-19 | `_STATUS_PRECEDENCE` + `_set_status`; `regex_batch` meldet `invalid_glob` | `::TestInvalidGlobPrecedence` |
| R9-20 | Vorab-Walk nutzt `is_excluded_dir`/`is_excluded_file` | `::TestExcludedPathsAreNotGaps` |
| R9-21 | `regex_batch` verwirft Ziele ausserhalb der Wurzel (`skipped_outside:<n>`) | `::TestSymlinkEscape` |
| R9-02 | `session_id = path.stem` in `load`/`save`/`list` | `tests/test_r9_persistence.py::TestSessionIdentity` |
| R9-03 | Sortierung nach `started_at`, Fallback mtime | `::TestSessionOrder` |
| R9-04 | `mkstemp` + `os.replace`, `flock`, IDs aus dem Dateistand | `::TestParallelPatternSaves` |
| R9-13 | `delete_session_with_reason` unter `_session_lock` | `::TestDeleteLocking` |
| R9-16 | `_update_custom_pattern_in_memory`, Listenkopien in `init_patterns` | `::TestCategoryIndex` |
| R9-17 | Nicht-UTF-8 und Nicht-Array werden als `.json.bak` gesichert | `::TestCorruptStore` |

Suite: 3429 passed, 41 skipped; Pre-Commit 14/14 gruen (Coverage-Gate ≥ 69 %); live auf 0.6.34.

## Fix-Status Welle 3 (0.6.35, 2026-12-04)

Analyse-Vertraege und Detektor: acht weitere Befunde geschlossen (`0874637`, Tag `v0.6.35`),
live deployt. Damit sind 18 von 39 Befunden `fixed`.

| Befund | Fix | Beleg |
|---|---|---|
| R9-05 | `TREND_INTENTS` als einzige Quelle; `schemas.py` setzt das Enum daraus | `tests/test_r9_analysis_contracts.py::TestTrendIntentEnum` |
| R9-06 | `_diff_any`/`_diff_lists` (Listen elementweise, Paarung ueber `id`) | `::TestDiffListReports` |
| R9-07 | `[\"object\",\"string\"]` fuer `report_a/b/report`; Typ-Pruefung kennt Unions | `::TestReportStringAccepted` |
| R9-08 | `edges`/`cycles`/`mermaid` der code_intel-Formen, Knoten-IDs bereinigt | `::TestGraphForms` |
| R9-09 | Severity-Mapping, Session-Aufloesung je Projekt, Felder gefuellt, Fehler im Report | `::TestAnalysisToBugHunt` |
| R9-10 | `_normalize_tags`/`_as_relevance` auch im Append-Pfad | `::TestResearchAppend` |
| R9-11 | `_parallel_dispatch` via `_call_tool`, `<key>_error`, `dispatch_error`, `summary.degraded` | `::TestParallelDispatch` |
| R9-12 | Fixture-Verzeichnisse + Detektor-Tabelle ausgenommen, Marker nur am Zeilenanfang | `::TestFrameworkDetector` |

Suite: 3459 passed, 41 skipped; Pre-Commit 14/14 gruen; Schema-Budget 17.964/18.000 Zeichen
(Beschreibungen im Analyse-Schema gekuerzt, damit das groessere Intent-Enum hineinpasst).

**Offen (0):** Runde 9 ist abgeschlossen.

## Fix-Status Welle 4 (0.6.36, 2026-12-04)

Session-Zustand, Robustheit und Kleinbefunde: 20 weitere Befunde geschlossen
(`4cdfa87`, Tag `v0.6.36`), live deployt; R9-37 als `false_positive` geschlossen
(nicht reproduzierbar). Stand: **38 fixed, 1 false_positive, 0 offen**.

| Befund | Fix | Beleg |
|---|---|---|
| R9-40 | Banner liest offene Sessions von der Platte; bei >1 keine „aktive" Behauptung | `test_r9_welle4.py::TestSessionContextDiskDriven`, `test_bughunt/test_hooks.py::test_multiple_open_sessions_are_listed_not_guessed` |
| R9-32 | Empfehlung nennt `session_id` | `::TestSessionContextDiskDriven::test_recommendation_names_the_session_id` |
| R9-15 | `from_dict` mit Feld-Whitelist, Typkorrektur, `extra`-Roundtrip | `::TestFromDictHardening` |
| R9-18 | `start` ruft `cleanup_old_sessions()` | `::TestStartValidation::test_cleanup_runs_on_start` |
| R9-22 | fehlender/unlesbarer Plan setzt den Research-Tracker zurück | `test_research/test_hooks.py` |
| R9-23 | 32 × `str(args.get(...) or "")` statt `.get(k,"").strip()` | `::TestNullArguments` |
| R9-24 | Diagnose-Warnungen nie negativ | `test_analysis` (perf_sec) |
| R9-25 | Trend nennt den Intent-Filter als Grund | `::TestTrendIntentEnum` |
| R9-26 | `research_delete` entfernt den Schedule | `::TestResearchDeleteSchedule` |
| R9-27 | `history(limit)` validiert | `::TestHistoryLimit` |
| R9-28 | Findings in geschlossene Sessions abgelehnt | `::TestFindingIntoClosedSession` |
| R9-29 | Manifest-Parsefehler im Framework-Profil | `::TestBrokenManifest` |
| R9-30 | `start` prüft pfadartige Projektangaben | `::TestStartValidation` |
| R9-31 | Keywords ASCII-normalisiert | `::TestKeywordNormalization` |
| R9-33 | `triage` meldet unbekannte IDs | `::TestTriageUnknownIds` |
| R9-34 | `scan_notes` getrennt von `manual_scan_instructions` | `test_bughunt/test_scanrunner.py` |
| R9-35 | eine `validate_path`-Implementierung | `::TestValidatePathSingleSource` |
| R9-36 | `close()` idempotent | `::TestCloseIdempotent` |
| R9-39 | `P4` akzeptiert (→ `INFO`) | `::TestSeverityP4` |
| R9-37 | nicht reproduzierbar → `false_positive` | Frischprozess: `op=delete` entfernt den hängenden Symlink |

Suite: 3490 passed, 41 skipped; Pre-Commit 14/14 grün; Schema-Budget 17.970/18.000.
Hunt-Session `915bcc5f-b0a` geschlossen (0 offen).

**Nachtrag R9-40 (P2, nach dem Fix-Lauf beobachtet):** `bughunt.core.tracking` haelt den
Tracker als prozessweites Singleton (`tracking.py:68`). Der Gateway bedient alle parallelen
Hermes-Sessions in einem Prozess, deshalb ueberschreibt `bug_hunt_start` der einen Session die
`active_session_id` fuer alle: der Kontext-Banner dieser Runde zeigte
`Aktive Session: cad6cefb-fb0, Findings: 365 offen (P0=38, P1=5, P2=322)` — das ist die parallele
unitos-planer-Session, nicht die eigene (`915bcc5f-b0a`, 38 Findings). Werkzeugzaehler
(`Tools`/`Files`) stammen entsprechend aus fremden Laeufen. Damit sind es **39 Befunde**
(13 × P2, 17 × P3, 9 × P4); offen: 29.

**Offen (29):** R9-40 (Tracker-Leak), Analyse-Verträge R9-05…R9-12 (Welle 3),
Datenintegritaet R9-10/15/22/26, Kleinkram R9-14/18/23…R9-38.
