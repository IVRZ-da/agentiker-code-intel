# Bug-Hunt Runde 45 — Lane C: Ehrlichkeits- und Grenzverträge

**Datum:** 2026-12-12
**Projekt:** `/home/jo/dev/plugins/code_intel`
**Version:** 0.6.122 · **HEAD:** `2d2b6ac` (fix(r44): welle 4 - dry-run-gate, max_findings-null, schreibpfad-tests)
**Interpreter:** `/home/jo/.hermes/hermes-agent/venv/bin/python3` (3.13.5, tree_sitter + Grammatiken + ast_grep_py)
**Harness:** `env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) <python> <skript>` — jede Messung Frischprozess gegen den Arbeitsbaum, `code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py`, Ausgabemodus `json` (`set_output_mode("json")`), Aufruf über `ns.build_catalog(...)["<ns>"]["handler"](params)`.
**Fixtures/Logs:** `~/.hermes/cache/scratch/r45-code-intel/laneC/` (`mkfixture`, `p02_runall` … `p18_bisect`, `results.jsonl`, `fx/`, `fxgit/`)
**Keine Änderung am Produktivcode.** Nur dieser Bericht und Scratch-Dateien entstanden.

---

## Messbasis

Die Katalogstruktur ist **nicht** 7 Namespaces mit 84 Ops, sondern:

| Schicht | Anzahl | Aufruf |
|---|---|---|
| Namespace-Dispatcher | 7 Tools / **42 Ops** | `cat["code_search"]["handler"]({"op": "symbols", ...})` |
| Legacy-Einzel-Tools | **42 Tools ohne `op`-Parameter** | `cat["code_symbols"]["handler"]({...})` |

Beide Schichten sind für Lane C relevant, weil sie **verschiedene Wrapper** benutzen: `namespaces.py:1009` wendet `_ensure_status(_reconcile_count(cap_output(...)))` an, die Legacy-Tools nicht. Genau daraus entstehen mehrere Befunde.

Gemessen:
- `p01_catalog` / `p05_help`: Katalog + `op=help` je Op (deklarierte `required` / `optional` / `limits`)
- `p02_runall`: alle 42 Namespace-Ops mit realistischen Parametern (Baseline-Shape)
- `p06_sweep limits7` + `limitsL`: jeder Op × jedes deklarierte Deckelfeld (`max_items`, `max_tokens`, `top_n`, `max_files`, `max_findings`, `max_results`, `limit`, `depth`, `min_lines`, `max_cycles`, `max_commits`, `max_count`) × Werte `0`, `-1`, `1`, `1e9`
- `p06_sweep paths` + `pathsL`: 12 Pfadvarianten (leer, Verzeichnis ohne Code, fehlend, relativ, binär, ohne Endung, `.txt`, leer, `chmod 000`, Symlink, dangling Symlink, `..`) × 20 Ops
- `p06_sweep lines` + `linesL`: `line` ∈ {0, -1, 1e9, letzte+1, 99999} und `character` ∈ {0, -1, 1e9} × 19 Ops
- `p06_sweep fmt`, `unknown`: format-/enum-Verhalten, unbekannter Op, unbekannter Parameter (alle 42 ns-Ops + 42 Legacy-Tools)
- `p09_extra`, `p11_zero`, `p17_kind`, `p18_bisect`: Einzelfälle + Zusatz-Auftrag

Rohdaten: 1389 Records in `results.jsonl` (`sec`, `ns`, `op`, `tag`, `params`, `status`, `lists`, `counts`, `len`, `payload`).

---

## Befundtabelle

