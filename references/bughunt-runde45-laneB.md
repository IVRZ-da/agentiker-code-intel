# Bughunt Runde 45 — Lane B: Regression der Fixwellen 1–4 + offene R44-Punkte

**Datum:** 2026-12-12 · **HEAD:** `2d2b6ac` · **Version:** 0.6.122
**Interpreter:** `/home/jo/.hermes/hermes-agent/venv/bin/python3` (3.13.5, tree_sitter + Grammatiken + ast_grep_py)
**Harness:** jede Messung als Frischprozess gegen den Arbeitsbaum —
`env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) <python> <skript>`.
Erste Zeile jeder Probe: `code_intel.__file__ = /home/jo/dev/plugins/code_intel/__init__.py` (in allen Läufen bestätigt).
Dispatch über `ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)` → `cat["<tool>"]["handler"](params)`,
Ausgabemodus `json` (`set_output_mode("json")`). FIFO-Messungen einzeln mit `timeout -k 5 20` und RC-Auswertung.
**Fixtures/Proben/Logs:** `~/.hermes/cache/scratch/r45-code-intel/laneB/` (`insert_matrix`, `nested_probe`,
`latin_probe`, `fifo_driver`+`fifo_cases.txt`, `r4412_probe`, `blame_probe`, `rename_probe`, `gate_probe*`,
`batch_payload_probe`, `rollback_probe`, `writemodes_probe`, `hang_probe`+`hangbin/pylsp`, je `.log`).
**Keine Änderung am Produktivcode.** Nur dieser Bericht und Scratch-Dateien entstanden.

**Vorhandene LSP-Infrastruktur auf diesem Host** (wichtig für die Aussagekraft): `pylsp`, `pyright`,
`typescript-language-server`, `gopls`, `clangd` — die LSP-Messungen laufen also **gegen echte Server**,
nicht gegen eine fehlende Installation.

---

## Bilanz

| | |
|---|---|
| Neu belegt | **2 × P1, 8 × P2, 7 × P3** (R45-B-16 zurückgezogen) |
| Fixwellen, die halten | R44-02 (Kern), R44-03 (die fünf genannten Stellen), R44-07, R44-08 (Completeness), R44-14 (line-Clamp), R44-01 (Rollback) |
| Offene R44-Punkte | R44-05 **bestätigt** (Mechanik schon als R45-A-01 geführt, hier + neues Symptom), R44-06 **widerlegt**, R44-12 **bestätigt** |
| Überschneidung mit Parallellanes | R45-A-01 (nested matches), R45-C-06 (unlesbare Datei), R45-C-15 (Batch-Zähler) — jeweils im Befund vermerkt, nicht doppelt gezählt |

---

## Messbasis

| Messung | Umfang | Ergebnis |
|---|---|---|
| Insert-Matrix (`insert_matrix`) | 34 Fälle: Code-Vorindent 0/2/4/8/Tab, mehrzeilig, Methode/Nested/Klasse-in-Klasse, Dateiende ohne Newline, CRLF, Leerzeilen, mehrzeiliger String, dekorierter Anker, TS/JS/Go, 4 × `insert_before` | 31 korrekt, **3 × `status:error`** — alle drei in tab-indentierten Python-Dateien |
| FIFO-Matrix (`fifo_driver`) | 43 Ops, je Frischprozess `timeout -k 5 20` | **1 echter Block** (`code_impact`, Stack in `impact.py:135`); 2 weitere RC 124 nur wegen 20-s-Deckel (nachgemessen 31,2 s bzw. 16,1 s, terminieren) |
| Guard-Unit (`guard_unit_probe`) | die 5 R44-03-Stellen direkt auf einer FIFO | 5/5 `[]` in 0,13–0,16 s, kein Block |
| LSP-Matrix (`r4412_probe`) | 5 Dateiarten (normal/FIFO/chmod 000/leer/Symlink-auf-Verzeichnis) × 9 LSP-Ops | 45 Kombinationen |
| Hängender Server (`hang_probe`) | echter Shim-Prozess `pylsp`, der `initialize` beantwortet und `completion`/`foldingRange` nie | 16,0 s, `lsp_error.kind=timeout` — ehrlich |
| Rewrite/Gate (`nested_probe`, `latin_probe`, `gate_probe*`, `batch_payload_probe`, `rollback_probe`) | 11 + 12 + 6 + 6 + 3 Läufe | s. Befunde |
| Blame (`blame_probe`) | echtes git-Repo, 13 Randfälle | s. R45-B-04 |
| Rename (`rename_probe`) | echtes pylsp, Projekt mit den vier Modul-Mustern | `missing_files` leer, Rename vollständig |
| Schreibpfad-Metrik (`writemodes_probe`) | Modus 0640, Symlink, latin-1, BOM, 0444 | Modus/BOM/latin-1 erhalten, Symlink verweigert |

---

## Befunde

