# Bughunt Runde 2 — Report (scout v0.6.16)

Hunt-Session: `e8ffeb36-551`
Datum: 2026-12-02
Fenster: `v0.6.13..v0.6.16` (3 Commits, 76 Dateien, +5621/−1254)

Drei unabhängige Tiefenanalysen (A: Persistenz, B: Dispatcher/Vertrag, C: Scan)
mit je eigenem Repro. **34 Befunde: 7× P1, 14× P2, 13× P3, kein P0.**

Die P1 wurden vom Hauptprozess **selbst nachgemessen**, nicht übernommen.

## Befunde

| ID | P | Befund | Repro-Beleg |
|---|---|---|---|
| A1 | P1 | `analysis` schreibt nie: `AnalysisSession.start()` wird im Produktivcode nirgends aufgerufen (nur instanziiert) | Suche über 99 Produktivdateien: kein `.start(` außer `tracker.start` in bughunt |
| A2 | P1 | `research` schreibt nie: Tracker-Pfad `PLUGIN_DIR/data/_tracker.json`, gelesen wird aber `SCOUT_DATA_DIR/research/`; `memory.py` liest `sources` (Liste), `research_core` liefert `sources_count` | Feldvergleich `memory.py:230-231` vs. `research_core.py:30-31` |
| A3 | P1 | Domain-Hooks nie registriert: `_register_hooks` verdrahtet nur intent/memory/usage — `research_hooks` (Firecrawl-Tracking, Partial-Save) und `bughunt_hooks` (Auto-Findings) laufen nur in Tests | `__init__.py::_register_hooks` gelesen |
| A4 | P2 | `bughunt`: Endstand geht verloren, weil `bug_hunt_close` den Tracker vor dem Persist resettet; offene Sessions schreiben pro Turn einen Snapshot | — |
| A5 | P2 | `memory_available()` prüft nichts (`Store.__init__` verbindet nicht) → `True` auch bei unlesbarer DB; `search_memory` öffnet read-write | DB als Verzeichnis ersetzt, `True` |
| A6 | P2 | Fehlgeschlagener Write resettet die Analyse-Session trotzdem → Datenverlust ohne Retry | — |
| A7 | P3 | Analysis-Origin ohne Session-ID → keine Idempotenz, Duplikatzeilen (Origin-Kollision selbst ist sauber: `UNIQUE(hash, origin)`) | — |
| A8 | P3 | Tote API/Doku: `DOMAINS`, `memory_hint`, `persist_analysis_session`, leerer `to_dict`-Fallback | — |
| B1 | P1 | `verify` setzt **bedingungslos** `verified` (`scan.py:219`) — `fixed`/`false_positive` gehen verloren, auch auf geschlossenen Sessions | Code gelesen + Zustandsfolge gefahren |
| B2 | P2 | `verified + remaining_open + total` geht nicht auf: `remaining_open` zählt nur `open`, ignoriert `triaged`/`in_progress` (gemessen 1+0+4) | — |
| B3 | P2 | `group_by` wirkt nur bei `format=markdown`; im Default `json` still ignoriert | — |
| B4 | P2 | `concise` schneidet die Hauptnutzlast: Markdown-Report 309→240 Zeichen, `research_export.content` ebenso; `_KEEP_ALWAYS` ist toter Code | — |
| B5 | P2 | `required` durch Hermes-`session_id`-Injektion ausgehebelt (`namespaces.py:218-223` vor `:225`) | — |
| B6 | P2 | Gemergtes Enum verdrängt op-spezifische Werte: `research.action` bewirbt nur `plans`/`all`, `op=update` scheitert damit | — |
| B7 | P2 | `bug_hunt_close` „friert" nichts ein: `finding`/`scan`/`verify`/`triage` arbeiten weiter, Close warnt nicht über offene Findings | — |
| B8 | P3 | Kein Typcheck: `session_id=null` → `AttributeError ... 'strip'` | — |
| B9 | P3 | Preset verdrängt `patterns` still; Framework-Filter meldet „keine Patterns" für existierende IDs | — |
| B10 | P3 | Fehlermeldungen ohne Handlungswert (`category` ohne Werteliste) | — |
| B11 | P3 | Schema-Drift über alle 13 Ops (`bug_hunt_fix` behauptet weiter „status fixed") | Drift-Tabelle im Bericht B |
| C1 | P1 | Ein unlesbares File löscht **alle** Treffer des Laufs: `grep` liefert rc=2 mit gültigem stdout, `_run_grep` gibt `None` zurück → `-F`-Fallback findet das Regex-Literal nie | Reproduziert: `grep` direkt 1 Treffer, `grep_batch` 0 |
| C2 | P1 | `code_lsp op=diagnostics` bekommt den **Projektordner** statt einer Datei → `{"status":"ok","warning":"Is a directory"}` → T001 (P0-Pattern) meldet immer „sauber" | `_run_code_intel_scan`: `kwargs["path"] = scan_path` |
| C3 | P1 | `todo_finder` liefert `findings[].text`, der Extractor liest `matches`/`match` → 0 Treffer; `search_by_error` wird ohne Pflichtparameter `error` gerufen | Live: `todo_finder` → 2 Findings, Extraktor → 0 |
| C4 | P2 | Timeout → `[]` → „Keine Treffer" (Runde-1-Restpunkt, unverändert) | — |
| C5 | P2 | Fehlender Pfad/unlesbares Verzeichnis → „Keine Treffer" | — |
| C6 | P2 | Framework-Filter greift auch bei explizitem Preset: `all` 37 von 67, `go-backend` verliert seine 5 Go-Patterns, `medusa-admin` endet leer | — |
| C7 | P2 | `regex_scan` prüft Globs nur gegen den Basename → `**/admin/**/*.tsx` trifft nie (auch für `(?`-geroutete Patterns) | — |
| C8 | P2 | `regex_batch` ohne Zeitbudget | — |
| C9 | P3 | `_interpret` akzeptiert `"null"`/`[]`/int als „ok" | — |
| C10 | P3 | `scan_path` als Einzeldatei verliert Treffer (`grep` ohne `-H`) | — |
| C11 | P3 | Colon in Dateinamen zerlegt die Trefferzeile falsch | — |
| C12 | P3 | Include-Gruppen nicht normalisiert | — |
| C13 | P3 | `FRAMEWORK_MAP`/`frameworks_required` sind tote Daten | — |
| C14 | P3 | `^print(`/`^assert `-Anker tot | — |
| C15 | P3 | Legacy `run_grep_scan` + toter Weichen-Zweig | — |

## Widerlegt (ausdrücklich geprüft, kein Befund)

- Origin-Kollision ist kein Datenfehler: `UNIQUE(hash, origin)` erlaubt zwei Zeilen.
- Zweiter `on_session_end` schreibt nicht erneut (Reset greift — außer bei Fehler, siehe A6).
- `SCOUT_MEMORY_BACKEND=off|bogus` verhält sich wie dokumentiert.
- Reindex löscht keine `scout/*`-Zeilen.
- `on_session_end` wird vom Host korrekt mit `**kwargs` aufgerufen.
- Scan-Umbau aus Runde 1 wirkt: `-E`, `-F`-Eskalation, Basisnamen-`--include`,
  Globfilter inkl. `./`-Pfade, `_raw`-Matching (Treffer hinter Spalte 400),
  keine Dateinamen-Falschtreffer, PCRE-Routing, Dedupe, 43 Patterns → 13
  grep-Läufe, exakte Parität über 159 MB, 11,7-MB-Zeile und Binaries unkritisch.

## Muster

**„ok" ohne Wirkung, an drei Stellen gleichzeitig:** `verify` meldet Erfolg und
setzt den falschen Status (B1); `analysis`/`research` versprechen Persistenz und
schreiben nichts (A1/A2); `todo_finder`/`diagnostics` melden „sauber", weil die
Antwortform nicht gelesen wird (C2/C3). Die gemeinsame Wurzel: Die Nahtstellen
zwischen Modulen sind nicht getestet — jeder Teil für sich ist grün.

## Fix-Wellen (Vorschlag)

1. **Persistenz (P1):** A1 (Session-Start im Produktivpfad), A2 (Pfad + Feldnamen),
   A3 (Domain-Hooks registrieren). Ohne diese Welle schreibt das Plugin weiter nichts.
2. **Scan-Korrektheit (P1):** C1 (rc=2 → stdout retten, nur bei echtem Syntaxfehler
   eskalieren), C2 (`diagnostics` je Datei statt Ordner), C3 (Antwortform
   `findings[].text`, `error`-Parameter mitgeben).
3. **Vertrag (P1):** B1 (Status-Übergang nur `open`/`triaged` → `verified`).
4. **P2:** A4-A6, B2-B7, C4-C8.
5. **P3:** Rest, gebündelt mit der jeweiligen Welle.

## Methodenhinweis (wichtig für Live-Proben)

Die Antworten des **laufenden** Plugins sind nicht der Repo-Stand: Der Gateway hält
importierte Module im Cache. Beim Schließen der Hunt-Session antwortete
`bug_hunt_close` mit dem Hinweis, ein längst gelöschtes Memory-Tool zu benutzen —
dieser String existiert im Repo nirgends (`search_files` → 0 Treffer). Alle Befunde
dieser Runde wurden deshalb in **Frischprozessen** (`PYTHONPATH=/home/jo/.hermes/plugins`,
eigene `SCOUT_DATA_DIR`) reproduziert, nicht über Live-Tool-Aufrufe.

## Testlücken, die die Befunde durchgelassen haben

- `test_optional_domains.py` mockt die falsche Feldform für research (A2) und
  prüft `persist_analysis()` statt den echten Session-Start (A1).
- Kein Test registriert die Hooks über `_register_hooks` und prüft, dass
  `research_hooks`/`bughunt_hooks` dabei sind (A3).
- `test_tool_contract.py` prüft `preset` über den Dispatcher (gut), aber nicht
  den Status-Übergang `fixed → verify` (B1).
- Die Pattern-Fixtures prüfen `grep_batch` direkt, nicht den Pfad
  `grep rc=2 → _run_grep → fallback` (C1) und nicht die Antwortform der
  code_intel-Tools (C2/C3).
