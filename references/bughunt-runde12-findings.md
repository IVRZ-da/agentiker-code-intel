# Bughunt Runde 12 — Findings (t5)

Datum: 2026-12-02
Session: `79ca560e-df4` (Store), Belege in
`references/bughunt-runde12-{baseline,regression,schema,proben,gates}.md`.

## Übersicht

| ID | Sev | Titel | Datei:Zeile |
|---|---|---|---|
| R12-01 | P2 | `dependency_graph` bricht den JSON-Vertrag im Default-Pfad | tools/graph_analysis.py:188 |
| R12-02 | P2 | symbolbasierte Graph-Abfrage bei 5 von 6 Ops kaputt | tools/op_meta.py + symbols_extractor.py:309 |
| R12-03 | P3 | `kind`-Enum nicht durchgesetzt -> falsche Diagnose „Datei leer" | namespaces.py (Dispatch) |
| R12-04 | P3 | Typfehler leaken Python-Interna als Fehlertext | namespaces.py:652 |
| R12-05 | P3 | LSP-Heartbeat pingt `documentLink`, pylsp loggt Tracebacks | lsp/bridge/server.py:677 |
| R12-06 | P3 | Pre-Commit `--dry-run` meldet Erfolg für nicht gelaufene Checks | .githooks/pre-commit:972 |
| R12-07 | INFO | Leerer Pflichtparameter = fehlend und übergeben zugleich | namespaces.py:614 |
| R12-08 | INFO | Negative `line`/`limit` still als ganze Datei interpretiert | tools/git.py |

Dazu: die vier offenen Store-Einträge aus Runde 11 (R11-10/11/12/13) sind auf
`verified` gezogen — die Fixes halten der Nachmessung stand.

## Root Causes

### R12-01 — Ausgabe-Modus vs. Op-Parameter

R10-13 hat `_op_owns_format()` eingeführt: deklariert eine Op selbst einen
Parameter `format`, gewinnt die Op gegen den Ausgabe-Modus. `dependency_graph`
deklariert `format` mit Default `"mermaid"`. Folge: Der Handler liefert Text,
`json_mode()` gilt weiter, `_add_ignored()` kann nichts anhängen (kein JSON) und
`_ensure_status()` fasst nur JSON an. Der Vertrag „jede Antwort hat `status`"
gilt für 69 von 70 Ops.

Fix: Im Dispatcher nach dem Handler prüfen — wenn `json_mode()` aktiv ist und
das Ergebnis kein JSON-Objekt, in einen Envelope wrappen
(`{"status": "ok", "format": <erkannt>, "text": …}`). Panel-Modus bleibt
unangetastet, weil dort der Nutzer Text ausdrücklich angefordert hat
(`mode_flag` gesetzt).

### R12-02 — zwei Ursachen, ein Symptom

1. `op_meta`-Zeilen für `callers`, `callees`, `blast_radius`: `required=("path","line")`,
   `symbol` fehlt in `optional`. Der Dispatcher bricht ab, bevor ein Handler läuft.
2. `call_hierarchy` und `diagram_symbol` nehmen `symbol` an, rufen
   `resolve_symbol_position()`, das eine **Datei** verlangt (`target.is_file()`).
   Mit dem Projektverzeichnis — dem normalen `path` dieser Ops — scheitert es.

Fix: (a) `required=("path",)`, `optional` um `symbol` erweitern, `line` optional;
(b) `resolve_symbol_position()` um Projektpfad erweitern — ist `target` ein
Verzeichnis, Symbol über den Symbol-Index des Baums suchen; (c) die Handler
nutzen `line` weiter, wenn es gesetzt ist, sonst `symbol`. Ein Schema-Text ändert
sich dabei **nicht** — wichtig, weil das Token-Budget bei 4.899/4.900 liegt.

### R12-03 — Enum nur deklariert, nie geprüft

`build_tool_specs()` baut die Enum-Werte aus den Legacy-Schemas zusammen, der
Dispatcher validiert nur `op`. Fix: generische Enum-Prüfung vor dem
Handler-Aufruf gegen die Properties des **Ziel-Ops** (nicht der Gruppe, sonst
kollidieren `direction`/`format`). Fehlermeldung nennt die gültigen Werte —
kein Schema-Text, kein Budget-Verbrauch.

### R12-04 — catch-all reicht str(exc) durch

`namespaces.py:652`: `except Exception as exc: return _error(f"… op '{op}' failed: {exc}")`.
Fix: `TypeError`/`AttributeError` getrennt behandeln und eine Meldung mit
Feldnamen bauen; unbekannte Exceptions behalten den bisherigen Text, damit
nichts verloren geht.

### R12-05 — Heartbeat-Methode

`_send_heartbeat()` nutzt `textDocument/documentLink` mit leerer URI. pylsp
kennt die Methode nicht (-32601) und schreibt pro Ping einen Traceback.
Fix: Lebenszeichen über `self._process.poll()` prüfen (kein RPC, kein Log) und
nur dann einen RPC senden, wenn die Capabilities eine billige Methode anbieten.

### R12-06 — Dry-Run-Kurzschluss

`only_docs = not has_any(staged, ".py")` ist bei leerem Index `True`. Fix: Im
`dry_run`-Fall ohne staged Dateien die Python-Dateien aus `HEAD` ableiten
(`git ls-tree -r --name-only HEAD`) oder die Ausgabe ehrlich als „N von 14
Checks" kennzeichnen.

### R12-07 / R12-08 — Kosmetik

- `got`-Liste ohne Schlüssel, deren Wert `None`/`""` ist.
- Negative `line`/`limit` entweder ablehnen oder auf 0 normalisieren und im
  Payload vermerken.

## Fix-Paket für t6

Reihenfolge nach Risiko: R12-01 (Envelope), R12-03 (Enum), R12-04 (Fehlertext),
R12-07 (Text) sind lokal im Dispatcher. R12-02 berührt `op_meta` +
`resolve_symbol_position` + drei Handler. R12-05 isoliert im LSP-Bridge.
R12-06 im Hook. R12-08 im Git-Tool.

Je Fix ein Regressionstest. Budget-Auflage: kein Schema-Text wächst.
