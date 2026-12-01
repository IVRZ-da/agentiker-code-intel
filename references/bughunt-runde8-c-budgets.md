# Bughunt Runde 8 — Teil C: Ausgabe-Verträge, Budgets, Format-Modi, Gates

Scope: `code_intel` 0.6.53 (`/home/jo/.hermes/plugins/code_intel`), 7 Dispatcher / 70 Ops.
Read-only erzeugt. Alle Proben liefen gegen das Repo selbst, ohne Schreibzugriff.

Reproduktion (Beispiel):

```bash
cd /home/jo/.hermes/plugins && env -u PYTHONPATH PYTHONPATH=/home/jo/.hermes/plugins \
  /home/jo/.hermes/hermes-agent/venv/bin/python -c '<probe>'
```

Hilfs-Catalog für alle Proben:

```python
cat = namespaces.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
S = {s["name"]: s for s in namespaces.build_tool_specs(cat)}   # S[group]["handler"](dict(op=..., **args))
```

Bilanz: **17 Befunde** — 3×P1, 8×P2, 6×P3. Kein Produktivcode, keine Tests geändert.

## Befunde

### R8-C1 `code_graph op=dependency_graph` ist im JSON-Modus standardmäßig kein JSON (P1)

**Ort:** `tools/graph_analysis.py:188` (`format: str = "mermaid"`), `:220-253` (Dispatch),
`:265` (`"enum": ["mermaid", "tree"]`), Gegenstück `namespaces.py:292-300` (`_op_owns_format`).

**Beleg:**

```
dependency_graph format=None      : json_parse=False  first60='graph LR'
dependency_graph format='json'    : json_parse=True   first60='{\n  "path": ...'
dependency_graph format='mermaid' : json_parse=False  first60='graph LR'
dependency_graph format='tree'    : json_parse=False  first60='/home/jo/.../__init__'
```

Ursache: `_op_owns_format("dependency_graph")` liefert True, deshalb wird `format` **nicht**
als Ausgabemodus abgefangen, sondern roh an die Op gereicht. Die Op defaultet auf
`mermaid` (Zeile 188) und liefert dann Mermaid-Text. Gleichzeitig erlaubt ihr Schema
(`:265`) nur `mermaid|tree` — der **einzige** JSON-erzeugende Wert (`json`, Zeile 225)
ist im Enum nicht enthalten. Ein Host, der das Enum prüft, kann JSON also gar nicht
anfordern; ein Aufruf ohne `format` bekommt zwingend Prosa.

**Wirkung:** Der Agent bekommt im Default-Modus `"graph LR"`-Text statt Daten und kann
Kanten nicht weiterverarbeiten. Genau der Runde-6-Fix (f97c5809) hat die eine Hälfte
repariert (`format` kommt an) und die andere kaputt gelassen (Default + Enum).
`tests/test_output_mode.py:243` zementiert das falsche Enum
(`assert prop["enum"] == ["mermaid", "tree"]`), der Test kann den Fehler nicht finden.

**Severity:** P1

---

### R8-C2 `code_search op=overview <dir>` zerstört den JSON-Kanal (P1)

**Ort:** `tools/overview.py:271-295` — Verzeichniszweig ruft `code_overview_tool()` pro
Datei (gibt JSON-Dokumente zurück) und macht `"\n\n".join(results)` (`:295`).

**Beleg (3 Dateien, `max_files=3`):**

```
1) overview-dir len 9636 first 80: '{\n  "status": "ok",\n  "path": "/home/.../ast_edi'
   json.loads: FAIL Extra data: line 10 column 1 (char 180)
```

Mit Default (`max_files=200`) auf dem Repo: **3.229.416 Zeichen**, ebenfalls nicht parsebar.
Zwei weitere Vertragsbrüche im selben Zweig: der Kappungshinweis wird als **Prosa-Zeile**
in den JSON-Strom gehängt (`:291-294`: `"[gekappt: N weitere Dateien ...]"`), und der
Leerfall gibt `"No supported files found."` als reinen Text zurück (`:295`).

