# Bug-Hunt Runde 19 — Scout 0.6.57 (Fixwellen-Kanten, Aufruf-Fläche, Store-Locks, Zeitbudgets)

**Datum:** 2026-12-09 · **Session:** `bddf770e-3f2` · **Scope:** quick (drei parallele Lanes)
**Gegenstand:** 0.6.57 (R18-Fixwelle) plus Aufruf-Fläche, Session-Store und Analyse-Domain
**Baseline:** 3865 Tests grün, 8 skipped, Interpreter `~/.hermes/hermes-agent/venv`
**Diff-Fokus:** `v0.6.56..HEAD` (18 Dateien), R18-Regressionen `tests/test_bughunt/test_r18_regressions.py`

## Ergebnis

| Severity | Anzahl | IDs |
|---|---|---|
| P0 / P1 | 0 | — |
| P2 | 2 | A2, B1 |
| P3 | 11 | A1, A3, A4, B2, B3, B4, B5, C2, C3, D1, D2 |
| INFO | 3 | C1, D3, D4 |
| **gesamt** | **16** | |

Dazu 69 Automatik-Treffer, alle als `false_positive` triagiert (65 aus `tests/`, zwei
Docstring-Zitate, zwei `md5(..., usedforsecurity=False)`).

Alle 16 Befunde sind in **0.6.58** gefixt, 34 Regressionen in
`tests/test_bughunt/test_r19_regressions.py`, volle Suite 3899 passed / 8 skipped.