| ID | Titel | Sev | Datei:Zeile |
|---|---|---|---|
| R45-C-01 | Deckel `0` = stille Leerliste in `graph_query`/`duplicates`/`hot_paths` — Payload nennt gleichzeitig Treffer > 0 | **P1** | `knowledge_graph.py:293,304` · `duplicates_extractor.py:385` · `graph_analysis.py:70` |
| R45-C-02 | Unlesbare Datei (`chmod 000`): `code_capsule`/`code_symbols` werfen `PermissionError` statt `status:error` | **P1** | `capsule.py:164` · `symbols_extractor.py:557,559` |
| R45-C-03 | Legacy-Tools umgehen den Deckel-Guard komplett: `-1` erreicht den Handler, `max_count=0` behauptet `total_commits: 0` | P2 | `namespaces.py:665-679` (greift nur im ns) · `tools/git.py:345` (`code_git_log_symbol_tool`) |
| R45-C-04 | `max_files=0` bedeutet dreierlei: unbegrenzt / null Dateien / Fehler | P2 | `tools/duplicates_extractor.py` (unbegrenzt) vs. `search_by_error` (0 Dateien) vs. `tools/impact.py:719` (Fehler) |
| R45-C-05 | `would_write` ist str (≤4000 Zeichen), `None` (>4000) oder bool — je nach Op | P2 | `replace_body.py:287` |
| R45-C-06 | Unlesbare/binäre Datei → `status:ok` mit **falschem Grund** ("Could not identify call sites", "LSP server may not support") | P2 | `tools/knowledge_graph.py` / `lsp/handlers.py` |
| R45-C-07 | `line`-Obergrenze fehlt bei `callers`/`impact`: `line=1e9` → `ok` mit 0 Treffern statt Bounds-Fehler | P2 | `tools/knowledge_graph.py` (callers) · `tools/impact.py` · `_guards.py:95` deckt nur `line < 1` |
| R45-C-08 | `depth=0` halbiert den Scan still (`metrics` 2/9 Dateien, `cycle_detector` 3/10 + 0 Kanten) und meldet `ok` | P2 | `tools/metrics.py` · `tools/graph_analysis.py:70` |
| R45-C-09 | `code_overview`: `count: 7` bei `files`-Länge 8, innerer `status:error`, Top-Level `ok` ohne `partial` | P2 | `tools/overview.py` (`_handle_code_overview`) |
| R45-C-10 | `path=""` wird still zum Arbeitsverzeichnis (47–147 Dateien, 186 KB Payload) | P2 | Legacy-Pfadauflösung |
| R45-C-11 | 13 Legacy-Ops liefern **kein `status`-Feld** | P3 | Legacy-Handler; `_ensure_status` sitzt nur in `namespaces.py:1009` |
| R45-C-12 | `cap_output` (8 KB) existiert nur im ns-Pfad — Legacy liefert 186 KB | P3 | `namespaces.py:1009` |
| R45-C-13 | `git_blame limit=0` → Echo `limit_requested: 200` (Wert, den niemand gesendet hat) | P3 | `tools/blame.py` (`_handle_code_git_blame`) |
| R45-C-14 | `fmt`-Enum nur im ns geprüft; Legacy ignoriert `fmt=bogus_mode`, ns akzeptiert `fmt=None` | P3 | `tools/export.py` · `namespaces.py` (Enum-Check überspringt `None`) |
| R45-C-15 | `batch_refactor` nach Restore: Snapshot-Zweig ohne jeden Zähler, Fallback-Zweig mit widersprüchlichen Zählern | P3 | `batch.py:1014-1030` / `1253` vs. `1256` |
| R45-C-16 | `symbols` bei nicht passendem `pattern`: "File may be empty or language not supported" (Filter ist dokumentiert, die Diagnose nicht) | P3 | `tools/symbols_extractor.py` / `symbols.py` |
| R45-C-17 | `None`-Felder: `insert_after.raw_code`, `blame.character`, `blast_radius.depth_note` — zwei legitim, eines nicht dokumentiert | P3 | `insert.py:110,250` |

**Summe: P1 = 2 · P2 = 8 · P3 = 7**

---

## Befunde im Detail

### R45-C-01 — Deckel `0` = stille Leerliste, während der Zähler Treffer meldet **(P1)**

Drei Ops slicen die Ergebnisliste mit `[:top_n]`. `top_n=0` leert die Liste, der Zähler daneben bleibt wahr, und **nichts** im Payload sagt, dass gekürzt wurde (kein `truncated`, kein `partial`, kein `hint`, `status: ok`). Der Schema-Guard behauptet im selben Plugin das Gegenteil:

```
namespaces.py:665  # R35-06/R44-13: 0 = unbegrenzt, negativ = Fehler — fuer ALLE Deckel,
namespaces.py:677  f"op '{op}' expects {key} >= 0 — got {value}; 0 means unlimited, ..."
```

Reproduktion (Frischprozess, echte Dispatcher):

```python
cat["code_graph"]["handler"]({"op":"graph_query","path":FIXTURE_DIR,"query":"callers",
                              "symbol":"used_func","top_n":0})
# {"status":"ok","callers":[],"caller_count":3,"granularity":"file","edge_kind":"import", ...}
#   ^ Liste leer, Zähler 3, kein truncated

cat["code_review"]["handler"]({"op":"duplicates","path":FIXTURE_DIR,"top_n":0})
# {"status":"ok","duplicates":[],"total_duplicate_groups":1,"total_functions":6,"files_scanned":8}

cat["code_graph"]["handler"]({"op":"hot_paths","path":FIXTURE_DIR,"top_n":0})
# {"status":"ok","top_n":0,"hot_paths":[],"total_edges":3,"total_files":10}
```

Gegenprobe (`top_n=1`): `callers` → 3 Einträge abgeschnitten auf 1, `caller_count` 3 · `duplicates` → 1 Gruppe · `hot_paths` → 1 Pfad. Der Unterschied zwischen „nichts gefunden" und „Deckel 0" ist im Payload nicht unterscheidbar. `top_n=-1` wird dagegen vom ns-Guard **abgelehnt** (`expects top_n >= 0 … 0 means unlimited`) — der Guard bestätigt also die Semantik, die der Handler nicht implementiert.

