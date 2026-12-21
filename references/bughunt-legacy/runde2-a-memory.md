# Runde 2 — A: fts5-Persistenz (`shared/memory.py`) und Store-Integration

Stand: scout v0.6.16 (Commit e57021c), Python 3.13.5, Hermes-Host-Hooks aus
`hermes_cli/plugins_dispatch.py` + `hermes_cli/lifecycle.py`.

**Prüfumgebung.** Alle Experimente liefen in `~/.hermes/cache/scratch/a2/` mit
`SCOUT_DATA_DIR` auf ein tmp-Verzeichnis und `memory._open_store` auf
`Store(db_path=<tmp>/mem.db)` gepatcht; die Produktions-DB
(`~/.hermes/fts5_memory/memory.db`) wurde nie geöffnet. Repo-Dateien wurden nicht
geändert. Skripte: `exp1.py` (Domains), `exp2.py` (Doppelläufe/Origin),
`exp3.py` (memory_available), `exp4.py` (Fehlerpfad), `exp5.py` (Snapshots),
`exp6.py` (Hooks/Reindex), `exp7.py` (close-Reihenfolge).

Ergebnis in einem Satz: **von drei Domains schreibt am Session-Ende nur `bughunt`
— und dort nie den Endstand.** `analysis` ist tot, weil die Session nie gestartet
wird; `research` ist dreifach tot (Pfad, Feldnamen, fehlender Producer).

---

### A1 — `analysis`-Domain schreibt beim Session-Ende nie: die Session wird nirgends gestartet

**Schwere: P1**

`shared/memory.py:168-185`, `analysis/analysis_session.py:33-41`,
`analysis/analysis_core.py:124-127`, `analysis/analysis_session.py:66`

**Root Cause.** `_get_analysis_session()` gibt `None` zurück, solange
`_analysis_session.active` falsch ist. `active` wird ausschließlich in
`AnalysisSession.start()` gesetzt — und `start()` wird im Produktivcode **von
niemandem** aufgerufen:

```
_code_search op=search pattern="_analysis_session.start\(" → Treffer nur in tests/
```

Der einzige Tracker-Pfad (`analysis_core.track_tool_call`, `analysis_core.py:124`)
steigt wegen `if not _analysis_session.active: return` sofort aus — und ist
zusätzlich in `__init__.py:179-200` nicht als `post_tool_call` registriert (dort
hängen nur `memory.on_post_tool_call` und `usage.on_post_tool_call`). Damit ist
die Session-Ende-Persistenz der Domain tot; „analysis" in der DB stammt
ausschließlich aus `analysis/tools/base.py:459-477` (pro Tool-Aufruf, anderer
Payload, siehe A7).

**Repro.**

```python
import sys; sys.path.insert(0, "/home/jo/.hermes/plugins")
import scout.shared.memory as mem
from scout.analysis import analysis_core
print(mem._get_analysis_session())                       # None
analysis_core.track_tool_call(tool_name="analysis_inspect", args={}, result="")
print(mem._get_analysis_session())                       # weiter None
print(mem.persist_analysis(store=<tmp Store>))           # False, keine Zeile
```
(Eigener Lauf: `exp1.py` schreibt nur deshalb eine Analysis-Zeile, weil dort
manuell `_analysis_session.start(...)` aufgerufen wird — genau dieser Aufruf
fehlt im Produkt.)

**Fix-Vorschlag.** Entweder `start()` dort einhängen, wo eine Analyse beginnt
(im `analysis`-Dispatcher beim ersten Domain-Tool des Turns, plus
`track_tool_call` als `post_tool_call` registrieren), oder den Session-getriebenen
Pfad ersatzlos streichen und nur noch `base._persist_analysis` als Writer führen —
dann aber mit Session-Bezug (siehe A7). Wichtig: ein Test, der
`_get_analysis_session()` mockt, zertifiziert die Annahme, nicht die API; der
Test muss über `scout.analysis.tools` einen echten Tool-Aufruf fahren und danach
`_get_analysis_session()` prüfen.

