# Bughunt Runde 9 — Teil C: Verträge, Budgets, Hooks, Tests

**Prüfstand:** `/home/jo/.hermes/plugins/code_intel`, VERSION `0.6.54`
**Methode:** jeder R8-Befund gegen den aktuellen Code (Datei:Zeile + Belegzitat), zusätzlich
Live-Proben gegen die echten Dispatcher (`build_catalog` → `build_tool_specs` → `handler`),
Coverage-Gate end-to-end in einem Wegwerf-Git-Repo, Schema-vs-Verwendung-Audit per AST.
**Umgebung:** `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3`, Scratch unter
`/home/jo/.hermes/cache/scratch` (`r9cov/`, `probe_r9c*.py`, `probe_schema*.py`, `probe_union.py`).
**Testbasis:** `3880/3985 tests collected (105 deselected)`.

---

## 1. Summe

| Kategorie | Anzahl |
|---|---|
| R8-Befunde geprüft | **28** (R8-16 … R8-43) |
| davon **ERLEDIGT** | **2** (R8-28, R8-29 — nur Dispatcher-Ebene, mit neuer Regression) |
| davon **TEILWEISE** | **1** (R8-32) |
| davon **BESTÄTIGT / offen** | **25** |
| **neue Befunde** | **18** (R9C-01 … R9C-18; 6× P1, 7× P2, 5× P3) |
| wirkungslose Schema-Felder | **7** (davon 4 per Probe belegt) + **766** still akzeptierte op-fremde Feldkombinationen |

Der wichtigste Einzelbefund ist unverändert **R8-22**: das 90-%-Coverage-Gate kann keinen Commit
verhindern — jetzt auch **empirisch** belegt (Abschnitt 5). Der zweitwichtigste ist **neu**:
die R8-28-Reparatur (`cap_output`) hat einen Datenverlust-Pfad erzeugt, der bei `op=export` auf
diesem Repo **0 von 15.818 Symbolen** zurückgibt (R9C-03).

---

## 2. Status der R8-Befunde

