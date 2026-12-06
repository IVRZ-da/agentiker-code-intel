# Bughunt Runde 32 — Achse C: Grenzargumente und Vertragsbrüche

**Auftrag:** Klasse „`status: ok`, aber Ergebnis falsch/leer/inkonsistent“ und
„Traceback statt `fmt_err`“ quer über die 70 Ops messen — mit Schwerpunkt auf
`max_results`/`limit`, `line`/`character`, Pfad-Grenzfällen, Sonderdateien,
`format`-Wechsel, `cap_output`-Deckel und Aufruf-Verträgen.

**Messumgebung (Frischprozess, je Achse ein eigener Prozess):**

```
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/.hermes/plugins \
    HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 axisN.py
```

Plugin: `/home/jo/.hermes/plugins/code_intel/__init__.py` (0.6.90), Python 3.13.
Dispatcher wie im Rezept (`build_catalog`, `set_output_mode("json")`), jeder
Aufruf mit `signal.alarm(N)` (Default 20 s, Langläufer 45/90 s) und
`faulthandler.dump_traceback_later` für Stack-Beweise.
Fixtures: `proj/` (85 Py-Dateien, `bulk.py` mit 250 Zuweisungen → 990
`return`-Treffer), `special/` (0-Byte-Datei, Datei ohne Endung, PNG-Bytes, Name
mit Leerzeichen+Umlaut, `os.mkfifo`-FIFO), `links/` (Symlink auf Datei und auf
Verzeichnis), `gitproj/` (ein Commit + eine geänderte Datei).
Harness: `/home/jo/.hermes/cache/scratch/r32/c/` (`lib.py`, `fixtures.py`,
`axis1..7.py`, `detail.py`, `longp.py`, `cap.py`, `fin.py`, `last.py`,
Rohdaten in `res/*.jsonl`).

**Umfang: 292 Einzelaufrufe, davon 248 in der JSONL-Matrix** (axis1 60,
axis2 36, axis3 39, axis4 24, axis5 17, axis6 46, axis7 26) plus 44 gezielte
Detail-/Langlauf-Aufrufe. **Kein einziger Traceback** ist aus einem Handler
entkommen: `namespaces.py:835` fängt `Exception` und liefert `fmt_err`. Die
Befunde unten sind daher fast alle „sichtbarer Fehler“ oder „stiller Erfolg“,
nicht Crashes.

---

## 1. Messmatrix `max_results` / `limit`

Schema-Zusage (`code_search.parameters.max_results`): *„Maximum results to
return (default: 200, use 0 for unlimited)“*. Gemessen (Auszug, vollständig in
`res/axis1.jsonl`):

| Op | Argument | erwartet | gemessen | Urteil |
|---|---|---|---|---|
| search (Datei, 3 Treffer) | 0 | alle 3 | 3, `match_count=3`, `ok` | ok |
| search (Verzeichnis, 990 Treffer) | 0 | unbegrenzt finden | `match_count=990`, 24 geliefert, `truncated {dropped:966, of:990}`, `partial` | ok (Deckel sichtbar) |
| search (Verzeichnis) | -1 | undefiniert | wie 0 → 990 | siehe C16 |
| search (Verzeichnis) | 1 | 1 | 1 | ok |
| search (Verzeichnis) | 10⁹ | alle | 990 gefunden, 24 geliefert | ok |
| search (Verzeichnis) | `'10'` | Typfehler | `error: expects max_results to be integer — got str '10'` | ok |
| search (Verzeichnis) | `None` | Default | **50** Treffer, `match_count_is_capped: true` | C15 (Default 50 ≠ 200) |
| symbols | 0 / -1 / 10⁹ | alle 6 | 6 | ok |
| symbols | 1 | 1 | 1, `symbol_count` bleibt 6 | ok |
| references | 0 / -1 / 10⁹ | alle 6 | 6 | ok |
| callers | 0/-1/1/10⁹/`'10'` | wirken | **alle identisch 3**, `ignored_fields:["max_results"]` | C15b (Feld nicht gelesen) |
| complexity (directory) | 0/-1/1/10⁹ | wirken | **immer 50 Hotspots**, `ignored_fields:["max_results"]`, `total_functions=248`, kein `truncated` | **C2** |
| unused_finder | 0/-1/1/10⁹ | wirken | identisch (`files: []`), ignoriert | C15b |
| metrics | 0/-1/1/10⁹ | wirken | identisch (5 Zeilen), ignoriert | C15b |
| workspace_summary | 0/-1/1/10⁹ | wirken | identisch, ignoriert (nur `code_meta`-Schema kennt `max_results`) | C15b |
| workspace_summary | `'10'` | Typfehler | `error` (Gruppen-Validierung) | ok, aber inkonsistent zu den ignorierten Zahlen |
| workspace_symbols | 0 | unbegrenzt | 160 gefunden, 33 geliefert, `truncated {dropped:127, of:160}` | ok |
| workspace_symbols | 1 | 1 | 1, `truncated: true` (**bool**) | C12 |
| workspace_symbols | 10⁹ | alle | 33 geliefert (Deckel) | ok |
| git_blame | `limit=0` | 0 = unbegrenzt | **0 Zeilen, `ok`** | **C7** |
| git_blame | `limit=-1` | – | `error: limit must be >= 0 (0 = no lines)` | C7/C16 |
| git_blame | `limit=10⁹` bzw. 201 | 201 Zeilen | `limit: 200`, 200 Zeilen, `partial`, **kein `of`/`total`** | C7 |
| overview | `max_files=0/-1/10⁹` | unbegrenzt | identisch (20 Dateien, Cap) | ok |
| overview | `max_files=2` | 2 | 2 | ok |
| search | `max_files=0..10⁹` | – | `ignored_fields:["max_files"]` | ok |
| search | `timeout=0/-1/1` (Großrepo) | wirken | **alle 2,2 s, identisch**, `ignored_fields:["timeout"]` | ok (Feld existiert dort nicht) |
| overview | `depth=0` / `-1` / `10⁹` | 0 evtl. unbegrenzt | 0/-1 → 4 Symbole ohne Kinder; 10⁹ → mit Kindern | C16 (0 = flachste Stufe) |

