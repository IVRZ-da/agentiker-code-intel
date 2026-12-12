# Bughunt Runde 44 — code_intel 0.6.118

Datum: 2026-12-11 · HEAD `26c3d13` · VERSION 0.6.118 · Session `8d2d67f1-028`
Projekt: `/home/jo/dev/plugins/code_intel` · Basis der Vorrunde: `v0.6.114`

Vier Referenzdateien gehören zu dieser Runde:
`bughunt-runde44.md` (dieser Bericht) · `bughunt-runde44-diff.md` (Fixwellen-Audit)
`bughunt-runde44-laneA.md` (Schreibpfade) · `-laneB.md` (Regression) ·
`-laneC.md` (Grenzargumente). Rohlogs und Probeskripte:
`~/.hermes/cache/scratch/r44-code-intel/{,laneA,laneB,laneC}`.

## Messbasis

| Messung | Ergebnis |
|---|---|
| Baseline `pytest tests/ -q --no-cov` (Dev-venv 3.13.5) | **5055 passed, 40 skipped, 0 failed**, 140 s (R43: 4999) |
| Op-Screening `debug_all_ops --mode both` | 70 Ops: **66 ok, 4 error**, alle vier aus der bekannten Legit-Liste (`implementations`, `linked_editing` = JSON-RPC -32601; `call_hierarchy`/`dependency_graph` mit schema-fremdem Wert) |
| Query-Smoke (Skill-Kopie) | Exit 1, **5 rote Literale**, alle klassifiziert: 4 Test-Fixtures + 1 Regex, kein Produktivfehler |
| Frischprozess-Harness | `env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins`, `code_intel.__file__` im Repo bestätigt (nicht `~/.hermes/plugins`) |

Neu gegenüber R43: `code_lsp.completion` ist im Screening **grün** (R43 rot) — der
Welle-2-Fix hält im echten Pfad.

## P1 — still falsch, Codebruch oder Turn-Blocker

Alle drei im Hauptprozess nachgestellt (`../scratch/r44-code-intel/verifiziert.md`).

### R44-01 `code_batch_refactor` Text-Fallback schreibt ohne Syntax-Gate
`tools/batch.py:1094-1127`. Das Gate aus Welle 1 sitzt **nur** im ast-grep-Zweig
(:955-999). Der Fallback (`re.sub`) schreibt ungeprüft. Gemessen mit
`pattern=r"return (\w+)"`, `rewrite=r"return ((\1)"` (der Capture im Rewrite
erzwingt den Fallback):
`status ok`, `files_changed 3`, danach 3/3 Dateien `return ((x) + 1`, `compile`
SYNTAX-ERR. Gegenprobe im ast-grep-Zweig: `status partial`, `files_restored 3`, 0 kaputt.
Das ast-grep-**CLI** ist keine deklarierte Dependency (`ast-grep-py` schon). Auf
diesem Host liegt `/usr/bin/ast-grep`, der Fallback wird aber schon durch eine
fehlende Sprachangabe, ein Regex-Capture im Rewrite (`$1`) oder ein `\$`
erzwungen — und in einer Runtime ohne die Plugin-`python_dependencies` ist er der
einzige Pfad. Lane A/B trafen ihn ohne Zutun.
Von Lane A (A1) und Lane B (B1) unabhängig gefunden.