| ID | Status | Beleg (Datei:Zeile) | Kurzbegründung |
|---|---|---|---|
| R8-16 | **BESTÄTIGT** | `tools/search_extractor.py:289-291`, `:298-309`, `:263-271`, `:379-382` | Verzeichnis-Modus kann `fmt_ok`/`fmt_err`-JSON nicht von einem Treffer unterscheiden (`query_str.startswith("{")` → `return None`) und meldet dann `status: ok`, `files_scanned: 0`, „No matches found in directory."; im Datei-Modus kommt `status: ok` **plus** `error`-Feld (weil `fmt_ok(**{"error": …})`). |
| R8-17 | **BESTÄTIGT** (4 Semantiken) | `:240-247`, `lsp/tools_core.py:341-357`, `lsp/tools_handler.py:386`+`:272` | `max_results=0` → (1) search: gar kein Scan → „No matches"; (2) symbols: unbegrenzt (2/2 Symbole); (3) references: unbegrenzt (Default `=0`); (4) **workspace_symbols: leer** (`total_returned: 0, total_found: 1, truncated: true`). Eine gemeinsame Beschreibung deckt das nicht ab. |
| R8-18 | **BESTÄTIGT** | `:263-280` | Verzeichnis-Trefferliste wird bei `remaining <= 0` abgeschnitten, das Ergebnis hat **kein** `truncated`/`dropped`: `match_count: 3` bei 32 vorhandenen Treffern, `symbols(dir, max_results=5)` → `total_symbols: 5`. |
| R8-19 | **BESTÄTIGT** | `lsp/tools_handler.py:431` vs `:444` | Schema deklariert `limit` (»Max results (default 50)«), Handler liest `args.get("max_results", 50)`. Probe: `limit=1` → 32 Symbole, `max_results=1` → 1 Symbol. Umgekehrt fehlt `max_results` im Schema von `code_meta` (Geister-Parameter). |
| R8-20 | **BESTÄTIGT** | `tools/unused.py:266-271`+`:290-326`, `:578-615`, `:647`+`:699-700`, `:319-324` | `depth` wird an zwei Helfer gereicht, die es **nie benutzen** (nur `rglob`+`max_files`); `timed_out = False` wird nirgends auf `True` gesetzt (der Timeout wird nur geloggt: `_check_functions_for_unused` → `logger.warning`) → im JSON gibt es gar kein `timed_out`-Feld; der Import-Cap loggt nur (`:319-324`) und liefert keinen Marker. Live: `timeout=1` loggt „Zeitbudget 1s überschritten", Antwort enthält nur die `max_files`-Warnung. |
| R8-21 | **BESTÄTIGT** | `tools/duplicates_extractor.py:199-200`, `:277`, `:422-441` | Sammelphase `break` bei Timeout **ohne Flag**; `start_time`/`source_files` werden zurückgegeben und nie benutzt (`:422`); Vergleichsphase bekommt ein **frisches** `deadline` (`:315`) → bis 2× `timeout`. |
| R8-22 | **BESTÄTIGT (empirisch)** | `scripts/pre-commit-hook:984` + `:986` | `check_coverage(staged)` Rückgabewert verworfen, danach unbedingt „✅ Alle 13 Pre-Commit-Checks bestanden". Zusätzlich fail-open: `:750-751` (kein `.coveragerc`), `:770-772` (exit 124), `:773-776` (exit ∉ {0,1}), `:788-789` (Report nicht gefunden). Beweis: Abschnitt 5. |
| R8-23 | **BESTÄTIGT** | `.githooks/pre-commit → ../scripts/pre-commit-hook`; `core.hooksPath=.githooks`; `scripts/pre-commit:103-112` | Zwei Hooks existieren. Der tote `scripts/pre-commit` hat Schwelle **30**, prüft Coverage über **4** Testdateien (gemessen: **33 %**, Marge 3 Punkte) und setzt `FAILED=1` → wird scharf, sobald `core.hooksPath` fehlt. `.git/hooks/pre-commit → ../../scripts/pre-commit` liegt zusätzlich noch als Altlast im Repo. |
| R8-24 | **BESTÄTIGT** | `scripts/version_check.py:38-46`, `:49-51` | `versions` enthält `plugin.yaml`, `pyproject.toml`, `CHANGELOG.md` — **kein `VERSION`**; `found` filtert `None` heraus, ein unparsebarer Kandidat verschwindet still → `return 0`. CI ruft das Skript (`.woodpecker.yml`, Step `version-consistency`). |
| R8-25 | **BESTÄTIGT (gemessen)** | `_import_graph.py:503-509`, `:250-256` | `_check_stale` baut bei **jedem** Cache-Hit einen neuen `ImportGraph` und ruft `probe.scan(depth)` → `for ext, lang in _EXT_TO_LANG.items(): root.glob("**/*"+ext)` = 13 Vollbaum-Globs. Messung (239 Dateien): Scan 1,56 s → Cache-Hit **0,14 s**, davon `_check_stale` allein **0,153 s**. |
| R8-26 | **BESTÄTIGT** | `tools/knowledge_graph.py:100-112`, `:115-130` | `_default_cache_path()` ruft `_evict_old_graphs(base)` **vor** dem Laden (`:111`); Eviction globbt nur `graph_*.db` (`:119`), die alten Namen (`<basename>.db`, R7-12) werden nie erfasst und bleiben für immer liegen. |
| R8-27 | **BESTÄTIGT (Repro)** | `tools/_fallback_worker.py:25`, `tools/batch.py:348-376` | Einziger absoluter Paket-Import im Baum (`from code_intel.tools.batch import …`), gespeist aus `PYTHONPATH=parents[2]` — funktioniert nur, wenn das Installationsverzeichnis `code_intel` heißt. Repro: Paket als `r9pkg/plugin` verlinkt → `ModuleNotFoundError: No module named 'code_intel'` im Worker (Fehler wird korrekt gemeldet, `batch.py:393-398`). |
| R8-28 | **ERLEDIGT** (Dispatcher) | `namespaces.py:411-424`, `_limits.py:43-102` | `cap_output` + `op_meta.caps_for` deckeln jede Dispatcher-Antwort: `max_results=10**9` → 166 Zeichen. **Regression** siehe R9C-03 (Datenverlust statt Kürzung); der Legacy-Pfad (`CODE_INTEL_NAMESPACES=0`) bleibt ungedeckelt (`code_symbols_tool(dir, 1e9)` → 11.860 Zeichen). |
| R8-29 | **ERLEDIGT** (Dispatcher) | `namespaces.py:419-424` | `op=symbols` auf ein Verzeichnis liefert 164 Zeichen statt 92 k — aber nur noch `{"truncated": true, "bytes": 43405, "hint": …, "keys": […]}`. Siehe R9C-03. |
| R8-30 | **BESTÄTIGT** | `tools/symbols.py` (`total_lines`), Probe | Leere Datei: `total_lines: 1`. `def f(:` → ein Symbol `f` mit `signature: "def f(:"`, `total_lines: 3`, kein Parse-Fehler-Hinweis. |
| R8-31 | **BESTÄTIGT** | `tests/test_type_hierarchy.py:723, 780, 830, 871` | Vier `@pytest.mark.xfail(reason="… don't raise IndexError (Python slicing is safe)")` archivieren die falsche Erwartung als Dauerzustand. |
| R8-32 | **TEILWEISE** | `tests/test_bughunt_r7.py:256-259`, `:262-297` | (a) Die `isinstance(_SYMBOL_LOCK, type(threading.RLock()))`-Prüfung **kann** rot werden (`isinstance(threading.Lock(), type(RLock()))` → `False`), sie testet nur Reentranz nicht *aus*. (b) `test_symbol_cache_survives_concurrent_clear_and_invalidate` ist echte Tautologie: `errors = []` wird von keiner der drei Threads je befüllt (kein `try/except`, kein `append`) — eine Exception im Thread färbt den Test nicht rot. |
| R8-33 | **BESTÄTIGT** | `tests/test_bughunt_r7_welle3.py:183-196` | `backup.symlink_to(victim)` (**:191**) passiert **vor** `create_backup()` (**:193**) — der Test prüft „Ziel existiert schon", nicht die TOCTOU-Lücke, die sein Name behauptet. |
| R8-34 | **BESTÄTIGT** | `tests/test_bughunt_r7_welle2.py:106`, `:125`, `:138` | R7-05/07/18/19-Tests rufen `_collect_function_definitions` / `_detect_duplicate_groups` direkt. Genau die Vertragsstellen (Frühabbruch `< 2 Funktionen`, stummer Sammel-Timeout, `max_files=0`) bleiben dadurch ungetestet. |
| R8-35 | **BESTÄTIGT (Repro)** | `lsp/bridge/pool.py:102-113`, `:146-153`; `lsp/bridge/server.py:917-929`, `:875-890` | `is_alive` wird **unter** `self._lock` gelesen und ruft bei Idle `shutdown()` → `_send_request("shutdown", timeout=5)` + `terminate()` + `wait(5)` ⇒ bis ~10 s. Repro: Fake-Bridge mit 2 s `shutdown` → `is_alive` hält das Pool-Lock 2,0 s, zweiter Thread wartet 1,9 s. |
| R8-36 | **BESTÄTIGT** | `lsp/extra/actions.py:136-138`, `:166-167` | LSP-Ausfall (`bridge is None or not ensure_initialized()`) **und** `apply_index` außerhalb des Bereichs liefern `fmt_err(f"Path not found: {path}")`. Zusatz: `:130` meldet bei fehlender Sprache „No LSP bridge for None". |
| R8-37 | **BESTÄTIGT** | `scripts/pre-commit-hook:913-929` | `check_version_consistency()`, `check_tag_exists()`, `check_yaml_files()`, `check_toml_files()`, `check_file_sizes()`, `check_changelog()`, `check_todo_fixme()` — sieben Aufrufe, **kein** Rückgabewert wird geprüft; `check_tag_exists` gibt ohnehin immer `True` zurück (`:148`). |
| R8-38 | **BESTÄTIGT** | `README.md:6` (»70 Tools, 3125 Tests«), `README.md:96` (»**Tests:** 2974 tests«), `skills/SKILL.md:3` (»~3000 Tests«) | Drei Zahlen in zwei Dateien; real: **3880 collected / 105 deselected** (`pytest --collect-only -q`). CHANGELOG nennt zusätzlich 3562. |
| R8-39 | **BESTÄTIGT** (+ Crash) | `scripts/health_check.py:368`, `:378-386` | `return 1 if n_critical > 0 else 0` → Warnungen können nie fehlschlagen; `if _ok: pass` (**:382-383**) ist toter Code; **schlimmer:** die Schleife `:378-381` berechnet `icon` und gibt **nichts** aus — weder `header` noch Issues werden je gedruckt. Zusätzlich crasht das Skript schon vorher (R9C-05). |
| R8-40 | **BESTÄTIGT** | `namespaces.py:222-232`, `:452`, `:403-405` | `_param_meta` vereinigt **alle** Felder aller Ops einer Gruppe; `_run` prüft nur `required`, nie ob ein Feld zum gewählten Op gehört. `op=overview` + `preset`/`rewrite` → `status: ok`. Quantifiziert: **766** op×Feld-Kombinationen werden still akzeptiert (max. 20 pro Op). |
| R8-41 | **BESTÄTIGT** | `tools/search_extractor.py:161-162` | Einzeltreffer-Grenze: `truncated = len(results) >= max_results` → bei **genau** erreichten `max_results=1` und 1 Treffer: `"truncated": true`. |
| R8-42 | **BESTÄTIGT** | `tools/export.py:28-32`, `:165-176`; `code_refactor`/`batch_refactor` Schemata | `code_export_tool(path, fmt, kind)` und beide Refactor-Ops haben **kein** `max_files`/`timeout`/`max_results`. Der Dispatcher-Cap kürzt nur die *Antwort*, nicht die *Arbeit* — und bei `export` kürzt er die Daten weg (R9C-03). |
| R8-43 | **BESTÄTIGT (Repro)** | `_write_guard.py:103-117` | Nur `candidate.is_symlink()` (letzte Komponente). Repro: `linkdir → real`, `linkdir/mod.py` → `reject_symlink_target` = `None` (erlaubt), `is_within_root` = `True`, obwohl `realpath` woanders hinzeigt. |

