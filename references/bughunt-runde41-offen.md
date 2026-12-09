# R40-Offenstand, nachgemessen in 0.6.104

Datum: 2026-12-09 · Repo `/home/jo/dev/plugins/code_intel` · HEAD `b06d491` · VERSION `0.6.104`
Interpreter: `/home/jo/.hermes/installs/33896eb758177f1b/environments/65e9e287af844fc0a16fe993834100eb/venv/bin/python3`
(tree_sitter + Grammatiken vorhanden; die Dev-venv `~/.hermes/hermes-agent/venv` kann das nicht.)

Vorgehen: je Fall Fixture unter `~/.hermes/cache/scratch/r41/offen/`, echter Handler im
Frischprozess (`subprocess`, `_fmt.set_output_mode("json")`), Ausgabe als JSON geparst.
Treiber: `drv_batch.py`, `drv_a3a4.py`, `drv_b03.py`, `drv_b05.py`, `drv_c.py`, `drv_c01.py`, `drv_c01b.py`.
Kein Fall wurde aus dem Quelltext allein beurteilt (Ausnahme C10, dort ist die Probe die Testdatei selbst).

## Bilanz

**18 Befunde gemessen** (die Aufgabe nennt 16, gelistet sind 18): **5 behoben**, **1 teilweise**, **12 offen**.

