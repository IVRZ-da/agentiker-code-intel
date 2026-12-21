# Bug-Hunt Runde 16 — Scout-Plugin (Basis 0.6.50)

**Datum:** 2026-12-09 · **Projekt:** `/home/jo/dev/plugins/scout` · **HEAD:** `d688902` (v0.6.50)
**Session:** `dcf459c3-183` · **Methode:** Diff-First auf die Fixwelle 0.6.48–0.6.50,
Live-Proben im Frischprozess, drei parallele Tiefenanalysen (Store/Patterns,
Scan/Hooks/Namespace, Analysis/Research), Gegenprobe jedes Befunds durch den Hauptagenten.

**Ergebnis: 34 Befunde — 0 P0, 0 P1, 5 P2, 20 P3, 9 INFO.** Keine Regression der
R15-Fixes; alle 36 Behauptungen der Runde 15 halten (sechs mit Vorbehalt, s. u.).

## Baseline

| Messung | Wert |
|---|---|
| Testsuite (`pytest -q --no-cov`) | 3779 passed, 8 skipped (78–84 s) |
| Schema-Budget (`scripts/tool_schema_audit.py`) | 17.623 Zeichen ≈ 4.406 Tokens (Gate 18.000) |
| Eigene Nachmessung der 3 Dispatcher | 17.682 Zeichen |
| Namespace-Abdeckung (`legacy_coverage`) | 0 offen (20/14/17 Ops) |
| Registry vs. live | deckungsgleich (`test_registry_drift`, 32 passed) |

**Vakuum-Probe:** Fixes 0.6.48–0.6.50 in einer Kopie auf `v0.6.47` zurückgedreht →
**11 von 11** neuen/geänderten Testdateien rot, darunter ein Hänger (90 s, kein Output) in
`test_bughunt/test_core_patterns_w3.py` ohne das Lock-Timeout. Die Tests binden die Fixes
also nachweislich.

## Befunde

### P2 (5)

| Nr | Titel | Ort | Beleg |
|---|---|---|---|
| R16-01 | S010-Treffer in Kommentarzeile bleibt P0; Gegenprobe läuft nur für S023/COMMAND/SHELL | bughunt/tools/scan.py:404 | `# subprocess.run(cmd, shell=True)` → P0; S023 derselben Zeile P3 |
| R16-02 | Doppelte `_final_severity`: Antwort verliert `severity_reason` und Fixture-Zusatz, jede Fundstelle wird zweimal geöffnet | bughunt/tools/scan.py:592 vs. :293 | auto_add=true → `P3/''`, Session „Fixture-Pfad: P0 -> P3"; 40 `open()` für 20 Kandidaten |
| R16-03 | `_strip_code_comment` schneidet `n // 2` als Kommentar → echter Command-Injection-P0 wird P3 | bughunt/bughunt_hooks.py:395 | e2e `subprocess.run([cmd], timeout=n // 2, shell=True)` → P3/gegenprobe |
| R16-04 | Review erfindet `diff_overview`-Nullen und `"{}"`-Summary, wenn eine Sektion ausfällt; `degraded` bleibt False | analysis/tools/review.py:60-83 | Mock: „0 Dateien \| +0 -0", `ok=True`, `degraded=False` |
| R16-05 | Degradationssignal nur in performance/review; inspect, architecture, deadcode, diff_analysis, security melden `ok`, wenn alle Sektionen ausfallen | analysis/tools | Matrix ohne code_intel: 5× `status=ok`, `degraded=null` |

### P3 (20)