**Kern:** `0 = unbegrenzt` gilt für `search`, `symbols`, `references`,
`overview.max_files`, `workspace_symbols` — aber **nicht** für `git_blame.limit`
(0 = null Zeilen) und **nicht** für `overview.depth` (0 = flach). `-1` ist
einmal „unbegrenzt“ (search/symbols) und einmal ein Fehler (blame).

---

## 2. Messmatrix `line` / `character`

Datei `pkg/core.py`, 15 Zeilen; `target`@8, `helper`@11, Body von `helper`@12.

| Op | Argument | erwartet | gemessen | Urteil |
|---|---|---|---|---|
| definition | `line=0` | fmt_err (1-basiert) | `status ok`, `method fallback`, `warning "Could not extract an identifier…"`, **kein `definitions`-Feld** | C5 |
| definition | `line=-1` | fmt_err | dito, `query.line=-1` | C5 |
| definition | `line=1e9` | fmt_err (hinter Dateiende) | dito, `query.line=1000000000` | C5 |
| definition | `line=8, character=0` | – | **funktioniert**: `definitions[0] = core.py:8:5` | inkonsistent zu hover |
| definition | `line=8, character=-1/1e9` | fmt_err | ok + warning, kein `definitions` | C5 |
| definition | `line=None` | Pflichtfehler | `error: requires line` | ok |
| definition | `path=<Verzeichnis>, line=8` | fmt_err | **`status ok` + `warning "Unsupported language for <dir>"`, kein `definitions`** | C5 |
| references | `line=0/-1/1e9` | fmt_err | `status ok`, warning, **kein `references`-Feld** | C5 |
| references | `character=0` | – | funktioniert (6 Treffer) | ok |
| references | `character=-1/1e9` | fmt_err | ok + warning, kein Feld | C5 |
| hover | `line=0` | fmt_err | `ok`, `hover: ""`, **keine Warnung** | C4 |
| hover | `line=-1/1e9` | fmt_err | `ok`, `hover: ""` | C4 |
| hover | `line=9, character=0` | Spalte 1 (1-basiert) | `ok`, `hover: ""` (`(character or 1)-1` → 0-basiert 0) | C4 |
| hover | `line=9, character=1e9` | fmt_err | **`ok`, `hover` = Docstring von `int(...)`**, 795 B — falsches Symbol, keine Warnung | **C4** |
| completion | `line=0/-1/1e9` | fmt_err | `error: No completions at position` | ok |
| capsule | `line=0` | fmt_err (0 ungültig) | `error: 'line' oder 'symbol' fehlt` (0 ist falsy) | C5 |
| capsule | `line=-1` | fmt_err | **`status ok`, `symbol:null`, `reference_count:0`, `files_affected:0`** | **C5** |
| capsule | `line=1e9` | fmt_err | ok, alles null | C5 |
| capsule | `line` + `symbol` | – | `line` gewinnt, `symbol` still verworfen | C3 (Muster) |

`line=0` wird in `capsule` als „fehlt“ behandelt (`capsule.py:200`), in
`definition`/`references` als `-1` an den LSP durchgereicht
(`tools_core.py:86`) und in `hover` als `-1` ohne jede Prüfung
(`tools_handler.py:787`). Drei Ops, drei Semantiken für dieselbe Zahl.

---

## 3. Messmatrix `path`

