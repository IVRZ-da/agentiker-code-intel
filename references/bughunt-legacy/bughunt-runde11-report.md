# Bug-Hunt Runde 11 — Scout v0.6.36

**Basis:** `fa1da27` (VERSION 0.6.36, Arbeitsbaum sauber). Vorgänger: Runde 10 (50 Befunde,
alle offen dokumentiert in `bughunt-runde10-report.md`).
**Hunt-Session:** `bc3063cf-eed`, Scope comprehensive, Fokus session-persistence, scan-engines,
dispatcher, analysis-vertraege.
**Ergebnis:** **33 neue Befunde — 11 P2, 21 P3, 1 INFO, kein echter P0.** 37 zusätzliche
Scan-Treffer (alle aus `tests/**`) als Fixture-/CLI-Rauschen triagiert; 18 Hypothesen in den
Tiefenanalysen verworfen.

## Baseline

Die Suite war schon vor dem Hunt rot — auf sauberem Baum:

```
1 failed, 3489 passed, 41 skipped
FAILED tests/test_r4_fix_stufe5.py::test_javascript_has_patterns
```

Der Test liest den globalen Store `~/.hermes/patterns/shared_patterns.json` (316 Patterns,
315 `**/*.{ts,tsx}`, 1 `**/*.py`, **0 javascript**) statt einer Fixture. Er ist damit
host-abhängig und deckt zugleich eine echte Lücke auf (R11-05/R11-06).

## Methodik

Drei Quellen, jede mit eigenem Beleg:

1. **Live-`analysis`-Ops + `code_intel`** gegen das eigene Repo — die Tool-Fläche als Hundefutter.
   Jede Sektion, die dabei ausfiel, wurde am Code nachgewiesen, nicht nur am Fehlertext.
2. **Drei parallele Tiefenanalysen** (Persistenz, Scan-Engines, Dispatcher/Verträge) mit
   Reproducer-Pflicht im Frischprozess, danach Gegenprüfung der P2-Belege hier.
3. **Grenzargument-Proben** (`scout-r11-probe.py`, `scout-r11-probe2.py`): Pfad-Traversal,
   NUL/Überlänge, unbekannte Presets, falsche Typen, knappe Timeouts.

**Wichtiger Messbefund (Messumgebung):** der laufende Gateway liefert trotz identischer
VERSION gecachten Code. `analysis(op=framework)` meldete live `fastapi` (high) mit Evidenz aus
`tests/`, im Frischprozess auf demselben Commit nur `python` + `bash`. Die Live-Aussage
„fastapi im Eigen-Repo" war also ein Cache-Artefakt und ist **nicht** als Repo-Befund erfasst.
Die verbliebenen Live-Werte (Sektionsfehler, 59.817 Zeichen) sind am aktuellen Code belegt.

## Schwerpunkte

* **Die Analyse-Ops sind teilweise tot und melden das als Erfolg** (R11-01/02/03/10, S3-01/03):
  `architecture.dependency_graph` fällt bei jedem Default-Aufruf aus (`format='text'`), die
  `complexity`-Sektion verlangt ein `directory=true`, das im Schema fehlt, `security.errors`
  ruft `search_by_error` ohne `error`. `sections_completed`/`degraded` erkennen nur einen der
  beiden Fehlerkanäle.
* **Ein gemeinsamer 4-Thread-Pool** (S3-02) macht jeden Timeout zur Kollateralschädigung:
  vier hängende Calls, danach meldet auch ein instant antwortendes Tool „timeout".
* **Verträge, die still nichts tun**: `response_format=concise` wird für 12 von 20 Ops
  angenommen und ignoriert (S3-06), `get_patterns_for_frameworks` filtert nichts (R11-07),
  der Sprachfilter normalisiert nicht (R11-08), `patterns` als String wird zeichenweise
  zerlegt (S2-03).
* **Persistenz**: unhashable Finding-`id` blockiert `save_session` dauerhaft ohne
  Store-Defekt-Meldung (S1-02); `.lock`/`.tmp` werden nie aufgeräumt (S1-04).
* **Scan-Wahrheit**: fehlender Projektpfad liefert `status: ok` + „keine Treffer" (R11-13);
  Dateinamen mit `
` zerlegen die grep-Ausgabe (S2-01); Auto-Findings erben die
  Pattern-Severity, 25 P0 aus `tests/` in einem Lauf (R11-11).

## Fix-Empfehlung (Vorschlag, nicht ausgeführt)