| Nr | Titel | Ort |
|---|---|---|
| R16-06 | `allow_file` im Handler ausgewertet, im Schema nicht deklariert (8-Parameter-Limit) | bughunt/tools/scan.py:557 |
| R16-07 | `os.umask(0)`-Fenster ist prozessweit, ungelockt, ohne `try/finally` | shared/patterns.py:124 |
| R16-08 | „Severity nie runter" kippt bei unbekannten Werten (HIGH + INFO → INFO) | shared/patterns.py:311 |
| R16-09 | Dict-Form `{"patterns": [...]}` umgeht die Nicht-Dict-Prüfung → AttributeError | shared/patterns.py:69 |
| R16-10 | Jeder OSError gilt als Korruption, gültiger Store wird weggeschoben | bughunt/core/patterns.py:431 |
| R16-11 | bughunt-Store akzeptiert Nicht-Dict-Elemente (Parität zu R15-29 fehlt) | bughunt/core/patterns.py:435 |
| R16-12 | bughunt-Writer verliert den Dateimodus (0640 → 0600) | bughunt/core/patterns.py:77 |
| R16-13 | `_strip_code_comment` schneidet JS-RegExp-Literale und Backtick-Templates | bughunt/bughunt_hooks.py:382 |
| R16-14 | `_auto_deduce_patterns` verschluckt Programmierfehler, nennt nur den ersten Grund | bughunt/bughunt_hooks.py:790 |
| R16-15 | `rejected_verify`/`duplicate_title` haben keinen Konsumenten (stumm ohne `capped`) | bughunt/bughunt_hooks.py:530 |
| R16-16 | Scan-Summary zählt Kandidaten als Treffer und verschweigt `cap_dropped` | bughunt/bughunt_scanrunner.py:567 |
| R16-17 | Titeldublette verwirft neue Fundstelle in anderer Datei; im selben Lauf gar nicht dedupliziert | bughunt/bughunt_hooks.py:286 |
| R16-18 | `_section_failed({}) = False` → leere Sektion zählt als erledigt | analysis/tools/base.py:467 |
| R16-19 | `_finding_count`: leere Kategorien zählen, `items` verdrängt Kategorien (2 statt 0; 1 statt 5) | analysis/tools/report.py:19 |
| R16-20 | `analysis_security` persistiert vor der Degradierung → partial als saubere Zeile | analysis/tools/perf_sec.py:289 |
| R16-21 | Meldung „Pattern-Store nicht lesbar" auch bei reinem Scan-Timeout | analysis/tools/perf_sec.py:297 |
| R16-22 | Ein Teilausfall (1 von 3 Sektionen) bleibt `status=ok` | analysis/tools/perf_sec.py:129 |
| R16-23 | `vulnerabilities_found` zählt nur drei feste Schlüssel, übersieht `shared_patterns` | analysis/tools/perf_sec.py:277 |
| R16-24 | Report ohne `scope` schreibt leeren `path` in die Historie (R15-12 halb) | analysis/tools/base.py:604 |
| R16-25 | `summary`-Typ und `degraded`-Position je Analyse-Tool verschieden | analysis/tools/review.py:93 |

### INFO (9)

| Nr | Titel | Ort |
|---|---|---|
| R16-26 | Widersprüchliche Docstrings im Budget-Test (45 passt / 45 sprengt) | tests/test_namespaces_budget.py:5 |
| R16-27 | `scan_query=None` → AttributeError statt ValueError | bughunt/core/patterns.py:231 |
| R16-28 | Backup meldet „nicht gesichert", wenn der Store fehlt | bughunt/core/patterns.py:402 |
| R16-29 | Store-Statuskanal endet in 2 von 3 Aufrufern | analysis/tools/graph_patterns.py:463 |
| R16-30 | Duplikat-Vertrag von `save_pattern` steht nur im Kommentar | shared/patterns.py:251 |
| R16-31 | `fixture_findings_count` neben `auto_findings_count` ist als Fundzahl lesbar | bughunt/tools/scan.py:357 |
| R16-32 | `research_status`: fehlender Status → `status:null` mit `ok=True` | research/tools/search.py:421 |
| R16-33 | Zwei Research-Tests hängen am echten fts5-Store (grün nur mit `backend=off`) | tests/test_research/test_coverage_search.py:240 |
| R16-34 | `depth` 1–5 beworben, `architecture` kappt still auf 3 | analysis/tools/arch_deadcode.py:57 |

## Diff-Urteil zu Runde 15

Alle 36 Fixes halten. Mit Vorbehalt:

* **R15-05** (Severity einmal berechnen): Zahlen konsistent, aber der Grund geht verloren
  (R16-02).
* **R15-12** (leere summary/path in der Historie): für `analysis_report` ohne Scope bleibt
  `path` leer (R16-24).