Ein siebter Kandidat (B6, „Schema erlaubt `severity=P4`, der Handler lehnt sie ab") hat
sich bei der Gegenprobe **widerlegt** — siehe „Stale-Gateway-Nebenbefund": im
Frischprozess bildet `normalize_severity` P4 seit R9-39 auf INFO ab.

## Was die Runde gefunden hat

### R19-A2 (P2) — `_atomic_write_json` schließt den fd doppelt

`bughunt/core/persistence.py:170,193-199`. `with os.fdopen(fd, …)` schließt den Deskriptor am
Blockende; das `finally` ruft `os.close(fd)` auf derselben Nummer erneut. Ohne Nebenläufigkeit
nur ein geschlucktes EBADF — mit einem zweiten Thread, der Dateien öffnet, trifft der zweite
close einen **fremden** Deskriptor: der Writer stirbt in 3 von 3 Läufen mit
`OSError: [Errno 9] Bad file descriptor` in Zeile 170, der Opfer-Thread sieht EBADF auf seinem
eigenen fd. R18-C2 hat den Leak (fdopen scheitert) korrekt gefixt und dabei den Doppel-Close
eingebaut; das Vorbild `shared/patterns.py` benutzt den Sentinel `fd = -1` (Gegenprobe:
20.000 Writes, 0 EBADF). Der R18-Test deckt nur den Fehlerpfad ab und bleibt grün.

**Fix:** `fh = os.fdopen(fd, "w", encoding="utf-8"); fd = -1`, danach `with fh:`;
`finally: if fd >= 0: os.close(fd)`.

### R19-B1 (P2) — `scan` erkennt Frameworks vor jeder Validierung und außerhalb des Zeitbudgets

`bughunt/tools/scan.py:106-113`. `_resolve_scan_patterns` ruft
`FrameworkDetector(scan_path).detect_fast()` — je Detector ein eigenes `rglob` über den ganzen
Baum, ohne Deadline — bevor `timeout`/`max_files` geparst und bevor `_tree_too_large` greift.
Ein Tippfehler in `patterns` kostet den Vollwalk: auf `/tmp` 149 s bis zur Fehlerantwort trotz
`timeout=1`, auf dem Repo 4,2 s; mit einer 2-s-Attrappe für `detect_fast` braucht der Aufruf
2,0 s und ruft den Detector trotzdem. Bei explizit übergebenen Patterns ist
`apply_fw_filter` ohnehin aus — die Erkennung hat dort nur Anzeigewert.

**Fix:** Validierung (`timeout`, `max_files`, `_tree_too_large`) vor die Auflösung ziehen und
die Auto-Erkennung nur laufen lassen, wenn sie den Filter wirklich speist (kein explizites
Preset/Pattern-Set), sonst mit kleinem eigenen Budget.

### R19-A1 (P3) — `grep_batch` reicht den `timeout` nicht an `regex_batch` weiter

`shared/grep_batch.py:749`: `regex_batch(pcre, project_root, status=status)`. Der Parameter
existiert (Zeile 627) und wird für die grep-Läufe benutzt; PCRE-Muster (`(?i)…`, Lookahead)
laufen mit dem Default **60 s** je Muster. Verschärfend: der PCRE-Block steht **vor** der
Deadline-Berechnung (`_deadline` erst Zeile 780), also auch außerhalb des Gesamtbudgets
`timeout × 4`. Dieselbe Halb-Fix-Klasse wie R18-B1, eine Ebene tiefer.

**Beleg:** monkeypatch zeichnet `regex_kwargs {'status': {}}` bei `timeout=7` auf; mit einem
5-s-Stub blockte `grep_batch(timeout=1)` volle 5,0 s.

### R19-B2 (P3) — `export` liefert den Dateiinhalt zusätzlich inline

`bughunt/tools/session.py:546`. `result` wird mit `content` gebaut, bevor der `output`-Zweig
die Datei schreibt; `content` wird nie entfernt. 120 Findings → Antwort 58.674 Zeichen bei
einer 58.368-Byte-Datei (`content` allein 58.005). Bei 400 Findings sind das ~199k Zeichen,
obwohl die Datei existiert.

**Fix:** `content` nur ohne `output` in die Antwort; sonst `output_path`, `content_bytes`,
Zähler.

### R19-B3 (P3) — jede `finding`-Annahme dedupliziert kubisch

`bughunt/core/persistence.py:281`. `bug_hunt_finding` → `save_session` → `_merge_findings` →
`_dedupe_incoming` scannt für jedes Finding die gesamte Bestandsliste linear
(`is_same_finding`) und schreibt die ganze Datei neu. Gemessen: 50 Findings 0,38 s
(7,6 ms/Annahme), 200 Findings 2,23 s (11,2 ms), 1.000 Findings 76,6 s; cProfile zeigt
779.550 `is_same_finding`-Aufrufe für 50 Annahmen bei 150 Bestand. R14-15 hat nur die
Scan-Dublettenprüfung auf einen Key-Index umgestellt.

**Fix:** Key-Index (`pattern_id`, `file`, `line`, `column`, Titel-Hash) in `_dedupe_incoming`.

### R19-B4 (P3) — EACCES wird als korruptes JSON gemeldet

`bughunt/core/persistence.py:458-460`. `_read_payload` liefert `None` für OSError **und** für
Parse-/Encoding-Fehler; `session_load_error` bildet beides auf „kein gültiges
JSON/UTF-8-Objekt" ab. `chmod 000` auf die Session-Datei führt damit zu einer
Reparaturaufforderung für eine intakte Datei, während das Log `[Errno 13] Permission denied`
zeigt.

**Fix:** Lese-OSError als `str(exc)` durchreichen, Korruptionsmeldung nur für
`JSONDecodeError`/`UnicodeDecodeError`.

### R19-B5 (P3) — Handler-Ebene ohne Typprüfung

`bughunt/tools/session.py:77`. `scope=['quick']` lässt `if scope not in valid_scopes` (set) mit
`TypeError: unhashable type: 'list'` aus dem Handler fliegen (kein Envelope); `line=NaN` wird
angenommen und als `"line": NaN` persistiert — ein strikter RFC-8259-Parser scheitert
(`bad const`). Über den Dispatcher sind beide Fälle sauber abgewiesen; Hooks und direkte
Handler-Aufrufe umgehen die einzige Prüfinstanz. R18-B6 (INFO) beschreibt nur stille
Fehlinterpretation, nicht den Ausnahmefluchtpfad und nicht das ungültige JSON.

**Fix:** `scope`/`line` im Handler typ- und bereichsprüfen; `_atomic_write_json` mit
`allow_nan=False`.

### R19-A3 (P3) — `_finding_count`: Beifang-Zähler ergeben 1 Fund

`analysis/tools/report.py:41-57`. R18-A3 nahm Beifang-Basen nur im Listen-Zweig aus der
Count-Summe; ein Dict **ohne** Liste fällt auf `sum(1 for v in findings.values() if v is not
None)` und meldet für reine Beifang-Zähler 1:

| Eingabe | Ergebnis | erwartet |
|---|---|---|
| `{"items": [], "recommendations_count": 4}` | 0 | 0 ✔ |
| `{"notes_count": 3}` / `{"sources_count": 2}` / `{"warnings_count": 1}` | **1** | 0 |
| `{"count": 0}` | 1 | 0 |

**Fix:** Fallback nur Schlüssel zählen lassen, deren Basis nicht in `_NON_FINDING_BASES` liegt.

### R19-A4 (P3) — Log echot die rohe `session_id`

`bughunt/core/persistence.py:57`: die Exception trägt `{session_id!r}` ungekürzt;
`load_session:555` und `delete_session:622` loggen sie per `logger.warning(..., e)`.
`bug_hunt_list({'session_id': 'x'*100000})` erzeugt eine **100.000-Zeichen-Logzeile** im
Journal (Antwort selbst bleibt bei 1.694 Zeichen — R18-B5 hält).

**Fix:** ID in der Exception kürzen (`erste 64 … (len=N)`).

### R19-C2 (P3) — `cleanup_old_sessions` löscht ohne Session-Lock

`bughunt/core/persistence.py:799-820`. Beide Pfade (Alter, Anzahl) rufen `f.unlink()` direkt;
`delete_session` lockt seit R9-13 genau deshalb. Ein Halter arbeitet anschließend unter einem
Lock, der seine Datei nicht mehr schützt; umgekehrt kann `cleanup` zwischen `exists()` und
`_read_payload` löschen, und `save_session` meldet fälschlich „beschädigt". `cleanup` läuft bei
jedem `session_start`.

**Beleg:** Kindprozess hält `<sid>.lock`, Datei 40 Tage alt → `cleanup_deleted: 1`,
`datei_noch_da: false`.

### R19-C3 (P3) — `_unlink_session_lock` gibt den flock vor dem unlink frei

`bughunt/core/persistence.py:747-776`. `flock(LOCK_NB)` entscheidet „niemand hält" — dann
`finally: os.close(fd)` (Lock frei) und **erst danach** `lock.unlink()`. Wer die Datei zwischen
`open` und `flock` geöffnet hat, landet nach dem unlink auf einem namenlosen Inode; der nächste
Schreiber legt eine neue Datei an — zwei Prozesse halten „exklusiv" verschiedene Inodes.
`delete_session` beschreibt diesen Fehler im Docstring und lässt `.lock` deshalb liegen;
`_unlink_session_lock` begeht ihn.

**Fix:** `_session_lock` prüft nach dem `flock`, ob der Pfad noch auf denselben Inode zeigt
(`_lock_belongs_to_path`) und versucht es sonst neu; `cleanup` löscht jede Kandidatendatei
unter dem Session-Lock und die `.lock`-Datei innerhalb desselben Locks (`_remove_session_file`).
Ein Halter auf einem namenlosen Inode ist damit kein Halter mehr.

### R19-C1 (INFO) — `cleanup_old_sessions` bricht bei `stat`-Fehlern ab

`persistence.py:796,800,812`. `sorted(..., key=lambda f: f.stat().st_mtime)` und die
Schleifenköpfe staten ungeschützt. Ein baumelnder Symlink `dead.json` oder eine zwischen
`glob()` und `stat()` gelöschte Datei wirft `FileNotFoundError`; der Aufrufer loggt nur auf
debug, das Aufräumen läuft **nie** durch (auch nicht der Temp-Sweep). `list_sessions` fängt
denselben Fall ab.

### R19-D1 (P3) — `_call_tool_direct` schluckt den `timeout`

`analysis/tools/base.py:227`. Der Wrapper deklariert einen eigenen Parameter `timeout`, benutzt
ihn im Body nie und reicht ihn nicht an `registry.dispatch` weiter. `analysis_deadcode` meint
damit, `code_unused_finder` ein Limit zu setzen (das Tool kennt `timeout` und warnt
„Scan timed out after Ns") — das Tool bekommt immer 60 s.
**Beleg:** Dispatch-Args `{'path','kinds','max_files','format'}` bei `timeout=7`.

### R19-D2 (P3) — `_run_shared_pattern_scans` ohne Zeitbudget

`analysis/tools/base.py:267-321`. Die Funktion hat keinen `timeout`-Parameter;
`arch_deadcode` und `perf_sec` rechnen eines aus und rufen sie ohne. `grep_batch` läuft mit
Default 60 s und Budgetfaktor 4 (bis 240 s), obwohl der Aufrufer z. B. `timeout=5` gesetzt hat.
Der Watchdog von `_call_tool` greift nicht, weil inline aufgerufen wird.
**Beleg:** `grep_batch`-kwargs `{'status': {}}`.

### R19-D3 (INFO) — `max_sources` ist kein Deckel

`research/orchestrator.py:337,368`. Der Parameter ist ein Lesefaktor je Runde
(`hits[:max_sources*2]`, `extra_hits[:max_sources]`); `outcome.sources` wird am Ende nicht
gekappt. `max_sources=1` liefert 3 Quellen in 2 Runden; Default 50 erlaubt bis 150.

### R19-D4 (INFO) — `max_files` bleibt bei erschöpfter Zähl-Deadline ungeprüft

`bughunt/tools/scan.py:206,593`. `_tree_too_large` liefert bei Deadline-Ablauf
`(False, counted)`; der Aufrufer nutzt `counted` nur im Fehlerzweig — der Scan läuft weiter,
ohne dass `max_files` je geprüft wurde, und der Hinweis „unentschieden" verschwindet.
**Beleg:** 300 Dateien, `deadline=0.0` → `(False, 0)`.

## Vorgehen und Proben

* **Lane A** (eigene): Diff-Review `v0.6.56..HEAD`, Nachprüfung der R18-Fixes
  (Modus 0664/0640, zweites `close`, Antwort-Deckel, Close-Warnung — alle halten) und
  Kanten-Proben zu `_finding_count`, fd-Handling, Log-Echo.
* **Lane B** (Subagent, 211 API-Calls): Aufruf-Fläche im Frischprozess; 5 Befunde,
  12 Kandidaten widerlegt (Envelope, Dispatcher-Typen, Zahlen-Grenzen, Pfad-Traversal,
  Symlink, Nicht-UTF8, tiefe Bäume, `response_format`).
* **Lane C** (Subagent): Store, Modus, Sweep, Locks, parallele Writer; 4 Befunde inkl.
  Thread-Stress zum Doppel-Close, 6 widerlegt.
* **Lane D** (Subagent): Analyse-/Research-Domain und Zeitbudget-Propagation; 4 Befunde,
  6 Flächen ohne Befund. Den Hinweis auf `grep_batch:749` hat der Auftraggeber geliefert —
  Lane D hat ihn bestätigt und verschärft (PCRE vor der Deadline).
* **Eigene Gegenproben:** alle 17 Befunde vor dem Eintragen reproduziert
  (`probe_t1.py`, `probe_t2.py`), Subagenten-Berichte nicht ungeprüft übernommen.

## Stale-Gateway-Nebenbefund

Der Scan über das Live-Tool legte 57 P0 für Treffer aus `tests/` an — ohne `severity_reason`.
Im Frischprozess auf demselben Stand greift der Fixture-Deckel (66× P3, `fixture_findings_count
65`). Der laufende Gateway hält ältere `scout`-Module im Cache als der Deploy-Stand hergibt
(0.6.57 seit 19:35, `bughunt/tools/scan.py` 16:02). Live-Tool-Antworten sind kein Beweis für
den Repo-Stand; nach dem Release ist ein Reload nötig.

Derselbe Effekt traf den Kandidaten **B6** („Schema erlaubt `severity=P4`, Handler lehnt ab"):
im Frischprozess liefert `bug_hunt_finding(severity='P4')` `ok` mit `INFO` (R9-39), im
Live-Tool kam `Ungültige severity: P4`. Kein Befund, kein Fix.

## Lehren

1. **Ein Fix, der den Besitzwechsel eines Deskriptors ignoriert, ist ein neuer Bug.** Der
   Sentinel `fd = -1` steht in den Vorbildern seit R14-22 — R18-C2 hat ihn weggelassen. Nach
   jeder fd-Änderung gehört ein Test auf „genau ein close je Temp-fd" dazu, nicht nur der
   Fehlerpfad.
2. **Zeitbudgets sterben an jeder Abzweigung.** R18-B1 hat einen Verlustpfad geschlossen, der
   nächste lag eine Funktion tiefer (`grep_batch` → `regex_batch`) und ein dritter vor der
   Deadline-Berechnung. Wer `timeout` durchreicht, muss alle Aufrufstellen zählen.
3. **Reihenfolge ist Teil des Vertrags.** Validierung, die nach einem 150-s-Vollwalk läuft, ist
   keine Validierung. `_resolve_scan_patterns` gehört hinter die Argumentprüfung.
4. **Locks, die Dateien löschen, entkoppeln Inode und Namen.** `delete_session` wusste das
   (Docstring), `cleanup` und `_unlink_session_lock` nicht.
5. **Live-Antworten können alten Code zeigen.** Vor jedem Befund gegen den Repo-Stand im
   Frischprozess nachmessen; sonst wandert ein Cache-Artefakt als P0 in den Report.

## Fixstand 0.6.58

| ID | Änderung |
|---|---|
| A1 | `grep_batch`: Deadline vor dem PCRE-Block, `regex_batch` bekommt die Restzeit |
| A2 | `_atomic_write_json`: Sentinel `fd = -1` nach `fdopen`, `finally` schließt nur noch eigene fds |
| A3 | `_finding_count`: Rückfall-Zählung nutzt denselben Beifang-Filter (`_is_spurious_key`) |
| A4 | `_brief()` kürzt Eingaben in Fehlertexten auf 64 Zeichen |
| B1 | `scan`: `timeout`/`max_files`/`_tree_too_large` vor der Pattern-Auflösung; Auto-Erkennung nur ohne explizite Auswahl |
| B2 | `export`: Pfadprüfung vor dem Rendern, `content` nur ohne `output` (sonst `content_bytes`) |
| B3 | `_dedupe_incoming`: Bucket-Index `(file, line, pattern_id)` — 1.000 Annahmen 76,6 s → 23 s |
| B4 | `_read_payload_with_reason`: OSError getrennt von Parse-/Encoding-Fehlern |
| B5 | Handler prüft `scope`/`focus_areas`/`line`; Writer mit `allow_nan=False` |
| C1 | `_stat_mtime`/`_sessions_by_mtime`: unlesbare Einträge werden übersprungen |
| C2 | `cleanup` löscht jede Datei unter dem Session-Lock (`_remove_session_file`) |
| C3 | `_session_lock` prüft den Inode nach dem `flock`; Lock-`unlink` im gehaltenen Lock |
| D1 | `_call_tool_direct`: Wrapper-Parameter heißt `watchdog_timeout`, `timeout` erreicht das Tool |
| D2 | `_run_shared_pattern_scans(timeout=…)`; `arch_deadcode`/`perf_sec` reichen ihr Budget durch |
| D3 | `run_research` kappt `sources` auf `max_sources`, `sources_truncated` im Outcome |
| D4 | `_tree_too_large(detail=…)` meldet `inconclusive`; `scan` setzt `max_files_checked: false` und `incomplete` |

Messwerte nach dem Fix: volle Suite **3899 passed / 8 skipped** (34 neue Regressionen),
`finding`-Annahme bei 1.000 Bestand **23 s** statt 76,6 s (Rest ist der Datei-Rewrite je
Annahme: Parse + Merge + Dump + fsync, O(n) pro Save — kein kubischer Term mehr).

## Nachtrag — beim Release-Gate gefunden (R19-E1/E2, INFO)

Der Pre-Commit-Hook meldete bei korrektem Stand „Version Drift": `CHANGELOG.md: None`,
`plugin.yaml: 2`. Ursache: `re.search` ohne `MULTILINE` (`^## …` matchte nie) und ein
`version:`-Muster ohne Anführungszeichen, das stattdessen `manifest_version: 2` traf.
Beide Muster sind geankert, quote-tolerant und mit `MULTILINE`; der Check meldet jetzt
„Version 0.6.58 konsistent".

## Nachtrag 2 — R19-A5 (`session_id`-Echo in den Scan-Tools, INFO, 0.6.59)

Nachgemessen statt geschätzt: **R19-A4 war vollständig** — `_load_session` kürzt beide
Fehlertexte, eine 100k-ID ergibt 1.061 B Antwort und 344 Zeichen Fehlertext, ohne Roh-ID.
Der vermutete Rest lag eine Ebene daneben, in `bughunt/tools/scan.py`:
`bug_hunt_scan`/`verify`/`fix` setzten die rohe ID in Fehlertexte, in das
`session_id`-Echo und in die `instruction` — **4.101 B** Antwort für dieselbe 100k-ID.

Fix: `short_arg` einmal in `bughunt/tools/base.py` (Alias `session._short`), sieben
Aufrufstellen in `scan.py`, Echo-Felder kürzen ab 200 Zeichen. Ergebnis `scan`: **247 B**.
Neun parametrisierte Regressionen über alle Handler (Datei hat jetzt 43 Tests).
