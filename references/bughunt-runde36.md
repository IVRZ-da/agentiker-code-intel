# Bughunt Runde 36 — code_intel 0.6.96

Hunt-Session `a6cddfc1-2a1` · Werkstatt `a709c87` · LIVE `0.6.96`
Vorgaenger: `bughunt-runde35.md` (41 Befunde, zwei Fixwellen), Belege: `hunt-r36-diff.md`.

## Ausgangslage

Runde 36 folgt auf zwei Fixwellen — der erste Teil ist deshalb Verifikation:
Diff-first (haelt jeder Fix?), Vakuum-Probe (waeren die Tests ohne Fix rot?),
Klassen-Suche (steckt dasselbe Muster noch woanders?), Screening aller 70 Ops.
Erst danach neue Proben.

- Baseline: `4735 passed, 41 skipped` (121 s), Arbeitsbaum clean.
- Screening: **70 Ops, 70 ok, 0 semantisch auffaellig** (bekannt: `code_duplicates`
  reisst das 60-s-Budget).
- Diff-Audit: **alle 23 geprueften Fixes halten**, vier Verdachte widerlegt
  (`hunt-r36-diff.md` §1).

## Befunde

| ID | Sev | Befund | Datei:Zeile |
|---|---|---|---|
| R36-01 | P2 | `unused_finder`: `max_files`-Deckel geht nur ins Log; `limit_reached` wird aus den Eintraegen abgeleitet und ist bei 0 Treffern `false`. Gemessen: 334 Python-Dateien im Repo, Deckel 40, Antwort „clean" | `tools/unused.py:313`, `:757` |
| R36-02 | P3 | Subtypes-Scan kappt bei 2.000 Dateien / 2 s und meldet das nicht im Payload | `tools/type_hierarchy.py` (`_SUBTYPE_SCAN_MAX_FILES`) |
| R36-03 | INFO | `batch`-Snapshot verschluckt `OSError`: eine im Lauf geloeschte Datei zaehlt nie als „changed" | `tools/batch.py:33-59` |
| R36-04 | P3 | Die neun R35-Testdateien sind nicht ortsunabhaengig (`sys.path.insert(parents[2])`) — im Worktree enden alle als `ERROR`, ein Vakuum-Beleg ist so nicht fuehrbar (63/63 errors, 0 Assertion-Fehler) | `tests/test_r35_*.py` |
| R36-05 | INFO | `workspace_symbols` ueberspringt unlesbare und zu grosse Dateien mit `continue`, ohne sie zu zaehlen; `files_scanned` beschreibt nur die erfolgreichen | `lsp/tools_handler.py:297-307` |

Kein P0, kein P1, kein Sicherheitsbefund. 84 stille `except`-Bloecke ohne Log wurden
geprueft: 81 sind legitime Fallbacks (Tempdatei-Aufraeumen, optionale Kernel-Faehigkeiten),
drei veraendern eine Antwort und stehen oben.

## Was diese Runde ueber die Methodik sagt

1. **Ein Fix ist erst fertig, wenn die Kappung im Payload steht.** R35-06 hat das fuer
   `search` gelernt, `unused_finder` zeigt dieselbe Klasse mit dem schlimmeren Ausgang
   (leeres Ergebnis wird als „clean" gelesen).
2. **`limit_reached` aus den Ergebnissen abzuleiten ist strukturell falsch**: bei null
   Ergebnissen gibt es nichts abzuleiten. Der Deckel muss aus dem Scanner kommen.
3. **Vakuum-Proben brauchen ortsunabhaengige Tests.** Sonst misst man Import-Fehler und
   haelt sie fuer Regressionen (R36-04).
4. **Verdachte einzeln widerlegen statt sie zu Befunden zu machen.** Vier Kandidaten
   (line-Guard, `blame line=0`, `move`-Quelle, `hooks.py`) sahen nach P1 aus und hielten
   der Gegenprobe nicht stand.

## Naechster Schritt

Fixwelle 0.6.97 (Vorschlag, noch nicht freigegeben):

1. R36-01 + R36-02: Scanner geben `(ergebnisse, limit_reached, files_scanned)` zurueck;
   Report fuehrt `limit_reached`/`files_scanned`, `status: partial` bei Deckel.
2. R36-03 + R36-05: uebersprungene/geloeschte Dateien zaehlen und im Payload nennen.
3. R36-04: Test-Root nicht aus `parents[2]`, sondern ueber Markierung suchen
   (z. B. Verzeichnis mit `plugin.yaml`), danach Vakuum-Lauf wiederholen.