| ID | Titel | Sev | Datei:Zeile |
|---|---|---|---|
| R45-B-01 | `code_impact` blockiert unbegrenzt an einer FIFO im Suchbaum | P1 | `tools/impact.py:135` |
| R45-B-02 | R44-10: kaputte Datei = Freifahrt für jeden Rewrite, ohne Hinweis | P1 | `_write_gate.py:99-102`, `tools/pattern.py:224-231` |
| R45-B-03 | `$A + $B` auf `a + b + c`: valider Rewrite wird komplett abgelehnt | P2 | `tools/pattern.py:205-214` |
| R45-B-04 | R44-14: `line` wird geklemmt, `context_end` nicht | P2 | `tools/blame.py:204,213-215` |
| R45-B-05 | R44-08: `last_failure()` ohne Methodenfilter → fremder Fehler als Ursache | P2 | `lsp/extra/completion.py:106,490`; `lsp/bridge/server.py:1103` |
| R45-B-06 | R44-12: unlesbar/nicht-regulär → `ok` + falsche Ursache (9 Ops) | P2 | `lsp/heuristics.py:279,368,284`; `lsp/tools_handler.py` |
| R45-B-07 | `batch_refactor`-Dry-Run ist kein Preview des Apply (R44-04-Lücke) | P2 | `tools/batch.py:874-876` |
| R45-B-08 | Batch-Rollback-Payload widerspricht sich bei `pre_existing` | P2 | `tools/batch.py:1013-1029` |
| R45-B-09 | `insert_after`/`insert_before` in tab-indentierten Python-Dateien unmöglich | P2 | `tools/ast_edit_tools/base.py:340-348` |
| R45-B-10 | `name_path` mit ≥2 Elternstufen: falsch-negativ **und** falsch-positiv | P2 | `tools/ast_edit_tools/base.py:160-169` |
| R45-B-11 | `insert_after`: mehrzeiliger String wird mit-eingerückt (Inhalt ändert sich) | P3 | `base.py:341-346` |
| R45-B-12 | Tab-Vorindent im übergebenen Code bleibt als Tab im Rumpf | P3 | `base.py:347-348` |
| R45-B-13 | `git_blame` auf leerer Datei: roher, lokalisierter git-Fehler | P3 | `tools/blame.py:204,233` |
| R45-B-14 | `_module_only_reference` filtert f-String-Treffer weg | P3 | `lsp/tools_handler.py:739-742` |
| R45-B-15 | Batch: `new_is_template` trotz berechnetem Ergebnis | P3 | `tools/batch.py` (changes-Bau) |
| R45-B-17 | Zwei 15-s-LSP-Timeouts hintereinander: `blast_radius` 31 s; `definition` verschweigt den Timeout | P3 | `tools/impact.py:461`; `lsp/heuristics.py:265-281` |
| R45-B-18 | Sammel-Scans (unused, duplicates, search_by_error, export) melden übersprungene FIFO nicht | P3 | `tools/unused.py`, `tools/duplicates*.py`, `tools/export.py` |

*(R45-B-16 ist zurückgezogen — siehe „WIDERLEGT“: `_wss_ast_fallback` ist über `code_meta
op=workspace_symbols` erreichbar und dort grün.)*

---

## P1

### R45-B-01 — `code_impact` blockiert unbegrenzt an einer FIFO im Suchbaum

**Ist.** `code_impact(path=<verzeichnis mit fifo.py>, symbol="target")` läuft in den LSP-Timeout (15 s)
und danach in den Text-Fallback. Der liest **jede** gefundene `*.py` ohne Guard:

```python
# tools/impact.py:127-137 (_impact_ast_fallback)
for f in root.glob(f"**/*{ext}"):
    ...
    text = f.read_text(encoding="utf-8")     # :135  ← FIFO: blockiert ohne Timeout
```

Gemessen (`fifo_driver`, Frischprozess, `timeout -k 5 20`): **RC 124 nach 20,0 s**. Der Stackdump
(`dump_stack code_impact 22`) zeigt die Hauptthread-Zeile exakt:

```
File "/home/jo/dev/plugins/code_intel/tools/impact.py", line 135 in _impact_ast_fallback
File "/home/jo/dev/plugins/code_intel/tools/impact.py", line 246 in code_impact_tool
```

Ohne FIFO terminiert derselbe Aufruf in ~16 s (nur LSP-Timeout) — der Block ist der FIFO-Read.

**Soll.** `file_problem()` (existiert, `_limits.py:62`) vor dem Read; zusätzlich Größen-/Zeitdeckel wie in
`_wss_ast_fallback`. Dieselbe Klasse hat R44-03 an fünf Stellen geschlossen — das ist die **sechste**.
`blast_radius` hängt nicht (31,2 s, terminiert), weil es zuerst LSP-Referenzen findet.

**Reproduktion.** `~/.hermes/cache/scratch/r45-code-intel/laneB/fifo_driver` (Case `impact_dir`) +
`dump_stack code_impact 22` → `stack_code_impact.log`.

**Severity.** P1 wie R44-03: unbegrenzter Turn-Blocker, kein Timeout im Produktivpfad.

---

### R45-B-02 — R44-10: kaputte Datei = Freifahrt für jeden Rewrite, ohne Hinweis

**Ist.** Der Fix überspringt das Gate vollständig, sobald das **Original** nicht parst
(`_write_gate.py:99-102`). Er prüft **kein Delta** und meldet nicht, dass das Gate aus war. In einer Datei
mit *einem* Fehler an Zeile 4 werden dadurch zwei **vorher gültige** Funktionen zerstört:

Fixture `gate_probe2`, Ausgangsdatei
```python
def ok_one():
    return 1

def broken(:
    pass

def ok_two():
    return 2
```
`code_refactor(pattern="return $X", rewrite="return ($X", dry_run=False)` →
`{"status":"ok","applied":true,"match_count":2}` — kein `warning`, kein `gate_skipped`.
Datei danach: `return (1` und `return (2`; `compile` meldet weiterhin nur „line 4“, also genau den
vorbestehenden Fehler. Die beiden neuen Fehler sind im Payload nirgends sichtbar.

