# Bughunt Runde 23 — code_intel 0.6.77

Session `53328dc2-565`, Scope comprehensive, Werkstatt `/home/jo/dev/plugins/code_intel`
(Commit `078c80a`, main), Live Stand identisch. Vorgänger: R19 (0.6.74); 0.6.75–0.6.77
waren gezielte Fixes ohne Hunt.

## Baseline (Frischprozess, `env -u PYTHONPATH`, Dev-Venv)

```
4281 passed, 41 skipped, 5 warnings in 108.16s
```

Proben: `~/.hermes/cache/scratch/r23/{guard_probe,index_probe,index_probe2}.py`.

## Welle 1 — Regressionen der Fixes 0.6.75–0.6.77

### R23-01 (P2) — `search`/`symbols` scannen weiter Build-Artefakte

R21-01 schloss Vite/Webpack-Output nur in `_import_graph.py` aus (ImportGraph.scan,
`_BUNDLE_FILE_RE`, `public/*/assets`). Die Suche sammelt ihre Dateien unabhängig davon:

`tools/search_extractor.py:365` — `for file_path in sorted(target.rglob(f"*{ext}"))`
ohne Exclude-Filter. `tools/symbols.py` und `todo_finder` ebenso.

Messung an einem Fixture mit 17 Dateien (7 Quellcode, 10 Build-Output):

| Op | Dateien gesehen | Treffer aus Build-Output |
|---|---|---|
| ImportGraph (Index) | 7 | 0 |
| `code_search op=search query=fooBar` | 13 | 5 von 6 Treffern |
| `code_search op=symbols` | 11 | ja |

Konkret geliefert: `app.min.js`, `public/admin/assets/chunk-DK4WIVY6-CYCbBMOO.js`,
`index-BbCrwLSf.js`, `product-create-RAFFRA25.js`, `storybook-static/main.js`.
Ein Repo mit `node_modules`/`.venv` im Scanpfad wird komplett mitgelesen —
`files_scanned` explodiert und der Deckel schneidet echten Code ab.

### R23-02 (P2) — Guard blockt `python3 -c` mit Semikolon im Programmtext

Der Guard splittet seit 0.6.75 das Rohkommando an `\|\||&&|;|\|` und strippt
Anführungszeichen **pro Segment** (`hooks.py:569-577`). Beginnt ein Segment mitten in
einem String-Literal, ist der Quote-Zustand verloren und der Programmtext wird als
Shell-Leseoperation gewertet:

```
python3 -c "import os; print('a; cat b.py')"   -> block
```

Belegt im Hunt: der eigene Probe-Aufruf wurde geblockt. Der Rework sollte genau diesen
Fall (R9A-06) freihalten; er hält nur, solange im String kein `;`, `&&` oder `|` steht.

### R23-03 (P3) — Lese-Kommandos mit Präfix umgehen den Guard

`_READ_CMD.match(seg)` prüft nur den Segmentanfang. Vor 0.6.75 war es `search` über die
ganze Zeile. Damit wieder frei: `sudo cat src/app.ts`, `time cat`, `nice -n 5 cat`,
`env FOO=1 cat`, `command cat`, `exec cat`, `{ cat src/app.py; }`.

### R23-04 (P3) — `_REDIRECT_OUT` gilt zeilenweit, nicht segmentweise

`hooks.py:560` überspringt den **gesamten** Lese-Prüfblock, sobald irgendwo ein
`cat … >` steht:

```
cat /tmp/x.log > /dev/null; head -50 src/main.ts   -> allow
cat /tmp/a.log >/dev/null && cat src/app.py        -> allow
```

### Prüfnegativ Welle 1

- Env-Stamp: keine `.coverage`/`.pytest_cache`/`.ruff_cache` mehr im Plugin-Verzeichnis
  (Werkstatt und Live), 0.6.77 hält.
- `cat README.md`, `head -20 CHANGELOG.md`, `python3 skript.py --last 30 | head -40`,
  `git status | head -20`, `pytest … | tail -3` bleiben erlaubt.
