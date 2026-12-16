# Runde 52 — Achse B: Regression der Fixwelle r50/r51

Basis: `/home/jo/dev/plugins/code_intel`, HEAD `037f18d` (0.6.134), Arbeitsbaum unveraendert.
Interpreter: `/home/jo/.hermes/hermes-agent/venv/bin/python3`, `ast-grep` CLI unter `/usr/bin/ast-grep` vorhanden (Batch-Pfade liefen mit `used_ast_grep: True`).
Proben: `~/.hermes/cache/scratch/r52/b/probe_*`, Fixtures `/dev/shm/r52-b/`.

## Befundtabelle

| ID | Severity | Titel | Datei:Zeile |
|---|---|---|---|
| B-R52-01 | P1 | `_string_line_mask` oeffnet String-Zustand in Kommentaren/Einzeil-Strings; `insert_before` meldet ok mit still verbogenem Code | `tools/ast_edit_tools/base.py:354` |
| B-R52-02 | P2 | `_strip_columns` schluckt ganzen Tab bei Teil-Schnitt; Ziel-Spalte um bis zu 7 Spalten verfehlt | `tools/ast_edit_tools/base.py:390` |
| B-R52-03 | P2 | `_indent_block` expandtabs(4) widerspricht Tab=8 (`_visual_width`); gemischte Rest-Tabs landen in falscher Spalte | `tools/ast_edit_tools/base.py:443` |
| B-R52-04 | P2 | `unsupported_fmt` lehnt dokumentierte `fmt=markdown`/`summary` von `code_export` ab; kw-fmt neben args-dict wird gar nicht geprueft | `_legacy_facade.py:111` |
| B-R52-05 | P2 | `skipped` wird vor `is_generated_file`/Exclude-/Endungsfilter gesammelt: FIFO in `node_modules`/`.git` oder `pipe.txt` erzeugt falsches `status: partial` | `_paths.py:102` |
| B-R52-06 | P3 | Endungsloser FIFO bleibt fuer `duplicates`, `search_by_error`, `unused` unsichtbar (nur `export` stellt auf `"*"` um) | `tools/duplicates_extractor.py:186` |
| B-R52-07 | P3 | `unused` meldet Skipped nur im imports-Zweig; `kinds=["functions"]` bleibt bei FIFO `status: ok` | `tools/unused.py:675` |
| B-R52-08 | P2 | `_module_only_reference` scheitert an verschachtelten Braces/Format-Spec, Prefixen, escaped/nested Quotes, Mehrzeilern | `lsp/tools_handler.py:744` |
| B-R52-09 | P3 | `new_is_template` markiert literales `$` im Rewrite als Template (Falschaussage + irrefuehrender Hint) | `tools/batch.py:1166` |
| B-R52-10 | P2 | Snapshot-Zweig `files_changed` zaehlt nur kaputte-nicht-restaurierte Dateien statt aller geaenderter; Meldung nennt gute Dateien nicht | `tools/batch.py:1082` |
| B-R52-11 | P3 | `cap_output` Stufe 3 ersetzt grosse Skalar-Dicts im Legacy-Pfad durch Metadaten-Stub und entfernt `status`/Nutzlast | `_limits.py:294` |

---

## B-R52-01 — P1 — `_string_line_mask` String-Zustand in Kommentaren/Einzeil-Strings