---

## 3. Neue Befunde

| ID | Befund | Sev | Datei:Zeile |
|---|---|---|---|
| R9C-01 | Union-Enum-Konflikt `code_graph.direction`: Schema erlaubt nur `LR\|TD`, `call_hierarchy` braucht `incoming\|outgoing\|both` — mit dem schema-konformen Wert kommt eine **leere Antwort (0 Zeichen)** | P1 | `namespaces.py:222-232`; `lsp/call_hierarchy.py:261`, `:290-312` |
| R9C-02 | `op=dependency_graph`: `format` ist gleichzeitig Steuer- und Op-Feld → Ausgabemodus nicht schaltbar; `format=json` (naheliegend) fällt auf Mermaid zurück (52 KB) und wird vom Cap durch reine Metadaten ersetzt | P1 | `namespaces.py:296-304`, `:317-318`; `tools/graph_analysis.py:186-192` (`format: str = "mermaid"`, `direction: str = "LR"`) |
| R9C-03 | `cap_output` kürzt **nicht verschachtelt**: passt ein einzelnes Listenelement nicht ins Budget, wird die *ganze* Antwort durch `{"truncated": true, "bytes": …, "keys": […]}` ersetzt → `op=export` liefert **0 von 15.818 Symbolen**, `op=symbols`(dir) **0 von 32** | P1 | `_limits.py:71-100` |
| R9C-04 | `unused_finder` auf einem **nicht existierenden Pfad** liefert ein normales Leer-Ergebnis (`total_unused: 0`, `files: []`) ohne Fehler — Tippfehler im Pfad = „Projekt ist sauber" | P1 | `tools/unused.py:280-288`, `:618-712` |
| R9C-05 | `scripts/health_check.py` **crasht** beim ersten Tool-Aufruf: `json.loads(code_symbols_tool(...))`, aber `code_symbols_tool` liefert seit 0.6.42 ein Rich-Panel (Default-Modus `panel`) → `JSONDecodeError`, Exit 1 mit Traceback, unabhängig vom Zustand | P1 | `scripts/health_check.py:94-95`; `_fmt.py:42`, `:78-80` |
| R9C-06 | `scripts/version_check.py` **gibt nie etwas aus**: der Drift-Block baut `status`-Strings und druckt sie nicht (`:56-60`), der Erfolgszweig ist `if not quiet: pass` (`:64-66`) — das CI-Gate `python scripts/version_check.py --quiet` ist damit ein stummer Exit-Code | P1 | `scripts/version_check.py:54-67` |
| R9C-07 | Hook meldet **»✅ Version ? konsistent«**, wenn *keine einzige* Version geparst wurde (`next(iter(unique), "?")`) — die stärkste Form von falschem Grün, im Scratch-Repo reproduziert | P2 | `scripts/pre-commit-hook:118-127` |
| R9C-08 | `check_schema_budget` und `check_token_gate` sind **fail-open** bei Exception/Timeout (`return True`), obwohl `assert_audit.py` selbst fail-closed wäre | P2 | `scripts/pre-commit-hook:814-816`, `:843-845` |
| R9C-09 | `code_export` schluckt **jeden** Fehler: pro Datei `except: continue`, außen `except: symbols = []` → `fmt_err("No symbols found")` ist nicht von „Projekt ohne Symbole" zu unterscheiden | P2 | `tools/export.py:98-105` |
| R9C-10 | `code_duplicates` hat **zwei Verträge**: Frühabbruch-Envelope (`project/total_functions/duplicates/total_duplicate_groups`) ohne `status`/`timed_out`/`truncated`, Normalpfad mit; die `max_files`-Kappung der Sammelphase erscheint in keinem von beiden | P2 | `tools/duplicates_extractor.py:426-432` vs `:370-400` |
| R9C-11 | `code_explain` deklariert `character`, `code_explain_tool` benutzt es nicht (AST-Audit; der Rumpf ruft `code_capsule_tool(path, line, …)` ohne `character`) | P2 | `tools/explain_extractor.py:18-23` (Param `:21`), Rumpf ab `:30` |
| R9C-12 | Der Cap-Hinweis nennt ein Feld, das es im Op nicht gibt: `"narrow with path=, depth=, limit="` — `code_search` hat **kein** `limit` (das wirksame Feld ist `max_results`) | P2 | `namespaces.py:423` |
| R9C-13 | `scripts/pre-commit` druckt bei Schwelle **30** die Meldung »below 50%« und misst nur 4 Testdateien (33 %, Marge 3 Punkte) | P2 | `scripts/pre-commit:103-112` |
| R9C-14 | Falsche Log-Meldung: ein Query-Kompilierfehler wird als `"search_extractor: page text extraction failed"` protokolliert und verschluckt | P3 | `tools/search_extractor.py:304-309` |
| R9C-15 | `op=call_hierarchy` liefert **Prosa** (`"Incoming Calls (…)"`) statt JSON — der einzige Op seiner Gruppe ohne `fmt_*`-Envelope | P3 | `lsp/call_hierarchy.py:312` |
| R9C-16 | `duplicates`/`unused_finder` liefern **kein `status`-Feld** (`fmt_json`/`fmt_report`), alle anderen Ops schon | P3 | `tools/duplicates_extractor.py:419`, `tools/unused.py:712` |
| R9C-17 | `seen_spans` wird pro *Match* neu angelegt → Treffer können sich über Matches hinweg innerhalb einer Datei doppeln (der Einzeldatei-Pfad dedupliziert korrekt) | P3 | `tools/search_extractor.py:334` |
| R9C-18 | Hook behauptet hart »Alle **13** Pre-Commit-Checks bestanden« — Doku sagt 12 (`:5-23`), übersprungene Checks (z. B. Coverage ohne `.py`-Datei) zählen mit | P3 | `scripts/pre-commit-hook:986` |