| Fall | Op | erwartet | gemessen | Urteil |
|---|---|---|---|---|
| `path=""` | overview/symbols/search/unused_finder/git_blame/definition | Pflichtfehler | `error: op '…' requires path (got: nothing)` | ok (7/7) |
| `path=""` | **metrics** | Pflichtfehler | **`ok`, analysiert CWD**: `path=/…/r32/c`, 112 Dateien, 2299 Zeilen | C17 |
| `path="/"` | overview/symbols | fmt_err „zu groß/root“ | **kein Fehler**, läuft in den Timeout (20 019 ms, Alarm); Meldung `op failed: timeout` | C9 |
| `path="/"` | metrics | fmt_err | **106 555 ms** (Alarm bei 20 s wirkungslos), dann `Permission denied /proc/thread-self` | **C9** |
| `path="/"` | search | fmt_err | **`ok`, „No matches found in directory.“, `files_scanned: 0`**, `scan_truncated: true` (5,0 s) | C8 |
| `path="/"` | workspace_summary | fmt_err | `error: Permission denied '/lost+found/package.json'` | ok (Meldung leakt Pfad) |
| nicht existent | alle 7 Kategorien | fmt_err | `Path not found` / `unused_finder: path not found` | ok (0 Tracebacks) |
| relativ (`proj/pkg/core.py`) | symbols | gegen CWD | `ok`, aufgelöst | ok |
| relativ (`../../proj/…`) | symbols | fmt_err | `Path not found` + Tipp | ok |
| Leerzeichen+Umlaut | symbols/overview | ok | `ok`, 6 Symbole | ok |
| Symlink auf Datei | symbols/overview/definition | Ziel-Datei | `ok`, identische Antwort (881/1219/763 B) | ok |
| Symlink auf Verzeichnis | search/unused_finder | Scan des Ziels | `ok`, 4952 B — **byte-identisch** zum echten Verzeichnis | ok |
| Verzeichnis bei Datei-Op | symbols | fmt_err | **`partial`**, 15 Dateien als `results[]` (still Multi-Datei-Modus) | C5b |
| Verzeichnis bei Datei-Op | capsule | fmt_err | `error: Unsupported language for '<dir>'` (irreführend) | P3 |
| Verzeichnis bei Datei-Op | definition | fmt_err | **`ok` + warning, kein `definitions`** | C5 |
| nicht-Repo | git_blame/git_diff_file | fmt_err | `Not inside a git repository: …` | ok |
| Verzeichnis bei git-Op | git_blame | fmt_err | `Not a file: …` | ok |

---

## 4. Messmatrix Sonderdateien

| Datei | Op | gemessen | Urteil |
|---|---|---|---|
| 0 Bytes | symbols | `ok`, `total_lines: 0`, `symbol_count: 0`, `message "File is empty (0 bytes)."` | ok (R9-P3 behoben) |
| 0 Bytes | overview | `ok`, `total_lines: 0`, gleiche Meldung | ok |
| 0 Bytes | capsule/definition | `error` bzw. `ok` + warning | C5 |
| ohne Endung | symbols/overview/capsule | `error: Unsupported language … Supported extensions: …` | ok |
| ohne Endung | definition | **`ok` + warning**, kein `definitions` | C5 |
| PNG-Bytes | symbols/overview/capsule | `error: Unsupported language …` | ok |
| PNG-Bytes | definition | **`ok` + warning** | C5 |
| **FIFO** (`os.mkfifo`) | symbols | **hängt**; 7 s / 45 s / 90 s → immer noch offen, vom äußeren `alarm` abgebrochen. Stack: `symbols_extractor.py:513 target.read_bytes()` | **C1** |
| FIFO | overview | **hängt**; Stack: `overview.py:356 read_bytes()` | **C1** |
| FIFO | definition | hängt (LSP-Client liest die Datei) | C1 |
| FIFO im Verzeichnis | index | **hängt**; Stack: `_import_graph.py:163` | **C1** |
| FIFO im Verzeichnis | workspace_symbols | hängt (20 s, Alarm) | C1 |
| FIFO im Verzeichnis | search/metrics/unused_finder/overview | `ok` in 4–20 ms (eigene Scanner, kein `open` der FIFO) | ok |
| FIFO | git_blame | `error: Not a file` | ok (Vorbild) |

Der FIFO-Fall ist der einzige **echte Hänger**: `_limits.is_too_large()`
(`_limits.py:60`) prüft nur `st_size` (FIFO = 0) und `overview.py:356` /
`symbols_extractor.py:513` rufen `Path.read_bytes()` ohne `S_ISREG`-Test.
Ein Repository mit einem FIFO (oder Socket/Device) macht `index` dauerhaft
unbenutzbar.

---

## 5. Ausgabeformat und `cap_output`

| Fall | gemessen | Urteil |
|---|---|---|
| `format=json` → `panel` → `text` → `json` (gleicher Prozess) | 7 591 B JSON / 8 000 B Panel / 8 000 B Panel / wieder 7 591 B JSON, identisch zu vorher | Modus wird korrekt zurückgesetzt; **`text` == `panel`** (C19) |
| `format="xml"` | bleibt JSON, `ignored_fields:["format"]` | ok |
| `format="true"` | wird als Ausgabemodus geschluckt, JSON | ok |
| JSON-Deckel, 8 Stressfälle (overview/export/search/security_scan/dependency_graph) | **alle ≤ 8 000 B, alle valides JSON**, jeweils `truncated {dropped, of, hint}` + `status: partial` | ok (kein stummes Abschneiden) |
| `dependency_graph` auf 310-Dateien-Repo | 181 B, `text` auf 60 Zeichen gekürzt („graph LR\n __init__.py --> …“), `truncated {strings:["text"]}`, `partial` | **C11** (R9-01 unverändert) |
| Panel-Deckel (search, 50 Treffer) | exakt 6 000 B, Marker „… truncated (33171 bytes). …“ | ok |
| Panel-Deckel (overview) | exakt 8 000 B | ok |
| **Panel + `max_results=0`** (12 206 Treffer) | **83 068 ms**, Panel 5 464 B, Anzeige `match_count 12206`, **`truncated: False`** | **C10** |
| Panel + `max_results=50` | 49 ms, `truncated: True` | ok |

---

## 6. Messmatrix Aufruf-Verträge