### R44-02 `code_insert_after` rückt bereits eingerückten Code doppelt ein
`tools/ast_edit_tools/insert.py:80-81` + `base.py:329-336` (`_indent_block`).
Übergibt der Aufrufer `code` mit der nötigen Einrückung (4 Spaces), wird die
Symbol-Einrückung nochmals davorgesetzt: `def b` landet mit 8 Spaces **im Rumpf von `a``.
`status ok`, `success true`, `compile OK` — syntaktisch gültig, semantisch falsch,
keine Warnung. Code ab Spalte 0 ist korrekt; der Docstring behauptet das Gegenteil
der Implementierung.

### R44-03 FIFO blockiert Lese-Ops unbegrenzt
`lsp/extra/completion.py:183` (`target.read_bytes()` in `_ast_code_lens`), :404
(`folding_range`), `lsp/extra/tokens.py:28` (`document_links`),
`lsp/tools_handler.py:311` (`workspace_symbols`), `_import_graph.py:176` (damit
`index`, `dependency_graph`, `cycle_detector`, `hot_paths`, `dependency_risk`,
`impact`, `blast_radius`). Nachgestellt: `_limits.file_problem(fifo)` liefert
korrekt `not_regular`, `_ast_code_lens(fifo)` hängt bis `timeout` (rc=124 nach 10 s).
Live gibt es keinen Timeout — der Turn blockiert. `file_problem()` existiert und
wird an keiner dieser Stellen benutzt; `pool.py:98` erkennt „not a regular file"
und delegiert genau dorthin.

## P2 — sichtbar falsch

| ID | Befund | Ort |
|---|---|---|
| R44-04 | `safe_delete`- und `refactor`/`migration`-Dry-Run ohne Gate und ohne Zieltext — der Dry-Run ist keine Vorschau des Apply | `safe_delete.py`, `pattern.py`, `migration.py` |
| R44-05 | verschachtelte Treffer: 2/2 gemeldet, 1 angewendet | `tools/pattern.py` |
| R44-06 | `batch_refactor` auf latin-1: `status ok` mit leerer Änderungsliste (stille Null) | `tools/batch.py` |
| R44-07 | rename-Gegenprobe filtert nur `from alpha import X` → 4 falsche `missing_files` (`import pkg.alpha as a`, `from pkg.alpha import other`, `pkg.alpha.other()`, `LABEL = "alpha"`) blockieren das Rename | `lsp/tools_handler.py` |
| R44-08 | `completion`/`folding_range`: 15-s-Server-Timeout sieht aus wie „nichts vorzuschlagen"; `bridge.last_failure()` ignoriert | `lsp/extra/completion.py` |
| R44-09 | `\$`-Escape nicht umgesetzt: `refactor` schreibt den Backslash mit, `batch_refactor` stirbt mit `IndexError: unknown group name` | `tools/pattern.py` |
| R44-10 | Gate prüft nur das Ergebnis — in bereits kaputter Datei wird jeder unschuldige Rewrite abgelehnt (`base.py:390-403` hat die richtige Regel) | `_write_gate.py` |
| R44-11 | 105 Integrationstests decken keinen R43-Schreibpfad ab (`_write_gate.py`, `pattern.py:86-232`, `batch.py:768-1201` = 0 %), 101/105 ohne Language-Server | `tests/` |
| R44-12 | unlesbare/nicht-reguläre Datei → LSP-Ops `ok` + leere Liste mit falscher Ursache („Unsupported language") | `lsp/tools_handler.py:311` |
| R44-13 | Negativ-Guard deckt 2 von 12 Deckelfeldern → stille Nullläufe (`duplicates max_files=0`, `search_by_error max_files=-1`, `max_findings=0`, `graph_query top_n=0`) | `_guards.py` |
| R44-14 | `git_blame line=173` bei 172 Zeilen → `ok` mit `context_end 197` (git_blame ist bewusst nicht line-geguardet) | `tools/blame.py` |

## P3 — 40 Einzelbefunde, vier Sammelposten

R44-15 Lane A (13) · R44-16 Lane B (8) · R44-17 Lane C (14) · R44-18
Diff-Audit (5). Details in den jeweiligen Referenzdateien.

## BELEGT GRÜN — gehalten unter einer Bedingung, die der Fix-Test nicht abdeckt

Die gesamte Kodierungsachse (latin-1 + Cookie, BOM an erster und letzter Position,
UTF-8-Umlaute, byte-genau), CRLF über alle Ops, Dekorator-/Kommentar-Bindung bei
insert/safe_delete/move, Gate + Rollback für `refactor`/`batch` (ast-grep-Zweig)/
`migration`/`replace_body`/`insert`/`move`/`safe_delete` inklusive TS/JS und
gemischtem Erfolg, Symlink/`source == target`/Verzeichnis/missing guards, Dry-Run-
Parität bei `replace_body` (`would_write` == Datei), Rename über pylsp über zwei
Dateien mit CRLF+BOM, `format` über ruff, FIFO-Guard in `code_explain` (0 s,
auch via `overview`/`metrics`), `.mjs` vollwertig, `line`-Bounds über 15 Ops,
Batch-Envelope, `symbol_count`, `files_scanned`, `collect_floor` (5095→0, 5084→1),
`impact`-Fallback mit ehrlicher `depth_note`, `cap_output`-Label `<root>{}`.

## WIDERLEGT — Verdacht aus dem Code-Lesen, durch Messung entkräftet

- **„`git_blame line > EOF` wird generell geklemmt"** — nur knapp hinter EOF
  (line=173); `line=99999` endet mit `error "Datei _guards.py hat nur 172 Zeilen"`
  von git selbst. Befund auf R44-14 verengt.
- **„`blast_radius depth=0` urteilt LOW/unused"** — in der Nachstellung `risk MEDIUM`
  mit `direct_callers 3` und `depth_note "depth 0: nur direkte Aufrufer — der
  transitive Anteil wurde nicht ausgewertet"`. Urteil und Note sind ehrlich; der Fall
  „unused" braucht ein Symbol ohne Aufrufer. Nicht als Befund geführt.