### Belege und Repros im Detail

**R9C-01 — `direction` im Union-Schema macht `call_hierarchy` unbenutzbar**

```
code_graph.direction -> {"type": "string", "description": "Mermaid graph direction: 'LR' (left-right) or 'TD' (top-down)", "enum": ["LR", "TD"]}
```
`dependency_graph` gewinnt den Merge nur, weil seine Beschreibung länger ist (`namespaces.py:230`).
`lsp/call_hierarchy.py:290/300` prüft `direction in ("incoming","both")` bzw. `== "both"` — `"LR"`
trifft keinen Zweig, `result_lines` bleibt leer:

```
'incoming' -> 44 chars  | Incoming Calls (namespaces.py:306):   (none)
'LR'       ->  0 chars  |            <-- schema-konformer Wert, leere Antwort
None       -> 90 chars  | Incoming Calls (…):   (none)  Outgoing Calls (…):   (none)
```

Repro:
```python
H["code_graph"]({"op": "call_hierarchy", "path": P, "line": 306, "direction": "LR"})  # -> ""
```
**Fix:** pro Op ein eigenes enum (Schema aus `_param_meta` nur für gleiche Semantik mergen,
sonst Schlüssel qualifizieren) und in `_run` bei Enum-Verstoß `fmt_err` zurückgeben;
`call_hierarchy` zusätzlich auf `fmt_ok` umstellen.

