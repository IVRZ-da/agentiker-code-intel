# Bug-Hunt Runde 56 — Achse C (Grenzargumente, Vertraege, Op-Screening)

Basis: `code_intel` 0.6.176, HEAD `ecf974b`, Tag `v0.6.176`; letzte Fixwelle 0.6.165 (`3538c35`).
Hunt-only: kein Repo-Code geaendert. Alle Proben in Frischprozessen mit
`/home/jo/.hermes/hermes-agent/venv/bin/python3`,
`env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d)`
(erste Zeile stets `code_intel.__file == /home/jo/dev/plugins/code_intel/__init__.py`),
Namespace-Katalog `build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)`
+ `build_tool_specs` (8 Gruppen, 78 sichtbare Ops; 79 registrierte Default-Tools).
Fixtures: `~/.hermes/cache/scratch/r56/c/fixtures/{proj,proj/big.py,proj/small.py,empty.py,binary.bin,badutf.py,perm.py,fifo.py,dirlink,nosrc}`.
Matrix: 912 Grenzargument-Calls ueber 77 Ops (davon `bhflow` nur Start; Bughunt-Flow separat 23 Records),
keine unbehandelte Exception. Ausgewertet: `/dev/shm/r56_ops.json` (Hauptlauf) und
Gegenlauf `/dev/shm/r56_c_ops.json` + `/dev/shm/r56_c_ops.log` (detached Popen,
`start_new_session=True`, `CODE_INTEL_NAMESPACES=1`).

## Befunde

### C-01 — P2 — `eager_tools` akzeptiert Tool-Namen der anderen Flaeche; ein modusfremder Name laesst 0 Tools eager
**Datei:Zeile:** `__init__.py:992-1004` (`universe = set(_EAGER_DEFAULT) | set(_EAGER_DISPATCHER_DEFAULT)`,
Rueckgabe `valid or default`), `__init__.py:1027-1051` (`_mark_tools_eager`); Beschreibung
`_settings.py:90-102` / `plugin.yaml:53-56` („Leer/ungueltig = Default“)
**Titel:** Im Default-Modus (79 Einzeltools) liefert `CODE_INTEL_EAGER_TOOLS=code_lsp`
die wirksame Liste `("code_lsp",)` — `code_lsp` ist dort nicht registriert; alle vier
Default-Eager-Tools bleiben deferred, `code_lsp` landet als Phantom in `_HERMES_CORE_TOOLS`.
Analog im Namespace-Modus mit `code_symbols`: 0 der 8 Dispatcher eager.
**Repro:** Frischprozess ohne `CODE_INTEL_NAMESPACES`:
`CODE_INTEL_EAGER_TOOLS=code_lsp` -> `_eager_default()==('code_search','code_symbols','code_overview','code_diagnostics')`,
`_eager_tools()==('code_lsp',)`. Mit `code_lsp,code_capsule` -> `('code_lsp',)` (capsule ist
in keiner der beiden Default-Listen, nicht einmal als gueltig erkannt). `banana` -> Default.
**Root-Cause:** Die Gueltigkeitsmenge ist die Union beider Flaechen statt der aktuell
registrierten Namen; `valid or default` greift nur, wenn *gar kein* Name in der Union steht.
**Fixidee:** Gegen die modusaktuelle Flaeche filtern (`_eager_default()`-Universum) und
leere Schnittmenge als `default` behandeln; Warnung loggen. Alternativ fremde Namen verwerfen.
**Test:** In beiden Modi je einen nur in der anderen Flaeche existierenden Namen setzen:
`_eager_tools()` muss den Modus-Default liefern (oder mindestens nur registrierte Namen).

### C-02 — P2 — Output-Modus-Aliase (`text`, `human`, `pretty`, ...) werden bei Ops mit eigenem `format` abgelehnt
**Datei:Zeile:** `namespaces.py:1324-1350` (`_format_problem` akzeptiert jedes `_OUTPUT_MODES`-Wort),
`:1390-1404` (poppt `format` nur bei nicht-eigenem Op oder exaktem Wert `"panel"`),
`:1268-1275` (`_validate_params`-Enum lehnt danach ab); Legacy `_legacy_facade.py:144-149`
(`_ALLOWED_FMT` nennt `rich/text/human/pretty`), `:206-209`, `:328` (`_arg_problem` validiert
gegen das strikte Schema-Enum).
**Titel:** `text` ist laut `_ALLOWED_FMT`/Fehlermeldung ein gueltiger Panel-Alias, wird aber
von `dependency_graph`, `call_hierarchy` und Bughunt `report`/`export` als ungueltiger
Op-Formatwert abgelehnt; nur `format="panel"` funktioniert. Legacy und Namespace weichen
zusaetzlich in den „valid:“-Listen voneinander ab.
**Repro/Messwerte:**
- Namespace `code_graph {op:"dependency_graph", path:..., format:"text"}` -> `status:"error"`,
  `reason_code:"invalid_param"`: „does not accept format='text' (valid: json, tree, mermaid)“.