---

### A2 — `research`-Domain schreibt nie: falscher Tracker-Pfad **und** falsche Feldnamen

**Schwere: P1**

`research/research_core.py:15` + `:25-33`, `research/research_hooks.py:20` +
`:234-239`, `shared/paths.py:98`, `shared/memory.py:223-235`

**Root Cause.** Zwei unabhängige Brüche in einer Kette:

1. **Pfad.** `research_core.TRACKER_PATH = PLUGIN_DIR / "data" / "_tracker.json"`
   zeigt in das *Plugin-Installationsverzeichnis* (`research/data/`). Geschrieben
   wird der Tracker aber nach `_paths.RESEARCH_TRACKER_FILE` =
   `<SCOUT_DATA_DIR>/research/_tracker.json` (`research_hooks.py:20`,
   `paths.py:98`). `research/data/` enthält produktiv nur `tool_schemas.json` —
   die gelesene Datei existiert nie.
2. **Feldnamen.** Selbst mit richtigem Pfad liest `memory.py:231`
   `len(research.get("sources", []))`, `research_core` liefert aber
   `sources_count` (`research_core.py:31`) — Zählung wäre immer 0.
3. **Producer.** Der Tracker enthält gar keinen `query`-Key
   (`reset_tracker` schreibt nur `firecrawl_calls`, `research_started`,
   `research_saved`, `research_hooks.py:234-239`) → `query` bliebe leer. Die
   Query steht in `research/plans/<rid>.json` bzw. `research/results/<rid>.json`.

**Repro.**

```python
import os, sys, tempfile; os.environ["SCOUT_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, "/home/jo/.hermes/plugins")
from scout.research import research_hooks as rh
rh.reset_tracker("rid-42")                      # schreibt <DATA>/research/_tracker.json
from scout.research.research_core import get_active_research, TRACKER_PATH
print(TRACKER_PATH, TRACKER_PATH.exists())      # .../plugins/scout/research/data/_tracker.json False
print(get_active_research())                    # None
print(memory.persist_research(store=<tmp>))     # False
```
(`exp1.py`: 0 Zeilen in scope `research`; erwartet: 1.)

**Folge für den Agenten.** `research/tools/search.py:282-295` liefert
`"memory_search_available": True` und die Anweisung „Alle gespeicherten
Research-Ergebnisse liegen zusaetzlich im lokalen fts5-memory:
`fts5_memory_search(query=..., scope='research')`". Dieser Scope ist dauerhaft
leer — der Agent sucht gegen eine Zusage, die nie eingelöst wird.

**Warum die Suite grün blieb.** `tests/test_optional_domains.py:99-109` mockt
`get_active_research` mit der vom *Aufrufer* erwarteten Form
(`{"query": ..., "sources": [...]}`) statt mit der echten Rückgabe
(`research_id`, `sources_count`). Der Fake zertifiziert die Annahme.

**Fix-Vorschlag.** `research_core` auf `_paths.RESEARCH_TRACKER_FILE` umstellen
und die Query aus dem Plan (`PLANS_DIR/<rid>.json`) nachladen; in `memory.py`
`sources_count = research.get("sources_count") or len(research.get("sources") or [])`.
Danach einen E2E-Test: `research_start` → `on_session_end` → 1 Zeile in scope
`research` (gegen echten Tracker, kein Fake-Modul).

---

### A3 — Domain-Hooks sind nie registriert: Firecrawl-Tracking, Partial-Save und Auto-Findings laufen nicht

**Schwere: P1**

`__init__.py:179-200`, `research/research_hooks.py:182` + `:227`,
`bughunt/bughunt_hooks.py:1-5` + `:203`

**Root Cause.** `_register_hooks` verdrahtet genau drei Callbacks:
`intent.on_pre_llm_call`, `memory.on_post_tool_call`,
`usage.on_post_tool_call`, `memory.on_session_end`. Die Hook-Module der Domains
sind **nirgends** registriert — ihre `on_post_tool_call`/`on_session_end` werden
ausschließlich von Tests aufgerufen:

