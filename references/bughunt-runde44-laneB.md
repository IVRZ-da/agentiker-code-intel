# Bughunt Runde 44 — Lane B: Audit der R43-Fixwellen 1–4 und ihrer Rückfallpfade

Repo: `/home/jo/dev/plugins/code_intel` · `0.6.118` · HEAD `26c3d13` · Worktree: keine Änderungen an
Code, nur untracked Berichte (`references/bughunt-runde44-*`).
Methode: `git diff v0.6.114..HEAD` (46 Dateien, +2332/−222) → je Fix den deklarierten Ort gelesen →
im Frischprozess gemessen (`env -u PYTHONPATH … PYTHONPATH=/home/jo/dev/plugins`, Interpreter 3.13.5,
`code_intel.__file__ = /home/jo/dev/plugins/code_intel/__init__.py`, Katalog 49 Ops) →
Gegenprobe unter einer Bedingung, die der jeweilige Fix-Test **nicht** abdeckt.
Rohlogs: `~/.hermes/cache/scratch/r44-code-intel/laneB/log_*.txt` (25 Probeskripte, Aufruf `bash hb.sh p<N>_<name>`).

---

## 1. Audit-Tabelle (alle Punkte der vier Wellen)

| # | Fix (Welle) | deklarierter Ort | hält? |
|---|---|---|---|
| 1 | Platzhalter-Guard prüft die **Form** (`$$$BODY` im Pattern, `$BODY` im Rewrite) — W1 | `tools/pattern.py:86-128` (`declared_single` :92) | **hält** (4 Formvarianten + 2 verschachtelte Fälle, Datei unverändert) |
| 2 | FIFO-Guard in `code_explain` — W1 | `tools/explain_extractor.py:41-47` | **hält** (FIFO, /dev/zero, /dev/null, chmod 000, Verzeichnis → sofort `not_regular`/`Permission denied`, 0 s) |
| 3 | Syntax-Gate `_write_gate.syntax_problem` für `code_refactor` — W1 | `tools/pattern.py:217-228` | **hält** (py `SyntaxError`, ts `parse error near line 2`, Datei-SHA unverändert) |
| 4 | Syntax-Gate + Snapshot-Rollback für `code_batch_refactor` — W1 | `tools/batch.py:955-999` (Gate), `:896` (Snapshot) | **hält nur für den ast-grep-Zweig**; der Text-Fallback schreibt ungeprüft → **R44-B1 (P1)** |
| 5 | Syntax-Gate für `code_migration` — W1 | `tools/migration.py:448-462` | **hält** (`status partial`, `file_errors 2`, 0 Dateien geschrieben, Grund je Datei in `results[].errors`) |
| 6 | `include_decorators` wirkt — W1 | `tools/ast_edit_tools/replace_body.py:133-316` | **hält** für die vier Kombinationen; Löscht aber einen Kommentar *zwischen* Dekoratoren → **R44-B9 (P3)** |
| 7 | BOM-Insertion an erster/letzter Symbolposition — W1 | `tools/ast_edit_tools/base.py` `_expand_symbol_span` | **hält** (erste, letzte, mittlere Position: genau 1 BOM, Datei kompiliert; UTF-16 wird verweigert) |
| 8 | rename-Gegenprobe filtert Modulnamen im Import — W1 | `lsp/tools_handler.py:711-728`, Aufruf `:694-700` | **hält nur für `from alpha import X`** → **R44-B2 (P2)** |
| 9 | `rule_error_count` zählt nicht doppelt — W1 | `tools/migration.py:404-437` | **hält** (`errors 0` + `file_errors 2` getrennt, kein 2×-Zähler) |
| 10 | `line`-Bereich zentral im Dispatcher — W2 | `_guards.py:73` (`_line_range_problem`), Ausnahme `_LINE_ZERO_OK` `:25` | **hält** — 12 flache Ops + 3 Gruppen (`code_search`/`code_graph`/`code_lsp`) lehnen 100000/0/−3 mit dem Guard ab; `code_edit` liest `line` nicht (`ignored_fields`), `code_git_blame` ist dokumentierte Ausnahme, `code_meta`/`code_review` scheitern vorher am Op-/Pfadvertrag |
| 11 | `unused_finder timeout<0` ist Aufruferfehler — W2 | `tools/unused.py` | **hält** (`timeout must be >= 0 (got -5)`), `timeout 0` = ok |
| 12 | `.mjs/.cjs/.mts/.cts/.pyi` im functions-Walker — W2 | `tools/unused.py:670-671` | **hält** (alle 5 Endungen: `scan_files.functions=1`, `deadTwo` gefunden) |
| 13 | batch-Envelope mit Status je Eintrag — W2 | `namespaces.py:869-886` | **hält** (mixed → `partial` „3 of 4"; alle Fehler → `error` „all 2 sub-ops failed") |
| 14 | `$1`/Regex erzwingt den Text-Fallback — W2 | `tools/batch.py:850-857` | Routing **hält**, führt aber in den ungeprüften Pfad → Teil von **R44-B1** |
| 15 | `symbol_count` = gelieferte Liste — W2 | `tools/symbols_extractor.py` / `namespaces.py` | **hält** (`max_results=10` → `symbol_count 10`, `len 10`, `truncated.dropped 110 of 120`) |
| 16 | `files_scanned` zählt auch Dateien ohne Treffer — W2 | `tools/search_extractor.py:548-556` | **hält** (60 Dateien mit 0 Treffern → `files_scanned 60`); aber früher Stopp am Trefferdeckel bleibt unmarkiert → **R44-B7 (P3)** |
| 17 | leere LSP-Antwort ist `ok`, nicht `error` — W2 | `lsp/extra/completion.py:99-120` | **hält für den Leerfall**, unterscheidet aber nicht „keine Antwort" → **R44-B3 (P2)** |
| 18 | dito `folding_range` — W2 | `lsp/extra/completion.py:455-477` | wie #17 (AST-Fallback läuft vorher, daher geringere Wirkung) |
| 19 | `security_scan severity` geprüft — W4 | `tools/security.py:488-495` | **hält** (`unknown severity 'bogus' — use one of …`) |
| 20 | `metrics depth<0` — W4 | `tools/metrics.py:186-191` | **hält** |
| 21 | `pr_impact max_files<1` — W4 | `tools/impact.py:715-719` | **hält** (0 und −1 → Fehler) |
| 22 | `git_blame limit=0` = unbegrenzt — W4 | `tools/blame.py:163-166` | **teilweise**: 0 → 200 Zeilen laut Vertrag, der 200er-Deckel auf einer 480-Zeilen-Datei wird nicht gemeldet → **R44-B8 (P3)** |
| 23 | impact-Text-Fallback ab Projektwurzel — W4 | `tools/impact.py:112-144` | **hält** (Aufrufer in `tests/` wird gefunden); `_capped` wird verworfen → **R44-B13 (P3)** |
| 24 | Sammelminimum `collect_floor` — W3 | `scripts/collect_floor.py`, `.collect_minimum=5095` | **hält** (5095→rc0, 5084→rc1 mit „11 Tests fehlen", 5200→rc0) |
| 25 | 105 Integrationstests grün — W3 | `pytest -m integration` | **105 passed in 15.51 s** — aber sie erreichen den Schreibpfad zu 0 % → **R44-B14 (P2)** |
| 26 | dry-run-Parität `batch_refactor` (`new` = Template) — W4 | `tools/batch.py:1050-1070` | **hält** (`new: 'return $A + 7'`, `new_is_template: true`) |
| 27 | dry-run-Parität `insert_*` (`insertion`, Gate vor Dry-Run) — W4 | `tools/ast_edit_tools/insert.py:234-253` | **hält** (`insertion` = geschriebener Block, `raw_code`) |
| 28 | `insert_after` hängt am Dateiende 2 Umbrüche an — W4 | `insert.py:218-226` | **hält** (1 Schlussumbruch, mit und ohne Schlussumbruch im Original) |
| 29 | Rename-Preview/Move-Diff mit erkannter Kodierung — W4 | `lsp/tools_handler.py`, `tools/ast_edit_tools/move.py` | **nicht gemessen** (kein latin-1-Rename-E2E); Nebenbefund: der Diff trennt Zeilen falsch → **R44-B10 (P3)** |
| 30 | `\$` erzeugt ein wörtliches Dollar — W4 | `tools/pattern.py:45-55,95-99`; `tools/batch.py:856` | **hält nicht** → **R44-B4 (P2)** |
| 31 | `code_migration` Mehrsprachigkeit je Datei — W4 | `tools/migration.py:123-173, 379-395` | **hält** für py/js/ts/go; Endungen außerhalb `_EXT_TO_LANG` fallen still heraus → **R44-B11 (P3)** |
| 32 | `cap_output`-Label `<root>{}` — W4 | `_limits.py:141-145` | **hält im Code**, im Messaufbau nicht getriggert (kein `{}`-Label in 5 Limitstufen) |

---

## 2. Befunde

### R44-B1 — P1: `code_batch_refactor` schreibt im Text-Fallback kaputten Code und meldet `status ok`
`tools/batch.py:1094-1127` (Fallback-Apply) gegen das Gate in `:955-999` (nur ast-grep-Zweig).

Symptom: Ein Rewrite ohne ast-grep-Beteiligung — `$1`-Rückreferenz, `\$`-Escape, fehlendes ast-grep,
ast-grep-Fehler — schreibt `new_text` aus dem Kindprozess direkt per `write_source`; keine Parse-Prüfung,
kein Snapshot, kein Rollback.

Messung (`log_p5.txt` E, `fx5`):
```
code_batch_refactor(pattern='return (\w+) \+ 1', rewrite='return $1 +', dry_run=False)
-> status ok, files_changed 3, total_matches 3, errors ''
   a.py/b.py/c.py danach: 'def f1(x):\n    return x +\n'   (= SyntaxError, nicht mehr kompilierbar)
```
Der ast-grep-Zweig mit identischem kaputtem Rewrite verhält sich korrekt (`partial`, `files_restored 3`,
Bytes identisch) — der Unterschied ist allein der Pfad.
Verschärfend: die Absage des Platzhalter-Guards empfiehlt selbst diesen Pfad
(„Nutze … code_batch_refactor (Regex + $1)", `tools/pattern.py:109-114`) — also genau den ungeprüften.

Ursache: das Gate wurde an `_ast_grep_apply` gehängt, nicht an den Write. `pres_state/pre_bytes` werden
nur im `if sg_path:`-Zweig gefüllt.

Fix-Skizze: das Gate in die Fallback-Schleife ziehen, vor `write_source`:
`_problem = syntax_problem(new_text.encode(enc), str(filepath), language)`; bei Fehler
`write_errors.append({... "kind": "parse"})` und die Datei nicht schreiben (der Kindprozess hat noch nichts
geschrieben, ein Rollback ist hier nicht nötig — anders als im ast-grep-Zweig). Zusätzlich: Original-Bytes
vorher prüfen und wie `_parse_check` nur blocken, wenn das Original parsbar war (siehe R44-B5).

### R44-B2 — P2: rename-Gegenprobe zählt weiter Modulnamen und String-Literale als Referenzen
`lsp/tools_handler.py:711-728`. Jede nicht-leere `missing_files` bricht den Rename ab (`:828-844`,
„Nothing was written").

Messung (`log_p7c.txt`, `fx7c`; Zielsymbol `alpha` in `pkg/alpha.py`, Server hat Ziel + echte Referenz
`real.py` bereits gedeckt):
```
missing_files: attr_only.py (2 refs) | mod_only.py (1) | string_only.py (1) | sub_only.py (1)
erwartet: (none)
```
Die vier Dateien enthalten nur `import pkg.alpha as a`, `from pkg.alpha import other_thing`,
`pkg.alpha.other_thing()` bzw. `LABEL = "alpha"`.
Direktmatrix (`log_p7.txt`): `import alpha as a` → nicht erkannt, `from alpha.beta import Service` → nicht
erkannt, `from pkg.alpha import Service` (qualifiziert, der Normalfall im Paket) → nicht erkannt.
Nur die unqualifizierte Form `from alpha import Service` wird gefiltert.

Ursache: `_module_only_reference` prüft `^from\s+<name>\s+import` und `^import\s+<name>(\s*$|[,;])`.
Qualifizierte Modulpfade (`pkg.alpha`) und `as`-Aliase fallen durch; String-Literale erreicht die
Funktion nie, weil `_ast_search_references` sie mitliefert und nur `#`/`//` vorgefiltert werden (`:696`).

Fix-Skizze: den Kontext gegen den **Import-Kopf** prüfen statt gegen den Namen —
`^\s*(from\s+\S+\s+import|import)\b` → dann nur zählen, wenn der Name als *Importziel* auftaucht
(`\bimport\s+.*\bname\b` bzw. `\bas\s+name\b`) und nicht im Modulpfad; String-Knoten (`string`,
`template_string`) in `_ast_search_references` ausschließen oder hier per Knotentyp filtern.

### R44-B3 — P2: `completion`/`folding_range` melden „nichts da", wenn der Server **nicht antwortet**
`lsp/extra/completion.py:99-120` und `:455-477` gegen `bridge._send_request(strict=False)`
(`lsp/bridge/server.py:1126-1133`: jeder Fehler ergibt `None`).

Messung A (`log_p13.txt`, Stub-Bridge, identische Tool-Ausgabe für beide Welten):
```
a) Server antwortet, leere Liste   -> status ok, total 0, note 'no completions at this position', lsp_error None
b) Server Timeout (last_failure)   -> status ok, total 0, note 'no completions at this position', lsp_error None
```
Messung B (`log_p3b.txt`, echtes pylsp auf diesem Host): `textDocument/references`/`definition` laufen in
15-s-Timeouts, `LSP server pylsp antwortet nicht (2 Timeouts in Folge)`; derselbe Bridge-Zustand ist über
`last_failure()` abfragbar.

Der Codebase-Standard existiert bereits: `lsp/tools_core.py:23-59` (`_with_lsp_note`) und
`lsp/heuristics.py:34` hängen bei leerem Fallback genau diesen Fehlschlag an (`method: ast-fallback`,
`lsp_error`, `hint`). Die beiden R43-editierten Tools nutzen ihn nicht.

Wirkung: nach 15 s Timeout liest der Agent „an dieser Stelle gibt es nichts zu vervollständigen" statt
„Server antwortet nicht" (gleiche Klasse wie der in R43 behobene Fehler, nur andersherum).

Fix-Skizze: in beiden Tools nach `if not result:` zuerst `note = bridge.last_failure(max_age=10.0)`;
bei `note` → `fmt_ok({... "lsp_error": note, "hint": "retry once, the server did not answer"})`, sonst
die bestehende Leer-Antwort. `source: "lsp"` nur setzen, wenn wirklich eine Antwort kam.

### R44-B4 — P2: der `\$`-Escape ist als Vertrag dokumentiert, aber nicht umgesetzt
`tools/pattern.py:45-55` (`_protect_escaped_dollars` schützt nur für die **Prüfung**),
`tools/pattern.py:58-72` (`_ast_grep_rewrite` entfernt den Backslash nie),
`tools/batch.py:377-402` (`_rewrite_to_python_template` wandelt `$NAME` **ohne** Negativ-Lookbehind um).

Messung (`log_p2.txt`, `log_p5.txt` F; CHANGELOG 0.6.118: „`\$` erzeugt ein wörtliches Dollar-Zeichen"):
```
code_refactor  rewrite='log("\$HOME")'  -> status ok, applied True
   Datei: 'log("\\$HOME")\n'            (Backslash steht in der Datei, erwartet: '$HOME')
code_refactor  rewrite='\$A + 2' (A deklariert) -> '\x' + Wert -> nur das Gate fängt es (SyntaxError)
code_batch_refactor rewrite="log('\\$HOME')" -> status error
   "Text-Fallback im Kindprozess fehlgeschlagen (rc=1): … IndexError: unknown group name …"
```
Ursache: die Prüfung schützt `\$`, die Transformation kennt den Escape nicht; im Batch macht
`_ASTGREP_VAR_RE` aus `\$HOME` ein `\` + `\g<HOME>` → `IndexError` und ein roher Traceback als
Fehlertext.

Fix-Skizze: `_ast_grep_rewrite` auf denselben Sentinel laufen lassen (`_protect_escaped_dollars` am Anfang,
`_unescape_dollars` zu einem `$` am Ende — der Backslash fällt dabei weg); in `_rewrite_to_python_template`
dasselbe Muster wie in `_ASTGREP_PATTERN_VAR_RE` verwenden: `(?<!\\)\$…`.

### R44-B5 — P2: das neue Syntax-Gate gibt schon kaputten Dateien die Schuld
`tools/pattern.py:219-228`, `tools/batch.py:961-999`, `tools/migration.py:452-462` prüfen nur das
Ergebnis. `tools/ast_edit_tools/base.py:390-403` (`_parse_check`) macht es richtig und schreibt die Regel
sogar hin: „Nur wenn das Original parsbar war — eine schon kaputte Datei soll nicht jede Reparatur blockieren."

Messung (`log_p5c.txt`, `fx5c`; `def f(x)` ohne Doppelpunkt, Original kompiliert nicht):
```
code_refactor  'return $A + 1' -> 'return $A + 2'   -> error "Refused, result would not parse
   (SyntaxError at line 1: expected ':'). The rewrite would have produced broken code …"
   (der Rewrite war unschuldig, die Datei war es vorher)
code_batch_refactor über denselben Baum -> status partial, "1 Datei(en) haetten nach dem Rewrite nicht
   mehr geparst … Der Rewrite ist so nicht anwendbar." — obwohl ok.py sehr wohl umgeschrieben wurde
```
Damit ist ein Agent, der einen Syntaxfehler reparieren soll, an genau dieser Datei blockiert; und die
Meldung nennt die falsche Ursache. `insert_before` in eine kaputte Datei scheitert früher
(`Symbol 'f' not found`) — das ist ehrlich, aber derselbe Dead-End.

Fix-Skizze: vor dem Gate die Original-Bytes mitprüfen. Ist das Original schon fehlerhaft → Gate
überspringen und im Payload vermerken (`"gate_skipped": "original already unparseable"`); im Batch den
Rollback dann unterlassen, aber `parse_errors` ehrlich als „pre-existing" markieren.

### R44-B6 — P3: `unused_finder kinds: ["function"]` (Singular) scannt still nichts
`tools/unused.py` (Kind-Auswertung). Messung (`log_p11.txt`): `kinds=['functions']` → `functions: 2`,
`total 1`; `kinds=['function']` → `functions: 0`, `status ok`, `total 0` — kein Hinweis auf den
unbekannten Wert. Fix: unbekannte Kind-Namen wie in `security_scan severity` ablehnen.

### R44-B7 — P3: `scan_truncated` bleibt `False`, wenn der Trefferdeckel die Suche früh beendet
`tools/search_extractor.py:548-556`. Messung (`log_p9b.txt`): 30 Dateien, `max_results=3` →
`files_scanned 2`, `scan_truncated False`. Der Aufrufer liest „2 Dateien gescannt" als „der Baum hat
2 Dateien". Fix: bei `remaining == 0` ein eigenes Feld (`stopped_at_match_cap: true`) setzen.

### R44-B8 — P3: `git_blame limit=0` deckelt bei 200 Zeilen ohne Marker
`tools/blame.py:163-166`. Messung (`log_p9b.txt`, 480-Zeilen-Datei): `limit_requested 200`,
`blamed_lines 200`, kein `truncated`, kein `total_lines`. Das Schema sagt „0 = unbegrenzt"
(`limit must be >= 0 (0 = no line cap)`). Fix: `truncated: {kept: 200, of: <Zeilen>}` oder
`total_lines` mitliefern.

### R44-B9 — P3: Kommentar zwischen zwei Dekoratoren wird beim Ersetzen gelöscht
`tools/ast_edit_tools/replace_body.py` (Span = `decorated_definition.start_byte`). Messung
(`log_p6.txt` b): `@first / @second(arg=1) / # comment between the decorators / def target()` →
`@other / def target()`; der Kommentar oberhalb bleibt erhalten. Fix: Kommentarzeilen aus dem
ersetzten Präfix retten und vor den neuen Dekoratorblock setzen.

### R44-B10 — P3: der Dry-Run-Diff klebt die letzte `-`-Zeile an die erste `+`-Zeile
`tools/ast_edit_tools/replace_body.py` (Diff-Erzeugung). Messung (`log_p11.txt` 5):
```
'--- a/d.py\n+++ b/d.py\n@@ -1,4 +1,2 @@\n def g(y):\n-    a = 1\n-    b = 2\n-    return y+    return y * 2\n'
```
Kein `\n` zwischen `-` und `+` → kein gültiges Unified Diff (`git apply` scheitert, ein Parser liest
`return y+    return y * 2`). Fix: die Zeilenliste joinen statt zu konkatenieren.

### R44-B11 — P3: `code_migration` lässt Dateien unbekannter Endung ohne jede Spur fallen
`tools/migration.py:123-173` (`_rule_globs`) und `:379-395` (Skip-Zweig). Messung (`log_p14.txt`):
Baum mit `m.py`, `m.rb`, `m.php`, `m.lua` → nur `m.py` geändert, `skipped_files: []`, `status ok`.
CHANGELOG 0.6.118 verspricht: „unbekannte Endungen stehen in `skipped_files`". Ursache: `_rule_globs`
sammelt nur Endungen aus `_EXT_TO_LANG`; was dort fehlt, wird nie enumeriert, also erreicht es den
Skip-Zweig nicht. Fix: beim Ableiten des Dateibaums unbekannte Code-Endungen mitsammeln und in
`skipped_files` mit Grund ablegen.

### R44-B12 — P3: `line`-Guard macht leere Dateien unbenutzbar und meldet „1..0"
`_guards._line_range_problem`. Messung (`log_p3.txt`, `log_p4.txt`): 0-Byte-`.py` mit `line=1` →
`code_completion: line 1 is outside zero.py (1..0) — the file has 0 lines`. Der Fall „neue, leere Datei"
ist genau der, in dem man Completions will. Fix: bei `total_lines == 0` den Bereich als `1..1`
behandeln (oder `line` ungeprüft durchlassen) und den Text auf „file is empty" ändern.

### R44-B13 — P3: impact-Text-Fallback verwirft `_capped`
`tools/impact.py:112-144, 243-251`: `fallback_hits, _scanned, _capped, _root_hint = …` — `_capped`
(Scan bei 400 Dateien abgebrochen) wird nicht in den Payload gehoben. Für einen Baum > 400 Dateien ist
`reference_count` damit eine stille Untergrenze. Fix: `_capped`/`_scanned` in `warnings` nennen
(analog `depth_note` bei `blast_radius`).

### R44-B14 — P2: die 105 „Integrationstests" können keinen Schreibfehler finden
`pytest -m integration` läuft grün (105 passed, 15.51 s) — und deckt keinen der R43-Schreibpfade ab.
Messung (`log_it_run.txt`, Coverage aus genau diesem Lauf):

| Modul | verfehlt | Konsequenz |
|---|---|---|
| `_write_gate.py` | 34/40 (`52-86`, `91-93`) | `syntax_problem` + `encode_for_gate` **nie ausgeführt** |
| `tools/pattern.py` | 77/96 (`86-123`, `133-183`, `192-232`) | Platzhalter-Guard und `_apply_refactor_changes` nie ausgeführt |
| `tools/batch.py` | 768-1201 | batch_refactor komplett ungetestet (Scan, Apply, Gate, Rollback) |
| `tools/migration.py` | 243-523 | Regel-Engine + Gate ungetestet |
| `ast_edit_tools/insert.py` | 171-261 | beide Insert-Ops ungetestet |
| `ast_edit_tools/replace_body.py` | 133-316 | `include_decorators`-Zweig ungetestet |
| `explain_extractor.py` | 35-117 | FIFO-Guard-Zeile ungetestet |

Zweite Messung (`log_it_nolsp.txt`): dieselben 105 Tests mit einem PATH **ohne** jeden Language-Server
(`pylsp/pyright/tsserver/gopls/rust-analyzer/clangd` = MISSING) → **101 passed, 4 failed** in 2.29 s.
Der Marker ist in `pyproject.toml:60-62` als „Tests requiring LSP server or heavy AST operations"
dokumentiert — 101/105 brauchen keinen. Die grünen 6 aus `tests/test_lsp_bridge_tools.py` bauen die
Bridge über `_make_bridge_with_mocks` und patchen `get_lsp_manager` mit `MagicMock`
(`tests/test_lsp_bridge_tools.py:42-66`), d.h. sie prüfen den Vertrag gegen einen Mock, nicht gegen einen
Server. Dieselbe Klasse: `test_lsp_gaps.py` (19), `test_lsp_bridge_gaps.py` (8),
`test_lsp_handler_errors.py` (6), `test_lsp_bridge_ops.py` (4), `test_lsp_bridge_readloop.py` (4);
rein lesende Tools: `test_ast_tools_converted.py` (7), `test_code_intel_tools.py` (13),
`test_real_tools_converted.py` (10).

Wirkung: „105/105 grün" (CHANGELOG 0.6.117) ist keine Aussage über die R43-Fixes; R44-B1 wäre damit
nicht auffindbar. Zusätzlich deckt das Sammelminimum (`.collect_minimum=5095`) die 105 Tests nicht ab
(5095 = Default-Auswahl, `-m 'not integration'`), sie könnten also auch verschwinden, ohne das Gate zu
brechen.

Fix-Skizze: (a) die Marker-Bedeutung durchsetzen — Tests, die ohne Server laufen, auf `unit` umstellen;
(b) eine Handvoll echter E2E-Tests je Schreibpfad mit Marker `integration` (Tmp-Repo, kein Mock) und
`--cov-fail-under` bzw. ein Coverage-Gate auf `_write_gate.py`/`tools/batch.py`; (c) `collect_floor.py
--check` zusätzlich für `-m integration` laufen lassen.

---

## 3. BELEGT GRÜN (Gegenprobe gehalten, Test des Fixes hätte das nicht gezeigt)

- **Platzhalter-Guard, Form**: `$$$BODY`+`$BODY`, `$$$BODY`+`$$$BODY`, `$1`, unbekannter Name, `$$A` bei
  einfacher Deklaration, `$$$ARGS`+`$ARGS` — alle abgelehnt **vor** dem Schreiben; die Datei bleibt
  byte-identisch (`status error`, `applied: None`). Verschachtelt (`$A.$B` → `f($A.$B)`) und
  `$A $$$REST`+`$A` gehen durch.
- **FIFO/Device**: `code_explain` antwortet in 0 s mit `Cannot read …: not_regular` für FIFO,
  `/dev/zero`, `/dev/null`, Verzeichnis; `chmod 000` → `[Errno 13]`, 0-Byte → `line … (1..0)`.
  Ohne den Guard hätte der Aufruf blockiert (der Kindprozess-Timeout hat ihn nie erreicht).
- **line-Bereich**: 15 Ops/Gruppen × {100000, 0, −3} → `error` mit „line 100000 is outside small.py (1..5)"
  bzw. „line must be >= 1 (got 0)"; `code_edit` erbt `line` nicht und meldet stattdessen
  `ignored_fields: [line]` + „this op does not read: line" — ehrlicher als ein Guard-Treffer.
  `code_git_blame` ist bewusst ausgenommen (0 = ganze Datei) und liefert außerhalb des Bereichs den
  Git-Fehler.
- **batch-Envelope**: mixed `[overview, batch, {"nix":1}, search]` → `status partial`,
  „3 of 4 sub-ops did not succeed", je Eintrag Status; alle Fehler → `status error`.
- **Rollback-Qualität**: nach dem kaputten ast-grep-Rewrite sind alle drei Dateien SHA-identisch zum
  Ausgangsstand (`files_restored 3`, `parse_errors` je Datei).
- **BOM**: insert vor dem ersten, nach dem letzten und nach einem mittleren Symbol → genau ein BOM
  (`starts_with_bom True`, `count 1`), `compile()` grün; UTF-16 wird mit klarer Begründung verweigert.
- **Dekoratoren**: `include_decorators=True` + `new_body` ohne `@` → beide Dekoratoren und der Kommentar
  oberhalb bleiben; mit `@other` → ersetzt; `False` + ohne `@` → bleiben; `False` + mit `@` → gestapelt
  (was der Aufrufer verlangt hat).
- **Zähler**: `symbol_count` == Liste nach Cap, `count_before` in `truncated`; `files_scanned 60` bei
  0 Treffern; `.mjs`-Funktionen werden gefunden (`kinds=['functions']` → `deadTwo`).
- **Grenzargumente**: `severity=bogus`, `depth=-1`, `max_files=0/-1`, `timeout=-5` → je eigene, klar
  benannte Fehler; `timeout=0` und `blame limit=0` laufen.
- **Sammelminimum**: 5095 → rc 0, 5084 → rc 1 („11 Tests fehlen (fehlendes Paket oder importorskip?)"),
  5200 → rc 0; `.collect_minimum` == Default-Sammlung (5200 gesamt, 105 deselektiert).
- **Dry-Run-Parität**: `batch_refactor` dry zeigt `new` = Template + `new_is_template`; `insert_*` dry
  zeigt `insertion` (nicht Roh-code) und `raw_code`; `insert_after` am Dateiende genau ein `\n`.
- **Migration**: py/js/ts/go in einem Baum, eine Regel ohne `language` → alle vier geändert
  (`total_matches 4`); Regel mit `language: python` fasst `.js` nicht an (Scope des Aufrufers);
  kaputtes Rewrite → `status partial`, `file_errors 2`, nichts geschrieben, Grund je Datei.

## 4. WIDERLEGT (Verdacht hielt beim Messen nicht)

- **`insert_before` würde eine kaputte Datei dem Gate anlasten** — nein: es scheitert vorher an der
  Symbolsuche („Symbol 'f' not found"), weil tree-sitter in `def f(x)` keine Definition sieht. Der
  Dead-End existiert, aber aus einem anderen Grund (siehe R44-B5).
- **Alte Gates hätten dasselbe Problem wie das neue** — nein: `_parse_check`
  (`ast_edit_tools/base.py:390-403`) prüft das Original und lässt kaputte Dateien durch. Der Fehler ist
  eine Regression der neuen `syntax_problem`-Aufrufer, nicht des Konzepts.
- **`code_overview`/`code_metrics` seien auf FIFO ungeschützt** — nein, beide haben `file_problem` schon
  vorher (`Not a regular file (FIFO, socket or device)`, bzw. `Not a directory`).
- **`.mjs` sei nur halb unterstützt (Datei gezählt, Funktionen nicht)** — nein: `.js/.mjs/.cjs/.mts/.cts`
  liefern identische Ergebnisse (`scan_files.functions=1`, `deadTwo`). Mein erster Fehlschlag lag am
  Default `kinds`, das den functions-Zweig nicht enthält.
- **`dry_run` von `insert_before` liefere keinen Vorschau-Text** — nein; er liefert `insertion`
  + `preview_context`, nur kein `would_write`. Mein Key-Raten war falsch.
- **`cap_output` labelt weiter `{}`** — in 5 Limitstufen (4 k…8192) kein `{}`-Label; bei starker Kürzung
  ersetzt der Deckel das ganze Dokument (`{truncated: true, bytes, keys, hint}`), die Liste erscheint nur
  im Walk-Fall und nutzt dort `<root>{}`.
- **`code_edit`/`code_meta` seien ungeschützt gegen `line=100000`** — nein, sie lesen `line` nicht und
  sagen das (`ignored_fields`).
- **Der `\$`-Escape sei nur im Refactor kaputt** — nein, auch im Batch (dort härter: Traceback).
- **Die 24 roten Integrationstests aus R43 seien noch rot** — nein, 105/105 grün; das Problem ist die
  Aussagekraft, nicht die Farbe (R44-B14).