| Fall | Datei:Zeile | Fixture | Ist-Verhalten (gemessen) | Urteil | neue Severity |
|---|---|---|---|---|---|
| A3 | `tools/batch.py:538-545`, `1002-1008`, `838-841` | `a3b/two.txt` = `foo(1)` ×2, `pattern=foo(1)`, `rewrite=bar($1)` | Dry-Run (Fallback): `total_matches 2`, status ok. Apply (Fallback): `total_matches 0`, `files_actually_changed 0`, status ok, Datei unverändert. Apply **ast-grep**: schreibt `bar()` (Argument weg), `files_actually_changed 1`, status ok, `new_is_template true` | **OFFEN** | **P1** (eskaliert: stille Codezerstörung im ast-grep-Zweig) |
| A4 | `tools/unused.py:41-74`, `83-133`, `299-300` | `a4/main.go` (`import "fmt"` ungenutzt), `main.rs`, `Main.java`, `control.ts`, `t1.ts`, `t3.js`, `control.py` | go/rust/java **und** ts/tsx/js: `total_unused 0`, status ok. Python-Control: `total_unused 1` (bzw. 2). Grund: Queries capturen nur `@_source`; `imported_names` bleibt leer → `return []` vor jedem Supplement | **OFFEN** (breiter als R40: auch TS/JS) | **P1** (eskaliert: stille Null für alle Nicht-Python-Sprachen) |
| B03 | `definition.py:97,188`; `tokens.py:59,64,126,165,170`; `tools_handler.py:969`; `call_hierarchy.py:542`; `actions.py:223`; `call_hierarchy.py:280` | `b03/mod.py`, Manager liefert keinen Bridge | `hover` → **error**, `call_hierarchy` → **error**, `action` → **error**; `type_definition`, `implementations`, `semantic_tokens`, `document_links`, `inline_values` → **info**; `callers` → **ok** | **OFFEN** | P3 (Vertragstext; keine Falschdaten) |
| C01 | `_import_graph.py:45-52`, `207-256` | `c01/pkg`: `views.py` mit `from . import thing`, `from . import c as cc`, `from .helpers import util` | Kanten `views.py → __init__.py, c.py, helpers.py, thing.py`; keine Phantomkante über `thing.py`; `find_cycles() = []`. `c01b` (`from .helpers import thing`, echtes `thing.py`, `thing.py → views`): Kante nur `views → helpers`, **kein** Falschzyklus | **BEHOBEN** | – |
| C02 | `tools/type_hierarchy.py:122-141` | `c02/t.ts`: `abstract class A implements I`, `abstract class B extends Base implements I, J` | A → `[I(interface)]`; B → `[Base(class), I(interface), J(interface)]` | **BEHOBEN** | – |
| C03 | `tools/type_hierarchy.py:210-211`, `313-344` | `c03/t.ts`: `interface I extends Base`, `class Kid extends IBase` | `I` → `Base` mit `kind "class"`; `Kid` → `IBase` mit `kind "interface"` | **BEHOBEN** | – |
| C04 | `tools/type_hierarchy.py:33-48` | `c04/t.py`: `class X(typing.Generic[T])`, `class Y(a.b.Base[T])` | X → `[{name:"Generic"}]`; Y → `[{name:"a.b.Base"}]` (nicht mehr None) | **BEHOBEN** | – |
| A7 | `tools/batch.py:955-968` vs `890-917` | `a7/` 3 Dateien, Muster ohne Treffer, Fallback und ast-grep | beide Zweige `files_scanned 3`, `total_matches 0`, status ok | **BEHOBEN** | – |
| A8 | `tools/batch.py:601-609` | `a8/h.txt` = `xbar = 1`, `pattern=(?<=x)bar`, `rewrite=foo`, apply | Datei wird `xfoo = 1` (korrekt), aber `changes[0] = {old:"bar", new:"bar"}` — `new` behauptet Unverändertheit | **OFFEN** | P3 |
| A9 | `tools/batch.py:975-1008`, `1062` | `a9/i.txt` (`pattern == rewrite == foo(1)`), `a9b/j.py` | Fallback: `files_actually_changed 1`, `changes_applied 1`, Datei byte-identisch. ast-grep: `files_actually_changed 0`, aber `changes_applied 1` und `backups_created 1` | **TEILWEISE** (ast-grep-Zähler ok, Meldung/Backup weiter falsch) | P3 |
| B05 | `lsp/extra/actions.py:311-317` | `b05/good.ts` (gültiger Edit) + `b05/bad.ts` (Range Zeile 99) | `status "ok"`, `partial true`, `applied true`, `failed_files` gefüllt; good.ts wurde geschrieben | **OFFEN** | P2 (Status behauptet Erfolg bei Teilausfall) |
| B06 | `lsp/heuristics.py:254-260`, `265-271`, `307-314`, `339-345`, `349-354` | `b06/unknown.xyz` (keine Sprache), `b06/blank.py` (kein Identifier), `b03/mod.py` (Erfolg) | Leerpfad: `results: []`; Erfolgspfad: `definitions` + `definition_count`; „kein Identifier“: **kein** Ergebnisfeld; references-Zweige analog (`results` vs. keins) | **OFFEN** | P3 |
| B07 | `lsp/tools_core.py:91`, `161`, `427` | `b07/empty.py`, `line=1` (leer), `character` weggelassen; Bridge protokolliert Argumente | `goto_definition` → char **-1**, `document_highlight` → **-1**, `find_references` → **-1** (jeweils `line 0`) | **OFFEN** | P3 |
| B08 | `lsp/extra/actions.py:56-72` | `documentChanges: [{"kind":"create"}]` ohne `newUri`, `apply_index=0` | `status "ok"`, `applied true`, `edits_applied[0] = {file:"", edits:0, operation:"create", note:"already exists"}` | **OFFEN** | P2 (Status „ok“ für einen Request ohne Ziel) |
| B09 | `lsp/_uris.py:19-27` | direkte Aufrufe von `uri_to_path` + Zählung der ausgehenden Bauplätze | `file://server/share/x` → `server/share/x` (relativ); `file:///C:/Users/x.ts` → `/C:/Users/x.ts`; Roundtrip `"/tmp/a%20b.ts"` → `"file:///tmp/a%20b.ts"` → `"/tmp/a b.ts"` (≠); 35 unkodierte `f"file://{…}"` (34× `server.py`, 1× `tools_core.py`); kein direkter Test | **OFFEN** | P3 |
| C05 | `tools/type_hierarchy.py:143-153`, `162-178` | `c05/t.js`, `c05/t.ts` = `export default class extends X { }` | beide `supertypes = None` | **OFFEN** | P3 |
| C07 | `tools/type_hierarchy.py:484` | `c07/t.ts`: `class Root`, `class Kid extends a.b.Root`, `class Kid2 extends Root` | `subtypes(Root)` → nur `Kid2`; `Kid` fehlt. `supertypes(Kid)` liefert `a.b.Root` (asymmetrisch) | **OFFEN** | P3 |
| C10 | `tests/test_r39_fixes.py:356-360` | Code-Review (keine Laufzeitprobe nötig) | weiterhin `pytest.skip(...)` wenn kein Backup existiert, Assertion nur `"backup" in out.lower()`; kein Pfad-/Dateivergleich | **OFFEN** | P3 |

## Reproduktionen (Auszug, beobachtete Ausgabe)

Alle Kommandos laufen im Frischprozess, cwd `/home/jo/dev/plugins`, `sys.path` enthält dieses Verzeichnis.

