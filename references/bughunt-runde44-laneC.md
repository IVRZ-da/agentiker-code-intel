# Bughunt Runde 44 — Lane C: Grenzargumente und Ehrlichkeits-Verträge

**Stand:** code_intel 0.6.118, HEAD `26c3d13`, Interpreter CPython 3.13.5
(`/home/jo/.hermes/hermes-agent/venv/bin/python3`).
**Methode:** 1121 Proben, jede über den echten Namespace-Handler
(`namespaces._make_handler` → `_run` → `cap_output` → `_reconcile_count` → `_ensure_status`),
damit Deckel, `truncated`, `ignored_fields` und `status` mitgemessen werden. Jede Probe in einem
**frischen Prozess** mit hartem Timeout (`drive.py`, 15–25 s), damit ein Hänger nicht die Runde kostet
und FIFO/Devices nie im Hermes-Prozess geöffnet werden. Fixtures und Rohlogs:
`/home/jo/.hermes/cache/scratch/r44-code-intel/laneC/` (`*_probes.jsonl` = Eingabe,
`*_res.jsonl` = Rohantwort, `*_run.log` = Zeit/Timeouts, `fx/` = Fixture-Baum).

Achsen: (1) `limit/max_results/depth/timeout/top_n/max_files/max_findings` in `0, -1, 1, 1e9, "5", None, "abc"`,
(2) `line/character/start_line/end_line` in `0, -1, 1, EOF+1, 1e6` über alle 30 Line-Ops,
(3) `path` = leer/Verzeichnis/fehlt/relativ/Symlink/`/dev/null`/Trailing-Slash/`~` über 30 Ops,
(4) Datei-Inhalte: 0 Byte, leer, binär, ohne Endung, BOM, FIFO, `chmod 0000`, 250 KB, `/dev/null`,
(5) `format` (`json|text|panel|mermaid|tree|banana|""`) + unbekannte Ops/Parameter/Pflichtfelder,
(6) Zähler gegen Listen und gegen den echten Baum (`wc -l`, `os.walk`),
(7) `status` gegen Fehler/leere Pflichtlisten/Teilausfälle.

## Bilanz

| | |
|---|---|
| Proben | 1121 (davon 27 Timeouts) |
| Bestätigt | **1 × P1, 4 × P2, 14 × P3** |
| Widerlegt | 7 Verdachte (siehe unten) |
| Belegt grün | 20 Verträge (siehe unten) |
| Hängende Ops (FIFO/Device) | 11 |

---

## P1

### R44-C1 — Elf Ops blockieren unbegrenzt auf FIFO/Device; der Guard der LSP-Bridge wird von jedem Fallback ausgehebelt

**Symptom:** Ein einziger FIFO irgendwo im Baum lässt den Tool-Call nie zurückkehren (kein Timeout,
kein Fehler, keine Antwort) — der Agenten-Turn hängt. Gemessen als `timeout 15` → RC 124 in 27 Proben.

**Messung (frische Prozesse, `*_run.log`):**

| Op | Eingabe | Ergebnis |
|---|---|---|
| `folding_range` | `path=fx/nasty/fifo.py` | HANG (`f4`, `f8`) |
| `code_lens` | dieselbe FIFO | HANG (`f8`) |
| `document_links` | dieselbe FIFO | HANG (`f8`) |
| `workspace_symbols` | `path=fx/many.py` (Baum enthält FIFO) | HANG, 4 Varianten (`ws_run.log`, 25 s) |
| `index` | `path=fx/nasty/` | HANG (`f4b`) |
| `dependency_graph` | `path=fx/nasty/`, `path=fx/` | HANG (`f4b`, `f6`) |
| `cycle_detector` | `path=fx/nasty/` | HANG (`f4b`) |
| `hot_paths` | `path=fx/nasty/` | HANG (`f4b`) |
| `dependency_risk` | `fx/nasty/`, `fx/sample.py` (rel.), `fx/link.py` | HANG (`f4b`, `f3` ×2) |
| `impact` | `fx/nasty/`, `fx/sample.py`, **`fx/pkg/` (sauberer Ordner!)** | HANG (`f2`, `f3` ×2, `f4b`, `f4c`) |
| `blast_radius` | `path=fx/sample.py` + `symbol=gamma` | HANG (`f2`, `f2b` ×4) |

