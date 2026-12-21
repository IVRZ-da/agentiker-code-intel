# Bug-Hunt Runde 21 — scout 0.6.61

Datum: 2026-12-10 · Repo `/home/jo/dev/plugins/scout` · Basis-Commit 9237983 (v0.6.61)
Session `45e2e276-b5b` (offen, 521 Einträge: 500 Scan-Treffer + 21 Befunde)

## Vorgehen

1. **Baseline**: 3923 passed, 8 skipped (`--no-cov`, `env -u PYTHONPATH`, hermes-agent venv).
   +15 Tests gegenüber Runde 20 durch `test_r20_regressions.py`.
2. **Diff-first**: `v0.6.59..HEAD` (19 Dateien, +806/−99). Die 400 Zeilen Fix-Code waren
   die am wenigsten geprüfte Fläche — jeder Fix ist selbst ein Regressionskandidat.
   6 Kandidaten (K1-K6) isoliert, alle anschliessend aufgelöst.
3. **Scan** (preset `python-backend`): 6963 Kandidaten, 500 gespeichert (Cap).
   Alle 500 triagiert → **0 Produktivbefunde**. 11 Treffer lagen im Produktivcode und
   waren einzeln geprüft Fehlalarm (md5 `usedforsecurity=False`, Detektor-Selbstreferenzen,
   zwei bewusste `except …: pass`). Die 12 P0 ebenso (S023 auf `subprocess.run([...])`
   ohne `shell=True`, 11× der C022-Detektor auf seiner eigenen Definition).
4. **Drei parallele Lanes** im Frischprozess, isolierter `SCOUT_DATA_DIR`/`HERMES_HOME`:
   A Store/Locks/Persistenz, B Aufruf-Fläche/Schema-Vertrag, C Scan-Engine/Budgets/Netz.
5. **Jeder P1/P2 selbst nachgefahren** (`verifiziert.md`), Severity danach kalibriert:
   zwei P1 der Lanes auf P2/P3 herabgestuft, weil über die Tool-Fläche nicht erreichbar.

## Befunde (21 offen: 6×P2, 12×P3, 3×INFO)

| ID | Sev | Ort | Befund |
|---|---|---|---|
| B1 | P2 | session.py:735 | `stats` liefert nie einen Risk-Score: `_run_tool` injiziert `format=json`, der `risk`-Op bewirbt es nicht → dauerhaft `risk_error` |
| B3 | P2 | session.py:561 | `triage` echot `finding_ids` roh: 200 222 B Antwort für eine überlange ID |
| B4 | P2 | scan.py:689 | `frameworks_filter.applied` invertiert: leerer Filter → `applied=true`, Filter der 33 von 67 Patterns verwirft → `applied=false` |
| C1 | P2 | regex_scan.py:254 | `regex_batch` deckelt die Laufzeit nicht: 1,284 s bei Budget 1,0; n=30 → 96,2 s, `status` leer |
| C2 | P2 | fetcher.py:298 | `_post` liest ohne Größenlimit: 4 Seiten à 40 MB → 330,7 MB RSS (Baseline 43 MB) |
| C3 | P2 | fetcher.py:289 | Budget deckelt nur den Socket-Read: Tropf-Server läuft 34,34 s bei Budget 2,0 (17×), ohne Fehlerstatus |
| A1 | P3 | persistence.py:125 | `_session_lock`-Retry ohne fd-Sentinel schließt nach `os.open`-Fehler eine fremde Nummer (EMFILE) |
| A2 | P3 | persistence.py:998 | `cleanup_old_sessions` zählt Temp-Reste als gelöschte Sessions (3 Sessions + 2 tmp → 5) |
| A3 | P3 | persistence.py:366 | Findings ohne `file` teilen einen Dedupe-Bucket → 1 999 000 `is_same_finding`-Aufrufe, 1,97 s für 2000 |
| A4 | P3 | persistence.py:542 | `RecursionError` aus dem Ladepfad: `list`/`stats`/`report` werfen statt Envelope |
| A5 | P3 | persistence.py:522 | `_sanitize_nonfinite` deckelt bei 32 Ebenen: NaN überlebt unsichtbar, Save dauerhaft blockiert |
| B2 | P3 | session.py:205 | `category` case-insensitiv validiert, case-sensitiv gefiltert (Hooks/direkte Aufrufe) |
| B5 | P3 | history.py:69 | `history(path=…)` liefert nie eine Timeline; `analysis_timeline` existiert nicht, Fehlerkanal schweigt |
| B6 | P3 | session.py:181 | `severity='P4'` im Schema beworben, vom Handler nur im Direktaufruf abgewiesen |
| B7 | P3 | session.py:195 | `status` `all`/`closed` erlaubt, in `get_findings` nicht implementiert → stille 0 |
| B8 | P3 | tests/…/test_tools_base.py:121 | Test pinnt die alte `timeout`-Semantik von `_call_tool` und prüft nichts mehr |
| C4 | P3 | orchestrator.py:389 | "Seiten gelesen, aber keine Fundstelle" auch bei `pages_read 0` / `pages_failed 5` |
| C5 | P3 | orchestrator.py:386 | `max_sources`-Deckel nutzt den Rohparameter, das Lesen den Plan → >50 und <1 umgehen ihn |
| A6 | INFO | persistence.py:950 | Cleanup meldet "zwischenzeitlich geschrieben" auch wenn die Datei verschwunden ist |
| B9 | INFO | scan.py:691 | Kommentar behauptet "0 von 68 Patterns mit Framework-Tags" — real 33 von 67 |
| C6 | INFO | perf_sec.py:296 | `vulnerability_scan` kann nie `partial` melden; Error-Dicts zählen als Findings |