| Fall | erwartet | gemessen | Urteil |
|---|---|---|---|
| unbekannter op (7/7 Dispatcher) | fmt_err + Liste | `error: unknown op 'overwiev'. One of: …` | ok |
| `op` fehlt / `""` / `"   "` | fmt_err | `error: 'op' is required. One of: …` | ok |
| `op="SEARCH"` | fmt_err | `error: unknown op 'SEARCH'` | ok |
| fehlendes Pflichtfeld (overview/definition/workspace_symbols/rename) | fmt_err + Beispiel | `requires path (got: nothing). Fertig: …` | ok |
| `max_results='viele'` / `True` / `2.5` | Typfehler | `error: expects max_results to be integer — got str/bool/float` | ok |
| `line='x'` / `3.7` / `True` | Typfehler | `error: expects line to be integer — got …` | ok |
| `path=123` / `['a']` / `None` | Typfehler | `expects path to be a path string` / `requires path` | ok |
| `kind='banane'`, `kinds=['bogus']`, `direction='seitwaerts'` | Enum-Fehler | `does not accept … (valid: …)` | ok |
| `include_body='yes'` | Typfehler | `expects include_body to be boolean` | ok |
| `kinds='imports'` (String statt Liste) | – | akzeptiert (bewusste Kulanz) | ok |
| Tippfehler `max_result=5` | sichtbar | `ok`, aber `ignored_fields:["max_result"]` + `hint` | ok |
| Tippfehler `symbl=` | Fehler | `line or symbol required`, `ignored_fields:["symbl"]` | ok |
| **`symbol` + `line` gleichzeitig** | Konflikt melden | `line` gewinnt, `symbol` still verworfen (`query` zeigt nur `line`) | **C3** |
| `query` + `pattern` gleichzeitig | Konflikt melden | `query` gewinnt, `pattern` still verworfen | C3 (Muster) |
| `batch` mit fehlgeschlagenem Sub-Op | Fehler sichtbar | Eintrag `ok: true`, `result.status: "error"`; **Top-Level `status: "ok"`** | **C6** |
| `batch` ohne `op` / verschachtelt / >10 | Fehler sichtbar | Eintrag `{"error": …}`, **Top-Level `status: "ok"`** | **C6** |
| `batch`, 12 Ops | Kappung sichtbar | 10 ausgeführt + `{"error":"only first 10 ops executed"}`, `partial` | ok |
| `rename` ohne `dry_run` | kein Write | Datei-Hash unverändert (`c0acecf45074`), `ok` | ok (Default = dry-run) |
| `help` ohne/mit `query`/mit Unsinn | – | Hilfe / `unknown`-Fehler | ok |

---

# Befunde

## R32-C1 — P1 — FIFO/Gerätedatei blockiert vier Ops unbegrenzt (kein interner Timeout)

* `tools/overview.py:356` (`source = target.read_bytes()`)
* `tools/symbols_extractor.py:513` (`source = target.read_bytes()`; der
  `is_file()`-Guard in `:452` sitzt in `_resolve_symbol_line`, nicht im
  Symbols-Pfad)
* `_import_graph.py:163` (Index/`workspace_symbols`)
* `_limits.py:60` (`is_too_large` prüft nur `st_size`; FIFO = 0 Byte → „klein“)

**Reproducer** (Fixture `special/fifo.py`, `os.mkfifo`):

```
code_search op=symbols  path=<special>/fifo.py     # 90 s nicht zurückgekehrt
code_search op=overview path=<special>/fifo.py     # dito
code_lsp    op=definition path=<special>/fifo.py line=1
code_meta   op=index path=<special>               # Verzeichnis mit FIFO
```

Stackbeweis (faulthandler nach 4 s): `pathlib/_local.py:539 open` ←
`read_bytes` ← `symbols_extractor.py:513` bzw. `overview.py:356` bzw.
`_import_graph.py:163`. Mit 45-s- und 90-s-Alarm ebenfalls kein Ergebnis →
es gibt **keinen** internen Deckel; nur das äußere `alarm` beendet den Aufruf.
`git_blame` macht es richtig (`Not a file`, weil `os.path.isfile()` für FIFOs
False ist).

**Fix:** in `_limits.is_too_large` (oder einer neuen `is_readable_regular_file`)
`stat.S_ISREG(st.st_mode)` verlangen und Nicht-Reguläres als
`skip_reason="not_a_file"` melden; zusätzlich vor `read_bytes()` in
`overview.py`/`symbols_extractor.py` prüfen. Alternativ `os.open(..., O_NONBLOCK)`
+ `fstat`. Test: Fixture mit `mkfifo`, Assertion „< 500 ms, `fmt_err`“.

## R32-C2 — P2 — `complexity` kappt hart auf 50 Hotspots ohne Marker und ohne Knopf

`tools/complexity.py:412` (`top = all_results[:50]`), `:416`
(`total_functions: len(all_results)`).

**Gemessen:** `total_functions: 248`, `hotspots: 50`, `status: ok`,
`truncated: null`, `max_results` in `ignored_fields`. 198 Funktionen sind
unsichtbar, und der Agent hat **kein** Argument, sie zu bekommen (`max_results`
wird verworfen, `top_n` gibt es nicht).
**Fix:** `top = all_results[:max_results or 50]` **und** bei Kürzung
`truncated {dropped, of, hint}` setzen (das macht `cap_output` sonst für einen;
hier kürzt der Handler vorher). Test: Verzeichnis mit 100 Funktionen →
`hotspots < total_functions` ⇒ `status: partial`.