- `research_hooks.on_post_tool_call` ist der einzige Schreiber von
  `firecrawl_calls` → `_tracker.json` bleibt bei `[]`, der Fortschrittsbalken in
  `pre_llm_call` steht immer auf 5 %, `_auto_synth_triggered` wird nie gesetzt.
- `research_hooks.on_session_end` (Partial-Sicherung nach
  `RESULTS_DIR/<rid>.json` + `reset_tracker`) läuft nie → halbfertige Recherchen
  hinterlassen keinen Partial-Stand und einen stalen „aktive Research"-Block.
- `bughunt_hooks.on_post_tool_call` (Security-Scan → Auto-Findings) läuft nie.
- `bughunt_hooks.py:5` behauptet im Modul-Docstring „on_session_end: Auto-persists
  active session" — die Funktion existiert im Modul nicht (nur
  `on_post_tool_call`), d. h. der Tracker-Reset am Session-Ende fehlt (siehe A4).

Verifiziert mit einem Fake-Context (`exp6.py`):

```
registrierte Hooks: {'pre_llm_call': [...intent...],
                     'post_tool_call': [...memory..., ...usage...],
                     'on_session_end': [...memory...]}
```

**Repro.** `PYTHONPATH=/home/jo/.hermes/plugins python exp6.py` — die Ausgabe
zeigt keinen einzigen Domain-Hook. Zusätzlich:
`_code_search op=search pattern="bughunt_hooks|research_hooks"` → produktiv nur
`intent.py` (session_context) und `memory.py` (`_auto_deduce_patterns`).

**Fix-Vorschlag.** In `_register_hooks` je Domain registrieren
(`bughunt_hooks.on_post_tool_call`, `research_hooks.on_post_tool_call`,
`research_hooks.on_session_end`), jeweils in eigenem try/except, damit ein
Defekt eine Domain nicht mitreißt. Vorher prüfen, dass kein Doppel-Schreiben
entsteht: `research_hooks.on_session_end` schreibt JSON, nicht fts5 — das ist
kompatibel. Danach Hook-Test über `register()` + `invoke_hook` (nicht über den
direkten Funktionsaufruf), sonst bleibt die Registrierung ungetestet.

---

### A4 — `bughunt`: der Endstand wird nie persistiert, stattdessen stapeln sich Zwischen-Snapshots

**Schwere: P2**

`bughunt/tools/session.py:118-135` (`:129`), `shared/memory.py:207-220` +
`:302-317`, `bughunt/core/tracking.py:50-57`

**Root Cause.** Zwei gegenläufige Effekte:

1. `bug_hunt_close` ruft `core.get_tracker().reset()` **vor** dem nächsten
   `on_session_end`. `_get_bughunt_session_obj()` verlangt aber
   `tracker.is_active()` → nach dem Schließen wird nichts mehr geschrieben. Der
   Eintrag in der DB bleibt der Stand *vor* dem Close; `status="closed"` und
   `summary` landen nie im Memory — obwohl die Tool-Antwort behauptet:
   „Die Zusammenfassung liegt im fts5-memory (scope='bughunt')".
