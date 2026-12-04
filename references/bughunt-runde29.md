# Bughunt Runde 29 — code_intel 0.6.86

Datum: 2026-12-04 · Werkstatt: `/home/jo/dev/plugins/code_intel` @ `7b47926` · Hunt-Session `9303dcd5-ad5`

## Ausgangslage

| Punkt | Wert |
|---|---|
| Version | 0.6.86 (Fixwelle Runde 28 deployt, Tag gesetzt) |
| Baseline-Suite (Dev-venv, PYTHONPATH unset) | 4435 passed, 41 skipped — nur mit `TMPDIR=/dev/shm/r29tmp`, siehe R29-06 |
| Screening `scripts/debug_all_ops.py --mode both` | 70 Ops: 68 ok, 2 error, 1 semantisch |
| Fixwelle-Audit (`git diff 71cfc99..7b47926`) | 10 Quelldateien, 862 Insertions; alle 9 Fixes sitzen am deklarierten Ort |

Die zwei roten Screening-Ops (`code_lsp.implementations`, `code_lsp.linked_editing`) sind
dieselben legitimen Leerantworten wie in Runde 28 (Python hat keine Linked-Editing-Ranges;
Fixture ohne Implementierungen) — kein Befund. `completion` meldet `character: null` als
semantisch auffaellig; das Feld ist optional, ebenfalls kein Befund.

## Methode dieser Runde

Erstmals systematisch **Vertragsprobe**: aus dem *ausgelieferten* Schema jeder Gruppe wurde
für jede (Op, Feld)-Kombination ein Aufruf gebaut (1155 Faelle) und durch den echten
Dispatcher geschickt. Ergebnis:

| Ergebnis | Fälle | Deutung |
|---|---|---|
| accepted | 122 | Feld gehoert zur Op |
| ignored | 170 | Feld wird verworfen, **aber** `ignored_fields` + `hint` nennen es |
| rejected-unknown | 382 | Op lehnt Feld ab (per-Op-Validierung) |
| error-other | 465 | meist mein unvollstaendiger Basis-Aufruf, kein Befund |

Wichtig: Die 170 „ignored"-Faelle sind **kein** Befund. Der Dispatcher legt zu jedem
verworfenen Feld `ignored_fields` und `hint: "this op does not read: <feld>"` in die Antwort;
der Aufrufer kann das sehen. Genau diese Transparenz fehlte in Runde 28 bei `impact`
(dort war die Antwort zusaetzlich inhaltlich falsch). Die Gruppenvalidierung selbst ist
allerdings uneinheitlich: `code_git`/`code_review`/`code_edit` lehnen fremde Felder ab,
`code_search`/`code_graph`/`code_meta` nehmen sie an und verwerfen sie mit Hinweis.

## Befunde

### R29-01 (P3) — `tests_for_symbol`: `symbol` beworben, aber nur `line` zaehlt

`code_review` bewirbt im Gruppenschema `symbol`. Die Op verlangt `line`:

```
code_review op=tests_for_symbol path=mod.py symbol=main
→ status error: "op 'tests_for_symbol' requires line (got: path, symbol; unbekannt: symbol)"
```

