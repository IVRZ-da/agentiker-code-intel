# Bug-Hunt Runde 20 — scout 0.6.59

Datum: 2026-12-10 · Repo `/home/jo/dev/plugins/scout` · Basis-Commit 4605627 (0.6.59)
Session `7caef438-c62` (geschlossen, `persisted: true`)

## Fix-Stand 0.6.60

Gefixt mit Regressionsdatei `tests/test_bughunt/test_r20_regressions.py`:
A1, A2, A4, A7, C6 (P2) sowie aus der P3-Liste R20-01, B1, B2, B3, B5 in **0.6.60**.

**0.6.61** schliesst die P3/INFO-Nachwelle: A3, B4, B6, B7, B8, C1, C2, C3, C5, C8.
Verworfen: C7 (0.6.60) und C4 (0.6.61, dokumentierte R19-A3-Semantik). Ohne eigenen
Regressionstest: A3 (Race nicht deterministisch), C3/C5 (nur mit Stubs messbar).

- **C7 verworfen:** "skipped" heisst "nicht angefordert", nicht "ausgefallen". Als
  Ausfall gezaehlt kippten ein Lauf mit fehlendem `error`-Parameter und der
  `shared_pattern_scan_failure`-Fall auf `status: error`; beide Tests pinnen das
  bewusst. Das Verhalten ist jetzt per Test festgehalten.

## Deploy-Stand

0.6.60 ist committet (10e2507), getaggt (v0.6.60), nach Forgejo gepusht und per
`plugin-deploy scout` live geschrieben (3 Tools erreichbar, 188 Dateien).

**In der laufenden Gateway-Session noch nicht wirksam:** `bug_hunt_stats` liefert
weiter `risk_error: "Unknown tool: analysis_risk"` und `bug_hunt_history` echot eine
156-Zeichen-`session_id` roh, obwohl der Core-Fehler sie kuerzt — die Submodule
(`bughunt.tools.session`, `history`) liegen im `sys.modules`-Cache des Prozesses.
Verifiziert am 2026-12-10 gegen den Live-Gateway. Ab dem naechsten
Gateway-Neustart greifen die Fixes; Frischprozess und Pre-Commit-Suite (3919 Tests)
belegen den Code, nicht das Live-Verhalten.

## Vorgehen

1. **Baseline**: 3908 passed, 8 skipped (`--no-cov`, `env -u PYTHONPATH`, hermes-agent venv).
2. **Diff-first**: `v0.6.57..HEAD` — persistence.py +306, scan.py +101, session.py +106,
   grep_batch.py +33, base.py +22, report.py +17. Jede geänderte Stelle als
   Regressionskandidat, nicht der ganze Baum.
3. **Scan** (preset `python-backend`): 6928 Kandidaten, 500 gespeichert (Cap).
   Alle 500 triagiert → **kein Produktivcode-Treffer**: 377 Fixtures unter `tests/`,
   101 `print` in `scripts/`, 11 C022 aus `.githooks`/`patterns_data.json`/`skills/`,
   5 Detektor-Selbstreferenzen, 2 `assert`, 2 `md5` (`usedforsecurity=False`),
   2 typisierte `except`-Blöcke.
4. **Drei parallele Lanes** im Frischprozess, isolierter `SCOUT_DATA_DIR`/`HERMES_HOME`:
   A Store/Locks/Dedupe, B Aufruf-Fläche/Schema-Vertrag, C Zeitbudget/Kennzahlen.
5. **Jeder P2 selbst nachgefahren** (`proben.md`), Repo unangetastet.

## Befunde (23 offen: 5×P2, 14×P3, 4×INFO)

