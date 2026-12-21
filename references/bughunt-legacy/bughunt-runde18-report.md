# Bug-Hunt Runde 18 — Scout 0.6.56 (Tool-Fläche, Session-Writer, Fixwellen-Reste)

**Datum:** 2026-12-09 · **Session:** `27f8d555-222` · **Scope:** comprehensive
**Gegenstand:** 0.6.56 (R17-Fix) plus die Aufruf-Fläche und der Session-Store
**Baseline:** 3846 Tests grün, 8 skipped, Ruff clean, Versionen 0.6.56, 51 Tools
**Diff-Fokus:** `v0.6.55..HEAD` (9 Dateien) und `v0.6.50..HEAD` (38 Dateien)

## Ergebnis

| Severity | Anzahl |
|---|---|
| P0 / P1 | 0 |
| P2 | 1 (B1) |
| P3 | 10 (B2–B5, B7, C1–C4, A1–A3) |
| INFO | 4 (A4, B6, B8, B9) + D1 als P3 aus dem Scan |
| **gesamt** | **15** |

Alle in **0.6.57** gefixt, 19 Regressionen in
`tests/test_bughunt/test_r18_regressions.py`, volle Suite 3865 passed / 8 skipped,
Coverage-Gate und Schema-Budget grün.

## Was die Runde gefunden hat

### R18-B1 (P2) — `scan`: `timeout`/`max_files` wirken nicht für Regex-Patterns

`bughunt/bughunt_scanrunner.py:424`. `batch_grep_scans` reicht den Zeitrahmen
nur an `grep_batch` weiter; `regex_batch(regex_patterns, project_root,
status=…)` lief mit seinem Default von 60 s.

Repro: `scan(path='/', patterns=['security'], timeout=5, max_files=2)` lief
**2:33 min bei 99,7 % CPU**. Determinismus: mit gepatchtem `regex_batch` zeigte
die Aufzeichnung `grep_kwargs {'status': {}, 'timeout': 5}` gegen
`regex_kwargs {'status': {}}`.

**Fix:** derselbe `timeout` geht an beide Durchläufe.

### R18-B2 (P3) — Antwort-Envelope

`report`/`stats` setzten `status` auf `open`/`closed`, `close` auf `"closed"`,
`start` auf `"open"`, `finding` auf den Finding-Status. Jeder Aufrufer, der
`status == "ok"` prüft, brach — entgegen der eigenen Regel in
`skills/references/tool-vertrag-pruefen.md`.

**Fix:** `status` bleibt ok/error; der Zustand steht in `session_status`
(bei `finding` in `finding_status`), Markdown-Zweig inklusive. Zehn Tests, die
das alte Verhalten festschrieben, wurden mitgezogen.

### R18-B3 (P3) — zweites `close` verwarf die neue Summary

`bughunt/core/model.py:406`. `close(summary="A")` → `close(summary="B")` meldete
`persisted: true`, der Report zeigte weiter „A".

**Fix:** eine übergebene Zusammenfassung wird übernommen, `closed_at` bleibt.

### R18-B4 (P3) — close-Warnung widersprach dem Verhalten

Die Warnung sagte „Close blockiert keine weiteren Änderungen", während
`finding`/`scan` ablehnen und `triage`/`verify` weiterlaufen.

**Fix:** der Text nennt genau diese Aufteilung.

### R18-B5 (P3) — Fehler-Echo

`list(session_id='x'*100000)` lieferte **600.599 Zeichen** Antwort (error +
message je ~200k), `delete` 200 KB. `_err` schrieb den Text in beide Felder,
die Session-ID stand zusätzlich ungekürzt im Payload.

**Fix:** `_err` deckelt auf 2.000 Zeichen, `_short()` kürzt IDs in Fehlertexten
auf 64. Nachher: `list` 1.694, `delete` 826 Zeichen.

### R18-B7 (P3) — `pattern save` lehnt lauffähiges `scan_type=regex` ab

Die Validierung kannte nur `grep`, `code_search`, `code_diagnostics`,
`code_duplicates`, `code_unused_finder` — obwohl der Scanner Regex ausführt und
die Built-ins S020–S024 so gespeichert sind. Ein Anwender konnte kein eigenes
Regex-Pattern anlegen.

**Fix:** `regex` ist erlaubt, `scan_query` Pflicht und wird beim Speichern
kompiliert (`([` wird sofort als Fehler gemeldet statt erst im Lauf).

### R18-C1 (P3) — Session-Store ignorierte umask und Dateimodus

`bughunt/core/persistence.py:99` nutzte `tempfile.mkstemp` (hart 0600) und
übernahm weder umask noch bestehenden Modus: bei umask 0002 entstand 0600 statt
0664; eine bestehende 0640 wurde auf 0600 zurückgesetzt. Die Pattern-Stores
machen das seit R16-07/R16-12 richtig.

**Fix:** `_create_temp_file` mit `os.open(..., 0o666)` plus `fchmod`.

### R18-C2 (P3) — fd-Leak bei `os.fdopen`-Fehler