**Wirkung:** Genau der Fall, den R7-16 beheben sollte (Budget), ist jetzt billiger, aber
der Output ist für einen Agenten unbrauchbar: `json.loads` scheitert, `_compact_result`
(`namespaces.py:262-289`) lässt den Blob unverändert durch, 3,2 MB landen im Kontext.
Ein Agent, der `overview` über ein Verzeichnis macht, verliert den gesamten Rest des Turns.

**Severity:** P1

---

### R8-C3 Das Budget in `op=help` (`max_items`, `max_tokens`) wird nirgends durchgesetzt (P1)

**Ort:** `tools/op_meta.py:190-195` (`caps_for`), `:226` (`limits: max_items=…, max_tokens=…`),
`namespaces.py:262-289` (`_compact_result` — kürzt nur Whitespace, nie Inhalt).

**Beleg:** `caps_for` wird ausschließlich von `tests/test_op_meta.py` und von
`help_text()` aufgerufen — **kein** Handler, kein Dispatcher liest die Caps. Gleichzeitig
wirbt `op=help` mit ihnen (`tests/test_namespaces.py:246` prüft, dass `max_tokens=1500`
im Help-Text steht). Gemessene Ist-Größen (json-Modus, Default-Argumente, Repo als Ziel):

| Op | Budget laut `op_meta` | tatsächliche Antwort |
|---|---|---|
| `search` (dir, `max_results=100000`) | 50 / 1.500 | 4.579.421 Zeichen / 23.838 Treffer |
| `overview` (dir) | 80 / 2.000 | 3.229.416 Zeichen |
| `export` | 50 / 2.000 | 3.224.172 Zeichen (kein Limit-Parameter im Schema!) |
| `symbols` (dir, `max_results=0`) | 200 / 1.500 | 423.270 Zeichen / 1.999 Symbole |
| `unused_finder` | 50 / 1.500 | 150.012 Zeichen |
| `refactor` (dry_run) | – | 886.927 Zeichen (kein Match-Cap) |

**Wirkung:** Die Zahl im `help`-Text ist eine Zusage, die der Agent für Planung hält
(“bleibt unter 1.500 Tokens”) und die real um Faktor 100–3.000 gerissen wird. Ein
einziger `search`-Aufruf kann den Kontext füllen. `refactor` und `export` haben nicht
einmal einen Parameter, mit dem der Aufrufer kürzen könnte.

**Severity:** P1

---

### R8-C4 `max_results=0` bedeutet in drei Ops desselben Dispatchers drei verschiedene Dinge (P2)

**Ort:** `tools/search_extractor.py:239-247` (`remaining = max_results`, `if remaining <= 0: break`),
`tools/symbols.py:229` / `:273` (`if max_results > 0` → 0 = unbegrenzt),
`lsp/tools_core.py:396` (`if max_results > 0` → 0 = unbegrenzt),
gemeinsame Beschreibung aus `tools/symbols.py:359` über `namespaces.py:218-231`:

```json
"max_results": {"type":"integer","description":"Maximum results to return (default: 200, use 0 for unlimited)"}
```

**Beleg:**

```
search  dir max_results=0   -> {"status":"ok","message":"No matches found in directory.","files_scanned":0,"match_count":0}
search  file max_results=0  -> match_count 1, truncated true
search  file max_results=-5 -> match_count 1, truncated true
symbols dir max_results=0   -> total_symbols 1999 (unbegrenzt)
references max_results=0    -> unbegrenzt (Code ok)
```

**Wirkung:** Die einzige im Schema sichtbare Beschreibung sagt „0 = unlimited“. Wer sich
daran hält und `code_search op=search max_results=0` aufruft, bekommt `status: ok` +
„No matches found“ und schließt korrekt aussehend, es gäbe keine Treffer. Das ist ein
stiller Falschbefund auf dem wichtigsten Suchpfad. Zusätzlich: `_param_meta` wählt
„längste Beschreibung gewinnt“ (`namespaces.py:226`), obwohl der Docstring „first
non-empty wins“ sagt — deshalb überschreibt die Symbols-Beschreibung die abweichende
Search-Semantik.

**Severity:** P2

---

### R8-C5 Verzeichnis-Pfade kappen ohne Kennzeichnung (P2)

**Ort:** `tools/search_extractor.py:262-277` (kein `truncated` im Verzeichnis-Zweig, obwohl
`remaining <= 0` abbricht), `tools/symbols.py:271-286` (`syms = syms[:available]`, kein Flag),
`tools/export.py:28-32` (kein Limit), `tools/refactor_extractor.py:141-149` (kein Cap).