Der `impact`-Fall auf `fx/pkg/` ist der aufschlussreichste: das Op scannt nicht das übergebene
Verzeichnis, sondern `target.parent` (`impact.py:449`) — ein FIFO in einem **Geschwisterordner**
(`fx/nasty/`) reicht. Ein Baum mit FIFO ist also für jeden Aufrufer giftig, der irgendwo darunter liegt.

**Ursache (fünf Senken, alle ohne `file_problem()`):**
1. `_import_graph.py:176` — `open(file_path, "rb")` in `parse_imports_in_file`, erreicht über
   `parse_all()` (`:346/357`) aus `analyze_blast_radius` (`:821`), `find_hot_paths`, `find_cycles`,
   `to_mermaid` → trifft `index`, `dependency_graph`, `cycle_detector`, `hot_paths`,
   `dependency_risk`, `impact`, `blast_radius` (Stacktrace: `brt.log`).
2. `lsp/extra/completion.py:404` — `target.read_bytes()` in `_ast_folding_range` (`fifotrace.log`).
3. `lsp/extra/completion.py:183` — `read_bytes()` in `_ast_code_lens` (`fifotrace3.log`, `CODE_OP=code_lens`).
4. `lsp/extra/tokens.py:28` — `read_text()` in `_ast_fallback_document_links` (`CODE_OP=document_links`).
5. `lsp/tools_handler.py:311` — `read_bytes()` in `_wss_ast_fallback` → `workspace_symbols` (`wstrace.log`).

Das Bemerkenswerte: die Bridge **weiß** es bereits und lehnt ab —
`lsp/bridge/pool.py:98` loggt „`… is not a regular file — no LSP server, using fallback`" — und
genau dieser Fallback öffnet die FIFO. `_limits.file_problem()` (`_limits.py:62`, seit R32-C1/R33-C1
vorhanden, in R43 für `explain` nachgezogen) wird an keiner der fünf Stellen benutzt. Der Fix muss
also nicht erfunden, nur verdrahtet werden — und zwar an **allen** Lese-Stellen, nicht erneut pro Op.

**Reproduktion (ohne Harness):**
```
mkfifo /tmp/f.py
env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins <venv>/python3 - <<'PY'
import code_intel.namespaces as ns
print(ns.build_catalog.__module__)   # Katalog bauen, dann code_folding_range_tool(path="/tmp/f.py")
PY
```
bzw. mit meinem Runner: `T=fifotrace3 CODE_OP=code_lens bash go.sh` (20 s → RC 124).

**Fix-Skizze:** ein Helfer in `_limits.py`
```python
def read_bytes_checked(path) -> tuple[bytes | None, str | None]:
    if (why := file_problem(path)) is not None:   # "not_regular" | "unreadable" | "too_large"
        return None, why
    return Path(path).read_bytes(), None
```
und in den fünf Senken **plus** `_import_graph.parse_imports_in_file` verwenden; dort reicht
`if file_problem(file_path): return []`. Zusätzlich einen Test, der über **alle** Ops mit `path`
iteriert und für einen FIFO-Pfad „antwortet in < 2 s" erzwingt (nicht „kein Traceback") — genau
dieser Test hätte R43-P1-2 und R44-C1 zusammen gefangen.

---

## P2

### R44-C2 — Unlesbare/nicht-reguläre Datei wird bei den LSP-Ops als „ok, leer" verkauft (stille Null)