**R9C-02 — `format` als Steuer- und Op-Feld**

`_op_owns_format()` (`namespaces.py:296-304`) verhindert das Poppen von `format`, wenn das Ziel-Op
selbst `format` deklariert. Bei `dependency_graph` heißt das: der Modus bleibt auf dem Dispatcher-
Default, und der Wert landet beim Op als Graphformat.

```
format='mermaid' -> 8092 chars  | graph LR  __init__.py --> schemas.py …
format='tree'    -> 8096 chars  | /…/lsp/bridge/__init__.py ├── discovery.py …
format='json'    ->  188 chars  | {"truncated": true, "bytes": 52701, "hint": …}   <-- Daten weg
```
**Fix:** Steuerfeld umbenennen (`output`/`mode`, bereits als Alias `_raw` vorhanden) und `format`
konsequent dem Op überlassen; oder `format` im Schema des Ops auf `mermaid|tree|json` erweitern und
im Handler beide Bedeutungen trennen.

**R9C-03 — `cap_output` erzeugt Datenverlust statt Kürzung**

`_limits.py:72-90` halbiert nur Listen der Form `[{…}]`. Ist **ein** Element größer als das Budget,
läuft `keep` auf 0, die Schleife endet, und `:94-100` gibt ausschließlich Metadaten zurück.
`symbols_by_file` ist ein **dict** und steht in keiner `_LIST_KEYS`-Kategorie (`:24-27`), also
greift für `export` nie eine Kürzung.