`persistence._atomic_write_json`: scheitert `fdopen` (EMFILE/ENOMEM), blieb der
mkstemp-fd offen (4 → 5). `shared/patterns.py` schließt ihn seit R14-22.

**Fix:** `finally: os.close(fd)`.

### R18-C3 (P3) — Session-Writer ohne Temp-Sweep (R17-02 nur halb gefixt)

R17-02 rüstete `bughunt/core/patterns.py` nach; der häufigste Write
(`save_session`) ließ `.sid.json.*.tmp` liegen, bis `cleanup_old_sessions` lief.

**Fix:** gleicher Sweep, gleiche Frist (1 h).

### R18-C4 (P3) — `_session_lock` ohne Deadline

Beide Pattern-Locks warten 10 s; der Session-Lock blockierte unbegrenzt und ist
nicht reentrant. Heute gibt es keinen verschachtelten Aufruf, der Fehler ist
latent.

**Fix:** `LOCK_NB` mit 10-s-Deadline, danach `TimeoutError`.

### R18-A1…A4 (P3/INFO) — `_finding_count`

Die R17-Fixwelle hinterließ vier Kanten:

| Eingabe | vorher | jetzt |
|---|---|---|
| `findings=None` | 1 | 0 |
| `{"hot_path_count": 2}` | 1 | 2 |
| `{"items": [], "recommendations_count": 4}` | 4 | 0 |
| `{"status": "ok"}` | 1 | 1 (dokumentierte Alt-Semantik) |

`analysis_report_tool` normalisiert `null` jetzt zu `{}`; `*_count`-Felder
wirken ohne Liste und respektieren die Beifang-Basen.

### R18-D1 (P3, aus dem Automatik-Scan) — md5 ohne `usedforsecurity=False`

`analysis/tools/ui_inspect.py:23` bildet den Baseline-Pfad mit `hashlib.md5(url)`.
Unter FIPS wirft das `ValueError`; `bughunt/core/patterns.py:237` macht es
richtig.

**Fix:** `usedforsecurity=False`.

### INFO — B6, B8, B9

* **B6** Handler-Ebene ist typ-lax (`auto_add_findings='false'` truthy,
  `finding_ids` als String zeichenweise). Der Dispatcher fängt es ab; Hooks
  nicht. Bleibt offen, ist im Handlertest dokumentiert.
* **B8** `pattern`-Docstring versprach flache Save-Felder, die der Dispatcher
  ablehnt — Docstring korrigiert.
* **B9** `stats` verschwieg einen Risk-Score-Ausfall, wenn `_call_tool` ein
  `error`-Dict statt einer Exception liefert — jetzt `risk_error`.

## Vorgehen und Proben

* **Lane A** (eigene): Fixwellen-Prüfung 0.6.51–0.6.56, 22 Proben gegen
  `_finding_count` und `analysis_report_tool`.
* **Lane B** (Subagent): 153 Frischprozess-Aufrufe über die 14 bughunt-Ops
  (Grenz-/Fehltypen, Envelope, Parameterwirkung); 9 Befunde, 11 widerlegt.
* **Lane C** (Subagent): 51 Proben zu Modus, fd, Sweep, Lock, Kollisionen,
  korrupten Stores und parallelen Writern (20 Threads, 30 Prozesse, 60 gemischt);
  4 Befunde, 8 widerlegt.
* **Eigene Gegenproben vor dem Fix:** B1 per monkeypatch, B2/B3/B5/B7 und
  C1–C3 reproduziert. Subagent-Berichte wurden nicht ungeprüft übernommen.

Widerlegt und damit nicht im Report: `response_format` tot (concise 1.178 vs.
detailed 52.258 Zeichen), `preset` unerreichbar (67 Patterns), Pfad-Traversal
beim Export/Delete, stille finding_id-Kollision (IDs sind uuid, `duplicate: true`),
verlorene Findings bei Parallel-Writes, korrupte Store-Dateien.

## Lehren

1. **Ein Parameter, der nur eine von zwei Umsetzungen erreicht, ist ein
   Zeitbomben-Befund.** `timeout` ging an grep und nicht an regex — im Alltag
   unsichtbar, bei `path='/'` zwei Minuten CPU.
2. **Fixwellen hinterlassen halbe Fixes.** R17-02 rüstete einen Store nach, der
   häufigere blieb ohne Sweep; R17-01 filterte Listen, nicht Counts. Nach jeder
   Welle gezielt die *Parallelstellen* prüfen, nicht nur die gemeldete.
3. **Tests können den Vertragsbruch zementieren.** Zehn Tests prüften
   `status == "closed"` auf Handler-Antworten und hielten damit den
   Envelope-Fehler fest. Ein Fix muss die Tests mitziehen — und der Test
   danach den neuen Vertrag prüfen.
4. **Fehlertexte sind eine Angriffsfläche.** `_err` schreibt zweimal; ohne
   Deckel kostet eine 100k-Eingabe 600 KB Kontext beim Aufrufer.