**Beleg:** Der Einzeldatei-Zweig setzt `"truncated": …` (`search_extractor.py:215,221`),
der Verzeichnis-Zweig nicht — Probe oben: 23.838 Treffer, `match_count` == gelieferte
Menge, kein `truncated`. `symbols`-Verzeichnis: `sym_count`/`total_symbols` zählen nur die
gekappte Menge, kein Hinweis auf den Rest.

**Wirkung:** Der Agent kann „genau N Treffer“ nicht von „bei N abgeschnitten“ unterscheiden
und hält eine Teilmenge für vollständig — klassischer Fall von falscher Entscheidung ohne
Fehlermeldung. (Der `unused_finder` macht es für Funktionen seit R7-05 richtig:
`references_complete: False` + `warning`.)

**Severity:** P2

---

### R8-C6 `code_meta op=workspace_symbols`: Schema-Feld `limit` ist wirkungslos, wirksames Feld fehlt im Schema (P2)

**Ort:** `lsp/tools_handler.py:431` (`"limit": {"description": "Max results (default 50)."}`)
gegen `:438-445`:

```python
def _handle_code_workspace_symbols(args, **kw):
    return code_workspace_symbols_tool(..., max_results=args.get("max_results", 50))
```

**Beleg:** `limit` wird nirgends gelesen; `max_results` steht in keinem Schema der Gruppe
(`code_meta`-Properties: `depth, fmt, force_rescan, framework, kind, language, limit, line,
op, path, query, style`). `tools/op_meta.py:114` übernimmt das kaputte Schema
(`optional: kind, language, limit, path`) — `validate_against(cat)` meldet trotzdem `OK`,
weil es Registry gegen Schema prüft, nicht Schema gegen Handler (`op_meta.py:284`).
`inspect.getsource`-Abgleich über alle 70 Handler findet genau diesen einen Treffer.

**Wirkung:** Wer `limit=200` setzt (das dokumentierte Feld), bekommt still 50 Ergebnisse.
Wer `max_results=200` setzt (wirkt), hat es nicht im Schema — ein Schema-validierender
Host kann es verwerfen. Der Konsistenztest kann diese Fehlerklasse grundsätzlich nicht
sehen; er ist der einzige Wächter für Schema/Handler-Drift.

**Severity:** P2

---

### R8-C7 `unused_finder`: `depth` ohne Wirkung, Import-Cap verschluckt, `timed_out` nie gesetzt (P2)

**Ort:** `tools/unused.py:266-326` (`_find_unused_imports(path, depth=5, max_files=0)` —
`depth` kommt im Rumpf nicht vor, gescannt wird `root.rglob`), `:292,297-299,319-326`
(`limit_reached` wird nur geloggt, der Rückgabewert ist `list`), `:508,563,566-570`
(Timeout-Flag), `:715-730` (Schema verspricht `depth`: „Scan depth for directories (default: 5)“).

**Beleg:**

```
code_unused_finder(path='/nope/x') -> {"project":"/nope/x","total_unused":0,"files":[],"max_files_limit":500}
```

Kein Fehler, kein `status`, sieht wie ein sauberes Projekt aus. Und für `kinds=["imports"]`
gibt es keinen `max_files_limit`-Hinweis in der Antwort, obwohl der Scan bei 500 Dateien
abbricht (der R7-05-Hinweis `references_complete` existiert nur im Funktions-Zweig,
`:601-613`).

**Wirkung:** `depth` ist ein toter Regler (ein Agent glaubt, den Scan zu begrenzen, und
liest weiter `node_modules`-freie, aber beliebig tiefe Bäume); der Import-Cap ist
unsichtbar; und ein Timeout ist nicht erkennbar: das Flag `timed_out` in
`code_unused_finder_tool` (`:647`) wird nie auf True gesetzt (der Rückgabewert von
`_find_unused_functions` ist eine Liste), also ist die Warnung
`"Scan timed out after {timeout}s. Results may be incomplete."` (`:702-703`) toter Code.
Der innere Timeout in `_check_functions_for_unused` (`:508,563,569`) loggt nur auf
stderr — der Agent sieht nichts.