| ID | Sev | Ort | Befund |
|---|---|---|---|
| A1 | P2 | persistence.py:884 | cleanup blockiert `session_start` 10 s pro gehaltenem Lock (1→10,03 s, 3→30,09 s; `bug_hunt_start` 10,04 s) |
| A2 | P2 | persistence.py:352 | Dedupe-Bucket hasht `file`/`line`; nicht-skalar → `TypeError`, Datei laut `session_load_error` gesund |
| A4 | P2 | persistence.py:238 | NaN in einer Session-Datei lädt fehlerfrei, jeder Save scheitert (`ValueError`, kein Feldname) |
| A7 | P2 | persistence.py:926 | Cleanup wählt vor dem Lock und löscht die parallel frisch geschriebene Session |
| C6 | P2 | perf_sec.py:282 | Sicherheits-Timeout → Sektion `ok`, `status=ok`, `degraded=false` |
| A3 | P3 | persistence.py:117 | Retry-Zweig überspringt Deadline und Sleep (Deadline dort unerreichbar) |
| B1 | P3 | session.py:315 | `bug_hunt_list` wirft `AttributeError` bei `severity=5`/`file=5` (Legacy-Pfad) |
| B2 | P3 | history.py:28 | `history`/`pattern` echoen 100k-`session_id` (4101 B statt <2600) |
| B3 | P3 | session.py:212 | `line` unnormalisiert → `"3"` und `3` sind zwei Findings |
| B4 | P3 | scan.py:111 | `frameworks` strukturell wirkungslos (0/68 Patterns getaggt) |
| B5 | P3 | scan.py:600 | Tippfehler in `patterns` kostet den vollen Zählwalk (4,13 s) |
| C1 | P3 | base.py:168 | `_call_tool` (Thread-Variante) schluckt `timeout` (latent) |
| C2 | P3 | base.py:332 | `timeout=0` hat drei Semantiken im selben Lauf |
| C3 | P3 | grep_batch.py:765 | PCRE bekommt volles Restbudget, h ungert grep-Patterns aus, „timeout"-Etikett |
| C4 | P3 | report.py:73 | `_finding_count` zählt Skalare als Fund (`{"status":"ok"}` → 2) |
| C5 | P3 | orchestrator.py:340 | `run_research` nutzt Roh-`max_sources`, negative Werte kappen nicht |
| C7 | P3 | base.py:480 | `_FAILED_STATUS` kennt `skipped` nicht; `requested` zählt nur vorhandene Sektionen |
| R20-01 | P3 | session.py:667 | `stats` ruft `analysis_risk` (existiert nicht); `risk_error` in jeder Antwort |
| R20-02 | P3 | skills/SKILL.md | Repo-SKILL.md war ärmer als Live → Deploy hätte drei R19-Lehren gelöscht (in dieser Runde behoben) |
| B6 | INFO | scan.py:600 | Fehlerpriorität Pfad-vor-Pattern nicht gepinnt |
| B7 | INFO | session.py:577 | `output=5` schreibt Datei `5` |
| B8 | INFO | scan.py:685 | `max_files_checked` existiert nur als `False` |
| C8 | INFO | base.py:374 | `patterns_scanned` zählt ungescannte Patterns mit |

## Widerlegt (mit Messwert)

- Dedupe-Äquivalenz: 2000 Fuzz-Listen, 0 Abweichungen zur Altlogik; `line 42/"42"`,
  `file None/""`, `column`-Wildcard, `pattern_id`, Titel-Fälle einzeln geprüft.
- NaN-Fehlerpfad: 100 Fehlschläge, fd 4→4, keine tmp-Reste, Ziel unverändert.
- Lock-Inode: Neuversuch erzwingt den frischen Inode (zweiter Halter erst nach 3,01 s).
- Modus-Erhalt: 0640/0604/0600 gehalten.
- `incomplete`-Doppelbelegung: unterscheidbar über `max_files_checked`/`files_counted`
  und `scan_status` (nie `True` gesetzt).
- `response_format`: zentraler Leser (list 8903→3890 B).
- Schema↔Handler: Kategorien in model/patterns/Schema identisch; `P4`→`INFO` ist
  dokumentiert (`SEVERITY_ALIASES`, Fehlertext nennt es).
- Export-Pfadgrenze und `content_bytes` exakt (11374 == 11374).
- fts5-Persistenz: `memory_available()` True, `_plugin_roots()` greift, Close meldet
  `persisted: true` — der frühere Ausfall ist behoben.
- R19-D1 an beiden echten Call-Sites gefixt (`timeout=42` kommt an).

## Lehren (in `skills/SKILL.md` übernommen)

Cleanup-Lock bremst `session_start`; Kandidatur nach dem Lock neu prüfen.
Bucket-Schlüssel müssen hashbar sein. `allow_nan=False` deckt nur die Schreibrichtung.
Ops-Listen für Gegenproben aus dem Schema generieren (history/pattern fehlten in A5).
Alias-Tabelle deckt nur `code_intel` — `analysis_*`-Aufrufe laufen ins Leere.

## Offen / nicht geprüft

- Echte Netz-/Firecrawl-Pfade (nur gemockter Fetcher).
- ReDoS-Lauf gegen `regex_batch` (nur aus dem Code belegt).
- Live-Gateway-Modulcache (Deploy 10:02, Gateway-Start 10:56 → Messungen galten dem
  aktuellen Stand).
