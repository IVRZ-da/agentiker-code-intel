# Bughunt Runde 9 — Track A: Regressionsprüfung des 0.6.54-Fixcodes

**Datum:** 2026-12-01 · **Version:** 0.6.54 · **Commit:** `a5b09d7` (+ 3454 Zeilen, R8-01…R8-05)
**Session:** `8ca82eeb-078` · **Nur Analyse, kein Code geändert.**

## Methode

- Gelesen: `_limits.py`, `_dep_hint.py`, `namespaces.py` (Dispatch), `tools/overview.py`,
  `tools/batch.py`, `tools/_fallback_worker.py`, `hooks.py`, `tools/op_meta.py`,
  `tools/graph_analysis.py` — jeweils inkl. `git show a5b09d7`.
- **Live-Proben** über die echten `namespaces`-Dispatcher (`build_catalog` +
  `build_tool_specs`, Handler `H[group](payload)`), plus `cap_output` direkt.
- Tests mit dem vorgeschriebenen Interpreter:
  `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest … --no-cov`.
- Scratch: `/home/jo/.hermes/cache/scratch/probe_r9a*.py`.

**Testlauf:** `test_output_cap`, `test_batch_refactor_fallback`, `test_dep_hint`,
`test_code_dependency_graph`, `test_output_mode`, `test_pre_tool_call_guard`
→ **99 passed**. Zusatz: `test_namespaces`, `test_batch_op`, `test_op_meta`,
`test_manifest_capabilities`, `test_chain_contract`, `test_fmt` → **206 passed**;
`test_import_graph_edges`, `test_code_dependency_graph` → **24 passed**. Keine Fehlschläge.

## Befund-Tabelle

