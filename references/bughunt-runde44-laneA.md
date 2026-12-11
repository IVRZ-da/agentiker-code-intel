# Bughunt Runde 44 — Lane A: Schreibpfade — code_intel 0.6.118

Gemessen am HEAD `26c3d13` (0.6.118). Auftrag: **jede** Datei-ändernde Op real ausführen und die
Datei danach nachmessen — `status: ok` gilt nicht als Beweis.

Harness (Frischprozess je Probe, wie im Betrieb):

```
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins \
    HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <probe>
```

`code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py`, Python 3.13.5.
Dispatch über den echten Namespace-Handler (`build_catalog` + `build_tool_specs`), JSON-Ausgabe.

Zwischenbemerkung zum Katalog: `build_catalog(_register_ast_tools, _ci._register_lsp_and_cache)`
liefert in diesem Environment **49** Tools — `code_lsp` hat darin 0 Ops, `rename` und `format`
fehlen komplett. Der Betriebs-Registrar für LSP ist `lsp_bridge.register_lsp_tools`
(70 Tools, `code_edit`-Ops dann inkl. `rename`, `format`, `action`); `_register_lsp_and_cache` ist
der Host-Einstiegspunkt (er ruft intern `build_catalog` + `register_namespaces`). Alle Messungen
unten liefen gegen den 70-Tool-Katalog, damit `rename`/`format` überhaupt erreichbar sind.
Ein `op=create` existiert nicht (siehe WIDERLEGT).

Rohlogs: `~/.hermes/cache/scratch/r44-code-intel/laneA/` (`p00…p16b`, je `*.log`, Starter `run.sh`).
Fixture-Verzeichnisse: `…/laneA/work/<probe>/`.

## Bilanz

| | |
|---|---|
| Bestätigt | **2 × P1, 4 × P2, 13 × P3** |
| Widerlegt | 11 Verdachte aus dem Code-Lesen (Messung hält) |
| Gemessene Ops | refactor, batch_refactor (CLI **und** Fallback), migration, replace_body, insert_before, insert_after, move, safe_delete, rename (pylsp), format (ruff), `op=create`/`op=action` (Existenz) |
| Messachsen | Kodierung (latin-1/BOM/UTF-8/UTF-16), CRLF, Dekoratoren+Kommentare, Methoden-Einrückung, erstes Symbol/Dateiende, 0444/Symlink/source==target/Verzeichnis/Hardlink, dry_run-Paritaet, Syntax-Gate (py+ts+js, mehrere Dateien, gemischter Erfolg/Rollback) |

---

## P1

| ID | Datei:Zeile | Symptom | Messung | Vermutete Ursache | Fix-Skizze |
|---|---|---|---|---|---|
| **R44-A1** | `tools/batch.py:1094-1127` (Write) vs. Gate `955-999` | `code_batch_refactor` im **Text-Fallback** (kein ast-grep-CLI auf PATH, oder `CODE_INTEL_NO_AST_GREP=1`) schreibt das Rewrite **ohne Syntax-Gate**. Kaputte Dateien, `status: ok`, `files_changed: 2/2`, kein `error`, kein `parse_errors`. | `p14` (dokumentierter Schalter), `p07` (CLI per Monkeypatch entfernt): Pattern `return x`, Rewrite `return x +`, 2 Dateien → beide werden zu `def f0(x):\n    return x +\n`, `compile` = `SYNTAX-ERR line 2: invalid syntax`, Payload `{"status":"ok","used_ast_grep":false,"files_changed":2,"total_matches":2,...}`. Derselbe Rewrite über den CLI-Pfad: `{"status":"partial","files_restored":2,"parse_errors":[…]}` — beide Dateien byte-identisch zurück. | Das Gate sitzt im `if sg_path and not used_fallback`-Zweig (`955-999`). Der Fallback-Zweig (`1094`) ruft `write_source(...)` direkt, ohne `pre_bytes`-Snapshot und ohne `syntax_problem` — obwohl `_find_ast_grep`-Docstring (`batch.py:88-91`) genau diesen Fallback als *empfohlenen* Pfad für Nicht-UTF-8-Dateien nennt. | Gate + Snapshot vors Fallback-Schreiben ziehen: `_snapshot_bytes(matches)` vor der Schleife, `syntax_problem(new_text.encode(enc), fpath, language)` vor `write_source`; bei Fehler Datei aus dem Snapshot zurücknehmen und `status: partial` + `parse_errors` setzen — identisch zum CLI-Zweig, im Idealfall eine gemeinsame Funktion `_gate_and_restore(files, snapshot)`. |
| **R44-A2** | `tools/ast_edit_tools/insert.py:80-81` (before) / `205-207` (after) + `base.py:329-336` (`_indent_block`) | `insert_before`/`insert_after` auf ein **Methoden**-Symbol mit bereits eingerücktem `code` verdoppeln die Einrückung. Die neue Methode landet **im Rumpf der Nachbarmethode** (nested function) statt als Geschwister — `status: ok`, `compile: OK`, also still falsch. | `p15`: `class K: def m … def n`, `code="    def x_neu(self):\n        return 1.5\n"`, `insert_before symbol=n` → Datei enthält `        def x_neu(self):` (8 Spalten) direkt nach `return 1` in `m`; `insert_after` analog `        def y_neu` innerhalb von `n`. Kontrolle mit flachem `code` (Spalte 0): korrekt auf 4 Spalten. `indent: 4` im Payload, `insertion` zeigt die 8 Leerzeichen. | `_indent_block(code, indent)` **addiert** `pad` auf jede nicht-leere Zeile (`base.py:335`), obwohl der Docstring „Setzt *code* auf *indent* Spalten" sagt. Der Einschubpunkt ist der Zeilenanfang (`_expand_symbol_span` → `line_start`), die Einrückung der ersten Zeile fehlt dort also — bei voreingerücktem Code steht sie doppelt. | Vor dem Indentieren die gemeinsame Minimaleinrückung des Fragments abziehen (`textwrap.dedent`) *oder* die vorhandene Einrückung der ersten Zeile als Basis nehmen und nur auf `indent` auffüllen; danach `_parse_check`. Zusätzlich: `_indent_block`-Docstring an die Wirkung anpassen. |

