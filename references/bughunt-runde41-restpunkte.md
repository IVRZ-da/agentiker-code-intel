# R41-Restpunkte — Repro vor dem Fix (Stand 0.6.108)

Gemessen im Runtime-Interpreter (`/home/jo/.hermes/installs/…/65e9e287…/venv/bin/python3`),
Skripte `rest_probe.py`, `rest_probe2.py`, `rest_probe4.py` unter `scratch/r41/`.

## REPRO-A11 — `code_migration` mit Dateipfad ist ein stiller Null-Lauf

`code_migration_tool(path="one.py", rules=[...])` → `{"status": "ok", "total_matches": 0}`.
Ursache: `target` wird ohne Typ-Pruefung genommen, `target.rglob(file_glob)` ist bei einer
Datei leer, die Antwort bleibt "ok". Fix: `not target.is_dir()` → `fmt_err` mit Hinweis auf
`code_batch_refactor`.

## REPRO-A12 — `code_insert_after` sammelt Umbruchzeichen

Mit `dry_run=False` (Default der Tool-Funktion ist `dry_run=True`, deshalb zaehlte die
erste Messung nichts):

| Fall | newline | Ergebnis |
|---|---|---|
| Datei endet mit `\n` | True | `'def a():\n    pass\nZED = 1\n\n'` — Leerzeile am Dateiende |
| Tail `Z = 9` vorhanden | True | `'…pass\nZED = 1\n\n\nZ = 9\n'` — zwei Leerzeilen vor dem Tail |
| Datei ohne `\n` | False | `'…pass\nZED = 1'` — Datei endet ohne Umbruch |

Ursache: `text_block = nl + block + (nl if newline else "")` haengte den Umbruch blind an,
der vorhandene Tail-Umbruch blieb stehen. Fix: Tail wird bestimmt (`_tail`), fuehrende
Umbruch-/Whitespace-Zeichen werden entfernt (`_rest`), und der Block bekommt genau dann
`nl + nl`, wenn Inhalt folgt, sonst einen Umbruch. `new_content` endet auf `_rest`.

## REPRO-C07-Kurzname — behoben (0.6.108)

`_scan_subtypes_in_project("ns.Root", …)` fand `Root` nicht; Vergleich jetzt zusaetzlich
ueber das letzte Namenssegment.

## REPRO-C07-Wurzel — NICHT reproduzierbar

Behauptung war, die Scan-Wurzel `target.parent` finde Unterordner nicht. Probe: Projekt
`proj/` mit `pyproject.toml`, Basis `proj/src/base.py`, Sub `proj/src/deep/sub.py` →
`subtypes = ['Sub']`. `rglob` laeuft rekursiv ab `src/`, der Unterordner wird gefunden.
Kein Fix; im Bericht als widerlegt vermerkt.

## REPRO-D02 — Fallback-Query ist toter Code

`_SYMBOL_QUERIES` hat Eintraege fuer python, javascript, typescript, tsx, go, rust, java.
Der Fallback-Text mischt `function_definition`/`class_definition` (Python) mit
`function_declaration`/`class_declaration` (C-artig) in einem Query; so kompiliert er fuer
keine Grammatik. Erreichbar waere er nur fuer Sprachen ohne Eintrag — und fuer ruby/c/cpp
ist `_get_language()` `None`, die Funktion verlaesst vorher. Ergebnis: der Zweig konnte nie
ein Ergebnis liefern. Fix: Zweig entfernt, `None` mit debug-Log statt Mischtext.

## REPRO-CHAR — `character: null` im type_hierarchy-Payload

`lsp/tools_core.py:932` gab das Argument `character` aus; intern rechnet die Funktion
laengst eine Spalte. Fix: `character if character is not None else resolve_character(...)`.