| ID | Befund | Severity | Datei:Zeile | Beleg | Repro | Fix-Vorschlag |
|---|---|---|---|---|---|---|
| R9A-01 | `cap_output` ersetzt die **ganze** Antwort durch einen Meta-Stub, wenn ein großer **Skalar-String** im Dict steckt. `dependency_graph format=json` liefert auf realen Repos **0 Kanten** (nur `{truncated,bytes,hint,keys}`). | **P2** | `_limits.py:71-100` (nur Listen in `_LIST_KEYS` werden gekürzt); `graph_analysis.py:234-241` (`mermaid`-String) | Plugin-Repo: 188 B Stub, `edges` fehlt. Mini-Projekt (2 Dateien): 279 B, `edges=1`. 20-Datei-Kette: 2860 B, `edges=19`. | `code_graph op=dependency_graph path=/home/jo/.hermes/plugins/code_intel format=json` → `{"truncated":true,"bytes":52701,"keys":["direction","edges","files","mermaid","module_level","path"]}` | `mermaid` bei `format=json` weglassen (Agent braucht es nicht) **oder** in `cap_output` auch große String-Werte kürzen/entfernen; `max_items` zuerst auf `edges` anwenden, ohne den String mitzuzählen. |
| R9A-02 | `op=batch` läuft **komplett am Deckel vorbei**: der Batch-Rückgabewert wird nie durch `cap_output` geschickt — bis zu 10 × ~8 KB. | **P2** | `namespaces.py:328-364` (return bei 364), Deckel nur bei `419` | 10 × `overview` einer 300-Symbol-Datei → **49 435 B** (6× Cap), JSON valide. Panel-Batch identisch 49 435 B. | `H['code_search']({'op':'batch','ops':[{'op':'overview','path':'<big.py>','format':'json'}]*10})` → 49 435 B | `return cap_output(json.dumps(...), limit=MAX_OUTPUT_BYTES, hint=…)` auch für den Batch-Zweig; ggf. zusätzlich pro Sub-Result ein kleineres Limit. |
| R9A-03 | `overview` auf ein **Verzeichnis mit einer großen Datei** → Meta-Stub (171 B), **alle** Dateien verschwinden. Ursache: `symbols` liegt verschachtelt unter `files[i].symbols`, wird nicht gekürzt; `files` auf 1 zu kürzen reicht nicht. | **P2** | `tools/overview.py:296-309` (verschachtelte Struktur); `_limits.py:72-90` (nur Top-Level) | Verzeichnis mit `big.py` (500 Funktionen): 171 B `{"truncated":true,"bytes":60305,…}`, `files_len=0`. | Verzeichnis mit einer 500-Funktionen-`.py` bauen, `code_search op=overview path=<dir> format=json` | Kind-Overviews vor dem Einbetten selbst deckeln (z. B. `symbols[:N]` pro Datei) oder `cap_output` rekursiv auf Listeninhalte anwenden. |
| R9A-04 | **Top-Level-JSON-Liste** (`data` ist `list`) fällt durch den `dict`-Zweig auf `_cut` → **ungültiges JSON** (harter Schnitt mitten im String). | **P3** (Kandidat — kein aktueller Op liefert eine Top-Level-Liste) | `_limits.py:71` (`if isinstance(data, dict)`), `_limits.py:102` | `cap_output(json.dumps([300 Objekte à ~230 B]))` → 8 283 B, `json.loads` scheitert: `Invalid control character at: line 1 column 8193`. | `_limits.cap_output(json.dumps([{"path":f"src/f{i}.py","note":"x"*200} for i in range(300)]))` | `elif isinstance(data, list):` Zweig analog (Liste kürzen + `truncated`-Wrapper oder als `{"items": […]}` verpacken). |
| R9A-05 | **Dry-Run/Scan-Pfad des Fallbacks wurde nicht mitgezogen**: `_fallback_scan` kompiliert das Muster weiter als Regex, `_fallback_apply` ersetzt Codefragmente wörtlich. Vorschau und Anwendung widersprechen sich. | **P2** | `tools/batch.py:216` (`re.compile(pattern)` in `_fallback_scan`) vs. `:437-457` (`_fallback_apply`) | `_fallback_scan(dir,"old_fn()","*.py")` → `old:"old_fn"` (status ok, kein Hinweis). `_fallback_apply` ersetzt `old_fn()` → `new_fn()`. `$ARG`-Muster: Scan → `[]` (0 Treffer), Apply → klarer Fehler. | `batch._fallback_scan(d,"old_fn()","*.py")` vs. `batch._fallback_apply(d,"old_fn()","new_fn()","*.py")` | `_fallback_scan` dieselbe Logik geben: `_astgrep_var_in_pattern` ablehnen, `_is_code_fragment` → `re.escape`. |
| R9A-06 | **Grep-Guard False-Positive:** `python3 x.py \| grep …` und `node x.js \| grep …` werden blockiert, weil die Source-Endung des *ausgeführten Programms* als „Source-Suche" zählt und `python3`/`node`/`bash`/`uv run` nicht in `_ALLOWED` stehen. | **P2** | `hooks.py:341-343` (`_SRC_EXT`), `hooks.py:345-352` (`_ALLOWED`), `:391` | `classify_terminal_command("python3 manage.py migrate 2>&1 \| grep -i error")` → **block**; `node build.js \| grep -i warn` → **block**. Beides ist Log-Filterung nach Programmstart. | `from code_intel.hooks import classify_terminal_command as c; c("python3 manage.py migrate 2>&1 \| grep -i error")` | Endung nur werten, wenn sie in einem **grep/rg-Argument** steht (Regex auf den Grep-Teil), nicht im gesamten Kommando; `python3?`, `node`, `bash`, `sh`, `uv run` in `_ALLOWED`. |
| R9A-07 | **Verschachtelte Listen** (z. B. `files[].symbols`, `results[].items`) werden nicht gekürzt — nur Schlüssel der Top-Level-`_LIST_KEYS`. | **P3** | `_limits.py:72-90` | `cap_output({"files":[{"symbols":[400×80 B]}]})` → 137 B Meta-Stub statt gekürzter `symbols`. | `_limits.cap_output(json.dumps({"status":"ok","files":[{"path":"a.py","symbols":[{"sig":"x"*80}]*400}]}))` | Rekursiv kürzen (Tiefe 1–2) oder pro Op ein „shrink"-Callback; mindestens `symbols` auch innerhalb `files[]` beachten. |
| R9A-08 | **Halbierung `keep //= 2` ist zu grob** — es werden deutlich mehr Items verworfen als nötig. | **P3** | `_limits.py:90` | 100 Items à ~90 B: Cap behält **50**, optimal wären **79**. `search max_results=10**9`: 4 784 Treffer → **25** (4 466 B), ~44 hätten in 8 KB gepasst. | `cap_output(json.dumps({"items":[{"i":i,"pad":"y"*80} for i in range(100)]}), max_items=100)` → kept 50 | Binäre Suche über `keep` (oder `keep = int(keep*0.8)` bis Fit) statt Halbierung. |
| R9A-09 | **Stiller No-Op:** Codefragment-Muster (`old_fn()`) + Rewrite mit Metavariable (`new_fn($ARG)`) → `_fallback_apply` gibt `[]` zurück (nur Log-Warnung); der Tool-Pfad meldet `status: ok`, 0 Treffer, **keinen Fehler**. | **P3** | `tools/batch.py:437-444` | `_fallback_apply(d,"old_fn()","new_fn($ARG)","*.py")` → `[]`; Datei unverändert; `_run_fallback_subprocess` prüft nur das *Pattern*, nicht den Rewrite. | `batch._fallback_apply(d,"old_fn()","new_fn($ARG)","*.py")` | Auch den Rewrite in `_run_fallback_subprocess` (mode=apply) auf Metavariablen prüfen und wie beim Pattern mit Fehler abbrechen. |
| R9A-10 | **`_cut` schneidet Zeichen, das Limit ist Bytes** → bei Nicht-ASCII (Panel-Rahmen, Umlaute, Emoji) wird der Byte-Deckel um bis zu ~100 % überschritten. | **P3** | `_limits.py:38-40` (`text[:limit]`, `len(text)-limit` in Zeichen), Aufruf `:69`/`:102` | `_cut("ä"*9000, 8000)` → 16 033 B. Live: `overview … format=panel` auf `tools/` → **9 354 B** bei 8 000er-Limit; `dependency_graph format=tree` auf dem Plugin → **11 340 B** (Roh 106 MB, 1 622 Nicht-ASCII-Zeichen). | `_limits._cut("ä"*9000,8000)`; `code_search op=overview path=<dir>/tools format=panel` | In `_cut` byteweise schneiden (`text.encode()[:limit].decode(errors="ignore")`) und Marker-Länge einrechnen. |
| R9A-11 | **`count` widerspricht `files` nach der Kappung:** `overview`-Verzeichnis meldet `count=50`, liefert aber nur 6 Dateien. | **P3** | `tools/overview.py:306` (`count` vor Cap berechnet) | `tools/` (50 Dateien) → `bytes=3580, count=50, files=6, truncated.dropped=44`. | `code_search op=overview path=/home/jo/.hermes/plugins/code_intel/tools format=json` | Nach dem Cap `count = len(files)` setzen oder `count` als `count_before_truncation` umbenennen. |
| R9A-12 | **Grep-Guard False-Negative:** rekursive Scans ohne `.py`-Endung und ohne `.`-Token werden durchgelassen (`grep -rn TODO src/`, `rg TODO`). | **P3** | `hooks.py:390-392` (`recursive` verlangt `(^|\s)(\.\|\./)(\s\|$)`) | `c("grep -rn TODO src/")` → **allow**; `c("rg TODO")` → **allow** (rg scannt standardmäßig cwd). | s. o. | `rg` ohne Pfad und `grep -r` mit beliebigem Verzeichnis-Argument als rekursiv behandeln. |
| R9A-13 | `cap_output` **serialisiert kleine Dicts neu** (kompakt, ohne `indent`), auch wenn `max_items` nicht greift — reine Formatänderung. | **P3** | `_limits.py:87-89` | `cap_output(json.dumps({"status":"ok","symbols":[{"name":"x"}]}, indent=2), max_items=50)` → einzeilig `{"status": "ok", "symbols": [{"name": "x"}]}`. | s. o. | Bei `keep == original` und `small` das Original zurückgeben, statt neu zu dumpen. |