| Op | Eingabe | Antwort |
|---|---|---|
| `document_symbols` | `fx/nasty/noperm.py` (0000) | `ok`, `symbol_count: 0`, `symbols: []`, Note „LSP server may not support textDocument/documentSymbol" |
| `hover` | dieselbe Datei, `line=1` | `ok`, `hover: ""`, `lsp_server: pylsp` — kein Hinweis |
| `references` | `/dev/null`, `line=5` | `ok`, `results: []`, `warning: "Unsupported language for /dev/null"` |
| `references` | FIFO, `line=1` | `ok`, `results: []`, `warning: "Could not extract an identifier at the given position."` |

Dieselbe Datei liefert bei den AST-Ops einen **Fehler** (`symbols`, `overview`, `complexity`,
`diagnostics`, `format`, `explain`, `capsule`), bei den LSP-Ops „nichts gefunden". Zwei Aussagen über
denselben Sachverhalt; die zweite ist falsch und nennt eine falsche Ursache (Sprache statt Rechte).
Ein Agent, der `document_symbols` auf eine unlesbare Datei ruft, schließt „Datei ist leer" und legt
sie neu an.

**Ursache:** der Handler delegiert an die Bridge, die sauber ablehnt (`pool.py:98`), danach antwortet
der Fallback mit `[]`; niemand prüft `file_problem(path)` (das `"not_regular"`/`"unreadable"`
zurückgäbe) und niemand unterscheidet „0 Treffer" von „nicht geprüft". R43 hat für leere
LSP-Ergebnisse bewusst `ok` + `count: 0` eingeführt (R43-P3-2/C6) — die Unterscheidung fehlt aber.

**Fix-Skizze:** vor dem LSP-Aufruf `file_problem(path)` prüfen; bei `not_regular`/`unreadable`
`fmt_err(f"{op}: {path} is not a readable regular file ({why})")`. Für `0 Treffer` das Feld
`checked: true` beibehalten, damit „nicht geprüft" nicht als „nichts gefunden" durchgeht.

### R44-C3 — Der Negativ-Guard deckt 2 von 12 Deckelfeldern; die übrigen zehn erzeugen stille Nullläufe

`namespaces.py:668-677` prüft ausschließlich `max_results` und `limit` auf `< 0` (plus Typ via
`_TYPE_CHECKS`). Unbewacht bleiben `depth`, `timeout`, `top_n`, `max_files`, `max_findings`,
`max_cycles`, `max_count`, `max_commits`, `max_depth`, `max_callers_per_level`.
Gemessen (jeweils `status ok`, keine Warnung, kein `truncated`):

| Probe | Antwort | Wahrheit |
|---|---|---|
| `search_by_error max_files=-1` | `files_scanned: 4` | 5 Dateien im Baum — **eine still verloren** (`slice[:max_files]`) |
| `search_by_error max_files=0` | `files_scanned: 0`, `total: 0` | 5 Dateien |
| `search_by_error max_findings=0` / `-1` | `files_scanned: 1`, `total: 0` | Early-Exit `search_by_error.py:256` nach der ersten Datei |
| `search_by_error timeout=0` / `-1` | `files_scanned: 0`, `timed_out: true`, `ok` | — |
| `duplicates max_files=0` / `-1` | `files_scanned: 5`, **`total_functions: 0`** | 5 Dateien haben Funktionen (`duplicates_extractor.py:199`) |
| `duplicates timeout=-1` | `timed_out: true`, `ok` | Deadline liegt in der Vergangenheit (`:323/352`) |
| `graph_query top_n=0` / `-1` (nach `index`) | `callers: []`, `ok` | Graph hat 1 Caller (`knowledge_graph.py:293`) |
| `hot_paths top_n=-1` | `top_n: -1`, `hot_paths: []`, `ok` | — |
| `cycle_detector max_cycles=-1` | `ok` | — |
| `git_log_symbol max_count=0` / `-1` | `ok`, 0 bzw. 1 Commit | 0 = „keine", -1 = „fast alle" |