- Namespace `code_graph {op:"call_hierarchy", path:small.py, symbol:"alpha", format:"text"}`
  -> `error`/`invalid_param` (valid json, tree, mermaid). `format:"panel"`/`"json"` -> `ok`.
- Legacy `code_dependency_graph {path:..., format:"text"}` -> `error`: „does not accept
  format='text' (valid: mermaid, tree, json)“; `format:"bogus"` -> Fassade: erwartet
  „json, panel (aliases: ... rich/text/human/pretty ...)“.
- Bughunt `report {format:"text"}` -> `error`/`invalid_param` (valid json, markdown).
**Root-Cause:** `_format_problem` laesst alle Output-Modus-Aliase durch, aber die
Sonderbehandlung in `_handler` kennt fuer format-eigene Ops nur den Literal `"panel"`;
danach laeuft der Alias in die strikte Schema-Enum-Pruefung.
**Fixidee:** Bei format-eigenen Ops jeden Wert aus `_OUTPUT_MODES` als Ausgabemodus poppen
(nicht nur `"panel"`), oder in `_format_problem` Aliase ablehnen; Legacy-Fassade und
Namespace dieselbe Alias-Liste verwenden lassen.
**Test:** Fuer `dependency_graph`/`call_hierarchy`/`bughunt report` alle Werte aus
`_OUTPUT_MODES` setzen: Output-Modus wird gesetzt, kein `invalid_param`; op-eigene Werte
(`mermaid`, `tree`, `markdown`) bleiben erhalten.

### C-03 — P3 — `_param_meta` vereinigt `format`-Enums: Schema verspricht `mermaid` fuer `call_hierarchy`, Dispatcher lehnt ab
**Datei:Zeile:** `namespaces.py:342-380` (`_param_meta`, Union bei `conflict` Z. 371-378),
`build_tool_specs` Z. 1930; Effekt in `namespaces.py:1324-1346`.
**Titel:** Das `code_graph`-Schema zeigt `format.enum = [json, tree, mermaid]` fuer jede
Gruppen-Op, obwohl `call_hierarchy` nur `json|tree` deklariert; `code_graph op=callers`
traegt `format` erst recht nicht (wird als `ignored_fields` gemeldet). Bughunt zeigt
`format = [json, markdown]` auf allen 14 Ops, auch `history`/`list`/`stats`.
**Repro:** `specs["code_graph"]["schema"]["parameters"]["properties"]["format"]["enum"]`
== `['json','tree','mermaid']`; Aufruf `code_graph {op:"call_hierarchy", format:"mermaid"}`
-> `error: op 'call_hierarchy': unsupported format='mermaid'; expected one of json, tree
(or the panel output mode).` (legacy `code_call_hierarchy` meldet dieselbe Liste).
**Root-Cause:** Gruppen-Schema ist die Union aller Op-Schemas; Dispatcher prueft danach
zusaetzlich op-spezifisch.
**Fixidee:** Im Schema nur die Union als dokumentierte Obermenge kennzeichnen oder
`format`/konfliktbehaftete Felder aus dem Gruppen-Enum entfernen; mindestens die
`valid:`-Texte zwischen `_format_problem` und `_validate_params` angleichen.
**Test:** Schema-Enum und Dispatcher-Antwort fuer `call_hierarchy format=mermaid` sowie
`dependency_graph format=json` muessen dieselbe Werteliste nennen.

### C-04 — P3 — Default-Flaeche: Bughunt-Einzeltools umgehen `legacy_facade`/`cap_output` (unbedeckelte Antworten)
**Datei:Zeile:** `__init__.py:564-619` (`_register_bughunt`: registriert `handler` nur mit
`_wrap_bughunt_response_format`, kein `legacy_facade`), `__init__.py:651-654` (Default ruft
`_register_bughunt(ctx)` direkt); Kontrast AST `__init__.py:516-534` und LSP
`lsp/handlers.py:70-92`, die `legacy_facade(schema, ...)` anwenden.
**Titel:** Mit dem Surface-Flip 0.6.176 sind die 14 `bug_hunt_*`-Einzeltools die
Default-Flaeche, liefern aber `cap_output`-Deckel (8 KB) und `path_problem` nicht.
**Repro/Messwerte:** Legacy-Handler `bug_hunt_pattern {action:"list"}` -> 13.079 Bytes,
`status:"ok"`, 67 Patterns; Namespace `bughunt op=pattern` -> 7.525 Bytes, `status:"partial"`,
`truncated:{dropped:31, of:67}`. `bug_hunt_report`/`bug_hunt_export` mit vielen Findings
sind analog ungedeckelt (nur der Namespace-Pfad kappt in `_run`).
**Root-Cause:** Die Fassade wurde seinerzeit nur um AST- und LSP-Registrierung gelegt;
Bughunt-Handler kamen ungefasst dazu und werden mit dem Flip zur Hauptflaeche.
**Fixidee:** `_register_bughunt` ebenfalls mit `legacy_facade(schema, handler)` (inkl.
`cap_output`/`normalise_payload`) ummanteln; `required`-Whitespace + `_arg_problem`
gelten dann ohne Modus-Unterschied. Achtung: `expand_limits`/`cap_output` auf Bughunt-Counter
(`findings`/`count`) pruefen, `_reconcile_count` liegt im Namespace.
**Test:** Default-Registrierung aufrufen, `bug_hunt_pattern`-/`bug_hunt_list`-Antwortgroesse
<= 8 KB + `truncated`/`status:"partial"`; `bug_hunt_start {project:"   "}` -> Fehler.