**Soll.** Mindestens ein Marker (`gate_skipped: "pre_existing_syntax_error"` + `hint`), besser ein Delta:
`_problem_for` liefert den **ersten** Fehler; wandert dessen Zeile nach *vorn* (hier 4 → 2) oder ändert sich
der Fehlertext, ist der Rewrite schuld und wird abgelehnt. Für „Reparatur“ bleibt die Regel: nur
überspringen, wenn der Kandidat **nicht mehr** Fehler hat als das Original (grober, aber billiger Vergleich
über `compile()`-Fehlerzeile + `has_error`).

**Grenze der Messung.** Der Rewrite `return ($X` ist absichtlich simpel; das gleiche Verhalten zeigt jeder
Rewrite, der in einer vorbestehenden Fehlerdatei zusätzliche Stellen bricht. Der Fix als solcher ist richtig
(Reparaturpfad offen) — die Lücke ist der **fehlende Hinweis und das fehlende Delta**.

**Reproduktion.** `gate_probe2` (`DESTRUCTIVE:`-Zeile) → `gate_probe2.log`.

---

## P2

### R45-B-03 — `$A + $B` auf `a + b + c`: valider Rewrite wird komplett abgelehnt

**Ist.** Derselbe Überlappungsmechanismus wie R44-05/R45-A-01, aber ein anderes Symptom: bei
links-assoziativen Ausdrücken („a + b + c“, drei Treffer) zerstört die Doppelanwendung den Kandidaten,
und der **ganze** Lauf wird abgelehnt:

```
code_refactor(pattern="$A + $B", rewrite="sum2($A, $B)", dry_run=False)
→ status error: "Refused, result would not parse (SyntaxError at line 2: unmatched ')')"
   Datei unverändert (sha gleich), match_count null
```
Ein korrekter Rewrite auf einem Allerwelts-Ausdruck ist damit nicht ausdrückbar; der Fehlertext schickt den
Agenten in Richtung „Rewrite ist kaputt“, obwohl die Vorlage in Ordnung ist.

**Root-Cause.** `tools/pattern.py:205-214` wendet Treffer von hinten nach vorn an, aber `sc/ec/er` stammen
aus den **Original**-Ranges, während `lines_out` nach dem inneren Edit bereits verändert ist. Bei
Überlappung schneidet die äußere Ersetzung in den Text der inneren.

**Soll.** Überlappende Treffer vor dem Anwenden aussortieren (nur äußerste **oder** nur innerste behalten)
und die Zahl der tatsächlich angewandten Änderungen melden. Für den Einzeiler `foo(foo(1))` bleibt es sonst
bei „2 gemeldet, 1 wirksam“ (`nested_probe`: `match_count 2`, `applied true`, Datei `bar(foo(1))`,
`changes` listet **beide** Ersetzungen) — das ist R44-05, unverändert, und deckt sich mit **R45-A-01**
(dort mehrzeilig mit Datenverlust). Hier nicht erneut gezählt.

**Reproduktion.** `nested_probe` (`nested_binop_apply`, `nested_call_apply`, `nested_three_apply`) → `nested_results.jsonl`.

---

### R45-B-04 — R44-14: `line` wird geklemmt, `context_end` nicht

**Ist.** Der Clamp setzt `line` auf `file_lines`, aber das Fenster wird daraus neu gerechnet und **nicht**
gegen das Dateiende begrenzt (`start = max(1, line - limit//2)`, `end = start + limit - 1`).
Gemessen (`blame_probe`, echtes Repo):

| Anfrage | `line_used` | `file_lines` | `context_start/end` | `blamed_lines` |
|---|---|---|---|---|
| 172-Zeilen-Datei, `line=173` | 172 | 172 | **147 / 196** | 26 |
| 172 Zeilen, `line=172` (letzte Zeile) | – | – | **147 / 196** | 26 |
| 3-Zeilen-Datei ohne Schluss-Newline, `line=3` | – | – | **1 / 50** | 3 |
| 5 Zeilen, `line=5`, `limit=0` | – | – | **1 / 200** | 5 |
| 5 Zeilen, `line=99`, `limit=0` | 5 | 5 | **1 / 200** | 5 |

`git blame -L` klemmt still, deshalb kommt ein Ergebnis — aber der Payload behauptet ein Fenster, das es
nicht gibt (`context_end 196` bei 172 Zeilen). Genau dieser Wert (`197` bei `line=173`) war der R44-14-Befund;
er ist jetzt 196 und damit **nur um eins besser**.

**Soll.** `end = min(file_lines or end, end)` und `context_end`/`blamed_lines` konsistent halten; bei
`limit=0` (→200) ebenfalls auf `file_lines` deckeln.

**Reproduktion.** `blame_probe` → `blame_results.jsonl`, Fälle `big_line_173`, `big_line_172_last`,
`nonl_line_3`, `small_line_5_limit0`.

---

### R45-B-05 — R44-08: `last_failure()` ohne Methodenfilter → fremder Fehler als Ursache

**Ist.** `completion`/`folding_range` fragen `bridge.last_failure(max_age=10.0)` und übernehmen den
**jüngsten** Fehlschlag — egal zu welcher Methode. pylsp beantwortet `textDocument/documentLink` mit
`-32601` (der Heartbeat fragt es regelmäßig, `server.py:1156`). Folge, deterministisch reproduziert
(`r4408_probe`, MODE=pollute → MODE=clean):