Der Unterschied ist reine Inkonsistenz: `unused_finder timeout=-1` **wird** abgewiesen
(`tools/unused.py:564` prüft selbst), `duplicates timeout=-1` nicht; `timeline max_commits=0`
wird abgewiesen, `git_log_symbol max_count=0` nicht.

**Fix-Skizze:** die R35-06-Regel in `_validate_params` auf alle Felder mit `type: integer` und
Deckel-Semantik ausweiten (`_CAP_FIELDS = {limit, max_results, depth, timeout, top_n, max_files,
max_findings, max_cycles, max_count, max_commits, max_depth, max_callers_per_level}`), Meldung
identisch zur bestehenden. Danach `limit=0`-Semantik pro Op in `op_meta` dokumentieren.

### R44-C4 — `blast_radius depth < 1` erzeugt ein falsches Urteil („LOW / appears unused")

| Eingabe (`fx/fxmut/sample.py`, `symbol=gamma`) | Antwort |
|---|---|
| `depth=-1` | `impact: LOW`, `depth: -1`, `recommendation: "appears unused or private"` |
| `depth=0` | `impact: LOW`, `depth: 0` |
| `depth=1` | `impact: MEDIUM`, `depth: 1` |
| `depth=1000000000` | `impact: MEDIUM`, **`depth: 5`** (still gekappt, kein `depth_capped`) |
| ohne `depth` | `impact: MEDIUM`, `depth: 3` |

`impact.py:391` (`depth = min(depth, 5)`) kappt nur oben; `_import_graph.py:832`
(`for d in range(1, depth + 1)`) macht aus `-1`/`0` null Ebenen → `total 0` → „unused".
Für einen Aufrufer, der `depth` versehentlich negativ setzt (oder aus `depth-1` berechnet), ist das
eine **falsche Antwort ohne Fehler** — genau die Klasse, die R43-P2-12 für `line` geschlossen hat.
`call_hierarchy` macht es richtig vor (`max_depth 1000000000 capped to 5` als `warnings`-Eintrag).

**Fix:** `_validate_params`: `depth >= 1`; zusätzlich `depth_capped`/`depth_max` im Payload wie bei
`git_blame limit_capped`.

### R44-C5 — `git_blame line` hinter dem Dateiende wird still geklemmt (`status ok`)

| Eingabe (`_guards.py`, 172 Zeilen) | Antwort |
|---|---|
| `line=172` | `ok`, `context_start: 172`, `context_end: 172`, `blamed_lines: 1` |
| `line=173` | **`ok`**, `context_start: 163`, `context_end: **182**` (jenseits EOF), `blamed_lines: 10` |
| `line=1000000` | `error`, aber mit rohem Git-Text: „Schwerwiegend: Datei _guards.py hat nur 172 Zeilen" |