- **Datei:Zeile:** `tools/ast_edit_tools/base.py:354-381` (Scan 363-380)
- **Root-Cause:** Der Maskenscanner sucht blind nach `'''`/`"""` irgendwo in der Zeile. Kommentare (`# '''`, `# """`) und Einzeil-Strings (`s = "'''"`) werden als String-Start gewertet; der Zustand bleibt bis zum naechsten Triple-Quote. Escapte Triples in gueltigen Docstrings (`"""a \""" b"""`) schliessen zu frueh und oeffnen danach neu. Alle Folgezeilen gelten als `mask=True`, werden weder um `existing` gekuerzt noch mit `pad` versehen.
- **Repro (public):**
  Datei `/dev/shm/r52-b/public/mod.py`:
  ```
  def outer():
      def inner():
          pass
      return 1
  ```
  `code_insert_before_tool(path=..., symbol="inner", code='def added():\n    s = "\'\'\'"\n    return s', language="python", dry_run=True)`
  → `status: ok`, `insertion`:
  ```
      def added():
          s = "'''"
      return s
  ```
  `return s` rutscht aus `added` in `outer`; das Ergebnis parst (`compile` gruen) und wuerde beim Apply still die Semantik von `outer` aendern (NameError / frueher Return vor `inner`).
  Kommentar-Variante `# '''` wird sichtbar: `code_insert_before_tool` → `status: error` „expected an indented block" (Parse-Gate rettet nur diesen Fall).
  Escapter Docstring `"""a \""" b"""` (gueltiges Python, `compile` gruen) liefert `_string_line_mask = [False, False, True, True]` und die Folgezeilen (`x = 1`, `return x`) bleiben auf Spalte 4 → ebenfalls still gueltiger, aber falsch verschachtelter Code.
- **Fix:** String-/Kommentar-Zustand lexikalisch korrekt scannen (mindestens Kommentarstart `#` ausserhalb von Strings beachten, Einzel-/Doppel-Strings mit Escapes ueberspringen, `r/b/f`-Prefix beruecksichtigen; besser Python-`tokenize`/AST-Zeilenbereiche fuer Python bzw. Tokenizer). Alternativ fuer die Maske Zeilen aus `ast.parse`-Docstring-/String-Token-Spans ableiten.
- **Test:** Fixture mit `code_insert_before` auf `def outer(): def inner(): ...`, `code='def added():\n    s = "\'\'\'"\n    return s'` → `status ok` und `return s` muss in `added` eingerueckt bleiben; Gegenprobe `# '''`; Escaped-Triple-Docstring; `s = '"""'`. `compile`-Gate allein reicht nicht, da beide kaputten Varianten parsen.

## B-R52-02 — P2 — `_strip_columns` schluckt ganzen Tab

- **Datei:Zeile:** `tools/ast_edit_tools/base.py:390-397`
- **Root-Cause:** `col += 8 - (col % 8)` springt ueber die Tab-Breite; uebersteigt der Tab `columns`, wird er trotzdem komplett entfernt und `i += 1`. Die ueberzaehligen Spalten (bis 7) gehen verloren. `_strip_columns("\ty", 4)` liefert `"y"` statt Rest-Indent fuer 4 Spalten.
- **Repro:**
  Gueltiges Fragment (in `def outer():` eingebettet kompiliert):
  ```
      if a:
          pass
      else:
  <2 spaces><tab>    b = 1
  ```
  `_indent_block(code, 4, pad_override="    ")` → Zeilen-Spalten `[4, 8, 4, 12]` werden zu `[4, 8, 4, 8]`: `b` verliert 4 Spalten. Ergebnis parst weiter, verfehlt aber die Zielspalte; bei weiterer Verschachtelung drohen Kollisionen/Parse-Fehler. `compile` beider Varianten gruen.
- **Fix:** Beim Schneiden eines Tabs, der `columns` uebersteigt, die Restbreite als Spaces erhalten: `remain = col - columns` bzw. den Tab in `(8 - (old_col % 8))` Spalten umsetzen und die ueberzaehligen Spaces voranstellen; oder vor dem Strippen Tabs in der Prefix-Zone in 8er-Spaces normalisieren.
- **Test:** `_strip_columns("\t    b = 1", 4)` muss eine Rest-Einrueckung aequivalent 8 Spalten liefern; `_indent_block`-Fall oben muss Spalten `[4,8,4,12]` erhalten.

## B-R52-03 — P2 — `expandtabs(4)` vs. Tab = 8 Spalten