1. **0.6.37 — Analyse-Verträge** (R11-01/02/03/09/10, S3-01/03/04/05/06): `format` nur
   durchreichen, wenn der Ziel-Op es kennt; `directory=true` ins Schema; `search_by_error`
   mit `error`; ein Statuskanal statt zwei; `response_format` nur anbieten, wo es wirkt;
   framework-Evidenz kappen und `instruction` nur bei Abweichung setzen.
2. **0.6.38 — Scan-Wahrheit & Engine** (R11-04/11/13/14, S2-01/03/04): NUL-Rahmen statt
   `splitlines()`; `patterns` typnormalisieren; fehlender Pfad = Fehlerstatus; `.lock`/`.tmp`
   im Cleanup; Severity für Fixture-Treffer herabstufen.
3. **0.6.39 — Persistenz** (S1-01/02/03/05/06): `_payload_defect` prüft Finding-Elemente,
   `_MERGE_FILL_FIELDS` um `line`/`column`/`file` erweitern, `_apply_payload` auf bekannte
   Felder begrenzen.
4. **0.6.40 — Kleinbefunde** (R11-05/06/07/08/12, S3-02/07/08/09): Test-Isolation über
   Fixture-Store, js-Patterns im Shared-Store oder `javascript`→`typescript`-Alias,
   Pool pro Dispatch, Intent mit Wortgrenzen, `expanduser` mit Fallback.

## Belege

`/home/jo/.hermes/cache/scratch/`:
`scout-r11-analysis.md` (Live-Messung), `scout-r11-proben.json` + `scout-r11-proben-bughunt.json`
(Grenzproben), `scout-r11-{store,scan,dispatch}/REPORT.md` (Tiefenanalysen, je mit Reproducer
und verworfener Hypothesenliste).

---


- **Session:** `bc3063cf-eed`
- **Scope:** comprehensive
- **Status:** open
- **Started:** 2026-12-04T18:53:07.082253+00:00
- **Findings:** 35 offen (37 abgeschlossen)

## Severity Breakdown

- 🔴 **P0:** 2
- 🟡 **P2:** 12
- 🔵 **P3:** 20
- ⚪ **INFO:** 1

## P0 Findings (2)

### 🔴 `[P0]` 🔴 CRITICAL: Security Finding
- **Pattern:** `COMMAND_INJECTION-1`
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/graph_patterns.py:486`
### 🔴 `[P0]` 🔴 CRITICAL: Security Finding
- **Pattern:** `COMMAND_INJECTION-1`
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/graph_patterns.py:512`
## P2 Findings (12)

