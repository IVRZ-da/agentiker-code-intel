# Bug-Hunt Runde 10 — Scout v0.6.36

**Basis:** `45c0a33` (Tag `v0.6.36` + Skill-Doku), Arbeitsbaum sauber.
**Vorgänger:** v0.6.33 (`cf4f5ae`) = Stand der Runde 9. Alles dazwischen sind die
vier Fix-Wellen 0.6.34–0.6.36 — zusammen 57 Dateien, +3684/−474.
**Hunt-Session:** `085b4c09-191`, Scope comprehensive, Fokus session-persistence,
scan-engines, analysis, research.
**Ergebnis:** **50 Befunde — 9 P2, 31 P3, 10 INFO, kein P0/P1.** 25 Hypothesen
verworfen. Zusätzlich 508 Scan-Treffer als Fixture-/CLI-Rauschen triagiert.

## Methodik (diesmal anders als Runde 9)

Runde 9 lief bestandsorientiert über den ganzen Baum. Runde 10 ist **Diff-First**:
die 14 Risikohypothesen (H1–H14) wurden aus dem Diff der Fix-Wellen abgeleitet —
jeder Fix ist ein Regressionskandidat an seinen Nachbarn. Drei parallele
Tiefenanalysen (bughunt-Kern, shared Engines, analysis/research/Dispatcher), jede
mit eigenem Reproducer, danach Gegenprüfung: **alle 17 Reproducer von mir erneut im
Frischprozess gefahren** (`verify/out/`), plus 67 eigene Grenzargument-Proben.

Wichtiger Messbefund: der laufende Gateway lieferte trotz Deploy **Code von vor
0.6.36** (kein `scan_notes` in der Scan-Antwort, Detektor meldete `fastapi` für das
eigene Repo). `plugin-deploy` tauscht Handler/Hooks, aber nachgeladene Submodule
bleiben im Cache. Live-Aufrufe sind in dieser Runde nur Rauchtest; alle Belege
stammen aus Frischprozessen. Konsequenz: die Live-Verifikation von R9-34 steht nach
dem nächsten Gateway-Neustart noch aus.

## Was die Runde über die Fix-Wellen sagt

Von 50 Befunden liegen **34 in Code, den 0.6.34–0.6.36 angefasst hat** — die Wellen
haben ihre Nachbarn nicht überall mitgenommen:

* **Welle 1 (Scan-Robustheit)** hat die Status-Rangfolge nur im Batch-Pfad eingebaut:
  Einzellauf (R10-09) und die Regex-Engine (R10-08) gehen daran vorbei, und
  `invalid_glob` überstimmt `missing_path` (R10-06). Dreimal dieselbe Klasse.
* **Welle 2 (Persistenz)** hat `delete_session` unter Lock gestellt, aber Cleanup
  (R10-15) und Schedule-Store (R10-05) blieben ungeschützt; der Cleanup löscht
  offene Sessions und stirbt an einem dangling Symlink (R10-16).
* **Welle 3 (Analyse-Verträge)** hat den Listen-Diff für `findings` gebaut, aber
  `summary` als String übersehen (R10-03, R10-34) — zwei Analyse-Tools sterben an
  einem echten Report. `_parallel_dispatch` meldet Key-Kollisionen als Totalausfall
  (R10-29) und verliert bei Timeout die Worker (R10-04).
* **Welle 4 (Session-Zustand)** hat den Banner auf die Platte gestellt, aber
  `status: null` bleibt dreideutig (R10-12), `closed_at` fehlt in der Antwort
  (R10-10), und der Pattern-Store validiert Metadaten, aber nicht das Suchkriterium
  (R10-40/41).

## P2 (9)

| ID | Befund | Datei:Zeile |
|---|---|---|
| R10-01 | Nicht-Objekt-Einträge in `custom_patterns.json` blockieren Speichern/Löschen dauerhaft | `bughunt/core/patterns.py:339,197` |
| R10-02 | Fehlgeschlagenes `.bak`-Replace verschluckt, danach überschreibt der Save die kaputte Datei | `bughunt/core/patterns.py:320` |
| R10-03 | `analysis_diff` stirbt an `summary` als String (4 Tools betroffen) | `analysis/tools/diff_trend_watch.py:176` |
| R10-04 | Timeout beendet den Future nicht → Executor-Starvation (4 Worker) | `analysis/tools/base.py:157` |
| R10-05 | Schedule-Store ohne Lock → Lost Update bei parallelem Unregister | `research/tools/crud.py:52` |
| R10-06 | `invalid_glob` überstimmt `missing_path` → Status behauptet Scan | `shared/grep_batch.py:163` |
| R10-07 | Fixture-Filter hält `data/`, `docs/`, `examples/` für Fixtures → false negatives | `shared/detectors/base.py:260` |
| R10-08 | Cross-Engine: `regex_scan` sagt `missing_path`, `grep_batch` `invalid_glob` | `shared/regex_scan.py:132` |
| R10-09 | Einzellauf umgeht `_set_status`, überschreibt `invalid_glob` mit `timeout` | `shared/grep_batch.py:785` |

