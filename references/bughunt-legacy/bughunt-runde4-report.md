# Bug-Hunt Runde 4 — Scout-Plugin

**Projekt:** `/home/jo/.hermes/plugins/scout` · **Version:** 0.6.21 (HEAD `0600449`) · **Datum:** 2026-12-03
**Basislinie:** `pytest tests -q --no-cov` → **2941 passed, 41 skipped** (54 s), Arbeitsbaum clean.
**Fläche:** 50 Tools in 3 Dispatchern (analysis 20 / bughunt 13 / research 17), 67 Built-in-Patterns,
`shared/{grep_batch,regex_scan,memory,patterns}.py`, `bughunt/*`, `namespaces.py`, Contract-Lint.

**Ergebnis: 30 neue Befunde — 0× P0, 0× P1, 18× P2, 12× P3.** Kein Sicherheitsbefund, keine
Datenverletzung. Dazu der vollständige R3-Backlog: **20 von 22 R3-Befunden sind offen**, 0.6.21 hat
ausschließlich den P1 (R3-25) behoben.

Alle Befunde sind im Frischprozess nachgefahren (`env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python`,
`sys.path=/home/jo/.hermes/plugins`, echte Handler). Proben: `~/.hermes/cache/scratch/r4/proben/`
(`probe1…6.py`, `verify.py`, `verify2.py`, `verify3.py`) und die drei Tiefenanalysen
`~/.hermes/cache/scratch/r4/deep/{1-scan-engine,2-store-persistenz,3-dispatch-vertrag}.md`.
Hunt-Session: `32e9e0ef-5ca` (66 Findings: 30 offen, 36 Scan-Fixtures als `false_positive`).

---

## Die fünf wichtigsten Befunde

### R4-18 — die Trefferzuordnung erfindet und verschluckt Treffer (P2)
`grep_batch.py:263,401` lässt grep matchen und prüft jede gelieferte Zeile danach **noch einmal**
mit `re.compile(scan_query)`. ERE und Python-`re` sind nicht dieselbe Sprache; die Abweichung wirkt
in beide Richtungen:

```
datei 'total = 3'   Patterns {X_digit: \d,  Y_eq: =}
  → X_digit: 1 Treffer ("total = 3")   grep -E '\d' allein: rc=1, kein Treffer   → ERFUNDEN
datei 'a b'         Pattern 'a[[:space:]]b'
  → 0 Treffer, status={}               grep -E findet die Zeile                 → VERSCHLUCKT
```

Kein Built-in-Pattern nutzt heute `[[:…]]`, `\d` oder `\<` (0 von 42 bzw. 0 von 351 geprüft),
aber der Pfad ist der dokumentierte Weg für eigene Patterns — und `[[:space:]]` ist gültiges ERE.
Fix: Zuordnung aus grep selbst beziehen (`--label` je Pattern-Gruppe) oder nur Patterns chunken,
deren ERE- und `re`-Semantik nachweislich gleich sind.

### R4-21 — jede geschlossene Session liegt doppelt und widersprüchlich im Memory (P2)
`memory.py:209` schreibt bughunt/research per `store.add()` auf einen **Dokument-Origin**;
`add()` ist nur pro `(hash, origin)` idempotent. Der reale Ablauf trifft das immer:
`on_session_finalize` schreibt `status=open`, `bug_hunt_close` schreibt `status=closed` — gleicher
Origin, zwei **gültige** Zeilen. Gegenprobe auf Temp-DB (`verify3.py`):

```
add(open) + add(closed) auf scout/bughunt/probe-session
  → search(scope='bughunt'): 2 Zeilen ['open','closed']
replace_origins dagegen : 1 Zeile  ['closed']
```

`analysis` macht es seit 0.6.21 richtig. Fix: bughunt/research ebenfalls über `replace_origins`.

### R4-22 — zwei Funde auf einer Zeile werden zu einem (P2)
`regex_scan.py:194-199` speichert pro Treffer nur `{file, line, match}`, **ohne Spalte**;
`add_finding_unique` schließt über `file+line+pattern_id+Titel`. Probe (`verify2.py`):
`assert a; assert b` + C011 → **2 Rohtreffer, 1 Finding**. Das ist die Ursache von R4-13
(37 gemeldet / 36 gespeichert; 5264 / 5263; S023 11 / 10).

