# Bug-Hunt Runde 3 — Scout v0.6.20 (2026-12-02)

Session: `f2972f47-c59` · Projekt: `/home/jo/.hermes/plugins/scout` · Scope: quick
Basislinie vor dem Hunt: **2938 passed, 41 skipped** (`pytest tests/ -q --no-cov`, 43 s).

**Fläche:** `git diff v0.6.16..HEAD` (19 Produktivdateien, +830/−264) — die Fix-Schicht der
Runde 2 (0.6.17 … 0.6.20). Methodik: Diff-first, Scan als Vorsortierung, dynamische Proben im
Frischprozess, drei parallele Tiefenanalysen (Scan-Engine, Store/Persistenz, Dispatch/Vertrag).

**Ergebnis:** 22 echte Befunde (0× P0, **1× P1**, 10× P2, 10× P3, 1× INFO), 62 Scan-Treffer als
false_positive geschlossen. Kein P0, keine Sicherheitslücke. Der P1 (R3-25) ist ein
Funktionsausfall, kein Datenverlust: Scout schreibt im laufenden Gateway gar nichts ins Memory.

Findings-Nummerierung: R3-01 ist der Evidence-Befund, danach R3-07 … R3-24 (die Lücke
R3-02…R3-06 sind Plan-Task-IDs, keine Findings).

---

## Tabelle

| Nr | Sev | Titel | Datei:Zeile | Art |
|----|-----|-------|-------------|-----|
| R3-01 | P2 | evidence verworfen, description doppelt gespeichert | `bughunt/tools/session.py:76` | Regression 0.6.17 |
| R3-07 | P2 | Dispatcher-Aufrufe erreichen keinen post_tool_call-Hook | `bughunt/bughunt_hooks.py:221` | Fix wirkt nur im Legacy-Modus |
| R3-08 | P2 | Kaputte Glob-Zeichenklasse bricht den ganzen Scan ab | `shared/grep_batch.py:121` | neu |
| R3-09 | P2 | Timeout-Teiltreffer werden verworfen | `shared/grep_batch.py:325` | Runde-2-Teilfix (C4) |
| R3-10 | P2 | Einzeldatei-Ziel + verankerter Glob = stille Null | `shared/grep_batch.py:407` | neu |
| R3-11 | P2 | Kein Treffer-Cap im grep-Pfad, C011 flutet die Session | `bughunt/data/patterns_data.json` | neu (C14-Nebenwirkung) |
| R3-12 | P2 | Enum-Konflikt entfernt korrektes `category`-Enum | `namespaces.py:167` | Teil-Regression des 0.6.19-Gates |
| R3-13 | P2 | `scan_status`/`incomplete` wird von beiden Konsumenten verworfen | `analysis/tools/base.py:291` | neu (Fix greift nur im Zwischenergebnis) |
| R3-14 | P2 | Merged Beschreibung nennt op-fremde Werte | `namespaces.py:146` | B6-Teilfix |
| R3-15 | P3 | Regex-Scan ohne Status bei ungültigem Muster | `shared/regex_scan.py:112` | neu |
| R3-16 | P3 | Regex-Scan überspringt >1 MB stumm | `shared/regex_scan.py:68` | neu |
| R3-17 | P3 | `lint_tool_contracts` stürzt im Text-Modus bei R8 ab | `scripts/lint_tool_contracts.py:244` | neu |
| R3-18 | P3 | Fehlendes `--` im ERE-Einzellauf | `shared/grep_batch.py:338` | neu (C15-Lücke) |
| R3-19 | P3 | `resolve_preset` ohne init → leere Preset-Liste | `bughunt/bughunt_patterns.py:13` | neu |
| R3-20 | P3 | `analysis_pattern_discover` liest undeklariertes `frameworks` | `analysis/tools/graph_patterns.py:142` | neu |
| R3-21 | P3 | `condense` kürzt Top-Level-Listen ohne Marker | `_fmt.py:124` | neu (latent) |
| R3-22 | P3 | `written = changed or True` ist ein toter Ausdruck | `shared/memory.py` | neu |
| R3-23 | P3 | Retry-Zusage im Log ohne Retry-Pfad | `shared/memory.py` | neu |
| R3-24 | INFO | Docstring: „3 Dispatcher / required leer" | `namespaces.py:1` | Doku-Drift |
| **R3-25** | **P1** | **Scout-Persistenz fällt im Gateway komplett aus** | `shared/memory.py:68` | neu, live belegt |
| R3-26 | P2 | Report/Close zählen `false_positive` als offene P0 mit | `bughunt/core/tracking.py:168` | neu, live belegt |