- **Datei:Zeile:** `tools/ast_edit_tools/base.py:441-449` (Tab-Umwandlung Zeile 443)
- **Root-Cause:** `_visual_width`/`_strip_columns` und der Docstring (`R45-B-12: Tabs zaehlen als 8 Spalten`) rechnen mit Tab=8, die Konvertierung der Rest-Einrueckung nutzt aber `expandtabs(4)`. Ein fuehrender Tab nach Spaces wird dadurch zu 4 statt 8 Spalten; die zugesagte Zielspalte ist um 4 zu klein.
- **Repro:**
  `code = "def f():\n  \treturn 1"` (gueltiges Python, `compile` gruen); `_visual_width` Zeile 2 = 8, mit `indent=4` erwartete Zielspalte 12. `_indent_block(code, 4, pad_override="    ")` liefert Zeile 2 mit 8 fuehrenden Spaces (Spalte 8). Weitere Variante: `"def f():\n    if x:\n\t        y = 1"` → `y` Spalte 16 statt `_visual_width=16 + pad 4 = 20`. Beide Ausgaben parsen noch, die Einrueckung ist aber verschoben; bei Mischformen mit Nachbarn kann das Gate mit IndentationError abbrechen.
- **Fix:** Tab-Breite einheitlich aus einer Konstante/`_visual_width` beziehen. Wenn das Ziel „4 Spaces je Tab-Level“ ist (so testet `test_r50_welle_a`), muss die Umrechnung relativ zur Tab-Position und konsistent mit `_strip_columns`/`_visual_width` erfolgen, nicht `expandtabs(4)` auf den rohen Prefix anwenden; Restspalten jenseits des Tabs erhalten.
- **Test:** Mischfaelle aus `probe_indent2`: `"  \treturn 1"`, `"\t        y = 1"`, reiner Tab-Fall (`test_r50_welle_a` bleibt gruen), erwartete Zielspalten aus `_visual_width` + `indent`.

## B-R52-04 — P2 — `unsupported_fmt` lehnt gueltige `code_export`-Formate ab

- **Datei:Zeile:** `_legacy_facade.py:111-146` (`_ALLOWED_FMT` 111-117, `unsupported_fmt` 120-146, `source` 128)
- **Root-Cause:** `_ALLOWED_FMT` ist die Werteliste von `_fmt.normalize_mode` (json/panel-Aliase), nicht die Schema-Enums der Legacy-Tools. `code_export` deklariert und implementiert `fmt` = `json|markdown|summary` (`tools/export.py:217-221`, Handler prueft `markdown`/`summary`), aber `markdown`/`summary` fehlen in `_ALLOWED_FMT`. Die Fassade bricht jeden dokumentierten Markdown-/Summary-Export mit `unsupported fmt` ab. Zusaetzlich prueft `source = args if isinstance(args, dict) else kw`: bei `wrapped({"path": ...}, fmt="bogus")` wird kw-fmt ignoriert und der Handler trotzdem aufgerufen.
- **Repro:**
  ```
  unsupported_fmt({"fmt": "markdown"}) -> error
  unsupported_fmt({"fmt": "summary"})  -> error
  wrapped({"path": a.py, "fmt": "markdown"}) -> {"status":"error","error":"unsupported fmt='markdown'; ..."}
  dispatcher code_meta op=export fmt=markdown -> status error, error unsupported fmt
  ```
  Direkt `_handle_code_export({"fmt":"markdown"})` liefert dagegen 1134 Bytes Markdown; `dispatch op=export fmt=bogus` wird vom Namespace-Enum korrekt abgelehnt. `fmt="json "`/`True`/`1` werden von `unsupported_fmt` akzeptiert (passend zu `normalize_mode`), `fmt="bogus"` in kw-only wird abgelehnt; nur args-dict+kw-fmt ist ein Bypass.
- **Fix:** `unsupported_fmt` muss die tatsaechlichen Formatwerte des jeweiligen Tools pruefen (z.B. Vereinigung der Schema-Enums / `fmt`-Enum aus dem uebergebenen `schema`, hier `markdown`/`summary` ergaenzen, `panel`-Aliase fuer Export nicht akzeptieren) und `args`/`kw` zusammenfuehren (`fmt` aus kw nur nutzen, wenn args keins hat; oder beides mergen). Alternativ den Export-`fmt` gar nicht durch den Modus-Guard schicken, sondern im Handler lassen.
- **Test:** `legacy_facade(CODE_EXPORT_SCHEMA, _handle_code_export)({"path": f, "fmt":"markdown"})` und über Dispatcher `code_meta op=export` muessen Erfolg liefern; `fmt=bogus` error; `wrapped({"path":f}, fmt="bogus")` error.