### 🟡 `[P2]` R11-01 analysis architecture: dependency_graph-Sektion faellt immer aus (fmt=text)
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/arch_deadcode.py:78`
- **Beschreibung:** fmt = args.get('format','text') wird ungefiltert an code_dependency_graph gereicht; das Tool erlaubt nur mermaid|tree|json. Aufruf ohne format laesst die Sektion ausfallen. Repro: analysis(op='architecture', path=<dir>).
- **Evidenz:** `live: dependency_graph: "code_graph: op 'dependency_graph' does not accept format='text' (valid: mermaid, tree, json)"; Code arch_deadcode.py:54+78`
### 🟡 `[P2]` R11-02 analysis performance: complexity-Sektion bei Verzeichnis tot
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/perf_sec.py:88`
- **Beschreibung:** code_complexity bekommt nur path; bei Verzeichnis verlangt das Tool directory=true. Der Parameter fehlt im analysis-Schema, der Aufrufer kann den Fall nicht beheben. Repro: analysis(op='performance', path=<dir>).
- **Evidenz:** `live: complexity "/home/jo/dev/plugins/scout is a directory - pass directory=true to scan it"; Code perf_sec.py:88`
### 🟡 `[P2]` R11-03 analysis security: errors-Sektion ruft search_by_error ohne error auf
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/perf_sec.py:168`
- **Beschreibung:** _call_tool('code_search_by_error', path=path) ohne Pflichtparameter error; die errors-Sektion kann nie Befunde liefern. Repro: analysis(op='security', path=<dir>) mit kinds inkl. errors.
- **Evidenz:** `live: errors ["code_search: op 'search_by_error' requires error (got: path)"]; Code perf_sec.py:168 (registry-Zweig :179 uebergibt error)`
### 🟡 `[P2]` R11-05 Testsuite rot: test_javascript_has_patterns liest globalen Store
- **Fundort:** `/home/jo/dev/plugins/scout/tests/test_r4_fix_stufe5.py:78`
- **Beschreibung:** test_javascript_has_patterns liest den globalen Store ~/.hermes/patterns/shared_patterns.json (316 Patterns, 315 ts/tsx, 0 js) statt einer Fixture. Suite: 3489 passed, 1 failed auf sauberem Baum. Repro: PYTHONPATH=/home/jo/dev/plugins venv/bin/python -m pytest tests/test_r4_fix_stufe5.py -q --no-cov
- **Evidenz:** `FAILED test_javascript_has_patterns: assert 0 > 0; patterns.py:19-20 PATTERNS_DIR=Path.home()/'.hermes'/'patterns'`
### 🟡 `[P2]` R11-06 get_patterns_for_analysis(javascript) dauerhaft leer
- **Fundort:** `/home/jo/dev/plugins/scout/shared/patterns.py:107`
- **Beschreibung:** lang_map kennt javascript, aber der Shared-Store hat nur Globs '**/*.{ts,tsx}' (315) und '**/*.py' (1); fuer javascript kommt immer [] zurueck, obwohl der R4-20-Kommentar den Fall als gefixt darstellt. Repro: scout-r11-probe.py patterns_by_language.
- **Evidenz:** `''=316, python=1, javascript=0, typescript=315, go=0, java=0, 'python '=0`
### 🟡 `[P2]` R11-10 analysis deadcode: Ausfall bleibt status=ok und total_unused=0
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/arch_deadcode.py:136`
- **Beschreibung:** Faellt eine Sektion aus (Timeout oder fehlende code_intel-Bridge), bleibt status=ok und summary meldet total_unused=0; Ausfall und 'keine ungenutzten Imports' sind nicht unterscheidbar. Gateway: duplicates timed_out 200/274. Frisch: Sektionen fehlen, total_unused=0. Repro: scout-r11-probe.py deadcode_timeout3.
- **Evidenz:** `live {timed_out:true, files_scanned:200, files_available:274}; frisch {status:ok, dups null, total_unused:0}`
### 🟡 `[P2]` S1-02 Unhashable Finding-id macht save_session dauerhaft unmoeglich
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/core/persistence.py:269`
- **Beschreibung:** The unhashable id makes save_session dauerhaft unmoeglich: _payload_defect prueft nur isinstance(findings, list), _merge_findings nutzt f['id'] als dict-Key -> TypeError, session_load_error liefert None.
- **Evidenz:** `Repro probe2.py: '1) load_session: True | session_load_error: None / 1) save_session: TypeError -> unhashable type: list'`
### 🟡 `[P2]` S2-01 Dateiname mit Newline zerlegt grep-Ausgabe, Treffer verloren/Phantompfad
- **Fundort:** `/home/jo/dev/plugins/scout/shared/grep_batch.py:583`
- **Beschreibung:** grep -Z trennt den Dateinamen mit NUL, aber _run_grep liest text=True und zerteilt mit splitlines() vor der NUL-Auswertung; ein Dateiname mit \n wird zerschnitten, der Rumpf als file='ird.py' geparst und dann je nach CWD als skipped_outside verworfen oder unter Phantompfad gespeichert.
- **Evidenz:** `probe3_newline.py: Baum mit we\nird.py + SECRET_TOKEN -> Treffer verloren bzw. file='ird.py', skipped_outside:1`
### 🟡 `[P2]` S3-02 Gemeinsamer 4-Thread-Pool: 4 haengende Calls legen jeden Folge-Call lahm
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/base.py:102`
- **Beschreibung:** Ein modulglobaler ThreadPoolExecutor(max_workers=4) fuer alle Tool-Calls; der Timeout beendet nur das Warten, nicht den Worker. Nach vier langsamen Calls laeuft ein instant antwortender Handler in den Timeout des Aufrufers, der das unschuldige Tool beschuldigt.
- **Evidenz:** `p4_parallel_dispatch.py Case e: fast_tool -> 'timeout after 1s' nach 4x hang_tool`
### 🟡 `[P2]` S3-05 analysis framework: 59.817 Zeichen, summary+instruction+profile dreifach
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/framework_query_move.py:35`
- **Beschreibung:** Der Handler gibt den humanlesbaren Text als summary und, mit Pfad-Prefix, als instruction aus (identisch) und dieselben Fakten strukturiert als profile: 59.817 Zeichen fuer ein Framework, davon 13.640 doppelt, 59.139 beschreiben dieselben Fakten dreifach.
- **Evidenz:** `p6_framework_size.py: json-anteile profile=31810 summary=13640 instruction=13689`
### 🟡 `[P2]` S3-06 response_format=concise wird fuer 12 von 20 Ops still ignoriert
- **Fundort:** `/home/jo/dev/plugins/scout/__init__.py:126`
- **Beschreibung:** Das gemergte analysis-Schema bewirbt response_format fuer alle 20 Ops, _wrap_response_format verdichtet aber nur, wenn die eigene Tool-Schema-Property existiert; 12 der 20 Ops haben sie nicht, der Parameter wird still ignoriert. Gemessen: detailed == concise == 59817, condense_json wuerde 1573 liefern.
- **Evidenz:** `p6_framework_size.py / p7_condense_check.py`
### 🟡 `[P2]` R11-13 bughunt scan: fehlender Projektpfad liefert status ok und keine Treffer
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/tools/scan.py:249`
- **Beschreibung:** scan auf Session mit project='~' liefert status ok und 'Keine automatischen Treffer', waehrend grep_batch 'Projektpfad existiert nicht' meldet — Ausfall wird als sauberes Ergebnis praesentiert. Beleg: bug_hunt_scan({'session_id':<tilde>,'patterns':['security']}).
- **Evidenz:** `grep batch: Projektpfad existiert nicht: ~ | regex_scan: Projektpfad missing_path: ~ | Antwort: {'status': 'ok'} + '🔍 Keine automatischen Treffer'`
## P3 Findings (20)