## Detail-Belege (wichtigste)

### R9A-01 — `dependency_graph format=json` ist auf realen Repos leer

`_limits.cap_output` kürzt ausschließlich Listen aus `_LIST_KEYS`. `graph_analysis.py:234-241`
packt zusätzlich den vollen **Mermaid-String** in dasselbe Dict. Beim Kürzen von `edges`
bleibt der String stehen → kein `keep` passt je in 8 KB → `keep` fällt auf 0 → Meta-Stub
(`_limits.py:94-100`). Der Rohwert ist 52 701 B, das Ergebnis 188 B:

```
{"truncated": true, "bytes": 52701, "hint": "code_graph op=dependency_graph: narrow with path=, depth=, limit=", "keys": ["direction", "edges", "files", "mermaid", "module_level", "path"]}
```

Damit ist die R8-03-Zusage („format=json liefert valides JSON") nur für Mini-Projekte
erfüllt. `test_json_format_returns_valid_json` nutzt 2 Dateien und bleibt grün.

### R9A-02 — `batch` umgeht den Deckel

`namespaces.py`: Der Batch-Zweig endet in `return json.dumps({"group":…,"batch":results})`
(Zeile 364), **vor** dem einzigen `cap_output`-Aufruf (Zeile 419). Jeder Sub-Op ist selbst
gedeckelt (~8 KB), zehn davon ergeben ~49 KB. Messung: 49 435 B für 10 × `overview`.

### R9A-05 — Dry-Run und Apply divergieren im Fallback

`_fallback_scan` (Zeile 216) kompiliert das Nutzer-Muster unverändert als Regex. Für
`old_fn()` matcht `re` nur `old_fn` (die `()` ist eine leere Gruppe) — der Dry-Run meldet
also `old:"old_fn"`, während `_fallback_apply` (Zeile 437-448) `old_fn()` wörtlich ersetzt.
Für `$ARG` meldet der Scan `[]` (0 Treffer, `status ok`), der Apply-Pfad bricht mit einer
klaren Fehlermeldung ab. Ein Agent, der zuerst `dry_run=True` (Default) aufruft, sieht
eine andere Welt als beim Anwenden.

### R9A-06 — Grep-Guard blockiert legitime Läufe

`_ALLOWED` (Zeile 345-352) enthält `npm`, `pytest`, `next build`, `go test` usw., aber
nicht `python3`/`node`/`bash`. `_SRC_EXT` (Zeile 341-343) trifft die Endung des
*ausgeführten Skripts*, daher:

```
block  python3 manage.py migrate 2>&1 | grep -i error
block  node build.js 2>&1 | grep -i warn
```

Das ist genau die im Modul-Docstring versprochene „Build-/Test-Log"-Ausnahme.

## Was sauber ist

1. **Deckel auf dem Hauptpfad aller 7 Dispatcher** — `namespaces.py:419-424` ruft
   `cap_output` mit `caps_for(op)` für jeden normalen Op auf, inklusive Panel-Pfad
   (Byte-Schnitt). `format=panel` ist nicht vom Deckel ausgenommen.
2. **R8-04 (overview-Verzeichnis-JSON) ist behoben** — Live: Verzeichnis mit `a.py`/`b.py`
   → **ein** valides JSON `{count:2, files:2}`, 496 B; `tools/` → 3 577 B, `json.loads` ok.
   (Gegenteil der Behauptung in `bughunt-runde9-d-proben.md` D1 — siehe Abgleich.)
3. **`max_results=10**9` explodiert nicht** — `search` mit tree-sitter-Query auf dem
   Plugin: 4 784 Treffer → 25 Ergebnisse, 4 466 B, gültiges JSON, `truncated{dropped:4759}`.
4. **`_dep_hint.active_venv()` wählt die richtige venv** — erster `/venv/…/site-packages`
   aus `sys.path`, **nicht** `sys.prefix`. Mit aktiver `PYTHONPATH`-Runtime (3.14):
   `…/installs/<id>/environments/<id>/venv`; ohne `PYTHONPATH` (3.13-Testvenv):
   `…/hermes-agent/venv`. Kein `hermes-agent[code-intel]` mehr in den Fehlerpfaden.
5. **Batch-Fallback korrumpiert nicht mehr** — `old_fn()` wird wörtlich ersetzt
   (`x = new_fn();`, kein `new_fn()()`); Apply mit `$ARG`-Pattern wird mit klarer Meldung
   („es wurde nichts geaendert") abgelehnt; reine Regex (`old_fn\(\)`) läuft weiter.
6. **`dependency_graph` JSON-Struktur ist korrekt** für kleine Projekte (279 B/1 Kante;
   2 860 B/19 Kanten) und das Schema-Enum enthält jetzt `json` (R8-03).
7. **`pre_tool_call`-Hook ist korrekt verdrahtet** — Hermes ruft
   `_dispatch_pre_tool_call_hooks(tool_name, args, …)` und übergibt genau `tool_name`/`args`
   (`hermes_cli/plugins.py:1134-1137`); die Signatur `on_grep_guard(**kwargs)` passt.
   `pre_tool_call` ist fail-closed, Kill-Switch `CODE_INTEL_GREP_GUARD=0` wirkt.
8. **Keine Testregression** — 99 + 206 + 24 Tests grün (s. o.).

## Abgleich mit Track D (`references/bughunt-runde9-d-proben.md`)

Track D wurde offenbar auf einem **älteren Stand** gemessen; drei Aussagen stimmen mit
HEAD nicht überein und sollten korrigiert werden:

- D1 („overview format=json → zwei JSON-Objekte, R8-04 nicht behoben, P1"): **falsch für
  HEAD**. Aktuell ein valides Dokument (`overview.py:296-309`). Die dortige Probe traf den
  Einzeldatei-Zweig, nicht den (neuen) Verzeichnis-Zweig.
- D2 („351 400 Zeichen, JSON-Vertrag nicht erfüllt"): aktuell 3 577 B valides JSON für
  `tools/`; die Roh-Antwort ist 425 994 B, wird aber sauber gekappt.
- D9 („dependency_graph format=json sauber"): gilt nur für Mini-Projekte. Auf dem
  Plugin-Repo liefert der Op **0 Kanten** (R9A-01), weil der Mermaid-String den Cap blockiert.
- D10 („kein Fall > 8 KB nach dem Cap"): **widerlegt** — `batch` = 49 435 B (R9A-02),
  `overview panel` = 9 354 B und `dependency_graph tree` = 11 340 B (R9A-10).

## Bilanz

| Severity | Anzahl | IDs |
|---|---|---|
| P0 | 0 | — |
| P1 | 0 | — |
| P2 | 5 | R9A-01, R9A-02, R9A-03, R9A-05, R9A-06 |
| P3 | 8 | R9A-04, R9A-07, R9A-08, R9A-09, R9A-10, R9A-11, R9A-12, R9A-13 |

**Kernaussage:** Die fünf R8-Fixes funktionieren im jeweiligen Happy Path und die
Testsuite ist grün. Der neue Ausgabe-Deckel ist aber **nicht wasserdicht**: `batch` läuft
komplett daran vorbei (R9A-02), große Skalar-Strings und verschachtelte Listen entwerten
reale Antworten zu Meta-Stubs (R9A-01/03), und bei Nicht-ASCII-Text wird der Byte-Deckel
selbst überschritten (R9A-10). Der Fallback-Refactor ist im Apply-Pfad korrumpierungsfrei,
aber der Dry-Run hinkt hinterher (R9A-05).