**Ist:** `0` ⇒ leere Liste, `status ok`, Zähler > 0, kein Hinweis.
**Soll:** entweder `0` als unbegrenzt durchreichen (`[:top_n or None]`), oder ablehnen wie `pr_impact` (`max_files must be >= 1`), oder mindestens `truncated: {"dropped": N, "of": M, "hint": …}` + `status: partial`.
**Fixvorschlag:** zentrale Normalisierung im Guard (`namespaces.py`): `0` → `None`/`sys.maxsize` bevor der Handler sieht; in den drei Legacy-Handlern dieselbe Normalisierung. Vorbild ist `duplicates max_files=1` — dort existiert der ehrliche `truncated`-Block schon.

### R45-C-02 — Unlesbare Datei sprengt den Handler **(P1)**

`chmod 000` auf einer `.py`-Datei:

```
code_capsule(path="…/fx/locked.py", line=13)
  → PermissionError: [Errno 13] Permission denied: '…/fx/locked.py'   (kein status:error)
code_symbols(path="…/fx/locked.py", pattern="used_func")
  → PermissionError: [Errno 13] Permission denied: '…/fx/locked.py'
```

Der Namespace-Weg ist sauber: `code_search op=symbols` auf derselben Datei → `status:error`, `"Cannot read file: [Errno 13] …"`. Ebenso `code_meta.export` (`No symbols found — 1 file(s) failed, first: … Permission denied`) und `code_complexity` (`Cannot read: [Errno 13]`). Nur die Legacy-Tools `code_capsule` und `code_symbols` fangen den `OSError` nicht — sie lesen ungeschützt: `capsule.py:164` `file_lines = target.read_text("utf-8", errors="replace")`, `symbols_extractor.py:557/559` `total_lines = _count_lines(target.read_bytes())` / `source = target.read_bytes()`. Dieselben Zeilen treffen auch `chmod 000` auf Verzeichnissen und Sockets.
**Soll:** `status:error` mit Pfad und Ursache, wie in den drei genannten Ops.
**Fixvorschlag:** Lesezugriff in `code_capsule`/`code_symbols` über denselben Helper wie die ns-Variante (`_guards`-Read-Guard), nicht `Path.read_text()` direkt.

### R45-C-03 — Legacy-Tools umgehen den Deckel-Guard **(P2)**

Der `< 0`-Guard sitzt in `namespaces.py` und greift deshalb nur für die 42 Namespace-Ops. Die 42 Legacy-Tools bekommen den Rohwert:

```
code_duplicates(path=FX, top_n=-1)      → {"duplicates": [], "total_duplicate_groups": 1}   status: None
code_hot_paths(path=FX, top_n=-1)       → {"top_n": -1, "hot_paths": [], "total_edges": 3}  status: None
code_git_log_symbol(max_count=-1)       → ok (1 Commit)
code_git_log_symbol(max_count=0)        → {"commits": [], "total_commits": 0}   ← falsche Aussage über die Historie
```

`code_git_log_symbol max_count=0` ist der schlimmste Fall: der Payload behauptet `total_commits: 0`, obwohl zwei Commits existieren (`28b3684`, `76efbdb`). Ein Agent, der „hat sich diese Funktion je geändert?" fragt, bekommt „nein".
**Soll:** derselbe Guard für Legacy (`0` = unbegrenzt, `< 0` = Fehler), konsistent zu `code_pr_impact`/`code_timeline`, die `>= 1` erzwingen.
**Fixvorschlag:** Guard aus `namespaces.py:665-679` in eine gemeinsam genutzte Funktion ziehen und im Legacy-Dispatch (`hooks.py`) ebenfalls aufrufen.

### R45-C-04 — `max_files=0` bedeutet dreierlei **(P2)**

| Op | `max_files=0` | `max_files=1` |
|---|---|---|
| `code_review op=duplicates` | 8 Dateien gescannt (= unbegrenzt) | 1 Datei + ehrlicher `truncated`-Block |
| `code_overview` | 8 Dateien (= unbegrenzt) | 1 Datei + `skipped_by_limit: 7` |
| `code_unused_finder` | 8 Dateien (= unbegrenzt) | `partial` + `max_files_limit: 1` |
| `code_search op=search_by_error` | **0 Dateien**, `total: 0`, `status: ok`, kein Hinweis | 1 Datei |
| `code_pr_impact` | `error: max_files must be >= 1 (got 0)` | 1 Datei |

Vier Verhaltensweisen für ein Feld mit einer Guard-Doktrin. Besonders `search_by_error`: „0 Dateien gescannt" ist die einzige Spur; `status: ok` + `total: 0` liest sich wie „kein Fund".
**Soll:** eine Semantik (Vorschlag: `0` = unbegrenzt wie im Guard dokumentiert), durchgesetzt an einer Stelle.

### R45-C-05 — `would_write` ist str, `None` oder bool **(P2)** *(Zusatz-Auftrag Z1)*

