# Bughunt Runde 24 — Bericht

2026-12-03, Session `bc45ec23-a2b`, Scope comprehensive, Ziel
`/home/jo/dev/plugins/code_intel` @ 0.6.79 (Commit `157c846`).
Vorgänger: R23 (0.6.77 → 0.6.79). Hunt nach der Fixwelle, Prüfpfad aus
`bug-hunt-ivory-green/references/fixwelle-pruefen.md`.

## Prüfmatrix

| Welle | Umfang | Ergebnis |
|---|---|---|
| 1 — Diff-first | 0.6.77..HEAD, Fix-Nebenwirkungen | keine Regression, aber zwei blinde Flecken |
| 2 — offener R23-Rest | `symbols file_count 2/7` | Ursache gefunden (R24-01), kein Zählfehler |
| 3 — Scan-Schnittstelle | `iter_source_files`: Symlink, Rechte, Tiefe, Pattern | 1 Befund (R24-04) |
| 4 — Guard | Heredoc, `$()`, Backticks, `while read`, Prefixe | 2 Befunde (R24-02, R24-05) |
| 5 — Queries | alle 7 Sprachen kompiliert + Grundformen | 1 Befund (R24-03) |

Proben: `~/.hermes/cache/scratch/r24/*.py`, Logs `r24-baseline.log`,
`r24-suite1.log`.

## Befunde

| ID | Sev | Datei:Zeile | Status |
|---|---|---|---|
| R24-01 | P2 | `tools/symbol_queries.py:45` | gefixt |
| R24-02 | P2 | `hooks.py:609` | gefixt |
| R24-03 | P3 | `tools/symbol_queries.py:355` | gefixt |
| R24-04 | P3 | `_paths.py:88` | gefixt |
| R24-05 | P3 | `hooks.py:515` | gefixt |

### R24-01 — TS/JS: `const`/`let`/`var` ohne Arrow-Value waren keine Symbole (P2)

Der TypeScript-Query erfasste `lexical_declaration` ausschließlich mit
`value: (arrow_function)`. Gemessen an einer Datei mit sechs Deklarationen:

```
vorher:  [('fn','function'), ('real','function')]        # 2 von 6
nachher: [('API_URL','variable'), ('CONFIG','variable'), ('LIST','variable'),
          ('fn','function'), ('local','variable'), ('real','function')]
```

`export const API_URL = …` ist in modernen TS-Codebasen die halbe API-Fläche;
JS-Testfall (`let B`, `var C`) genauso. Das war auch die ungeklärte Ursache für
den R23-Rest „symbols meldet 2 von 7 Dateien": die fünf fehlenden Dateien
enthielten ausschließlich `export const …`.

Fix: vier zusätzliche Query-Blöcke, **bewusst nur auf Modulebene**
(`(program …)` und `(export_statement …)`), damit lokale `const` die
Symbol-Liste nicht fluten. `fn = () => …` bleibt `function` (Ausnahme in
`_classify_symbol_kind`, unabhängig von der Match-Reihenfolge).

### R24-02 — `while read … < datei` las Quellcode ungehindert (P2)

`while read l; do echo $l; done < src/app.py` gab den Dateiinhalt aus und wurde
als `allow` klassifiziert — R23 hatte das als „bewusste Grenze" notiert, was
falsch war: ohne `echo` ist es funktional `cat`, mit `echo` eine Ausgabe.

Fix: Redirect-Input auf eine Quelldatei blockt (`<` + Source-Endung im
gestrippten Segment), unabhängig vom Kommando. `wc -l < src/app.go` fällt
mit darunter; `< /tmp/notes.txt` und `< /var/log/syslog` bleiben frei.

### R24-03 — Go: `type T struct` hiess `symbol`, `type Alias = int` fehlte (P3)

`@def` saß auf `type_declaration`, die Klassifikation sah nur `type_spec`.
Nach dem Verschieben auf `type_spec` griff der struct/interface-Zweig, aber
nur bei `kind == "symbol"` — `type_spec` ist aber schon `type`. Zusätzlich ist
`type Alias = int` ein eigener Knoten (`type_alias`), der im Query fehlte.

```
vorher:  [('F','function'), ('T','symbol')]
nachher: [('F','function'), ('T','struct'), ('I','interface'), ('Alias','type')]
```

### R24-04 — `iter_source_files` folgte Symlinks aus dem Repo (P3)

Ein Link in `src/` auf eine Datei außerhalb wurde als Quelldatei gelistet und
mitgelesen. Fix: Symlinks werden aufgelöst und nur behalten, wenn das Ziel
innerhalb des Scan-Roots liegt. Links innerhalb des Repos bleiben erlaubt
(Test deckt beide Fälle).

### R24-05 — Heredoc-Text galt als Leseoperation (P3)

`cat <<'EOF' > /tmp/notes.txt\ncat src/app.py\nEOF` wurde geblockt, weil der
Heredoc-Körper an Zeilenumbrüchen zerlegt und als Shell-Zeile bewertet wurde.
Fix: `_strip_heredocs` entfernt den Körper vor der Analyse; echtes Lesen nach
einem Heredoc blockt weiterhin (Test).

## Kein Befund

- **`grep -rn "cat src/app.py" .` blockt** — korrekt: der Grep-Guard verbietet
  rekursive Scans, unabhängig vom Suchmuster. Kein False Positive.
- **`echo $(cat src/app.py)` / Backticks blocken** — Substitution wird korrekt
  als Leseoperation erkannt.
- **`ls src/app.py` bleibt frei** — kein Lese-Kommando.
- **`iter_source_files`-Pattern:** `*.py` ist rekursiv (fnmatch über Pfade),
  `src/*.py` nicht. Verhält sich wie vorher `rglob`, keine Regression.
- **chmod-0-Dateien** werden gelistet; der Lesefehler wird vom Extractor
  geschluckt, kein Crash.

## Ergebnis

- Suite: **4334 passed, 41 skipped, 0 failed** (Baseline 4308, +26 neue Tests).
- Gates: alle 15 Pre-Commit-Checks, Coverage 91 %, Schema-Budget 4.900 Tokens.
- Release **0.6.80**, Commit `3a8c46d`, Tag `v0.6.80`, live deployed.
- Live-Anker im Frischprozess gegen `~/.hermes/plugins`:
  ```
  a.ts   [('API_URL','variable'), ('fn','function')]
  m.go   [('T','struct')]
  while-read  -> block
  heredoc     -> allow
  ```

## Offen für Runde 25

- TS: `export default class X` und `declare module` nicht geprüft.
- Python-Klasse mit `__slots__`/Dataclass-Feldern als Symbole?
- `git_blame ref` (P4, seit R23 offen).
