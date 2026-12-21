# Bug-Hunt Runde 14 - Scout 0.6.41 (Arbeitsbaum mit uncommitteter R13-Welle)

Stand: 2026-12-08 - Hunt-Session `9c886404-1ed` - 32 Befunde (0 P0, 9 P1, 10 P2, 13 P3)

## Baseline

| Punkt | Wert |
|---|---|
| Commit | `b1ea83e` (Tag `v0.6.41`), Branch `main` |
| Suite | 3584 passed, 39 skipped (83 s) - `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q --no-cov` |
| Ruff | 2 Fehler, beide Import-Ordnung, ausschliesslich in den uncommitteten R13-Zeilen (nicht behoben) |
| Arbeitsbaum | 6 Dateien geaendert/neu: `shared/patterns.py` (+215), `analysis/tools/base.py`, 4 Testdateien - R13-Welle t1-t5 aus Plan `2026-12-06-scout-0-6-43-r13-shared-store-sicher` |
| Live-Pattern-Store | 3922 Eintraege / 200 eindeutig / 3,0 MB / Modus 0o600 |

## Methodik

Runde 11 (33 Befunde, alle in 0.6.37-0.6.40 geschlossen) und Runde 12 (3 Befunde, 0.6.41) liegen hinter uns; Runde 13 ist die Shared-Store-Fixwelle und noch nicht releast. Runde 14 ist deshalb **diff-first** angesetzt:

1. Pruefcode = alles seit `v0.6.36` (55 Dateien, 2989+/389-) **plus** die uncommitteten R13-Aenderungen in `shared/patterns.py` und `analysis/tools/base.py`.
2. Drei unabhaengige Tiefenanalysen im Frischprozess, jede mit eigenem `SCOUT_DATA_DIR` (A: Store/Persistenz, B: Scan-Engine, C: Aufruf-Flaeche aller 51 Ops mit ~150 Grenzaufrufen).
3. P1-Befunde gegengeprueft: Code-Abgleich in `scan.py`, `analysis/tools/base.py`, `perf_sec.py`, `bughunt_hooks.py` und zwei eigene dynamische Proben (`v1.py`, `v2.py`) - nicht nur Subagenten-Selbstberichte.
4. Treffer in `tests/` zaehlen nicht als Produktivbefund (nur als Beleg fuer Scan-Rauschen).

## Schwerpunkte

* **Ergebnisehrlichkeit der Hunt selbst** - 6 der 9 P1 sind Brueche im Statuskanal (Summary, `incomplete`, `status=ok` bei Ausfall, Schreiben in geschlossene Sessions). Das Werkzeug luegt ueber seine eigenen Ergebnisse, bevor es fremden Code bewertet.
* **R13-Haertung** - atomar, korrekt serialisiert, aber ohne Dedupe-Wirkung und mit 6,6-fach teurerem Schreibvorgang: ein Scan ueber zwei Dateien verbringt 97 % der Zeit im Counter-Bookkeeping.
* **Aufruf-Flaeche** - 51 Ops, ~150 Grenzaufrufe: Pfad-Existenz wird von 6 analysis-Ops nicht geprueft, `/nonexistent/xyz` liefert `status=ok` mit erfundenen Kennzahlen.

## Severity Breakdown

* **P1:** 9 - **P2:** 10 - **P3:** 13 - **P0:** 0

## Befunde (Uebersicht)