Zusätzlich als P3 bestätigt (aus dem Scan, Finding `78266348`): `shared/framework_detector.py:19-27`
importiert `CPP_DETECTOR`, `JAVA_DETECTOR`, `RUBY_DETECTOR` ohne Verwendung und ohne `__all__`-Eintrag
— toter Re-Export (repo-weit geprüft: der einzige weitere Zugriff läuft über `detectors/catalog.py`).

---

## Die wichtigsten Befunde

### R3-25 — die Persistenz ist im laufenden Gateway komplett tot (P1, live belegt)
`_open_store` importiert `from fts5_memory.store import Store`. Das fts5-Plugin ist als
Hermes-Plugin **enabled** (`hermes plugins list` → `fts5_memory 0.1.43`), sein Verzeichnis liegt
aber nicht im `sys.path` des Gateways (`/proc/<pid>/environ` hat kein `PYTHONPATH`, der
Plugin-Loader lädt es unter eigenem Spec). Der Import scheitert, `_warn_once` loggt **einmal**,
danach ist der Ausfall unsichtbar:

```
2026-12-02 22:51:37 WARNING scout.memory: fts5_memory nicht importierbar: No module named 'fts5_memory'
2026-12-02 22:51:37 WARNING scout.memory: kein fts5-Store verfuegbar — Persistenz faellt aus
```

Live-Gegenprobe am Ende dieser Hunt-Session: `bug_hunt_close` → `"persisted": false`,
Meldung „der Memory-Write ist fehlgeschlagen — Endstand liegt nur auf Platte".
Damit schreibt Scout seit dem letzten Gateway-Start **keinen** analysis-/bughunt-/research-Eintrag,
obwohl `backend()` „fts5" meldet.
Fix: `~/.hermes/plugins` (bzw. `HERMES_HOME/plugins`) vor dem Zweitversuch in `sys.path` aufnehmen,
oder den Store über die offizielle Plugin-Brücke beziehen; zusätzlich `memory_available()` beim
Start einmal als WARNUNG loggen statt nur beim ersten Schreibversuch.

### R3-26 — der Report widerspricht der eigenen Triage (P2, live belegt)
`report`, `stats` und `close` zählen ohne Statusfilter. Nach 60× `false_positive` meldet der
Report weiter **P0: 35 / P1: 6** und druckt Fixture-Treffer als „Hardcodierte Secrets" aus.
Das Ergebnisdokument der Runde ist damit unbrauchbar; der Statusfilter existiert nur bei `op=list`.
Der exportierte Report dieser Runde (`~/…/exports/scout-bughunt-r3-2026-12-02.md`) ist genau
dieser Fall und bleibt als Beleg stehen.

### R3-07 — die halbe Runde-2-Fix-Schicht ist im Default-Modus wirkungslos
Die Hooks matchen `tool_name` gegen `code_*`, `bug_hunt_*`, `analysis_*` und exakt `analysis_security`.
Hermes ruft in der Default-Oberfläche aber die Dispatcher auf: `analysis`, `bughunt`, `research`
(mit `op` im Argument). Damit startet keine Analysis-Session, der Bughunt-Tracker bleibt leer,
die F3-Auto-Findings feuern nie. Die Fixes A1/A3 aus Runde 2 wirken **nur** mit `SCOUT_NAMESPACES=0`.

Beleg (Frischprozess, Tracker aktiv):
```
on_post_tool_call('bug_hunt_scan') -> tools_used +1
on_post_tool_call('bughunt')       -> +0
track_tool_call('analysis')        -> active=False, tools=0
track_tool_call('analysis_inspect')-> active=True
```
Fix: Dispatcher-Name + `op` vor dem Hook-Matching auf den Legacy-Namen normalisieren
(`bughunt`+`scan` → `bug_hunt_scan`), plus Test, der den Hook über den Dispatcher-Namen fährt.

### R3-11 — der C14-Fix macht den Scan unbrauchbar
`C011` wurde von `^assert ` auf `\bassert\b` verbreitert, `EXCLUDE_DIRS` kennt kein `tests/`,
und der grep-Pfad hat keinen Treffer-Cap (der Regex-Pfad kappt bei 200). Ein Lauf mit `preset=all`
gegen das Plugin-Repo erzeugt **5256 Auto-Findings, davon 5051 aus `tests/`** — Session, `list`
und Report werden unlesbar.