```
# pollute: erst document_links (erzeugt -32601), dann folding_range auf einer leeren Datei
{"status":"ok","total":0,"ranges":[],
 "lsp_error":{"kind":"unsupported_method",
              "message":"textDocument/documentLink: JSON-RPC -32601 (method not found)"},
 "note":"LSP server did not answer — no folding data",
 "hint":"retry once before trusting this; the request timed out"}

# clean: derselbe Aufruf ohne vorherigen Fremdfehler
{"status":"ok","total":0,"ranges":[],"source":"lsp","note":"file has no foldable regions"}
```

Der Agent liest „Timeout“ und „nochmal versuchen“, obwohl der Server geantwortet hat und die Methode
schlicht nicht unterstützt wird. Gleiches Muster im Fall `unreadable/folding_range` der LSP-Matrix.

**Soll.** `last_failure(method="textDocument/foldingRange")` (Filter auf `_failures[*]["method"]`) oder
`_record_failure` um das Methodenfeld erweitern; `kind: unsupported_method` darf nie als Timeout-Hinweis
formuliert werden.

**Reproduktion.** `r4408_probe` (`MODE=pollute` / `MODE=clean`) → `r4408.log`.

---

### R45-B-06 — R44-12: unlesbar/nicht-regulär → `ok` + falsche Ursache

**Ist.** Die Bridge **weiß** es und schreibt es nur ins Log (`get_bridge: … is not a regular file — no LSP
server, using fallback` bzw. `open_document: failed to read …`). Im Payload steht etwas anderes
(`r4412_probe`, 45 Kombinationen):

| Fall | Op | Payload |
|---|---|---|
| FIFO | `definition`, `references` | `status ok`, `warning: "Could not extract an identifier at the given position."`, `results: []` |
| FIFO | `hover` | `status error`, `"No language server available for python — install it or pass language= (file exists: …)"` → schickt in eine **Installation**, obwohl pylsp läuft |
| FIFO | `document_links` | `status info`, `"No document links found"` |
| FIFO | `document_symbols`, `folding_range`, `code_lens`, `selection_range`, `completion` | `status error`, `"No LSP bridge available for python"` (Ursache ungenannt) |
| chmod 000 | `hover` | **`status ok`, `hover: ""`** — stille Leere, Ursache nur im Log |
| chmod 000 | `document_symbols` | `status ok`, `"No document symbols returned (LSP server may not support textDocument/documentSymbol)"` — **falsch**, der Server kann es |
| chmod 000 | `completion` | `status ok`, `"no completions at this position"` |
| chmod 000 | `code_lens`, `selection_range` | `status error`, „requires an active LSP server (pyright)“ — **falsch** |
| Symlink auf Verzeichnis | `definition`, `references` | `status ok`, `warning: "Unsupported language for …/symlink_dir"` — es ist ein Verzeichnis |
| Symlink auf Verzeichnis | `hover`, `document_symbols` | `status error`, „Could not auto-detect language“ |

**Soll.** `file_problem(path)` am Anfang der Fallback-/Handler-Kette; bei `not_regular`/`unreadable` ein
`status:error` mit genau diesem Grund (plus `skipped: {"reason": …}` für Sammel-Ops). Kontrast: `symbols`,
`overview`, `explain`, `metrics` machen es bereits richtig („Not a regular file (FIFO, socket or device) …
Nothing was read — this is NOT an empty file.“).

**Abgrenzung.** **R45-C-06** (Lane C) belegt denselben Kern für `callers`/`document_symbols`; hier sind die
übrigen sieben Ops, der FIFO-Fall und der Symlink-Fall gemessen. Nicht doppelt gezählt.

**Reproduktion.** `r4412_probe` → `r4412_results.jsonl`, `r4412.log`.

---

### R45-B-07 — `batch_refactor`-Dry-Run ist kein Preview des Apply (R44-04-Lücke)

**Ist.** Im Dry-Run läuft ausschließlich `_ast_grep_scan` (`tools/batch.py:874-876`) — kein Kandidat, kein
Gate, keine Vorschau. Apply desselben Aufrufs wird komplett abgelehnt (`rollback_probe`):

```
dry_run=true : {"status":"ok","files_scanned":3,"files_changed":3}
dry_run=false: {"status":"partial","files_restored":3,
                "error":"3 Datei(en) haetten nach dem Rewrite nicht mehr geparst. …"}
```

Der Dry-Run verspricht also drei Änderungen für einen Rewrite, der nichts schreibt. R44-04 hat die Parität
für `_apply_refactor_changes` (Einzeldatei-`refactor`, `migration`, `safe_delete`) hergestellt — für
`batch_refactor` fehlt sie; `would_write`/`preview` kommen dort nicht vor.

**Soll.** Im Dry-Run denselben Kandidaten bauen und durch `syntax_problem` schicken (wie
`pattern.py:241-253`), `would_write`/`preview`/`parse_errors` auch im Scan-Zweig liefern. Achtung: der
Text-Fallback hat diesen Pfad ebenfalls nicht (`_run_fallback_subprocess("scan" …)`).

**Reproduktion.** `rollback_probe` (`DRY:`-Zeile) → `rollback.log`.

---

### R45-B-08 — Batch-Rollback-Payload widerspricht sich bei `pre_existing`

**Ist.** Der Snapshot-Zweig (`batch.py:1013-1029`) hängt an jede Meldung den Satz
„Der Rewrite ist so nicht anwendbar.“ — auch dann, wenn Dateien mit vorbestehendem Fehler die Änderung
**behalten** haben und andere Dateien geschrieben wurden (`batch_payload_probe`, `MIXED_APPLY`):

