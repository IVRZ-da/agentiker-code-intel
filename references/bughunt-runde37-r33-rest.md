# Runde 37 — R33-Rest gegen 0.6.98 gemessen

Messebene: Frischprozess, `PYTHONPATH=/home/jo/dev/plugins`, JSON-Modus ueber `_fmt.set_output_mode('json')`.
Artefakte: `~/.hermes/cache/scratch/r37/probe1..5.py`, `r33-rest-part*.jsonl`, `r33-rest.csv`.

## Bilanz

- 32 Store-Findings der Session `be2cefab-111` (R33) nachgemessen: **28 halten, 4 offen**.
- Alle 13 P3 und 18 P2 wurden nicht ueber den Bericht, sondern ueber den Live-Aufruf geprueft.

## Offen (4)

- **R33-B3 rename-Suchwurzel target.parent** — `pkgb_gefunden=False keys=['status', 'dry_run', 'new_name', 'files_affected', 'total_edits', 'preview', 'lsp_server', 'hint']`
- **R33-A9 workspace_symbols query int** — `query=True exc=AttributeError: 'bool' object has no attribute 'lower' keys=None`
- **R33-C1 FIFO als zu gross diagnostiziert** — `text='{\n  "status": "error",\n  "error": "/home/jo/.hermes/cache/scratch/r37/fx2/pipe.py is 0.0 MB — over MAX_FILE_BYTES (5 MB). Nothing was parsed; this is NOT an empty file.",\n`
- **R33-C11 dependency_graph kuerzt still** — `kein JSON im json_mode; erste Zeile='graph LR'`

## Zwei Messfehler, die als Befund getarnt waren

- `git_blame` liefert `blamed_lines` als ZAHL und `lines` als Liste. `len(blamed_lines)` wirft den
  TypeError, den R33-B5 beschrieb — der Fix haelt, das Kriterium war falsch.
- `rules_file` erwartet YAML (kein JSON). Mit YAML-Datei funktioniert der Pfad; der JSON-Versuch
  scheiterte an der nicht existierenden Datei.

## Nebenbefunde (neu, in R37)

- `type_hierarchy line=N` liefert im JSON-Modus reinen Text (`Supertypes …`), kein JSON.
- `dependency_risk`: `import_edges` korrekt (204), aber `import_complexity: null`.
- `batch_refactor`-Preview zeigt `new: "$A = $B + 1"` (Template statt Ergebnis `q = 1 + 1`).
- `batch_refactor` bei Schreibfehler: `status=error`, Ursache (Permission denied) nur im Log.
- `overview` auf FIFO: "0.0 MB — over MAX_FILE_BYTES (5 MB)" (R33-C1, unveraendert).
- `definition` auf FIFO: `status: ok`; `hover` auf FIFO: "Path not found".