**Severity:** P2

---

### R8-C8 „Konnte nicht suchen“ wird als „nichts gefunden“ ausgegeben (P2)

**Ort/Beleg** (drei Ops, echte Ausgaben):

| Aufruf | Antwort | Aussage für den Agenten |
|---|---|---|
| `code_search op=search path=<dir> preset=zzz` | `{"status":"ok","message":"No matches found in directory.","files_scanned":0}` (`search_extractor.py:262-270`) | „kein Treffer“ statt „Preset unbekannt“ |
| `code_search op=search path=<file> preset=zzz` | `{"status":"ok","error":"Unknown preset 'zzz' …"}` (`:375-380`, `fmt_ok`) | Fehler mit `status: ok` |
| `code_search op=explain path=<dir>` | `{"status":"ok","symbol":null,"reference_count":0,"complexity":{"total":0,"rank":"N/A"}}` | „Symbol ohne Referenzen“ |
| `code_review op=tests_for_symbol path=<dir>` | `{"symbol":null,"test_files":[],"total_tests_found":0,"coverage_estimate":"none"}` | „es gibt keine Tests“ |
| `code_review op=unused_finder path=/nope/x` | `{"total_unused":0,"files":[]}` | „nichts unbenutzt“ |

**Wirkung:** Der wichtige Unterschied „nichts gefunden“ vs. „konnte nicht suchen“ ist in
vier der fünf Fälle nicht erkennbar; nur `definition`/`diagnostics` tragen ein `warning`
(`{"method":"fallback","warning":"Unsupported language …"}`). Ein Fehlschlag ist ein
stiller Erfolg — die teuerste Sorte Fehler, weil der Agent darauf aufbaut.

**Severity:** P2

---

### R8-C9 Das Coverage-Gate mit Schwelle 90 kann nie einen Commit verhindern (P2)

**Ort:** `scripts/pre-commit-hook:738` (`COVERAGE_THRESHOLD = 90`),
`:741-790` (`check_coverage` → `return False` bei <90), `:982-984`:

```python
    # 13. Coverage Gate (non-blocking — nur Warnung)
    print_header("📊 Coverage")
    check_coverage(staged)          # Rückgabewert verworfen
    print(f"\n✅ Alle {13} Pre-Commit-Checks bestanden")   # :986, unbedingt
```

**Beleg:** `check_coverage` ist die einzige Stelle mit dem 90er-Wert und wird an `:984`
ohne `if not …: return 1` aufgerufen; danach druckt `:986` immer „Alle 13 … bestanden“.
Zusätzlich fail-open: Timeout → `return True` (`:772`), fremder Exitcode → `return True`
(`:774-776`), fehlende `.coveragerc` → `return True` (`:747`).

**Wirkung:** Ein Commit mit 40 % Coverage geht grün durch und behauptet dabei „alle 13
Checks bestanden“. Die Zahl 90 ist reine Prosa; als Regressionsbremse existiert sie nicht.
Der CHANGELOG-Satz („Gate im Pre-Commit-Hook von 60 auf 90 angehoben“,
`CHANGELOG.md:6-7`)
ist nur insofern korrekt, als die Zahl in der **ausgeführten** Datei steht (s. R8-C10).

**Severity:** P2

---

### R8-C10 Drei Hook-Artefakte, zwei davon tot — und das tote kann sein Test-Gate nie rot machen (P2)

Ist-Zustand (`git config core.hooksPath` → `.githooks`):

| Artefakt | Zeigt auf / Inhalt | Wird ausgeführt? |
|---|---|---|
| `.githooks/pre-commit` | Symlink → `../scripts/pre-commit-hook` (40 KB, Schwelle 90) | **ja** (via `core.hooksPath`) |
| `scripts/pre-commit` | eigenständiges Bash-Skript, Schwelle **30** | nein |
| `.git/hooks/pre-commit` | Symlink → `../../scripts/pre-commit` | nein (durch `core.hooksPath` entwertet) |