### 🟢 `[P3]` R11-04 analysis security: subprocess-Liste als CRITICAL Command-Injection gemeldet
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/graph_patterns.py:486`
- **Beschreibung:** Der Scanner meldet subprocess.run([...]) mit Listenargument als CRITICAL Command Injection, obwohl kein shell=True und keine String-Konkatenation vorliegt (graph_patterns.py:486/512). Live-Messung; im Frischprozess nicht reproduzierbar, weil die code_intel-Bridge dort fehlt.
- **Evidenz:** `live: 2x COMMAND_INJECTION-1 CRITICAL auf subprocess.run(['grep', ...], capture_output=True)`
### 🟢 `[P3]` R11-07 get_patterns_for_frameworks filtert nichts, leerer Name matcht alles
- **Fundort:** `/home/jo/dev/plugins/scout/shared/patterns.py:156`
- **Beschreibung:** get_patterns_for_frameworks liefert fuer {}, {'name':'fastapi'} und {'name':''} jeweils 316 — der Filter greift nie, ein leerer Framework-Name zaehlt als Treffer; fastapi+javascript ergibt 0. Repro: scout-r11-probe.py framework_pattern_filter.
- **Evidenz:** `generic_all=316, fastapi=316, fastapi_js=0, empty_name=316`
### 🟢 `[P3]` R11-08 Sprachfilter ohne Normalisierung: python -Leerzeichen liefert 0
- **Fundort:** `/home/jo/dev/plugins/scout/shared/patterns.py:117`
- **Beschreibung:** Sprachfilter wird nicht normalisiert: 'python ' (Leerzeichen) und 'PHP' liefern still 0 Patterns statt Fehler oder Treffer. Repro: scout-r11-probe.py patterns_by_language.
- **Evidenz:** `'python '=0, 'PHP'=0`
### 🟢 `[P3]` R11-09 analysis inspect auf Verzeichnis inspiziert nur __init__.py
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/inspect.py:29`
- **Beschreibung:** Bei path=<Verzeichnis> inspiziert der Handler nur die erste Datei (__init__.py): 24 Symbole, symbols_truncated 19, keine Rekursion und kein Hinweis, dass nur eine Datei betrachtet wurde. Live-Messung.
- **Evidenz:** `analysis(op='inspect', path=<repo>, depth=1) -> 24 Symbole, alle aus __init__.py`
### 🟢 `[P3]` R11-11 Auto-Scan setzt Pattern-Severity: 25 P0 aus tests/ in einem Lauf
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/tools/scan.py:112`
- **Beschreibung:** Alle 37 Auto-Scan-Treffer dieses Laufs tragen die Pattern-Severity (S023 Command Injection = P0, Hardcoded Secrets = P0); 25 davon sind P0, obwohl sie ausschliesslich aus tests/** stammen. Der Banner meldet dann 'P0=2' (bzw. P0=25), bevor irgendwer triagiert hat.
- **Evidenz:** `Session bc3063cf-eed: 25 von 25 Auto-Findings P0, alle file unter tests/; bughunt/data/patterns_data.json:1343-1346 S023 severity P0`
### 🟢 `[P3]` R11-12 analysis security schreibt CRITICAL-Findings in die aktive Hunt-Session
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/bughunt_hooks.py:193`
- **Beschreibung:** analysis(op='security') legt seine CRITICAL-Treffer als Findings in der aktuell aktiven Hunt-Session ab (bda50fdb, ad98d085), ohne Projektbezug und ohne Auto-Triage. Fremde Analyse-Laeufe veraendern damit die Bilanz einer Hunt-Session.
- **Evidenz:** `Session bc3063cf-eed: 2 Findings '🔴 CRITICAL: Security Finding' entstanden aus analysis(op=security, path=scout)`
### 🟢 `[P3]` S1-01 _MERGE_FILL_FIELDS verliert line/column beim id-Merge
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/core/persistence.py:140`
- **Beschreibung:** Der Feld-Merge fuellt nur evidence/description/suggested_fix/notes, nicht line/column/file; ein zeilenloser neuerer Eintrag gewinnt und der Re-Scan erkennt keine Dublette mehr (is_same_finding verlangt gleiche line).
- **Evidenz:** `Repro + Ausgabe in /home/jo/.hermes/cache/scratch/scout-r11-store/REPORT.md (S1-01)`
### 🟢 `[P3]` S1-03 _apply_payload ueberschreibt Methoden durch unbekannte Felder
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/core/persistence.py:385`
- **Beschreibung:** _apply_payload macht setattr fuer unbekannte Top-Level-Felder; ein Feld 'close' verdeckt die Methode close() und bleibt in der Datei.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-store/REPORT.md (S1-03)`
### 🟢 `[P3]` S1-04 Cleanup raeumt nur *.json, .lock und .tmp bleiben fuer immer
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/core/persistence.py:630`
- **Beschreibung:** cleanup_old_sessions globbt nur *.json; .lock-Dateien pro Session und verwaiste mkstemp-Reste nach Prozess-Kill werden von keinem Pfad entfernt.
- **Evidenz:** `Session-Verzeichnis enthaelt .lock-Dateien ohne json-Gegenstueck; Repro in REPORT.md (S1-04)`
### 🟢 `[P3]` S1-05 Pattern-Update ueberschreibt Metadaten mit Defaults, Nicht-String-Felder crashen
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/core/patterns.py:206`
- **Beschreibung:** Der Update-Pfad schreibt alle uebergebenen Felder, _pattern_save liefert immer ''/[]-Defaults -> description/tags/source_* werden geleert; _validate_custom_pattern ruft .strip()/.upper() auf beliebige Typen und die Tools fangen nur ValueError.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-store/REPORT.md (S1-05)`
### 🟢 `[P3]` S2-02 Fixture-Filter greift nur ueber Verzeichnisnamen, Wurzel-conftest umgeht ihn
- **Fundort:** `/home/jo/dev/plugins/scout/shared/detectors/base.py:273`
- **Beschreibung:** _is_fixture_content prueft nur Elternverzeichnis-Segmente gegen _FIXTURE_DIRS; Dateien im Projektwurzelverzeichnis (conftest.py, test_*.py) haben keine Segmente, und _marker_hit akzeptiert 'from fastapi import' am Zeilenanfang auch in einem Triple-Quote-String. Folge: fastapi high fuer ein Projekt ohne FastAPI.
- **Evidenz:** `probe7_fixture.py: fastapi: [('backend','fastapi','high',[('conftest.py','from fastapi import')])]`
### 🟢 `[P3]` S2-03 patterns als String wird zeichenweise zerlegt
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/tools/scan.py:264`
- **Beschreibung:** pattern_ids = args.get('patterns', []) ohne Typnormalisierung; ein Skalar 'security' wird per list() zeichenweise zerlegt, get_pattern(char) findet nichts und der Fehler nennt eine gueltige Kategorie als unbekannt.
- **Evidenz:** `probe5_scan.py: patterns='security' -> 'Keine Patterns gefunden fuer: security'`
### 🟢 `[P3]` S2-04 auto_findings in der Scan-Antwort stumm auf 20 gekappt
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/tools/scan.py:217`
- **Beschreibung:** scan_result['auto_findings'][:20] kappt die Antwortliste hart, waehrend findings_truncated nur den MAX_AUTO_FINDINGS-Cap (500) beschreibt; bei 40 Treffern listet die Antwort 20, Summary und auto_count nennen 40.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-scan/REPORT.md (S2-04)`
### 🟢 `[P3]` S3-01 _error-Suffix-Heuristik wertet erfolgreiche Sektion als Totalausfall
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/base.py:390`
- **Beschreibung:** Fehler werden ueber den Key-Namensraum markiert (f'{key}_error') und Erfolg daraus rekonstruiert (not key.endswith('_error')); ein legitimer Key mit dieser Endung ist nicht unterscheidbar. Repro zeigt erfolgreiche Nutzlast als 'alle 1 Tool-Calls fehlgeschlagen' inklusive Payload im Fehlertext.
- **Evidenz:** `p2_keyerror.py in /home/jo/.hermes/cache/scratch/scout-r11-dispatch/`
### 🟢 `[P3]` S3-03 registry.dispatch liefert None bei fehlendem Host, zaehlt als Erfolg
- **Fundort:** `/home/jo/dev/plugins/scout/shared/registry.py:161`
- **Beschreibung:** _dispatch_hermes_tool gibt None zurueck, wenn kein Host importierbar ist oder der Context-Dispatch wirft — identisch zu 'Tool lieferte nichts'. _parallel_dispatch zaehlt None als completed: kein dispatch_error, sections_completed zaehlt die Sektion.
- **Evidenz:** `Repro in REPORT.md (S3-03): {'symbols': None}, sections_completed 1`
### 🟢 `[P3]` S3-04 calls-Struktur ungeprueft: fehlendes key reisst den ganzen Dispatch ab
- **Fundort:** `/home/jo/dev/plugins/scout/analysis/tools/base.py:352`
- **Beschreibung:** call['key']/call['name'] und dict(call.get('kwargs')) laufen vor dem try und ausserhalb jedes Futures; fehlendes key -> KeyError, kwargs als Liste -> ValueError, bereits eingereichte Futures laufen weiter und ihre Ergebnisse sind verloren.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-dispatch/REPORT.md (S3-04)`
### 🟢 `[P3]` R11-14 bughunt start akzeptiert ~ unexpandiert, scan findet den Pfad nicht
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/tools/session.py:51`
- **Beschreibung:** bug_hunt_start akzeptiert '~' ohne Warnung (es prueft offenbar expandiert), speichert aber das unexpandierte '~' in der Session; der Scan expandiert nicht und meldet missing_path. Repro: start(project='~') -> session, danach scan -> 'Projektpfad existiert nicht: ~'.
- **Evidenz:** `start_tilde: {'project': '~', 'status': 'open'} ohne warning; scan: 'Projektpfad existiert nicht: ~'`
### 🟢 `[P3]` S3-07 Persistenz-Ausfall bleibt im Tool-Ergebnis unsichtbar
- **Fundort:** `/home/jo/dev/plugins/scout/shared/memory.py:156`
- **Beschreibung:** _open_store faengt Import-/Oeffnungsfehler, warnt einmalig und gibt None; persist liefert False ohne Exception, kein Handler prueft den Rueckgabewert oder schreibt ein persisted-Feld; on_session_end verwirft die Session trotz False.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-dispatch/REPORT.md (S3-07)`
### 🟢 `[P3]` S3-08 Intent per Substring ohne Wortgrenzen (untersuche/stable/debugge)
- **Fundort:** `/home/jo/dev/plugins/scout/shared/intent.py:259`
- **Beschreibung:** kw in msg_lower trifft Wortinneres: 'suche' in 'untersuche', 'table' in 'stable'/'portable', 'api' in 'Capital', 'index' in 'index.html', 'bug' in 'debugge'; feste Domaenen-Gewichte entscheiden dann gegen den spezifischeren Treffer. _INTENT_CONTEXTS wird beim Import gebaut und nie benutzt.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-dispatch/REPORT.md (S3-08)`
### 🟢 `[P3]` S3-09 SCOUT_DATA_DIR=~<tippfehler> laesst den Plugin-Import sterben
- **Fundort:** `/home/jo/dev/plugins/scout/shared/paths.py:87`
- **Beschreibung:** DATA_ROOT/LEGACY_ROOT werden auf Modulebene mit Path.expanduser().resolve() berechnet; expanduser wirft RuntimeError bei unbekanntem Benutzer, ohne try/Fallback. Folge: Import des Plugins scheitert, alle drei Namespaces und jedes Tool verschwinden ohne tool-sichtbare Fehlermeldung.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-dispatch/REPORT.md (S3-09)`
## INFO Findings (1)

### ℹ️ `[INFO]` S1-06 Finding-id wird nie normalisiert, int-IDs aus Altbestand unerreichbar
- **Fundort:** `/home/jo/dev/plugins/scout/bughunt/core/model.py:348`
- **Beschreibung:** from_dict/load_session casten id nicht nach str; update_finding vergleicht 123 == '123' und findet Altbestand-Findings nie.
- **Evidenz:** `Repro in /home/jo/.hermes/cache/scratch/scout-r11-store/REPORT.md (S1-06)`

## Fix-Status Welle 1 — 0.6.37 (`8f4ff32`, Tag `v0.6.37`)

Geschlossen (9): R11-01, R11-02, R11-03, R11-05, R11-06, R11-10, S3-01, S3-05, S3-06.

| Befund | Fix |
|---|---|
| R11-01 | `format` wird auf `mermaid/tree/json` abgebildet (`text` → `json`) |
| R11-02 | `directory=true` automatisch, wenn der Pfad ein Verzeichnis ist |
| R11-03 | errors-Sektion braucht `error=<text>`; sonst `skipped` im Report; `error` im Schema |
| R11-10 / S3-01 | `_section_failed()` / `_count_completed()`: `_error`-Key, `{status: error}` und `None` zählen als Ausfall |
| S3-05 | `instruction` entfällt, Evidenz auf 10 gekürzt (`evidence_total`); 59.817 → 2.157 Zeichen |
| S3-06 | `response_format=concise` verdichtet unabhängig von der Schema-Property |
| R11-05/06 | Test mit Fixture-Store; `javascript` erbt `ts/tsx`-Globs (763 Patterns statt 0) |

Nebenbei: Tools ohne Schema werden explizit übersprungen (vorher nur zufällig über
einen AttributeError im Wrapper). Schema-Texte gestrafft, damit das Budget von
18.000 Zeichen hält (17.978 = 4.494 Tokens).

Teststand: **3510 passed, 41 skipped** (vorher 1 failed). Alle 14 Pre-Commit-Checks grün.

**Live-Verifikation steht aus:** `plugin-deploy` tauscht Handler/Hooks, aber die
`analysis.tools.*`-Submodule bleiben im Gateway-Prozess gecacht — `analysis(op=framework)`
liefert live noch 59.817 Zeichen und `instruction`. Belastbar ist der Frischprozess
(2.157 Zeichen, Evidenz 10, js-Patterns 763). Nach dem nächsten Gateway-Neustart
gegenprüfen.

Offen aus Runde 11 (24): R11-04/07/08/09/11/12/13/14 (Welle 2–4), S1-01…06 (Persistenz),
S2-01…04 (Scan-Engine), S3-02/03/04/07/08/09.

## Fix-Status Welle 2 — 0.6.38 (`f5ad42c`, Tag `v0.6.38`)

Geschlossen (8): R11-11, R11-13, R11-14, S2-01, S2-03, S2-04, S3-02, S3-04.

| Befund | Fix |
|---|---|
| R11-13 | fehlender Projektpfad → Fehler „keine Aussage möglich" (Prüfung nach dem Lauf) |
| R11-14 | `start` speichert den expandierten Pfad; `scan` expandiert ebenfalls |
| S2-01 | `_split_grep_records()`: NUL-Rahmen statt `splitlines()` (E2E: `we\nird.py` gefunden) |
| S2-03 | `patterns` wird typnormalisiert (String → eine Kategorie) |
| S2-04 | `auto_findings_omitted` nennt die gekappte Restmenge |
| R11-11 | Fixture-Pfade (`tests/`, `conftest.py`, `*.spec.ts`) werden auf P3 gedeckelt |
| S3-02 | Executor je `_parallel_dispatch`, `_run_tool` ohne globale Warteschlange |
| S3-04 | Call-Struktur wird vor dem Submit geprüft; Rest läuft weiter |

Teststand: **3526 passed, 41 skipped** (16 neue Regressionstests in
`tests/test_r11_scan_truth.py`). Alle 14 Pre-Commit-Checks grün, deployt.

Offen aus Runde 11 (16): R11-04/07/08/09/12 (Analyse/Scanner), S1-01…06 (Persistenz),
S2-02 (Fixture-Filter Wurzel-conftest), S3-03/07/08/09 (Dispatcher/Memory/Intent).

## Fix-Status Welle 3 — 0.6.39 (`d1ea7a7`, Tag `v0.6.39`)

Geschlossen (6): S1-01, S1-02, S1-03, S1-04, S1-05, S1-06 — die Persistenz-Schicht
ist damit vollständig abgearbeitet.

| Befund | Fix |
|---|---|
| S1-02 | `_payload_defect` prüft Finding-Elemente; unhashbare `id` → `SessionUnreadableError` statt `TypeError` |
| S1-06 | IDs werden beim Laden nach `str` normalisiert (`triage` erreicht Altbestand) |
| S1-03 | `_apply_payload` setzt nur bekannte Attribute, Rest nach `extra` — Methoden bleiben Methoden |
| S1-01 | `_MERGE_FILL_FIELDS` um `line`/`column`/`file`/`category`/`pattern_id` erweitert |
| S1-04 | Cleanup entfernt `.lock` gelöschter Sessions (flock-Probe) und `.*.tmp` älter als 1 h |
| S1-05 | Leere Tool-Defaults überschreiben keine Metadaten; Typfehler enden als `ValueError` |

Teststand: **3538 passed, 41 skipped** (12 neue Regressionstests in
`tests/test_r11_persistence.py`). Alle 14 Pre-Commit-Checks grün, deployt.

Offen aus Runde 11 (10): R11-04/07/08/09/12 (Analyse/Scanner), S2-02 (Fixture-Filter
bei Wurzel-conftest), S3-03/07/08/09 (Dispatcher/Memory/Intent).

## Fix-Status Welle 4 — 0.6.40 (`bddb14b`, Tag `v0.6.40`)

Geschlossen (10): R11-04, R11-07, R11-08, R11-09, R11-12, S2-02, S3-03, S3-07,
S3-08, S3-09. Zusätzlich 2 P0 aus der Session als `false_positive` triagiert —
das waren die Auto-Findings, die R11-04/R11-12 beschreiben.

| Befund | Fix |
|---|---|
| R11-09 | inspect auf Verzeichnis: bis 50 Quelldateien, Symbole mit Herkunft, Datei-Layer mit `scope`/`note` ausgewiesen |
| R11-04 | Hook-Gegenprobe: `subprocess.run([...])` ohne `shell=True` ist keine Command Injection |
| R11-12 | Hook schreibt nur in `scope="auto"`-Sessions; Findings tragen `notes="auto: analysis(op=security)"` |
| R11-07 | Framework-Filter: leerer Name matcht nicht, Namenslisten werden erkannt, Vergleich normalisiert |
| R11-08 | Sprachfilter trimmt/kleinschreibt; unbekannte Sprache wird geloggt |
| S2-02 | Wurzel-`conftest.py`/`test_*.py` sind Fixtures; Marker im Docstring gilt nicht als Import |
| S3-03 | `None` aus dem Host-Dispatch ist im Parallel-Dispatch ein Fehler |
| S3-07 | `on_session_end` warnt für jede ausgefallene Persistenz-Domain |
| S3-08 | Intent verlangt den Wortanfang (`(?<!\w)`) statt Substring |
| S3-09 | `_expand()` fällt auf den Rohpfad zurück — `~tippfehler` killt den Import nicht mehr |

E2E-Beleg S3-09: `SCOUT_DATA_DIR='~gibtsnicht12345'` → `DATA_ROOT:
.../~gibtsnicht12345`, Plugin-Import OK.

Teststand: **3570 passed, 41 skipped** (32 neue Regressionstests in
`tests/test_r11_rest.py`). Alle 14 Pre-Commit-Checks grün, deployt.

**Runde 11 vollständig: 33 von 33 Befunden geschlossen** (plus 2 P0 als
False Positive geklärt).

Angepasste Alt-Tests (bewusste Verhaltensänderung, nicht Test-Fixerei):
`test_coverage_inspect_layers.py` (Fixture liefert jetzt eine Datei),
`test_analysis_tools.py` (Verzeichnis-Vertrag statt Datei-Layer),
`test_hooks_coverage.py`/`test_r7_bughunt_kern.py` (Hunt-Sessions tragen
`scope="auto"` für den Auto-Finding-Hook).