### C-05 — P3 — `completion`-Leerpfade liefern `character: null` und kein `character_defaulted`
**Datei:Zeile:** `lsp/extra/completion.py:134-141` und `:145-152` (Rohwert `"character": character`);
im Erfolgszweig dagegen `:166-178` (`1 if character is None else int(character)`,
`character_defaulted`); Kommentar R30-08/R31-05 Z. 170-173.
**Titel:** Bei 0 Completions gibt `code_lsp op=completion` (und Legacy `code_completion`)
`character: null` zurueck, obwohl das Feld nie null sein soll; `character_defaulted` fehlt.
Das ist der Screening-Treffer `None-Felder: character` (`/dev/shm/r56_ops.json`, `code_lsp.completion`).
**Repro:** `code_lsp {op:"completion", path:".../namespaces.py", line:245}` (ohne `character`)
-> `{"status":"ok","line":245,"character":null,"total":0,"completions":[],
"note":"no completions at this position"}`. Mit `character:5` -> `character:5,total:0`
(Default-Spalte 5 ermittelt `_lsp_column` -> 4, also echte Leerantwort); mit `character:1`
-> `total:209`. Panel-Pfad zeigt `character None`.
**Root-Cause:** Nur der nicht-leere Rueckgabepfad normalisiert `character`; die beiden
Leerzweige (und der LSP-Fehlerzweig Z. 113-125) verwenden den rohen Parameter.
**Fixidee:** Gemeinsamen Helper fuer `"character": 1 if character is None else int(character)`,
`"character_defaulted": character is None` in allen vier `fmt_ok`-Payloads verwenden
(bzw. im LSP-Fehlerzweig `character` weglassen).
**Test:** `completion` auf eine Zeile ohne Treffer mit `character=None`:
`character` ist int (1) und `character_defaulted is True`; nie `None`.

### C-06 — P3 — `export`: `truncated.of/dropped` bezieht sich nur auf eine Datei-Liste, nicht auf die Gesamtsumme
**Datei:Zeile:** `_limits.py:283-346` (`_annotate`; Hauptliste per `min(lists, key=(dots, -total))`
Z. 294-299, `dropped = total - kept` Z. 297, `by_path` erst danach), `_reconcile_count`
`namespaces.py:915-940` setzt `total_symbols`/`total_symbols_before_truncation` getrennt.
**Titel:** `code_meta op=export` meldet `total_symbols:40`, `total_symbols_before_truncation:284`,
aber `truncated:{dropped:243, of:281}` (bzw. in einem Lauf `dropped:244, of:281`), weil
`of/dropped` nur die `big.py`-Liste (281) spiegeln; `by_path` nennt zusaetzlich
`small.py {dropped:1, of:3}`. `of=281` widerspricht `total_symbols_before_truncation=284`.
**Repro:** Fixture `proj` (`big.py` 281 Symbole, `small.py` 3): `code_meta
{op:"export", path:proj, fmt:"json"}` -> 7711 Bytes, `status:"partial"`,
`symbols_by_file` 2 Dateien (38+2 = 40 geliefert), `truncated.by_path` big 243/281,
small 1/3, Top-Level `truncated.of=281`.
**Root-Cause:** `_annotate` waehlt fuer `of/dropped` genau eine Liste (die flachste mit
groesster Laenge); die Daten-Map `symbols_by_file` erzeugt aber mehrere unabhaengige
Datei-Listen, deren Werte nicht aufsummiert werden.
**Fixidee:** Bei mehreren Pfaden mit gemeinsamem Praefix (`symbols_by_file/*`) `of` und
`dropped` ueber alle Pfade summieren (oder `of` aus dem Handler-Total ableiten) und nicht
die groesste Einzelliste waehlen.
**Test:** Export-Fixture mit 2 Dateien: `truncated.of == total_symbols_before_truncation`
und `truncated.dropped == sum(dropped in by_path.values())`; `delivered + dropped == of`.