**Beleg für die Konsequenz:** `scripts/pre-commit:78` und `:88` prüfen Tests mit
`if python3 -m pytest … | tail -3; then` — der Exitcode der Pipeline ist der von `tail`,
also **immer 0**. Das Skript würde also selbst dann „Tests OK“ melden, wenn die Suite
rot ist. `:103` meldet bei Verstoß „below 50 %“, die Schwelle im Code ist aber 30
(`:97`). Weil dieses Skript nie läuft, ist der Effekt heute null — aber es ist die Datei,
die ein Mensch beim Suchen nach „dem Hook“ zuerst findet und dann patcht.

**Beleg für die CHANGELOG-Frage:** `git log -S "COVERAGE_THRESHOLD = 60" -- scripts/pre-commit-hook`
→ `a137677` (eingeführt), `ec70def` (entfernt); `-S "COVERAGE_THRESHOLD = 90"` → `ec70def`.
Die 60→90-Änderung liegt also tatsächlich in der **ausgeführten** Datei. Die Behauptung
„Gate“ bleibt trotzdem falsch (R8-C9).

**Wirkung:** Zwei von drei Artefakten sind irreführend; das eine kann nie rot werden, das
andere ist wirkungslos. Ein Agent, der „den Pre-Commit-Hook“ anpassen soll, ändert mit
50 % Wahrscheinlichkeit die falsche Datei und sieht keinen Effekt.

**Severity:** P2

---

### R8-C11 `scripts/version_check.py` prüft `VERSION` nicht und ist fail-open (P2)

**Ort:** `scripts/version_check.py:41-52` — vergleicht nur `plugin.yaml`, `pyproject.toml`,
`CHANGELOG.md`; `VERSION` fehlt. `:55-57` filtert `None` heraus:

```python
found = {k: v for k, v in versions.items() if v is not None}
if not found: return 2
unique = set(found.values())
```

**Beleg:** `VERSION` = `0.6.53` ist die Datei, aus der der Hook den Tag prüft
(`scripts/pre-commit-hook:132-148`), wird aber von keinem Version-Gate validiert. Fällt
der CHANGELOG-Regex aus (z. B. Formatwechsel `## 0.6.54` ohne Klammern — der Hook-Regex
`:121` erlaubt beides, `version_check.py:45` verlangt `^## \[`), bleibt nur noch ein
einziger Wert übrig, `len(unique) == 1`, Gate grün.

**Wirkung:** Ein Release mit `VERSION=0.6.54` und überall sonst `0.6.53` passiert die
CI (`version-consistency` in `.woodpecker.yml`), weil die kanonische Datei nicht
mitgeprüft wird; ein nicht parsbarer CHANGELOG macht das Gate still grün statt rot.

**Severity:** P2

---

### R8-C12 Version-/CHANGELOG-/Datei-Checks im Hook sind strukturell non-blocking (P3)

**Ort:** `scripts/pre-commit-hook:910-930` — `check_version_consistency()`,
`check_tag_exists()`, `check_yaml_files()`, `check_toml_files()`, `check_file_sizes()`,
`check_changelog()` stehen unter `print_header("⚠️  Warnings (non-blocking)")`, alle
Rückgabewerte werden verworfen. `check_changelog` gibt bei „Code geändert, CHANGELOG
nicht“ sogar `return False` (`:565`) — das Signal existiert, wird aber nicht benutzt.

**Wirkung:** Genau die Checks, die Drift finden sollen (Version, Tag-Pflicht,
CHANGELOG-Disziplin), können nicht blockieren. Der Unterschied zu den echten
Blocking-Checks (`check_git_diff`, `check_secrets`, `check_schema_budget`,
`check_token_gate`) ist im Code nur eine Zeile Kontext.

**Severity:** P3

---

### R8-C13 Drei verschiedene Testzahlen im eigenen Repo (P3)

| Stelle | Zahl |
|---|---|
| `README.md:6` (Prosa, handgeschrieben) | „70 Tools, **3125** Tests“ |
| `README.md:92` (Badge, generiert) / `:96` | **3907** tests |
| `CHANGELOG.md:8` (Prosa) | „trotz **3562** Tests“ |
| tatsächlich (`pytest tests/ --collect-only -q`) | `3802/3907 tests collected (105 deselected)` |

**Wirkung:** Ein Agent, der die Testzahl als Qualitätsindikator zitiert, nennt je nach
Zeile 3125, 3562 oder 3907. Der README-Generator überschreibt nur den `README_AUTO`-Block
hinter `:88`, nicht die Prosa in `:6` — die Drift kann also nicht automatisch heilen.

