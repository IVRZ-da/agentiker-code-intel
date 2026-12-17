# Bughunt Runde 53 — Achse B (Regression der R52-Fixwelle, 45daec8)

Basis: Arbeitsbaum `/home/jo/dev/plugins/code_intel` @ 45daec8 (VERSION 0.6.135).
Alle Proben als Frischprozess mit
`env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <probe>`,
erste Zeile jeweils `code_intel.__file__`, Skripte unter
`~/.hermes/cache/scratch/r53-code_intel/lane-b/` (ohne `.py`).
Gegenproben-Referenz nicht noetig; Alt-Tree liegt unter `/dev/shm/r53b-alt`.

## 1. Fix-Bilanz (27 Fixe aus 45daec8)

| Fix | deklarierter Ort (HEAD) | Ergebnis |
|---|---|---|
| R52-01 sprachbewusster Python-Scanner (`tokenize`) | `tools/ast_edit_tools/base.py:569` | **haelt** (Kommentar-`"""`, Raw-Triple, f-String nested quotes, Escapes, kaputter String-Fallback geprueft) |
| R52-02 JS/TS-Template-Literale | `tools/ast_edit_tools/base.py:409,494` | **haelt nicht** (verschachteltes Template mit Backtick in `${}` aendert Inhalt still; Regex `/`/` leakt Zustand) |
| R52-03 Dekorator-Spanne per Klammer-Bilanz | `tools/ast_edit_tools/base.py:282,290-371` | **haelt nicht** (Klammern in Strings und Backslash-Fortsetzung brechen die Bilanz; Dekorator wandert status-ok an neuen Code) |
| R52-04 BOM in Zeile 1 | `tools/ast_edit_tools/base.py:311-330` | **haelt** (BOM+`@dec`, Coding-Cookie, Kommentar, `def` Zeile 1 korrekt; BOM+String-`")"`-Dekorator ist R52-03) |
| R52-05 `replace_body` voreingerueckt | `tools/ast_edit_tools/replace_body.py:64-105` | **haelt** (Methode, async, gemischt, Tabs, Triple-String kompilieren; erste Zeile indentiert/Rest nicht wird verweigert) |
| R52-06 `unsupported_fmt` + Schema-Enum/kw-fmt | `_legacy_facade.py:120-166` | **haelt nicht** (normal/Enum/kw ok, aber `fmt="MARKDOWN"` wird in Legacy akzeptiert und liefert still JSON statt Markdown) |
| R52-07 doppelter `cap_output` / `_annotate`-Merge | `namespaces.py:1110-1130`, `_limits.py:204-248` | **haelt nicht** (`_skip_cap` wirkt; `_annotate` addiert fremde Handler-`dropped` auf Findings → `dropped 110 of 101`) |
| R52-08 `iter_source_files` skipped nach Filtern | `_paths.py:88-130` | **haelt** (FIFO in `.git`/`node_modules`/`dist`, `pipe.txt`, Broken Symlink, `dir.py` ausgeschlossen; Endungsloser FIFO zaehlt) |
| R52-09 Endungsloser FIFO in Sammel-Scans | `duplicates_extractor.py:186`, `search_by_error.py:194`, `unused.py`, `symbols.py:338` | **haelt nicht** (4 Tools + export ok; live `symbols`/`op=symbols` nutzt toten Zwilling `symbols_extractor.py` ohne skipped) |
| R52-10 f-String-Scanner | `lsp/tools_handler.py:781-833,906-946` | **haelt nicht** (Format-Spec/!r/nested Quotes/escaped Braces/Mehrzeiler ok; `:` in `()`/`[]` → Walrus/Slice/Lambda verliert Referenzen) |
| R52-11 Batch-Snapshot-Zaehler | `tools/batch.py:59-76,~990-1080` | **haelt** (2 restored, 1 pre_existing, `files_changed 1`; Datei bleibt unverändert/verändert korrekt) |
| R52-12 unlesbare Dateien in Scans | `export.py`, `duplicates_extractor.py`, `search_by_error.py`, `unused.py`, `symbols.py` | **haelt nicht** (4 Tools ok; live `symbols_extractor.py:631-667` verschluckt chmod-000/FIFO weiter still mit `status ok`) |
| R52-13 `kinds`-Array-/Enum-Validierung | `namespaces.py:723` | **haelt nicht** (Namespace-String/Int/Bool/Dict-Fehler ok; `kinds=[]` bleibt stille Null in beiden Pfaden, Legacy umgeht Validierung ganz) |
| R52-14 `search_by_error max_files` | `tools/search_by_error.py:214-217` | **haelt** (`truncated`, `max_files_reached`, `status partial`, Warnung in NS+Legacy; Geschwister `duplicates` siehe R53-B12) |
| R52-15 `_strip_columns` Tab-Teil-Schnitt | `tools/ast_edit_tools/base.py:596-611` | **haelt** (Tab=8, Restspalten als Spaces: `"\tfoo",4 -> "    foo"`) |
| R52-16 Tab-Breite 8 in `_indent_block` | `tools/ast_edit_tools/base.py:590-593,653-666` | **haelt** (Tab-Einrueckung/Pad und Rest-Tabs konsistent, `_visual_width`=8) |
| R52-17 `refactor` Verzeichnis bei `NO_AST_GREP` | `tools/refactor_extractor.py` | **haelt** (Verzeichnis + Einzeldatei + `migration` alle `status error`) |
| R52-18 `batch_refactor` Einzeldatei-Preview | `tools/batch.py:1439-1443` | **haelt** (mit zweiter passender Datei im Elternordner: `preview` enthaelt nur Zieldatei, `files_scanned 1`) |
| R52-19 `unused_finder` skipped im functions-Zweig | `tools/unused.py:1119-1135` | **haelt** (`kinds=["functions"]` FIFO: `files_skipped`, `skipped.not_regular`, `status partial`) |
| R52-20 `new_is_template` Metavariablen | `tools/batch.py:417-433` | **haelt** (`# $`, `"$"`, `$$`, `\$A` false; `$A`, `${A}`, `$1`, `$$$A` true) |
| R52-21 `cap_output` Stufe-3-Stub | `_limits.py:330-341` | **haelt nicht** (normale Stub-Felder ok; `partial`/`timed_out` fehlen in `_STUB_CONTROL_KEYS`, grosses `error` wird von `_cut` mitten im JSON zerschnitten) |
| R52-22 Namespace ungueltiges `format=` | `namespaces.py:800-860` | **haelt** (args-dict und kwarg `format="bogus"` → Fehler; `format="panel"` wirkt; Legacy-`format` separat R53-B07) |
| R52-23 `timeout=0/-1` | `duplicates_extractor.py:490`, `search_by_error.py:163` | **haelt nicht** (`-1` → Fehler ok; `0` sollte laut Meldung Zeitbudget deaktivieren, bricht aber in `duplicates`/`search_by_error` sofort ab) |
| R52-24 Zaehlerabgleich nach Kappung | `namespaces.py:378-488` | **haelt nicht** (`match_count/files_changed/duplicates.size` ok; `total` und `returned` nicht; Legacy-Pfad gar nicht) |
| R52-25 skipped-Label `not_regular` | `export.py:196`, `unused.py`, `duplicates_extractor.py`, `search_by_error.py` | **haelt nicht** (4 Tools ok; live `symbols`/`op=symbols` meldet gar kein skipped/partial) |
| R52-26 `migration rules` falscher Typ | `tools/migration.py:592-622` | **haelt** (int/bool/dict/leer/JSON-String identisch in NS+Legacy mit klarer Meldung) |
| R52-27 `search_by_error language` unbekannt | `tools/search_by_error.py:167-177` | **haelt nicht** (explizite unbekannte Sprache + Alias `py` ok; Default-Scan von `.js`/`.jsx` liefert weiter `status ok`, `files_scanned 0`, `total 0`) |

**Bilanz: 14 / 27 halten, 13 / 27 halten nicht.**

## 2. Befunde

### R53-B01 | P1 | Verschachteltes JS/TS-Template mit Backtick in `${}` veraendert Literal-Inhalt still
**Datei:Zeile.** `tools/ast_edit_tools/base.py:494-566` (`_lexical_string_line_mask`), Regeln `base.py:409-413`, Aufruf `base.py:614-673`.
**Root-Cause.** Der Zustandsscanner kennt fuer JS/TS nur `open_lit = ("`", True, True)` und kein `${...}`-Nesting. Ein Backtick innerhalb eines `${}`-Ausdrucks schliesst fuer ihn das aeussere Template (und das naechste oeffnet ein neues); die Maskenzeile des inneren Template-Inhalts wird `False` und `_indent_block` haengt den Ziel-Pad an eine **Literal-Inhaltszeile**. Regex-Literale (`/`/`) sind zudem keine Literal-Regel und oeffnen denselben Template-Zustand.
**Repro.** `p4_tpl`: `class C { foo() {} }`, `code_insert_before_tool(path,"foo", "bar() {\n  const s = `outer ${\n    `inner\nCONTENT`\n  } tail`;\n}\n", dry_run=False)`.
**Beweis-Ausgabe.** `p4.out`: `RESP: {"status":"ok","success":true,...}` und Datei enthaelt `    \`inner\n  CONTENT\`\n` — `CONTENT` (Inhalt des inneren Template-Literals) wurde um 2 Leerzeichen veraendert, Parse-Gate gruen. `p1.out` Masken: `js template nested backtick -> [False, True, False, True, False]`; `js regex backtick multiline -> [False, False, True, True]` und `js regex leak` laesst `return re;`/`}` auf Spalte 0.
**Fix-Vorschlag.** Fuer JS/TS einen Tokenizer/Scanner mit `${}`-Tiefe und Regex-Literal-Erkennung nutzen (oder die Sprache ueber tree-sitter/Tokenizer bestimmen); mindestens innerhalb von Template-`${...}` Klammer-/Quote-Zustand stacken und `/` nach Operatoren als Regex behandeln. Test: nested Template + Regex-Backtick + `_indent_block` Ergebnis byte-genau.

### R53-B02 | P1 | Dekorator-Spanne zaehlt Klammern in Strings/Backslash-Fortsetzungen → Dekorator wandert still an neuen Code
**Datei:Zeile.** `tools/ast_edit_tools/base.py:282-287` (`_bracket_counts`), `base.py:345-369` (`_expand_symbol_span`).
**Root-Cause.** `_bracket_counts(stripped)` zaehlt rohe Bytes inkl. String-Inhalten und Kommentaren; `@dec(")")` liefert `opens=1, closes=2` → `need=1`, die `@`-Zeile wird verworfen, `good_pos` bleibt auf der `def`-Zeile. `@dec \`-Fortsetzungen haben gar keine Klammer auf der Dekoratorzeile und werden ebenfalls nicht zurueckgenommen.
**Repro.** `p1b_dec`/`p1_edit`: Datei `@dec(")")\ndef old():\n    pass\n`, `code_insert_before_tool(path,"old","def new():\n    pass\n", dry_run=False)`; ebenso `@dec(\n    "x)",\n)`, `@dec \\\n    (x)`, `@dec(")")` vor Klasse.
**Beweis-Ausgabe.** `p1b.out`:
`INSERT dec_silent.py {"status":"ok","success":true,...}` und Datei `'@dec(")")\ndef new():\n    pass\n\ndef old():\n    pass\n'` — der Dekorator haengt jetzt an `new`, nicht an `old`. `p1.out`: `decorator string close paren span_start=10` (statt 0); `dec_paren.py` mit `x = 1` endet als sichtbarer `Refused ... SyntaxError` (P2-Variante), `dec_ml_comment_silent.py` mit Kommentar-Klammer funktioniert, `dec_ml_silent.py`/`dec_bslash_silent.py`/`dec_class_silent.py` scheitern analog.
**Fix-Vorschlag.** Klammer-/String-/Kommentar-aware zaehlen (z. B. `tokenize` fuer Python oder kleiner Zustandsscanner fuer String-/Kommentarbereiche); Backslash-Fortsetzung mit `line.endswith(b"\\")` als Fortsetzungszeile behandeln und `need` erst an der `@`-Zeile aufloesen. Test: `@dec(")")`, `@dec("]")`, `@dec(\n "x)",\n)`, `@dec \\\n (x)` vor def/class.

### R53-B03 | P1 | f-String-Scanner verliert Referenzen nach `:` in `()`/`[]` (Walrus, Slice, Lambda)
**Datei:Zeile.** `lsp/tools_handler.py:781-833` (`_scan_fexpr`), Verwendung `lsp/tools_handler.py:906-946` (`_module_only_reference`).
**Root-Cause.** `_scan_fexpr` fuehrt nur `depth` fuer `{}`; `:` bei `depth==0` wird immer als Format-Spec-Separator an `_scan_fexpr_tail` delegiert. In `f"{(y := alpha)}"`, `f"{arr[low:alpha]}"`, `f"{(lambda: alpha)()}"` steht der `:` aber innerhalb von `()`/`[]`; der Rest des Ausdrucks landet im Tail und wird verworfen. `_module_only_reference` sieht den Namen im `bare`-Text nicht mehr und meldet faelschlich „nur Modulreferenz“.
**Repro.** `p2_fstr`: direkte Aufrufe von `_module_only_reference(ctx, "alpha")` und `_strip_strings_keep_fexprs(ctx)`.
**Beweis-Ausgabe.** `p2.out`:
`fstring walrus rhs module_only=True bare='x =  (y  '`
`fstring walrus + spec module_only=True bare='x =  (y  '`
`fstring slice upper module_only=True bare='x =  arr[low '`
`fstring lambda module_only=True bare='x =  (lambda '`
(korrekt waere jeweils `False`; `fstring ref`, Format-Spec `width`, `!r`, escaped braces, multiline, nested f-string sind gruen).
**Fix-Vorschlag.** `paren_depth`/`bracket_depth` in `_scan_fexpr` mitfuehren und `:`/`!` nur bei `brace_depth==0 and paren==0 and bracket==0` als Umwandlung/Format-Spec werten; gleiches fuer `}`-Ende. Tests fuer `f"{(y := alpha)}"`, `f"{a[1:alpha]}"`, `f"{(lambda: alpha)()}"`, `f"{d['k']:>{w}}"`.

### R53-B04 | P1 | `search_by_error` liefert fuer JS/JSX-Verzeichnisse Default `status ok`, `files_scanned 0`, `total 0`
**Datei:Zeile.** `tools/search_by_error.py:194` (`_exts` enthaelt `.js`/`.jsx`), `search_by_error.py:232-234` (skip bei `lang_key not in _ERROR_SUPPORTED_LANGS`), `search_by_error.py:119-126` (keine `javascript`-Query/Alias).
**Root-Cause.** `detect_language` liefert fuer `.js`/`.jsx` `"javascript"`, `_ERROR_QUERIES` hat aber nur `python/typescript/tsx/go/rust`. Der Default-Scan sammelt JS-Dateien ein (`_wanted`), verwirft sie in der Schleife vor dem Zaehlen still; `files_scanned` bleibt 0 und `_ensure_status` macht `ok`. R52-27 validiert nur explizit uebergebenes `language=`.
**Repro.** `p3a2_sbe`: Verzeichnis mit `a.js` (`throw new Error`) und `b.jsx`; `code_search op=search_by_error path=... error=Error`.
**Beweis-Ausgabe.** `p3a2.out`:
`== js default {"error_type":"Error","results":{"raise/throw":[],...},"total":0,"files_scanned":0,"timed_out":false,"status":"ok"}`
`== js explicit javascript {"status":"error","error":"Unsupported language 'javascript'..."}`
`== js lang js {"status":"error","error":"Unsupported language 'js'..."}`
**Fix-Vorschlag.** Entweder `javascript`-Query ergaenzen (und Alias `js`/`jsx`), oder `.js/.jsx` aus `_exts` nehmen und bei nicht unterstuetzten Dateien `file_errors`/`status partial` melden. `language="javascript"` sollte nicht gegen die Liste der Queries laufen, wenn der Default-Scan diese Endungen einsammelt.

### R53-B05 | P2 | R52-09/12/25 landeten in totem Zwilling `tools/symbols.py`; live `code_symbols`/`op=symbols` meldet FIFOs/unlesbare Dateien weiter nicht
**Datei:Zeile.** Registrierung `__init__.py:296-300` (importiert `tools.symbols_extractor`), live `tools/symbols_extractor.py:631-667` (Schleife je Endung, `continue` ohne skipped/file_errors), tote Fix-Kopie `tools/symbols.py:323-468`.
**Root-Cause.** `_handle_code_symbols` existiert doppelt; `__init__.py` und `code_tools.py:452-464` binden `symbols_extractor`. Der R52-Diff aenderte nur `tools/symbols.py`; `symbols_extractor._symbols_scan_directory` iteriert weiter pro Endung mit `iter_source_files(target, f"*{ext}")`, uebergibt keine `skipped`-Liste, prueft kein `file_problem` und setzt weder `files_skipped` noch `file_errors`/`partial`.
**Repro.** `p3a2_sbe`: Verzeichnis mit `good.py`, `locked.py` (chmod 000), `fifo`, `fifo.py`, `pipe.txt`, `sub/fifo_nested`, `.git/fifo_git`, Broken Symlink; `code_search op=symbols path=...` und `code_symbols`.
**Beweis-Ausgabe.** `p3a2.out`:
`== symbols ns keys= ['file_count','path','results','status','total_symbols']` ... `"status":"ok"` ohne `files_skipped`, `file_errors`, `warning`; `== symbols legacy keys= [... 'formatted', ...] ... "status":"ok"`; FIFO-only: `{"message":"No symbols found in directory scan.","status":"ok"}`.
**Fix-Vorschlag.** Fix in `symbols_extractor._symbols_scan_directory` nachziehen (eine Traversierung `*` + `_wanted` + `skipped`/`file_problem`, `_with_status`), oder den Duplikat-Code entfernen und `_handle_code_symbols` auf `tools/symbols.py` umbinden. Tests gegen `code_symbols_tool` aus `tools.symbols_extractor` richten, nicht gegen den toten Zwilling.

### R53-B06 | P2 | Validierung `kinds`/Deckel nur im Namespace; Legacy akzeptiert `kinds="banana"`, `max_files=-1`, wirft TypeError bei bool/str; `kinds=[]` bleibt stille Null
**Datei:Zeile.** `namespaces.py:699-755` (`_validate_params`), Legacy-Aufruf ohne Typcheck `_legacy_facade.py:231-261`, `tools/unused.py:1088,1123-1135`.
**Root-Cause.** `_validate_params` ist nur im Namespace-Dispatcher; der Legacy-Facade prueft nur Pfad/fmt und leitet Payload direkt an Handler. `kinds=[]` hat keine `minItems`-Pruefung und laeuft in `unused_finder` als „kein Zweig“ mit `files_scanned 0`, `total_unused 0`, `status ok` durch; Legacy-Handler tun `"functions" in kinds` und werfen bei `bool` TypeError, String/Int/Dict gelten als leer/unbekannt.
**Repro.** `p3b_valid`: `code_review op=unused_finder` und `code_unused_finder` mit `kinds` = `"banana"`, `[]`, `[123]`, `["banana"]`, `True`, `{"a":1}`, `"imports"`; zusaetzlich `max_files=-1`/`"2"` und `timeout=0.0`/`0.001` bei `duplicates`/`search_by_error`/`unused`.
**Beweis-Ausgabe.** `p3b.out`:
`kinds 'banana' NS {"status":"error",...} / LEGACY {"status":"ok","total_unused":0,"files_scanned":0}`
`kinds [] NS {"status":"ok","total_unused":0,"files_scanned":0}` (Legacy identisch)
`kinds True NS {"status":"error",...} / LEGACY {"status":"EXCEPTION","error":"TypeError: argument of type 'bool' is not iterable"}`
`dup max_files -1 NS {"status":"error",...} / LEG {"status":"ok","timed_out":false,"files_scanned":3}`
`dup max_files '2' NS {"status":"error",...} / LEG {"status":"EXCEPTION","error":"TypeError: '>' not supported between instances of 'str' and 'int'"}`
`unused max_files -1 NS error / LEG {"status":"ok","files_scanned":3}`.
**Fix-Vorschlag.** Legacy-Facade denselben Typ-/Enum-/Bereichsvalidator nutzen lassen (oder Handler zentral validieren); `kinds` nichtleer erzwingen (`if not kinds: error`) und Legacy `unused` auf `isinstance(kinds,(list,tuple))` pruefen; bool vor int abfangen.

### R53-B07 | P2 | Legacy `fmt`-Grossschreibung wird akzeptiert und liefert still JSON statt Markdown; `format=` im Legacy wird still ignoriert
**Datei:Zeile.** `_legacy_facade.py:120-166` (Enum und Wert werden `.lower()` verglichen), `tools/export.py:166,195-206` (Vergleich exakt `fmt == "markdown"`/`"summary"`).
**Root-Cause.** `unsupported_fmt` normalisiert den Eingabewert nach lower-case, `code_export_tool` vergleicht aber exakt. `fmt="MARKDOWN"` passiert die Fassade und faellt in den Default-JSON-Zweig. Legacy ignoriert ausserdem `format="bogus"` (auch als kw), waehrend Namespace `format` als Ausgabemodus validiert.
**Repro.** `p3b_valid`: `code_meta op=export` vs `code_export` mit `fmt="json"`, `fmt="MARKDOWN"`, `fmt="bogus"`, `format="bogus"` (args-dict und kw).
**Beweis-Ausgabe.** `p3b.out`:
`ns export MARKDOWN -> {"status":"error","error":"... does not accept fmt='MARKDOWN' (valid: json, markdown, summary)"}`
`leg export MARKDOWN -> {"status":"ok","total_symbols":2}` (JSON-Export statt Markdown)
`leg export format bogus dict -> {"status":"ok","total_symbols":2}`, `leg export format bogus kw -> {"status":"ok","total_symbols":2}`
`ns symbols format bogus args/kw -> {"status":"error",...}`.
**Fix-Vorschlag.** `code_export_tool` `fmt = str(fmt).strip().lower()` normalisieren (oder Fassade Wert durchgereicht normalisieren); Legacy-Facade `format` genauso wie Namespace validieren/ablehnen, wenn unbekannt.

### R53-B08 | P2 | `timeout=0` bricht in `duplicates`/`search_by_error` sofort ab, obwohl Meldung/Schema „0 disables the time budget“ sagt
**Datei:Zeile.** `tools/duplicates_extractor.py:214-220` (`if time.time() - start_time > timeout:`), `tools/duplicates_extractor.py:490-493` (Meldung), `tools/search_by_error.py:226-230`, `search_by_error.py:162-166`.
**Root-Cause.** Der R52-Fix ergaenzte die Negativpruefung/Meldung, die Schleifen behandeln `0` aber nicht als „kein Limit“ (im Kontrast zu `_detect_duplicate_groups:342` und `unused.py:927` mit `if timeout else 0.0`). `time.time()-start > 0` ist beim ersten Durchlauf wahr.
**Repro.** `p3b_valid`: `code_review op=duplicates`/`op=search_by_error` auf 3-Datei-Verzeichnis mit `timeout: 0`, `-1`, `0.0`, `0.001` (NS+Legacy).
**Beweis-Ausgabe.** `p3b.out`:
`dup timeout 0 NS {"status":"partial","timed_out":true,"files_scanned":0,"warning":"Zeitbudget (0s) vor dem Sammeln genuegender Funktionen ueberschritten..."}`
`dup timeout 0.0 NS error / LEG {"status":"partial","timed_out":true,"files_scanned":0,...}`
`sbe timeout 0 NS {"status":"partial","timed_out":true,"files_scanned":0,"total":0,"warning":"Zeitbudget (0s) ueberschritten nach 0 Datei(en)..."}`
`unused timeout 0 NS/LEG {"status":"ok","files_scanned":3}` (dort korrekt deaktiviert).
**Fix-Vorschlag.** In beiden Tools `if timeout and time.time() - start_time > timeout:` bzw. `deadline = ... if timeout > 0 else None`; bei `timeout=0` vollstaendig scannen. Float-Validierung fuer Legacy angleichen (oder Schema `timeout` als number fuehren).

### R53-B09 | P2 | `_annotate` verrechnet fremde Handler-`truncated`-Daten: `dropped 110 of 101`, verliert `max_files`-Metadaten
**Datei:Zeile.** `_limits.py:204-248`, insbesondere `:222-235` (`else: same_source = prior_of >= total`, `dropped += prior_dropped`).
**Root-Cause.** Handler-Metadaten (ohne `paths`) werden nur anhand `prior_of >= current_list_total` als „gleiche Quelle“ eingestuft. `search_by_error` setzt bei `max_files` `{dropped: files_dropped, of: files_available}`; `cap_output` kappt anschliessend die Findings-Liste (max_items 50). `prior_of=101 >= total=60` → `max_files`-Dropped (100) + Findings-Dropped (10) = 110 bei `of=101`. Bei nicht erfuellter Heuristik wird das vorherige `truncated` komplett durch das neue ersetzt und die Datei-Kappung geht verloren.
**Repro.** `p3c_counters`: 101 `.py`-Dateien, `a.py` mit 60 `raise ImportError(...)`, `code_search op=search_by_error ... error=ImportError max_files=1` (NS) und `max_files=50`.
**Beweis-Ausgabe.** `p3c.out`:
`SBE max_files1+cap: {"status":"partial","total":60,"files_scanned":1,"files_available":101,"list_lens":{"raise/throw":50,...},"truncated":{"dropped":110,"of":101,...},"warning":"max_files=1 gekappt: nur 1 von 101 ..."}`
`SBE max_files50+cap: ... "truncated":{"dropped":61,"of":101,...}` (51 Dateien + 10 Findings vermischt)
`SBE listcap only: ... "total":60, "truncated":{"dropped":10,"of":60,...}` (Liste 50).
**Fix-Vorschlag.** `truncated` nur mergen, wenn semantisch dieselbe Sammlung (z. B. `paths`/`label` uebereinstimmen oder Handler nennt `unit`/`source`); sonst Handler-Metadaten unter `truncated_before_cap` erhalten und neues `truncated` separat fuehren. Mindestens Datei- und Findings-Drops nicht addieren.

### R53-B10 | P2 | `_reconcile_count` gleicht `total` und `returned` nicht ab (search_by_error `total 60` bei 50 gelieferten; complexity `returned 50` bei 21 Hotspots)
**Datei:Zeile.** `namespaces.py:378-488` (behandelt `count/files`, `symbol_count`, `match_count/files_changed`, `changes`, `duplicates.total_duplicate_groups`, `group.size`; kein `total`/`returned`).
**Root-Cause.** R52-24 deckte nur die genannten Felder ab. `search_by_error` zaehlt `total` vor `max_items=50`; `complexity` setzt `returned = len(top)` vor der Byte-Kappung (50), danach bleiben nur 21 `hotspots`, `truncated.dropped 39 of 60`.
**Repro.** `p3c_counters` (SBE 60 raises, NS) und `p3e_misc` (`complexity` Verzeichnis mit 60 langen Funktionsnamen, `directory=true`).
**Beweis-Ausgabe.** `p3c.out`: `SBE listcap only: {"status":"partial","total":60,"list_lens":{"raise/throw":50,...},"truncated":{"dropped":10,"of":60,...}}`.
`p3e.out`: `complexity dir NS: {"status":"partial","total_functions":60,"returned":50,"hotspots_len":21,"truncated":{"dropped":39,"of":60,...}}`; `complexity dir LEG: {... "status":"ok","returned":50,"hotspots_len":22,"truncated":{"dropped":38,...}}`.
**Fix-Vorschlag.** In `_reconcile_count` generisch Listen-/Zaehlerpaare abgleichen: `total` gegen Summe der gelieferten Trefferlisten (search_by_error), `returned` gegen `len(hotspots)`, jeweils `*_before_truncation` setzen. Tests mit `max_items`- und Byte-Kappung.

### R53-B11 | P2 | Legacy-Pfad gleicht Zaehler/Status nach `cap_output` gar nicht ab (`match_count/files_changed 60` vs 15 gelieferte)
**Datei:Zeile.** `_legacy_facade.py:251-261` (nur `cap_output(out)`, kein `_reconcile_count`/`_ensure_status`).
**Root-Cause.** Die R52-24-Logik sitzt ausschliesslich im Namespace-Handler (`namespaces.py:1153`). Der Legacy-Facade kappt mit `cap_output`, liefert aber `status ok` und die Vor-Kappungs-Zaehler; `_ensure_status` wird dort nicht angewandt.
**Repro.** `p3c_counters`: 60 Dateien mit `x = old_fn()`, `code_refactor path=ref pattern="old_fn()" rewrite="new_fn()" dry_run=True` vs Namespace `code_edit op=refactor`.
**Beweis-Ausgabe.** `p3c.out`:
`NS refactor {"status":"partial","match_count":14,"files_changed":14,"results_len":14,"sum_changes":14,"truncated":{"dropped":46,"of":60,...},"files_changed_before_truncation":60,"match_count_before_truncation":60}`
`LEG refactor {"status":"ok","match_count":60,"files_changed":60,"results_len":15,"sum_changes":15,"truncated":{"dropped":45,"of":60,...}}`
Zusaetzlich aus `p3e.out`: `complexity dir LEG` `status ok` trotz `truncated`; `p3b.out` `dup max_files1 LEG status ok` trotz `truncated`.
**Fix-Vorschlag.** `_wrapped` nach `cap_output` durch `_reconcile_count` + `_ensure_status` fuehren (gemeinsame Funktion mit Namespace) oder Legacy-Pfad als Alias auf Namespace-Handler routen.

### R53-B12 | P3 | `duplicates`-`max_files`-Kappung setzt keinen `warning` (NS) bzw. laesst Legacy `status ok`; Early-Branch ebenso
**Datei:Zeile.** `tools/duplicates_extractor.py:437-446` (`_format_duplicate_results`, `max_files_reached` ohne status/warning), `duplicates_extractor.py:515-523` (Early-Branch ohne status/warning).
**Root-Cause.** R52-14-Muster (`truncated` + `max_files_reached` + Warnung) wurde nur in `search_by_error` umgesetzt; `duplicates` setzt zwar `truncated`, aber keine Warnung/keinen `partial` im Handler. Namespace erzeugt `partial` erst ueber `_ensure_status`, Legacy bleibt `ok`.
**Repro.** `p3b_valid`: 3-Datei-Verzeichnis, `duplicates max_files=1` via NS und `code_duplicates`.
**Beweis-Ausgabe.** `p3b.out`:
`dup max_files 1 NS {"status":"partial",...,"truncated":{"dropped":2,"of":3,...},"max_files_reached":true}` (kein `warning`)
`... LEG {"status":"ok","timed_out":false,"files_scanned":1,"truncated":{"dropped":2,"of":3,...},"max_files_reached":true}`.
**Fix-Vorschlag.** Bei `files_available > files_scanned` zusaetzlich `warning` und `status partial` in `_format_duplicate_results` und im Early-Branch setzen (gleicher Text wie `search_by_error`); Legacy-`_ensure_status` siehe B11.

### R53-B13 | P2 | `cap_output` Stufe 3 verliert `partial`/`timed_out` und `_cut` zerschneidet grosses `error` zu ungueltigem JSON
**Datei:Zeile.** `_limits.py:65-68` (`_STUB_CONTROL_KEYS` ohne `partial`/`timed_out`/`max_files_reached`), `_limits.py:330-341` (`meta[error]=data[error]`, danach `_cut(_render(meta), limit, hint)`).
**Root-Cause.** Stufe 3 kopiert Steuerfelder ungekuerzt in `meta` und ruft `_cut` auf das JSON; ein langes `error`/`message` (oder Summe der Steuerfelder > Budget) wird mitten im String abgeschnitten, der Marker bricht die JSON-Syntax. `partial`/`timed_out` sind keine `_STUB_CONTROL_KEYS` und werden nur in `keys` als Namen genannt, ihre Werte gehen verloren.
**Repro.** `p3c_counters`: direkter `cap_output(json.dumps({"status":"error","error":"E"*5000, ...150 skalare Felder...}), limit=1000, max_items=50, hint="cap")`; sowie Skalar-Dict mit `partial: true, timed_out: true`.
**Beweis-Ausgabe.** `p3c.out`:
`STUB parsed keys: ['bytes','error','hint','keys','message','path','status','truncated'] nkeys 8 truncated True status ok error e` (normale Felder erhalten, aber `partial`/`timed_out` fehlen in der Ausgabe)
`STUB2 INVALID JSON JSONDecodeError Invalid control character at: line 1 column 969 (char 968) head {"status": "error", "error": "EEEE...`.
**Fix-Vorschlag.** Steuerfelder vor dem Stub fuers Budget begrenzen (z. B. `str_max`/`_cut` auf Einzelwerte, dann maschinell neu serialisieren, nie rohes JSON anschneiden) und `_STUB_CONTROL_KEYS` um `partial`, `timed_out`, `max_files_reached`, `files_available` erweitern.

### R53-B14 | P3 | `search_by_error` verliert bei leerer Dateiliste `skipped`/`file_errors` (FIFO-only-Verzeichnis)
**Datei:Zeile.** `tools/search_by_error.py:211-212` (`if not files_to_search: return fmt_err("No source files found")` vor der Skipped-/Fehlerausgabe).
**Root-Cause.** `iter_source_files` sammelt den FIFO in `_skipped`, aber `files_to_search` bleibt leer; der Early-Return baut eine frische Fehlermeldung ohne `_skipped`/`_file_errors`. `export` haengt `_skip_note` an (R50-01), `duplicates`/`unused` melden `files_skipped`/`partial`.
**Repro.** `p3a2_sbe`: Verzeichnis `only/` nur mit `mkfifo("fifo")`, `code_search op=search_by_error path=only error=ImportError`.
**Beweis-Ausgabe.** `p3a2.out`: `== sbj only {"status":"error","error":"No source files found","message":"No source files found"}` (kein Hinweis auf den FIFO). Vergleich `== export only {"status":"error","error":"No symbols found (1 nicht-regulaere Datei(en) wie FIFO/Socket uebersprungen — das Ergebnis ist NICHT vollstaendig)"}`.
**Fix-Vorschlag.** Vor dem Early-Return `_skipped`/`_file_errors` in Meldung/Payload aufnehmen (`skipped`, `files_skipped`, `file_errors`), analog export.

### R53-B15 | P3 | `export fmt=markdown` umgeht `max_items=50`: 80 Symbole im Text, kein `truncated`
**Datei:Zeile.** `tools/export.py:166-193` (Markdown-Text als ein `markdown`-String), `namespaces.py:1153-1158` (`cap_output(..., max_items=50)`), `_limits.py:312` (`_shrink` kuerzt nur Listen/Strings ueber `str_max`, max_items wirkt nicht auf Textfelder).
**Root-Cause.** `cap_output` Stufe 1 kappt Listen; der Markdown-Export verpackt alle Symbole in einen String `markdown` (< 8 KB Budget bei 80 Symbolen: 2480 Bytes), also greift weder `max_items=50` noch Byte-Cap; keine `truncated`-Metadaten.
**Repro.** `p3d_small`: Datei mit 80 Funktionen, `code_meta op=export fmt=markdown` (NS) und `code_export` (Legacy).
**Beweis-Ausgabe.** `p3d.out`: `export markdown raw type/len/head: str 2480 {... "markdown": "# Project Symbol Index\nTotal: 80 symbols across 1 files" ...}`; `fn_count: 80 truncated? False`; `leg export markdown raw len: 2480 ... fn_count 80`.
**Fix-Vorschlag.** Entweder `export`-Handler bei `fmt=markdown` echte Symbol-Liste begrenzen (auf `max_items`/`max_tokens`), oder `cap_output` fuer Textfelder mit Op-Cap/Truncated-Metadaten versehen und `markdown`-Zaehler abgleichen. Mindestens `truncated` setzen, wenn Handler-Cap ueberschritten wird.

## 3. WIDERLEGT (geprueft und in Ordnung)

- **R52-01 Python-Scanner:** `p1.out` Masken fuer Kommentar-`"""`, Raw-Triple (`r"""`), verschachtelte gleiche Quotes im f-String, mehrzeilige f-Strings, Escapes am Zeilenende, kaputter String (Fallback) korrekt; `_indent_block` erhaelt Docstring-Inhalt (Spalte 0) und indentet Code drumherum.
- **R52-04 BOM:** `p1.out`/`p3e.out`: BOM+`@dec` (plain), BOM+Coding-Cookie, BOM+Kommentar, BOM+`def` Zeile 1 korrekt; Einschub hinter BOM/Cookie, kein doppeltes BOM.
- **R52-03 Teilfaelle:** mehrzeiliger Dekorator mit Kommentar-Klammer (`# note )`) und Dekorator mit Dict `@dec({"a": (1, 2)})`, Dekorator ueber Klasse (ohne String-Klammer) korrekt in Spanne.
- **R52-05 `replace_body`:** `p1.out`: voreingerueckte Methode/Mixed/Tabs/Async/Triple-String/Decorator kompilieren (`py_compile` OK fuer `rb_tabs_body.py`, `rb_spaces_file_tabs.py`, `rb_multiline_str.py`); `def` eingerueckt und Rest nicht → sichtbarer Refusal, Datei unveraendert.
- **R52-07 `_skip_cap`:** Namespace `refactor`/`duplicates` kappt nur einmal; `match_count/files_changed` (14/14), `total_duplicate_groups 1`, `size 50` korrekt; `_annotate`-Problem nur Kombination Handler-`truncated`+List-Cap (B09).
- **R52-08/09/25 Sammel-Scans:** `p3a.out`/`p3a2.out`: `duplicates`, `search_by_error`, `unused` (imports+functions), `export` zaehlen endungslosen FIFO (`skipped.not_regular`), ignorieren `pipe.txt`, `.git/fifo_git`, `node_modules/fifo_nm`, `dist/fifo_dist`, Broken Symlink, `dir.py`; chmod-000 → `file_errors` + unlesbarer Text; leere Datei normal; Einzeldatei-FIFO/unlesbar → Fehler via Facade. (Nur live `symbols` B05.)
- **R52-10 Teilfaelle:** `p2.out`: Format-Spec `{x:>{width}}`, `!r`/`!a`, `rf/F`, escaped `{{ }}`, verschachtelte gleiche Quotes in String-Literal, Mehrzeiler, Inline-Kommentar werden korrekt behandelt; nur `:` in `()`/`[]` (B03).
- **R52-11 Batch-Snapshot:** `p3f.out`: 3 Dateien, 2 gesunde kaputt → restored 2, `files_changed 1`, `files_pre_existing 1`, `parse_errors` tragen `restored`/`pre_existing`; Dateien a/b byte-identisch, c behaelt Rewrite; Meldung trennt restored/pre_existing. `_files_changed_since` zaehlt geaendert/geloescht/None korrekt (`p3e.out`).
- **R52-14 `search_by_error max_files`:** `p3b.out`: max_files 1/2 → `status partial`, `max_files_reached true`, `truncated.dropped/of`, Warnung in NS und Legacy; max_files=0 unbegrenzt.
- **R52-15/16 Tabs:** `p3e.out`: `_strip_columns` Tab=8 inkl. Teil-Schnitt (`"\tfoo",4 -> "    foo"`, `"\t\t\tfoo",4 -> "    \t\tfoo"`, visuelle Breite erhalten); `_indent_block` Tabs/Spaces mit Tab=8 konsistent.
- **R52-17/18:** `p3b.out`: `CODE_INTEL_NO_AST_GREP` → `refactor` Verzeichnis+Einzeldatei und `migration` `status error`; `p3e.out`: `batch_refactor` Einzeldatei-Preview im Ordner mit zweiter passender Datei enthaelt nur Zieldatei (`files_scanned 1`, `preview` ein Eintrag).
- **R52-19:** `p3a.out`: `unused_finder kinds=["functions"]` auf FIFO-Baum meldet `files_skipped 3`/`skipped.not_regular`, `status partial` (NS=Legacy); `kinds=["imports","functions"]` fuehrt beide Zweige.
- **R52-20:** `p3e.out`: `_rewrite_has_metavar("# $")`, `"$"`, `$$`, `\$A` → False; `$A`, `${A}`, `$1`, `$$$A` → True; `# $A` → True (echtes Metavar im Template).
- **R52-22 Namespace `format`:** `p3b.out`: `format="bogus"` als args-Feld und kwarg → Fehler; `format="panel"` als kwarg liefert Panel; `fmt="MARKDOWN"`/`fmt="bogus"` bricht Schema-Enum; Legacy `fmt="bogus"` (args/kw) → Fehler.
- **R52-26:** `p3b.out`: `rules=123/True/{...}/"[]"/[]/"banana"` → klare Typ-/Pflichtfeld-/JSON-Fehler, NS und Legacy identisch; gueltige Rule → `ok`.
- **R52-13 Teil (Namespace):** `kinds="banana"`, `[123]`, `["banana"]`, `True`, `{"a":1}` → Fehler mit Typ/Enum; nur `[]` und Legacy offen (B06).
- **R52-06 Teil:** `fmt=json/markdown/summary` und `fmt="bogus"` in Legacy + Namespace; kwarg `fmt` neben args-Dict wird geprueft; Schema-Enum erlaubt `markdown`/`summary` (nur Grossschreibung B07).

## 4. Probe-Artefakte

- `p1.out`, `p1b.out`, `p2.out`, `p3a.out`, `p3a2.out`, `p3a3.out`, `p3a4.out`, `p3b.out`, `p3c.out`, `p3d.out`, `p3e.out`, `p3f.out`, `p4.out` unter `~/.hermes/cache/scratch/r53-code_intel/lane-b/`.
- Skripte: `p0_intro`, `p1_edit`, `p1b_dec`, `p2_fstr`, `p3a_fifo`, `p3a2_sbe`, `p3a3_symdbg`, `p3a4_norm`, `p3b_valid`, `p3c_counters`, `p3d_small`, `p3e_misc`, `p3f_batch`, `p4_tpl`.
