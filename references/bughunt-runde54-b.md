# Bughunt Runde 54 Lane B (Regression) — code_intel 0.6.163 (HEAD 8466c8e)

Hunt-only: kein Produktcode geaendert, kein Commit. Frischprozess-Harness wie vorgegeben
(`env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) ~/.hermes/hermes-agent/venv/bin/python3 <skript>`).
Erste Zeile jeder Probe: `code_intel.__file__ = /home/jo/dev/plugins/code_intel/__init__.py`.

Geprueft wurden die Rueckfall-/Fehlerpfade der Fixwellen 0.6.136 (R53), 0.6.154–0.6.160
(bughunt-Dispatcher, Settings/Dashboard, Guard), 0.6.163 (Import-Graph) und 0.6.162
(`search_index.py`, `_call_graph.py`, `repo_map.py`). Grundlage: `git log`/Diffs
`2eeb98d, a236070, 3d8a2df, 5a0055d, 227e561, 892ddb8, f9040c9, c2c8def`, nicht nur CHANGELOG.

Proben (Skripte bleiben unter `/home/jo/.hermes/cache/scratch/r54/b/`):
`probe1.py`, `probe1b.py`, `probe2.py`, `probe3.py`, `probe4.py`, `probe5.py`, `probe6.py`,
`probe7.py`, `probe8.py`.
Testsuite-Teilprobe: `pytest tests/test_r53_p1.py tests/test_r53_a.py tests/test_r53_c.py
tests/test_guard_scope.py tests/test_bughunt/test_r54_welle1.py tests/test_call_graph_impact.py
tests/test_import_graph.py` → 83 + 79 passed, 0 failed.

## Befunde

| ID | Severity | Titel | Ort |
|---|---|---|---|
| R54-B-01 | P1 | R53-01-Rueckfall: mehrzeiliger Dekorator mit Triple-String/Backslash verliert Dekorator an neuen Code | `tools/ast_edit_tools/base.py:282,340,358` |
| R54-B-02 | P1 | Call-Graph cacht bei fehlendem Sprachparser still 0 defs/0 calls und bleibt vergiftet | `_call_graph.py:272,355` |
| R54-B-03 | P2 | R53-05-Rueckfall: search_by_error ueberspringt `.mjs/.cjs/.mts/.cts/.pyi` im Verzeichnis-Scan still | `tools/search_by_error.py:227` |
| R54-B-04 | P2 | Import-Graph cacht unlesbare Datei als 0 Kanten dauerhaft (Parser-Fix greift hier nicht) | `_import_graph.py:219,595` |
| R54-B-05 | P3 | cleanup_old_sessions fuehrt geschuetzte Sessions doppelt in `protected` / `kept_count` | `bughunt/core/persistence.py:1101` |
| R54-B-06 | P3 | Guard-Zeilenbereich laesst Byte-/Ganzdatei-Dumps durch (`head -c`, `tail -c`, `tail -f`, `sed -n '1,99999p'`) | `hooks.py:1387` |
| R54-B-07 | P3 | Guard-Grep mit gequotetem Pfad (`grep -n foo "src/app.py"`) wird nicht geblockt | `hooks.py:1462` |
| R54-B-08 | P3 | 7 Editor-Ops stehen im System-Prompt/Ops-Uebersicht, sind aber im Namespace weder direkt noch via advanced erreichbar | `__init__.py:582`, `namespaces.py:223` |
| R54-B-09 | P3 | todo_finder `include_extensions=[]` faellt still auf Defaults zurueck (anders als `include_patterns=[]`) | `tools/git.py:171` |
| R54-B-10 | P3 | search_index `_graph_edges` liest falschen DB-Pfad — Graph-RRF-Bonus ist immer leer | `tools/search_index.py:365` |
| R54-B-11 | P3 | search_index behaelt bei unlesbarer geaenderter Datei still alte Chunks (status ok) | `tools/search_index.py:282` |
| R54-B-12 | P3 | search_index: leere Trefferliste bei `truncated`-Index meldet status ok ohne Hint (mit Treffern: partial) | `tools/search_index.py:468` |
| R54-B-13 | P3 | `backup_dir`-Validierung nur im Dashboard-Schreibpfad; Env/Config relative Pfade schreiben still ins cwd | `_settings.py:167`, `_offsets.py:316` |
| R54-B-14 | P3 | R53-03-Randfall: Regex-Literal mit Backtick / Go-Raw-String mit `${` maskieren Folgezeilen falsch -> Einrueckung kaputt | `tools/ast_edit_tools/base.py:566,738` |

Zaehlung: 2 P1, 2 P2, 10 P3.

---

## R54-B-01 — P1 — Dekorator-Spanne mehrzeilig mit Triple-String oder Backslash

**Ort:** `tools/ast_edit_tools/base.py:282` (`_code_only_text`), `:340` (`_bracket_counts`), `:358` (`_expand_symbol_span`).