### A3 — Dry-Run/Apply-Parität
```python
d = code_batch_refactor_tool(path="…/a3b/two.txt", pattern="foo(1)", rewrite="bar($1)", dry_run=True)
# status ok, files_scanned 1, total_matches 2
d = code_batch_refactor_tool(path="…/a3b/two.txt", pattern="foo(1)", rewrite="bar($1)", dry_run=False)
# status ok, files_scanned 0, total_matches 0, files_actually_changed 0 — Datei unverändert
d = code_batch_refactor_tool(path="…/a3/code.py", pattern="foo(1)", rewrite="bar($1)", dry_run=False, language="python")
# status ok, total_matches 1, files_actually_changed 1; Datei danach: "bar()\nfoo(2)\n"
# changes[0].new == "bar($1)", new_is_template True
```
Der Fallback verweigert (0 Treffer, nur Log-Warnung), ast-grep schreibt und verliert `$1` still.
R40 hat nur die Fallback-Parität gemessen; der ast-grep-Zweig ist der schlimmere Teil.

### A4 — ungenutzte Importe
```
main.go  -> {"total_unused": 0, "files": []}
main.rs  -> {"total_unused": 0, "files": []}
Main.java-> {"total_unused": 0, "files": []}
t1.ts    -> {"total_unused": 0, "files": []}   (3 ungenutzte Importe in der Datei)
t2.tsx   -> {"total_unused": 0}
t3.js    -> {"total_unused": 0}
control.py -> {"total_unused": 1, "files":[{"unused":[{"name":"os","line":1}]}]}
p2.py    -> {"total_unused": 2}
```
Ursache im Code: `_IMPORT_QUERIES` für ts/tsx/js/go/rust/java capturen `@_source`;
`_extract_import_names` liest nur `import_name`/`from_name` → `imported_names` leer →
`if not imported_names: return []` (unused.py:299) **vor** `_supplement_ts_imports`.
Damit ist auch der TS-Zweig tot; die Annahme „TS funktioniert“ aus R40 stimmt nicht.

### B03 — drei Statusverträge ohne Language-Server
```
hover              status=error
call_hierarchy     status=error
action             status=error
type_definition    status=info
implementations    status=info
semantic_tokens    status=info
document_links     status=info   (Meldung "No document links found" — nicht "kein Server")
inline_values      status=info
callers            status=ok      (caller_count 0, method fallback_heuristic)
```
Zusätzlich verdeckt `document_links` den fehlenden Server hinter „keine Links gefunden“.

### C01 — Import-Graph
```
parse_imports(views.py) = [".", ".helpers", "./thing", "./c", ".helpers.util"]
Kanten views.py -> __init__.py, c.py, helpers.py, thing.py
find_cycles() = []
c01b: parse = [".helpers", ".helpers.thing"]; Kante views.py -> helpers.py; cycles = []
```
`.helpers.thing` bleibt als Kandidat in der Liste, wird aber nicht aufgelöst, weil es kein
Untermodul ist — die Phantomkante entsteht nicht mehr. `from . import c as cc` behält seine Kante.

### C02/C03/C04 — Type-Hierarchy-Supertypes
```
A (abstract implements I)          -> [{"name":"I","kind":"interface","line":1}]
B (abstract extends Base impl I,J) -> [Base(class), I(interface), J(interface)]
I (interface extends Base)         -> [{"name":"Base","kind":"class"}]
Kid (class extends IBase)          -> [{"name":"IBase","kind":"interface"}]
X (typing.Generic[T])              -> [{"name":"Generic"}]
Y (a.b.Base[T])                    -> [{"name":"a.b.Base"}]
```

### A7 — files_scanned bei 0 Treffern
```
Fallback (3 × .txt): files_scanned 3, total_matches 0
ast-grep (3 × .py):  files_scanned 3, total_matches 0
```

### A8 — changes[].new bei Lookbehind
```
pattern=(?<=x)bar, rewrite=foo, Datei "xbar = 1"
Datei danach:        "xfoo = 1"
changes[0]:          {"line":1,"old":"bar","new":"bar"}
```
`new` wird mit `compiled.sub(template, old_val)` auf dem Treffertext berechnet (batch.py:604) —
der Lookbehind-Kontext fehlt dort, also matcht nichts und `new` bleibt `old`.

### A9 — No-op-Rewrite
```
Fallback: files_actually_changed 1, changes_applied 1, backups_created 0, Datei byte-identisch
ast-grep: files_actually_changed 0, changes_applied 1, backups_created 1, Datei byte-identisch
```
Der Fallback zählt den Write, nicht die Änderung; ast-grep zählt `changes_applied = total_matches`
(batch.py:1062) und sichert vorher, obwohl nichts zu ändern ist.