| ID | Sev | Datei:Zeile | Titel |
|---|---|---|---|
| R14-01 | P1 | `bughunt/bughunt_hooks.py:663` | Pattern-Ableitung dedupliziert nicht: identische Patterns werden endlos neu angelegt (Live-Store 3916 Eintraeg |
| R14-02 | P1 | `analysis/tools/base.py:335` | increment_match_count pro Treffer: 97% der Scan-Laufzeit ist Counter-Bookkeeping (50 s fuer ein 2-Datei-Projek |
| R14-03 | P1 | `bughunt/bughunt_scanrunner.py:545` | Scan-Summary zaehlt Roh-Severities, gespeichert werden gedeckelte — eine Antwort nennt 41 P0, die Session hat  |
| R14-04 | P1 | `bughunt/tools/scan.py:214` | 500er-Cap ist severity-blind und ordnungsabhaengig: Test-Rauschen frisst alle Slots, P0 aus spaeteren Patterns |
| R14-05 | P1 | `bughunt/tools/scan.py:277` | incomplete:false, obwohl 3 von 34 Patterns nicht gelaufen sind — code_intel-Ausfaelle landen nur als Prosa in  |
| R14-06 | P1 | `bughunt/tools/scan.py:154` | bug_hunt_scan schreibt automatische Findings in eine bereits geschlossene Session |
| R14-07 | P1 | `bughunt/tools/scan.py:363` | scan akzeptiert eine Datei als Scan-Pfad und meldet status=ok mit 'Keine automatischen Treffer' |
| R14-08 | P1 | `analysis/tools/base.py:26` | Sechs analysis-Ops pruefen die Pfad-Existenz nicht und liefern fuer /nonexistent/xyz status=ok mit erfundenen  |
| R14-09 | P1 | `analysis/tools/perf_sec.py:139` | analysis_performance meldet status=ok/ok=true, wenn alle drei Sub-Tool-Calls fehlgeschlagen sind |
| R14-10 | P2 | `analysis/tools/base.py:281` | Kaputter Pattern-Store: Analyse meldet status=ok mit 0 gescannten Patterns, ohne Signal im Ergebnis |
| R14-11 | P2 | `shared/patterns.py:102` | _store_lock ist nicht reentrant und ohne Timeout: ein verschachtelter save_pattern blockiert dauerhaft und leg |
| R14-12 | P2 | `bughunt/tools/scan.py:63` | Fixture-Deckel senkt nur P0/P1: 6211 C011-Treffer aus tests/ bleiben P2 und dominieren Zaehlung und Cap |
| R14-13 | P2 | `bughunt/bughunt_hooks.py:350` | Selbsttreffer bleiben P0: die R11-04-Gegenprobe wird von der Prosa selbst ausgehebelt und greift im Scan-Pfad  |
| R14-14 | P2 | `bughunt/bughunt_hooks.py:280` | Hooks kappen Auto-Findings still auf 20 (findings_list[:20]) ohne Zaehler |
| R14-15 | P2 | `bughunt/tools/scan.py:209` | Dublettenpruefung ist O(n^2) ueber alle Kandidaten und laeuft vor dem Cap |
| R14-16 | P2 | `bughunt/tools/scan.py:277` | scan meldet incomplete=false und status=ok, obwohl 18.618 von 19.118 Treffern verworfen wurden |
| R14-17 | P2 | `bughunt/tools/scan.py:333` | scan hat keinen Timeout- und keinen max_files-Parameter: 77 s auf einem normalen Repo, auf '~' oder '/' ueber  |
| R14-18 | P2 | `bughunt/tools/session.py:117` | Keine Laengenbegrenzung fuer Finding-Felder: ein 100-KB-Titel macht stats 100 KB und list 225 KB |
| R14-19 | P2 | `research/tools/schedule.py:38` | research_schedule legt bei gleichem Namen/Query/Intervall ein zweites Planning an und verlangt einen zweiten C |
| R14-20 | P3 | `shared/patterns.py:64` | Atomares Schreiben aendert die Dateirechte still von 0644 auf 0600 |
| R14-21 | P3 | `shared/patterns.py:71` | Atomic-Write ist nicht crashfest verankert (kein Verzeichnis-fsync) und laesst bei SIGKILL .tmp-Reste liegen |
| R14-22 | P3 | `shared/patterns.py:67` | fd-Leck, wenn os.fdopen scheitert (z.B. EMFILE): der mkstemp-fd wird nie geschlossen |
| R14-23 | P3 | `shared/patterns.py:134` | _ERHALT_FELDER macht created_at/match_count unloeschbar und widerspricht dem Erhalt-Versprechen bei Delete+Re- |
| R14-24 | P3 | `shared/patterns.py:358` | Migration schreibt den Store auch bei 0 migrierten Patterns neu und verwirft Eintraege ohne pattern_id, setzt  |
| R14-25 | P3 | `shared/framework_detector.py:21` | CPP_DETECTOR, JAVA_DETECTOR, RUBY_DETECTOR sind tote Re-Exports (nicht in __all__, kein Konsument) |
| R14-26 | P3 | `shared/grep_batch.py:772` | Kommentar 'C8: Deadline fuer den ganzen Lauf' ohne Implementierung — nur 60s pro grep-Aufruf, kein Gesamtbudge |
| R14-27 | P3 | `bughunt/core/patterns.py:122` | hashlib.md5 als Dedupe-Key ist semantisch korrekt, aber nicht FIPS-fest (kein usedforsecurity=False) |
| R14-28 | P3 | `bughunt/tools/scan.py:48` | Fixture-Heuristik deckelt Produktionsdateien mit test_-Praefix auf P3 (falsche Entschaerfung) |
| R14-29 | P3 | `namespaces.py:178` | Dispatcher setzt type/enum durch, ignoriert aber minimum/maximum aus dem Schema |
| R14-30 | P3 | `bughunt/tools/scan.py:332` | scan behandelt path='' als 'nimm session.project' (still), waehrend path='   ' einen Fehler wirft — und die An |
| R14-31 | P3 | `analysis/tools/report.py:22` | analysis_report deklariert 'findings' als object — die naheliegende Liste wird abgelehnt, der Handler rechnet  |
| R14-32 | P3 | `research/tools/search.py:440` | research_status benutzt mit status='not_found' ein drittes Statusvokabular ausserhalb von ok/error |

## Details

### P1 (9)

#### `R14-01` Pattern-Ableitung dedupliziert nicht: identische Patterns werden endlos neu angelegt (Live-Store 3916 Eintraege, 197 eindeutig)

* **Datei:** `bughunt/bughunt_hooks.py:663` - **Quelle:** A-Befund `A-R13-01` - **confidence:** hoch
* **Root Cause:** _auto_deduce_patterns() baut pattern_data ohne pattern_id und ruft save_pattern(); der Kommentar in Zeile 643 ("Pruefen ob Pattern bereits existiert (gleicher name + scan_query)") beschreibt eine Pruefung, die im Code fehlt. save_pattern() vergibt fuer jeden Aufruf eine neue P00N-ID, ohne Inhaltsvergleich. Jeder bughunt-Abschluss schreibt weitere Kopien in denselben Store.
* **Beleg:** Live-Store (nur gelesen, waehrend der Analyse von 3916 auf 3922 gewachsen): 3916-3922 Eintraege, aber nur 197-200 eindeutige (name,scan_query,scan_file_glob); Top-Duplikat 1262x ('Fehlende Return Types','await\\(','**/*.{ts,tsx}'), 795x assert, 410x console.log. Zwei identische save_pattern-Aufrufe liefern P001 und P002 (Store danach 2 Eintraege). Wirkung im Report: _run_shared_pattern_scans auf einem 2-Datei-Projekt liefert 410 Treffer, davon genau 1 eindeutiges (name,file,line) -> ('console.log in Production','proj/a.ts',2) 410x.
* **Fix:** In _auto_deduce_patterns vor save_pattern() gegen list_all_patterns() auf (name, scan_query, scan_file_glob) pruefen und die vorhandene pattern_id uebergeben; zusaetzlich in save_pattern() einen Content-Key (Hash aus scan_type+scan_query+glob) unterstuetzen, damit kein Aufrufer duplizieren kann. Bestehende Duplikate einmalig zusammenfuehren.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HOME=/home/jo/.hermes/cache/scratch/r14/A-data SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/A-data /home/jo/.hermes/hermes-agent/venv/bin/python3 -c "import json,collections;d=json.load(open('/home/jo/.hermes/patterns/shared_patterns.json'));k=collections.Counter((p.get('name'),p.get('scan_query'),p.get('scan_file_glob')) for p in d);print(len`

#### `R14-02` increment_match_count pro Treffer: 97% der Scan-Laufzeit ist Counter-Bookkeeping (50 s fuer ein 2-Datei-Projekt)

* **Datei:** `analysis/tools/base.py:335` - **Quelle:** A-Befund `A-R13-02` - **confidence:** hoch
* **Root Cause:** _run_shared_pattern_scans ruft increment_match_count() einmal je Pattern-mit-Treffern auf; jedes Inkrement macht unter _store_lock() einen vollstaendigen Load + Full-Rewrite + fsync des gesamten Stores (3.1 MB). R13 verteuerte den Einzelschreibvorgang durch fsync/flock von 17.3 ms auf 113.4 ms (6.6x) -> O(Treffer x Storegroesse).
* **Beleg:** Store mit Live-Bestand (3916 Patterns, 3.13 MB): increment_match_count 131.0 ms/Aufruf, reines Laden 30.8 ms; write_text (alt) 17.3 ms vs _write_json_atomic (neu) 113.4 ms = 6.56x. _run_shared_pattern_scans auf proj/ mit 2 Dateien: 49.97 s mit Inkrementen, 1.62 s mit no-op-Inkrement (identische 410 Treffer) -> 48.36 s = 97% Bookkeeping.
* **Fix:** Zaehler sammeln und in EINEM Lock-Zyklus schreiben: neues increment_match_counts(dict[str,int]) in shared/patterns.py, das einmal laedt und einmal atomar schreibt; _run_shared_pattern_scans ruft es genau einmal am Ende auf. Alternativ Statistik in eine separate kleine Datei auslagern.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HOME=/home/jo/.hermes/cache/scratch/r14/A-data SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/A-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/e9b_attrib.py`

#### `R14-03` Scan-Summary zaehlt Roh-Severities, gespeichert werden gedeckelte — eine Antwort nennt 41 P0, die Session hat 2

* **Datei:** `bughunt/bughunt_scanrunner.py:545` - **Quelle:** B-Befund `B-01` - **confidence:** hoch
* **Root Cause:** get_scan_summary() (bughunt_scanrunner.py:545-563) gruppiert die Kandidaten nach f['severity'] aus dem Runner, also nach Pattern-Severity ohne Kontext. Der Fixture-Deckel (_capped_severity, scan.py:54-65) greift ausschliesslich beim Speichern in _add_auto_findings (scan.py:184). Die Antwort enthaelt damit zwei widersprechende Wahrheiten: Summary 'P0: 41' und 20 auto_findings mit P0, waehrend die Session daraus 35x P3 und nur 2x P0 macht.
* **Beleg:** Frischprozess, preset=python-backend, auto_add_findings=true: summary head = ['6400 automatische Treffer:', '[P0] P0: 41 Treffer', '[P1] P1: 8 Treffer', '[P2] P2: 6351 Treffer'] — Session danach: Counter({'P2': 463, 'P3': 35, 'P0': 2}), stored total 500. Also 41 gemeldete P0 vs 2 gespeicherte P0 in derselben Antwort. Repro: /home/jo/.hermes/cache/scratch/r14/repro2.py (Abschnitt '=== auto_add=true ==='), Rohdaten resp_autoadd.json.
* **Fix:** Summary aus demselben, gedeckelten Kandidatensatz bilden: Severity einmal zentral in batch_grep_scans bzw. direkt nach dem Runner-Eintrag cappen (f['severity'] = _capped_severity(...)) und zusaetzlich 'severity_raw' mitfuehren; get_scan_summary zaehlt dann das, was auch gespeichert wird.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro2.py`

#### `R14-04` 500er-Cap ist severity-blind und ordnungsabhaengig: Test-Rauschen frisst alle Slots, P0 aus spaeteren Patterns verschwinden komplett

* **Datei:** `bughunt/tools/scan.py:214` - **Quelle:** B-Befund `B-02` - **confidence:** hoch
* **Root Cause:** MAX_AUTO_FINDINGS (scan.py:26) wird in der Kandidatenreihenfolge des Runners abgearbeitet (created_count >= max_findings -> continue, scan.py:214-219). Es gibt keine Sortierung nach Severity und keinen Vorrang fuer P0/P1. Patterns, die im Preset nach einem Vieltreffer-Pattern stehen, werden systematisch abgeschnitten; findings_truncated (scan.py:249) nennt nur die Anzahl, nicht Severity oder Pattern.
* **Beleg:** 6400 Kandidaten, 500 gespeichert. kept = 500: P0 29 / P1 8 / P2 463, davon C011 323 + C007 130 = 453 (90,6%) reines tests/-Rauschen. dropped = 5900: 5888x C011 (P2) + 12x C022 (P0). Patterns, die in der Session gar nicht mehr vorkommen: ['C022']. Unter den 12 verlorenen P0 sind 7 Treffer in .githooks/pre-commit (.githooks/pre-commit:14,227,228,247,248,251,252). findings_truncated = 5900 nennt weder Severity noch Pattern. Repro: /home/jo/.hermes/cache/scratch/r14/repro1.py + Auswertung scan_result.json.
* **Fix:** Vor dem Cap nach Severity sortieren (P0,P1,P2,P3,INFO) und je Severity ein eigenes Budget fuehren; mindestens aber in findings_truncated die Verteilung der nicht gespeicherten Kandidaten ({'P0': 12, 'P2': 5888}) und die betroffenen Pattern-IDs mitliefern.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro1.py`

#### `R14-05` incomplete:false, obwohl 3 von 34 Patterns nicht gelaufen sind — code_intel-Ausfaelle landen nur als Prosa in scan_notes

* **Datei:** `bughunt/tools/scan.py:277` - **Quelle:** B-Befund `B-03` - **confidence:** hoch
* **Root Cause:** Der Runner schreibt einen fehlgeschlagenen/uebersprungenen code_intel-Scan nur als Klartext-Notiz ('Scan uebersprungen', bughunt_scanrunner.py:496-500) und setzt keinen Eintrag in scan_status. _build_scan_result leitet incomplete ausschliesslich aus bool(scan_status) ab (scan.py:277). Damit ist der Statuskanal fuer genau die Klasse von Ausfaellen blind, die der Kommentar an scanrunner.py:471 ('Graceful Degradation') ausdruecklich zulaesst.
* **Beleg:** Antwort mit auto_add_findings=false: incomplete = False, scan_status = {}, aber scan_notes enthaelt '⚠️ C020 ... code_search (op=todo_finder) nicht verfügbar (Plugin?) — Scan übersprungen', '⚠️ C021 (Duplicate Code-Blöcke): code_review (op=duplicates) ... übersprungen', '⚠️ C024 ... code_review (op=unused_finder) ... übersprungen'. Die Timeout-Variante ist im Livebetrieb derselbe Pfad (tool_status = last_error, z.B. 'code_review: Timeout'). Nur der grep-Kanal setzt Status: grep_batch(timeout=0) -> status={'C011': 'timeout'} -> incomplete wuerde True.
* **Fix:** In batch_grep_scans fuer jede uebersprungene code_intel-Pattern-ID scan_status[pattern_id] = 'skipped:<tool_status>' setzen (oder ein eigenes Feld 'skipped_patterns'), damit incomplete/scan_status die Abdeckung ehrlich abbildet. Notiz und Statuskanal duerfen nicht auseinanderlaufen.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro2.py`

#### `R14-06` bug_hunt_scan schreibt automatische Findings in eine bereits geschlossene Session

* **Datei:** `bughunt/tools/scan.py:154` - **Quelle:** C-Befund `C-01` - **confidence:** hoch
* **Root Cause:** Der Closed-Guard existiert nur im Finding-Handler (bughunt/tools/session.py:130). _add_auto_findings (bughunt/tools/scan.py:154) ruft session.add_finding direkt und prueft session.status/closed_at nie, also umgeht auto_add_findings=true den Zustandsvertrag.
* **Beleg:** --- F1 close: {"total_findings": 0, "status": "closed"} / --- F1 finding-nach-close: {"status": "error", "message": "Session ... ist geschlossen (seit ...)"} / --- F1 scan-nach-close: {"status": "ok", "auto_findings_count": 3} / --- F1 stats: {"total": 3, "by_status": {"open": 3}}. Folge im Live-Lauf: report zeigt status=closed mit total_findings=1030, open_findings=1030 (23 beim close).
* **Fix:** In bug_hunt_scan vor _add_auto_findings denselben Guard wie in bug_hunt_finding ziehen (session.closed_at/status) und mit fmt_err abbrechen; Guard als gemeinsame Funktion in core/model.py ablegen statt im Tool.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro_C.py`

#### `R14-07` scan akzeptiert eine Datei als Scan-Pfad und meldet status=ok mit 'Keine automatischen Treffer'

* **Datei:** `bughunt/tools/scan.py:363` - **Quelle:** C-Befund `C-02` - **confidence:** hoch
* **Root Cause:** scan.py:363 prueft nur os.path.exists(scan_path); eine Datei besteht diese Pruefung. Danach laufen Grep/Regex ueber ein Nicht-Verzeichnis, liefern 0 Treffer und der Nullbefund wird als gueltiges Negativergebnis zurueckgegeben. Das Ergebnis enthaelt zudem kein Feld mit dem effektiv gescannten Pfad, der Aufrufer kann den stillen Skip nicht erkennen.
* **Beleg:** --- F2 scan-auf-Datei: {"status": "ok", "secs": 0.03, "summary": "🔍 Keine automatischen Treffer", "echo_path": false} (path=/etc/hostname). Vergleich: path=/nonexistent/xyz liefert korrekt "Scan-Pfad existiert nicht" — nur der Datei-Fall rutscht durch.
* **Fix:** Auf os.path.isdir(scan_path) umstellen und den effektiven Pfad als 'scan_path' in die Antwort aufnehmen; bei Nicht-Verzeichnis fmt_err('Scan-Pfad ist kein Verzeichnis: ...').
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro_C.py`

#### `R14-08` Sechs analysis-Ops pruefen die Pfad-Existenz nicht und liefern fuer /nonexistent/xyz status=ok mit erfundenen Kennzahlen

* **Datei:** `analysis/tools/base.py:26` - **Quelle:** C-Befund `C-03` - **confidence:** hoch
* **Root Cause:** analysis/tools/base.py:26 _validate_path prueft nur leer/Laenge/Steuerzeichen/Traversal, nie os.path.exists. Tools, die sich darauf verlassen (performance, security, pattern_discover, dependency_risk, review, test_insight), laufen deshalb auf nicht existierenden Pfaden; inspect/architecture/deadcode/framework/risk/diff_analysis haben eigene Existenz-Checks und lehnen ab. Ergebnis: gleiche Eingabe, zwei Vertraege.
* **Beleg:** F3 mit path=/nonexistent/xyz: performance {"status":"ok","ok":true}; pattern_discover {"status":"ok","patterns_scanned":3922}; dependency_risk {"status":"ok","risk_level":"low","risk_score":0.0,"summary":"⚠️ Risk Score: 0.0/10 (low)"}; review summary "0 Dateien | +0 -0, Security: 0 Findings"; test_insight "Tests gefunden: 0"; security ok mit findings={}.
* **Fix:** In _validate_and_resolve_path zusaetzlich os.path.exists/resolve verlangen (Fehler 'Path not found') und den Check fuer alle 12 Pfad-Ops verpflichtend machen; risk_level bei fehlender Datenbasis auf 'unknown' statt 'low'.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro_C.py`

#### `R14-09` analysis_performance meldet status=ok/ok=true, wenn alle drei Sub-Tool-Calls fehlgeschlagen sind

* **Datei:** `analysis/tools/perf_sec.py:139` - **Quelle:** C-Befund `C-04` - **confidence:** hoch (Statusvertrag); der Sub-Tool-Ausfall selbst ist umgebungsabhaengig (code_intel im Frischprozess nicht registriert)
* **Root Cause:** perf_sec.py:139 gibt unbedingt fmt_ok(report) zurueck; der Totalausfall steht nur in report['sections'][*_error]/dispatch_error und im verschachtelten summary.degraded, nicht im Statuskanal. fmt_ok setzt status='ok', ok=true.
* **Beleg:** F4: {"status": "ok", "ok": true, "sections": ["complexity_error", "hot_paths_error", "metrics_error"], "degraded": true} — sections mit "dispatch_error": "alle 3 Tool-Calls fehlgeschlagen (Unknown tool: code_complexity)".
* **Fix:** Bei sections_completed==0 fmt_err(...) bzw. status='degraded' + ok=false liefern; 'degraded' auf die Top-Ebene heben, damit Aufrufer nicht in summary graben muessen.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro_C.py`

### P2 (10)

#### `R14-10` Kaputter Pattern-Store: Analyse meldet status=ok mit 0 gescannten Patterns, ohne Signal im Ergebnis

* **Datei:** `analysis/tools/base.py:281` - **Quelle:** A-Befund `A-R13-03` - **confidence:** hoch
* **Root Cause:** Der neue except PatternStoreCorrupt-Zweig setzt patterns = [] und laesst den Lauf weiterlaufen. Das Ergebnis enthaelt dann pattern_matches=[] und patterns_scanned=0, aber weder incomplete noch scan_status (die setzt nur der grep_batch-Timeout-Pfad). Der Konsument analysis_deadcode prueft nur `if shared.get("pattern_matches")` und uebernimmt patterns_scanned nur bei Treffern -> der Aufrufer sieht ein sauberes 'ok'.
* **Beleg:** Store={kaputt} + analysis_deadcode_tool(kinds=['code-quality']): Log 'shared patterns unlesbar, Scan ohne Patterns', Rueckgabe status='ok', summary={'total_unused': 0}, kein Hinweis auf 0 Patterns. Direktaufruf: _run_shared_pattern_scans -> {"pattern_matches": [], "patterns_scanned": 0}, 'incomplete' gesetzt? False, 'scan_status' gesetzt? False.
* **Fix:** Im except-Zweig Flags setzen (pattern_store_error=str(e), incomplete=True) und patterns_scanned immer in summary uebernehmen; analysis_deadcode/perf_sec sollen incomplete/pattern_store_error als 'partial' abbilden statt 'ok'. Zusaetzlich Reparaturpfad anbieten (Store nach .corrupt umbenennen), da PatternStoreCorrupt sonst dauerhaft blockiert.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HOME=/home/jo/.hermes/cache/scratch/r14/A-data SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/A-data PROJ=/home/jo/.hermes/cache/scratch/r14/proj /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/e3_corrupt.py`

#### `R14-11` _store_lock ist nicht reentrant und ohne Timeout: ein verschachtelter save_pattern blockiert dauerhaft und legt alle Schreiber des Prozesses lahm

* **Datei:** `shared/patterns.py:102` - **Quelle:** A-Befund `A-R13-04` - **confidence:** hoch
* **Root Cause:** fcntl.flock(LOCK_EX) auf einem frisch geoeffneten fd blockiert auch im selben Prozess (Lock haengt an der open file description, nicht am Prozess). Ein Aufruf von save_pattern/increment_match_count/delete_pattern innerhalb eines gehaltenen _store_lock wartet auf sich selbst; kein LOCK_NB, kein Timeout, keine Reentrancy-Erkennung. Der wartende Thread haelt seinen eigenen Lock-fd -> alle weiteren Schreiber warten ebenfalls.
* **Beleg:** Frischprozess: 'with _store_lock(): save_pattern(...)' -> Thread nach 5 s noch am Leben, kein Rueckgabewert, keine Exception (Deadlock). 4 Threads, die danach nur save_pattern aufriefen, waren alle blockiert (alive=4, ok=0) - ein einziger reentranter Aufruf legt den Prozess still. Ohne reentranten Aufruf laufen 4 parallele Threads sauber durch (0.01 s, 4 Patterns).
* **Fix:** Reentrancy ueber threading.local-Zaehler erlauben (bei depth>0 kein zweites flock) und flock(LOCK_EX|LOCK_NB) mit Retry/Timeout (z.B. 10 s) verwenden, damit ein verklemmter Lock als TimeoutError sichtbar wird statt zu haengen. Deadlock-Test ergaenzen.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HOME=/home/jo/.hermes/cache/scratch/r14/A-data SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/A-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/e1_lock.py`

#### `R14-12` Fixture-Deckel senkt nur P0/P1: 6211 C011-Treffer aus tests/ bleiben P2 und dominieren Zaehlung und Cap

* **Datei:** `bughunt/tools/scan.py:63` - **Quelle:** B-Befund `B-04` - **confidence:** hoch
* **Root Cause:** _capped_severity deckelt ausschliesslich sev in {'P0','P1'} (scan.py:63). C011 ('assert als Production-Check') ist als P2 definiert; die 6211 Treffer (97% aller Kandidaten, praktisch alle aus tests/) werden weder herabgestuft noch vom Cap ausgenommen. Der R11-11-Deckel beantwortet damit nur die Frage 'kein falsches P0 aus Fixtures', nicht 'kein Rauschen aus Fixtures'.
* **Beleg:** Counter(severity) der 6400 Kandidaten = {'P2': 6351, 'P0': 41, 'P1': 8}; Counter(pattern_id).most_common() = [('C011', 6211), ('C007', 130), ...]. Nach dem Speichern: P3 = 35 (nur aus P0/P1 gedeckelt), C011 bleibt 323x P2 im Cap. _capped_severity('P2', 'tests/x.py') gibt 'P2' zurueck (repro4.py Abschnitt A zeigt cap nur fuer P0-Eingaben).
* **Fix:** Fixture-Treffer entweder ganz aus der Zaehlung/Cap-Logik nehmen (eigenes Feld 'fixture_findings_count') oder fuer Fixture-Pfade generell auf P3/INFO deckeln und die Zahl getrennt ausweisen; sonst bleibt die Session-Bilanz auch nach R11-11 von tests/-Rauschen bestimmt.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro1.py`

#### `R14-13` Selbsttreffer bleiben P0: die R11-04-Gegenprobe wird von der Prosa selbst ausgehebelt und greift im Scan-Pfad gar nicht

* **Datei:** `bughunt/bughunt_hooks.py:350` - **Quelle:** B-Befund `B-05` - **confidence:** hoch
* **Root Cause:** Zwei Ursachen. (1) bug_hunt_scan ruft _verify_command_injection nie auf — die Gegenprobe existiert nur im analysis(op=security)-Hook (Aufrufstellen: bughunt_hooks.py:284, Definition 324; keine Referenz in bughunt_scanrunner.py/scan.py), S023-Treffer aus dem Preset-Scan werden also ungeprueft gespeichert. (2) Die Gegenprobe liest ein ±3-Zeilen-Fenster und akzeptiert jede Zeile mit 'shell=True' (bughunt_hooks.py:350). Die Docstrings, die den Selbsttreffer erzeugen, enthalten 'shell=True' als Prosa — der Check bestaetigt den Falschtreffer statt ihn zu verwerfen.
* **Beleg:** hooks._verify_command_injection({'rule':'S023 Command Injection','file':'.../bughunt/bughunt_hooks.py','line':281}) -> True; dasselbe fuer line 327 -> True. Kontext 281-283: '# R11-04: der Scanner meldet ``subprocess.run([...])`` als CRITICAL / # Command Injection, obwohl ohne shell=True kein Interpreter im Spiel / # ist.' Die beiden Treffer sind die einzigen P0, die nach dem Cap in der Session uebrig bleiben (stored P0 = 2, beide bughunt_hooks.py).
* **Fix:** Gegenprobe im Scan-Pfad ebenfalls anwenden und am Fundort pruefen, ob die Trefferzeile Code ist (Kommentar-/String-Kontext erkennen, z.B. via tokenize/ast statt Zeilenfenster) — 'shell=True' nur werten, wenn es in derselben Call-Klammer steht wie das gematchte subprocess-Muster.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro4.py  (Abschnitt C)`

#### `R14-14` Hooks kappen Auto-Findings still auf 20 (findings_list[:20]) ohne Zaehler

* **Datei:** `bughunt/bughunt_hooks.py:280` - **Quelle:** B-Befund `B-06` - **confidence:** hoch
* **Root Cause:** Die Schleife ueber die Security-Findings schneidet die Liste hart auf 20 (bughunt_hooks.py:280). 'dropped' zaehlt nur Exceptions beim Anlegen (Zeile 304-315), nicht die weggeschnittenen Kandidaten. Der Aufrufer erfaehrt nirgends, dass weitere Treffer existierten.
* **Beleg:** Craft: analysis-Ergebnis mit 25 CRITICAL-Findings an _auto_create_findings_from_security -> Session enthaelt 20 Findings, keine Notiz/Zaehler fuer die fehlenden 5 (Print: '25 Findings geliefert -> gespeichert: 20').
* **Fix:** Cap konstant machen (MAX_AUTO_FINDINGS o.ae.), die Zahl der nicht uebernommenen Kandidaten als Feld/Log mitfuehren und in der Hook-Antwort nennen — analog zu findings_truncated im Scan.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro4.py  (Abschnitt D)`

#### `R14-15` Dublettenpruefung ist O(n^2) ueber alle Kandidaten und laeuft vor dem Cap

* **Datei:** `bughunt/tools/scan.py:209` - **Quelle:** B-Befund `B-07` - **confidence:** hoch
* **Root Cause:** R5-18/R7-17 haben den Cap bewusst hinter die Dublettenpruefung gezogen; dadurch laeuft fuer jeden Kandidaten ein linearer Scan ueber 'known' (scan.py:177, 209: next((x for x in known if is_same_finding(...)))) und `known` waechst bis zur Kandidatenzahl (auch fuer abgeschnittene Kandidaten, scan.py:218). Kosten quadratisch in der Trefferzahl, ohne Timeout und ohne Obergrenze fuer die Kandidatenliste.
* **Beleg:** _add_auto_findings auf 6400 Kandidaten: 5,3 s reine Laufzeit, added=500, stored=500. Lineare Skalierung auf ein grosses Repo (z.B. 64k Treffer) ergibt ~100x -> ~9 Minuten innerhalb eines Tool-Calls; der grep-Teil selbst brauchte nur 3,1 s.
* **Fix:** Key-basierte Dedupe (Set aus (pattern_id, file, line, column, evidence-hash)) statt linearer is_same_finding-Suche; 'known' nur bis zum Cap fuellen oder als Set/Dict fuehren.
* **Repro:** `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3 -c "..." (Messung in /home/jo/.hermes/cache/scratch/r14, Abschnitt 'add_auto_findings auf 6400 Kandidaten')`

#### `R14-16` scan meldet incomplete=false und status=ok, obwohl 18.618 von 19.118 Treffern verworfen wurden

* **Datei:** `bughunt/tools/scan.py:277` - **Quelle:** C-Befund `C-05` - **confidence:** hoch
* **Root Cause:** scan.py:277 leitet 'incomplete' ausschliesslich aus scan_status (grep/regex-Timeout) ab. Der Cap MAX_AUTO_FINDINGS=500 (scan.py:26) und die daraus folgende Truncation landen nur in findings_truncated/auto_findings_omitted, nicht im Vollstaendigkeitskanal.
* **Beleg:** F5: {"status": "ok", "incomplete": false, "auto_findings_count": 500, "findings_truncated": 18618, "auto_findings_omitted": 19098, "summary": "🔍 19118 automatische Treffer:"}. Timeout-Faelle setzen incomplete dagegen korrekt auf true (p-dotdot: scan_status={...partial}, incomplete=true).
* **Fix:** incomplete = bool(scan_status) or findings_truncated > 0 or auto_findings_omitted > 0; zusaetzlich status='partial' bei Truncation.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/repro_C.py`

#### `R14-17` scan hat keinen Timeout- und keinen max_files-Parameter: 77 s auf einem normalen Repo, auf '~' oder '/' ueber 60 s ohne jedes Ergebnis

* **Datei:** `bughunt/tools/scan.py:333` - **Quelle:** C-Befund `C-06` - **confidence:** hoch
* **Root Cause:** scan.py:333 expandiert '~' zum Home-Verzeichnis und scannt es vollstaendig; batch_grep_scans (bughunt_scanrunner.py:371) laeuft ueber den ganzen Baum (grep-Timeout 70 s pro Aufruf, regex 60 s), es gibt weder ein Datei-Limit noch einen vom Aufrufer setzbaren Timeout, und waehrend des Laufs kommt keine Zwischenmeldung. analysis_deadcode hat dagegen einen timeout-Parameter.
* **Beleg:** scan /home/jo/dev/plugins: {"status":"ok"} nach 76.77 s. scan path='~' und path='/': kein Ergebnis innerhalb 60 s bzw. 40 s (Prozess extern gekillt, TIMEOUT). scan path='/etc/hostname': 0.03 s. Symlink-Loop-Baum: 2 s (kein Loop-Problem).
* **Fix:** Parameter timeout/max_files am Tool ergaenzen (Default z.B. 30 s/5000 Dateien), '~'/grossen Baeumen eine harte Obergrenze setzen und bei Abbruch status='partial' + incomplete=true melden; Pfad vor dem Lauf gegen Home/Root warnen.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/drive.py /home/jo/.hermes/cache/scratch/r14/c4.json /home/jo/.hermes/cache/scratch/r14/out.json`

#### `R14-18` Keine Laengenbegrenzung fuer Finding-Felder: ein 100-KB-Titel macht stats 100 KB und list 225 KB

* **Datei:** `bughunt/tools/session.py:117` - **Quelle:** C-Befund `C-07` - **confidence:** hoch
* **Root Cause:** bug_hunt_finding (bughunt/tools/session.py:117) uebernimmt title/description/evidence/file/tags ungeprueft; title/description/file landen unveraendert in Listen-, Report- und Export-Antworten. list gibt zusaetzlich counts_by_severity etc. doppelt aus und blaeht die Antwort weiter auf.
* **Beleg:** finding mit title='A'*100000 -> Antwort 100.149 Bytes; danach stats 100.551 Bytes, list 225.253 Bytes, report(markdown) 212.529 Bytes. Emoji/NUL ('💥🔥 Ünïcode \u0000 NUL') wird unveraendert gespeichert und zurueckgegeben.
* **Fix:** Feldlaengen deckeln (title <=200, description/evidence <=4000, file <=1024) und mit typed error ablehnen; Steuerzeichen filtern; list/report auf maximal N Zeichen kuerzen und Kuerzung explizit melden.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/drive.py /home/jo/.hermes/cache/scratch/r14/c6.json /home/jo/.hermes/cache/scratch/r14/out.json`

#### `R14-19` research_schedule legt bei gleichem Namen/Query/Intervall ein zweites Planning an und verlangt einen zweiten Cron-Job

* **Datei:** `research/tools/schedule.py:38` - **Quelle:** C-Befund `C-08` - **confidence:** hoch
* **Root Cause:** research/tools/schedule.py:38 erzeugt bei jedem Aufruf unbedingt eine neue research_id; es gibt weder einen Lookup auf (name, query, interval) noch einen Hinweis auf den existierenden Plan. Beide Antworten tragen auto_setup=true und eine cronjob-Anweisung.
* **Beleg:** r-schedule -> research_id 49e2b54e, auto_setup true; r-schedule-dup (identischer query/name/interval) -> research_id aed44752, ebenfalls auto_setup true. status(show_orphans=true) zeigt danach einen haengenden Plan.
* **Fix:** Vor dem Anlegen auf bestehende Plaene mit gleichem Namen filtern und entweder idempotent dieselbe research_id zurueckgeben oder mit 'schedule existiert bereits' abbrechen.
* **Repro:** `cd /home/jo/dev/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins SCOUT_DATA_DIR=/home/jo/.hermes/cache/scratch/r14/C-data /home/jo/.hermes/hermes-agent/venv/bin/python3 /home/jo/.hermes/cache/scratch/r14/drive.py /home/jo/.hermes/cache/scratch/r14/c16.json /home/jo/.hermes/cache/scratch/r14/out.json`

### P3 (13)

#### `R14-20` Atomares Schreiben aendert die Dateirechte still von 0644 auf 0600

* **Datei:** `shared/patterns.py:64` - **Quelle:** A-Befund `A-R13-05` - **confidence:** hoch
* **Root Cause:** tempfile.mkstemp() legt die Temp-Datei mit 0600 an; os.replace uebernimmt diesen Modus fuer die Zieldatei. Der alte Modus wird nicht uebernommen (kein fchmod auf den Modus der Zieldatei) und die Aenderung wird nicht protokolliert.
* **Beleg:** Store vorher 0o644 -> nach save_pattern 0o600 (mode before: 0o644, after: 0o600, drift: True). Die .lock-Datei entsteht dagegen mit 0o664 (open 'a+' + umask).
* **Fix:** Vor dem Replace den Modus der Zieldatei ermitteln und per os.fchmod(fd, mode) auf die Temp-Datei anwenden (Default 0o644 bei neuer Datei); sonst bricht z.B. ein root-Cron-Lauf die Lesbarkeit fuer den Benutzer dauerhaft.

#### `R14-21` Atomic-Write ist nicht crashfest verankert (kein Verzeichnis-fsync) und laesst bei SIGKILL .tmp-Reste liegen

* **Datei:** `shared/patterns.py:71` - **Quelle:** A-Befund `A-R13-06` - **confidence:** hoch
* **Root Cause:** Nur die Temp-Datei wird gefsync't, danach os.replace — ohne fsync auf dem Verzeichnis-fd ist der Rename nach Stromausfall/Kernel-Crash nicht garantiert dauerhaft. Aufgeraeumt wird ausschliesslich im except-Zweig; SIGKILL/Stromausfall hinterlaesst die Temp-Datei, und es gibt keinen Sweep fuer alte .tmp-Dateien.
* **Beleg:** fsync-Spy: fsync-Ziel ist ausschliesslich '.../.shared_patterns.json.2d5wrb56.tmp', Verzeichnis gefsync't: False. SIGKILL waehrend des Schreibens (60000 Patterns): Store bleibt korrekt (24 B), aber '.shared_patterns.json.gg7n1a6c.tmp' (297986 B, 0600) bleibt liegen.
* **Fix:** Nach os.replace ein fsync auf einem mit os.open(dir, O_DIRECTORY) geoeffneten Verzeichnis-fd ausfuehren; beim Start verwaiste '.<store>.*.tmp' (aelter als X Minuten) loeschen.

#### `R14-22` fd-Leck, wenn os.fdopen scheitert (z.B. EMFILE): der mkstemp-fd wird nie geschlossen

* **Datei:** `shared/patterns.py:67` - **Quelle:** A-Befund `A-R13-07` - **confidence:** hoch
* **Root Cause:** Der fd aus tempfile.mkstemp() wird erst durch os.fdopen uebernommen. Wirft os.fdopen (EMFILE/ENOMEM), laeuft der except-Zweig nur os.unlink(tmp_name) — ohne os.close(fd). Die Temp-Datei verschwindet, der Deskriptor bleibt offen.
* **Beleg:** os.fdopen auf OSError(EMFILE) gepatcht, dann _write_json_atomic: fds before/after = 4 5 => LEAK: True, tmp-Reste: []. Der regulaere Fehlerpfad ist sauber (set-Objekt als Daten -> TypeError, fds 4->4, keine .tmp-Reste).
* **Fix:** fd = -1 initialisieren und im except-Zweig os.close(fd) versuchen (OSError schlucken), bevor unlink laeuft.

#### `R14-23` _ERHALT_FELDER macht created_at/match_count unloeschbar und widerspricht dem Erhalt-Versprechen bei Delete+Re-Save

* **Datei:** `shared/patterns.py:134` - **Quelle:** A-Befund `A-R13-08` - **confidence:** hoch
* **Root Cause:** Beim Update werden created_at und match_count immer aus dem Altbestand ueberschrieben, ohne Opt-out — ein bewusstes Zuruecksetzen ist ueber die Public API unmoeglich. Gleichzeitig setzt der explizite-ID-Pfad (Zeile 148-150) created_at nur fuer automatisch generierte IDs: nach delete_pattern + save_pattern mit derselben ID verschwindet created_at komplett.
* **Beleg:** save_pattern({'pattern_id':'P001','created_at':'','match_count':0}) auf P001 mit created_at=2026-01-01/match_count=7 -> created_at bleibt '2026-01-01T00:00:00Z', match_count bleibt 7. delete_pattern + save_pattern({'pattern_id':'P001'}) -> Keys nur ['name','pattern_id'], created_at None; ueber Auto-ID entsteht created_at=2026-12-08T09:42:50Z.
* **Fix:** Opt-out ermoeglichen (z.B. 'reset_stats': True oder Sentinel None setzt Feld) und created_at im expliziten-ID-Pfad ebenfalls defaulten; Verhalten im Docstring von save_pattern dokumentieren.

#### `R14-24` Migration schreibt den Store auch bei 0 migrierten Patterns neu und verwirft Eintraege ohne pattern_id, setzt aber den Marker

* **Datei:** `shared/patterns.py:358` - **Quelle:** A-Befund `A-R13-09` - **confidence:** hoch
* **Root Cause:** _save_patterns(patterns) laeuft bedingungslos, auch wenn migrated == 0 (voller Rewrite + fsync des 3-MB-Stores je Aktivierung, solange der Marker fehlt). Eintraege ohne pattern_id werden durch `if pid and ...` still uebersprungen, der Marker wird trotzdem geschrieben — ein spaeterer Lauf holt sie wegen des Markers nie nach.
* **Beleg:** Quelle mit 3 Eintraegen (C001, ohne-ID, C002): migrate -> 2, Store ['C001','C002'], Marker True, zweiter Lauf -> 0, 'OHNE id' im Store: False. Quelle liegt danach unveraendert da, der Verlust ist ohne manuellen Eingriff nicht reparierbar.
* **Fix:** Schreiben nur wenn migrated > 0; Eintraege ohne pattern_id mit generierter ID uebernehmen (wie das alte save_pattern) oder Migration mit Warnung abbrechen und Marker NICHT setzen, solange Eintraege verworfen wurden.

#### `R14-25` CPP_DETECTOR, JAVA_DETECTOR, RUBY_DETECTOR sind tote Re-Exports (nicht in __all__, kein Konsument)

* **Datei:** `shared/framework_detector.py:21` - **Quelle:** A-Befund `A-R13-10` - **confidence:** hoch
* **Root Cause:** Die Fassade importiert die drei Detektoren, listet sie aber nicht in __all__ und referenziert sie nirgends; nur FORGEJO_ACTIONS_DETECTOR hat einen __all__-Eintrag. Kein Modul importiert sie aus dieser Fassade — ruff F401 wird nur durch das dateiweite `# ruff: noqa: F401` verdeckt.
* **Beleg:** Referenzsuche: CPP_DETECTOR/JAVA_DETECTOR/RUBY_DETECTOR kommen nur in shared/detectors/catalog.py (Definition + ALL_DETECTORS) und in den Importzeilen von framework_detector.py vor. FORGEJO_ACTIONS_DETECTOR dagegen zusaetzlich in __all__ (Zeile 54) und in shared/detectors/__init__.py.
* **Fix:** Entweder die drei Namen in __all__ aufnehmen (konsistent zu FORGEJO_ACTIONS_DETECTOR) oder die Imports entfernen; noqa F401 nicht als Deckmantel fuer echte tote Importe nutzen.

#### `R14-26` Kommentar 'C8: Deadline fuer den ganzen Lauf' ohne Implementierung — nur 60s pro grep-Aufruf, kein Gesamtbudget, kein --max-count

* **Datei:** `shared/grep_batch.py:772` - **Quelle:** B-Befund `B-08` - **confidence:** hoch
* **Root Cause:** An grep_batch.py:772 steht der Kommentar 'C8: Deadline fuer den ganzen Lauf.', die naechste Zeile berechnet nur glob_root. Es gibt weder eine Deadline-Variable noch eine Restzeit-Weitergabe: jedes Chunk-/Einzel-Grep bekommt erneut timeout=DEFAULT_TIMEOUT (60s, Zeile 28/547). Bei n Glob-Gruppen x Chunks ist die Laufzeit nach oben offen; zusaetzlich fehlt --max-count, die volle Trefferliste wird in den Speicher gelesen.
* **Beleg:** Suche im Modul: 'deadline' kommt genau einmal vor (Zeile 772, Kommentar); 'max-count'/'max_count' 0 Treffer; 'Thread'/'concurrent'/'Executor' 0 Treffer (der Lauf ist rein sequenziell). Messung: 7 Patterns -> 3 grep-Subprozesse, 1,7 s; das Preset mit 34 Patterns -> 6400 Treffer in 3,1 s, ohne Gesamtlimit.
* **Fix:** Entweder Deadline implementieren (monotonic-Start, pro Aufruf timeout=min(DEFAULT_TIMEOUT, remaining) und bei Restzeit 0 den Status 'timeout' setzen) oder den irrefuehrenden C8-Kommentar entfernen und das Fehlen eines Gesamtbudgets dokumentieren.

#### `R14-27` hashlib.md5 als Dedupe-Key ist semantisch korrekt, aber nicht FIPS-fest (kein usedforsecurity=False)

* **Datei:** `bughunt/core/patterns.py:122` - **Quelle:** B-Befund `B-09` - **confidence:** mittel
* **Root Cause:** _pattern_hash dient ausschliesslich der Dublettenerkennung von Custom-Patterns (name + scan_query) — keine Sicherheitsfunktion, md5 ist als Cache-Key also vertretbar. Der Aufruf hashlib.md5(...) ohne usedforsecurity=False wirft jedoch auf einem FIPS-faehigen OpenSSL (Python >= 3.9) ValueError; save_custom_pattern faengt nur Validierungsfehler, der Aufruf wuerde mit einem Traceback enden.
* **Beleg:** Einzige md5-Nutzung im Repo: patterns.py:122 'return hashlib.md5(f"{name}::{scan_query}".encode()).hexdigest()'; kein 'usedforsecurity' im Modul (Suche ueber bughunt/core/patterns.py: 2 Treffer, beide Zeile 122). Verwendung nur in _pattern_hash -> save_custom_pattern (Zeile 211/220), also reine Dedupe-Logik.
* **Fix:** hashlib.md5(..., usedforsecurity=False) verwenden (oder sha256) — dokumentiert die Nicht-Sicherheits-Rolle und bleibt auf FIPS-Systemen lauffaehig.

#### `R14-28` Fixture-Heuristik deckelt Produktionsdateien mit test_-Praefix auf P3 (falsche Entschaerfung)

* **Datei:** `bughunt/tools/scan.py:48` - **Quelle:** B-Befund `B-10` - **confidence:** mittel
* **Root Cause:** _is_fixture_file prueft nur den Dateinamen: name.startswith(('test_','conftest')) (scan.py:48-51), unabhaengig vom Verzeichnis. Eine echte Produktionsdatei wie src/test_runner.py oder app/test_model.py gilt damit als Fixture und verliert P0/P1 -> P3. Die Verzeichnispruefung (segments & _FIXTURE_DIRS) ist korrekt, der Namenszweig ist zu breit.
* **Beleg:** _is_fixture_file('src/test_model.py') -> True, _capped_severity('P0','src/test_model.py') -> 'P3'; ebenso 'app.py' -> False/P0 (korrekt), 'conftest.py' -> True/P3 (korrekt, R11 S2-02 ist gefixt).
* **Fix:** Dateinamen-Zweig nur fuer bekannte Test-Endungen verwenden (*_test.py, test_*.py nur in Verbindung mit Testverzeichnis oder pytest-Konvention wie tests/ bzw. Datei enthaelt keine Produktionsimporte); mindestens 'test_'-Praefix ausserhalb von Testverzeichnissen nicht deckeln, sondern nur markieren.

#### `R14-29` Dispatcher setzt type/enum durch, ignoriert aber minimum/maximum aus dem Schema

* **Datei:** `namespaces.py:178` - **Quelle:** C-Befund `C-09` - **confidence:** hoch
* **Root Cause:** namespaces.py:178 baut das zusammengefuehrte Schema nur aus type/items/enum; minimum/maximum werden verworfen und damit nie validiert. Werte unter dem Minimum kommen ungeprueft beim Handler an, Werte ueber dem Maximum werden still geklemmt.
* **Beleg:** inspect depth=0 (Schema minimum 1) -> {"status":"ok","depth":0}; trend days=-7 (minimum 1) -> {"status":"ok","days":-7}; inspect depth=99 (maximum 5) -> still 5; research search limit=-1 -> ok; deadcode max_files=-1 -> ok.
* **Fix:** minimum/maximum (und pattern/minLength) in die Whitelist aufnehmen und im Validator mit Wertfehler ablehnen statt zu klemmen.

#### `R14-30` scan behandelt path='' als 'nimm session.project' (still), waehrend path='   ' einen Fehler wirft — und die Antwort nennt den gescannten Pfad nie

* **Datei:** `bughunt/tools/scan.py:332` - **Quelle:** C-Befund `C-10` - **confidence:** hoch
* **Root Cause:** scan.py:332 ersetzt einen leeren/fehlenden path durch session.project, ohne das zu melden; nach .strip() bleibt '   ' uebrig und wird als leerer Pfad abgelehnt. Weil die Antwort kein Feld mit dem effektiven Pfad enthaelt, ist der stille Fallback fuer den Aufrufer nicht nachvollziehbar.
* **Beleg:** path='' -> status ok, 34 Patterns, 3 Treffer aus /tmp/proj-a (Session-Projekt); path='   ' -> {"error": "Scan-Pfad ist leer (weder path noch session.project gesetzt)"}; path='\n' -> ebenfalls stiller Fallback auf das Session-Projekt.
* **Fix:** Fallback explizit machen ('scan_path_source': 'session_project' | 'arg') oder bei leerem path einen Fehler verlangen; Ausgabe immer mit effektivem Pfad.

#### `R14-31` analysis_report deklariert 'findings' als object — die naheliegende Liste wird abgelehnt, der Handler rechnet danach mit len()

* **Datei:** `analysis/tools/report.py:22` - **Quelle:** C-Befund `C-11` - **confidence:** hoch
* **Root Cause:** Der Schema-Eintrag fuer analysis_report.findings ist type=object ('Key findings'), analysis_report_tool macht aber nur args.get('findings', {}) und len(findings). Ein Aufruf mit einer Findings-Liste scheitert am Dispatcher-Typfehler, ein String wuerde len() auf Zeichen zaehlen.
* **Beleg:** analysis_report scope='x' findings=[] -> {"status":"error","message":"report: Typfehler: findings (object erwartet, list erhalten)"}; findings='notalist' -> derselbe Typfehler; nur ein Dict wird akzeptiert.
* **Fix:** findings als oneOf[array,object] deklarieren und im Handler beide Formen normalisieren (Liste -> {'items': [...]}); finding_count dann aus der normalisierten Form bilden.

#### `R14-32` research_status benutzt mit status='not_found' ein drittes Statusvokabular ausserhalb von ok/error

* **Datei:** `research/tools/search.py:440` - **Quelle:** C-Befund `C-12` - **confidence:** hoch
* **Root Cause:** research/tools/search.py:440 setzt status='not_found' (plus record_status='not_found', ok=false), waehrend alle anderen Tools der drei Namespaces nur ok/error/partial/not_found je nach Namespace verwenden. Ein Aufrufer, der auf status=='ok' prueft, wertet das als Fehler, einer der auf 'error' prueft, als Erfolg.
* **Beleg:** research_status research_id='deadbeef' -> {"status": "not_found", "research_id": "deadbeef", "message": "Keine Recherche mit ID 'deadbeef' gefunden.", "record_status": "not_found", "ok": false}. Zum Vergleich: research_delete/research_export/research_save liefern bei derselben ID status='error'.
* **Fix:** Einheitlich status='error' + code='not_found' verwenden (oder das Vokabular fuer alle drei Namespaces dokumentieren und im Dispatcher pruefen).

## Fix-Empfehlung (Vorschlag, nicht ausgefuehrt)

### Welle 1 - Scan-Ergebnisehrlichkeit (P1)

* `R14-03` (P1) Scan-Summary zaehlt Roh-Severities, gespeichert werden gedeckelte — eine Antwort nennt 41 P0, die Session hat 2 - `bughunt/bughunt_scanrunner.py:545`
* `R14-04` (P1) 500er-Cap ist severity-blind und ordnungsabhaengig: Test-Rauschen frisst alle Slots, P0 aus spaeteren Patterns verschwin - `bughunt/tools/scan.py:214`
* `R14-05` (P1) incomplete:false, obwohl 3 von 34 Patterns nicht gelaufen sind — code_intel-Ausfaelle landen nur als Prosa in scan_notes - `bughunt/tools/scan.py:277`
* `R14-16` (P2) scan meldet incomplete=false und status=ok, obwohl 18.618 von 19.118 Treffern verworfen wurden - `bughunt/tools/scan.py:277`
* `R14-06` (P1) bug_hunt_scan schreibt automatische Findings in eine bereits geschlossene Session - `bughunt/tools/scan.py:154`
* `R14-07` (P1) scan akzeptiert eine Datei als Scan-Pfad und meldet status=ok mit 'Keine automatischen Treffer' - `bughunt/tools/scan.py:363`

### Welle 2 - Pattern-Store (P1/P2)

* `R14-01` (P1) Pattern-Ableitung dedupliziert nicht: identische Patterns werden endlos neu angelegt (Live-Store 3916 Eintraege, 197 ein - `bughunt/bughunt_hooks.py:663`
* `R14-02` (P1) increment_match_count pro Treffer: 97% der Scan-Laufzeit ist Counter-Bookkeeping (50 s fuer ein 2-Datei-Projekt) - `analysis/tools/base.py:335`
* `R14-10` (P2) Kaputter Pattern-Store: Analyse meldet status=ok mit 0 gescannten Patterns, ohne Signal im Ergebnis - `analysis/tools/base.py:281`
* `R14-11` (P2) _store_lock ist nicht reentrant und ohne Timeout: ein verschachtelter save_pattern blockiert dauerhaft und legt alle Sch - `shared/patterns.py:102`
* `R14-20` (P3) Atomares Schreiben aendert die Dateirechte still von 0644 auf 0600 - `shared/patterns.py:64`
* `R14-21` (P3) Atomic-Write ist nicht crashfest verankert (kein Verzeichnis-fsync) und laesst bei SIGKILL .tmp-Reste liegen - `shared/patterns.py:71`
* `R14-22` (P3) fd-Leck, wenn os.fdopen scheitert (z.B. EMFILE): der mkstemp-fd wird nie geschlossen - `shared/patterns.py:67`
* `R14-23` (P3) _ERHALT_FELDER macht created_at/match_count unloeschbar und widerspricht dem Erhalt-Versprechen bei Delete+Re-Save - `shared/patterns.py:134`
* `R14-24` (P3) Migration schreibt den Store auch bei 0 migrierten Patterns neu und verwirft Eintraege ohne pattern_id, setzt aber den M - `shared/patterns.py:358`
* `R14-25` (P3) CPP_DETECTOR, JAVA_DETECTOR, RUBY_DETECTOR sind tote Re-Exports (nicht in __all__, kein Konsument) - `shared/framework_detector.py:21`

### Welle 3 - Tool-Vertraege analysis/research (P1/P2/P3)

* `R14-08` (P1) Sechs analysis-Ops pruefen die Pfad-Existenz nicht und liefern fuer /nonexistent/xyz status=ok mit erfundenen Kennzahlen - `analysis/tools/base.py:26`
* `R14-09` (P1) analysis_performance meldet status=ok/ok=true, wenn alle drei Sub-Tool-Calls fehlgeschlagen sind - `analysis/tools/perf_sec.py:139`
* `R14-17` (P2) scan hat keinen Timeout- und keinen max_files-Parameter: 77 s auf einem normalen Repo, auf '~' oder '/' ueber 60 s ohne  - `bughunt/tools/scan.py:333`
* `R14-18` (P2) Keine Laengenbegrenzung fuer Finding-Felder: ein 100-KB-Titel macht stats 100 KB und list 225 KB - `bughunt/tools/session.py:117`
* `R14-19` (P2) research_schedule legt bei gleichem Namen/Query/Intervall ein zweites Planning an und verlangt einen zweiten Cron-Job - `research/tools/schedule.py:38`
* `R14-29` (P3) Dispatcher setzt type/enum durch, ignoriert aber minimum/maximum aus dem Schema - `namespaces.py:178`
* `R14-30` (P3) scan behandelt path='' als 'nimm session.project' (still), waehrend path='   ' einen Fehler wirft — und die Antwort nenn - `bughunt/tools/scan.py:332`
* `R14-31` (P3) analysis_report deklariert 'findings' als object — die naheliegende Liste wird abgelehnt, der Handler rechnet danach mit - `analysis/tools/report.py:22`
* `R14-32` (P3) research_status benutzt mit status='not_found' ein drittes Statusvokabular ausserhalb von ok/error - `research/tools/search.py:440`

### Welle 4 - Scan-Rauschen und Kosten (P2/P3)

* `R14-12` (P2) Fixture-Deckel senkt nur P0/P1: 6211 C011-Treffer aus tests/ bleiben P2 und dominieren Zaehlung und Cap - `bughunt/tools/scan.py:63`
* `R14-13` (P2) Selbsttreffer bleiben P0: die R11-04-Gegenprobe wird von der Prosa selbst ausgehebelt und greift im Scan-Pfad gar nicht - `bughunt/bughunt_hooks.py:350`
* `R14-14` (P2) Hooks kappen Auto-Findings still auf 20 (findings_list[:20]) ohne Zaehler - `bughunt/bughunt_hooks.py:280`
* `R14-15` (P2) Dublettenpruefung ist O(n^2) ueber alle Kandidaten und laeuft vor dem Cap - `bughunt/tools/scan.py:209`
* `R14-26` (P3) Kommentar 'C8: Deadline fuer den ganzen Lauf' ohne Implementierung — nur 60s pro grep-Aufruf, kein Gesamtbudget, kein -- - `shared/grep_batch.py:772`
* `R14-27` (P3) hashlib.md5 als Dedupe-Key ist semantisch korrekt, aber nicht FIPS-fest (kein usedforsecurity=False) - `bughunt/core/patterns.py:122`
* `R14-28` (P3) Fixture-Heuristik deckelt Produktionsdateien mit test_-Praefix auf P3 (falsche Entschaerfung) - `bughunt/tools/scan.py:48`

Begruendung der Reihenfolge: Welle 1 zuerst, weil sie die Messinstrumente selbst betrifft - solange die Scan-Antwort P0 meldet, die Session aber P3 speichert und `incomplete=false` bei 18.618 verworfenen Treffern sagt, ist jede folgende Hunt-Auswertung angreifbar. Welle 2 enthaelt den R13-Regress (97 % Laufzeit im Counter) und die Dedupe-Ursache fuer den 3-MB-Store mit 200 eindeutigen Eintraegen.

## Belege / Artefakte

* `/home/jo/.hermes/cache/scratch/r14/A.json`, `B.json`, `C.json` - Rohbefunde der drei Tiefenanalysen
* `/home/jo/.hermes/cache/scratch/r14/findings_r14.json` - konsolidierte Liste (32)
* `/home/jo/.hermes/cache/scratch/r14/v1.py`, `v2.py` - eigene Gegenproben (Datei als Scan-Pfad, Scan nach `close`, Summary-P0 vs. gespeichertes P3, Live-Store-Duplikate)
* Repros der Tiefenanalysen: `repro1.py`, `repro2.py`, `repro4.py`, `repro_C.py`, `drive.py`, `e1_lock.py`, `e2_write.py`, `e3_corrupt.py`, `e4_erhalt.py`, `e9b_attrib.py`

## Offene Punkte (nicht Teil dieser Runde)

* **R13-Welle ist unfertig**: Plan `2026-12-06-scout-0-6-43-r13-shared-store-sicher` steht auf t6 (Skips in `tests/test_analysis/test_analysis_tools.py` aktivieren, 3 Stellen), t7 (`research/fetcher.py` Env-Grenzwerte: nan/inf/negativ/0) und t8 (Release 0.6.43). Die Aenderungen aus t1-t5 liegen uncommittet im Baum, Suite ist gruen. R14-02 (Laufzeit) und R14-11 (Deadlock) betreffen genau diesen neuen Code - sinnvoll, sie in derselben Welle zu fixen statt hinterher.
* **Runde 12 hat keinen Report**: `skills/references/` enthaelt runde9/10/11, aber keinen runde12-Report (die 3 Befunde stecken nur in Commit `b1ea83e` und den Tests `test_r12_*.py`).
* **Ruff**: 2 Import-Order-Fehler in den R13-Zeilen (`analysis/tools/base.py`, `shared/patterns.py`), `ruff check --fix` behebt beide.
* **Test-Isolation**: Tiefenanalyse A meldete 2 Fehlschlaege in `tests/test_research/` unter umgebogenem `HOME`/`SCOUT_DATA_DIR`, in der Baseline 0. Das riecht nach Umgebungsabhaengigkeit der Tests - noch nicht belegt, im naechsten Lauf pruefen.
* **Store-Bereinigung**: 3922 Eintraege, 200 eindeutig (1262x Fehlende Return Types, 795x assert, 410x console.log). Der Fix in Welle 2 verhindert neue Duplikate, entfernt aber keine - einmaliger Merge noetig.