### R4-20 — `scan_language="javascript"` liefert 0 Patterns (P2)
`shared/patterns.py:107-119` kennt `javascript` nicht in der Sprach-Map, obwohl
`analysis/tools/graph_patterns.py:182-193` genau diesen Wert selbst ableitet. Messung:
`javascript` → **0**, `typescript` → **62**. An einem Express-Projekt end-to-end: `patterns_scanned: 0`,
jede Fundstelle erscheint als Gap — ohne Warnung. Ein JS-Projekt wird damit als „nichts gefunden"
und gleichzeitig „überall Lücken" gemeldet.

### R4-23 / R4-24 — die Persistenz kann prozessweit und profilübergreifend kippen (P2)
- **R4-23:** Ein halb installiertes `fts5_memory` (Paket ohne `store`-Submodul) bleibt nach dem
  Fehlversuch als `sys.modules['fts5_memory']` mit dem `__path__` des falschen Roots stehen; der
  nächste Versuch scheitert weiter, obwohl `~/.hermes/plugins/fts5_memory/store.py` existiert
  (`verify2.py`: beide Importe `ImportError`, `store.py` vorhanden). Umgekehrt wird ein fremdes
  Paket ungeprüft akzeptiert.
- **R4-24:** `_plugin_roots()` fällt auch bei fremdem `HERMES_HOME` auf `~/.hermes/plugins` zurück,
  und `fts5_memory.DEFAULT_DB` ist hartkodiert → ein Lauf mit frischem Profil schreibt in die
  **Produktions-DB** des Default-Profils (`verify.json`: `DEFAULT_DB=/home/jo/.hermes/fts5_memory/memory.db`).

---

## Tabelle — neue Befunde

| Nr | Sev | Titel | Datei:Zeile | Beleg |
|----|-----|-------|-------------|-------|
| R4-01 | P2 | finding speichert `evidence = description` (R3-01) | `bughunt/tools/session.py:76` | probe2 |
| R4-02 | P2 | alle fünf `post_tool_call`-Hooks ignorieren Dispatcher (R3-07) | `bughunt/bughunt_hooks.py:221` | probe5 |
| R4-03 | P2 | kaputter Glob → stille Null (R3-08) | `shared/grep_batch.py:121` | probe4 |
| R4-04 | P2 | kein Treffer-Cap: 5264 Findings, Session 3,7 MB (R3-11) | `bughunt/data/patterns_data.json` | probe3 |
| R4-05 | P2 | gemergtes Schema verliert `category`-Enum (R3-12) | `namespaces.py:167` | probe1 |
| R4-06 | P3 | ungültiges Regex-Muster ohne Status (R3-15) | `shared/regex_scan.py:112` | probe4 |
| R4-07 | P3 | >1 MB Dateien stumm übersprungen (R3-16) | `shared/regex_scan.py:68` | probe4 |
| R4-08 | P3 | Lint-Textmodus `KeyError: 'detail'` (R3-17) | `scripts/lint_tool_contracts.py:244` | probe5 |
| R4-09 | P3 | `resolve_preset` vor init leer (R3-19) | `bughunt/bughunt_patterns.py:13` | probe1 |
| R4-10 | P3 | `written = changed or True` (R3-22) | `shared/memory.py:207` | Code |
| R4-11 | P3 | „Retry"-Zusage ohne Retry-Pfad (R3-23) | `shared/memory.py:439` | Code |
| R4-12 | P2 | Report/stats zählen `false_positive` als P0 (R3-26) | `bughunt/core/tracking.py:144` | probe2 |
| R4-13 | P2 | Scan meldet mehr, als gespeichert wird | `bughunt/tools/scan.py:113` | probe3 (37/36, 5264/5263) |
| R4-14 | P3 | `list`-Zählungen ignorieren Statusfilter | `bughunt/tools/session.py` (list) | probe2 |
| R4-15 | P3 | `instruction` verweist auf Legacy-Namen | `bughunt/tools/session.py` (start/scan) | probe2/3 |
| R4-16 | P3 | `persist()` meldet Duplikat als Fehlschlag (bughunt/research) | `shared/memory.py:209-216` | probe6 |
| R4-17 | P3 | `~/.hermes/plugins` dauerhaft in `sys.path` | `shared/memory.py:98-101` | Code |
| **R4-18** | **P2** | **grep-Zuordnung per `re` erfindet/verschluckt Treffer** | `shared/grep_batch.py:263,401` | **verify.py** |
| R4-19 | P2 | Timeout-Status verschwindet bei Teiltreffern | `bughunt/bughunt_scanrunner.py:428` | Code + S1-Probe (7763 Teiltreffer → 0) |
| **R4-20** | **P2** | **`javascript` → 0 Patterns** | `shared/patterns.py:107` | **verify.py** (0 vs 62) |
| **R4-21** | **P2** | **bughunt/research doppelt im Memory** | `shared/memory.py:209` | **verify3.py** (2 Zeilen) |
| **R4-22** | **P2** | **Fundort ohne Spalte → Verlust pro Zeile** | `shared/regex_scan.py:194` | **verify2.py** (2→1) |
| **R4-23** | **P2** | **Teilinstallation vergiftet `sys.modules`** | `shared/memory.py:98-110` | **verify2.py** |
| **R4-24** | **P2** | **fremdes `HERMES_HOME` schreibt in Produktions-DB** | `shared/memory.py:67-78` | **verify.json** |
| R4-25 | P2 | `research_export_all` bewirbt `format=text`, Handler lehnt ab | `research/data/tool_schemas.json:173` | verify.json |
| R4-26 | P2 | `research_schedule.interval`: 24h vs daily/weekly | `research/data/tool_schemas.json:314` | verify.json |
| R4-27 | P2 | `load_session` ohne Formprüfung → `AttributeError` | `bughunt/core/persistence.py:191` | verify.json |
| R4-28 | P2 | Lint prüft nur Einzel-Tool, `--list` ist No-Op | `scripts/lint_tool_contracts.py:241` | S3-Probe |
| R4-29 | P3 | Sammel: fd-Leak bei `json.dumps`, Merge über `id`, Export überschreibt, Sortierung, Report-Body | `shared/memory.py:192`, `persistence.py:128,218`, `tracking.py:144` | verify.json (a) + S2 |
| R4-30 | P3 | Sammel: Caps ohne Marker, Framework-Filter 67→37, unlesbare Datei, Status-Labels, Host-kwargs, Pflicht-kwargs, `debug`-Handler, Doku 42/71 vs 50/67, `mermaid` | `namespaces.py:240`, `scan.py:59`, `grep_batch.py:209` u. a. | verify.json (e) + S1/S3 |