**Severity:** P3

---

### R8-C14 `health_check.py` kann bei Warnungen nie fehlschlagen; `if _ok: pass` ist toter Code (P3)

**Ort:** `scripts/health_check.py:369-386`:

```python
    if n_critical == 0 and n_warning == 0:
        return 0
    …
    if _ok:
        pass            # :382-383
    return 1 if n_critical > 0 else 0    # :386
```

**Beleg:** Warnungen (u. a. „30 recent errors“ aus `scan_logs`, fehlgeschlagene
`code_references`-Subprozesse) führen zu `return 0`. Zusätzlich wird der Report-Body
(`:378-380`) gebaut, aber nie ausgegeben — die `for`-Schleife enthält nur eine
Zuweisung an eine unbenutzte Variable. Das Skript ist laut README Teil der
Doku-„10 Assertions“, läuft aber in keiner CI-Datei (`.woodpecker.yml` nennt es nicht).

**Wirkung:** Ein Agent, der `health_check` als Gate einsetzt, bekommt bei kaputtem LSP
Exit 0 und keinen Text — er kann Degradierung nicht erkennen.

**Severity:** P3

---

### R8-C15 Union-Schema akzeptiert op-fremde Felder still — belegt an `capsule`/`symbol` (P3)

**Ort:** `namespaces.py:355` (`clean = {k: v for k, v in payload.items() if v is not None}`)
reicht **alle** Felder der Gruppen-Union an jeden Handler; `tools/capsule.py:242-248` liest
nur `path/line/language/include_tests`.

**Beleg:**

```
code_search op=capsule path=search_extractor.py symbol="__nope__" line=1
-> {"symbol":"logger","line":1,...}     # symbol ignoriert, line gewinnt
```

Gleiche Klasse: `max_findings` (nur `search_by_error`), `min_lines`/`similarity_threshold`
(nur `duplicates`), `severity`/`pattern_ids` (nur `security_scan`), `max_commits` (nur
`timeline`) — alle im `code_review`/`code_search`-Schema sichtbar und für die jeweils
anderen Ops wirkungslos. Für den Agenten ist das nicht unterscheidbar von „Parameter
akzeptiert, Ergebnis gefiltert“.

**Wirkung:** Ein Aufruf, der plausibel aussieht (`symbol=` statt `line=`), liefert ein
fremdes Symbol zurück statt eines Fehlers. Kein Token-Schaden, aber eine falsche Antwort
ohne Warnung.

**Severity:** P3

---

### R8-C16 Einzeldatei-`truncated` ist ein Fehlalarm bei exakt erreichter Grenze (P3)

**Ort:** `tools/search_extractor.py:215`:

```python
truncated = len(results) >= max_results
```

**Beleg:** `max_results=0` → `match_count 1, truncated true` (empfangen); für
`len(results) == max_results` folgt aus `>=` derselbe Fehlalarm zwangsläufig — bereits
ein einzelner Treffer bei `max_results=1` setzt `truncated: true`, obwohl nichts
abgeschnitten wurde.

**Wirkung:** Der Agent hält vollständige Ergebnisse für unvollständig und sucht
unnötig weiter (Mehrkosten) — und der Modus `max_results=0` (R8-C4) produziert
gleichzeitig „1 Treffer, abgeschnitten“.

**Severity:** P3

---

### R8-C17 `code_export` und `refactor` haben überhaupt keinen Budget-Parameter (P3)

**Ort:** `tools/export.py:28-32` (nur `path, fmt, kind`), `tools/refactor_extractor.py:141-149`
(nur `path, pattern, rewrite, language, dry_run, context_lines, file_glob`).

**Beleg:** Default-Aufrufe auf dem Repo: `export` 3.224.172 Zeichen, `refactor` (dry_run,
`$A.$B()`) 886.927 Zeichen. Beides ist laut Schema nicht kürzbar; `limit`/`max_matches`
existieren nicht.

**Wirkung:** Der Aufrufer kann die Antwortgröße nicht steuern — anders als bei `search`,
wo es (kaputt, s. R8-C4) wenigstens einen Regler gibt. Für Verzeichnis-Exporte auf
großen Repos ist der Op praktisch unbenutzbar.