### R3-12 — das 0.6.19-Enum-Gate erreicht die Default-Oberfläche nicht
`enum_sets` sammelt für jeden Op einen Eintrag, auch wenn der Parameter dort ohne `enum` deklariert
ist. Weil `bug_hunt_list.category` kein Enum trägt, fällt das korrekte Enum aus `bug_hunt_finding`
aus dem gemergten Schema. Gleiches Muster bei `analysis.format` und `research.action/status`.
Der Lint prüft nur Einzel-Schemata, nie das gemergte Dispatcher-Schema (`Tools geprueft: 50,
Verstoesse: 0` trotz Verlust).

---

## Empfohlene Fix-Reihenfolge (9 P2)

1. R3-01 — Einzeiler, klar belegbar, sofort (`evidence=args.get("evidence")` + Test mit
   unterschiedlichem `description`/`evidence`).
2. R3-11 — vor dem nächsten echten Scan, sonst wächst jede Session um tausende Müll-Findings.
3. R3-07 — Normalizer in `_register_hooks`; ohne ihn bleibt Persistenz/Auto-Findings tot.
4. R3-12 + R3-14 — Enum-Vererbung: leere Deklarationen nicht sammeln, Beschreibung neutralisieren,
   Lint gegen `build_dispatcher(...)` laufen lassen.
5. R3-09 + R3-10 + R3-08 — die drei Statuslücken der neuen Glob-Engine (`timeout`, `single_file`,
   `invalid_glob`): alle drei erzeugen eine stille Null.
6. R3-13 — `incomplete` in security/deadcode durchreichen.

P3er sind Kosmetik/Härtung und können gesammelt in einen Aufräum-Commit.

## Was ausdrücklich grün ist (Gegenproben)

- B4 (Nutzlast in `concise`): `report(format=markdown)` 7921 Zeichen identisch in `detailed` und `concise`.
- B5 (Pflichtparameter aus Host-kwargs): `op=list` + `session_id="local-xyz"` → „Pflichtparameter fehlt".
- B9 (`patterns` + `preset`): Union, kein stilles Verdrängen.
- Typ-/null-Prüfung: `line="5"`, `title=5`, `line=true` werden vor dem Handler abgewiesen.
- `on_session_finalize` ist ein echtes Host-Event (`hermes_cli/lifecycle.py:101`) — der Verdacht
  auf einen falschen Hook-Namen ist widerlegt.
- `Store.replace_origins` existiert mit passender Signatur (`mapping`, `seen`) — die Memory-Brücke
  ist keine tote API.
- op-Enum vollständig (20/20, 13/13, 17/17); `scout_tool_registry.json` deckungsgleich;
  Dispatcher-Schemata zusammen 14 194 Zeichen (< 18 000).

## Verworfene Kandidaten (mit Grund)

- `**/*.py` matcht keine Wurzeldatei → widerlegt: `^(?:.*/)?[^/]*\.py$`, Probe findet `tree/a.py`.
- Operator-Präzedenz bei `glob_root` → widerlegt: beide Lesarten identisch für `single_file=True`.
- `rejected` zählt `exclude`-Verwürfe → widerlegt: wird nur nach `_glob_match` erhöht.
- `glob_rejected_all` feuert im Normalfall → widerlegt: voller Lauf, 0 Warnungen.
- ReDoS/Kanarie/Deadline-Semantik → dokumentiert und korrekt (`timed_out` markiert nur nicht satte Patterns).
- `exc.stdout` bei `TimeoutExpired` nicht `str` → widerlegt (102 207 Zeilen als `str`).
- `f5_memory`-Import im Dev-venv fehlt → kein Scout-Fehler, Plugin-Pfad (`~/.hermes/plugins`).
- 60 Scan-Treffer (Fixtures, `<<<<<<<`-Detektor, MD5 als Cache-Key, `Path(os.environ…)`) → false_positive.

## Methodik-Notiz für die nächste Runde

- Der eingebaute Scan ist auf einem Python-Repo mit eigenen Pattern-Tests reines Fixture-Rauschen
  (60 von 63 Treffern). Die Diff-Fläche ist der einzige Ort mit echter Ausbeute.
- Subagent-Findings sind Behauptungen: R3-12, R3-08, R3-10, R3-19 wurden vor dem Erfassen selbst
  nachgefahren. Zwei Subagent-Meldungen waren falsch (Bug-Titel-Kollision, `evidence` als „bewusst").
- Ein Subagent starb an einem abgelaufenen API-Key (HTTP 401, opencode-go) — die Store/Persistenz-Schicht
  wurde deshalb selbst geprüft; `on_session_end`/`persist_bughunt`/`analysis_session` sind sauber
  (A2/A4/A6/A7 korrekt implementiert), offen nur R3-22/R3-23 (Logik-Smells).