* **R15-20** (`allow_file`-Hinweis): Text korrigiert, Parameter bleibt tot (R16-06).
* **R15-27** (umask): funktional richtig, Prozessfenster offen (R16-07).
* **R15-30** (Deduktion fängt mehr): fängt jetzt auch Programmierfehler (R16-14).
* **R15-34** (Budget 38): Gate hält (17.623 / 17.682 < 18.000).

## Korrekturen an den Analysen

* Lane B behauptete, `architecture` **weise** `depth` 4/5 **ab**. Gemessen: der Handler
  kappt still auf 3 und meldet `ok` → als INFO (R16-34) erfasst, nicht als P3.
* Lane B/H2: Session- und Antwort-Severity sind identisch; nur der Grund divergiert.
* Lane C/C-3: Kern ist die fehlende Degradationsposition, nicht der `summary`-Typ →
  R16-05 (P2) + R16-25 (P3).

## Fixwellen-Bilanz (2026-12-09)

| Welle | Version | Commit | Befunde |
|---|---|---|---|
| 1 | 0.6.51 | `0ca54d0` | R16-01/02/03/04/05/13/20/21/23 |
| 2 | 0.6.52 | `7dd735e` | R16-06/07/08/09/10/11/12 |
| 3 | 0.6.53 | `8e445b2` | R16-15/16/17/19/24 |
| 4 | 0.6.54 | `6108cb9` | R16-26/27/28/30/32/33/34 |

**29 Befunde gefixt, 4 als kein Defekt eingeordnet** (R16-18, 25, 29, 31),
**1 offen**: R16-14 (`_auto_deduce_patterns` verschluckt Programmierfehler und
nennt nur den ersten Grund) — Verhaltensänderung braucht eigene Entscheidung,
in die nächste Runde verschoben.

Jede Welle lief durch den Pre-Commit-Hook (14 Checks: Ruff, Manifest,
Schema-Budget unverändert 17.623 Zeichen, volle Suite, Coverage ≥ 69 %,
Memory-Migration). Endstand: **3.835 Tests grün, 8 skipped**.

### Korrekturen an den Befunden

* **R16-05:** betroffen sind vier Tools (architecture, diff_analysis, security;
  inspect erst auf Dateien — der Verzeichnis-Pfad liefert legitim „ok"). Das
  fünfte genannte Tool, deadcode, wirft ohne code_intel keine Exception, sondern
  liefert leere Dicts; dort greift `_degradation_from_errors` nur bei echten
  Fehlerschlüsseln.
* **R16-22** war mit `_degradation` in Welle 1 miterledigt.
* **R16-34:** die Lane-Behauptung „weist 4 und 5 ab" war falsch (stilles Kappen);
  jetzt steht `depth_requested` im Report.

## Widerlegt

Lock-Reentranz/Timeout, Migrations-Idempotenz (3 Läufe → 1 Eintrag), `.bak`-Kollision,
`PatternStoreCorrupt`-Abdeckung, `_is_fixture_file`-Verhaltensänderung, Namespace-Budget und
Mehrfachanhängen, R15-19-Identität (3/3, 25/25, 2/2), `degraded`-Rücksetzung bei
performance, zweiter `not_found`-Pfad, Registry-Drift, Hook-Overhead (p50 0,01 ms),
Finding-ID-Kollision (`add_finding_unique` vergibt neue UUID).

## Vorschlag Fixwellen

1. **Welle 1 — Fehlsignale (P2):** R16-04, R16-05 (Degradationsvertrag vereinheitlichen),
   R16-03 + R16-01 (Gegenprobe: S010 einbeziehen, `//` nur als Kommentar bei Sprachkontext
   oder wenn nach `//` kein Code mehr folgt), R16-02 (einmalige Severity-Berechnung).
2. **Welle 2 — Store-Parität (P3):** R16-07, R16-09, R16-10, R16-11, R16-12, R16-08.
3. **Welle 3 — Zähler/Verträge (P3):** R16-15, R16-16, R16-17, R16-18, R16-19, R16-20,
   R16-21, R16-22, R16-23, R16-24, R16-25, R16-06.
4. **Welle 4 — Doku/INFO:** R16-26 bis R16-34.