### C-07 — P3 — `cap_output`-Randwerte: `limit` < ~140 Bytes wird ueberschritten, `max_items=-1` erzeugt `dropped > of`
**Datei:Zeile:** `_limits.py:377-440` (`cap_output`, Budget `max(256, limit-_HEADROOM)` Z. 422,
Stufe 3 Z. 428-440), `_fit_stub` Z. 207-244 (kuerzt Strings bis nichts mehr geht),
`_keep_fn` Z. 188-197 (`min(count, int(max_items))` ohne Untergrenze), `_walk` Z. 174-181.
**Titel:** `cap_output(text, limit=0|10)` liefert 54 Bytes (`{"status": "ok", "truncated":
true, "bytes": 32032}`) > Limit und verliert `reason_code`/`hint` (bei `limit=100` wird
`hint` auf `"N"` gekuerzt, 118 Bytes > 100). `cap_output(js, max_items=-1)` liefert 0 Items,
aber `truncated:{dropped:101, of:100}` (kept=-1).
**Repro:** `cap_output(json.dumps({"status":"ok","items":[...100...],"mermaid":"y"*20000}), limit=0)`;
`cap_output(..., limit=8192, max_items=-1)`.
**Root-Cause:** Stufe 3 kann ein JSON-Objekt nicht unter seine minimale Feldmenge druecken
und prueft das Limit nicht erneut; `_keep_fn` klemmt negatives `max_items` nicht auf 0.
**Fixidee:** `kept = max(0, ...)`; bei `limit` unter der minimalen Stub-Groesse (oder generell)
`_fit_stub` mit `status`/`truncated`/`reason_code` priorisieren und in `_annotate`
`dropped = max(0, total - kept)`; `limit`-Clamp dokumentieren.
**Test:** Fuzz `limit in [0,1,10,100,255,256,8192,-1]` und `max_items in [0,1,-1,None]`:
nie Exception, `dropped <= of`, `of >= 0`, `kept >= 0`; fuer `limit >= 256` Ausgabe <= limit.
Hinweis: ueber Tool-Pfade ist `limit >= 800` (Batch-Minimum) und `max_items` aus OP_META
positiv/None — der Pfad ist derzeit nicht erreichbar, die API-Zusage ist aber der direkte Vertrag.

### C-08 — P2 — Op-Screening `debug_all_ops.py` blendet Bughunt aus, fehlkonfiguriert 3 Verzeichnis-Ops; `CODE_INTEL_NAMESPACES=1` wirkungslos
**Datei:Zeile:** `scripts/debug_all_ops.py:343-351` (`build_catalog(_reg_ast, _reg_lsp)` ohne
`_register_bughunt`), `:60-76` (`DIR_OPS` ohne `ui_gap`, `repo_map`, `framework`),
`:79-137` (`FIELD_DEFAULTS["format"]="text"`, `direction="both"`), `:356`
(`OP_META` = 65 Code-Ops), Docstring Z. 6/70 („alle 70 Ops“).
**Titel:** Der Screening-Lauf meldet `bughunt has no ops in catalog, skipped` und prueft
keine der 14 `bug_hunt_*`-Ops (0/79 Default-Tools). Drei echte Verzeichnis-Ops laufen mit
`path=namespaces.py` und erzeugen falsche `error`s; `ui_gap` (Screening als Datei) u. a.
`Path not found`, `repo_map`/`framework` „Not a directory“. Der Gegenlauf mit
`CODE_INTEL_NAMESPACES=1` ist funktional identisch, weil das Skript die Env nicht liest.
**Repro/Messwerte:** `/dev/shm/r56_ops.json`: `meta.catalog_size=65`, `op_count=65`,
summary `ok:58, soft_error:1, error:6, semantisch_auffaellig:2`. Gegenlauf
`/dev/shm/r56_c_ops.json`: identische summary/Status/Semantik; 7 Ops (`find`, `callers`,
`hot_paths`, `review_assistant`, `diff_analysis`, `duplicates`, `index`) nur in
`output_len`/Laufzeit verschieden (Cache/Timing, keine Statusabweichung). Mit korrigiertem
Verzeichnis-Pfad: `ui_gap` `status:"warning"`, `repo_map`/`framework` `status:"ok"` (1,1 KB).
Bughunt-Flow (14 Ops via Namespace, eigene Session) ohne Crash; `scan` ohne `patterns`/
`preset` liefert `error` „patterns oder preset erforderlich“ (kein `reason_code`).
**Root-Cause:** Das Skript ist aus der 7-Dispatcher-Zeit stehen geblieben: Bughunt-Katalog
fehlt, `DIR_OPS` deckt die Ops der Projektverwaltung (0.6.173-0.6.175) nicht ab, `FIELD_DEFAULTS` setzt
op-eigene Felder falsch, und die Env-Flag wird von `build_catalog`/`build_tool_specs`
ohnehin nicht gelesen (Namespace-Ebene existiert immer).
**Fixidee:** `_register_bughunt` an `build_catalog` uebergeben und Bughunt-Schemas in
`OP_META` bzw. eine eigene Arg-Quelle aufnehmen; `DIR_OPS` um `ui_gap`, `repo_map`,
`framework` ergaenzen (oder `schema_accepts_directory` nutzen); `format` je Op aus dem
Schema-Default ableiten statt pauschal `text`; im Bericht `screened_tools`/`skipped_groups`
ausweisen.
**Test:** Screening-Report: `catalog_size == 79`, Bughunt-Gruppe nicht in skipped,
`ui_gap`/`repo_map`/`framework` ohne Path-Fehler; Gegenlauf mit/ohne Env-Flag muss
mindestens dieselbe Ergebnismenge dokumentieren.