## B-R52-05 — P2 — Skipped-Sammlung ignoriert Exclude-/Endungsfilter (falsches `partial`)

- **Datei:Zeile:** `_paths.py:102-105` (vor `is_generated_file` Zeile 107); Konsumenten `tools/export.py:92`, `tools/duplicates_extractor.py:186`, `tools/search_by_error.py:169`, `tools/unused.py:576`.
- **Root-Cause:** `iter_source_files` prueft `f.is_file()` und sammelt jeden Nicht-Dir/Nicht-Regular-Eintrag in `skipped`, bevor `is_generated_file(f, root)` laeuft und bevor die Aufrufer ihre eigenen Depth-/Exclude-Filter (`_ERROR_EXCLUDE_DIRS`, `node_modules`, `.git`, `parts`) anwenden. Export traversiert zusaetzlich `"*"` und filtert Endungen erst nach `iter_source_files`, sodass auch `pipe.txt`/`pipe.sock` (nie Kandidaten) als „uebersprungen“ gezaehlt werden. Jeder FIFO/Socket/Broken-Symlink in `node_modules`, `.git`, `coverage` oder mit Nicht-Code-Endung macht die Antwort `status: partial` mit Warnung „Ergebnis ist NICHT vollstaendig“, obwohl die gescannte Ergebnismenge vollstaendig ist.
- **Repro:**
  - Byte-Tree `a.py` + `node_modules/pipe.py`: `duplicates`, `search_by_error`, `unused(kinds=imports)` liefern alle `status: partial`, `files_skipped: 1`; dasselbe mit `.git/pipe.py` und tiefem `x/y/z/pipe.py`.
  - Export mit `pipe.txt` oder `node_modules/pipe` (endungslos) im Baum: `status: partial`, `files_skipped: 1`, Warnung „nicht-regulaere Datei(en) wie FIFO/Socket uebersprungen — das Ergebnis ist NICHT vollstaendig“, obwohl `total_files: 1, total_symbols: 1` vollstaendig ist.
  - Broken Symlink `broken.py` (Ziel fehlt) in Export: `status: partial` mit derselben FIFO/Socket-Warnung (Broken Symlink ist kein FIFO/Socket; Meldung irrefuehrend).
- **Fix:** `iter_source_files` sollte `is_generated_file`/Exclude-Pruefung auch fuer Nicht-Regular-Eintraege anwenden (oder einen Filter-Callback akzeptieren); Aufrufer muessen skipped nach denselben Depth-/Exclude-Kriterien filtern wie Dateien; Export sollte skipped nur fuer Endungen/ relevante Kandidaten zaehlen oder die Endungspruefung vor der Skipped-Sammlung machen.
- **Test:** FIFO in `node_modules/.git`, FIFO `pipe.txt` in Export, Broken Symlink; jeweils `files_skipped` nicht gesetzt und `status: ok` bei vollstaendigem Ergebnisteil.

## B-R52-06 — P3 — Endungsloser FIFO bleibt fuer drei Geschwister unsichtbar

- **Datei:Zeile:** `tools/duplicates_extractor.py:186`, `tools/search_by_error.py:169`, `tools/unused.py:576`
- **Root-Cause:** Die drei Geschwister iterieren weiter je Endung `iter_source_files(root, f"*{ext}", skipped=...)`; ein FIFO ohne Endung matcht kein `*.py` usw. und wird nie gesehen. Nur `export.py:92` wurde mit R50-01 auf `iter_source_files(target_path, "*", skipped=...)` + Suffixfilter umgestellt. `_paths.iter_source_files(root, "*.py", skipped=skipped)` liefert `skipped=[]`, `iter_source_files(root, "*")` liefert `skipped=[pipe]`. Die Tests (`test_r50_skipped.py`, `test_r51_export_skipped.py`) verwenden alle `weird.py`/`pipe.py` mit passender Endung und decken den endungslosen Fall nicht ab.
- **Repro:** `/dev/shm/r52-b/fifo/extless` mit `a.py`, `b.py`, FIFO `pipe` (ohne Endung): `duplicates`: kein `files_skipped`, kein `partial`; `search_by_error`: kein `files_skipped`; `unused(kinds=imports)`: `status: ok`; `export`: `status: partial, files_skipped: 1`. Mit `pipe.py` melden alle vier `partial/files_skipped: 1`.
- **Fix:** Alle Sammel-Scans auf einmalige Traversierung `iter_source_files(root, "*")` + Endungsfilter umstellen (wie Export) oder mindestens endungslose nicht-regulaere Eintraege separat ueber `iter_source_files(root, "*", skipped=...)` erfassen.
- **Test:** `fifo_tree` mit `weird` ohne `.py`; alle vier Tools muessen `files_skipped: 1` + `partial` melden.

