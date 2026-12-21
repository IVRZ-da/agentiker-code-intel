# Bug-Hunt Runde 17 — Scout 0.6.55 (Fixes gegen die eigenen Fixwellen)

**Datum:** 2026-12-09 · **Session:** `d8c3f917-f82` · **Scope:** quick, diff-first
**Gegenstand:** die Fixwellen 0.6.51–0.6.55 (R16-01…R16-34) selbst
**Diff:** `v0.6.50..HEAD` — 36 Dateien, +1916 / −231

## Ergebnis

| Severity | Anzahl |
|---|---|
| P0 / P1 | 0 |
| P2 | 1 |
| P3 | 1 |
| INFO | 1 + 1 widerlegt |
| **gesamt** | **4** |

Baseline: 3846 Tests grün, 8 skipped, Pre-Commit-Hooks grün.

## Befunde

### R17-01 (P2) — `_finding_count` zählt Beifang als Funde

`analysis/tools/report.py:26`. Der R16-19-Fix summierte **jede** Liste:

```
{items: [1,2], recommendations: [a,b,c]}      -> 5   (erwartet 2)
{items: [1], hotspots: [1,2], sources: [1,2,3]} -> 6   (erwartet 3)
{recommendations: [a,b]}                        -> 1   (erwartet 0)
```

Ursache: R16-19 wollte `items` + Kategorie-Listen addieren, hat aber den
Unterschied zwischen Fund-Listen und Beifang (`recommendations`, `sources`,
`warnings`, `tags` …) nicht modelliert. Der Fehler wandert in jeden Report mit
Empfehlungen — dort stand die Fundzahl zu hoch, und `analysis_trend` zeigt das
mit an.

**Fix (0.6.56):** `_NON_FINDING_KEYS` (recommendations, sources, next_steps,
warnings, errors, notes, tags, instructions, hints) werden nicht mehr gezählt;
bestehen die Werte ausschließlich aus Listen, ist das Ergebnis 0 statt
Schlüsselzahl. Acht Testfälle in `tests/test_bughunt/test_r17_regressions.py`.

### R17-02 (P3) — bughunt-Writer räumt verwaiste Temp-Dateien nicht auf

`bughunt/core/patterns.py:108`. `_create_temp_file` legt
`.name.pid.hex.tmp` an; bricht der Prozess zwischen `open` und `os.replace` ab,
bleibt die Datei liegen. Der Shared-Writer hat dafür `_sweep_orphan_tmps`
(R14-21), der bughunt-Store nicht. Probe: eine künstlich gealterte Datei blieb
nach dem nächsten Write stehen.

**Fix (0.6.56):** identische Aufräumfunktion mit `_TMP_MAX_AGE = 3600` (gleiche
Frist, damit kein laufender Schreiber seine eigene Datei verliert).

### R17-03 (INFO, wont_fix) — „0 automatische Findings" bei reinen Dubletten

`bughunt/bughunt_scanrunner.py:568`. `created_count = 0` mit vorhandenen
Kandidaten ergibt „0 automatische Findings (1 Kandidaten)". Das ist inhaltlich
richtig (nichts Neues gespeichert), liest sich aber wie ein Ausfall. Die
Kandidatenzahl steht daneben; Umformulierung nur bei Bedarf.

### R17-04 (INFO, widerlegt) — Kommentar-Stripping

Fünf Samples gegen `_strip_code_comment` (R16-13):

| Eingabe | Ergebnis |
|---|---|
| `n = 5 // 2` (py) | bleibt Code ✔ |
| `x = 1  # subprocess.run(cmd, shell=True)` | Kommentar entfernt ✔ |
| `const u = 'http://x'; // shell=True` (js) | Kommentar entfernt ✔ |
| `let h = '#fff'; subprocess.run(x, shell=True)` | bleibt Code ✔ |
| `value = a / b # div` (py) | Kommentar entfernt ✔ |

Der R16-13-Fix hält.

## Was die Runde über den Prozess sagt

Der P2 ist ein **Fix-Regress**: R16-19 hat den alten Fehler (Schlüssel zählen)
beseitigt und dabei einen neuen (jede Liste zählen) eingebaut. Genau dafür lohnt
die Runde direkt nach einer Fixwelle — die Vakuum-Probe allein hätte ihn nicht
gefunden, weil der neue Test die Semantik des Fixes prüfte, nicht die Semantik
des Reports. Regel für den Skill: **jeder Zähler-Fix braucht einen Fall mit
Beifang-Listen** (recommendations/sources), nicht nur den Fall aus dem Befund.
