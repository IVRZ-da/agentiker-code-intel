# Honcho im scout-Plugin — Inventur und Migrationsweg auf fts5-memory

gate-allow-honcho: Migrationsdokumentation, nennt den abgeloesten Weg.

**Stand:** 2026-12-02, scout v0.6.13
**Auftrag:** Honcho-Integration durch das eigene `agentiker-fts5-memory` ersetzen.

## 1. Ausgangslage: die Integration ist doppelt tot

Sie ist nicht nur veraltet, sie funktioniert seit dem Namespace-Umbau nicht mehr —
aus zwei unabhängigen Gründen:

| Grund | Beleg |
|---|---|
| `_get_honcho_tool()` nutzt `registry.get_entry()` — dieselbe lokale Registry, die keine Host-Tools kennt | `shared/honcho.py:17-23`; identisch zum P1 aus Runde 1 (`bughunt_scanrunner.py:352`) |
| Honcho ist im Host nicht mehr vorhanden | `honcho: {}` in `~/.hermes/config.yaml`, keine honcho-Unit aktiv, keine `honcho_*`-Tools im Toolset |

Folge: `on_session_end` läuft, findet keinen Handler, loggt auf debug und kehrt
zurück. Seit v0.6.5 wurde nichts mehr persistiert. Zusätzlich meldet
`research_search` dauerhaft `"honcho_search_available": false` — der Agent
bekommt den Hinweis, dass die semantische Suche fehlt, obwohl in Wahrheit das
Nachschauen kaputt ist.

## 2. Wo Honcho steckt

**Produktivcode: 90 Erwähnungen in 15 Dateien**

| Datei | Stellen | Rolle |
|---|---|---|
| `shared/honcho.py` | 15 | Herzstück: 3 Persistenz-Funktionen + `on_session_end` |
| `analysis/intent_helpers.py` | 26 | Hinweistexte in Antworten |
| `analysis/tools/perf_sec.py` | 8 | Hinweistexte |
| `research/tools/search.py` | 8 | `_check_honcho_available()`, Instruktionen |
| `research/research_hooks.py` | 7 | Hook-Verweise |
| `__init__.py` | 6 | Kommentar + Hook-Registrierung |
| `research/tools/crud.py` | 5 | Instruktionen |
| `research/tools/export.py` | 4 | `honcho_reasoning`-Anleitung für Synthese/Vergleich |
| `analysis/analysis_core.py` | 3 | Instruktion |
| `analysis/analysis_session.py` | 2 | Session-Felder |
| `analysis/tools/base.py` | 2 | Dispatch-Kommentar |
| `bughunt/tools/session.py`, `bughunt/tools/history.py`, `research/research_core.py`, `analysis/tools/diff_trend_watch.py` | je 1 | „Nutze honcho_conclude/search" |
| `skills/SKILL.md`, `plugin.yaml`, `research/data/tool_schemas.json`, `scout_tool_registry.json`, `CHANGELOG.md`, `scripts/pre-commit-hook` | — | Doku/Schema |

**Tests: 186 Erwähnungen**, davon `tests/test_analysis/test_analysis_core.py`
allein 74 (Mocks auf `honcho_conclude`), `tests/test_honcho.py` 37,
`tests/test_optional_domains.py` 21, `tests/test_honcho_error_paths.py` 13.

## 3. Ziel-API (verifiziert)

`fts5_memory.store.Store` — 24.597 Einträge, 43 MB, `~/.hermes/fts5_memory/memory.db`:

```python
Store.add(content, source='manual', origin='', scope='', skill='') -> Optional[int]
Store.search(query, limit=6, scope='', skill='', include_superseded=False) -> list[dict]
Store.list_recent(limit=20, scope='', skill='')
Store.neighbors(entry_id, span=1)
Store.stats()
```

`add` ist idempotent (Dedupe über Inhalts-Hash), `origin` ist der Herkunftsanker
für `forget_content`/`purge_missing_origins`.