## R32-C3 — P2 — `callers` mit `line` + Verzeichnis liefert still „keine Aufrufer“

`lsp/call_hierarchy.py:229-233` (`resolve_target_line(path, line, symbol, …)`
akzeptiert ein Verzeichnis; danach `_resolve_target_and_lang(<dir>, line)`) und
`:263-268` (leeres Fallback-Ergebnis als `fmt_ok` mit `note`).

**Gemessen** (`helper` hat 2 Aufrufer):

| Aufruf | Ergebnis |
|---|---|
| `symbol=helper`, `path=proj` | `caller_count: 2`, `method: fallback_heuristic` |
| `path=proj`, `line=11` (Def-Zeile) | **`callers: []`, `ok`, `note`** |
| `path=proj`, `line=12` (Body) | **`callers: []`** |
| `symbol=helper, line=12` | **`callers: []`, `query: {line: 12}`** — `symbol` still verworfen |
| `path=<datei>, line=11` | `caller_count: 2` (richtig) |

Die in `op=help` beworbene Form `{'op':'callers','path':'src/','line':42}`
(Verzeichnis + Zeile) ist damit die einzige, die nichts findet — mit
`status: ok`. `symbol` + `line` zusammen: `line` gewinnt kommentarlos, obwohl
beide unterschiedliche Symbole meinen können.
**Fix:** Wenn `line` gesetzt ist und `path` ein Verzeichnis ist → `fmt_err`
„`line` needs `path=<file>`; with a directory pass `symbol=`“. Wenn beide
gesetzt sind und `symbol` nicht zur Zeile passt → Fehler oder `ignored_fields`.

## R32-C4 — P2 — `hover` liefert bei ungültiger Spalte ein fremdes Symbol oder stumm `""`

`lsp/tools_handler.py:787` (`lsp_line = int(line) - 1`, ungeprüft), `:790`
(`lsp_char = (character or 1) - 1`), `:797` (`bridge.hover` ohne Bounds-Check),
`:803-809` (`fmt_ok` ohne Warnung bei leerem Text).

**Gemessen** (`core.py:9` = `    return helper(x) + 1`):

| Argument | Antwort |
|---|---|
| `character=1e9` | `status ok`, `hover` = Docstring von `int([x]) -> integer …` (795 B) — **falsches Symbol** |
| `character=0` | `status ok`, `hover: ""` — `(0 or 1)-1 = 0` ⇒ Spalte 1 (Whitespace) |
| `character=-1` | `status ok`, `hover: ""` |
| `line=0`, `line=-1`, `line=1e9` | `status ok`, `hover: ""`, keine Warnung |

`definition` und `references` geben im selben Fall wenigstens
`warning: "Could not extract an identifier at the given position."`.
`hover` ist der einzige Op, der **inhaltlich falsch** antwortet (pylsp klemmt
die Position auf das Dateiende und liefert das nächste Symbol).
**Fix:** gemeinsame Positionsvalidierung vor jedem LSP-Aufruf
(`1 <= line <= total_lines`, `0 <= character <= len(line)`), sonst `fmt_err`
mit Dateilänge; leeres `hover` als `status: "empty"` oder mit `warning`.

## R32-C5 — P2 — Positions-/Pfadfehler in `definition`/`references`/`capsule`: `status ok` ohne Ergebnisfeld

* `lsp/tools_core.py:86` (`lsp_line = int(line) - 1` ohne Prüfung)
* `lsp/heuristics.py:218-233` — Fallback gibt `fmt_ok` **ohne** `definitions`
  zurück (nur `path`, `method`, `warning`)
* `tools/capsule.py:200-206` — `line in (None, "", 0)` ⇒ „fehlt“; `-1` und
  `1e9` laufen weiter und erzeugen ein Null-Record

**Gemessen:**

```
definition  line=0/-1/1e9        -> {"status":"ok","method":"fallback","warning":...}   (kein "definitions")
definition  path=<verzeichnis>   -> {"status":"ok","method":"fallback","warning":"Unsupported language for <dir>"}
references  line=1e9             -> {"status":"ok","method":"fallback","warning":...}   (kein "references")
capsule     line=-1              -> {"status":"ok","symbol":null,"reference_count":0,"files_affected":0,...}
capsule     line=0               -> fmt_err "'line' oder 'symbol' fehlt"   (0 ist falsy)
```

Ein Aufrufer, der auf `status` verzweigt und dann `r["definitions"]` liest,
bekommt `KeyError` — oder, schlimmer, er zählt `len(r.get("definitions", [])) == 0`
und hält „Zeile außerhalb der Datei“ für „kein Treffer“. `capsule` liefert für
`line=-1` ein vollständiges, plausibel aussehendes Null-Objekt.
**Fix:** `1 <= line <= line_count` in `definition`/`references`/`hover`/
`capsule` prüfen (eine Helper-Funktion, alle fünf Ops); bei Kürzung/Fehlen des
Ergebnisfeldes immer `definitions: []` mitliefern und `warning` ⇒ `status:
"empty"`. `capsule.py:200` auf `if line is None or line == 0` umstellen, damit
`-1` nicht durchrutscht.

## R32-C6 — P2 — `batch`: Eintrag `ok: true` auch wenn der Sub-Op scheitert; Top-Level `ok`