**Root Cause:** R53-01 entfernt Kommentar-/Literalinhalt nur *zeilenweise* (`_code_only_text`).
Der Rueckwaertslauf in `_expand_symbol_span` kennt weder einen String-Zustand ueber
Zeilen (`"""`-Literal ueber 3 Zeilen) noch eine Backslash-Fortsetzung (`@dec \`). Fuer die
Deklarator-Zeile `""")` liefert `_code_only_text` `""` (Literal offen -> Rest verworfen),
`_bracket_counts` also `(0, 0)`; der Rueckwaertslauf bricht deshalb sofort ab, bevor er
`@dec(` erreicht. `good_pos` bleibt die `def`-Zeile: der Einschub landet zwischen Dekorator
und alter Funktion, der Dekorator wandert still an den neuen Code.

**Repro:** `~/.hermes/cache/scratch/r54/b/probe1.py` (`triple.py`, `triple_paren.py`, `backslash.py`),
Detailtrace `probe1b.py`.

**Beobachtet** (`insert_before`, `dry_run=False`, Rueckgabe `status: ok`):

```python
# Eingabe
x = 1
@dec("""
hello
""")
def old():
    return 1
# Ergebnis: @dec haengt an def new, old hat keinen Dekorator mehr
x = 1
@dec("""
hello
""")
def new():
    return 9

def old():
    return 1
```

Identisch bei `@dec("""\n)\n""")` und bei `@dec \\\n    ("x")`.

**Erwartet:** Dekorator bleibt bei `old`, `new` wird davor eingefuegt (wie bei
`@dec(")")` / einzeiligem `@dec(\n "x",\n)`).

**Fix-Skizze:** Beim Rueckwaertslauf einen kleinen Lexer-Zustand fuehren (offenes
Triple-String-Literal, Backslash-Fortsetzung am Zeilenende, `#` nur ausserhalb von
Literalen) oder die AST-Spanne direkt aus dem `decorated_definition`-Knoten ableiten
(tree-sitter liefert `start_byte` inklusive aller Dekoratoren zuverlaessig).

---

## R54-B-02 — P1 — Call-Graph vergiftet Cache bei fehlendem Sprachparser

**Ort:** `_call_graph.py:272` (`setup = _setup_query(lang)`; `None` -> keine Calls),
`:243-247` (`extract_symbols` -> `[]` ohne Fehler bei `setup is None` in `tools/symbols.py:90`),
`:355-381` (SHA-Digest wird trotzdem in `files` geschrieben), `tools/base.py:332-352,462-485`
(`_init_languages` bricht bei EINEM fehlenden Grammatik-Paket komplett ab -> `_get_parser` = `None`).

**Root Cause:** Der 0.6.163-Fix fuer den Import-Graph (`ImportParseUnavailable`) wurde fuer
den gleichzeitig neu eingefuehrten `_call_graph.py` nicht nachgezogen. Faellt
`_setup_query` auf `None` zurueck (fehlendes Sprachpack, Query-Compile-Fehler, `_init_languages`
bricht bei einem fehlenden Paket fuer ALLE Sprachen ab), liefern `extract_symbols` und
`extract_file_call_graph` still `[]`; `ensure_call_graph` schreibt den SHA-256 der Datei
und `files=1, defs=0, calls=0, truncated=False` in die DB. Sobald der Parser wieder da ist,
ist `existing[rel] == digest` -> die Datei wird nie neu geparst (`changed=0`), die Nullen
bleiben dauerhaft (nur `force=True` heilt).

**Repro:** `~/.hermes/cache/scratch/r54/b/probe4.py` Abschnitt 7 (`_get_parser` -> `None`
als Simulierung des fehlenden Sprachpacks, danach wiederhergestellt).

**Beobachtet:**

```
missing parser run: {'files': 1, 'defs': 0, 'calls': 0, 'changed': 1, 'truncated': False}
after restore run:  {'files': 1, 'defs': 0, 'calls': 0, 'changed': 0, 'truncated': False}
callers_of: direct=[], index={files:1, defs:0, calls:0, truncated:false}
force rescan: defs 2, calls 1 -> callers_of direct=[caller:5]
```

**Erwartet:** `ensure_call_graph` meldet Parser-Ausfall (Exception/`status: error`), schreibt
in diesem Lauf keine `files`-Zeile/Digests; nach Wiederherstellung liefert der naechste
Aufruf `defs=2, calls=1`.

**Fix-Skizze:** `extract_file_call_graph` muss zwischen "Sprache unbekannt" und
"Parser/Language/Query fehlt" unterscheiden und im zweiten Fall eine
`CallGraphParseUnavailable` werfen; `ensure_call_graph` darf erst nach erfolgreichem
Parse+Insert committen/den Digests schreiben. Zusaetzlich Schema-Marker wie im Import-Graph
(`_GRAPH_PARSER_VERSION`) erhoehen/heilen. `tools/repo_map.py:64-92` erbt dasselbe
stille Verhalten (Map ohne Symbole, `call_graph_truncated: false`).

---

## R54-B-03 — P2 — search_by_error ueberspringt .mjs/.cjs/.mts/.cts

**Ort:** `tools/search_by_error.py:227` (`_exts = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".rt"}`).

**Root Cause:** R53-05 hat die JS/JSX-Queries ergaenzt, aber die Verzeichnis-Extension-Liste
nicht an `detect_language`/`_ERROR_LANG_ALIASES` gekoppelt. `.mjs/.cjs/.mts/.cts/.pyi` kennt
`detect_language` (Einzeldatei funktioniert!), der Verzeichnis-Scan filtert sie aber vorher
weg — ohne `files_skipped`/`warning`/`partial`.

**Repro:** `probe1.py` Abschnitt 3 (`sbe/` mit `a.js`, `b.mjs`, `c.ts`),
`probe6.py` (`single mjs` vs `dir mjs`).

**Beobachtet:** Mischverzeichnis: `files_scanned=2` (a.js, c.ts), b.mjs still fehlt,
`status ok`. Einzeldatei `b.mjs`: `files_scanned=1, total=1`. Verzeichnis nur mit `.mjs`:
`status error "No source files found"` (falsche Diagnose).

**Erwartet:** `.mjs/.cjs/.mts/.cts` werden gescannt wie `.js/.ts` (bzw. mindestens als
`skipped`/`partial` ausgewiesen).

**Fix-Skizze:** `_exts` aus der Sprachzuordnung erzeugen (`_EXT_TO_LANG`/`_ERROR_LANG_ALIASES`
plus `.pyi`), analog zu `type_hierarchy.py:481`.

---

## R54-B-04 — P2 — Import-Graph cacht unlesbare Datei als 0 Kanten

**Ort:** `_import_graph.py:219-228` (`file_problem`/`OSError` -> `return []`),
`:595-600` (`persist` schreibt Marker + mtime), `:602-641` (`_check_stale` vergleicht nur mtime).

**Root Cause:** Der 0.6.163-Fix wirft `ImportParseUnavailable` fuer fehlende Parser/Queries,
laesst aber I/O-Fehler als leere Importliste durchgehen. `parse_all` cacht das als gueltige
0-Kanten-Datei mit Marker `_GRAPH_PARSER_VERSION`. `chmod` aendert die mtime nicht;
`_check_stale` sieht die Datei daher nie als geaendert, der Graph bleibt dauerhaft leer.

**Repro:** `probe4.py` Abschnitt 8 (`a.py` mit `import os\nimport json`, waehrend des
Indexlaufs `chmod 0`, danach `chmod 644`, zweiter `for_project(force_rescan=False)`).

**Beobachtet:**
`unreadable run graph: {'a.py': []}`; nach `chmod 644`:
`after chmod graph: {'a.py': []}` (status ok, Kanten fehlen still).

**Erwartet:** Entweder Fehler/Teilstatus melden und keine 0-Kanten-Zeile persistieren,
oder die Datei nach Lesbarkeit erneut pruefen.

**Fix-Skizze:** I/O-Fehler wie Parser-Fehler behandeln (`ImportParseUnavailable` oder
eigene `ImportFileUnavailable` + `file_errors`), Datei nicht in `code_graph` schreiben
und/oder `graph_meta`-Marker nur bei vollstaendigem Lauf setzen; alternativ mtime/ino
plus "unreadable" als Stale-Marker speichern.

---

## R54-B-05 — P3 — cleanup_old_sessions dupliziert `protected`

**Ort:** `bughunt/core/persistence.py:1101` (`protected.append(f.stem)`), Schleifen `:1109` (Alter)
und `:1114` (Anzahl).

**Root Cause:** Eine geschuetzte Session, die sowohl alt als auch ueberzaehlig ist, wird in
beiden Schleifen erneut geprueft und jedes Mal in `protected` gehaengt. `kept_count` in
`bughunt/tools/session.py:128-130` ist dann `len(protected)` > Zahl der Sessions.

**Repro:** `probe4.py` Abschnitt 6: 3 Sessions mit je 1 offenen Finding, 5 Tage alt,
`cleanup_old_sessions(max_sessions=1, max_age_days=1, report=rep)`.

**Beobachtet:** `protected=['s3','s2','s1','s2','s1']` -> `op=start` meldet `kept_count=5`
fuer 3 Sessions.

**Erwartet:** jede geschuetzte Session einmal (`['s3','s2','s1']`, `kept_count=3`).

**Fix-Skizze:** `protected` als `dict.fromkeys()`/Set mit Reihenfolge oder `already_seen`
set fuehren; in der zweiten Schleife `if f.stem in seen: continue`.

---

## R54-B-06 — P3 — `_range_read_only` laesst Byte-/Ganzdatei-Dumps durch

**Ort:** `hooks.py:1387-1407` (`_range_read_only`), Aufrufer `:1491, :1520, :1529`.

**Root Cause:** Die 0.6.157-Ausnahme prueft nur, ob das Segment die Woerter `head/tail/sed`
enthaelt; Flags werden nicht geprueft, und es gibt keine Obergrenze. `head -c 100000`,
`tail -c`, `tail -f` und `sed -n '1,99999p'` sind keine Zeilenbereiche im Sinne von
`read_file(offset, limit)`, werden aber durchgelassen. Vor 0.6.157 blockte der Guard
`head`/`tail`/`sed` vollstaendig.

**Repro:** `probe4.py` Abschnitt 5 / `probe5.py` Guard-Block.

**Beobachtet (allow):** `head -c 100000 src/app.py`, `tail -c 5000 src/app.py`,
`tail -n +1 src/app.py`, `sed -n '1,99999p' src/app.py`, `sed -n '1,5p' "a b/app.py"`.
(Erwartete Allows halten: `head -50`, `head -n 50`, `tail -20`, `sed -n '1,80p'`;
`cat src/app.py | head -40`, `awk`, `sed 1,80p` bleiben block.)

**Erwartet:** Byte-Flags (`-c`, `--bytes`, `-f`/`-F`, `head -n -0`) und unbeschraenkt grosse
Bereiche blocken oder als Ganzdatei-Dump behandeln.

**Fix-Skizze:** In `_range_read_only` Flags parsen: `-c`/`--bytes`/`-f` ablehnen; `head`/`tail`
nur mit numerischem Zeilenbereich (`-N`, `-n N`, `-n +N`) und `N <= Schwelle`; `sed`-Bereich
auf eine Obergrenze (z. B. 2000 Zeilen) begrenzen.

---

## R54-B-07 — P3 — Guard-Grep mit gequotetem Pfad bleibt frei

**Ort:** `hooks.py:1462` (`_SRC_EXT.search(unit_stripped)`), `:1445` (`unit_stripped = _strip_quoted(unit)`),
`_grep_unit_replaceable:1356-1381`.

**Root Cause:** `_strip_quoted` entfernt auch den gequoteten Pfad. `_grep_unit_replaceable`
erkennt `grep -n foo "src/app.py"` korrekt als ersetzbar (`True`), aber die
Source-Endungspruefung sieht nur `unit_stripped` ohne `.py`; der rekursive Fall (`-r`) greift
nicht. Damit faellt der Standardfall "plain-Bezeichner-Grep auf eine Datei" durch, sobald
der Pfad in Quotes steht. (Vorbestehend aus R9A-06, aber durch die 0.6.157-Gating-Logik
nicht geschlossen; Test `test_grep_mit_gequotetem_pfad` nutzt `-rn` und deckt den Fall nicht ab.)

**Repro:** `probe4.py` Abschnitt 5 / `probe5.py`.

**Beobachtet:** `allow` fuer `grep -n foo "src/app.py"`, `grep -n foo 'src/app.py'`,
`grep -n foo "src/app.py" | head -5`; `block` dagegen fuer `grep -n foo src/app.py` und
`grep -rn foo .`.

**Erwartet:** block (Pfad-Quoting aendert die Semantik nicht).

**Fix-Skizze:** Fuer die Pfad-/Endungspruefung die gequoteten Inhalte aus `_quote_mask`
rekonstruieren bzw. in `unit` nach gueltigen Pfad-Tokens ohne Shell-Metazeichen suchen;
`cat 'src/app.py'` zeigt, dass die Lese-Schiene das bereits richtig macht.

---

## R54-B-08 — P3 — Editor-Ops im Prompt/Ops-Uebersicht, aber nicht erreichbar

**Ort:** `__init__.py:582` (`_ops_uebersicht` filtert `GROUPS[group]["ops"]` nicht),
`namespaces.py:199-204` (`_EDITOR_ONLY_OPS`), `:223` (`_advanced_ops` schliesst sie aus),
`:1593` (`build_tool_specs` filtert sie aus dem Schema-Enum).

**Root Cause:** 0.6.162 entfernt die 7 Editor-Ops (`document_links`, `inlay_hints`,
`inline_values`, `selection_range`, `folding_range`, `code_lens`, `linked_editing`) aus
Schema und `advanced`-Liste, aber weder aus `GROUPS` noch aus `_ops_uebersicht()`. Der
System-Prompt jeder Session listet sie unter `code_lsp: ...`; `code_lsp op=help` sagt
`13 ops` und lehnt `query=document_links` ab.

**Repro:** `probe2.py`, `probe3.py`, `probe6.py`.
- Legacy-Pfad geprueft: `legacy` registriert alle 7 (`code_document_links` = True ...);
  Aufruf `code_document_links` liefert `status ok, links=[...]` (`probe4.py` Abschnitt 1)
  — die CHANGELOG-Aussage "nur noch ueber Legacy-Einzelmodus erreichbar" haelt also technisch.
- Namespace: `op=document_links` -> `unknown op`; `op=advanced subop=document_links` ->
  `'document_links' is not an advanced op in this group`; `op=help query=document_links` ->
  `op 'document_links' is not in this group (13 ops)`. `_ops_uebersicht()` listet
  `...|document_links|...|inlay_hints|...` weiter alle 7.

**Erwartet:** Entweder ueber `op=advanced subop=<op>` erreichbar machen ODER sie aus
`GROUPS`/`_ops_uebersicht`/Steering entfernen und in der Hilfe den Legacy-Schalter nennen.

**Fix-Skizze:** `_ops_uebersicht` (und `GROUPS`-Konsumenten) gegen `_EDITOR_ONLY_OPS`
filtern; alternativ Editor-Ops in `_advanced_ops` aufnehmen (dann Schema-Hinweis in
`op=advanced`-Beschreibung).

---

## R54-B-09 — P3 — todo_finder `include_extensions=[]` faellt still auf Defaults

**Ort:** `tools/git.py:171` (`exts = include_extensions or _EXTENSIONS`), Validierung `:141-158`
(deckt nur `include_patterns` ab).

**Root Cause:** Fuer `include_patterns=[]` gibt es seit R53-08 einen harten Fehler; die
Schwester `include_extensions=[]` ist unvalidiert und wird wegen `or` still durch die
Default-Liste ersetzt. `include_extensions=[""]` erzeugt dagegen Pathspec `*` und matcht
alle Dateien (auch `.xyz`).

**Repro:** `probe5.py` (Repo mit `a.py` = TODO, `b.xyz` = TODO, beide `git add`).

**Beobachtet:** `include_extensions=[]` -> `status ok, total=1` (wie Default),
`include_extensions=[""]` -> `status ok, total=2` (alle Endungen).

**Erwartet:** `[]` = Fehler wie bei `include_patterns=[]` (oder klar dokumentierte
Default-Semantik); `[""]` = Fehler oder leere Menge, nicht "alle Dateien".

**Fix-Skizze:** In der Eingangsvalidierung `include_extensions` wie `include_patterns`
behandeln: leere Liste/leere Strings ablehnen, Extensions normalisieren (`.`-Praefix).

---

## R54-B-10 — P3 — search_index `_graph_edges` liest falschen DB-Pfad

**Ort:** `tools/search_index.py:365` (`root / ".code_intel" / "graph.db"`), tatsaechlicher
Pfad `tools/knowledge_graph.py:102-112` (`plugin_data_dir("code_graph")/graph_<hash12>.db`).

**Root Cause:** Der Import-Graph wird seit 0.6.162/0.6.163 unter
`$HERMES_HOME/plugin-data/agentiker-code-intel/code_graph/graph_<hash>.db` gespeichert
(`code_index_tool`/`repo_map` nutzen `_default_cache_path`). `search_index._graph_edges`
sucht weiter im alten Projektpfad `.code_intel/graph.db`; der Graph-RRF-Bonus ist damit in
jeder realen Installation leer, obwohl Antworten `mode: "bm25+graph"` und die Rangfolge
`pagerank(... imports x1 ...)` bewerben.

**Repro:** `probe7.py` (Projekt mit `a.py import b` / `b.py`): `code_index_tool` ->
`files 2, edges 1`, `_default_cache_path` existiert; `search_index._graph_edges(proj)` = `{}`,
`proj/.code_intel/graph.db` existiert nicht.

**Erwartet:** `_graph_edges` findet `graph.db` ueber `_default_cache_path` (oder
`ImportGraph.for_project` mit Cache-Pfad) und liefert Kanten.

**Fix-Skizze:** In `_graph_edges` `from .knowledge_graph import _default_cache_path` nutzen
(`ImportGraph.load(_default_cache_path(str(root)), str(root))`) oder zentralen Pfadhelfer
teilen; zusaetzlich `parser_version`-Marker pruefen (alte 0-Kanten-DBs nicht als Bonus lesen).

---

## R54-B-11 — P3 — search_index haelt unlesbare geaenderte Datei still auf Altstand

**Ort:** `tools/search_index.py:280-283` (`except OSError: continue`), `:293-318` (alte
`chunks`/`files`-Zeile bleibt stehen).

**Root Cause:** `seen.add(rel)` passiert vor dem Lesen; bei einem Lesefehler wird nur
`continue` gemacht. Die alte `files`-Zeile (mtime/size alt) und die alten `chunks` bleiben
in FTS5, der Lauf endet `status ok, truncated false, updated 0`. Jeder weitere Aufruf
versucht erneut zu lesen und scheitert wieder still; Suchtreffer liefern alten Inhalt.

**Repro:** `probe5.py` (`siproj2`: `oldword` indexiert, Datei auf `newword` geaendert +
`chmod 0`, dann Query `newword` und `oldword`).

**Beobachtet:** Query `newword` -> `hits=0, status ok, hint None`; Query `oldword` ->
`hits=1, status ok` (alter Inhalt).

**Erwartet:** `status: partial` + Hint/`file_errors` fuer die unlesbare Datei, oder alte
Zeile entfernen; kein stiller Altstand.

**Fix-Skizze:** Lesefehler sammeln (`file_errors`), in Rueckgabe/`status partial` fuehren;
`seen.add` erst nach erfolgreichem Lesen oder alte Chunks bei Fehler loeschen.

---

## R54-B-12 — P3 — search_index: leere Treffer bei truncated-Index ohne partial

**Ort:** `tools/search_index.py:467-475` (Early-Return mit fest `"status": "ok"`) vs
`:532-535` (mit Treffern `status: "partial"` + Hint).

**Root Cause:** Der Frueh-Ausstieg vor dem RRF-Teil kopiert `index_info`, setzt aber weder
`status: partial` noch `hint`. Bei demselben unvollstaendigen Index haengt der Status
davon ab, ob die Query Treffer hat.

**Repro:** `probe5.py` (`_MAX_FILES=1`, Projekt mit 2 Dateien; Query `zzzznotfound` vs `zeta`).

**Beobachtet:**
`truncated empty: status ok, hint None, index.truncated True`
`truncated hit:   status partial, hint "search index incomplete..."`.

**Erwartet:** gleiche Status-/Hint-Semantik bei leeren Treffern.

**Fix-Skizze:** Den Early-Return durch denselben Abschluss wie `:532-535` fuehren
(`out` bauen, `if index_info.get("truncated"): status partial + hint`), dann return.

---

## R54-B-13 — P3 — backup_dir-Validierung greift nur beim Dashboard-Schreiben

**Ort:** `_settings.py:153-173` (`_coerce_str` expandiert `~`, prueft aber nicht absolut),
`_offsets.py:311-320` (`backup_file` nutzt `get_setting("backup_dir")` roh).

**Root Cause:** 0.6.159 fuehrt `_validate_backup_dir` (mit Absolutheits-/Steuerzeichenpruefung)
nur in `validate()` ein (Dashboard-PUT). Der Lesepfad `get_setting`/`_coerce` fuer
`config.yaml` und `CODE_INTEL_BACKUP_DIR` bleibt toleranter: `backup_dir: backups` bzw.
`CODE_INTEL_BACKUP_DIR=rel-backups-testdir` wird akzeptiert; `backup_file` legt Backups dann
relativ zum Prozess-cwd an (Erfolg ist still, nur Fehler werden geloggt).

**Repro:** `probe4.py` Abschnitt 4 + `probe7.py` letzter Block.

**Beobachtet:** `get_setting("backup_dir") -> 'backups'` (Quelle config) bzw.
`'rel-backups-testdir'` (Quelle env); `backup_file` schreibt
`rel-backups-testdir/20261224-...-a.py` ins cwd. `validate("backup_dir", "rel/path")`
wirft dagegen korrekt `ValueError`.

**Erwartet:** Lesepfad verwirft relative `backup_dir`-Werte (Fallback Default-Pfad) oder
loggt mindestens deutlich; konsistent mit `validate`.

**Fix-Skizze:** Absolutheitspruefung in `_coerce_str`/`get_setting` fuer `backup_dir`
wiederverwenden (bei `_UNSET` -> Default) und/oder in `backup_file` vor dem Schreiben
`Path(root).is_absolute()` verlangen.

---

## R54-B-14 — P3 — Lexical-Maske: Regex-Backtick und Go-Raw-String `${`

**Ort:** `tools/ast_edit_tools/base.py:566-670` (`_lexical_string_line_mask`), `:738`
(`_indent_block`), `_literal_spec_for:524`.

**Root Cause:** R53-03 reparierte die `${}`-Nestung in JS/TS-Templates, der Scanner kennt
aber keine Regex-Literale und kein Sprachprofil ohne Template-Interpolation. In JS/TS
startet `` const re = /`/; `` ein mehrzeiliges Template-Literal -> alle Folgezeilen des
eingefuegten Snippets werden als String maskiert und von `_indent_block` nicht eingerueckt.
In Go ist der Backtick-Raw-String kein Template; ein `${` ohne schliessendes `}` im
Raw-String schaltet den Scanner in den Template-Expression-Zustand, danach wird der Rest
(mask `[F,F,T,T,T,T,T,T]`) maskiert.

**Repro:** `probe8.py`.

**Beobachtet (`_indent_block(..., indent=4, language="javascript")`):**

```
    function f() {
      const re = /`/;
  const y = 2;
  return y;
}
```

(erwartet: alle Zeilen 4 Spalten Basis + relative Einrueckung; `js_regex_quote/-brace/js_plain`
sind korrekt). Go mit `` `${name `` ohne `}`: alle Zeilen nach `${` maskiert.

**Erwartet:** Regex-Literale in JS/TS werden als Literal uebersprungen (oder zumindest
nicht als Template geoeffnet); `${`-Interpolation nur in Sprachen mit Template-Strings
(JS/TS, nicht Go).

**Fix-Skizze:** `_LANG_LEX` um ein Template-Flag (`interpolates=${}`) je Sprache erweitern
(Go: False) und einen minimalen Regex-Literal-Zustand nach Operatoren/`(`/`,`/`=`/`return`
in JS/TS ergaenzen; alternativ `_string_line_mask` fuer JS/TS ueber tree-sitter-Stringknoten
bestimmen.

---

## Fix-Bilanz (deklarierter Ort vs. gemessenes Verhalten)

| Fix | deklarierter Ort | haelt / haelt nicht |
|---|---|---|
| R53-01 Dekorator-Spanne (Strings/Kommentare) | `tools/ast_edit_tools/base.py:282,340` | **haelt nicht vollstaendig** — einzeilige Strings/Kommentare + mehrzeilige Klammern halten (Tests gruen), mehrzeilige Triple-Strings und Backslash-Fortsetzung verlieren Dekorator (`R54-B-01`) |
| R53-03 JS/TS-Template `${}` mit Backtick | `tools/ast_edit_tools/base.py:566` | **haelt** fuer `${}`/verschachtelte Backticks (Tests `test_r53_p1` gruen); **Randluecke** Regex-Backtick/Go `${` (`R54-B-14`) |
| R53-04 f-String-Scanner `:` in `()`/`[]` | `lsp/tools_handler.py:828` | **haelt** — 44 Fallmatrix (Slice/Walrus/Lambda/dict/nested f-string/Format-Spec/`!r`/PEP701 same quotes+comment) ohne Abweichung (`probe5.py`, `probe6.py`) |
| R53-05 search_by_error JS/JSX | `tools/search_by_error.py:99` | **haelt** fuer `.js/.jsx/.ts/.tsx` (Query kompiliert; throw/catch/custom class gefunden, `probe1.py`); **haelt nicht** im Verzeichnis-Scan fuer `.mjs/.cjs/.mts/.cts` (`R54-B-03`) |
| R53-06 Legacy-Validierung Typ/Enum | `_legacy_facade.py:293` (`_arg_problem`) | **haelt** — `kind=banana`, `max_results=1.0`, `include_patterns=[123]`, `fmt=123` -> status error; alle 74 Legacy-Tools tragen Props + `_legacy_facade` (`probe4.py`, `probe6.py`) |
| R53-07 Search-Query fuehrend `[`/`{` | `tools/search_extractor.py:180` | **haelt** — `_looks_like_error_payload` False; `search` mit `[`, `{`, `[1`, `{x` -> text-fallback, status ok, Treffer (`probe1.py`) |
| R53-08 todo_finder include_patterns | `tools/git.py:141` | **haelt** — kaputte Regex/leeres Muster/leere Liste/non-str -> status error, Meldung nennt `include_patterns` (`probe4.py`); Nebenluecke `include_extensions=[]` (`R54-B-09`) |
| R53-12 fmt/format Grossschreibung | `_legacy_facade.py:293`, `tools/export.py` | **haelt** — `fmt="MARKDOWN"` liefert Markdown, `fmt=123` error (`probe4.py`) |
| R53-18 Legacy-Zaehlerabgleich nach Cap | `_legacy_facade.py:390-430` | **haelt** — `_reconcile_count` + `_ensure_status` im Legacy-Pfad (`test_r53_a.py` 79 Tests gruen) |
| R53-32 normalise_payload status bei error | `_legacy_facade.py:256-261` | **haelt** — `error`-Payload ohne status -> `status: error` (`test_r53_a.py` gruen) |
| bughunt als 8. Dispatcher (14 Ops) | `namespaces.py:184-193`, `__init__.py:471` | **haelt** — 8 Namespace-Tools registriert, `bughunt` Schema-Enum 16 (14+help+batch), Legacy 14 `bug_hunt_*`, `op=help`/`query=scan`/`batch help` liefern status ok (`probe3.py`, `test_r54_welle1` gruen) |
| bughunt scan relativer Pfad gegen session.project | `bughunt/tools/scan.py:668` | **haelt** — `_resolve_scan_path("tests", S) == proj/tests`, absolute/unbekannt/leer unveraendert; End-to-End-Test gruen |
| cleanup_old_sessions Schutz offener Findings | `bughunt/core/persistence.py:1046,1099` | **haelt** (keine Datei mit offenen Findings/unlesbar geloescht, `probe4.py` deleted=0) / **haelt nicht im Report** — doppelte IDs, `kept_count` falsch (`R54-B-05`) |
| bughunt_hooks session_context | `bughunt/bughunt_hooks.py` | **haelt** — `test_r54_welle1` gruen (eigene/fremde Session, session_id Pflicht) |
| `_settings.validate` bool-Strings/null-log_level/backup_dir | `_settings.py:255-280` | **haelt im Schreibpfad** — `"nein"`, `"flase"`, `2` -> ValueError; `log_level=None` -> ValueError; `"info"` -> `"INFO"`; `backup_dir` relativ -> ValueError (`probe4.py`); Lesepfad-Luecke `R54-B-13` |
| config_path-Cache-Key mtime/ctime/ino/size | `_settings.py:107-134` | **haelt** — Key `(mtime_ns, ctime_ns, ino, size)`; `reset_cache` beim Schreiben (`plugin_api._save_setting:154`) |
| `_offsets.backup_file` ValueError/TypeError | `_offsets.py:329-338` | **haelt** — faengt `OSError/ValueError/TypeError`, loggt Warning, Schreibvorgang laeuft ohne Backup weiter |
| dashboard plugin_api Teil-Write | `dashboard/plugin_api.py:173-201` | **haelt** — alles validiert vor erstem `_save_setting`; Fehlertext nennt `written`-Liste (Key bei 500); keine Teilschreibung bei Validierungsfehler |
| Guard _grep_unit_replaceable | `hooks.py:1356-1381` | **haelt** fuer plain grep `grep -n foo src/app.py`, `grep -rn foo .`, `grep --include=*.py -rn foo .`, `rg -n foo src/`, Regex-/Selektionsflags frei (Tests + `probe4.py`); **laesst durch** gequoteten Pfad `grep -n foo "src/app.py"` (`R54-B-07`) |
| Guard _range_read_only | `hooks.py:1387-1407` | **haelt** fuer `sed -n '1,120p'`, `head -50`, `tail -20`, for-Schleifen; blockt `cat`, `awk`, `nl`, `less`, `sed 1,80p`, `cat | head`; **laesst durch** `head -c`, `tail -c`, `tail -f`, `sed -n '1,99999p'` (`R54-B-06`) |
| ImportParseUnavailable + graph_meta-Marker | `_import_graph.py:143,140,578-600` | **haelt** — `test_import_graph.py` gruen (Parser-Ausfall wirft, Alt-DB ohne Marker wird neu geparst, Marker in `graph_meta`); **Luecke** I/O-Fehler -> [] (`R54-B-04`) |
| for_project Persistenz bei Fehler | `_import_graph.py:595-600` | **haelt** — `parse_all` wirft vor `persist`, alte DB bleibt unueberschrieben; erneuter Aufruf wirft erneut |
| tools/knowledge_graph fmt_err | `tools/knowledge_graph.py:151-158,246-252` | **haelt** — `except ImportParseUnavailable: fmt_err` in beiden Tools; frischer Cache mit Parser-frei bleibt legitim `ok` (`probe7.py`) |
| search_index inkrementell mtime_ns+size | `tools/search_index.py:272-318` | **haelt** fuer normale Aenderung/neue Dateien (Tests + `probe5.py` `sidx before` =1); **Fehlerpfad** unlesbar -> Altstand (`R54-B-11`), truncated-Leerfall (`R54-B-12`) |
| search_index geloeschte Dateien | `tools/search_index.py:319-332` | **haelt** bei vollstaendigem Scan (`test_hybrid_search` gruen); bei `complete=False` (Budget/MaxFiles) bleibt geloeschte Datei bis zum naechsten vollstaendigen Lauf indiziert (kein eigener Befund, Folge von `truncated`) |
| search_index partial/Scanbudget | `tools/search_index.py:269-279,341` | **haelt teilweise** — `truncated: true` + `status partial` nur mit Treffern; leere Treffer -> status ok (`R54-B-12`); Graph-Bonus immer leer (`R54-B-10`) |
| _call_graph.py inkrementell SHA-256 | `_call_graph.py:309-405` | **haelt nicht** — Parser-Ausfall cacht 0 defs/0 calls dauerhaft (`R54-B-02`); normale Aenderung/force halten (`test_call_graph_impact` gruen) |
| tools/repo_map.py Fehlerpfade | `tools/repo_map.py:441-472` | **haelt** — Pfad fehlt/Datei/leeres Projekt -> fmt_err (ValueError/Exception gefangen); **stille Degradation** bei vergiftetem Call-Graph/fehlendem Parser: Dateiliste ohne Symbole, `call_graph_truncated: false` (Teil von `R54-B-02`) |

## WIDERLEGT / geprueft ohne Befund

- **R53-01 `grep --`-Verdacht:** `grep -- foo src/app.py`, `grep -n -- foo src/app.py`,
  `rg -- foo src/` werden geblockt (`_GREP_INVOCATION_RE` konsumiert `--` als Flag-Token).
- **Guard `--`/Pipe/for-Faelle:** `grep -rn foo . | head -20` block, `git diff | grep foo`
  allow, `for f in src/*.py; do head -5 $f; done` allow, `cat src/app.py | head -40` block —
  wie Tests deklarieren.
- **R53-04 f-String:** 44 Faelle inkl. `f"{(y := alpha):>{w}}"`, `f"{alpha=}"`, nested
  f-strings, PEP-701 same quotes `f"{d["key"] + alpha}"`, Kommentar im Ausdruck
  `f"""{x # alpha\n}"""` — keine Abweichung.
- **R53-06 Legacy-Validierung:** kein Legacy-Tool ohne Schema-Properties oder ohne
  `legacy_facade`-Wrapper (74/74, `probe6.py`).
- **R53-07 `_looks_like_error_payload`:** `[`, `{`, `[1, 2]` False; JSON-Fehlerobjekt/Panel
  True.
- **R53-08 include_patterns:** kaputte Regex, leerer String, leere Liste, Nicht-String alle
  error; `include_patterns` als String error.
- **R53-12 export MARKDOWN / fmt-Typ:** haelt.
- **Legacy-LSP-Editor-Ops:** Legacy-Modus registriert UND fuehrt sie aus (`code_document_links` /
  `code_folding_range` liefern status ok in `probe4.py`); `op=advanced subop` ist bewusst
  ausgeschlossen (`_advanced_ops`), das ist kein Fehler, sondern nur die Prompt-Werbung
  (`R54-B-08`).
- **Settings validate:** `grep_guard` `"nein"`/`"flase"`/`2` -> Fehler; Config-Fallback
  `nein` -> True (`_coerce_bool` Legacy-Semantik: nur 0/false/off/no ist aus) ist dokumentiert;
  `log_level: null` -> Default WARNING statt value=null.
- **Import-Graph Parser-Pfad:** `ImportParseUnavailable` wirkt fuer `force_rescan=True`,
  Alt-DB ohne Marker, neue Dateien; `code_graph_query`-fmt_err-Logik korrekt.
- **bughunt cleanup Schutz:** Session mit offenem Finding und unlesbare Datei werden nicht
  geloescht (nur Report-Duplikat, `R54-B-05`).
- **bughunt scan relativer Pfad:** `tests` unter `session.project` gefunden; absolute Pfade
  und unbekannte Pfade unveraendert.
- **search_index Graph-RRF-Algorithmus:** `_graph_scores`/`_build_edges` unit-tested; Befund
  `R54-B-10` betrifft nur die DB-Pfad-Aufloesung.

## Zahlen

- 10 Probe-Skripte, 14 Befunde: 2 P1, 2 P2, 10 P3.
- Kein Produktcode, keine Git-Aktion; nur `references/bughunt-runde54-b.md` geschrieben.