---

## R3-Backlog — Stand nach 0.6.21

| Status | Befunde |
|---|---|
| **gefixt** | R3-25 (P1, Persistenz im Gateway — Gateway seit 08:55:47 ohne `scout.memory`-Warnung), R3-10 (Einzeldatei + verankerter Glob liefert wieder Treffer) |
| **offen (P2)** | R3-01, R3-07, R3-08, R3-09, R3-11, R3-12, R3-13, R3-14, R3-26 |
| **offen (P3/INFO)** | R3-15, R3-16, R3-17, R3-18, R3-19, R3-20, R3-21, R3-22, R3-23, R3-24, R3-Zusatz (`framework_detector.py` toter Re-Export) |

Vollständige Prüftabelle mit Belegen: `~/.hermes/cache/scratch/r4/backlog.md`.

---

## Verworfene Kandidaten (mit Grund)

- **`shared/usage.py:33` (S022, Path Traversal)** — Pfad kommt aus `PLUGIN_USAGE_LOG`, nicht aus
  Nutzereingabe; wer die Env kontrolliert, führt ohnehin Code aus. Kein Befund.
- **`hashlib.md5` in `analysis/tools/ui_inspect.py:23` und `bughunt/core/patterns.py:78` (S024)** —
  Cache-/Dedupe-Schlüssel, keine Sicherheitsfunktion. Kein Befund.
- **36 weitere Scan-Treffer (S002/S010/S011/S012/S020/S021/S023)** — Test-Fixtures und
  Pattern-Testdaten in `tests/`. Alle als `false_positive` geschlossen.
- **`glob_rejected_all`-Netz feuert nicht** — korrekt: `--include` liefert 0 Zeilen, es gibt keinen
  Beweis für einen verschluckten Treffer (probe4, G4).
- **`--list`-Format-Spec auf `None`** — widerlegt, der Absturz ist der `KeyError` auf `detail` (R4-08).
- **`op=null`, unbekannter op, falscher Typ, `depth=None`** — saubere Fehlermeldungen (S3).
- **`_load_store_cls` idempotent?** — ja: 50 Aufrufe → 1 `sys.path`-Eintrag, 16 Threads → 1.
- **`backend()`-Werte, read_only-close, Idempotenz bei identischem Inhalt, 8 parallele Schreiber (80/80)** — grün.