- **„`encode_for_gate → None` führt zu stillem Datenverlust"** — gemessen bleibt die
  Datei byte-identisch, `write_source` wirft `UnicodeEncodeError`. Bleibt P3
  (Meldungsqualität).
- **„externe `language` führt zu falschem Rollback im Batch-Gate"** — in der
  Nachstellung nicht erreichbar (`files_changed 1`, keine Fremddatei angefasst).
- **11 weitere Verdachte aus Lane A** (u. a. Symlink-Ziel, source==target,
  Verzeichnis-als-Pfad, dry_run-Parität, Move-Ziel existiert) hielten der Messung
  stand — Einzelheiten im Abschnitt WIDERLEGT der Lane-A-Datei.

## Empfehlung für Runde 45 (Fixwellen)

| Welle | Inhalt | Warum zuerst |
|---|---|---|
| 1 | R44-01 Fallback-Gate · R44-02 Einrückung · R44-03 FIFO-Guard an den 5 Stellen | P1, alle drei im Hauptprozess belegt; R44-01 ist der Normalfall (kein ast-grep-CLI) |
| 2 | R44-07 rename-Gegenprobe · R44-08 LSP-Timeout · R44-09 `\$` · R44-10 Gate-Ausgangszustand · R44-04 Dry-Run-Gate | blockieren reale Arbeitsabläufe (Rename, Escape, Dry-Run als Vorschau) |
| 3 | R44-13 Deckelfelder · R44-14 blame-Clamp · R44-06 latin-1 stille Null · R44-11 Integrationstests auf die Schreibpfade | Ehrlichkeits-Verträge + Testabdeckung, die den nächsten Hunt billiger macht |
| 4 | R44-15/16/17/18 (40 P3) | Sammelposten wie in R43 |

Lehre dieser Runde: R43 hatte das Syntax-Gate als P2-11 „gefixt" und mit fünf Tests
belegt — die Tests fahren aber nur den ast-grep-Zweig. Das ist derselbe Fehlertyp wie
eine Fake-Bridge: grün, ohne den geänderten Pfad zu berühren. Für Welle 1 in R45
gehört zu jedem Gate-Test ein Fall mit `CODE_INTEL_NO_AST_GREP=1`.

## Umsetzungsstand

| Welle | Version | Behoben |
|---|---|---|
| 1 | 0.6.119 | R44-01 (Fallback-Gate), R44-02 (insert-Einrückung), R44-03 (FIFO-Guard, 5 Stellen) |
| 2 | 0.6.120 | R44-10 (Gate-Ausgangszustand), R44-09 (`\$`-Escape), R44-07 (rename-Gegenprobe), R44-08 (LSP-Timeout) |
| 3 | 0.6.121 | R44-13 (Deckelfelder), R44-14 (blame-Clamp), R44-06 (Fallback-Vorschau; zweite Haelfte widerlegt) |
| 4 | 0.6.122 | R44-04 (Dry-Run-Gate), R44-13b (`max_findings=0`), R44-11 (Integrationstests der Schreibpfade) |

Offen: R44-04 (Dry-Run-Gate für `safe_delete`/`refactor`/`migration` — eigener Umbau),
R44-05 (verschachtelte Treffer), R44-06 (latin-1 stille Null), R44-11 (Integrationstests
auf die Schreibpfade), R44-12/13/14 (LSP stille Null, Deckelfelder, blame-Clamp) und die
vier P3-Sammelposten.

## Offen

- Lane C lief in ihr Iterationslimit (200 Calls) und meldet sich als truncated; der
  Bericht ist vollständig geschrieben, die Fixwellen-Zuordnung der 14 P3 ist es nicht.
  Vor Welle 4 nachziehen.
- Die 34 offenen Findings der R43-Session `296af1a0-6e8` stehen im Store weiter auf
  `open`, obwohl 0.6.115–0.6.118 sie abgearbeitet haben — Triage nachziehen, sonst
  zählt der nächste Hunt sie als Altlast.