```
replace_body(path=Kopie, symbol="used_func", dry_run=True, new_body=<4634 Zeichen>)
  → {"status":"ok","dry_run":true,"diff":"…","would_write":null,"validated":true}
replace_body(... new_body=<kurz>)
  → {"would_write":"\"\"\"Alpha module.\"\"\"\nimport json\n…"}      # str, ganzer Dateiinhalt
refactor(dry_run=True)
  → {"would_write":true, "preview":"…"}                            # bool
safe_delete(dry_run=True)
  → {"would_write":true, "gate":"not evaluated in dry_run …"}      # bool
```

Quelle: `replace_body.py:287` `"would_write": _would_write if len(_would_write) <= 4000 else None`.
Ein Agent, der `if payload["would_write"]:` prüft (bei `refactor`/`safe_delete` die richtige Lesart), interpretiert beim Dry-Run eines großen Bodys „es würde nichts geschrieben" — obwohl der Rewrite syntaktisch geprüft ist und angewendet würde. Der Typwechsel ist zugleich eine Vertragsverletzung über Ops hinweg (gleicher Schlüsselname, drei Typen).
**Soll:** `would_write` bleibt bool (wie `refactor`/`safe_delete`), der Text wandert in ein anderes Feld (`preview`, wie bei `refactor`), oder bei > 4000 Zeichen `preview_truncated: {"bytes": N, "hint": …}` statt `None`.
**Fixvorschlag:** `"would_write": True, "preview": _would_write if len <= 4000 else None, "preview_omitted": len > 4000`.

### R45-C-06 — Unlesbare/binäre Datei → `status:ok` mit falschem Grund **(P2)**

```
code_graph op=callers(path="…/fx/locked.py", line=42)        # chmod 000
  → {"status":"ok","callers":[],"note":"Could not identify call sites via LSP/AST. Use code_references for raw usages."}
code_lsp op=document_symbols(path="…/fx/locked.py")
  → {"status":"ok","symbol_count":0,"note":"No document symbols returned (LSP server may not support textDocument/documentSymbol)"}
```

Die Logzeile desselben Laufs nennt die echte Ursache: `open_document: failed to read …/fx/locked.py` (bzw. `get_bridge: … is not a regular file`). Der Payload nennt stattdessen eine fehlende Server-Fähigkeit oder fehlende Call-Sites. Für `callers` ist das eine **falsche Negativ-Antwort** (die Datei ist unlesbar, nicht aufruferfrei), für `document_symbols` eine falsche Ursache.
**Soll:** Ursache durchreichen (`status:error` oder `ok` + `skipped: {"reason":"unreadable", …}`), mindestens aber den Lesefehler nennen.
Als Kontrast richtig: `code_lsp op=definition(binary)` → `status:ok` + `warning: "Unsupported language for …"` + `hint`.

### R45-C-07 — `line`-Obergrenze fehlt bei `callers`/`impact` **(P2)**

```
code_graph op=callers(path=alpha.py, line=1000000000) → {"status":"ok","callers":[]}
code_graph op=callers(path=alpha.py, line=56)         → {"status":"ok","callers":[]}   # Datei hat 55 Zeilen
code_graph op=impact (… line=1e9/99999)               → {"status":"ok","files_affected":[],"reference_count":0}
```

Nachbar-Ops machen es richtig: `code_capsule`/`code_explain`/`code_definition`/`code_references`/`code_git_log_symbol` antworten
`"line 1000000000 is outside alpha.py (1..55) — the file has 55 lines. Pass the 1-based line of the declaration."`
`line < 1` wird bei `callers`/`impact` korrekt abgelehnt (`line must be >= 1 (got 0)`), nur die Obergrenze fehlt — also eine Lücke in der 0.6.116-Reparatur „line-Bounds über 15 Ops".
**Fixvorschlag:** dieselbe `_LINE_HINT`-Bounds-Prüfung, die `_guards.py:95` schon bereitstellt, auch für diese beiden Ops.

### R45-C-08 — `depth=0` verkleinert den Scan still **(P2)**

```
code_metrics(depth=0)          → total_files: 2, total_lines: 55    (depth=1: 8 Dateien; 1e9: 9)
code_metrics(depth=-1)         → error
code_cycle_detector(depth=0)   → total_files: 3, total_edges: 0     (default: 10 Dateien, 3 Kanten)
code_hot_paths(depth=0)        → total_edges: 0, hot_paths: []      (default: 3 Kanten, 1 Pfad)
```

`status` bleibt `ok` (bei `code_metrics`/`code_cycle_detector`/`code_hot_paths` gibt es gar kein `status`-Feld, siehe R45-C-11), es gibt keinen `truncated`-Block und keinen Hinweis, dass nur ein Teilbaum betrachtet wurde. `depth=0` ist damit ein stiller Teilscan, der wie ein Gesamtergebnis aussieht — bei `metrics` sinkt `total_files` von 9 auf 2, ohne dass irgendwo „2 von 9" steht.