```
op=export  (echtes Repo, 234 Dateien) -> 175 chars: {"truncated": true, "bytes": 3685712, "keys": ["project","symbols_by_file","total_files","total_symbols"]}
op=symbols (Verzeichnis)              -> 164 chars: {"truncated": true, "bytes": 43405,   "keys": ["file_count","path","results","total_symbols"]}
op=export fmt=summary                 -> 879 chars, status ok (funktioniert)
```
**Fix:** rekursiv kürzen (ein Element je Liste behalten, `dropped`/`of` je Ebene), `dict`-Container
mit `max_keys` behandeln, und bei „nichts passt" mindestens **ein** Element + `truncated` liefern
statt nur Metadaten.

**R9C-04 — `unused_finder` auf Tippfehler-Pfad**

```
vorhandenes Verzeichnis -> {"project": "…/tmp2dn_qx7g", "total_unused": 1, "files": [ … ]}
nicht vorhanden         -> {"project": "…/nope", "total_unused": 0, "files": [], "max_files_limit": 500}
```
`_find_unused_imports`/`_find_unused_functions` geben bei `not root.exists()` `[]` zurück
(`tools/unused.py:281-282`, `:584-585`), der Aufrufer baut daraus ein Erfolgs-Report.
**Fix:** Existenz im öffentlichen Tool prüfen (`fmt_err("Path not found: …")` wie `duplicates`).

**R9C-05 / R9C-06 — zwei Skripte, die nichts mehr tun**

```
$ python3 scripts/health_check.py
Traceback … File "scripts/health_check.py", line 95, in <lambda>
    lambda: json.loads(code_symbols_tool(str(CODE_INTEL_PY), kind="function")))
json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)
exit=1

$ python3 scripts/version_check.py ; echo exit=$?
exit=0          # keine Ausgabe, obwohl der Drift-Zweig Text baut
```
Ursache health_check: `_fmt.py:42` (`default="panel"`), `json_mode()` nur im Dispatcher gesetzt.
Ursache version_check: `if not quiet: pass` (`:65-66`) und der Drift-Block druckt `status` nie.
**Fix:** in beiden Skripten `set_output_mode("json")` (bzw. `_raw=True`) vor dem Aufruf und die
`print`-Aufrufe wiederherstellen; `VERSION` in die Prüfliste aufnehmen.

**R9C-07 — falsches Grün im Hook**

Im Scratch-Repo (kein `VERSION`, kein `CHANGELOG.md`) druckt der Hook `✅ Version ? konsistent`,
weil `unique` leer ist und `next(iter(unique), "?")` den Platzhalter liefert.
**Fix:** `if len(versions) < 4 or any(v is None …): return False`.

---

## 4. Wirkungslose Schema-Felder

### 4.1 Deklariert, aber ohne jede Wirkung (AST-Audit + Live-Probe)

| Feld | Op(s) | Beleg | Nachweis |
|---|---|---|---|
| `limit` | `code_meta op=workspace_symbols` | `lsp/tools_handler.py:431` vs `:444` | `limit=1` → 32 Symbole (R8-19) |
| `max_results` (**nicht deklariert**) | `code_meta op=workspace_symbols` | `lsp/tools_handler.py:444` | wirkt, ist aber im Schema von `code_meta` nicht vorhanden → nur „blind" nutzbar |
| `depth` | `code_review op=unused_finder` | `tools/unused.py:266-271`, `:290-326`, `:578-615` | an Helfer gereicht, dort nie gelesen; `depth=1` und `depth=3` liefern identische Ausgabe |
| `character` | `code_search op=explain` | `tools/explain_extractor.py` | Parameter wird von `code_explain_tool` nicht verwendet |
| `timeout` | `code_search op=search/symbols/overview` | Union aus `search_by_error` | `_code_search_directory` hat keinen Timeout-Parameter → wirkungslos |
| `max_findings` | `code_search op=search` | Union aus `todo_finder` | wird von der Suche ignoriert |
| `error` | `code_search op=*` außer `search_by_error` | Union aus `search_by_error` | still akzeptiert, nie gelesen |