```
{"status":"partial","files_pre_existing":1,"files_restored":0,
 "parse_errors":[{"path":"…/broken.py","error":"SyntaxError at line 4: …",
                  "restored":false,"pre_existing":true}],
 "error":"1 Datei(en) haetten nach dem Rewrite nicht mehr geparst. 1 waren schon vor dem
          Rewrite nicht parsebar (pre_existing, nicht zurueckgenommen).
          Der Rewrite ist so nicht anwendbar."}
```
Tatsächlich: `broken.py` **und** `clean.py` enthalten danach `return 11`. Der Satz lädt zu einem erneuten
Lauf ein und verschweigt, dass geschrieben wurde; `files_scanned`/`files_changed`/`total_matches` fehlen in
diesem Payload (die fehlenden Zähler sind **R45-C-15**, hier nicht erneut gezählt).

**Soll.** Schlusssatz abhängig vom Fall („nichts geschrieben“ nur bei `files_actually_changed == 0`),
`status` bei vollständigem Rollback `error`, bei `pre_existing` `partial` + `files_changed` nennen.

**Reproduktion.** `batch_payload_probe` (`MIXED_APPLY`) → `batch_payload.log`.

---

### R45-B-09 — `insert_after`/`insert_before` in tab-indentierten Python-Dateien unmöglich

**Ist.** `_indent_block` rechnet die Zielspalte als **Zeichenzahl** (`start_byte - line_start`) und rendert
sie als `" " * indent`. In einer Tab-Datei ist die Spalte 1, der Einschub bekommt **ein Leerzeichen** —
Python wirft `unindent does not match any outer indentation level` / `inconsistent use of tabs and spaces`.
Der Fehler ist ehrlich (nichts wird geschrieben), aber jede Einfügung in eine Tab-Datei ist unmöglich,
unabhängig davon, wie der Aufrufer den Code übergibt (`insert_matrix`: `py_tabfile_code_col0`,
`py_tabfile_code_tab`, `py_before_tabfile` — alle `status:error`):

```
code_edit op=insert_after(path="class T:\n\tdef a(self):…", symbol="T/a",
                          code="def b(self):\n\treturn 2\n", dry_run=true)
→ status error: "Refused, result would not parse
   (SyntaxError at line 4: unindent does not match any outer indentation level)"
```

**Soll.** Den Einrückungs-String der Symbolzeile selbst als Präfix verwenden
(`source[line_start:start_byte]`) statt `" " * indent`; dann bleibt eine Tab-Datei eine Tab-Datei.
Für Go/TS ist das ebenfalls richtig (Go: `\t`).

**Reproduktion.** `insert_matrix` → `insert_results.jsonl`; `tabpreview_probe` für den Einzelfall.

---

### R45-B-10 — `name_path` mit ≥2 Elternstufen: falsch-negativ **und** falsch-positiv

**Ist.** Der Elternvergleich läuft rückwärts falsch: `expected[0]` (äußerste Klasse) wird gegen
`_matched_parents[-1]` (nächster Elternknoten) geprüft (`base.py:160-169`). Folgen, beide gemessen:

* **falsch-negativ:** `class Outer: class Inner: def m` + `insert_after(symbol="Outer/Inner/m")`
  → `status error: "Symbol 'Outer/Inner/m' not found"`. Mit `symbol="Inner/m"` geht es.
* **falsch-positiv (Schreibfehler am falschen Symbol):** Datei `class Inner: class Outer: def m`,
  Anfrage `symbol="Outer/Inner/m"` → **trifft** `Inner/Outer/m`, `status ok`, Einfügung landet dort.

Der zweite Fall ist der ernste: ein Schreib-Op ändert ein anderes Symbol als angefragt und meldet Erfolg.
(Die Umkehrung ist seit `v0.6.11` unverändert — **keine** R44-Regression, sondern ein Bestandsfehler, der
beim Nachfahren der Insert-Matrix auffiel.)

**Soll.** Vergleich gegen `expected[-1 - i]` bzw. `list(reversed(_matched_parents))`, und eine Anfrage mit
mehr Stufen, die nicht vollständig passt, **ablehnen** statt den nächsten Treffer zu nehmen.

**Reproduktion.** `insert_matrix` (`py_namepath_deep_two_levels`, `py_namepath_wrong_order_matches`).

---

## P3

### R45-B-11 — `insert_after`: mehrzeiliger String wird mit-eingerückt
`_indent_block` zieht die minimale Vor-Einrückung über **alle** nicht-leeren Zeilen ab — auch über Zeilen
innerhalb eines Triple-Quoted-Strings, und addiert das Pad auf sie. Übergebener Code
`"""Doc.\n\nTEXT AT COLUMN 0\n    """` landet als `    TEXT AT COLUMN 0` in der Datei: der **String-Inhalt**
ändert sich, `compile` ist ok, `status ok`. Kein Strukturbruch, aber der eingefügte Code ist nicht der
übergebene. Fix: Zeilen innerhalb von String-Literalen (tree-sitter-Knoten `string`) vom Reindent
ausnehmen. Repro: `insert_matrix` (`py_multiline_string`).

### R45-B-12 — Tab-Vorindent im übergebenen Code bleibt als Tab im Rumpf
`code="\tdef added(self):\n\t\treturn 1\n"` in einer 4-Space-Klasse ergibt `    def added(self):` +
`    \treturn 1` (4 Spaces + Tab = Spalte 12) — parst, aber gemischte Einrückung in einer sonst
konsistenten Datei. `existing` zählt Zeichen, nicht Spalten. Repro: `insert_matrix` (`py_class_tab`).
Gleiche Klasse, Go: `go_func_tab` schreibt `\tfunc Added()` mit Tab auf Spalte 0 (gofmt-Fall).