### C-09 — P3 — `plugin.yaml`-Vertragstexte widersprechen der Default-Flaeche (Kommentar, `hooks`-Liste)
**Datei:Zeile:** `plugin.yaml:80-83` („Default-Betrieb sind die 7 Namespace-Dispatcher …
70 Einzel-Tools“), `:8-11` (`hooks: [on_session_end, pre_llm_call, post_tool_call]`),
`:164-171` (`provides_hooks` mit 7 Eintraegen).
**Titel:** Die Kommentare beschreiben den Stand vor 0.6.176 (Default = 79 Einzeltools,
8 Dispatcher nur mit `CODE_INTEL_NAMESPACES=1`; 78 sichtbare Ops, `ops_surface`-Test);
die Top-Level-`hooks`-Liste nennt 3 der 7 Hooks. Runtime ist unauffaellig, weil
`plugins_manifest.py:577` `provides_hooks` gegenueber `hooks` bevorzugt; der Vertragstext
fuehrt aber in die Irre.
**Repro:** `yaml.safe_load(plugin.yaml)` -> `provides_tools` 79 (deckt sich exakt mit den
79 Default-Registrierungen), `provides_hooks` 7, `hooks` 3. `tests/test_manifest_capabilities.py`
prueft nur `provides_*`, nicht die Kommentare/Top-Level-Liste.
**Root-Cause:** Release-Text beim Surface-Flip nur teilweise nachgezogen.
**Fixidee:** Kommentar auf „Default = 79 Einzeltools, 8 Dispatcher = Opt-in“ korrigieren;
Top-Level-`hooks` auf die 7 `provides_hooks` angleichen oder entfernen (Kompatibilitaet
des Manifest-Loaders pruefen).
**Test:** Manifest-Test: `set(hooks) == set(provides_hooks)`; Doku-Assertion fuer
„79 Default-Tools“ im `plugin.yaml`-Kommentar (oder Kommentar entfernen).

### C-10 — P3 — Datei-Ops mit Verzeichnis als `path`: teils `status:"ok"` + leere Liste, teils `not_regular`
**Datei:Zeile:** `_legacy_facade.py:61-107` (`path_problem`: `if target.is_dir(): return None`
Z. 90-91 — Verzeichnis wird fuer ALLE Ops durchgelassen), `schema_accepts_directory`
Z. 117-135 nur fuer Symlink-Sonderfall; Namespace-Aufruf `namespaces.py:1793-1799`.
**Titel:** Ein echtes Verzeichnis ist fuer Datei-Ops nicht abgefangen; die Handler
antworten inkonsistent: `definition`/`references` -> `status:"ok"`, `results:[]`,
`warning:"Unsupported language for …/proj"` (sieht wie „keine Treffer“ aus);
`highlight` -> `status:"ok"`, leer; `capsule`/`explain` -> `error`
„Cannot read …: not_regular“ (falscher Grund, Verzeichnis ist regulaer); `hover`/
`completion`/`document_symbols` -> „Could not auto-detect language“.
**Repro:** `code_lsp {op:"definition", path:fixtures/proj, line:1}` und
`code_lsp {op:"references", path:fixtures/proj, symbol:"alpha"}` -> `status:"ok"`,
`definition_count` fehlt/0, `results:[]`, `warning`; `code_search {op:"capsule",
path:fixtures/proj, symbol:"alpha"}` -> `error: ... not_regular`.
**Root-Cause:** Zentrale Pfadpruefung klassifiziert nur Symlinks auf Verzeichnisse;
Handler behandeln Verzeichnisse unterschiedlich (Sprach-/LSP-Erkennung vs. `file_problem`).
**Fixidee:** In `path_problem` fuer Ops ohne Verzeichnis-Faehigkeit (`schema_accepts_directory`
false) echte Verzeichnisse mit „is a directory, not a file — use code_search op=overview
for directories“ ablehnen; `definition`/`references`-Fallback darf nicht `ok` mit leerer
Liste melden, sondern gleiche Fehlerklasse.
**Test:** Matrix „file-only op x directory“: alle Antworten `status:"error"` mit
`is a directory` (oder der Handler dokumentiert Verzeichnis-Support und liefert sinnvolle
Treffer); kein `ok`+leer, kein `not_regular`.