## B-R52-07 — P3 — `unused` Skipped nur im imports-Zweig

- **Datei:Zeile:** `tools/unused.py:675` (`_extract_functions_from_file` nutzt `iter_source_files(root, f"*{ext}")` ohne `skipped`), Meldung nur `unused.py:1158-1162` aus `import_scan_state`.
- **Root-Cause:** Der Funktionen-Scan (`kinds=["functions"]`) uebergibt kein `skipped` und der Report liest `files_skipped` ausschliesslich aus dem Import-Scan-Zustand. Bei reinem Funktionen-Scan bleibt ein FIFO im Baum unsichtbar; `status: ok`.
- **Repro:** `/dev/shm/r52-b/more/unused_funcs_fifo` mit `a.py` + FIFO `pipe.py`: `kinds=["imports"]` → `status partial, files_skipped 1`; `kinds=["functions"]` → `status ok, total_unused 1` ohne `files_skipped`; `kinds=["imports","functions"]` → partial.
- **Fix:** `_extract_functions_from_file`/`_find_unused_functions` einen `skipped`-Sammler geben (inkl. einmaliger Traversierung statt per-ext), `function_scan_state["files_skipped"]` fuehren und im Report beide Zweige zusammenfuehren; Status partial setzen.
- **Test:** `test_unused_reports_skipped` zusaetzlich mit `kinds=["functions"]`.

## B-R52-08 — P2 — `_module_only_reference` f-String-Regex unvollstaendig

- **Datei:Zeile:** `lsp/tools_handler.py:742-750`
- **Root-Cause:** `_fstring_exprs` nutzt `f(["'])(.*?)\1` mit `flags=S` und `\{([^{}]+)\}`. Das ist kein f-String-Parser: (a) `[^{}]+` lehnt verschachtelte Braces/Format-Specs ab, `findall` gewinnt hoechstens das innere `{w}`, der eigentliche Ausdruck faellt weg; (b) `.*?` stoppt am ersten gleichen Quote, ignoriert Escapes und nested same-quote (Python 3.12); (c) Prefixe `rf`/`fr`/`br` matchen erst ab `f` und lassen `r` an den Ausdruck kleben (`ralpha` → kein `\balpha\b`); (d) `F`/`RF` uppercased wird gar nicht erkannt; (e) mehrzeilige f-Strings (`f"""{\n alpha\n}"""`) verlieren den Ausdruck; (f) `_re.sub(r'"[^"]*"|...')` kennt keine Escapes, weshalb escaped Quoten Reste freilegen.
- **Repro:** `_module_only_reference(ctx, name)` (Erwartung `False` fuer echte Referenz, `True` nur Modul/String):
  - `msg = f"{alpha:{w}}"` / `f"{alpha:>{w}}"` → `True` (falsch; alpha verworfen).
  - `msg = f"{x if y else {1: 2}}"` name `x` → `True`.
  - `msg = rf"{alpha}"`, `FR`/`F"{alpha}"` → `True` (rf `ralpha`-Kleber; F unmatched).
  - `msg = f"{d["alpha"]}"` name `d` (gueltig ab 3.12) → `True`; `msg = f"{d[\"alpha\"]}"` name `d` → `True`, name `alpha` → `False` (String-Key als Referenz).
  - `msg = f"{d['{']}"` name `d` → `True`.
  - `msg = f"""{\n alpha\n}"""` → `True`.
  - `LABEL = "\"alpha\""` → `False` (Quote-Strip legt alpha frei; bestehende Schwester in Zeile 750).
  Einfache Faelle (`f"{alpha}"`, `f"{alpha()}"`, `f"{alpha.foo}"`, `f"{alpha=}"`, `import`, `from ... import alpha`) bleiben korrekt.