### R45-B-13 — `git_blame` auf leerer Datei: roher, lokalisierter git-Fehler
`line=1` in einer getrackten 0-Zeilen-Datei → `status error`,
`"Git blame error: Schwerwiegend: Datei empty.py hat nur 0 Zeilen"`. Der Clamp greift nicht, weil
`if file_lines and …` bei `file_lines == 0` falsch ist (`blame.py:204`); danach läuft `git blame -L 1,50`
in den Fehler. Soll: `file_lines == 0` → `fmt_ok({"blamed_lines": 0, "note": "file is empty"})` wie bei
`line=0`. Repro: `blame_probe` (`empty_line_1`, `empty_line_5`).

### R45-B-14 — `_module_only_reference` filtert f-String-Treffer weg
`msg = f"{alpha()}"` wird als „Modul-Referenz“ verworfen (der String-Strip entfernt den ganzen f-String,
`tools_handler.py:739-742`), obwohl dort ein echter Symbolaufruf steht. In der Rename-Gegenprobe kann eine
solche Datei damit aus `missing_files` fallen. Die vier R44-07-Muster und die echten Referenzformen sind
korrekt (`guard_unit_probe module_only`, 12/12 erwartungsgemäß). Fix: f-String-Ausdrücke vor dem
String-Strip als Code behandeln.

### R45-B-15 — Batch: `new_is_template` trotz berechnetem Ergebnis
`batch_refactor` liefert für einen literalen Rewrite `new: "return 11"` **und**
`new_is_template: true` + `hint: "ast-grep lieferte den neuen Text nicht zurueck; 'new' zeigt das
Rewrite-Template, nicht das Ergebnis."` — der Wert ist aber das berechnete Ergebnis (`CLEAN_APPLY` in
`batch_payload.log`). R44-06 hat das für den Einzeldatei-Pfad korrigiert; der Batch-Zweig setzt das Flag
weiter pauschal. Ein Agent, der dem Hint glaubt, verwirft den einzigen Beleg.

### R45-B-17 — Zwei 15-s-LSP-Timeouts hintereinander; `definition` verschweigt den Timeout
`code_blast_radius` ruft `code_tests_for_symbol` und macht dort dieselbe hängende
`textDocument/references`-Anfrage ein zweites Mal: **31,2 s** für einen Aufruf
(`tabpreview_probe blast`, FIFO-Verzeichnis); `code_tests_for_symbol` allein 16,1 s. Bei
`op=definition` mit hängendem Server steht nur `warning: "LSP server unavailable, using AST-based search"`
— der 15-s-Timeout (R44-08-Thema) fehlt im Text (`hang_probe definition`, 16 s). Soll: Fehlschlag im
Bridge-Pool für die Dauer des Aufrufs cachen und in `definition` denselben `lsp_error`-Block liefern wie
`completion`/`folding_range`.

### R45-B-18 — Sammel-Scans melden übersprungene nicht-reguläre Datei nicht
Vier Ops liefern **byte-identische Payloads** mit und ohne FIFO im Baum (`counts_probe`, je 2×2 Läufe):
`code_unused_finder` (`files_scanned: 2`), `code_duplicates` (`files_scanned: 2`, `timed_out: false`),
`code_search_by_error` (`files_scanned: 2`, `total: 0`), `code_export`. In keinem Fall gibt es ein
`skipped`-Feld. Das ist kein Block und kein falscher Wert — aber dieselbe Regel, die
`_wss_ast_fallback` (R36-05) befolgt, fehlt hier. Der Kontrast ist im selben Baum messbar:
`code_meta op=workspace_symbols` liefert 1,1 s, `status partial`, `files_skipped: 2`,
`skipped: {"unreadable": 2}` und den Warntext „ihre Symbole fehlen im Ergebnis. Das Ergebnis ist NICHT
vollstaendig.“ Fix: denselben Zähler in die vier Sammel-Ops übernehmen (und bei `n > 0` `status: partial`).

---

## BELEGT GRÜN

**R44-02 — Insert-Einrückung (Kern).** `insert_matrix`, 31/34 Fälle korrekt, gemessen an SHA + `compile`
+ tatsächlicher Einrückung (nicht an der Antwort):

| Fall | Ergebnis |
|---|---|
| Code Spalte 0 / 2 / 4 / 8 Spaces, Ziel = Methode (4) | `    def added` — Methode der Klasse, `compile` ok |
| Code mit Tab-Vorindent in 4-Space-Datei | `    def added(self):` + `    \treturn` — parst (R45-B-12) |
| mehrzeilig (3 Funktionen), Vorindent 0 und 4 | beide Methoden auf 4, Reihenfolge erhalten |
| verschachtelte Funktion, Code 0/4/8 | Ziel-Indent 4, Geschwister von `inner` |
| Dateiende ohne Schluss-Newline | `def tail` auf Spalte 0, Datei endet danach mit `\n` |
| Klasse am Dateiende ohne Newline | `def b` auf 4 |
| CRLF-Datei, Code LF | 8× `\r\n`, 0 nackte `\n` — CRLF bleibt CRLF |
| Leerzeile am Code-Anfang/-Ende | korrekt, keine Doppel-Leerzeilen |
| dekorierter Anker | Einfügung **nach** dem dekorierten Block |
| `insert_before` (Spalte 0, 4 Spaces, ohne Newline) | korrekt, `compile` ok |
| TS-Methode (Code 0/2/4) | Ziel 2, Baum fehlerfrei |
| JS verschachtelt, Go-Funktion, Go-Methode | korrekt (Go-Methode nur mit Leaf-Namen, s. R45-B-10) |