### B05 — code_action-Teilausfall
```
{"status":"ok","partial":true,"applied":true,
 "edits_applied":[{"file":"…/good.ts","edits":1,"status":"ok"},
                  {"file":"…/bad.ts","edits":1,"status":"error: edit range out of file: line 99..99 (file has 1 lines)"}],
 "failed_files":[{"file":"…/bad.ts","error":"error: edit range out of file: …"}],
 "warning":"1 Datei(en) nicht geschrieben, 1 uebernommen — kein Rollback; failed_files pruefen."}
```
`fmt_ok(payload)` setzt `status: ok`, obwohl `partial: true` danebensteht (actions.py:311-317).

### B06 — Ergebnisfeld
```
unknown.xyz        -> keys [hint, method, path, results, status, warning], results []
blank.py (kein Id) -> keys [method, path, query, status, suggestion, warning]  (kein results, kein definitions)
mod.py (Erfolg)    -> keys [definition_count, definitions, method, path, query, status, warning]
```
Drei Zweige, drei Formen. R39-P3-11 hat nur einen davon angefasst.

### B07 — character -1
```
_auto_detect_identifier_column(empty.py, 0) = None
goto_definition    -> (line 0, character -1)
document_highlight -> (line 0, character -1)
find_references    -> (line 0, character -1)
```
`(character or 0) - 1` in tools_core.py:91/161/427; hover/rename nutzen `(character or 1)`.

### B08 — create ohne newUri
```
{"status":"ok","applied":true,
 "edits_applied":[{"file":"","edits":0,"status":"ok","operation":"create","note":"already exists"}],
 "applied_files":[""],"failed_files":[]}
```
`uri_to_path("") == ""` → `Path("")` ist das CWD, `target.exists()` ist wahr → „already exists“.

### B09 — URI-Helfer
```
uri_to_path("file://server/share/x")  = "server/share/x"      # relativ, UNC tot
uri_to_path("file:///C:/Users/x.ts")  = "/C:/Users/x.ts"      # führender Slash bleibt
uri_to_path("file:///tmp/a%20b.ts")   = "/tmp/a b.ts"         # korrekt dekodiert
Roundtrip "/tmp/a%20b.ts" -> "file:///tmp/a%20b.ts" -> "/tmp/a b.ts"  (asymmetrisch)
ausgehende Bauplätze: 35 (34× bridge/server.py, 1× tools_core.py:578)
```
Kein `path_to_uri` im Paket; kein Test unter `tests/` nennt `uri_to_path` direkt.

### C05 — anonyme Default-Klasse
```
c05/t.js  export default class extends X { }  -> supertypes None
c05/t.ts  export default class extends X { }  -> supertypes None
```
Der TS-Zweig kennt nur `class_declaration` mit Namen und `variable_declarator` (`const F = class …`);
der JS-Zweig nur benannte `class_declaration`.

### C07 — Subtypes mit qualifizierter Basis
```
subtypes(Root, c07/t.ts:1)   -> [{"name":"Kid2","kind":"class","line":3}]   # Kid fehlt
supertypes(c07/t.ts:2)       -> [{"name":"a.b.Root", …}]                    # Supertypes finden es
```
`_scan_subtypes_in_project` vergleicht `name == target_class_name` (type_hierarchy.py:484);
`"a.b.Root" != "Root"`.

### C10 — Backup-Test (Code-Review)
`tests/test_r39_fixes.py:356-360`: `if not backups: pytest.skip(...)`, danach
`assert "backup" in out.lower()`. Der Test kann bei falschem Backup-Pfad, fehlender Datei oder
0 Sicherungen grün bleiben bzw. überspringt sich weg. Neu ist nur der `CODE_INTEL_BACKUP_DIR`-Isolationspunkt
(Zeile 339), nicht die Prüfung.

## Einordnung der Severity-Änderungen

- **A3 → P1**: R40 hat die Parität (2 vs. 0) als P2 geführt. Neu belegt: der ast-grep-Zweig
  schreibt bei `$1` ohne Capture den Treffer **ohne Argument** und meldet `status ok` —
  stille Codezerstörung, nicht nur eine Zähldifferenz.
- **A4 → P1**: nicht nur go/rust/java, sondern auch ts/tsx/js liefern strukturell `[]` bei
  `status ok`. „Sauber“ und „Sprache nicht unterstützt“ sind nicht unterscheidbar.
- **B05 → P2**, **B08 → P2**: beide behaupten `applied/status ok`, obwohl ein Teil nichts getan hat
  bzw. das Ziel leer ist.
- **B03 → P3**: reine Status-Konvention ohne Falschdaten (die Meldungen selbst sind klar).
- Übrige P3 unverändert: falsche/redundante Payload-Felder, fehlende Nischen-Syntax, Testweichheit.