Mit `line` **und** `symbol` kommt `status ok` und `ignored_fields: ["symbol"]` zurueck —
dasselbe Feld ist also einmal „unbekannt", einmal still verworfen. Die natuerliche Frage
(„welche Tests decken Symbol X?") braucht damit immer einen Zwischenschritt ueber
`code_search op=symbols`. R28-04 hat genau das fuer `impact` gefixt (`symbol` → `locate_symbol`);
`tests_for_symbol` ist der verbliebene Zwilling.

### R29-02 (P3) — Verzeichnis als `path`: rohe OSError und eine Falschaussage

```
code_git op=git_log_symbol path=<verzeichnis> line=3
→ status error: "op 'git_log_symbol' failed: [Errno 21] Is a directory: '/…/r29fix-…'"

code_git op=timeline     path=<verzeichnis> line=3
→ status error: "Not in a git repository"
```

Das Verzeichnis **ist** ein Git-Repo (`git_diff_file` und `merge_conflict_finder` arbeiten
dort im selben Lauf). `git_log_symbol` leakt den OSError, `timeline` behauptet etwas Falsches.
Beide Ops haben `path` + `line` als Pflicht und koennten vor dem Git-Aufruf pruefen, ob `path`
eine Datei ist, und das sagen („pass a file, not a directory").

### R29-03 (P3) — `code_lsp op=diagnostics` auf einem Verzeichnis: `status: ok` + Errno im Warning

```
{"path": "/…/r29fix-…", "method": "fallback",
 "warning": "[Errno 21] Is a directory: '/…/r29fix-…'", "status": "ok"}
```

Kein Diagnose-Ergebnis, aber `ok`. Gleiche Klasse wie R28-09 (`callees` mit Verzeichnis):
der Fehler steht nur im `warning`-Text, der Status sagt Erfolg. Ein Aufrufer, der nur
`status` prueft, haelt das fuer „0 Diagnostics".

### R29-04 (P3) — `code_graph op=complexity path=<verzeichnis>`: irrefuehrender Fehler

```
code_graph op=complexity path=/home/jo/dev/plugins/code_intel
→ status error: "Could not detect language"
code_graph op=complexity path=<dir> directory=true
→ status ok: {"mode": "directory", "total_functions": 4, "hotspots": [...]}
```

Der Baum-Scan funktioniert nur mit dem Flag `directory=true` (boolean). Ohne Flag sucht der
Code eine Sprache fuer das Verzeichnis und meldet „Could not detect language" — ein Fehler,
der nach fehlender Sprachunterstuetzung klingt statt nach fehlendem Flag. `hot_paths`,
`metrics` und `dependency_risk` scannen dasselbe Verzeichnis ohne Flag; nur `complexity`
verlangt es.

### R29-05 (P3) — `code_edit op=rename` ausserhalb eines Projekts: falsche Ursache im Fehlertext

```
code_edit op=rename path=/tmp/…/pkg/core.py symbol=old_name dry_run=true
→ status error: "LSP rename returned no edits (symbol not renameable or not found)"
```

Am selben Symbol in der Werkstatt funktioniert dieselbe Op (4 Dateien, 4 Edits, `lsp_server: pylsp`).
Im Fixture ohne Projektmarker liefert `pylsp` fuer jede Position keine Edits (auch 0-basierte
Spalte geprueft), der Fehlertext schiebt es aber auf das Symbol. Es gibt keinen AST-Fallback
fuer `rename`; die Meldung sollte den fehlenden LSP-Projektkontext nennen.

### R29-06 (P2) — AST-Fallback `definition` scannt einen unbegrenzten Elternbaum; die Suite haengt daran

Beim Baseline-Lauf blieb die Suite nach 13 Minuten mit einem Kindprozess bei 93 % CPU stehen.
Der serielle Lauf (`-n0 -v`) nennt den Test:

```
tests/test_ast_fallbacks.py::TestAstFallbackDefinition::test_go_function_definition  <haengt>
```

Reproduktion im Frischprozess mit `faulthandler.dump_traceback_later(5)`:

```
File "tools/search_extractor.py", line 474 in _search_single_file
File "tools/search_extractor.py", line 382 in _code_search_directory
File "tools/search_extractor.py", line 150 in code_search_tool
File "lsp/heuristics.py",       line 239 in _ast_fallback_definition
```

`_ast_fallback_definition` bestimmt zuerst die Workspace-Wurzel und ruft dann
`code_search_tool(path=root, …)` — einen vollstaendig rekursiven Verzeichnis-Scan:

```
_find_workspace_root("/home/jo/.hermes/cache/scratch/r29root-…/sample.go")
→ "/home/jo/.hermes/cache/scratch"      # Tausende Eintraege aus früheren Proben
```

Kein Zeit-, Datei- oder Tiefenbudget im Walk. Gemessen:

| TMPDIR des Laufs | `test_go_function_definition` |
|---|---|
| `/home/jo/.hermes/cache/scratch` (Hermes-Standard) | > 60 s, per `timeout` abgebrochen (Suite stand 13 min) |
| `/dev/shm/r29tmp` (leer) | 1,24 s, passed |

Die Haenge haengt damit an der Groesse des Elternbaums von `TMPDIR` — der Pre-Commit-Gate-Lauf
kann jederzeit in diesen Test laufen (er nutzt `tmp_path`). Fix: bei fehlendem Projektmarker nur
die Datei selbst parsen (statt Baum-Scan) und dem Walk ein Budget geben.

## Verworfen (keine Befunde)

| Kandidat | Urteil |
|---|---|
| 170x `ignored_fields` (z. B. `callers depth`, `overview line`) | Design: `ignored_fields` + `hint` nennen jedes verworfene Feld (R28-Lehre: nicht als Bug zaehlen) |
| `duplicates` auf 307 Dateien: 60 s Budget, `status: partial`, `timed_out: true` | korrekt disclose (mit `timeout=5` reproduziert: partial + warning) |
| `security_scan` findet 1 von 4 offensichtlichen Mustern (`eval`, `os.system`, `pickle`) | Die 16 Pattern-IDs decken diese Faelle nicht ab (CI-1 verlangt Konkatenation, CI-4 eine Namensliste); Coverage-Luecke, kein Fehler |
| `code_search op=search query="COMMAND_INJECTION-1"` → tree-sitter-Fehler | korrekt: kein gueltiger Bezeichner; Meldung verweist auf `symbols`/`search_files` |
| `workspace_symbols`/`graph_query` ohne Pflichtfeld → error | korrekte Pflichtfeld-Meldung mit Beispiel |
| `code_graph format=mermaid` liefert JSON-Daten | `format` ist bei `code_graph` das Diagramm-Format; die Antwort enthaelt die Kantenliste — kein Widerspruch |
| `code_lsp`-Ops ohne pylsp-Kontext | LSP ist vorhanden (`pylsp v1.15.0`, Rename im Repo erfolgreich) — kein Umgebungsbefund |

## Fixwelle 0.6.87 (umgesetzt)

| Befund | Fix | Test |
|---|---|---|
| R29-06 | `_ast_fallback_definition` sucht nur im Dateiverzeichnis; `_code_search_directory` ueber `walk_files` mit `max_files=3000`/`time_budget_s=5`, Antwort traegt `scan_budget`/`scan_truncated` | `TestAstFallbackScanBound`, `TestDirectoryScanBudget` |
| R29-01 | `code_tests_for_symbol_tool(..., symbol=)` via `locate_symbol`; `op_meta` + Schema: `path` Pflicht, `symbol` optional | `TestTestsForSymbolContract` |
| R29-02 | `git_log_symbol`/`timeline` weisen Verzeichnisse mit klarer Meldung ab | `TestGitOpsRejectDirectory` |
| R29-03 | `_read_file_safe` liefert `error` → `status: error` | `TestLspDiagnosticsStatus` |
| R29-04 | `complexity` mit Verzeichnis ohne Flag nennt `directory=true` | `TestComplexityDirectoryHint` |
| R29-05 | rename-Meldung nennt fehlenden Workspace-Kontext + `op=refactor` | `TestRenameMessage` |

11 Tests in `tests/test_bughunt_r29_fixes.py`, Dev-Suite **4445 passed / 42 skipped**.
Vakuum: jeder Fix einzeln zurueckgenommen → zugehoeriger Test rot (R29-06 laeuft in den Timeout).

## Naechster Schritt

Sechs Befunde, alle in `code_graph`/`code_git`/`code_lsp`/`code_review`/`code_edit` plus dem
AST-Fallback — kleine, lokale Aenderungen mit je einem Regressionstest. R29-06 zuerst
(Gate-Blocker), danach die fuenf P3:

1. `_ast_fallback_definition`: ohne Projektmarker nur die Datei parsen, `_code_search_directory`
   ein Budget geben (R29-06).
2. `tests_for_symbol`: `symbol` via `locate_symbol` aufloesen (Muster aus R28-04).
3. `git_log_symbol`/`timeline`: `path` muss Datei sein, sonst klare Meldung.
4. `lsp diagnostics`: Fehler aus dem Fallback als `status: error` (Muster aus R28-09).
5. `complexity`: `path`=Verzeichnis ohne Flag → Hinweis „pass directory=true" statt Sprachfehler.
6. `rename`: Meldung um den LSP-Projektkontext ergaenzen.