2. Solange die Session offen ist, bleibt der Tracker über Turn-Grenzen aktiv
   (`memory.on_session_end` resettet nur `analysis`, siehe A7). Hermes feuert
   `on_session_end` **pro Turn** (`hermes_cli/lifecycle.py:90`: „on_session_end is
   per-turn"), also schreibt jeder Turn einen Snapshot mit gleichem Origin und
   wachsendem Inhalt.

**Repro (`exp7.py` / `exp5.py`).**

```
nach Turn 1: 1 Zeile  {"findings_count": 1, ...}
close -> tracker aktiv: False
nach close + on_session_end: 1 Zeile (unverändert)
Session auf Platte: True status: closed summary: fertig     # Memory kennt das nicht
```
`exp5.py` (drei Turns, zwei Findings):
```
bughunt-Zeilen nach 3 Turns: 3
  1 scout/bughunt/sid-turn {"findings_count": 0, ...}
  2 scout/bughunt/sid-turn {"findings_count": 1, ...}
  3 scout/bughunt/sid-turn {"findings_count": 2, ...}
search_memory("bughunt sid-turn") -> 3 Treffer
```
`Store.add` ist nur pro `(hash, origin)` idempotent (`store.py:87`, `:1172`);
gleicher Origin + anderer Inhalt = neue gültige Zeile.

**Fix-Vorschlag.** `bug_hunt_close` muss selbst persistieren (vor
`tracker.reset()`), inklusive `status` und `summary` im Payload; der Hook-Pfad
bleibt für abgebrochene Sessions. Zusätzlich `bughunt` im `finally` von
`on_session_end` zurücksetzen (Tracker-`reset()`), sonst schreibt jeder Turn
weiter. Payload um `status`/`closed_at` erweitern, damit „latest" erkennbar ist.

---

### A5 — `memory_available()` prüft nichts (False-Positive) und der Lesepfad öffnet die DB read-write

**Schwere: P2**

`shared/memory.py:85-93` (`:89`, `:92`), `shared/memory.py:148-161` (`:152`),
`fts5_memory/store.py:426-469` + `:600-606`, `skills/SKILL.md:596`

**Root Cause.** `memory_available()` baut `Store(read_only=True)` und schließt ihn
sofort. `Store.__init__` öffnet **keine** Verbindung (das passiert lazy in
`_connect()`, `store.py:600-606`) — `close()` hat also nichts zu schließen. Der
Aufruf kann deshalb nicht fehlschlagen und liefert `True`, auch wenn die DB gar
nicht lesbar ist. Genau das behauptet `SKILL.md:596` anders („oeffnet den Store
read-only und schliesst ihn wieder").

**Repro (`exp3.py dbdir`, DB-Pfad ist ein Verzeichnis).**

```
[dbdir] memory_available() -> True
[dbdir] Store-Aufrufe: [('init', None, True)]          # kein einziger _connect
WARNING scout.memory: Store nicht oeffenbar: unable to open database file   # erst persist()
[dbdir] persist -> False
```
Konsequenz: `research/tools/search.py:282` und
`research-hooks`/`analysis_ask` zeigen „Memory verfügbar", während jeder Write
ausfällt. Der Ausfall ist damit für den Agenten unsichtbar.

**Zweiter Teil.** `search_memory()` (ein reiner Lesepfad) öffnet über
`_open_store()` **ohne** `read_only=True` (`memory.py:152`) — Spec sagt
`('init', None, False)` und danach `_connect` mit RW-Verbindung, `PRAGMA
journal_mode=WAL` und `close(write_stamp=True)`. Das ist genau die Konstellation,
die `store.py:432-436` (R14-04) für lesende Werkzeuge verbietet: ein RW-Open
checkpointet beim Schließen die WAL des laufenden Gateways und kann fremde
Handles auf `disk I/O error` laufen lassen.

**Fix-Vorschlag.** `memory_available()` soll tatsächlich lesen:
`store.stats()` oder `SELECT 1` in try/except, dann `True`/`False`. Und
`search_memory` muss `_open_store(read_only=True)` nutzen. Wenn der Store das
nicht hergibt (fehlende DB), ist `False` die ehrliche Antwort — die Aufrufer
zeigen dann „kein Memory-Kontext" statt einer falschen Zusage.

---

### A6 — Fehlgeschlagener Write verwirft die Analyse-Session: kein Retry, genau eine Warnung, Daten weg

**Schwere: P2**

`shared/memory.py:137-145`, `:302-317` (`:314-316`), `:39-44`, `:128-133`

**Root Cause.** `persist()` fängt Exceptions aus `store.add` ab, loggt per
`_warn_once` (einmal pro Prozess, pro Meldungstext) und gibt `False` zurück.
`on_session_end` ignoriert den Rückgabewert und setzt im `finally` **immer**
`_reset_analysis_session()`. Ein transienter Schreibfehler (Lock-Timeout,
`disk I/O error`, voller Datenträger) löscht damit den Session-State endgültig —
der nächste Turn beginnt mit einer leeren Session.

Inkonsistent dazu der Öffnungsfehler: ist `_open_store()` schon `None`, kehrt
`on_session_end` **vor** dem `finally` zurück (`:307-309`), die Session bleibt
aktiv und wird später erneut versucht.

**Repro (`exp4.py`).**

```
WARNING scout.memory: scout.memory: add fuer analysis fehlgeschlagen: disk I/O error (simuliert)
vor on_session_end: active= True
nach on_session_end: active= False | add-Versuche: 1
nach 2. on_session_end: active= False | add-Versuche: 1     # nie wieder versucht
Open-Fehler: active= True                                    # hier bleibt sie stehen
```

**Fix-Vorschlag.** Reset nur bei bestätigtem Schreiben:
`written = persist_analysis(store=store)`; `if written: _reset_analysis_session()`.
Den Rückgabewert von `persist()` in allen drei Domains auswerten und im
Fehlerfall die Session offen lassen (Retry beim nächsten Turn) — oder den
Payload als „pending" auf Platte legen. Zusätzlich: `_warn_once`-Schlüssel um die
Domain/Fehlerklasse ergänzen, damit ein dauerhafter Ausfall nicht wie ein
Einmal-Ereignis aussieht.

---

### A7 — Analysis-Origin ohne Session-ID: keine Idempotenz, doppelte Historieneinträge; `bool`-Rückgaben werden überall ignoriert

**Schwere: P3**

`shared/memory.py:105-116` + `:168-185` + `:238-242`,
`analysis/tools/base.py:459-477`, `analysis/analysis_core.py:179-204`,
`skills/SKILL.md:591-594`

**Root Cause.** `_session_key()` nimmt `session_id`/`research_id`/`id`, sonst
einen UTC-Zeitstempel. Der Analysis-Payload enthält keins davon →
**jeder** Aufruf bekommt einen neuen Origin (`scout/analysis/<timestamp>`). Die
Store-Idempotenz (`UNIQUE(hash, origin)`) kann damit nie greifen: identische
Zusammenfassungen aus zwei Läufen landen als zwei Zeilen. `SKILL.md:593` behauptet
das Gegenteil („Ohne eigene Kennung landen alle Laeufe einer Domain in EINEM
Origin") — Doku und Code widersprechen sich.

Zusätzlich ignoriert jeder Aufrufer den `bool`:
`base.py:464` (`persist(...)` ohne Zuweisung), `analysis_core.py:192`
(`persist_analysis()`), `on_session_end:311-313`. Ein `False` (Duplikat **oder**
Fehler) ist damit nicht unterscheidbar.

**Repro (`exp2.py`).**

```
Turn 3 (analysis neu gestartet, identischer Inhalt) -> 3 Zeilen:
  1 analysis scout/analysis/20261202T184851234261 {"findings_count": 0, "intent": "code", ...}
  4 analysis scout/analysis/20261202T184851309971 {"findings_count": 0, "intent": "code", ...}
```

**Fix-Vorschlag.** Analysis-Payload um eine Session-Kennung erweitern
(`session_id` aus dem Hook-Kwarg durchreichen — `on_session_end` bekommt
`session_id` vom Host, siehe `hermes_cli/hooks.py:124-128`, aktuell verworfen).
Origin dann `scout/analysis/<session_id>`; ohne Kennung besser gar nicht
schreiben als mit Zufalls-Origin. `SKILL.md:591-594` an den Code anpassen.

---

### A8 — Tote API und irreführende Zusagen (DOMAINS, memory_hint, persist_analysis_session, to_dict-Fallback)

**Schwere: P3**

`shared/memory.py:34` + `:96-102` + `:188-204`,
`analysis/analysis_core.py:179-204`, `skills/SKILL.md:647-651`

**Root Cause / Einzelbefunde.**

- `DOMAINS` (`memory.py:34`) wird nirgends verwendet — die Domains stehen
  dreimal hart kodiert (`on_session_end`, Payload-`type`, Scope).
- `memory_hint()` (`memory.py:96-102`) hat produktiv **keinen** Aufrufer (nur
  `tests/test_memory_persist.py`/`tests/test_analysis/test_coverage_perf_sec_paths.py`); die Hinweise, die
  der Agent lesen soll, entstehen in den Tools ad hoc neu.
- `analysis_core.persist_analysis_session` (`:179-204`) ist nicht registriert und
  würde beim Nachregistrieren doppelt schreiben: es ruft `memory.persist_analysis()`
  und resettet danach selbst. Wegen A7 entstünde dabei sogar eine *zweite* Zeile
  (neuer Timestamp-Origin), nicht nur ein Duplikat.
- `_bughunt_summary` (`memory.py:188-204`) liefert bei einer Exception in
  `to_dict()` `data = {}` und damit einen **scheinbar gültigen** Eintrag
  (`session_id=""`, `findings_count=0`, `severity="unknown"`). Der Origin wird
  dann zum Zeitstempel — eine leere Bughunt-Session wird als Fakt persistiert.
  Besser: bei kaputtem Objekt `None` zurückgeben und warnen.

**Repro.**

```python
import scout.shared.memory as mem
class Kaputt:
    def to_dict(self): raise RuntimeError("boom")
print(mem._bughunt_summary(Kaputt()))
# {'session_id': '', 'findings_count': 0, 'severity': 'unknown'}  -> wird geschrieben
```
`_code_search op=search pattern="memory_hint"` → nur Definition + Tests.

**Fix-Vorschlag.** `DOMAINS` als einzige Quelle nutzen (Loop in
`on_session_end`), `memory_hint` entweder in den Tool-Antworten einsetzen oder
löschen, `persist_analysis_session` entfernen (oder als reinen Delegaten ohne
eigenen Reset markieren), und `_bughunt_summary` bei defektem Objekt `None`
liefern lassen.

---

## Was *nicht* kaputt ist (geprüft, damit es nicht erneut untersucht wird)

- **Origin-Kollision (Frage 3): kein Datenfehler.** `entries` hat
  `UNIQUE(hash, origin)` (`store.py:87`, `add` `:1155-1181`). Derselbe Text in
  zwei Origins ergibt **zwei** Zeilen (`exp2.py`: ids 6 und 7), der zweite wird
  also nicht still verschluckt und der erste Origin bleibt nicht „falsch". Das
  eigentliche Problem ist die Gegenrichtung (A4/A7: gleicher Origin, wechselnder
  Inhalt).
- **Doppelter `on_session_end` (Frage 2): schreibt nicht erneut.** Zweiter Aufruf
  = 0 neue Zeilen; `_reset_analysis_session` greift für `analysis`
  (`exp2.py`: „Zuwachs: 0"). Er greift aber **nur** für `analysis` — siehe A4.
- **`SCOUT_MEMORY_BACKEND`**: `bogus` → Warnung + Fallback `fts5`;
  `off` → Hook kehrt vor dem Öffnen zurück (kein Store, kein Write, Session bleibt
  aktiv). Beides wie dokumentiert (`exp2.py`).
- **Reindex löscht keine Scout-Zeilen.** `purge_missing_origins` mit
  `under=<home>/memories` lässt `scout/bughunt/<id>` stehen (`exp6.py`:
  `vorher=1 nachher=1 geloescht=0`); `PROTECTED_ORIGINS`/`_origin_pfad` greifen
  wie gedacht.
- **Hook-Verdrahtung selbst ist korrekt.** `register()` registriert
  `on_session_end`; der Host ruft mit `**kwargs` (`session_id`, `turn_id`,
  `completed`, `model`, `platform`, `telemetry_schema_version`), was die
  Signatur `on_session_end(**kwargs)` verträgt (`exp6.py`, zwei Aufrufe → zwei
  Zeilen). Das Problem ist nicht der Hook, sondern was er vorfindet (A1-A4).