### R45-C-09 — `code_overview`: Zähler ≠ Listenlänge, `ok` trotz innerem Fehler **(P2)**

```
code_overview(path=FX)
  → {"status":"ok","count":7,"skipped_by_limit":0,"files":[ …8 Einträge… ]}
     files[1] = {"status":"error","error":"Cannot read file: [Errno 13] Permission denied: …/locked.py"}
```

`count: 7` zählt offenbar nur die erfolgreichen Dateien, `files` hat 8 Einträge, `skipped_by_limit: 0` sagt „nichts übersprungen", und der Top-Level-Status ist `ok`, obwohl eine Datei nicht gelesen werden konnte. Dasselbe Bild über alle Läufe (`empty_path`, `max_files=0`, `max_files=1e9`): immer `count 7` / `files 8`.
**Soll:** `count` = `len(files)` oder ein eigenes Feld `count_ok`; bei inneren Fehlern `partial: true` + Grund (der Vertrag aus 0.6.113/0.6.116).

### R45-C-10 — `path=""` wird still zum Arbeitsverzeichnis **(P2)**

```
code_symbols(path="")        → path: "/home/jo/.hermes/cache/scratch/r45-code-intel/laneC", file_count: 47, total_symbols: 94
code_export(path="")         → total_files: 143, total_symbols: 875, len 186 610 Zeichen
code_complexity(path="")     → mode: "directory", total_files: 120, total_functions: 290
code_unused_finder(path="")  → files_scanned: 147, total_unused: 48, status: ok
```

Kein Fehler, kein Hinweis — der leere Pfad wird gegen das CWD aufgelöst (der Payload nennt hinterher das CWD als `path`, was den Eingriff immerhin sichtbar macht, aber erst nach dem Scan). Die Namespace-Variante lehnt ab: `code_search: op 'symbols' requires path (got: …)`; `code_git git_blame` sagt `requires path`; `code_git_blame` sagt `Not a file: `.
**Soll:** leerer Pfad = Fehler wie im ns-Pfad, mit `path_hints`.

### R45-C-11 — 13 Legacy-Ops ohne `status` **(P3)**

Nie ein `status`-Feld: `code_blast_radius`, `code_capsule`, `code_complexity`, `code_cycle_detector`, `code_dependency_graph`, `code_duplicates`, `code_export`, `code_generate_tests`, `code_hot_paths`, `code_impact`, `code_metrics`, `code_search_by_error`, `code_symbols`.
Ursache: `_ensure_status` wird nur in `namespaces.py:1009` angewandt. Ein Agent, der — wie im Runde-6-Vertrag festgelegt — auf `status` verzweigt, muss für diese 13 Tools raten. (Der ns-Pfad ist dagegen vollständig: alle 42 Ops tragen `status`.)

### R45-C-12 — `cap_output` deckelt nur den ns-Pfad **(P3)**

Kein einziger Payload enthält die Stub-Form `{truncated, bytes, hint, keys}`; der größte ist `code_export(path="")` mit **186 610 Zeichen** (≈ 23 × 8 KB), gefolgt von `code_symbols` (42 602) und `code_pr_impact` (18 295, siehe unten). `cap_output` wird ausschließlich in `namespaces.py:852` (batch) und `namespaces.py:1009` (Op-Pfad) aufgerufen — die 42 Legacy-Tools liefern ungedeckelt.
Zusatz: auch der ns-Pfad ist nicht wasserdicht — `code_pr_impact(max_files=1)` liefert 18 295 Zeichen, weil der Fehlertext den kompletten `git diff`-Hilfetext enthält (`git diff failed: Warnung: Kein Git-Repository…`). `cap_output` greift dort offenbar nicht auf dem Fehlerzweig.

### R45-C-13 — `git_blame limit=0`: Echo nennt einen fremden Wert **(P3)**

```
code_git op=git_blame(limit=0)   → {"limit":200, "limit_requested":200, "blamed_lines":34, "status":"partial"}
code_git op=git_blame(limit=1)   → {"limit":1,   "limit_requested":1}
code_git op=git_blame(limit=1e9) → {"limit":200, "limit_max":200, "limit_requested":1000000000}
```

Bei `0` wird still auf den Default 200 hochgesetzt — und `limit_requested` behauptet dann `200`, obwohl `0` gesendet wurde. Bei `1e9` ist es korrekt (`limit_requested` = 1e9, `limit_max` = 200). `limit=-1` wird sauber abgelehnt (`line must be >= 0 (0 = whole file), got -1`).
**Fixvorschlag:** `limit_requested` immer aus dem Rohwert, `limit` aus dem Effektivwert.

### R45-C-14 — `fmt`-Enum inkonsistent **(P3)**