### C-11 — P3 — Deferred-Steering-Text ignoriert das konfigurierte `eager_tools`-Setting
**Datei:Zeile:** `__init__.py:700-720` (`_deferred_steering_text`: hartkodiert `code_search`,
`code_symbols`, `code_overview`, `code_diagnostics` und „~75 more“), `:737-744` (Sektion wird
im Default-Modus immer mit diesem Text registriert); Setting `_settings.py:90-102`.
**Titel:** Mit `CODE_INTEL_EAGER_TOOLS=code_capsule` (oder leerer/fehlender Meldung) behauptet
der System-Prompt weiter, die vier Default-Tools seien „Always loaded (direct)“, obwohl sie
deferred sind, und nennt `code_capsule` nicht.
**Repro:** Frischprozess Default-Modus, `CODE_INTEL_EAGER_TOOLS=code_capsule`,
`register(fake_ctx)` -> `ctx.sections["code-intel"]` nennt weder `code_capsule` noch
deutet es den geaenderten Eager-Kreis an; `_eager_tools()==("code_capsule",)`.
**Root-Cause:** Text ist statisch; nur der Dispatcher-Modus wertet `_tool_search_eager_dispatchers()` aus.
**Fixidee:** Liste und Rest-Zahl aus `_eager_tools()` generieren (`len(tools)` minus eager)
und Leistensatz nur fuer tatsaechlich registrierte Namen; bei Custom-Listen konkrete Namen nennen.
**Test:** `register` mit Custom-eager: Sektion enthaelt jeden eager-Namen und keine
als „direct“ bezeichneten deferred Namen.

### C-12 — P3 — Grenzwert-Luecken: `context_lines < 0` und `character < 0` auf Graph-Ops unvalidiert
**Datei:Zeile:** `namespaces.py:1234-1257` (Deckelpruefung nur `max_*`/`limit`/`top_n`/
`depth`/`min_lines`/`similarity_threshold`; `context_lines` fehlt), `character` nicht in
`_validate_params`; Handler `blast_radius`/`diagram_symbol` lesen `character` offenbar nur
unwirksam, `refactor`/`git_diff_file` reichen `context_lines` durch.
**Titel:** `code_edit {op:"refactor", context_lines:-1}` -> `status:"ok"` (kein
`invalid_param`), `code_git {op:"git_diff_file", context_lines:-1}` -> `status:"ok"`;
`code_graph {op:"blast_radius", path:small.py, line:2, character:-1|0|1000000000}` ->
`status:"ok"`, Ausgabe identisch zu `character:1` (Parameter wirkungslos, kein
`ignored_fields`). LSP-Ops lehnen `character<=0` dagegen ab („character must be >= 1“).
**Repro:** Matrix-Records `int_neg1` `context_lines`, `lc_*` `character` blast_radius/
diagram_symbol; `blast_radius` mit `character` -1/0/1/1e9 identisches Resultat.
**Root-Cause:** Zentrale Validierung deckt nur die bekannten Deckelfelder; `character`
ist bei AST-Graph-Ops optional und die Handler fallen auf Symbol/Zeile zurueck, ohne den
Parameter zu pruefen/zu melden.
**Fixidee:** `context_lines` in die `>= 0`-Regel aufnehmen; `character` bei Ops, die es
nicht auswerten, aus dem Schema entfernen oder `ignored_fields` melden; wo es wirkt,
`>= 1` erzwingen.
**Test:** Parameterisierte Matrix ueber alle Integer-Felder: negative Werte -> `error`/
`invalid_param` ausser dokumentiert (z. B. `git_blame line=0`); ungenutzte Felder landen in
`ignored_fields`.

## Screening-Bewertung (`/dev/shm/r56_ops.json`, Gegenlauf `/dev/shm/r56_c_ops.json`)

- Hauptlauf: 65 Code-Ops (nicht 70), summary `ok 58 / soft_error 1 / error 6 /
  semantisch_auffaellig 2`; `catalog_size=65`; Bughunt fehlt komplett (C-08).