Zusätzlich (`writemodes_probe`): Dateimodus 0640 bleibt 0640, latin-1 bleibt latin-1 (kein U+FFFD),
BOM bleibt genau 1× und der Ergebnistext kompiliert, Symlink-Ziel wird verweigert
(`Write denied: … is a symlink`, Zieldatei unverändert), 0444 bleibt 0444.

**R44-03 — FIFO-Guard, die fünf genannten Stellen.** Alle fünf direkt auf einer FIFO, je Frischprozess:
`parse_imports_in_file` 0,13 s → `[]`; `_ast_code_lens` 0,13 s; `_ast_folding_range` 0,13 s;
`_ast_selection_range` 0,14 s (im Fix mit abgedeckt); `_ast_fallback_document_links` 0,13 s;
`code_meta op=workspace_symbols` 1,1 s → `status partial`, `files_skipped 2`,
`skipped {"unreadable": 2}`, Warntext. Die sieben abhängigen Ops über einen Verzeichnisbaum
mit FIFO: `index`, `dependency_graph`, `cycle_detector`, `hot_paths`, `dependency_risk` je 0,2–0,3 s, `impact`
hängt (R45-B-01), `blast_radius` 31,2 s (terminiert). **Weitere Lese-Ops ohne Guard wurden nicht gefunden**:
`explain` (`Cannot read …: not_regular`), `metrics` (`Not a directory`), `overview` („Not a regular file
… NOT an empty file“), `symbols` („… reading it would block“), `capsule`, `search`, `complexity`, `unused`,
`security_scan`, `timeline`, `export`, `workspace_summary`, `duplicates`, `diagram`, `query`, `graph_query`,
`todo_finder`, `search_by_error`, `diff_analysis`, `pr_impact`, `review_assistant`, `merge_conflict_finder`,
`git_blame` — alle 0,2–1,3 s mit ehrlicher Meldung; nur `document_links` bleibt still leer (R45-B-06) und
vier Sammel-Ops verschweigen die übersprungene FIFO (R45-B-18).

**R44-07 — Rename-Gegenprobe.** Echtes pylsp, Projekt `pkg/alpha.py` (`def alpha`), `pkg/beta.py` mit genau
den vier Mustern (`import pkg.alpha as a`, `from pkg.alpha import other`, `pkg.alpha.other()`,
`LABEL = "alpha"`), `pkg/gamma.py` mit echter Referenz. `code_edit op=rename(symbol="alpha",
new_name="omega")` → Dry-Run **und** Apply `status ok`, `files_affected 2`, **keine `missing_files`**;
`gamma.py` vollständig umbenannt (Import *und* Aufruf), `beta.py` byte-identisch. `_module_only_reference`
12/12 wie erwartet (4 Muster `True`, `from alpha import alpha`/`alpha()`/`x = alpha`/`alpha.foo()`/
`from pkg.alpha import alpha as a` `False`); eine Lücke nur bei f-Strings (R45-B-14).

**R44-08 — Ehrlichkeit bei hängendem Server (Completeness).** Echter Shim-Prozess als `pylsp`
(`hangbin/pylsp`: beantwortet `initialize`, hängt bei `completion`/`foldingRange`):
`completion` → `status ok`, `lsp_error: {kind: timeout, message: "textDocument/completion: no response
within 15.0s"}`, `note` + `hint`, 16,0 s; `folding_range` → AST-Ranges **plus** `lsp_error` +
`hint` („ranges come from the AST fallback … retry“), 16,0 s. Ohne Fremdfehler im Fehlerspeicher ist auch
die Leer-Antwort korrekt (`note: "file has no foldable regions"`). Die Lücke ist nur die Zuordnung fremder
Fehlschläge (R45-B-05).

**R44-14 — `line`-Clamp.** `line=173` in 172 Zeilen → `line_used 172`, `line_requested 173`,
`file_lines 172`, `note` erklärt die Klemmung; `line=200, limit=1` → `context_start/end 172/172`;
`line=99` in 5 Zeilen → `line_used 5`; `line=0` → ganzes File, keine Clamp-Felder. Der Clamp selbst hält —
nur das Fenster nicht (R45-B-04).

**R44-10 — Gate-Ausgangszustand (Zusage).** Saubere Datei + kaputter Rewrite → `status error`,
`"Refused, result would not parse …"`, SHA unverändert. Kaputte Datei + harmloser Rewrite → `status ok`,
`applied true`. Kaputte Datei + Dry-Run → `would_write`-Pfad ohne Write. Batch über ein Verzeichnis mit einer
kaputten und einer sauberen Datei → `status partial`, `files_pre_existing 1`, beide Änderungen geschrieben,
kaputte Datei **nicht** zurückgerollt. Grenze: R45-B-02.

**R44-01 — Batch-Rollback.** `pattern="return $X + 1"`, `rewrite="return ($X + 1"` über 3 Dateien →
`status partial`, `files_restored 3`, alle drei SHA **byte-identisch** zum Vorher-Zustand, `parse_errors`
mit `restored: true`. (Status „partial“ statt „error“ und der Widerspruch im Text: R45-B-08.)

---

## WIDERLEGT

**R44-06 „latin-1 stille Null“.** Beide Hälften halten nicht (`latin_probe`, 12 Läufe):
* Einzeldatei-`refactor` liest latin-1 korrekt und **schreibt latin-1 zurück**: `def größe()` bleibt
  `b"def gr\xf6\xdfe()"` (kein `\ufffd`), Treffer in derselben Datei wird angewandt (`status ok`,
  `applied true`), Umlaut-Muster (`'größe'`, `def größe`) werden gefunden; UTF-8-Gegenprobe identisch.