- **Fix:** Kein Regex auf f-Strings; Expressions mit einem kleinen Scanner extrahieren, der Prefixe (case-insensitive, `r/f/b`), Quote-Art, Escapes, verschachtelte `{}` und Format-Spec (nach Top-Level `:`) beherrscht, oder Python-`tokenize`/AST fuer Python-Kontexte nutzen. String-Strip escape-fest machen (gleiche Quote + Backslash-Paritaet beruecksichtigen).
- **Test:** Parametrisierte Matrix aus `probe_fstring` in `test_r50_welle_b` aufnehmen; mindestens Format-Spec, rf/F, escaped/nested Quotes, mehrzeilig.

## B-R52-09 — P3 — `new_is_template` bei literalen `$` im Rewrite

- **Datei:Zeile:** `tools/batch.py:1166`
- **Root-Cause:** Die R49-B-15-Korrektur prueft `from_template = "$" in str(rewrite)`. Jedes `$` – auch in einem quotierten String oder Kommentar ohne Metavariable – markiert das Ergebnis als Template. `ast-grep` liefert in diesem Pfad kein `new`, der Code setzt `new_hint = rewrite`, also das exakte Ergebnis, behauptet aber im Hint, es sei nur das Rewrite-Template. `$`-Sequenzen, die `ast-grep` als numerische Captures ablehnt, sind ein anderer Pfad; gueltige literale `$`/`$$` laufen hier durch.
- **Repro:** `/dev/shm/r52-b/batch2/dollar_anchor_ret/one.py` `def f(): return 1`; `pattern="return 1"`, `rewrite="return 1  # $"`, `dry_run=True` (ast-grep aktiv):
  → `status ok`, `used_ast_grep: true`, `new: "return 1  # $"`, `new_is_template: true`, `hint: "ast-grep lieferte den neuen Text nicht zurueck; 'new' zeigt das Rewrite-Template, nicht das Ergebnis."` Ebenso `rewrite="s = '$$'"` und `"return 1  # $"`. Ein Rewrite `"return '$5'"` wird vom ast-grep-Capture-Guard als Fehler abgefangen (nicht dieser Pfad).
- **Fix:** Template-Erkennung an die echte Metavariable-Syntax binden (`\$[A-Za-z_]` / `$$$` je ast-grep) und `$` in String-Literalen/Kommentaren ignorieren; bei `used_ast_grep` mit vorhandenem Rewrite ohne Metavariablen den literalen Ergebnis-Charakter nicht als Template flaggen (`from_template = bool(_ASTGREP_VAR_RE.search(rewrite))`). Hilfsfunktion fuer Metavariablen existiert bereits (`_astgrep_var_in_pattern`/`_rewrite_to_python_template`).
- **Test:** `test_r50_welle_b` erweitern: `rewrite="return 1  # $"` und `"s = '$$'"` → `new_is_template` nicht gesetzt; `rewrite="return $A + 1"` mit passendem Pattern → Template gesetzt.

## B-R52-10 — P2 — Snapshot-Zweig `files_changed` zaehlt zu wenig

- **Datei:Zeile:** `tools/batch.py:1082` (Meldung 1064-1068)
- **Root-Cause:** Im ast-grep-Apply-Snapshot-Zweig wird `files_changed` als `max(0, len(_broken) - _restored_n)` konstruiert. `_broken` enthaelt nur Dateien, die nach dem Rewrite nicht parsen; erfolgreich umgeschriebene Dateien fehlen komplett. Die Meldung `len(_broken) - _restored_n Datei(en) behielten die Aenderung (pre_existing)` zaehlt daher nur kaputte-nicht-restaurierte Dateien und nennt zusaetzlich Restore-Fehler (restored False ohne `pre_existing`) faelschlich `pre_existing`.
- **Repro:** `/dev/shm/r52-b/batch2/snapshot_mixed_preexisting` mit `good.py` (`def f(): old_call(1)`) und vorbestehend kaputtem `bad.py` (`def broken(: old_call(2)`); `pattern="old_call($A)"`, `rewrite="new_call($A)"`, `dry_run=False`, ast-grep aktiv. Beide Dateien auf Platte geaendert (`good.py` und `bad.py` enthalten `new_call`), Antwort:
  `status: partial`, `files_changed: 1`, `files_restored: 0`, `files_pre_existing: 1`, `parse_errors` nur `bad.py`, Meldung „1 Datei(en) behielten die Aenderung (pre_existing)“. Tatsaechlich behielten 2 Dateien die Aenderung (good + pre-existing bad). Vergleich: Fallback-Zweig `batch.py:1326` rechnet korrekt `files_actually_changed - _restored`.