- Error-Einordnung: `code_lsp.folding_range` = bekannte Design-Ausnahme (Editor-Op im
  Namespace); `code_graph.dependency_graph` = bekannte Schema-Ablehnung `direction=both`;
  `code_graph.call_hierarchy` = echter C-02-Treffer (Screening setzt `format="text"`);
  `code_review.ui_gap`, `code_meta.repo_map`, `code_meta.framework` = Screening-Argument-
  fehler (C-08), mit Verzeichnis `warning`/`ok`.
- Semantik-Treffer: `completion character:null` = C-05 (echt); `blast_radius depth_note:null`
  = nullable optionales Feld bei `depth>0` (bei `depth=0` gefuellter Erklaertext), kein
  Fehlverhalten; der Semantik-Checker behandelt jedes `None` als Befund.
- `code_search.overview` soft_error ist ein Klassifikator-False-Positive: der Panel-Text
  enthaelt den Symbolnamen `function _error:400`, den `classify()` als `"error:"` matcht.
- Gegenlauf (`CODE_INTEL_NAMESPACES=1`, detached, eigener `HERMES_HOME`) liefert identische
  Status-/Semantik-Tupel (65/65); 7 Ops unterscheiden sich nur in `output_len`/Dauer
  (`find`, `callers`, `hot_paths`, `review_assistant`, `diff_analysis`, `duplicates`,
  `index`), also Cache-/Timing-/Set-Reihenfolge-Effekte, keine Statusabweichung. Der
  Env-Flag aendert am Skript nichts (C-08).

## Geprueft / unauffaellig

- **Tool-Surface 0.6.176:** Default-Registrierung exakt 79 Tools (`code_*` 65 + `bug_hunt_*`
  14), Namespace-Registrierung exakt 8 Dispatcher; `provides_tools` deckt die 79 Default-
  Namen exakt; `DEPRECATED_TOOLS` (11) in keinem Katalog, in keinem Gruppen-Op, kein
  Schema; `catalog_texts.CATALOG_TEXTS` 79 Eintraege, 79/79 auf Default-Schemata angewandt
  (plus LSP), keine Waisen; Satz-1-Laengen-Tests gruen (`test_tool_descriptions_catalog.py`,
  `test_manifest_capabilities.py`, `test_eager_mark.py`, `test_ops_surface.py`: 197 passed).
  Hooks/Middleware in `register()` = 7 Hooks + `tool_execution`, deckt `provides_hooks`/
  `provides_middleware` exakt; `ops_surface`: 78 Paare (79 minus Editor-Op `folding_range`),
  65 `OP_META`-Ops + 14 Bughunt = 79.
- **Grenzmatrix 912 Calls, 39 Ops mit Pflichtfeldern:** `required`-Whitespace (nicht `path`)
  durchweg `error`/`missing_field` im Namespace und in der Legacy-Fassade (R54-13/R55-08
  wirkt); `path=""`/`"   "` -> Fehler „path='' ist kein Ziel“; nicht existenter Pfad ->
  `Path not found`; falsche Typen (`True`, `"7"`, `1.5`) fuer Integer-Felder -> `invalid_param`;
  negative `max_results`/`limit`/`max_files`/`max_count`/`top_n`/`max_*`/`depth`/`min_lines`
  -> `invalid_param`; `depth=-1` auch Legacy; `similarity_threshold` ausserhalb 0..1 -> Fehler;
  unbekannte Enum-/Item-Enum-Werte -> Fehler; `1_000_000_000` wird in allen Deckeln
  akzeptiert/geklemmt (kein Haenger); keine Handler-Exception in 912 Calls.
- **LSP-Grenzen:** `line` 0/-1/jenseits Dateiende wird fuer `definition`, `references`,
  `hover`, `callers`, `completion`, `implementations`, `call_hierarchy`, `blast_radius`,
  `prepare_rename`, `signatures`, `highlight`, `type_hierarchy` abgelehnt (Namespace zentral,
  Legacy ueber Handler-Guards); `character 0/-1/1e9` ebenso (ausser C-12); `git_blame line=0`
  dokumentiert erlaubt.
- **`format`:** `JSON`/`panel`/`structured`/`json` normalisiert; `format="bogus"` wird im
  Namespace und Legacy abgelehnt; op-eigene Werte `dependency_graph format=json|tree|mermaid`,
  `call_hierarchy format=json|tree` liefern korrekt (Text in JSON-Modus als `{status,op,text}`
  gewrappt); `call_hierarchy format=mermaid` wird sauber mit Liste `json, tree` abgelehnt.
- **Op-Dispatch/Umleitung:** `op=""`/`"-"`/fehlend -> `code_search` Default `search` mit
  Hinweis, andere Dispatcher `op required`; `code_lsp op=rename` -> `code_edit` (Ausfuehrung
  + Note), `code_lsp op=git_blame`/`code_graph op=blame` -> `code_git`, `code_search
  op=references` -> `code_lsp`; `export` (in `code_meta` + `bughunt`) -> sauberer
  „existiert in mehreren Gruppen“-Fehler; unbekannter Op -> Fehler mit Gruppen-Hilfe.