### 4.2 Union-Semantik-Konflikte (ein Feldname, zwei Bedeutungen)

| Gruppe | Feld | Konflikt |
|---|---|---|
| `code_graph` | `direction` | `call_hierarchy`: `incoming/outgoing/both` ⇄ `dependency_graph`: `LR/TD` → **ENUM-Konflikt**, gemergtes Enum ist `LR|TD` (R9C-01) |
| `code_search` | `max_results` | `search`: »default 50« ⇄ `symbols`: »default 200, use 0 for unlimited« → im Schema steht die `symbols`-Beschreibung, `op=search` hat aber Default **50** und `0` = „nichts" |
| `code_search` | `max_files` | `overview`: »0 = alle« ⇄ `search_by_error`: »default 500« → gemergt bleibt nur eine Beschreibung |
| `code_review` | `max_files` | Defaults 10/15/20/200/500 je Op → `DEFAULT-KONFLIKT` (geprüft: nur Beschreibungen, kein Schema-`default`, daher still) |
| `code_search` | `depth` | nur `symbols` deklariert es (»0 = top-level only«); jede andere Op-Beschreibung fehlt → ein `depth` bei `overview` ist zufällig wirkungslos |

### 4.3 Umfang des stillen Akzeptierens (R8-40)

Felder pro Gruppe (Union) vs. Felder je Op — die Differenz wird **kommentarlos** angenommen:

| Gruppe | Union | Ops | fremde Felder je Op (max) |
|---|---|---|---|
| `code_search` | 19 | 8 | 16 |
| `code_lsp` | 10 | 20 | 8 |
| `code_graph` | 18 | 12 | 16 |
| `code_edit` | 23 | 11 | 20 |
| `code_review` | 16 | 7 | 13 |
| `code_git` | 7 | 5 | 6 |
| `code_meta` | 11 | 7 | 10 |

Summe: **766** op×Feld-Kombinationen. **Fix:** in `_run` (`namespaces.py:403`) die Feldnamen gegen
`properties` des Ziel-Ops prüfen und bei Fremdfeldern `status: "error"` mit `allowed_fields`
zurückgeben (oder mindestens `"ignored": [...]` im Erfolgspayload).

---

## 5. Coverage-Gate: empirischer Beweis (R8-22)

Wegwerf-Repo `/home/jo/.hermes/cache/scratch/r9cov`: `pkg/core.py` mit 9 Funktionen, davon **eine**
getestet, `.coveragerc` mit `source = pkg`, Kopie des echten Hooks unter `scripts/pre-commit-hook`,
`core.hooksPath=.githooks`, `HERMES_PYTHON` = Hermes-venv.

```
$ git add -A && git commit -m "untested module, coverage far below 90"
🔍 Pre-Commit-Check: 7 Dateien staged
── ⚠️  Warnings (non-blocking) ──
  ✅ Version ? konsistent
── 🔴 Blocking Checks ──
  ✅ Ruff: keine Probleme
── 🧪 Tests ──
  ✅ Tests bestanden (1 passed in 0.11s)
── 📊 Coverage ──
  📊 Coverage (≥90%)... ⚠️  24% (unter 90%)
     → Coverage-Schwelle von 90% nicht erreicht!

✅ Alle 13 Pre-Commit-Checks bestanden
COMMIT_EXIT=0
[master 0782d99] untested module, coverage far below 90
```

**Ergebnis:** 24 % Coverage, Commit landet, Ausgabe behauptet Erfolg. Ursache: `pre-commit-hook:984`
verwirft den Rückgabewert (`check_coverage` gibt korrekt `False` zurück, `:787`), `:986` druckt
unbedingt die Erfolgszeile. Dazu vier Fail-open-Pfade (`:750`, `:770`, `:773`, `:788`).

**Zusatzbefund:** das Gate misst **projektweite** Coverage über die ganze Suite. Eine neue,
ungetestete Datei mit 20 Statements senkt 10.135 Statements um 0,2 % — sie kann die 90 %-Schwelle
strukturell nicht unterschreiten, solange der Rest getestet ist. Das Gate ist damit selbst dann
wirkungslos, wenn der Rückgabewert ausgewertet würde.

**Fix (Reihenfolge):**
1. `if not check_coverage(staged): return 1` — und die Erfolgszeile nur im Erfolgsfall drucken.
2. Die vier `return True`-Zweige auf `return False` (oder `status: "unknown"` + Abbruch) umstellen;
   ein Gate, das bei Timeout grün wird, ist kein Gate.