## 4. Abbildung Honcho → fts5

| Honcho | fts5-memory | Anmerkung |
|---|---|---|
| `honcho_conclude(peer='bughunt', conclusion=json)` | `Store.add(content, source='memory', origin='scout/bughunt/<session-id>', scope='bughunt')` | Inhalt bleibt JSON, damit bestehende Leser kompatibel bleiben |
| `honcho_search(query, peer='research')` | `Store.search(query, scope='research')` | Volltext/BM25 statt semantisch — für Identifier sogar präziser |
| `honcho_reasoning(query)` | **kein Äquivalent** | LLM-Synthese gibt es in fts5 nicht. Ersatz: `Store.search` liefert die Belege, die Synthese macht der Agent (research_synthesize instruiert das bereits) |
| `peer` | `scope` | analysis / bughunt / research |

**Zugriffsweg:** direkter Import `from fts5_memory.store import Store`, gekapselt
in `shared/memory.py`. Schlägt Import oder Öffnen fehl, wird das **einmal pro
Prozess als Warnung** geloggt (`_warn_once`) und die Persistenz fällt aus — es
gibt bewusst keinen zweiten Schreibweg über `registry.dispatch`. **Kein**
`registry.get_entry` mehr — das ist der Fehler, der die alte Integration
getötet hat.

**Schalter:** `SCOUT_MEMORY_BACKEND=fts5|off` (Default `fts5`). `off` macht den
Hook zum No-Op, ohne Import.

## 5. Risiken

1. **Gemeinsame DB.** Scout schreibt in dieselbe `memory.db`, die Hermes liest.
   `Store` ist WAL-fähig und hat eine eigene Sperrlogik; geschrieben wird nur
   am Session-Ende (drei kurze Inserts). Trotzdem: Schreibfehler dürfen den
   Hook nicht sprengen — `try/except` + debug bleibt Pflicht.
2. **Semantikverlust.** Honcho war vektorbasiert; `fts5` ist BM25. Für
   „finde den Bug von damals" ist Volltext ausreichend, für unscharfe Fragen
   nicht. Muss in der Doku stehen, nicht schöngeredet werden.
3. **Testumbau.** 186 Erwähnungen, davon 74 Mocks in `test_analysis_core.py` —
   die Tests prüfen heute das kaputte Verhalten. Sie müssen auf
   `shared.memory` umgestellt und dabei inhaltlich geprüft werden, nicht
   mechanisch ersetzt.
4. **Kopplung.** Ein Hard-Import macht scout von fts5-memory abhängig. Deshalb
   der Fallback-Pfad; scout bleibt ohne fts5 lauffähig (dann ohne Persistenz).

## 6. Reihenfolge

`m3` Inventur/Gate → `m4` `shared/memory.py` + Tests → `m5` Aufrufstellen und
Hinweistexte → `m6` Doku/Schemas/Tests enthonchon. Gate-Skript
`scripts/gate_memory_migration.py` prüft am Ende: kein `honcho*` mehr in
Code, Doku und suffixlosen Konfigdateien (Hooks, `.gitignore`), der Marker
zählt nur im Dateikopf, und `memory_mod.on_session_end` ist in `__init__.py`
verdrahtet. Die Positivseite — dass Antworten `fts5_memory_search` nennen —
prüft das Gate nicht maschinell; das decken die Tool-Tests ab.

## 7. Gate-Baseline (2026-12-02, vor der Migration)

```
python3 scripts/gate_memory_migration.py --check
→ exit 1, 407 Verstöße in 43 Dateien
   code 391 · instruction 12 · filename 3 · missing 1 (shared/memory.py)
```

Der Selftest des Gates (`--selftest`) baut einen Fixture-Baum und beweist,
dass Code-, Dateinamen- und Instruktions-Verstöße gefunden werden, das
CHANGELOG als Historie aber durchgeht. Nach `m6` muss `--check` mit 0
Verstößen und Exit 0 antworten.