- **Batch:** `ops=[]`, Dict statt Liste, fehlendes `op`, verschachteltes `batch`, 11 Eintraege
  (10 ausgefuehrt + Fehler-Eintrag `only first 10 ops executed`, Envelope `partial`),
  Nicht-Dict-Eintrag, Basis-Feld-Filter (`depth` nicht an `symbols`) -> alle plausibel,
  `dropped_base_fields` gesetzt; Bughunt-Batch `list/stats/report` -> `partial` mit
  Einzelstatus; `ignored_fields` meldet nicht gelesene Felder (auch Panel-Pfad), Pflichtfelder
  nie als ungenutzt.
- **Counter-Abgleich (ohne Export-Einzelfall C-06):** `symbols` (max_results 0/1/5/50/200/1e9,
  `kind`, `include_body`) liefert `symbol_count == len(symbols)`, `total_symbols`,
  `truncated.dropped == of - delivered`; `overview` (depth 0/1/2, max_files 1/1e9, kompakt
  und Voll) `symbol_count`/`count` konsistent, `truncated.dropped+delivered == of`;
  `workspace_symbols`, `git_blame`, `bughunt list` (65 Findings -> 16 geliefert,
  `count:16`, `count_before_truncation:65`, `open_count`/`counts_by_severity` auf gelieferte
  Liste abgeglichen), `pattern` (36/67), `report` (`partial`, by_path) konsistent; `find kind`,
  `search`/`references` Zaehler passen.
- **Datei-Sonderfaelle (Frischprozess, `timeout 25`):** `empty.py`, `binary.bin`, `badutf.py`
  (ungueltiges UTF-8), `perm.py` (chmod 000), Fifo `fifo.py`, Symlink `dirlink`, Verzeichnis
  `nosrc`/`fixtures` ohne Haenger; FIFO/perm werden vor dem Lesen mit klarer Meldung
  (`not a regular file … NOT an empty file`, `unreadable … permission denied`) abgewiesen,
  auch im Legacy-Pfad und bei `code_edit move` mit FIFO-Quelle; Verzeichnis-Scans ueber
  einen Fixture-Baum mit FIFO/perm/binary/empty liefern `partial` + `files_skipped`/
  `file_errors`/Warnung; `badutf.py` wird fehlertolerant geparst; `capsule` auf leerer/
  unlesbarer Datei meldet Fehler statt `ok`. (Bekannte Altlast R55-12: `dependency_graph`
  ueber ein Verzeichnis mit unlesbarer Datei bricht ganz ab — nicht neu gezaehlt.)
- **Bekannte Altlasten nicht neu gezaehlt:** R55-15 (`symbols`-Pattern setzt falsches
  `truncated`/`partial` — gilt seit dem Kompaktmodus auch dort: `pattern="fn_"` liefert
  `missing_by_max_results` als „max_results kappte N“, obwohl der Pattern-Filter kappte);
  R54-29 (`bughunt history limit=0`), R54-33 (`ui_gap` auf existierender Datei), R54-34
  (Bughunt-Fehlermeldung `code_finding`/Bereichstext), R55-12 (`dependency_graph` bricht bei
  unlesbarer Datei komplett ab), R54-30/E-Enum-Union allgemein. Keine dieser Altlasten
  wurde als neuer Befund gezaehlt.

## Reproduktion

Skripte/Logs: `~/.hermes/cache/scratch/r56/c/`:
`surface.py` (Flaeche/Hooks/Katalogtexte/plugin.yaml), `eager.py` (C-01/C-11),
`matrix.py` + `matrix_results.json` (912 Grenz-Calls), `analyze_matrix.py`,
`probe2.py` (Completion/Export/Compact/Batch/cap_output), `freshprobe.py` (Datei-Sonderfaelle,
inkl. FIFO im Frischprozess), `comp_rep.py`, `legacy_probe.py`, `legacy_line.py`/`legacy_line2.py`,
`bughunt_flow.py`, `bughunt_big.py`, `bh_fmt.py`, `corrective.py`, `contracts.py`,
`spawn_gegenlauf.py` + `diff_runs.py`.
Fixtures: `~/.hermes/cache/scratch/r56/c/fixtures/{proj/{big.py,small.py},empty.py,binary.bin,badutf.py,perm.py,fifo.py,dirlink,nosrc}`.
Screening: `/dev/shm/r56_ops.json` (Hauptlauf), `/dev/shm/r56_c_ops.json`,
`/dev/shm/r56_c_ops.log`, `/dev/shm/r56_c_ops.pid`.