`namespaces.py:719` (`"ok": sub_op in ops` — Mitgliedschaft, nicht Erfolg),
`:726-733` (Top-Level durch `_ensure_status`, das nur `error`/`truncated` sieht).

**Gemessen:**

```
batch [{"op":"symbols","path":"/tmp/gibts_nicht.py"},{"op":"overview"}]
 -> batch[0] = {"ok": true, "result": {"status": "error", "error": "Path not found: ..."}}
 -> Top-Level: {"group":"code_search","batch":[...],"status":"ok"}

batch [{"op":"symbols","max_results":"viele"}]
 -> batch[0] = {"ok": true, "result": {"status":"error", ...}},  status: "ok"
batch [{"path": ...}]            -> {"error":"each entry needs 'op'"}, Top-Level "ok"
batch [{"op":"batch"}]           -> {"error":"'batch' cannot nest"},  Top-Level "ok"
```

Drei Ebenen, drei Aussagen; nur die tiefste ist wahr. Ein Agent, der
`status` oder `ok` liest, hält den Batch für gelungen.
**Fix:** `"ok": decoded.get("status") != "error"` (bzw. `== "ok"`), und
Top-Level `status: "partial"`, sobald ein Eintrag `error` oder `status != ok`
trägt. Test: Batch mit einem absichtlich fehlschlagenden Sub-Op.

## R32-C7 — P2 — `git_blame`: `limit=0` heißt „null Zeilen“, `limit>200` wird still gekappt

`tools/blame.py:148-149` (`if limit < 0: fmt_err("limit must be >= 0 (0 = no lines)")`),
`:171` (`limit = min(limit, 200)`), `:208-209` (`parsed[:limit]`).

**Gemessen:**

| Aufruf | Ergebnis |
|---|---|
| `limit=0` | `status ok`, `blamed_lines: 0`, `lines: []` — 15 Zeilen vorhanden |
| `limit=-1` | `error: limit must be >= 0 (0 = no lines), got -1` |
| `limit=201` / `1e9` (1101-Zeilen-Datei) | `status partial`, `limit: 200`, `blamed_lines: 200`, **kein `of`/`total`/`hint`** |

Damit hat `limit` in `git_blame` genau die entgegengesetzte 0-Semantik zu
`max_results` (dort 0 = unbegrenzt). Der 200er-Deckel ist eine stille Kappung:
`partial` ohne Angabe, wie viele Zeilen fehlen.
**Fix:** `0` = unbegrenzt (oder `limit=None` als Default), `-1` ablehnen,
`blamed_lines` + `total_lines` + `truncated {dropped, of, hint}` liefern.

## R32-C8 — P2 — `search path="/"` meldet „No matches“ bei `files_scanned: 0`

`tools/search_extractor.py` (Scan-Budget 3000 Dateien/5 s; kein Root-Guard).

**Gemessen:** `path="/"`, `pattern="zzz_r32_nie"` →
`status ok`, `message: "No matches found in directory."`, `files_scanned: 0`,
`files_with_matches: 0`, `match_count: 0`, `scan_truncated: true`,
`scan_reason: "time_budget"`, nach 5 001 ms. `scan_hint` ist vorhanden, die
Hauptfelder (`status`, `message`) sagen aber „nichts gefunden“, nicht
„nichts geprüft“.
**Fix:** `path` auf `/`, `$HOME`, `/proc`, `/sys`, `/dev` ablehnen
(`fmt_err "refusing to scan <root> — pass a project directory"`); wenn
`files_scanned == 0 and scan_truncated` ⇒ `status: "incomplete"` statt `ok`,
und `message` entsprechend.

## R32-C9 — P2 — kein interner Zeitdeckel für Dateibaum-Läufe (`metrics "/"` = 106 s)

`tools/metrics.py:164` (`code_metrics_tool(path=".", directory=True, depth=5)`)
→ `iter_source_files`; `tools/overview.py:290-305` (Rekursion ohne Deadline).

**Gemessen:** `metrics path="/"` mit gesetztem `alarm(20)` lief **106 555 ms**
und endete mit `Permission denied '/proc/thread-self/root/proc/98/cwd'`; das
Signal wurde erst nach dem C-Loop zugestellt. `overview path="/"` und
`symbols path="/"` brachen nach 20 019 ms mit `op failed: timeout` ab (nur
wegen des äußeren Alarms). In einem Gateway ohne derartigen Alarm ist die
Obergrenze offen.
**Fix:** Deadline in `iter_source_files` (z. B. `time.monotonic()`-Abbruch nach
N Sekunden mit `scan_truncated`-Signal) und Root-Guard wie C8.

## R32-C10 — P2 — Panel-Modus + `max_results=0`: 83 s, und `truncated: False` trotz weggelassener 12 206 Treffer

`namespaces.py:656-680` (Formatwahl) + `_fmt`-Panel-Renderer; `search_extractor.py:147`
(Default 50, `0` = unbegrenzt).

**Gemessen** (Repo mit 301 Dateien):

| Modus | Dauer | Ausgabe | `truncated` |
|---|---|---|---|
| JSON, `max_results=0` | 2 358 ms | 5 369 B | `{dropped:12192, of:12206}` |
| Panel, `max_results=50` | 49 ms | 5 458 B | `True` |
| **Panel, `max_results=0`** | **83 068 ms** | 5 464 B (nur Kopftabelle) | **`False`** |