## Severity-Kalibrierung (Abweichung von den Lanes)

| ID | Lane | Neu | Grund |
|---|---|---|---|
| B1 | P1 | P2 | `stats` selbst funktioniert; nur das Zusatzfeld `risk_score` ist dauerhaft falsch |
| B2 | P1 | P3 | Über die Tool-Fläche weist das `category`-Enum `'Security'` vor dem Handler ab; erreichbar nur für Hooks |
| B5 | P2 | P3 | Nichts stürzt ab, der Fehlerkanal schweigt nur |
| B6 | P2 | P3 | `severity='P4'` über die Tool-Fläche liefert `count 0` ohne Fehler (Normalisierung vor dem Handler) |

## Widerlegt (mit Messwert)

- **R20-01 ist im Code gefixt.** Der Live-Fehler `Unknown tool: analysis_risk` ist
  Modulcache: der Frischprozess liefert für denselben Pfad `Unknown tool: analysis`
  (neuer Name). Beide Namen unterscheiden sich, also laufen zwei Codestände.
  **Der verbleibende echte Defekt ist B1** und wird erst nach dem nächsten
  Gateway-Neustart sichtbar.
- **K2 (`float(None)` in `grep_batch`):** kein `None`-Vertrag (`timeout: int = DEFAULT_TIMEOUT`),
  der Fehler läge früher in `grep_batch.py:750`; kein Aufrufer übergibt `None`.
- **K3 (`_call_tool`-Altauftrufe):** 0 positionale `_call_tool(x, N)`-Aufrufe im Baum.
- **K5 (Float-mtime-Vergleich):** beide Seiten kommen aus `Path.stat().st_mtime`,
  50 unberührte Altdaten → 0 Fehlalarme; ein verpasster Write verlangt einen Save im
  selben Float-Quantum (~238 ns) bei gemessen ≥4 ms Schreibabstand.
- **K6 (`max_files_checked`):** nur Producer und ein Test referenzieren den Schlüssel.
- **Dedupe-Äquivalenz:** 3000 Fuzz-Läufe `_bucket_value` gegen naive `is_same_finding`-Dedupe,
  0 Divergenzen; Abweichung nur bei Listen/Dicts, die für `file`/`line`/`pattern_id`
  nicht erreichbar sind.
- **Nebenläufigkeit:** 4 Prozesse × 50 Findings mit parallelem Cleanup → 200/200 in allen
  vier Konfigurationen, keine Verluste.
- **Lock-Timeouts:** `nan`/`inf`/negativ werden auf 0 geklemmt, kein Spin.
- **Netz-Pfade:** Redirect-Schleife (302 auf sich selbst) 0,03 s ohne Stillstand,
  HTTP 500 mit Retries 2,52 s, 6-s-Sleep-Server greift `timeout=1` korrekt.
- **Schema↔Handler:** `legacy_coverage(catalog, specs) == []` für alle drei Domains,
  14/20/17 eindeutige Kurznamen, jeder Enum-Wert erreichbar, `short_arg` deckt alle
  14 session_id-Fehlerpfade (einzige Lücke: B3).

## Empfohlene Fixwellen

**0.6.62 (P2, 6 Befunde):** C1 (ReDoS-Frist), C2+C3 (Body-Limit und Leseschleife mit
Deadline — ein gemeinsamer Umbau von `fetcher._post`), B4 (`applied` über die
Kandidatenmenge), B3 (`short_arg` an drei Stellen), B1 (`format` nicht injizieren oder
im `risk`-Schema bewerben).

**0.6.63 (P3, 12 Befunde):** A1–A5, B2, B5, B6, B7, B8, C4, C5.

**0.6.64 (INFO, 3 Befunde):** A6, B9, C6 — davon B9 zusammen mit B4 (gleiche Stelle).

## Offen / nicht geprüft

- Live-Gateway nach einem Neustart: ob B1 dann wirklich als `risk_error` erscheint
  (Vorhersage) und ob R20-01 damit endgültig verschwindet.
- Echte Firecrawl-Antworten (nur lokaler HTTP-Server, kein Netzaufruf nach außen).
- `hermes plugins reload`-Verhalten mit dem neuen Code (Deploy-Pfad unverändert).