3. Zusätzlich **Diff-Coverage** für die gestagten Dateien messen (`--cov-report=json` +
   `coverage report --include=<staged>`) und mit einer eigenen Schwelle prüfen — sonst bleibt die
   projektweite Zahl blind für neue ungetestete Funktionen.

---

## 6. Empfehlungen (priorisiert)

1. **R8-22 + R9C-08**: Coverage-Gate scharf schalten (Rückgabewert, fail-closed, Diff-Coverage).
   Ohne das ist jede weitere Runde blind — genau wie in der Roadmap notiert.
2. **R9C-01/02 + R8-17/19/40**: ein Vertrag pro Op. Konkret: Feldvalidierung in `namespaces._run`,
   `0 = unlimited` nur noch dort, wo es implementiert ist, und Enum-Konflikte auflösen. Das ist die
   ergiebigste Fehlerklasse — 766 stille Akzeptanzen und vier `max_results`-Semantiken.
3. **R9C-03**: `cap_output` rekursiv kürzen. Sonst ist `op=export`/`op=symbols` auf jedem realen
   Projekt ein Nullergebnis, und die R8-28-Reparatur hat den Fehler nur verschoben.
4. **R8-16 + R9C-04**: „konnte nicht suchen" von „nichts gefunden" trennen. Ein `status: ok` bei
   `files_scanned: 0` ist die gefährlichste Form von Antwort.
5. **R9C-05/06 + R8-24/39**: die zwei Gate-Skripte reparieren (`set_output_mode("json")`,
   `VERSION` prüfen, Ausgabe wiederherstellen) — sie sind heute beide funktionslos.
6. **R8-23**: `scripts/pre-commit` löschen (oder auf denselben Hook symlinken) und die Altlast
   `.git/hooks/pre-commit` entfernen; zwei Hooks mit 30 % / 90 % sind ein Zufallsgenerator.
7. **R8-31/32/33/34**: die vier `xfail` und die drei wirkungslosen Tests sind billig zu reparieren
   und blockieren sonst dauerhaft die Regressionserkennung genau dort, wo R7-Fixes sitzen.

---

## 7. Anhang: Reproduktion

Alle Artefakte liegen unter `/home/jo/.hermes/cache/scratch` (nicht im Repo).

```bash
# 1) Coverage-Gate (R8-22) — Wegwerf-Repo mit echtem Hook
cd /home/jo/.hermes/cache/scratch/r9cov
git add -A && env -u PYTHONPATH \
  HERMES_PYTHON=$HOME/.hermes/hermes-agent/venv/bin/python3 \
  git commit -m "untested module"      # -> "✅ Alle 13 …" bei 24 % Coverage, Exit 0

# 2) Dispatcher-Verträge (R8-16/17/18/19/29/40/41, R9C-01/02/03/04/12)
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_r9c.py
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_r9c2.py
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_r9c3.py

# 3) Schema-vs-Verwendung (R8-19/20, R9C-11/12, Abschnitt 4)
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_schema.py    # Handler-Ebene
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_schema3.py   # transitiv, AST
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_union.py     # Union-Konflikte

# 4) LSP-Pool-Lock (R8-35)
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 probe_r8_35.py

# 5) Skripte (R9C-05/06, R8-24/39)
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/health_check.py   # Traceback
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/version_check.py  # keine Ausgabe

# 6) Fallback-Worker (R8-27) — Installationsverzeichnis != "code_intel"
env -u PYTHONPATH PYTHONPATH=/home/jo/.hermes/cache/scratch/r9pkg \
  ~/.hermes/hermes-agent/venv/bin/python3 \
  tools/_fallback_worker.py r9pkg/in.json r9pkg/out.json    # ModuleNotFoundError

# 7) Symlink-Prüfung (R8-43)
#    linkdir -> real ; linkdir/mod.py  => reject_symlink_target() == None

# 8) Testzahlen (R8-38)
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests/ --collect-only -q --no-cov | tail -1
```

**Grenzen dieser Runde:** R8-35 ist mit einer Fake-Bridge belegt (2 s statt der realen ~10 s
`shutdown`), nicht mit einem echten pylsp-Idle-Timeout. R8-25 ist auf 239 Dateien gemessen — die
Aussage skaliert linear mit der Projektgröße, ein Monorepo-Wert wurde nicht erhoben.
`code_lsp`-Ops wurden nur dort geprüft, wo pylsp die Methode unterstützt (`workspace/symbol` und
`callHierarchy` fehlen → Fehlerpfad statt Erfolgspfad).