- **Fix:** Im Snapshot-Zweig die tatsaechlich geaenderten Kandidaten aus dem Snapshot (`_files_changed_since(pre_state)`, restored-Dateien sind dort wieder byte-gleich) bzw. aus `preview`/`matches` zaehlen; `files_changed = len(changed_paths - restored_paths)`. Meldung getrennt formulieren: `_pre_n` nur echte `pre_existing`, Restore-Fehler separat; gute geaenderte Dateien als „behielten die Aenderung“ mitzaehlen.
- **Test:** Apply-Fixture mit einem parsebaren und einem vorbestehend defekten Kandidaten (ast-grep muss laufen, sonst Fallback-Pfad): `files_changed == 2`, `files_pre_existing == 1`; zusaetzlich Restore-Failure (z.B. Schreibrecht entziehen) → nicht als `pre_existing` melden.

## B-R52-11 — P3 — `cap_output` Stufe 3 entfernt im Legacy-Pfad `status`/Nutzlast

- **Datei:Zeile:** `_limits.py:294-301`, Aufruf `_legacy_facade.py:216`
- **Root-Cause:** `cap_output` Stufe 3 ersetzt ein Dict ohne Listen und ohne ueberlange Strings durch `{"truncated": True, "bytes": ..., "hint": ..., "keys": [...]}`. Im Legacy-Pfad liefert `normalise_payload` zuerst `{"status":"ok", ...}`; bei grossen Skalar-Mappings (>8 KB, z.B. Zaehler-Maps) ist `_is_data_mapping` false (Werte keine Listen/Dicts), es gibt keine Strings > `MIN_STRING_CHARS` – Stufe 3 wirft `status`, `error` und die gesamte Nutzlast weg. Im Legacy-1:1-Pfad ohne `_ensure_status` fehlt danach jedes `status`-Feld; auch im Namespace-Pfad ist die Nutzlast weg. Grosse Listen (der eigentliche R49-C-12-Fall) funktionieren: 300 Zeilen wurden auf 54 gekuerzt, `status: ok`, `truncated` gesetzt, 7853 Bytes (Test `test_facade_caps_oversized_payload`).
- **Repro:** `legacy_facade({"name":"demo"}, handler)` mit `handler` → `json.dumps({"status":"ok","counts":{f"f{i}.py": i for i in range(3000)}})` und `wrapped({"path": target})` liefert 138 Bytes `keys=['bytes','hint','keys','truncated']`, `status` fehlt, `counts` fehlt. Direkt `cap_output(json.dumps({"status":"ok","error":None,"counts":...}))` identisch. Zusätzlich liefert ein Legacy-Handler, der ein `dict` statt `str` zurueckgibt, ungekuerzt 67 KB (cap_output no-op fuer Nicht-Strings), falls solche Handler existieren.
- **Fix:** Stufe-3-Stub nur fuer echte reine Datenantworten ohne Steuerfelder, oder Steuerfelder (`status`, `error`, `hint`, `warning`, `path`) immer uebernehmen und `keys` Nur-Daten-Mapping nennen; im Legacy-Pfad `cap_output` nach `normalise_payload` mit Status-Erhalt. Fuer Nicht-String-Dict-Ausgaben serialisieren vor cap_output.
- **Test:** Facade-Test mit grossem Skalar-Dict: Antwort enthaelt `status` (bzw. error) und `truncated`; `keys`/`counts` gekuerzt oder Stub mit `status`. Handler, der dict liefert, wird ebenfalls gedeckelt.

---

## WIDERLEGT / Nicht regressionsrelevant