```
code_meta op=export(fmt="bogus_mode")  → error "does not accept fmt='bogus_mode' (valid: json, markdown, summary)"   ✔
code_meta op=export(fmt="")            → error                                                                      ✔
code_meta op=export(fmt=None)          → ok (still json)                                                            ✘
code_export(fmt="bogus_mode")          → ok (still json), kein Fehler                                               ✘
```

Der ns-Guard prüft `fmt` nur, wenn der Wert nicht `None` ist; die Legacy-Variante prüft gar nicht. `code_graph op=dependency_graph(format=…)` arbeitet korrekt (`dot` und `""` abgelehnt, `mermaid`/`json` angenommen).

### R45-C-15 — `batch_refactor` nach Restore: Zähler fehlen bzw. widersprechen **(P3)** *(Zusatz-Auftrag Z2)*

Ausgelöster Fall (`rewrite: "y = ($A"`, `dry_run: false`, ast-grep-Pfad, 1 Datei restauriert):

```json
{"status":"partial","path":"…","pattern":"y = $A","rewrite":"y = ($A","dry_run":false,
 "used_ast_grep":true,"files_restored":1,"files_pre_existing":0,
 "parse_errors":[{"path":"…/alpha.py","error":"SyntaxError at line 8: '(' was never closed","restored":true}],
 "error":"1 Datei(en) haetten nach dem Rewrite nicht mehr geparst. 1 wurden aus dem Snapshot zurueckgenommen. …",
 "hint":"Rewrite begrenzen …"}
```

Der Snapshot-Zweig (`batch.py:1014-1030`) meldet **nur** `files_restored` — `files_scanned`, `files_changed`, `changes_applied` und `files_actually_changed` fehlen komplett. Ein Agent kann nicht unterscheiden, ob 1 von 1 oder 1 von 50 Dateien getroffen wurde. Der andere Zweig (`batch.py:1243-1264`) setzt `files_changed: len(files_changed)` **ohne** die restaurierten Dateien abzuziehen, während `files_actually_changed` zwei Zeilen später korrigiert wird (`max(0, files_actually_changed - _restored)`, Zeile 1256) — dort stehen nach einem Restore zwei widersprüchliche Zähler im selben Payload. Dieser Zweig war im Fixture nicht auslösbar (ast-grep übernimmt), der Widerspruch ist deshalb quellcode-belegt, nicht empirisch: **Beleg-Grad „gelesen", nicht „gemessen"**.
**Fixvorschlag:** `files_changed` in Zeile 1253 ebenfalls um `_restored` bereinigen (oder in `files_written`/`files_restored` trennen) und den Snapshot-Zweig mit denselben Zählern ausstatten.

### R45-C-16 — `symbols`: falsche Diagnose bei nicht passendem `pattern` **(P3)**

```
code_search op=symbols(path=alpha.py)                    → symbol_count 15
code_search op=symbols(path=alpha.py, pattern="used")    → symbol_count 2   (used_func, unused_func)
code_search op=symbols(path=alpha.py, pattern="temp")    → symbol_count 0,
   message: "No symbols found. File may be empty or language not supported."
```