`_guards.line_guard` nimmt `git_blame` komplett aus (`_guards.py:25/92/138`, weil `line=0`
„ganze Datei" bedeutet) — damit fehlt auch die Obergrenze. R43-P2-15 hat dieselbe Lücke für
`git_log_symbol` geschlossen (`line=173` → sauberer Fehler), `git_blame` blieb außen vor.
Der gespiegelte Fall `line=1000000` zeigt, dass Git selbst die Grenze kennt; nur der Bereich
`EOF < line ≤ EOF+window` rutscht durch.

**Fix:** in `blame.py` vor dem Fenster (nach `_guards`, `:192-204`) `if line > total_lines:`
→ `fmt_err("line {line} is outside {name} (1..{n})")`, gleiche Formulierung wie `_line_range_problem`;
`line == 0` bleibt „ganze Datei".

---

## P3

| ID | Datei:Zeile | Befund | Messung |
|---|---|---|---|
| R44-C6 | `tools/symbols.py:282/285`, `tools/symbols_extractor.py:691`, `tools/overview.py:369` | `total_lines = count(b"\n") + 1` zählt bei newline-terminierten Dateien **eine Zeile zu viel**; `_guards`/`git_blame` zählen korrekt | `_guards.py`: `symbols total_lines 173`, `overview 173` — `wc -l` 172, `git_blame blamed_lines 172`; dieselbe Datei, zwei Wahrheiten. `line=17` in `sample.py` (16 Zeilen) wird vom Guard abgewiesen, `symbols` meldet 17 |
| R44-C7 | `tools/blame.py:165-167/189-190/258-261` | `limit=0` (dokumentiert „unlimited") wird **vor** `limit_requested = limit` auf 200 gesetzt → `limit_requested: 200`, kein `limit_capped`; `limit=1e9` zeigt korrekt `limit_requested: 1000000000, limit_capped: true` | `git_blame limit=0` → `limit 200 / limit_requested 200`; `limit=1e9` → `limit 200 / limit_requested 1000000000 / limit_capped true`. Zusätzlich: `op=help` wirbt `max_items=100`, real 200 |
| R44-C8 | `namespaces.py:982-986` | `ignored_fields` meldet **Pflicht-/Alternativfelder als ungelesen**, wenn der Line-Guard vor dem Handler abbricht: `callers line=0` → `ignored_fields: ["symbol"]`, `hint: "this op does not read: symbol"` — `callers` liest `symbol` sehr wohl | 38 Fälle (`qc2.py`), u. a. `callers/callees/impact/explain/capsule/tests_for_symbol/complexity/diagram_symbol` × `line=0/-1/EOF/1e6`; `query line=0` meldet sogar `path` als ungelesen |
| R44-C9 | `_limits.py:288-295` | `truncated` ist **bool** in Stufe 3 (`{truncated: true, bytes, hint, keys}`) und in `search` (`truncated: false/true`), aber **dict** in `cap_output`-Stufe 1/2 und in `git_blame`/`symbols` (`{dropped, of, hint}`) — ein Aufrufer kann `d["truncated"]["dropped"]` nicht generisch lesen | `T=cap`: 12 800 B Skalar-Dict → `{"truncated": true, "bytes": 12800, …}` + `status partial`; `search` → `"truncated": true`; `symbols` → `{"dropped": 164, "of": 200}` |
| R44-C10 | `lsp/extra/completion.py` (`code_inlay_hints_tool`) | `start_line`/`end_line` werden nicht validiert: `start_line=17` → `range {start_line: 17, end_line: 0}` mit `status ok`; `start_line=1e6`, `end_line=-1` ebenso; `line=` wird als ungelesen gemeldet (korrekt) | `f2c`-Proben: 20/20 `ok`, keine Grenzprüfung |
| R44-C11 | `tools/git.py` (`timeline`) | für Zeilen ohne Symbol wird ein Symbol **erfunden**: `"symbol": "symbol at line 172"` (bzw. `"symbol at line 5"`) mit `status ok`; dieselbe Klasse wie R38 („symbol at line 0") | `f0.timeline.line=last/eof`-Umfeld, `f9.timeline` |
| R44-C12 | `knowledge_graph.py:214/293` | `graph_query path=<datei>` ist **nie** bedienbar: `index` legt den Graph unter dem Verzeichnis ab, `graph_query` sucht den Dateischlüssel → `error "No cached graph for …/sample.py. Run code_index first."`, obwohl `index` gelaufen ist | `gq2.py`: `index dir → ok (3 Dateien, 1 Kante)`; `graph_query path=dir → ok`; `path=file → error` (3×) |
| R44-C13 | `tools/metrics.py` (Default-Pfad) | `metrics path=""` **und** `metrics` ohne `path` scannen still das Prozess-CWD (hier 32 Dateien) und antworten `ok`; die anderen 68 Ops weisen `""` ab | `f3.metrics.path=empty` → `path: "/home/jo/.hermes/cache/scratch/r44-code-intel/laneC"`, `total_files: 32`, `ok` |
| R44-C14 | `tools/search_exec`/`todo_finder` (git-grep-Pfad) | `todo_finder` funktioniert nur in einem Git-Repo; außerhalb: `error "Not inside a git repository: <dir>"` — der Fehler nennt nicht, dass das Op Git **braucht** (im Repo: 26 Treffer) | `f3/f4b todo_finder` alle `error`; `f9.todo.repo` → `partial, total 26` |
| R44-C15 | `tools/security_scan.py` | ein **existierender** Dateipfad wird als „does not exist" gemeldet: `"Path does not exist or is not a directory: fx/sample.py"` — zwei Ursachen, eine Meldung, die falsche zuerst | `f3.security_scan.path=rel/missing` |
| R44-C16 | `namespaces.py:378-419` | `_reconcile_count` kennt nur `(files,count)` und `(symbols,symbol_count)`; andere Paare bleiben widersprüchlich: `git_blame blamed_lines 172` bei 24 gelieferten Zeilen (nur über `truncated` erklärt, kein `blamed_lines_before_truncation`); `overview` meldet `count: 0` bei `files[1]` **ohne** jedes Deckel-Merkmal | `xcheck.py`: 48 Abweichungen, 46 durch `truncated` gedeckt, 2 nicht (`f4b.overview.dir_with_fifo`; `git_blame` in `f0/f1/f2` nur über `truncated`) |
| R44-C17 | `namespaces.py:833-885` | Batch über dem Deckel: 12 Ops angefragt, 10 ausgeführt, Warnung sagt „**1 of 11** sub-ops did not succeed" — die zwei verworfenen Ops stehen nur im Deckel-Eintrag (`"only first 10 ops executed"`) | `f5b.search.batch_12`: `entries 11`, `status partial`, `warning "1 of 11 …"` |
| R44-C18 | `tools/duplicates_extractor.py:435` | Default-Zeitbudget 60 s: `duplicates path=<repo>` blockiert **60,0 s** und liefert dann `partial`; der Narrowing-Hinweis nennt `min_lines, top_n, max_files`, aber nicht `timeout` (das den Lauf auf 1 s drückt) | `dupprobe2`: 60,0 s, `timed_out true`; `timeout=5` → 5,0 s |
| R44-C19 | `hover` vs. 16 andere Char-Ops | `character` wird nur in `hover` (und halb in `signatures`) geprüft: `hover character=1000000` → `error "character 1000000 is outside line 5 (1..16)"`; `callers/definition/references/completion/…` akzeptieren `0/-1/1e6` wortlos (`callers` → `ok, callers [], note`) | `f2b`: 17 Ops × 4 Werte, 1 Op mit Grenzprüfung |

---

## Belegt grün (ausdrücklich gemessen, nicht angenommen)

| Vertrag | Beleg |
|---|---|
| `limit`/`max_results < 0` wird abgewiesen, mit Begründung („0 means unlimited") | alle 5 Ops mit diesen Feldern (`git_blame`, `references`, `search`, `symbols`, `workspace_symbols`) × `-1` → `error` |
| Typfehler `"5"`/`"abc"`/`True` werden für **jedes** numerische Feld abgewiesen | 203 Proben `f1`, alle `str`-Varianten `error` |
| `line` 1-basiert, `< 1`, `> EOF`, `1e6` → klare Absage ohne Ausweichen auf ein anderes Symbol | 29 von 30 Line-Ops (`f2`, 150 Proben); nur `git_blame` (C5) fällt raus, `line=0` ist dort dokumentiert |
| `line` hinter EOF bei `blast_radius`, `git_log_symbol`, `capsule`, `tests_for_symbol`, `action`, `rename`, `query` | `f2`: je `error "line 17 is outside sample.py (1..16)"` — die R43-P2-12/15/C14-Fixes halten |
| `call_hierarchy max_depth=1e9` | `partial` + `warnings: ["max_depth 1000000000 capped to 5", …]` — vorbildlich |
| `git_blame limit=1e9` | `limit 200`, `limit_capped: true`, `limit_max: 200`, `limit_requested: 1000000000` |
| Unbekannter Op | `error` + vollständige Op-Liste der Gruppe + `help` |
| Unbekannter Parameter | `ignored_fields: [...]` + `hint "this op does not read: X"` (`symbols+symbol`, `overview+limit`, `references+depth`, `graph_query+bogus`) |
| Fehlende Pflichtfelder | `error` nennt Feld, `got:`-Liste und einen kopierfertigen `Fertig:`-Aufruf |
| `op=help`, `help query=<op>`, `help query=<bogus>` | `ok` mit Kurz-Hilfe / `error "… is not in this group"` + Gruppenhilfe |
| `batch` je Eintrag | `status`/`ok`/`result` pro Sub-Op, Fehler-Eintrag `status: error`, Envelope `partial`, Deckel-Eintrag mit `status: error` |
| 0-Byte-Datei | `symbols`/`overview`: `ok`, `total_lines: 0`, `message "File is empty (0 bytes)."`; `folding_range`: `ok`, „file has no foldable regions" |
| BOM-Datei | `symbols` `ok` mit 1 Symbol; `complexity`/`hover`/`format`/`folding_range` `ok` ohne Syntaxfehler; `diagnostics` meldet `Syntax error: invalid non-printable character U+FEFF` (korrekt) |
| Binärdatei / Datei ohne Endung | `symbols`/`overview` → `error "Unsupported language …"`; `complexity`/`document_symbols`/`folding_range`/`format` → `error "Could not (auto-)detect language"` |
| Symlink als Schreibziel | `format path=link.py` → `error "Write denied: … is a symlink to … Pass the target path itself."` |
| `cap_output` Stufe 3 (nur Skalare) | `{"truncated": true, "bytes": 12800, "hint": …, "keys": […20]}` + `status: partial` — Nutzlast weg, aber **deklariert**, keine stille Leere |
| `symbol_count` gegen Liste | `symbols`: 300 total, 45 geliefert, `symbol_count_before_truncation: 200`; `document_symbols`: 50/300 — R43-P2-13 hält |
| Schreiber mit `line` außerhalb schreiben nicht | `rename`/`action`/`generate_tests`/`docstring_generate` × `line ∈ {0,-1,EOF+1,1e6}` → 20 Proben, danach `md5sum` aller drei `fx/fxmut`-Dateien identisch |
| `search`-Zähler | 0 Treffer → `files_scanned 17` (Fix R43-P2-14 hält); Treffer über `max_results` → `match_count_is_capped: true` + `truncated` |
| `truncated` ⇒ `status partial` | `_ensure_status` stuft korrekt herunter; 0 Fälle `ok` + `truncated` in 1121 Proben |

## Widerlegt (Verdacht aus dem Code-Lesen, durch Messung entkräftet)

1. **„`workspace_symbols` hängt an `max_results=0`."** Nein — es hängt an `path=<datei>`; Ursache ist
   der FIFO im aufgelösten Baum (`wstrace2.py`: Datei ohne FIFO-Nachbar → 1,1 s; Datei mit → Hänger).
   `max_results=0` allein ist harmlos (`ws_res.jsonl`: `ok`).
2. **„`git_blame line=17` liefert die ganze Datei ab Zeile 1."** Nein — das ist das dokumentierte
   Kontextfenster (`blame.py:192-204`), `context_start/context_end` sagen es (1..50 bei `limit=50`).
3. **„`references max_results=0` ignoriert den Deckel."** 0 = unbegrenzt, 2 Referenzen, `ok` —
   konsistent mit der Fehlermeldung für `-1`.
4. **„`symbols max_results=0` liefert 45 von 300 und verschweigt es."** Es sagt es:
   `status partial`, `truncated {dropped: 255, of: 300}`, `symbol_count_before_truncation` (R43-Fix wirkt).
5. **„`search` zählt nur Dateien mit Treffern (R43-P2-14 wieder da)."** Nein: der Scan bricht bei
   `max_results` ab und meldet `match_count_is_capped: true`; mit großem Deckel werden 17 Dateien
   gezählt (`se2.py`: `def` mit `max_results=100000` → `files_scanned 17`).
6. **„`status: info` ist ein Vertragsbruch."** `info` ist eingeführt und dokumentiert
   (`CHANGELOG.md:603`, `_fmt.fmt_info`) — 27 Proben sind legitim „nichts zu tun / kein Server".
   (Offen bleibt nur die `truncated`-Typinkonsistenz, C9.)
7. **„`format` als Ausgabemodus wird von Ops mit eigenem `format` verschluckt."** Nein:
   `dependency_graph format=mermaid|tree` kommt an, `format=panel` wird korrekt als Ausgabemodus
   abgefangen, `format=banana` nennt das gültige Enum (`json, tree, mermaid`).

---

## Fixwellen-Vorschlag

1. **Welle 1 (P1, ein Commit):** `read_bytes_checked()` in `_limits.py`; die fünf Senken
   (`_import_graph.py:176`, `completion.py:183/404`, `tokens.py:28`, `tools_handler.py:311`) darauf
   umstellen; Test: FIFO über **alle** `path`-Ops mit 2-s-Budget.
2. **Welle 2 (P2):** `_CAP_FIELDS` in `_validate_params` (C3); `depth>=1` + `depth_capped` (C4);
   `blame.py` EOF-Check (C5); `file_problem()`-Fehler statt „0 Treffer" in den LSP-Ops (C2).
3. **Welle 3 (P3-Sammelposten):** C6 (Zeilen zählen einmal zentral), C8 (`ignored_fields` nur für
   Felder, die der Handler nachweislich nicht liest — Guard-Abbruch ausnehmen), C9 (`truncated`
   immer dict), C16 (`_reconcile_count` generisch über `*_count`/`total_*`), C11/C12/C15 (Meldungen),
   C10/C19 (Grenzprüfung zentral für `start_line/end_line/character`), C13/C14/C17/C18 (Doku/Hinweise).
4. **Regressionstest, der die Klasse schließt:** eine Tabelle „Feld → Op → erlaubter Wertebereich"
   in `tools/op_meta.py`, aus der sowohl `_validate_params` als auch `op=help` speist — dann kann
   kein Deckel mehr unbewacht und keine Doku mehr abweichend sein.

## Anhang: Reproduktion

```
cd /home/jo/.hermes/cache/scratch/r44-code-intel/laneC
T=fixtures bash go.sh                    # Fixture-Baum neu bauen (FIFO, 0000, BOM, 300/4000 Symbole)
T=gen bash go.sh; T=g2 bash go.sh; T=g3 bash go.sh; T=g4 bash go.sh   # Probe-Listen
T=drive bash go.sh f1_probes.jsonl f1_res.jsonl 6 15                 # eine Familie
python3 sum.py f1_res.jsonl              # Tabelle;  peek.py <res> <label> für Vollpayload
T=f1_table bash go.sh; T=xcheck bash go.sh; T=qc2 bash go.sh
```
`go.sh` wählt das Skript über `T=<name>` — so steht auf der Kommandozeile nie ein `.py`-Pfad
(Guard). Fixtures: `fx/sample.py` (16 Zeilen, alpha←beta←gamma), `fx/many.py` (300 defs),
`fx/huge.py` (4000 defs), `fx/test_many.py` (120 Tests), `fx/fxmut/` (Schreib-Sandbox),
`fx/nasty/` (FIFO, `chmod 0000`, binär).