- **Migration R49-A-11 / Status:** `CODE_INTEL_NO_AST_GREP=1` und fehlendes `ast-grep-py` treffen jede Regel vor `results.append` (Zeilen 333-346 `continue`), daher ist `results` garantiert leer und `status: error` wird gesetzt; `dry_run=True` mit Treffern bleibt `status: ok` (normal_dry). Ein schlechtes Muster fuehrt nur zu `rule_errors`/`rule_error_count` und `status: partial`, solange `results` nicht leer ist (two_rules_one_bad_pattern: status ok? hier `nope(` parste ohne Match; missing_rewrite → partial). `fmt_ok(report)` ueberschreibt `status` nicht: im JSON-Modus gilt `{"status": _default, **data}`, `data["status"]` gewinnt (`error` bleibt error).
- **`cap_output` grosse Listen im Legacy-Pfad:** funktioniert (siehe B-R52-11); `truncated` vorhanden, `status` bleibt, Liste gekuerzt. Top-Level-Liste wird in `{"status":"ok","items":...}` verpackt, bleibt parsebar.
- **Export R51-Traversierung (Regressionsmatrix):** `.PY` wird neu mitgenommen (vorher `*.py` case-sensitive ignoriert) – Verbesserung, keine Regression; Datei mit Punkt im Namen `a.b.py` einmal gezaehlt; `x.min.js`/`chunk-ABC123.js`/`node_modules` ausgeschlossen; Verzeichnis `dir.py` weder Datei noch skipped; Nicht-Code-Dateien regulaer ignoriert. Symlinks: innen auf Datei/Unterordner erlaubt, aussen ausgeschlossen (wie vorher); **Doppelzaehlung eines internen Datei-Symlinks plus Ziel** (2 Dateien, 2 Symbole) bestand schon in `26f60a8` (gleiche `seen_files`-Semantik je Endung), ist nicht durch r51 eingefuehrt. Broken Symlink und FIFO in Excluded-Dirs/`pipe.txt` sind dagegen neue Fehlmeldungen (B-R52-05).
- **`_string_line_mask` Positive Cases:** Unpfaffixierte `r"""..."""`, `f"""..."""`, `'''...'''`-Docstrings behalten String-Inhalte wie zugesagt; einfache `f"{alpha}"`/Attribut/Import-Faelle in `_module_only_reference` gruen. Der Fehler liegt nur in Kommentar/Einzeil-String/Escaped-Triple (B-R52-01) und f-Strings (B-R52-08).
- **`_indent_block` reine Tab-Dateien / `pad_override`:** `test_r50_welle_a`-Faelle gruen (`\tdef` → 4 Spaces, reine Tab-Datei mit `pad_override="\t"` behaelt Tabs, `pad_override="    "` mit puren Tabs ergibt 8 Spaces). Der Konflikt bleibt `_strip_columns`/`expandtabs(4)` bei Mischformen (B-R52-02/03); `pad_override` mit Tab plus Space-Eingabe erzeugt zwar gemischte Einrueckung, war in Proben aber gueltig und vom Vertrag gedeckt.
- **`unsupported_fmt` Einzelwerte:** `fmt="json "` wird per `strip().lower()` akzeptiert (Handler bekommt Originalwert; Export behandelt es als JSON-Zweig), `fmt=True`/`1`/`0`/`yes`/`no`/`on`/`off` werden wie `normalize_mode` akzeptiert, `fmt="bogus"` in args oder kw-only abgelehnt, `fmt=["json"]` abgelehnt. Offen bleibt nur der `args`-Dict+`kw`-Bypass und die falsche Werteliste (B-R52-04).
- **`unused` Status-Reihenfolge:** `status` startet `ok`, `files_skipped` setzt `partial`, Timeout/`limit_reached` setzen ebenfalls `partial` (kein Ruecksetzen auf ok); Meldung nur im imports-Zweig ist B-R52-07.
- **`batch` `new_is_template` ohne `$`:** `rewrite="return 11"` liefert `new: return 11`, kein `new_is_template` (Test gruen). Snapshot-Fallback-Zweig `files_actually_changed - _restored` zaehlt korrekt; nur der ast-grep-Snapshot-Zweig ist B-R52-10.