`pattern` ist dokumentiert (`op=help query=symbols`: `optional: include_body, kind, language, max_results, pattern`; Schema: „Simple text pattern to filter captured nodes (substring match)"). Der Filter ist also legitim — die Meldung ist es nicht: sie nennt leere Datei oder fehlende Sprachunterstützung als Ursache, obwohl 15 Symbole vorhanden sind und nur der Filter nicht greift. Dasselbe Muster trifft `code_search op=search` (`match_count: 0` + gleicher Text).

### R45-C-17 — `None`-Felder: zwei legitim, eines irreführend **(P3)** *(Zusatz-Auftrag Z3)*

- `code_git op=blame` + `character`: Der Parameter wird ignoriert (`ignored_fields: ["character"]`, `hint: "this op does not read: character"`) und ändert das Ergebnis nicht (50 Zeilen, identisch ohne `character`). **Legitim** — Blame kennt keine Spalte, und der Payload sagt es explizit.
- `code_graph op=blast_radius` + `depth_note`: Feld erscheint bei `depth=2` nicht als `None`, sondern gar nicht; `depth` wird als `ignored_fields` gemeldet. Kein `None`-Wert im Payload → **kein Befund** (Screening-Artefakt).
- `code_insert_after`/`code_edit op=insert_after` `raw_code: null`: `insert.py:110` `"raw_code": code if code != block else None`. Bei `code="# note\n"` ist `code == block` → `raw_code: null`, während `insertion` den vollständigen Text trägt. Kein Datenverlust, aber die Semantik („Rohfassung, falls sie von der eingefügten Fassung abweicht") ist nirgends dokumentiert — ein Agent liest `null` als „kein Code eingefügt". **P3, Vertragstext.**

---

## BELEGT GRÜN

Diese Verträge halten der Prüfung stand (jeweils mit Gegenprobe):

1. **Unbekannter Op** in allen 7 Namespaces → `status:error` mit vollständiger Op-Liste (`code_search: unknown op 'definitely_not_an_op'. One of: search, symbols, …`) und `help`-Block.
2. **Unbekannter Parameter** im ns-Pfad → wird nicht verschluckt, sondern als `ignored_fields` + `hint: "this op does not read: …"` gemeldet (20–24 Felder je Op, in jedem Payload nachweisbar).
3. **Enum-Validierung** im ns-Pfad: `kind='bogus_kind'` → `does not accept kind='bogus_kind' (valid: all, function, class, method, …)`; `kinds=['bogus']` für `unused_finder` dito (der R17-10-Fix für Listen-Enums hält).
4. **`line`-Untergrenze** überall: `line=0` und `line=-1` → `line must be >= 1 (got 0) — pass the 1-based line number of the declaration`; `code_git_log_symbol`/`code_timeline` mit eigener Formulierung (`line is 1-based and required`).
5. **`line`-Obergrenze** bei `capsule`, `explain`, `definition`, `references`, `action`, `git_log_symbol`, `timeline`: `line 1000000000 is outside alpha.py (1..55) — the file has 55 lines.`
6. **`path`-Fehlerfälle** für `missing`/`dangling`/`relative` über 20 Ops: `Path not found: …` (Legacy teils mit `Tipp: relative Pfade werden gegen das Arbeitsverzeichnis aufgeloest`). Verzeichnis-statt-Datei wird erklärt statt geraten: `'…/emptydir' is a directory — pass directory=true to scan it (hot_paths and metrics take a direct…)`.
7. **`max_files`-Deckel mit ehrlichem Stub**: `duplicates(max_files=1)` → `status:partial`, `files_available:8`, `max_files_reached:true`, `truncated:{"dropped":7,"of":8,"hint":"raise max_files= to scan the whole tree"}`; `unused_finder(max_files=1)` → `partial` + `max_files_limit:1`; `overview(max_files=1)` → `skipped_by_limit:7`.
8. **`-1`-Ablehnung im ns-Pfad**: `expects top_n >= 0 — got -1; 0 means unlimited, a negative value is not a short form for it` (für `top_n`, `max_files`, `max_findings`, `limit`).
9. **`0`-Ablehnung mit klarer Begründung** dort, wo 0 keinen Sinn hat: `pr_impact: max_files must be >= 1 (got 0)`, `timeline: max_commits must be >= 1 (got 0); default is 15.`
10. **Mehrdeutiger Symbolname** wird nicht geraten: `Symbol 'used_func' is ambiguous under …: link_alpha.py:13 (function); pkg/alpha.py:13 (function) — pass line=` (Symlink im Baum erkannt).
11. **`fmt`-Enum** im ns: `bogus_mode`/`panel`/`""` abgelehnt, `markdown`/`summary`/`json` angenommen.
12. **Binärdatei** wird nicht als Code verkauft: `code_graph op=complexity` → `Could not detect language`; `code_lsp op=definition` → `ok` + `warning: "Unsupported language for …"`.
13. **`git_blame`-Deckel**: `blamed_lines: 50` bei `limit: 50` in einer 59-Zeilen-Datei, `status: partial`, `limit_requested`/`limit_max` als Echo — der 0.6.121-Fix hält (nur der `0`-Fall, siehe R45-C-13, ist falsch beschriftet).
14. **`workspace_symbols`**: `query="parse_config"` in einem Baum ohne diesen Namen → `total_found: 0`, aber mit `method`, `reason`, `files_skipped: 2`, `skipped: {"unreadable": 2}` und `warning` — ein ehrliches Null.
15. **`code_meta.export`** bei unlesbarer Datei: `error: "No symbols found — 1 file(s) failed, first: …/locked.py: [Errno 13] Permission denied"` (nennt Ursache und Datei).
16. **`code_graph op=dependency_graph`** mit `format`/`direction`: Schema lehnt `direction="both"` korrekt ab (bekannter Nicht-Befund bestätigt), `format=dot`/`""` ebenfalls.
17. **`code_review op=duplicates` + `min_lines=1e9`** → `duplicates: []`, `total_functions: 0`, `total_duplicate_groups: 0` — die Zähler gehen konsistent mit der Liste auf 0 (kein stiller Rest).

---

## WIDERLEGT

Geprüfte Verdachtsfälle, die **keine** Befunde sind:

1. **`code_lsp op=implementations` / `linked_editing`** liefern `status:error` mit JSON-RPC-`-32601` — bekannte, akzeptierte Leerantwort, unverändert.
2. **`code_graph op=dependency_graph` mit `direction="both"`** — Schema lehnt korrekt ab.
3. **`pattern` filtert `op=symbols`** — kein unautorisierter Filter: `pattern` ist in Schema und `op=help` deklariert (`substring match`), 15 → 2 Symbole bei `pattern="used"` ist gewollt. Nur die Fehlmeldung ist falsch (R45-C-16, P3).
4. **`code_search op=symbols` mit `kind="class"` liefert 0** — Fehlalarm meines ersten Durchlaufs: Ursache war der gleichzeitig gesendete `pattern="temp"` (Bisektion in `p18_bisect` über 23 Einzelfelder). `kind="class"` allein → 1 Symbol (`Widget`), `kind="function"` → 5, `kind="method"` → 2, `kind=None` → 15.
5. **`code_graph op=blast_radius` + `depth_note = None`** — Feld ist im Payload gar nicht vorhanden; `depth` erscheint als `ignored_fields`. Screening-Artefakt.
6. **`code_git op=blame` + `character`** — legitim ignoriert, mit `ignored_fields`/`hint` deklariert.
7. **`duplicates.max_files=0`** — **kein** stiller Nulllauf: es werden 8 Dateien gescannt, also faktisch „unbegrenzt" wie im Guard versprochen. Der eigentliche Bruch ist die Uneinheitlichkeit gegenüber `search_by_error` (R45-C-04), nicht dieser Op.
8. **`workspace_symbols` immer `total_found: 0`** — Fehlalarm: mein Parameterpool setzte `query="parse_config"`, das im Fixture nicht existiert. Mit passendem `query`/ohne Filter findet der Op Symbole; das Null war korrekt und begründet.
9. **`code_meta op=export` mit `max_results=1e9`** — keine Kürzung, `partial` kommt aus der unlesbaren Datei (`file_error_details: 1`), nicht aus einem Deckel.
10. **`code_git op=git_blame` mit `line=56`/`1e9`** — liefert 29 bzw. 26 Zeilen ab der angegebenen Position; kein Bounds-Fehler nötig, weil der Op „ab Zeile N" liest und das Ende erreicht (kein `None`, keine falsche Behauptung).
11. **`code_edit op=action` + `character`** — `character` wird als `ignored_fields` gemeldet; der Op braucht keine Spalte.
12. **`cap_output`-Stub `{truncated,bytes,hint,keys}`** existiert in keinem meiner 1389 Records — das ist kein Beleg gegen den Deckel (er greift erst oberhalb 8 KB im ns-Pfad), sondern der Grund für R45-C-12 (Legacy ungedeckelt).

---

## Abdeckung der Prüfaufträge (1)–(10)

| Auftrag | Status | Wo |
|---|---|---|
| (1) Deckel `0`/`-1`/`1`/`1e9` für `limit`/`max_*`/`top_n` | geprüft, 12 Deckelfelder × 4 Werte × alle Ops | R45-C-01, -03, -04, -08 · GRÜN 7, 8, 9 |
| (2) Zähler gegen Listenlänge | geprüft über alle Listenfelder (`total*`, `count`, `*_count`, `shown`, `scanned`) | R45-C-01, -09, -15 · GRÜN 7, 17 |
| (3) `status`/`partial`-Vertrag, Sub-Fehler im Envelope | geprüft | R45-C-09, -11 · GRÜN 14, 15 |
| (4) `cap_output` (8 KB) | geprüft: kein Stub in 1389 Records, Legacy ungedeckelt | R45-C-12 |
| (5) Pfad-Fehlerfälle (leer, Verzeichnis, fehlend, relativ) + `path_hints` | geprüft, 12 Varianten × 20 Ops | R45-C-10 · GRÜN 6, 10 |
| (6) Dateiarten (unlesbar, leer, binär, ohne Sprache, Symlink) | geprüft | R45-C-02, -06 · GRÜN 12 |
| (7) `format` json/panel + Enum-Ablehnung | geprüft | R45-C-14 · GRÜN 11 |
| (8) unbekannter Op / unbekannter Parameter | geprüft, alle 84 Aufrufpunkte (42 ns-Ops + 42 Legacy) | GRÜN 1, 2 |
| (9) `line`/`character` außerhalb (0, -1, 1e9, letzte+1) | geprüft, 19 Ops | R45-C-07 · GRÜN 4, 5 |
| (10) Schema-deklariert, Handler ignoriert (`ignored_fields`) | geprüft; `symbols.pattern` war der einzige Kandidat und ist legitim deklariert | R45-C-16 · GRÜN 2 · WIDERLEGT 3, 4 |

---

## Offene Punkte / Empfehlung für Runde 46

- R45-C-15 (Fallback-Zweig `batch.py:1253`) ist quellcode-belegt, nicht ausgelöst: ein Fixture mit deaktiviertem ast-grep (`used_ast_grep: false`) würde den Widerspruch `files_changed` vs. `files_actually_changed` sichtbar machen.
- Die drei P1/P2-Klassen (Deckel-`0`, Legacy ohne Guard, Legacy ohne `status`) haben **eine** gemeinsame Wurzel: der Wrapper `namespaces.py:1009` (`_ensure_status` + `_reconcile_count` + `cap_output`) existiert nur für 42 von 84 Ops. Ein Zugriffspunkt für beide Schichten würde R45-C-01/03/04/11/12/14 in einem Schritt schließen.
