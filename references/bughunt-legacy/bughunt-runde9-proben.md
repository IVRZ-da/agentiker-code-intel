# R9 Live-Proben (Frischprozess, SCOUT_DATA_DIR isoliert)

Harness: `probe.py`, `probe2.py`, `probe3.py`, `probe4.py` in diesem Verzeichnis.
Alle Aufrufe über den echten Dispatcher (`namespaces.build_dispatcher` + `shared.tool_registry.collect`),
nicht über das Gateway — dort sind Plugin-Module gecacht.

PROBE 01 — Dispatcher-Grenzen (52 Aufrufe, 0 Ausnahmen): leerer/`None`/numerischer/unbekannter `op`,
fehlende Pflichtfelder, falscher Typ, fremder Parameter, `format=unfug`. Alle liefern
`status=error` mit `message` + `error`, keine Tracebacks. Kein Befund.

PROBE 02 — Session-Pfad-Sicherheit: `delete` lehnt `../../etc/passwd`, `/etc/passwd` und einen
Symlink im Session-Verzeichnis ab (Ziel bleibt unberührt); unlesbare Session-Datei wird gelöscht
(`deleted: true`, Grund im Feld `reason`); `history` meldet sie vorher als unlesbar. Kein Befund —
die Welle-4-Fixes halten.

PROBE 03 — Finding-Identität: gleicher Titel + gleiche Datei + gleiche Zeile → zweiter Aufruf
`created: false`, `duplicate: true`, `total_findings` bleibt. Die frühere stille Verwerfung von
Dubletten (Runde 8) ist damit erledigt. Kein Befund.

PROBE 04 — Nebenläufigkeit: 4 Prozesse × 20 Findings auf dieselbe Session → 80 von 80 angekommen
(`_merge_findings` + `_session_lock`), Total 81 = 1 Bestand + 80. Kein Befund.

PROBE 05 — Export-Ziel: `output` außerhalb des Export-Verzeichnisses (absolut, `../`, Symlink nach
draußen) wird abgelehnt, Ziel bleibt unverändert. Kein Befund.

PROBE 06 — Befund: `history` mit negativem `limit` liefert `count: -5` bei 0 Sessions.
Reproducer: `bughunt(op="history", limit=-5)`. Ursache `bughunt/tools/history.py:32`
(`limit = min(args.get("limit", 10), 50)` ohne Untergrenze) und `:45` (`min(len(sessions), limit)`).
Severity P3.

PROBE 07 — Befund: Findings lassen sich in eine bereits geschlossene Session schreiben; die Session
bleibt `status: closed`, der Report zeigt dann `status: closed` mit offenen Findings.
Reproducer: `start` → `close` → `finding` → `report` (open_findings 1, status closed). Severity P3.

PROBE 08 — Befund: `bughunt(op="start", project=...)` validiert den Projektpfad nicht — weder ein
nicht existierender Pfad noch ein Pfad mit Nullbyte werden abgelehnt, die Session wird angelegt.
Severity P4 (Label, kein Scan).

PROBE 09 — Befund: Framework-Erkennung schlägt auf dem eigenen Repo fehl: `detect_frameworks`
meldet `backend: fastapi` mit `confidence: high`, Evidenz sind **String-Vorkommen** in
`tests/test_performance.py`, `tests/test_framework_detector.py` und `shared/detectors/catalog.py`
(`"from fastapi import"` als Testdaten bzw. Detektor-Tabelle). Folge: `scan` wählt das
fastapi-Pattern-Set (`framework_warning: "1 Patterns aktiv für erkannten Stack"`).
Reproducer: `detect_frameworks("/home/jo/dev/plugins/scout")`. Severity P2.

PROBE 10 — Befund: `scan`-Antwort widerspricht sich in der Beschriftung: bei vollständig
automatischem Erfolg steht `manual_scan_instructions: ["✅ S002 … 2 Treffer automatisch erfasst"]`
und `instruction: "… Manuelle Scans: 1 offen."` — gleichzeitig „manuell nötig" und „✅ erfasst".
Severity P4.

PROBE 11 — Befund: Kontext-Banner (pre_llm_call) empfiehlt `bug_hunt_list()` ohne `session_id`,
das Schema verlangt `session_id` (`bug_hunt_list.req = ['session_id']`) → der Vorschlag läuft in
`list: Pflichtparameter fehlt: session_id`. Quelle `bughunt/bughunt_hooks.py:92`. Severity P4.

PROBE 12 — `triage` mit unbekannten `finding_ids` antwortet `status: ok, updated: 0` (kein Hinweis,
dass nichts getroffen wurde), während `verify`/`fix` bei unbekannter ID sauber `error` melden.
Severity P4 (Konsistenz).

## Nachträge aus der Detektor-Prüfung (probe5.py)

PROBE 13 — Minimal-Reproducer zum Framework-Fehlbefund: ein Projekt mit ausschließlich
`tests/test_x.py` = `example = 'from fastapi import FastAPI'` und `main.py` = `print('hello')`
meldet `backend: ["fastapi"]`. Marker-Quelle `shared/detectors/catalog.py:84`
(`("**/*.py", "from fastapi import", "high")`), Datei-Auswahl `shared/detectors/base.py:142`
(`_FileIndex._ignored` kennt nur `node_modules/.git/__pycache__/venv/dist/build/...`, kein
`tests/`, kein `data/`), Treffer-Prüfung ist Substring im Datei-Inhalt (auch String-Literal).

PROBE 14 — Kaputtes `package.json` (`{ kaputt`) führt zu `frameworks: {}` und `errors: []`.
Der Parser-Fehler geht nur auf stderr (`Fehler beim Parsen von package.json: ...`), nicht in die
Antwort. Ein Projekt mit unlesbarem Manifest sieht damit aus wie ein Projekt ohne Dependencies.
Severity P3 (stiller Teilausfall bei `detect_frameworks`/`analysis_dependency_risk`).

PROBE 15 — `DependencyVersionScanner.scan("…str…")` wirft
`TypeError: unsupported operand type(s) for /: 'str' and 'str'`; die Docstring-Nutzung übergibt
`Path`, interne Aufrufer ebenfalls. Kein Produktionspfad betroffen → NIT.

PROBE 16 — Kein Cache-Befund: `detect_frameworks` liefert nach dem Hinzufügen einer
`package.json` im selben Verzeichnis sofort das neue Ergebnis (kein veralteter Cache).
Symlink-Schleife im Projektverzeichnis bricht die Erkennung nicht ab.