Der Panel-Renderer formatiert alle 12 206 Treffer, um sie dann wegzuwerfen; die
Anzeige behauptet `match_count 12206` **und** `truncated False`. Ein Aufruf mit
dem vom Vertrag empfohlenen `0` liegt damit über jedem üblichen Client-Timeout.
**Fix:** im Panel-Pfad vor dem Rendern auf `max_items` kürzen (derselbe
`cap_output`-Schritt wie JSON) und `truncated` aus dem Renderer setzen.

## R32-C11 — P2 — `dependency_graph` auf realem Repo: 181 B Metadaten-Stub (R9-01 unverändert)

`_limits.cap_output` Stufe 3 (String-Kürzung).

**Gemessen:** 310-Dateien-Repo → `{"status":"partial","op":"dependency_graph",
"text":"graph LR\n    __init__.py --> __init__.py\n    __init__.py --> query.py\n    __init…","truncated":{"strings":["text"]}}`
= 181 B. Von 310 Dateien sind 3 Kanten sichtbar, abgeschnitten mitten im
Token. Kein Weg, die Restgrafik zu bekommen (`format=mermaid` liefert dasselbe).
**Fix:** bei `text`-Truncation einen zweiten Aufruf mit `max_nodes`/`path`
anbieten und im Stub `total_nodes`/`total_edges` nennen; oder Mermaid in
Teilgraphen zerlegen statt den String zu kürzen.

## R32-C12 — P3 — `workspace_symbols.truncated` ist mal `bool`, mal `dict`

`lsp/tools_handler.py:285` (`"truncated": truncated or stopped` → bool),
`:413` (bool), überschrieben von `cap_output` (dict).

**Gemessen:** `max_results=1` → `"truncated": true` (bool), `status: partial`;
`max_results=0` → `"truncated": {"dropped":127,"of":160,"hint":"…"}` (dict),
gleicher Op, gleicher Prozess. Ein Konsument, der `truncated["dropped"]` liest,
bricht bei der bool-Variante (und umgekehrt).
**Fix:** immer das Dict liefern (`{"dropped": total_found - len(symbols), "of": total_found}`).

## R32-C13 — P3 — `workspace_summary` liefert nicht, was `op=help` verspricht

`tools/workspace.py:216-223` (nur `root`, `type`, `apps[:30]`, `packages[:30]`,
`root_markers`, `top_level_dependencies[:20]`); `op_meta`-Hilfe sagt
„returns: Sprachen, Top-Verzeichnisse, Symbolzaehlung“.

**Gemessen** (Python-Projekt mit 85 Dateien):
`{"type":"project","apps":[],"packages":[],"root_markers":["project_root"],"top_level_dependencies":{}}`
— keine Sprache, kein Top-Verzeichnis, keine Symbolzahl. `apps`/`packages`
sind zudem still auf 30 gekappt.
**Fix:** entweder die Hilfe auf die tatsächliche Ausgabe kürzen oder
`languages`, `top_dirs`, `symbol_count` ergänzen; Kappung als `truncated`
melden.

## R32-C14 — P3 — `overview`: `skipped_by_limit: 0` neben `truncated.dropped: 231`

`tools/overview.py:300-302` zählt nur die `max_files`-Kappung (Default 200,
hier nicht erreicht), `:320` gibt den Zähler aus; die tatsächliche Kürzung
passiert erst in `cap_output`.

**Gemessen:** Verzeichnis mit 85 Py-Dateien → `count: 20`, `files: 20`,
`skipped_by_limit: 0`, `truncated {dropped:231, of:251}`, `partial`
(`count_before_truncation: 251` dank `_reconcile_count`). Zwei Kappungs-Zähler,
von denen einer 0 sagt, während der andere 231 meldet.
**Fix:** `skipped_by_limit` nach dem Cap aus `truncated.dropped` ableiten oder
umbenennen (`skipped_by_max_files`) und im Help-Text erklären.

## R32-C15 — P3 — `max_results`-Default: Schema sagt 200, Implementierung 50

`tools/search_extractor.py:147/188/435/724` (`max_results: int = 50`),
Schema-Text in `code_search.parameters.max_results` („default: 200“).

**Gemessen:** `search` ohne `max_results` auf 990 Treffer → `match_count: 50`,
`match_count_is_capped: true`; `workspace_symbols` ohne Angabe → 50.
**Fix:** Schema-Text auf 50 korrigieren (oder Default auf 200 heben) — ein
Agent, der sich auf „200“ verlässt, plant mit der vierfachen Menge.

## R32-C16 — P3 — `-1` und `0` haben je Op andere Bedeutung

| Op/Feld | `0` | `-1` |
|---|---|---|
| `search/symbols/references.max_results` | unbegrenzt (990) | unbegrenzt (still, `symbols_extractor.py:522` prüft `> 0`) |
| `overview.max_files` | unbegrenzt | unbegrenzt |
| `overview.depth` | flachste Stufe (4 Symbole) | wie 0 |
| `git_blame.limit` | null Zeilen | `fmt_err` |
| `unused_finder.max_files` | unbegrenzt | unbegrenzt |

**Fix:** eine Regel im Schema (`-1` = Fehler, `0` = unbegrenzt) und
`_validate_params` um `>= -1`-Prüfungen ergänzen.