* Rewrite mit nicht-darstellbarem Zeichen (`€`) → `status error`,
  `"Failed to apply: 'latin-1' codec can't encode character '\u20ac'"`, Datei unverändert. Ehrlich.
* `batch_refactor` über eine latin-1-Datei → `status partial`, `files_scanned 0`,
  `skipped_files: [{…, "reason": "not utf-8 decodable — ast-grep skipped it"}]`. Kein stiller Nulllauf;
  verbleibende Einschränkung (Batch kann die Datei nicht bearbeiten) ist benannt, kein Befund.
  Deckt sich mit dem R44-Bericht (zweite Hälfte dort schon widerlegt).

**R44-05 „verschachtelte Treffer 2/2 gemeldet, 1 angewendet“ — als *neuer* Befund.** Bestätigt, aber
bereits vollständig beschrieben: **R45-A-01** (Lane A) führt Mechanik und Datenverlust-Fall (P1), R45-B-03
hier ergänzt nur das Symptom „valider `$A+$B`-Rewrite wird komplett abgelehnt“. Nicht doppelt gezählt.

**„Dry-Run ist immer eine Vorschau“ (R44-04) — für Einzeldatei-`refactor` bestätigt.** `refactor` mit
`rewrite="bar($A"` → Dry-Run `status error`, `Refused, result would not parse`, `preview` fehlt,
nichts geschrieben. Die Lücke betrifft ausschließlich `batch_refactor` (R45-B-07).

**„insert_after verdoppelt Einrückung“ (R44-02).** Nicht reproduzierbar in Space-Dateien — 31/34 Fälle
korrekt, auch mit Code-Vorindent 0/2/4/8 und mehrzeilig. Verbleibende Einrückungsfehler sind Tab-Dateien
(R45-B-09) und String-Inhalte (R45-B-11).

**R45-B-16 (zurückgezogen).** Die Behauptung „`_wss_ast_fallback` ist über keinen registrierten Op
erreichbar“ war falsch: `workspace_symbols` ist ein Op von `code_meta` (`namespaces.py:161`), nicht ein
eigener Tool-Name, deshalb fehlte es in meiner Tool-Liste. Nachgemessen:
`code_meta op=workspace_symbols(path=<dir mit FIFO>, query="target")` → 1,1 s, `status partial`,
`files_scanned 2`, `files_skipped 2`, `skipped {"unreadable": 2}`, Warntext „Das Ergebnis ist NICHT
vollstaendig.“ R44-03-Stelle 5 ist damit **grün und erreichbar** — und zugleich der Gegenbeleg zu
R45-B-18.

---

## Abdeckung der Prüfaufträge (1)–(8)

| Auftrag | Status | Befund |
|---|---|---|
| (1) R44-02 Randfälle (0/2/4/8/Tab, mehrzeilig, Methode, nested, EOF, TS/JS/Go) | gemessen, 34 Fälle | hält für Spaces; **R45-B-09/-11/-12** |
| (2) R44-03: 5 Stellen + 7 abhängige Ops einzeln, plus explain/metrics/overview/symbols/docs | gemessen, 43 Ops + 6 Unit-Aufrufe | 5/5 grün, 6/7 grün; **R45-B-01** (impact), `blast_radius` 31 s |
| (3) R44-07: die vier Muster müssen ein Rename durchlassen | echtes pylsp, Dry-Run + Apply | **grün**, `missing_files` leer, Rename vollständig |
| (4) R44-08: completion/folding bei hängendem Server | echter Shim-Prozess, 16 s | **grün** (Fehlertext statt leerer Liste); **R45-B-05** (Fremdfehler) |
| (5) R44-10 Gate-Ausgangszustand | 6 Läufe + Batch + Migration | Zusage hält; **R45-B-02** (kein Delta/Hinweis) |
| (6) R44-12 LSP-Op auf unlesbar/nicht-regulär | 45 Kombinationen, echte Server | **R45-B-06** (bestätigt, erweitert) |
| (7) R44-14 blame-Clamp (hinter EOF, line=0, leer, ohne Newline) | 13 Fälle, echtes Repo | Clamp hält; **R45-B-04** (Fenster), **R45-B-13** (leer) |
| (8) R44-05 / R44-06 / R44-12 | s. o. | 05 bestätigt (R45-A-01 + R45-B-03), 06 widerlegt, 12 bestätigt |

## Offene Punkte / Empfehlung für Runde 46

1. **FIFO-Klasse schließen, nicht Stelle für Stelle:** ein Helfer `read_text_guarded(path)` und alle
   `glob("**/*.ext")`-Schleifen (`impact`, `symbols_extract`, `batch`-Fallback) darauf umstellen.
2. **Gate-Delta:** `gate_skipped`-Feld + Vergleich der ersten Fehlerzeile, damit R44-10 nicht als Freifahrt
   wirkt.
3. **Ein Fenster-/Bounds-Helfer für blame** (`clamp_window(line, limit, file_lines)`) statt vier lokaler
   Rechnungen.
4. **`last_failure` mit Methodenfilter** — sonst bleibt R44-08 eine Quelle falscher Diagnosen.
5. **Ein Ursachen-Vokabular für LSP-Ops** (`unreadable`/`not_regular`/`unsupported_language`/`timeout`/
   `no_result`) und es im Payload durchreichen; das Log weiß es bereits.