**Severity:** P3

## Verworfen

- **Ops-Enum vs. Dispatch-Tabelle:** sauber. `GROUPS`-Union == Catalog == Schema-Enum
  für alle 7 Gruppen, keine doppelten Ops, keine fehlenden, keine überzähligen
  (Probe: `declared GROUPS ops not in catalog: []`, `catalog ops not in any group: []`;
  `op_meta.validate_against(cat)` → `OK`; Test `tests/test_namespaces.py:85` deckt es ab).
- **`git_log_symbol` verlangt `line`:** korrekt, nicht Schema-Drift — die Op nutzt
  `git log -L` (`tools/git.py:344-352`), `required: ["path","line"]` passt.
- **`duplicates` mit leerer Fehlermeldung** (erster Batch-Lauf): nicht reproduzierbar,
  mit korrekten Argumenten liefert die Op 27 Gruppen. Verworfen.
- **`expected_keys` in Tests:** existiert in diesem Repo nicht (kein Treffer) — die
  Befürchtung aus dem Auftrag trifft hier nicht zu.
- **`code_lsp op=references max_results=0`:** korrekt implementiert
  (`tools_core.py:396`, `if max_results > 0`) — 0 = unbegrenzt wie dokumentiert.
- **ANSI/Log-Zeilen auf stdout:** kein `print(`/`sys.stdout` in `tools/` und `lsp/`;
  Logging geht über einen gemeinsamen `stderr`-Handler (`_logging.py:33-40`). Der
  JSON-Kanal wird nicht durch Logs verunreinigt — nur durch R8-C1/R8-C2.

## Geprüft-ohne-Befund

- **Schema-Konsistenztest existiert und greift:** `tests/test_namespaces.py:85-104`
  (Union == Catalog), `tests/test_op_meta.py:65-82` (`validate_against` gegen kaputte
  Kataloge). Beide können rot werden — sie prüfen aber nur Registry↔Schema, nie
  Schema↔Handler (R8-C6 bleibt dadurch unsichtbar).
- **Token-/Schema-Budget-Gates sind echt und scharf:** `scripts/assert_audit.py`
  → `7 Tools, eager 4,890 Tok` bei Budget `4,900` (Exit 0), `scripts/tool_schema_audit.py`
  → `code_edit 3,956` / `code_search 3,347` Zeichen (Budgets 4.200/3.600). Sie können
  fehlschlagen (10 Tok Luft) und sind im Hook blockierend (`pre-commit-hook:795-852`).
  Einschränkung notiert: beide `except Exception: return True` (fail-open bei
  Skript-/Interpreter-Fehler).
- **Ausgabe-Modus-Grundmechanik:** `format=json` ist Default im Dispatcher
  (`namespaces.py:313-319` → `normalize_mode(None) == "json"`), `_raw` bleibt Alias,
  ContextVar wird im `finally` zurückgesetzt (`_fmt.py:61-71`) — kein Leck zwischen
  Aufrufen (durch `tests/test_output_mode.py:145-160` abgedeckt).
- **`format=panel` auf einem Nicht-`format`-Op:** wirkungslos, aber harmlos — der
  Handler liefert weiter JSON (`complexity format='panel'` → parsebar). Kein Bruch,
  nur eine stille Ignoranz (in R8-C1 für die `tree`/`mermaid`-Werte dokumentiert).
- **Version-Konsistenz Ist-Zustand:** `VERSION`, `plugin.yaml`, `pyproject.toml`,
  `CHANGELOG.md` stehen alle auf `0.6.53` — kein aktueller Drift, nur die Lücke in
  der Prüfung (R8-C11).
- **README-Generator als Gate:** `.woodpecker.yml` nutzt `generate_readme.py --check`
  (Exit ≠ 0 bei stale) — kann rot werden. Nur die Prosa-Zahlen außerhalb des
  `README_AUTO`-Blocks entziehen sich ihm (R8-C13).
- **Profil-Tabellen im README:** `all 70 / core 22 / search 15 / edit 10 / lsp 25` —
  alle fünf Zahlen stimmen mit `_profiles._TOOL_PROFILES` und dem Catalog überein
  (kein unbekannter Toolname in irgendeinem Profil).