## R32-C17 — P3 — `metrics path=""` analysiert still das Arbeitsverzeichnis

`tools/metrics.py:164` (`path: str = "."`), Dispatcher reicht `""` durch
(`payload.get("path","")`), `Path("")` = `.`.

**Gemessen:** `code_graph op=metrics path=""` → `ok`, `path: "/…/r32/c"`,
`total_files: 112`, `functions_analyzed: 316`. Bei allen anderen Ops ist `""`
ein Pflichtfeld-Fehler.
**Fix:** `path=""` wie „fehlt“ behandeln (`if not path.strip(): fmt_err`), auch
wenn das Feld optional ist.

## R32-C18 — P3 — `query` bedeutet in `code_search` zweierlei

Gruppen-Schema: `query` = „Raw tree-sitter query string“. `op=query` verlangt
dagegen `intent` (`op_meta`-Hilfe: `required: intent`).

**Gemessen:** `op=query path=… query="((("` →
`error: op 'query' requires intent (got: path, query; unbekannt: query)`.
Kein stiller Fehler, aber der Feldname ist im selben Tool doppelt belegt; ein
Agent, der `query` aus dem Schema kopiert, landet im Fehler.
**Fix:** `op=query` in `search_intent` umbenennen oder das Feld `intent` im
Gruppen-Schema ergänzen.

## R32-C19 — P3 — `format="text"` ist ein Alias für `panel`

`namespaces.py:39-43` (`_OUTPUT_MODES` enthält `text`), `_fmt`-Renderer.

**Gemessen:** `format="text"` → 8 000 B Rich-Panel, zeichengleich zum
`panel`-Aufruf davor/danach (gleicher Head
`📄 bulk.py (python, 253 lines) ├── ƒ function bulk`). Wer „reinen Text“ will,
bekommt Boxzeichen.
**Fix:** `text` auf einen plain-Text-Renderer legen oder aus `_OUTPUT_MODES`
entfernen (dann landet es sichtbar in `ignored_fields`).

---

# WIDERLEGT

1. **„JSON wird stumm abgeschnitten“** — 8 Stressfälle (overview, export,
   search, security_scan, dependency_graph, blame) lieferten **immer valides
   JSON ≤ 8 000 B** mit `truncated {dropped, of, hint}` und `status: partial`.
   Der Deckel ist sichtbar; nur `dependency_graph.text` ist inhaltlich
   unbrauchbar (C11).
2. **„Panel-Ausgabe wird ohne Hinweis gekappt“** — Panel endet exakt bei
   6 000/8 000 B mit Marker „… truncated (33171 bytes). …“. (Ausnahme: C10,
   wo der Renderer selbst Treffer wegwirft und `truncated: False` behauptet.)
3. **„Unbekannte Ops / falsche Typen / fehlende Pflichtfelder → Traceback“** —
   46 Vertrags-Fälle, 0 Tracebacks, 0 stille Akzeptanz bei falschen Typen; alle
   mit `fmt_err` + Beispiel/Hilfe.
4. **„Leere Datei meldet `total_lines: 1`“ (R9-P3)** — gemessen
   `total_lines: 0`, `symbol_count: 0`, `message "File is empty (0 bytes)."`.
5. **„`rename` ohne `dry_run` schreibt“** — Datei-Hash vor/nach identisch
   (`c0acecf45074`), `status: ok`.
6. **„Symlink auf Datei/Verzeichnis liefert fremde Ergebnisse“** — Symlink-Datei
   liefert byte-identische Antworten (881/1 219/763 B); Symlink-Verzeichnis
   4 952 B, identisch zum echten Verzeichnis. (Der Schreibpfad ist eine andere
   Achse.)
7. **„`max_results=0` heißt ‚nichts‘ (R8-17, search)“** — gemessen 0 =
   unbegrenzt (990 Treffer, `match_count 990`).
8. **„Doppelte Argumente“** — über die Dict-Schnittstelle strukturell nicht
   darstellbar; ein JSON-Duplikat würde von `json.loads` auf den letzten Wert
   reduziert (Layer-Verhalten, kein Plugin-Befund). Ersatzweise geprüft:
   semantische Doppel (C3), `_raw`+`format` (beide akzeptiert, kein Konflikt).

# Offene Fragen

1. **Gateway-Timeout:** Wie lange darf ein Tool-Call live dauern? C1 (unendlich)
   und C10 (83 s) sind nur dann P1/P2, wenn der Client früher abbricht — dann
   sieht der Agent einen Abbruch ohne `fmt_err`.
2. **`truncated`-Konsument:** Die Hermes-Toolschicht liest `truncated`
   (bool bei `workspace_symbols`, dict sonst). Bricht dort etwas, wäre C12 P2.
3. **`workspace_symbols.total_found`** ist bei erreichter `collect_cap` nur die
   gesammelte Menge (Deckel), kein wahrer Gesamtwert — nicht separat gemessen.
4. **`code_edit`-Ops** wurden in dieser Achse nur am Rand berührt
   (`rename`-Default); `format`/`move`/`safe_delete` mit Grenzpfaden gehören in
   die Schreibpfad-Achse.
5. **LSP-Server-Abhängigkeit:** C4/C5 hängen an pylsp-Verhalten (Klemmen der
   Position). Mit pyright/tsserver nicht nachgemessen.