**Warum P1 (R44-A1):** stille Zerstörung — Datei kompiliert nicht mehr, Payload meldet Erfolg mit
2/2 geänderten Dateien, es gibt keinen Hinweis im Report. Genau die Klasse, die R43-P2-11 für die
drei ast-grep-Pfade geschlossen hat; der vierte Pfad (Fallback) blieb offen, und er ist der
einzige, der laut eigenem Docstring für latin-1-Repos empfohlen wird. Die Deklaration in
`pyproject.toml`/`plugin.yaml` nennt nur `ast-grep-py==0.51.1` (Python-Binding) — das CLI-Binary
`ast-grep`/`sg` ist **keine** deklarierte Abhängigkeit, der Fallback ist damit der Normalfall auf
jedem Host ohne CLI.

**Warum P1 (R44-A2):** Ergebnis ist syntaktisch valide und semantisch zerstört (`K.x_neu` existiert
nicht, die Funktion hängt in `m`), `status: ok`, keine Warnung — dieselbe Klasse wie R42-P1-03.
Mildernd: der Dry-Run zeigt die doppelte Einrückung im Feld `insertion`; wer den Apply ohne
Dry-Run fährt, sieht nichts. Grenzfall zu P2.

---

## P2

| ID | Datei:Zeile | Symptom | Messung | Vermutete Ursache | Fix-Skizze |
|---|---|---|---|---|---|
| **R44-A3** | `tools/ast_edit_tools/safe_delete.py:131-146` (Dry-Run) vs. `157-161` (Gate) | `safe_delete` Dry-Run meldet `ok` („Would delete …"), der Apply verweigert. Der Dry-Run rechnet weder den Zieltext noch das Parse-Gate und liefert kein `would_write`. | `p05` Fall 4: `class K: def m` (= einzige Methode), `dry_run=True` → `{"dry_run":true,…,"message":"Would delete method 'm' (lines 2-3). Set dry_run=False to apply."}`; `dry_run=False` → `{"status":"error","error":"Refused, result would not parse (SyntaxError at line 1: expected an indented block …)"}`. | Der Dry-Run-Zweig steht **vor** `_expand_symbol_span`/`_splice_out`/`_parse_check`. Die R43-W4-Fixes (Dry-Run nach dem Gate) wurden nur in `insert.py` und `replace_body.py` nachgezogen. | Zieltext im Dry-Run bauen (`_splice_out` + `_parse_check`), `would_write`/`diff` wie in `replace_body.py:267-293` zurückgeben, Ablehnung im Dry-Run genauso melden. |
| **R44-A4** | `tools/pattern.py:192-193` (refactor) und `tools/migration.py:441-464` (migration) | Dry-Run beider ast-grep-Ops prüft das Ergebnis **nicht**: `refactor` meldet `status: ok, applied: false, changes: […]`, `migration` `status: ok, mode: dry_run`; der Apply verweigert bzw. zählt `file_errors`. Der Dry-Run zeigt also Änderungen, die nie geschrieben würden. | `p05` Fall 6: `refactor` Dry-Run mit Rewrite `return $A +` → `{"status":"ok","dry_run":true,"match_count":1,"applied":false,"changes":[{"replacement":"return x +"}]}`; Apply → `{"status":"error","error":"Refused, result would not parse (SyntaxError at line 2: invalid syntax) …"}`. Fall 9: `migration` Dry-Run → `{"status":"ok","mode":"dry_run","total_matches":1,"file_errors":0}`; Apply → `{"status":"partial","file_errors":1}` und `results[0].errors[0]` = „refused, result would not parse". | `_apply_refactor_changes` kehrt bei `dry_run` in Zeile 192 **vor** dem Kandidatenbau zurück; in `migration.py` hängt der ganze Gate-Block im `if not dry_run:` (441). | Kandidat auch im Dry-Run bauen (`candidate = "\n".join(lines_out)`), `syntax_problem` darauf laufen lassen und bei Fehler im Dry-Run `status: error` + Grund liefern; `migration` analog `_gate_bytes` vor der `dry_run`-Weiche berechnen. |
| **R44-A5** | `tools/pattern.py:203-212` | `refactor` mit **verschachtelten** Treffern (`foo(foo(1))`) wendet nur den äußeren an, meldet aber `match_count: 2`, `applied: true` und listet beide Changes. Die innere Ersetzung verschwindet still. | `p08` Fall 4: `x = foo(foo(1))`, Pattern `foo($A)`, Rewrite `bar($A)` → Datei `x = bar(foo(1))\n`, `{"match_count":2,"applied":true,"changes":[{"original":"foo(foo(1))","replacement":"bar(foo(1))"},{"original":"foo(1)","replacement":"bar(1)"}]}`. Trace: innerer Treffer zuerst (Spalte 8) → `x = foo(bar(1))`; danach überschreibt der äußere `lines_out[sr:er+1] = [first + last]` die ganze Zeile und wirft die innere Änderung weg. | Rückwärts-Splice mit `lines_out[sr:er+1] = [first+last]` (Zeile 210-212) ersetzt den gesamten Bereich — eine Änderung innerhalb dieses Bereichs ist danach weg. Kein Hinweis, kein `applied_count`. | Verschachtelte Treffer vor dem Anwenden verwerfen (`if a.range in b.range: skip`) und das im Payload nennen (`skipped_nested: n`), oder nach dem äußeren Treffer neu parsen und den Rest nachziehen. Mindestens `applied_count` separat melden. |
| **R44-A6** | `tools/batch.py:118-190` (`_ast_grep_scan`) | `batch_refactor` auf einer **latin-1**-Datei findet 0 Treffer und meldet `status: ok, files_scanned: 1, total_matches: 0` — nicht von „Muster kommt nicht vor" zu unterscheiden. `refactor` und `migration` bearbeiten dieselbe Datei korrekt. | `p07` Fall 7: `# -*- coding: latin-1 -*-\ndef größe(x):\n    return x\n`, Pattern `return $A` → `{"status":"ok","files_scanned":1,"files_changed":0,"total_matches":0,"changes":[]}`, Datei unverändert. Kontrolle: `refactor` (Fall 3) → `return x * 2` geschrieben, `encoding: latin-1`, `compile: OK`; `migration` (Fall 6) → dito. Bei UTF-16 meldet batch dagegen korrekt `skipped_files` (`p12` Fall 4) — die Lücke ist spezifisch „vom CLI lesbar, aber nicht parsebar". | Der CLI-Pfad liest Dateien als UTF-8; ast-grep parst die Datei nicht, gibt rc 0 und einen leeren JSON-Trefferbaum zurück. `_ast_grep_scan` wertet nur `returncode` aus, nicht `stderr`/die Dateiliste gegen die Kandidaten. | Nach dem Scan die Kandidatenliste gegen die von ast-grep tatsächlich geparsten Dateien diff'en und alles, was fehlt, als `skipped_files[{file, reason:"not parseable as UTF-8"}]` melden (Mechanik existiert schon: `_probe_candidate_files`, `batch.py:1086`); alternativ bei `used_ast_grep` zusätzlich pro Datei `syntax_problem(orig)` prüfen und unparsebare Dateien laut melden. |

---

## P3

| ID | Datei:Zeile | Symptom | Messung | Vermutete Ursache | Fix-Skizze |
|---|---|---|---|---|---|
| **R44-A7** | `tools/ast_edit_tools/replace_body.py:226`, `274-279` | Der `diff` im Dry-Run ist **kein gültiger Diff**: die entfernte Zeile hat keinen Zeilenumbruch, die hinzugefügte klebt daran. `would_write` ist korrekt. | `p01` A / `p05` Fall 1: `diff` = `… @@ -1,2 +1,2 @@\n def f(x):\n-    return x+    return x * 2\n`. Ursache: `old_text` = `source_bytes[start:end]` endet **vor** dem Zeilenumbruch, `_new_slice` endet mit `\n`. | `splitlines(keepends=True)` auf zwei unterschiedlich terminierten Fragmenten. | Beide Fragmente vor dem Diff auf „mit Umbruch" normalisieren (`old_text + nl`), Diff über `nl`-identische Fragmente bilden. |
| **R44-A8** | `tools/ast_edit_tools/replace_body.py:185` | `replace_body` schaltet auf CRLF, sobald **irgendwo** ein CRLF steht — `insert`/`safe_delete` nutzen dagegen das dominante Zeilenende (`base.py:262-270`). Eine überwiegend LF-Datei wird dadurch weiter gemischt. | `p13` Fall 1: Datei mit 8 LF + 1 CRLF (`# gemischt\r\n`), `replace_body` auf `c` → CRLF **1 → 4**, LF 9 → 6; dieselbe Datei mit `insert_before` bleibt bei CRLF 1 / LF 11. | `_newline = "\r\n" if b"\r\n" in source_bytes else "\n"` statt `_detect_newline(source_bytes)`. | `_detect_newline` benutzen (eine Quelle der Wahrheit), `replace_body` auf dieselbe Funktion wie `insert`/`safe_delete` umstellen. |
| **R44-A9** | `tools/ast_edit_tools/safe_delete.py:131-146` vs. `156` | Der Dry-Run nennt nur die `def`-Zeilen, gelöscht werden aber auch Kommentarzeile und Dekorator (Span-Erweiterung). | `p05` Fall 5: Datei `# K\n@staticmethod\ndef b():\n    return 2\n`, `symbol=b`, Dry-Run `"line": 3, "end_line": 4`, `"message": "Would delete function 'b' (lines 3-4)"` — der Apply löscht Zeilen 1-4. | Dry-Run nutzt `symbol_info["start_line"]`/`end_line`, der Apply `_expand_symbol_span(source, start_byte)`. | Im Dry-Run dieselbe Spanne berechnen und Zeilen aus `span_start` ableiten (plus `decorators_removed: n`). |
| **R44-A10** | `tools/ast_edit_tools/insert.py:218-226` (Vertragstext in `208-211`) | `insert_after` setzt den Block **ohne** Leerzeile hinter das Symbol; bei zwei Top-Level-`def` stehen sie ohne Trennung direkt untereinander. Der Kommentar in `208-211` behauptet „Der Block bekommt genau eine Leerzeile davor", der Code in `221` sagt „folgt direkt". | `p03` C2: `def erst():\n    return 1\ndef letzt():\n    return 2\n`; `p13` Fall 4 (zweimal `insert_after`) → beide `def` ohne Leerzeile. `p15` `insert_after` in der Klasse: `return 2\n    def y_neu(self):`. | Widersprüchliche Kommentare; umgesetzt ist „kein Umbruch davor". | Entweder Code an den Vertrag anpassen (`nl*2` vor dem Block) oder den Kommentar korrigieren; PEP8/ruff würde bei Modul-Ebene zwei Leerzeilen erwarten. |
| **R44-A11** | `tools/batch.py` (Changes-Builder im CLI-Zweig) | Der Dry-Run von `batch_refactor` zeigt im Feld `new` das **Rewrite-Template** (`bar($A * 2)`), nicht das Ergebnis; `new_is_template: true` + Hinweis sind gesetzt. | `p05` Fall 8: `{"old":"foo(1)","new":"bar($A * 2)","new_is_template":true,"hint":"ast-grep lieferte den neuen Text nicht zurueck; 'new' zeigt das Rewrite-Template, nicht das Ergebnis."}`, nach dem Apply steht `bar(1 * 2)` in der Datei. | ast-grep-CLI mit `--update-all` liefert keinen Ersatztext zurück (Kommentar `batch.py:230-236`). | Im Dry-Run den Kandidaten via `ast_grep_py` (Python-Binding, ist installiert) berechnen und pro Change den echten Text zeigen — oder das Feld klar `rewrite_template` nennen, damit niemand es für das Ergebnis hält. |
| **R44-A12** | `tools/pattern.py:219-220` + `_write_gate.py:65-71` | `refactor` auf einer **UTF-16**-Datei verweigert mit falschem Grund („source code string cannot contain null bytes"), während `replace_body`/`insert`/`safe_delete` sauber „Editing utf-16 files is not supported" melden. | `p12` Fall 3: `{"status":"error","error":"Refused, result would not parse (SyntaxError at line None: source code string cannot contain null bytes). The rewrite would have produced broken code in …"}` — Datei unverändert. | `syntax_problem` dekodiert nur `utf-8-sig` → `latin-1`; UTF-16-Bytes werden als latin-1 gelesen (Nullbytes) → SyntaxError. Der Refactor-Pfad selbst könnte UTF-16 korrekt schreiben (er schneidet keine Bytes, er kodiert den ganzen Text neu). | In `refactor`/`migration` dieselbe Vorprüfung wie in `base._edit_encoding_problem` fahren (`check_edit_encoding(detect_encoding(...))`) und ablehnen — oder `syntax_problem` die Datei-Kodierung mitgeben (`detect_encoding(content)`) statt zu raten. |
| **R44-A13** | `_offsets.py:266-271`, `300` | Eine `0444`-Datei wird **stillschweigend überschrieben** (Modus bleibt 0444, kein Hinweis). | `p06` Fall 1: `chmod 0444`, `replace_body` → `{"status":"ok","success":true}`, Inhalt geändert, `mode_after: 0o444`, `compile: OK`; Fall 2 (`insert_before`) identisch. | `os.replace` auf die Zieldatei ist erlaubt, wenn das **Verzeichnis** schreibbar ist; `write_source` prüft keine Schreibrechte der Datei. | Entweder 0444 als Vertrag dokumentieren (so gewollt laut `replace_body.py:301-303`) oder bei `not os.access(target, os.W_OK)` eine Warnung/`readonly: true` ins Payload setzen. |
| **R44-A14** | `tools/batch.py:118-190`, `tools/migration.py:346-362` | Eine **Symlink**-Datei im Baum wird von `batch_refactor` und `migration` ohne Meldung übergangen: `total_matches: 0`, `status: ok`, `skipped_symlinks: []`. | `p10` 5b: `lsym/l.py -> ../real.py`, `batch_refactor` → `{"status":"ok","files_scanned":1,"total_matches":0,"files_changed":0}`, `real.py` unverändert. 5c: `migration` → `{"status":"ok","total_matches":0,"skipped_symlinks":[]}`. Ursache der leeren Liste: `_rule_globs("", None, dir)` liefert für ein Verzeichnis, das nur einen Symlink enthält, `[]` (`p11`), die Datei wird also nie eingesammelt — die Skip-Meldung in `migration.py:360` greift nur für Glob-Treffer auf Symlinks. | Symlinks werden bewusst nicht beschrieben (richtig), aber der Report unterscheidet „übersprungen" nicht von „kein Treffer". Batch: ast-grep-CLI folgt dem Symlink nicht. | Symlink-Kandidaten vor dem Lauf einsammeln (`rglob` + `is_symlink`) und als `skipped_symlinks` melden; `_rule_globs` soll auch symlink-only-Verzeichnisse erkennen (Sprache aus dem Link-Namen ableiten). |
| **R44-A15** | `tools/ast_edit_tools/base.py:339-352` (`_splice_out`) | Nach `safe_delete`/`move` bleiben statt zwei Leerzeilen zwischen Top-Level-Definitionen nur eine (PEP8-Verstoß, kosmetisch). | `p03` A4: vorher `def a()…\n\n\ndef c()` (2 Leerzeilen), nachher `def a():…\n\ndef c():` (1). A6-Quelle ebenso. | `before.rstrip(b"\r\n") + nl*2 + after` normalisiert hart auf eine Leerzeile. | Anzahl der Leerzeilen vor dem Symbol merken und beim Zusammensetzen erhalten (mind. 2 bei Modul-Ebene). |
| **R44-A16** | `tools/migration.py:26`, `34-57` (`_expand_rewrite`) | `migration` kann **kein literales `$`** ausdrücken: `\$HOME` wird von `_META_SINGLE` als Platzhalter gelesen → „Metavariable $HOME kommt im Treffer nicht vor". `refactor` kennt den `\$`-Escape seit R43-W4-P2-01 (`pattern.py:45-55`, `95-99`). | `p16b` Fall 1: Regel `pattern: shell("HOME_DIR")`, `rewrite: env("\$HOME")` auf `m.js` → `{"status":"partial","total_matches":0,"rule_error_count":1}` + `results[0].errors[0]` = „m.js: rewrite failed: Metavariable $HOME kommt im Treffer nicht vor"; Datei unverändert. | Kein Escape-Vertrag im Migration-Rewrite (`_META_SINGLE` ohne Lookbehind auf `\`); `refactor` hat ihn. | `_protect_escaped_dollars`/`_unescape` aus `pattern.py` wiederverwenden, `\$` vor `_META_SINGLE.sub` schützen. |
| **R44-A17** | `tools/ast_edit_tools/_backup.py:40-62` | Ein fehlgeschlagenes `.bak` bricht den ganzen Schreibvorgang ab und meldet nur den Backup-Grund — bei einem nicht schreibbaren **Verzeichnis** heißt das „Cannot create backup: Permission denied", obwohl der eigentliche Grund das Verzeichnis ist. `write_source(backup=True)` behandelt einen Backup-Fehler dagegen bewusst als nicht-fatal (`_offsets.py:328-337`). | `p06` Fall 9: `chmod 0555` auf das Verzeichnis, `replace_body` → `{"status":"error","error":"Cannot create backup: [Errno 13] Permission denied: '…/nodir/x.py.bak'"}`; Datei unverändert (korrekt), Meldung irreführend. | Zwei verschiedene Backup-Semantiken in derselben Familie (`_backup.create_backup` = Pflicht, `_offsets.backup_file` = Kür). | Eine Semantik wählen (Backup = Kür, Schreibfehler entscheidet) und die Fehlermeldung um beide Aspekte ergänzen (`write failed: <errno> (backup also failed: …)`). |
| **R44-A18** | `tools/ast_edit_tools/replace_body.py:219-224` | `include_decorators=True` + `new_body` mit **einem** `@` ersetzt die **gesamte** Dekorator-Spanne: ein zweiter Dekorator (`@staticmethod`) verschwindet still. | `p03` A1: Datei mit `@functools.lru_cache` + `@staticmethod`, `new_body` mit nur `@functools.lru_cache` → Datei enthält nur noch `@functools.lru_cache`, `deco_count: 1`, `status: ok`. A2 (new_body ohne `@`) lässt beide stehen — korrekt. | Der Zweig ist Vertrag: „Dekoratoren nur ersetzen, wenn der neue Text selbst welche mitbringt" — aber er ersetzt dann *alle*, nicht nur die genannten. | Beim Ersetzen die Anzahl alter vs. neuer `@`-Zeilen vergleichen und bei Verlust `warning`/`dropped_decorators: ["@staticmethod"]` ins Payload setzen. |
| **R44-A19** | `tools/pattern.py:58-72` (`_ast_grep_rewrite`) + `99` | Der in R43-W4-P2-01 eingeführte `\$`-Escape ist **halb verdrahtet**: `_protect_escaped_dollars` läuft nur in `_rewrite_placeholder_problem`, nicht im Schreibpfad — `_unescape_dollars` findet dort keinen Platzhalter und tut nichts. Ergebnis: `refactor` schreibt `\$` **wörtlich** in die Datei statt eines literalen `$`. Damit gibt es überhaupt keinen Weg, mit `refactor` ein `$` zu erzeugen (ohne `\` wird der Platzhalter abgelehnt). | `p16b` Fall 2: `rewrite = 'env("' + chr(92) + '$HOME")'` (genau ein Backslash), Pattern `shell($A)` → `{"status":"ok","applied":true,"replacement":"env(\"\\\\$HOME\")"}`, Datei = `const a = env("\$HOME");` — der Backslash steht noch drin (in JS harmlos, in Python ein Wert der Länge 2: `\$` statt `$`). | `_ast_grep_rewrite` (58) ruft nur `_unescape_dollars` am Ende; das Gegenstück `_protect_escaped_dollars` fehlt am Anfang. | In `_ast_grep_rewrite` zuerst `result = _protect_escaped_dollars(rewrite_template)` und am Ende `_unescape_dollars(result)`; Test: Rewrite `\$HOME` → Datei enthält `$HOME`. |

---

## BELEGT GRÜN (gemessen, hält)

| Achse | Messung | Ergebnis |
|---|---|---|
| **latin-1 + PEP-263-Cookie** | `# -*- coding: latin-1 -*-`, `def größe`, `replace_body`/`insert_before`/`refactor`/`migration` | Byte-genau: `encoding: latin-1` vorher/nachher (`detect_encoding`), Umlaute als `\xf6\xdf` erhalten, **kein** UTF-8-Mojibake, `compile: OK`, Dateigröße unverändert (`p01` A, `p07` 3/6). |
| **UTF-8-BOM** | `replace_body`, `insert_before` (Symbol in Zeile 1), `refactor` (Treffer in Zeile 1), `rename` | `BOM-count: 1`, Datei beginnt mit BOM, **kein** zweites BOM in der Mitte, `compile: OK` (`p01` B/D, `p08` 5, `p09` 3). |
| **UTF-8 mit Umlauten** | `replace_body` | Byte-identische Umgebung, `encoding: utf-8`, `compile: OK` (`p01` C). |
| **Nicht darstellbares Zeichen** | `new_body` mit `€` in latin-1-Datei | Klare Absage: „new_body cannot be encoded as latin-1 … Nothing was written." Datei unverändert (`p01` E); `refactor` analog „Failed to apply: 'latin-1' codec can't encode …" (`p07` 5). |
| **UTF-16** | `replace_body`/`insert_before`/`safe_delete` | „Editing utf-16 files is not supported: byte offsets depend on the BOM …" — Datei unverändert (`p12` 1/2). |
| **CRLF** | `replace_body`, `insert_before`, `insert_after`, `safe_delete`, `move` (Quelle+Ziel), `refactor` (mehrzeiliger Rewrite), `migration`, `batch_refactor`, `rename` | Danach `crlf: n, lf: 0` — **kein** gemischtes Zeilenende, `compile: OK` (`p02` 1-8, `p09` 3). |
| **Dekoratoren/Kommentare** | `insert_before` über `@lru_cache`+`@staticmethod` bzw. über `# Wichtig` | Einschub landet **über** Dekorator und Kommentar; Reihenfolge `def frisch → @lru_cache → @staticmethod → def gecacht` (`p03` A3/A5). |
| **Dekorator-Erhalt** | `replace_body` mit `new_body` ohne `@`, `include_decorators=True` | Beide Dekoratoren bleiben stehen (`p03` A2). |
| **`move` mit Dekorator+Kommentar** | `move` `b` mit `# Wichtig` + `@staticmethod` | Ziel enthält Kommentar+Dekorator+Def, Quelle verliert alle drei, beide Dateien `compile: OK` (`p03` A6). |
| **Methoden-Einrückung (flaches `code`)** | `insert_before`/`insert_after` auf `K/n` mit Code ab Spalte 0 | Korrekt auf 4 Spalten, `indent: 4`, Datei parst (`p15`). |
| **Methoden-`replace_body` mit flachem Rumpf** | `symbol=K/n`, `new_body="def n(self):\n    return 42\n"` | R41-A7-Rettung greift: Methode bleibt in der Klasse, `compile: OK` (`p03` B3). |
| **Erstes Symbol (Zeile 1)** | `insert_before` auf die erste Definition einer Datei ohne Docstring | Korrekt davor, keine Leerzeile am Dateianfang, `compile: OK` (`p03` C1). |
| **Shebang + Coding-Cookie** | `insert_before` auf das erste Symbol | Einschub **nach** `#!/usr/bin/env python3` und `# -*- coding: utf-8 -*-` (`p10` 6). |
| **Modul-Docstring + Kommentar** | `insert_before` | Einschub zwischen Docstring und dem Kommentar des Symbols — der Kommentar bleibt beim Symbol (`p10` 7). |
| **Dateiende** | `insert_after` auf das letzte Symbol, mit und ohne Schluss-Umbruch | Genau ein Schluss-Umbruch, kein Dreifach-Umbruch, `compile: OK` (`p03` C2/C3). |
| **`newline=False`** | `insert_before` mit `code="import os"`, `newline=False` | Gate fängt das Zusammenkleben ab: „Refused, result would not parse (SyntaxError at line 1)" — Datei unverändert (`p13` 2). |
| **0444** | s. P3-A13 | Schreibvorgang gelingt, **Modus bleibt 0444** (`p06` 1/2). |
| **Symlink als `path`** | `replace_body`, `insert_before`, `safe_delete`, `refactor`, `move`-Ziel, `rename` | Alle: „Write denied: '…' is a symlink to '…'. Pass the target path itself." Link bleibt Link, Ziel unverändert (`p06` 3/4, `p10` 5). |
| **`source == target`** | `move` mit identischem Pfad und mit `./`-Schreibweise | „source and target are the same file — moving a symbol within its own file is not supported", Datei unverändert (`p06` 5/5b). |
| **Verzeichnis als `path`** | `replace_body`/`insert_before`/`safe_delete`/`move`-Ziel | „Not a file: …" (`p06` 6, `p10` 3). |
| **Fehlende Datei** | `replace_body`, `move`-Ziel | „File not found"/"Target file not found", nichts wird angelegt (`p06` 7, `p10` 2). |
| **Hardlink** | `replace_body` auf `hl_a.py` (2 Links) | Warnung im Log („has 2 hard links"), `a` neu, `b` behält alten Inhalt — dokumentiert statt still (`p06` 8). |
| **Keine `.bak`-Reste** | alle AST-Ops nach Erfolg | `.bak`-Liste leer (`p06` 10). |
| **Syntax-Gate Python, eine Datei** | `refactor` mit `return $A +` | „Refused, result would not parse (SyntaxError at line 2) … nothing was written"; Datei byte-identisch (`p04` G1). |
| **Syntax-Gate, Verzeichnis** | `refactor` über 4 Dateien, kaputter Rewrite | `status: partial`, `files_changed: 0`, `errors: 3`, **alle** Dateien byte-identisch (`p04` G2). |
| **Gate + Rollback in `batch`** | 3 Dateien, kaputter Rewrite | `files_restored: 3`, alle `compile: OK`, Snapshot-Rollback wirkt (`p04` G3). |
| **Gate in `migration`** | 3 Dateien, kaputter Rewrite | `file_errors: 3`, `results[].errors` mit Grund, alle Dateien unverändert (`p04` G4). |
| **Gate in `replace_body`/`insert_*`** | `new_body`/`code` kaputt | Alle drei „Refused, result would not parse", Datei unverändert (`p04` G5). |
| **Gate für TS/JS** | `refactor` `.ts`, `batch` `.js` mit `return $A +` | „Refused …(parse error near line 2)" bzw. `files_restored: 1` — das Gate greift auch für Nicht-Python (`p04` G6/G7). |
| **Gemischter Erfolg** | `batch` über 2 gute + 1 vorher kaputte Datei | Nur die 2 veränderten werden zurückgenommen, die vorher kaputte bleibt unangetastet, `status: partial` (`p04` G8). `refactor` analog: gute Datei verweigert, kaputte unberührt (`G9`). |
| **`move`-Gate + Kollision** | Methode in Modul-Ziel; gleicher Name im Ziel | Beides verweigert („Source: Refused … expected an indented block", „already defines 'b'"), nichts geschrieben (`p10` 1). |
| **Dry-Run-Parität `replace_body`** | `would_write` vs. Datei nach Apply | **identisch** (String-Gleichheit), `validated: true` (`p05` 1). |
| **Dry-Run-Parität `insert_*`** | `insertion` vs. Datei | `insertion` kommt byte-genau in der Zieldatei vor (`p05` 2/3). |
| **Dry-Run-Parität `move`** | `diff` vs. beide Dateien nach Apply | Diff-Zeilen == tatsächliche Änderung (`p10` 4). |
| **Dry-Run-Parität `refactor`** | `changes[].replacement` vs. Datei | `bar(1 * 2)` / `bar(2 * 2)` wortgleich in der Datei (`p05` 7). |
| **Idempotenz `replace_body`** | zweimal dasselbe `new_body` | SHA nach 1. und 2. Apply identisch, kein Leerzeilen-Wachstum (`p13` 3). |
| **`rename` (pylsp)** | 1 Datei, 2 Dateien (`eins.py`→`zwei.py`), CRLF+BOM | Beide Vorkommen umbenannt, Import-Referenz mitgezogen, `compile: OK`, CRLF+BOM erhalten, `status: ok` (`p09` 1-3). |
| **`format` (ruff-CLI)** | unformatiertes Python | `applied: true`, Datei `def f(a, b):\n    return a + b\n`, Backup **außerhalb** des Repos (`…/_backups/…-fmt.py`), keine `.bak` im Baum (`p09` 4). |
| **Nicht-ASCII vor dem Treffer** | `s = "größe"; foo(1)` in `.py` und `.ts`, ebenso `batch` | Treffer korrekt ersetzt (`bar(1)`), Datei parst (`p08` 1/6/7). |
| **Zwei Treffer auf einer Zeile** | `x = foo(1) + foo(2)` | `x = bar(1) + bar(2)` — Rückwärts-Splice hält die Spalten (`p08` 3). |
| **Mehrzeiliger Treffer** | `foo(a,\n b)` | Korrekt ersetzt, `compile: OK` (`p08` 8). |
| **`op=action`** | Datei ohne Diagnostik | `{"status":"ok","found":false,…}` — schreibt nichts, wenn es nichts zu tun gibt (`p12` 5b). |

## WIDERLEGT (Verdacht aus dem Code-Lesen, durch Messung entkräftet)

| Verdacht | Messung | Ergebnis |
|---|---|---|
| ast-grep-Spalten sind Byte-Offsets → Nicht-ASCII vor dem Treffer zerschneidet die Zeile (`pattern.py:137/144/210`) | `s = "größe"; foo(1)` (ö/ß = 2 Byte) in py + ts, `refactor` und `batch` | Kein Fehler: `bar(1)` korrekt, BOM/Zeile 1 ebenfalls sauber. Die Spalten von `ast_grep_py` sind hier zeichenbasiert. |
| Zwei Treffer auf einer Zeile verschieben die Spalten des zweiten | s. o. `foo(1) + foo(2)` | Korrekt (absteigend sortiert). |
| `op=create` existiert als Schreib-Op | `code_edit op=create` | „unknown op 'create'"; Katalog hat kein `code_create`. Ops: refactor, batch_refactor, rename, replace_body, insert_before, insert_after, move, safe_delete, format, action, migration. |
| `move` schreibt ungeprüft (kein Gate) | Code-Read `move.py:327-332` + Messung Methode→Modul | `_parse_check` für **Quelle und Ziel**, Namenskollision im Ziel, Rollback bei Teilfehler — alles vorhanden und wirksam. |
| Mehrzeiliger CRLF-Rewrite mischt Zeilenenden (R41-A8 nur halb gefixt) | `refactor` mit `bar(\n    $A,\n)` auf CRLF | `crlf: 6, lf: 0` — sauber. |
| `batch_refactor` rollt bei kaputtem Rewrite nicht zurück | 3 Dateien, `return $A +` | `files_restored: 3`, alle Dateien byte-identisch. |
| `dry_run` von `replace_body` zeigt einen anderen Text als der Apply | `would_write` vs. Datei | Identisch; nur das `diff`-*Rendering* ist kaputt (P3-A7). |
| Ein Symlink wird beim Schreiben durch `os.replace` ersetzt und das Ziel behält den alten Inhalt (R39-P2-07 nur im LSP-Pfad gefixt) | Alle AST-Ops + `move`-Ziel + `rename` auf Symlink | Überall abgelehnt, Link bleibt Link, Ziel unverändert. |
| `0444` blockiert den Schreibvorgang (Erwartung aus `replace_body.py:301-303`) | `chmod 0444` + drei Ops | Blockiert nicht — Modus bleibt erhalten. (Die *Gegen*-Erwartung „read-only wird respektiert" ist damit ebenfalls widerlegt → P3-A13.) |
| `migration` schreibt bei latin-1 Mojibake (R10-1-Klasse) | `# -*- coding: latin-1 -*-` + `def größe` | Byte-genau latin-1, kein Mojibake, `commit_edits` + `write_source(encoding)` korrekt. |
| Der `\$`-Escape aus R43-W4-P2-01 wandelt `\$` in ein literales `$` | `refactor` mit `rewrite='env("\$HOME")'` auf `m.js` | **Widerlegt** — der Backslash bleibt in der Datei (`env("\$HOME")`). Das ist Befund **R44-A19**, nicht Grün. |

## Nicht messbar / offen

- `op=action` (LSP-Code-Action) **mit** anwendbaren Aktionen: ohne passende Diagnose im Fixture
  nicht auslösbar; im gemessenen Fall `found: false`, kein Schreibpfad berührt.
- `rename` über Dateien mit unterschiedlicher Kodierung (Quelle latin-1, Ziel utf-8): nicht
  gemessen (pylsp liefert UTF-16-Spalten, der Pfad rechnet sie um — Code-Read plausibel).
- `format` über einen LSP-Formatter (statt ruff-CLI-Fallback): in diesem Environment greift der
  Fallback (`method: cli_fallback`), der LSP-Zweig (`tools_handler.py:1166/1306`) blieb ungemessen.
