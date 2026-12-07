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

## Fixwelle 0.6.97 — abgearbeitet

| Befund | Umsetzung | Beleg |
|---|---|---|
| R36-01 (P2) | `_find_unused_imports_scan` liefert `(treffer, limit_reached, files_scanned)`; Report fuehrt `files_scanned`, `status: partial` bei Deckel, Warnung nennt die Zahl | `tests/test_r36_unused_cap.py` (6) |
| R36-02 (P3) | `_scan_subtypes_in_project(..., stats=)` + `subtype_cap_warning(stats)`; der Handler haengt sie an die Warnungen | `tests/test_r36_scan_caps.py` (6) |
| R36-03 (INFO) | `_snapshot_files`: fehlende Datei = kein Kandidat, unlesbare = `None`; `_files_changed_since` meldet Lesefehler und Loeschung als Aenderung | `tests/test_r36_skip_counts.py` (5) |
| R36-05 (INFO) | `files_skipped` + `skipped{unreadable,too_large,parse_error}`, auch im AST-Fallback-Zweig | `tests/test_r36_skip_counts.py` (2) |
| R36-04 (P3) | `tests/conftest.py` sucht den Root ueber `plugin.yaml`; vier R35-Dateien nutzen `from conftest import PLUGIN_ROOT` | `tests/test_r36_testroot.py` (6) |

**Vakuum jetzt gefuehrt:** Worktree `v0.6.94` + neue conftest + R35-Tests →
**37 failed, 20 passed, 6 errors**. Die 37 roten sind echte Assertion-Fehler gegen den
alten Stand; die 6 `ERROR` importieren Symbole, die es vorher nicht gab. Bedingung: der
Worktree muss `code_intel` heissen, sonst findet der Import das Package nicht.

**Live-Anker 0.6.97** (frischer Prozess, `PYTHONPATH=/home/jo/.hermes/plugins`):

```
R36-01  status=partial  files_scanned=2  limit_reached=True
R36-02  Cap-Meldung vorhanden
R36-03  geloeschte Datei wird als Aenderung gemeldet
R36-05  files_skipped=1  skipped={'too_large': 1}
```

Release: Commit `538659e`, Tag `v0.6.97`, live deployed, Forgejo + GitHub gepusht,
Release veroeffentlicht. Suite 4760 passed / 41 skipped.

## Aufraeumwelle 0.6.98 — alle Testdateien ortsunabhaengig

R36-04 hat nur die vier R35-Dateien umgestellt; 49 weitere rieten ihren Wurzelpfad
weiter ueber `parents[2]`. Diese Welle zieht den Rest nach — **keine produktive Zeile
geaendert**, nur der Weg, auf dem die Tests ihr Plugin finden.

| Punkt | Umsetzung |
|---|---|
| 48x `sys.path.insert(0, str(...parents[2]))` | `from conftest import PLUGIN_ROOT  # noqa: F401` |
| `test_r33_w1_guards.py` | `PLUGIN_PARENT = str(PLUGINS_DIR)` — bewusst `str`, weil der Subprozess-Runner den Wert per `repr()` in eine `-c`-Zeile formatiert und `PosixPath('/…')` dort `NameError` ist |
| 49 Folgelaeden | unbenutzte `sys`/`pathlib`-Importe per Ruff F401 entfernt |

**Ortsprobe (der eigentliche Beleg dieser Welle):** derselbe Commit in einem
`git worktree` unter `/tmp/ortsprobe/code_intel`:

```
4760 passed, 41 skipped in 131,76 s
```

Identisch zur Werkstatt. Vor der Welle endete derselbe Lauf im Worktree als
`63 errors, 0 passed` — der Fehler war nicht der Code, sondern der geratene Pfad.

Release: Commit `795729f` (54 Dateien, +104/−107), Tag `v0.6.98`, live deployed,
Forgejo + GitHub gepusht, Release veroeffentlicht; Suite 4760 passed / 41 skipped,
Release-Suite im Hook 4748 passed / 43 skipped.