## P3 (31)

**Session/Persistenz/Banner:** R10-10 `closed_at` fehlt in der Close-Antwort ·
R10-11 zweite Korruption überschreibt `.bak` · R10-12 `status: null` dreideutig ·
R10-13 Triage-Doppelzählung · R10-14 `KeyError: 'id'` bei Alt-Findings ·
R10-15 Cleanup löscht offene Sessions · R10-16 dangling Symlink bricht Cleanup ab ·
R10-17 `SessionUnreadableError` ungefangen · R10-18 50 Datei-Reads pro Prompt ·
R10-19 Sessions-Cache 60 s falsch · R10-20 `line`-Typ umgeht Dublettenprüfung ·
R10-21 Severity-Typ lässt Finding still verschwinden · R10-22 `validate_path("..")` ·
R10-23 Banner-Breakdown ohne INFO/P4.

**Scan-Engines:** R10-24 Ausschluss schlägt Include · R10-25 `!`-Globs verwerfen alles ·
R10-26 Verzeichnis-Symlink still · R10-27 `skipped_outside` über-reportet ·
R10-28 Teil-Skip unsichtbar.

**Analysis/Dispatcher/Research:** R10-29 Key-Kollision `key`/`key_error` ·
R10-30 Knoten-ID-Kollision · R10-31 Mermaid-Keywords · R10-32 Label-Escaping ·
R10-33 `_existing_mermaid` akzeptiert jeden Fence · R10-34 `graph type=summary` ·
R10-35 Dispatcher weist Listen ab · R10-36 Array-Items ungeprüft ·
R10-37 Phantom-Schedule nach Delete-Fehler · R10-38 `except PermissionError` ·
R10-39 literales `\n` im Baseline-Diff · R10-40 `pattern save` akzeptiert kaputten Regex.

## INFO (10)

R10-41 Pattern ohne Suchkriterium · R10-42 `pattern_id` still ersetzt ·
R10-43 `line: -7` · R10-44 kein Längenlimit für `project` · R10-45 irreführender
Close-Text · R10-46 `close()` bei `"CLOSED"` nicht idempotent · R10-47 P4 zählt
nirgends · R10-48 lose Knoten ohne Label · R10-49 `md5` ohne `usedforsecurity=False` ·
R10-50 Anreicherungen scheitern unsichtbar.

## Verworfen (25)

Je Schicht mit Begründung im Bericht: `flock`-Reentrancy (kein Pfad verschachtelt),
`_next_custom_id`-Kollision, Multi-Writer-Datenverlust, `extra`-Override,
`close()`-Idempotenz im Tool-Pfad, `_hook_cache` nach `start`, `_glob_match`-True-
Fallback (durch Vorvalidierung unerreichbar), `!`-Ausschluss-Annahme, Symlink-Wurzel,
kaputtes `package.json` erreicht `profile.errors` (funktioniert), `paths.py`
`except OSError` (bewusst), Thread-Sicherheit von `_parallel_dispatch` (12 parallele
Calls sauber), `dispatch_error` bei ungültigen Namen (kommt), Intent-Enum-Reldoad
(10/10/10), Union lässt `int` durch (wird korrekt abgewiesen), `usage.py`-`print`
(Docstring), md5-Sicherheitswert.

## Fix-Empfehlung (Vorschlag, nicht ausgeführt)

1. **0.6.37 — Status-Wahrheit in der Scan-Engine** (R10-06/08/09/24/25/26/27/28):
   Rangfolge zentralisieren, beide Pfade und beide Engines über dieselbe Funktion.
2. **0.6.38 — Persistenz & Cleanup** (R10-01/02/11/12/15/16/17/19/20/40/41/42):
   Store-Validierung (inkl. Regex-Kompilierung), Cleanup nur für geschlossene
   Sessions + `os.lstat`, Status-Normalisierung beim Laden.
3. **0.6.39 — Analyse-Verträge** (R10-03/04/29/30/31/32/33/34/35/36):
   `summary`-String tolerieren, Key-Kollision auflösen, Timeout-Future canceln,
   Knoten-IDs hashen statt falten.
4. **0.6.40 — Kleinbefunde** (R10-10/13/14/18/21/22/23/37/38/39/43–50).

## Belege

`/home/jo/.hermes/cache/scratch/r10/`:
`02-diff-inventur.md` (14 Hypothesen), `03-scan.md`, `04a-bughunt.md` (357 Z.),
`04b-shared.md` (250 Z.), `04c-domains.md` (406 Z.), `05-proben.md` (67 Proben),
`06-verifiziert.md` (50 Befunde, Gegenprüfung), `probe*.py`, `verify/` (17
Reproducer + `out/`).