- `cat src/app.py 2>/dev/null` blockt (korrekt: `2>` ist kein Redirect-Out).
- `public/real.ts` bleibt indiziert; ausgeschlossen werden nur `public/*/assets`.
  Bewusste Grenze: `public/assets/real-source.ts` fällt mit raus — gewollt, aber
  nirgends dokumentiert.

## Welle 2 — offene R19-Reste gegenprüfen

| Punkt | Stand | Beleg |
|---|---|---|
| R19-07 Go-`references` | **erledigt** | `code_references_tool` auf `main.go:5` → `method: lsp`, `lsp_server: gopls`, `reference_count: 3`, `character: 6`. Go-Kinds via `code_document_symbols` korrekt (`struct`, `function`). Der R19-Befund war die fehlende gopls-Installation, kein Codefehler. |
| R19-08 `match_count` bei Deckel | **offen** | 8 Treffer im Fixture, `max_results=2` → `match_count: 2`, `files_scanned: 2`, `truncated: true`. `truncated` ist ehrlich, die Zahl bleibt falsch. |
| kind-Map TS | **offen** | `abstract class Base` → `kind: symbol`, `namespace MyNs` → `kind: symbol`; die abstrakte Methode `run()` fehlt ganz. `interface`/`class`/`method`/`function`/`enum` sind korrekt. |
| `git_blame ref` | **kein Befund** | `ref` ist kein Parameter, der Handler wirft `TypeError` — laut, kein stilles Ignorieren. |

Gegenprüfung (Lehre aus R19): ein erster Durchlauf meldete „TS `symbols` liefert null
Symbole" — das war ein Ausgabefeld-Fehler meiner Sonde (`symbols`, nicht `results`).
Erst nach dem Feld-Check als Befund gewertet.

## Welle 3 — Deckel- und Ausgabe-Semantik

Kein neuer Befund. Belegt am Repo selbst (294 Dateien, 17.540 Symbole):

- `code_graph op=dependency_graph` → `truncated {dropped: 288, of: 350}` **und** Inhalt.
- `code_meta op=export` → `total_symbols`/`total_files` bleiben, `symbols_by_file`
  gekürzt mit `dropped/of`.
- `code_graph op=hot_paths top_n=5` → 5 Dateien, Caller-Listen gekürzt, `caller_count` echt.
- Der frühere `cap_output`-Fall (Nutzlast komplett durch `{truncated,bytes,hint,keys}`
  ersetzt) tritt bei diesen drei Ops nicht mehr auf.
- `overview` auf Verzeichnis: `count` / `skipped_by_limit` / `count_before_truncation`
  sind seit R18-03 dokumentierte Bezugsgrößen, kein Fehler.

## Welle 4 — Handler-Proben auf den R19-P1-Schreibpfaden

| Szenario | Ergebnis |
|---|---|
| `rename` frei (`dry_run=False`) | umbenannt, Datei parst |
| `rename` auf belegten Namen (R19-01) | `❌ Rename rejected: 'gamma' already exists … Choose a name that is not yet taken`, Datei parst, keine Doppel-Definition |
| `rename` durch Symlink (R19-02) | abgelehnt, Ziel außerhalb unverändert |
| `replace_body` mit `return ((((` (R19-05) | nicht geschrieben, Datei unverändert und parsebar |
| nicht existenter Pfad | `❌ Path not found: …` |
| Verzeichnis statt Datei | `❌ Could not auto-detect language` |
| Zeile außerhalb der Datei | `❌ LSP rename returned no edits … line=99` |
| Pfad mit `\x00` | **ungefangener `ValueError: lstat: embedded null character in path`** |

### R23-07 (P3) — Nullbyte im Pfad crasht den Rename-Handler

`code_rename_tool` prüft Symlinks (`reject_symlink_target`) und Existenz, aber
`Path(path).expanduser().resolve()` läuft vor jedem Nullbyte-Check
(`lsp/tools_handler.py:548`). Alle anderen Pfadfehler liefern `fmt_err`, dieser eine
wirft durch. Betroffen ist jeder Handler, der ungeprüft `resolve()` aufruft.