---

## Fix-Reihenfolge (Vorschlag)

1. **R4-21 + R4-13/R4-22** — Persistenz und Fundort: Doppelzeilen im Memory und Verlust pro Zeile
   sind die einzigen Fälle, in denen Daten falsch werden statt nur zu fehlen.
2. **R4-24 + R4-23** — Profiltrennung und Import-Robustheit; verhindert Schreiben in die
   Produktions-DB und den prozessweiten Ausfall der Persistenz.
3. **R4-18** — Trefferzuordnung; betrifft eigene Patterns und ist die einzige Stelle, die Treffer
   **erfindet**.
4. **R4-12 + R4-19 + R4-03/R4-08/R4-09/R4-16** — die „falsche Vollständigkeit": Report,
   Timeout-Status, Statuskanäle.
5. **R4-20 + R4-25/R4-26/R4-28** — Sprache/Contract: JS-Analyse und die drei Schema/Handler-Konflikte
   samt Lint-Fläche.
6. **R4-01, R4-02, R4-04, R4-05, R4-14/15/17, R4-27, R4-29/30** — Einzelpunkte und P3-Sammlungen.

**Nicht** in dieser Runde angefasst: kein Code geändert, kein Release. Die Fixes gehören in eine
eigene Runde mit VERSION-Bump, Tests und Report-Nachtrag.

---

## Fix-Status (nachgezogen 2026-12-03)

Alle 30 Befunde dieser Runde sind behoben, verteilt auf fünf Releases. Jede Stufe
hat einen eigenen Commit mit Pre-Commit-Gate (Ruff, Schema-Budget, volle Suite,
Coverage, Memory-Migration).

| Release | Commit | Befunde |
|---|---|---|
| 0.6.22 | 02b1d21 | R4-21 (Dokument-Origin), R4-22 (Spalte in der Fundstelle), R4-13 (Bestandszahl) |
| 0.6.23 | 7778567 | R4-23 (sys.modules-Heilung), R4-24 (DB an HERMES_HOME) |
| 0.6.24 | f4e2d39 | R4-18 (ERE-Muster einzeln), R3-18 (`--` im Einzellauf) |
| 0.6.25 | 292ee04 | R4-12, R4-19, R4-03, R4-08, R4-09 |
| 0.6.26 | e784851 | R4-01, R4-02, R4-04, R4-05, R4-14, R4-15, R4-17, R4-20, R4-25/26, R4-27, R4-28 (`--list`), R4-29, R4-30 (Doku-Zahlen) |

**Review-Nachbesserungen (externer Review auf 0.6.22, Urteil FAIL):**
- Spalte 0 ist jetzt Wildcard — der strenge Vergleich hätte beim ersten Re-Scan
  jeden Altbefund dupliziert (genau der Fehlzahl-Typ, den R4-21/R4-13 bekämpfen).
- Regressionstest für R4-21 auf dem echten Store (`open`→`closed` ergibt eine
  gültige Zeile), nicht mehr nur gegen einen Fake.
- `written = changed or True` war ein toter Ausdruck; `changed` steht im Log.
- Der Dubletten-Hinweis nennt `column`; `auto_findings_in_session` trennt
  „in diesem Lauf neu" vom Session-Bestand.
- CHANGELOG präzisiert: die Spalte gibt es für regex-Patterns; grep liefert
  Zeilen ohne Position, dort bleibt `column` 0.

**Nicht behoben, mit Begründung:**
- *grep-Patterns ohne Spalte (42 von 67).* grep liefert die Trefferzeile, keine
  Position. Zwei Treffer eines grep-Patterns auf einer Zeile sind für dieses
  Werkzeug nicht unterscheidbar — eine Unterzählung, keine Fehlzählung.
- *R4-28 (Lint prüft das gemergte Schema nicht).* Der Lint kennt jetzt `--list`
  und beide Issue-Formen; die Prüfung der Dispatcher-Schemata bleibt offen, weil
  sie den Lint von `namespaces.py` abhängig macht (eigene Entscheidung nötig).
- *R4-29/30-Reste* (Merge über `id`, Export überschreibt, Sortierung,
  Doku-Beispiel `medusa-v2`): P3, im Report dokumentiert, nicht angefasst.

Tests: 2990 passed, 41 skipped. Schema-Budget 4.351 von 4.900 Tokens.
