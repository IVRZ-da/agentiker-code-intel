# Bughunt Runde 45 — Lane A: Fallback-Pfade ohne ast-grep

**Datum:** 2026-12-12 · **HEAD:** `2d2b6ac` · **Version:** 0.6.122
**Interpreter:** `/home/jo/.hermes/hermes-agent/venv/bin/python3` (3.13.5, tree_sitter + ast_grep_py + 6 Grammatiken)
**Frage:** Halten die Gate-/Ehrlichkeits-Fixes der Wellen 1–4 (0.6.119–0.6.122) auch im
NICHT-ast-grep-Zweig?

Harness (jede Probe als Frischprozess gegen den Arbeitsbaum, nie gegen `~/.hermes/plugins`):

```
env -u PYTHONPATH -u SCOUT_DATA_DIR [CODE_INTEL_NO_AST_GREP=1] PYTHONPATH=/home/jo/dev/plugins \
    HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <probe>
```

Erste Zeile jeder Probe: `code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py` (in allen
Läufen bestätigt). Dispatch über `ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)`
→ `cat["<tool>"]["handler"]`, Ausgabe `set_output_mode("json")`.
Proben/Logs: `~/.hermes/cache/scratch/r45-code-intel/laneA/` (`p0…p21`, je `<probe>` + `<probe>.txt`).

## Bilanz

| | |
|---|---|
| Bestätigt | **1 × P1, 5 × P2, 6 × P3** |
| Widerlegt | 6 Verdachte (u. a. „Gate blockiert Reparatur in kaputter Datei", „latin-1 = stille Null", „Rücknahme nicht byte-identisch") |
| Testlücke | 1 belegte Lücke (R45-A-12): die r44-Suite fährt den **ast-grep-CLI-Schreibpfad 0×** |

## Messbasis: die drei erzwungenen Fallback-Wege

| Weg | Wie erzwungen | Gemessenes Ergebnis | Wirkung auf welche Ops |
|---|---|---|---|
| (a) Env-Schalter | `CODE_INTEL_NO_AST_GREP=1` | `_find_ast_grep()` → `None`, `used_ast_grep: false` | **nur** `code_batch_refactor` |
| (b) PATH ohne CLI | `PATH=/nonexistent` (bzw. ohne `/usr/bin`+`/bin`) | `_find_ast_grep()` → `None`, Batch fällt zurück (`p11 N1b`) | **nur** `code_batch_refactor` |
| (c) Use-Case-Zwang | `$1` im Rewrite, `\$` im Muster/Rewrite, fehlende `language`/`file_glob` | Batch nimmt den Fallback, ohne dass jemand den Schalter setzt (`p4 C1/C2`) | `code_batch_refactor` |

Wichtig für die Fragestellung: `code_refactor`, `code_migration` und `code_safe_delete` haben **keinen
Text-Fallback**. `refactor`/`migration` binden `ast_grep_py` (Python-Binding) direkt, `safe_delete`
nutzt tree-sitter. Beide Schalter (a)/(b) ändern dort **nichts** — belegt in `p18 E1`: mit gesetztem
`CODE_INTEL_NO_AST_GREP=1` schreibt `code_refactor` weiter über ast-grep (`status ok`, `match_count 1`,
Datei geändert). Ohne `ast_grep_py` liefern sie einen ehrlichen Fehler (`p11 N4`, `p11 N3c`).
Die CLIs `/usr/bin/ast-grep` und `/usr/bin/sg` sind auf diesem Host vorhanden; `/bin` ist mit `/usr/bin`
verschmolzen — ein PATH, der `/bin` enthält, findet die CLI also **weiterhin** (gemessen `p10 N1`:
`PATH=…:/bin` → `/usr/bin/ast-grep`).

## Befundtabelle

| ID | Titel | Sev | Datei:Zeile |
|---|---|---|---|
| R45-A-01 | Verschachtelte mehrzeilige Treffer: `refactor` löscht Folgezeilen, meldet `status ok` | **P1** | `tools/pattern.py:205-214` |
| R45-A-02 | Fallback-`files_scanned` zählt nur Trefferdateien → trefferloser Lauf meldet „0 gescannt" | P2 | `tools/batch.py:1067`, `1124` |
| R45-A-03 | Fallback ohne `file_glob` schreibt in **jede** Datei des Baums (`.git/config`, `*.md`) | P2 | `tools/batch.py:562`, `618-627` |
| R45-A-04 | Fallback-Gate prüft alle Dateien in **einer** Sprache → falsch grün / falsch rot | P2 | `tools/batch.py:1208` |
| R45-A-05 | Dry-Run vs. Apply bei ast-grep-Metavariablen ohne CLI: `ok/0 Treffer` vs. harter Fehler | P2 | `tools/batch.py:490-499` |
| R45-A-06 | CRLF-Datei + `$`-Anker: 0 Treffer, `status ok`, kein Hinweis | P2 | `tools/batch.py:630` |
| R45-A-07 | `write_errors` fehlen im Early-Return-Payload (Parse-Fehler-Zweig) | P3 | `tools/batch.py:1243-1264` |
| R45-A-08 | Meldung „Rewrite ist so nicht anwendbar" trotz geschriebener Dateien; „ast-grep-py nicht installiert" trotz reinem Schalter | P3 | `tools/batch.py:1242`, `495` |
| R45-A-09 | `refactor`-Verzeichnis-Summary: `match_count: 0` obwohl `results` Treffer listen | P3 | `tools/refactor_extractor.py:179-186` |
| R45-A-10 | `CODE_INTEL_NO_AST_GREP` wird von `refactor`/`migration` still ignoriert (kein Fallback) | P3 | `tools/batch.py:88-94` |
| R45-A-11 | `migration` ohne `ast_grep_py`: `partial` statt `error`; Dry-Run ohne Vorschau-Text | P3 | `tools/migration.py:335`, `446-461` |
| R45-A-12 | Testlücke: r44-Suite fährt den CLI-Schreibpfad (`_ast_grep_apply`) 0× | P3 | `tests/test_r44_w*.py` |

---

## R45-A-01 — Verschachtelte mehrzeilige Treffer: Datenverlust, `status ok` (P1)

**Symptom.** `code_refactor` mit einem Muster, das einen äußeren und einen darin verschachtelten
mehrzeiligen Treffer hat, wendet den äußeren Treffer auf einen bereits verkürzten Zeilen-Array an.
Der äußere `er`-Index zeigt dann hinter das ursprüngliche Ende hinaus, `lines_out[sr:er+1]` schluckt
Folgezeilen. Ergebnis: die Datei ist kürzer, `compile` ist OK, `status: ok`, `applied: true`,
`match_count: 2`.

**Reproduktion** (`p6_nest`, `p12_ref R5`): Datei
```python
foo(
    foo(
        1
    )
)
x = 9
```
`code_refactor(path=…, pattern="foo($A)", rewrite="bar($A)", dry_run=False)`

**Ist.** Datei danach: `'bar(foo(\n        1\n    ))'` — `x = 9` und der Zeilenumbruch dahinter sind
weg. Payload `{"status":"ok","match_count":2,"applied":true}`; der Dry-Run zeigt denselben Verlust als
`preview` mit `would_write: true`. Einzeilig (`foo(foo(1))`) bleibt es bei „2 gemeldet, 1 wirksam"
(`'bar(foo(1))'`) — genau R44-05, ohne Datenverlust.

**Soll.** Entweder Treffer, die einen anderen Treffer enthalten, vor dem Anwenden verwerfen (nur die
innersten/äußersten anwenden) oder Zeilen-Offsets nach jedem Edit neu berechnen; in beiden Fällen
`match_count` = tatsächlich angewandte Änderungen.

**Root-Cause.** `tools/pattern.py:205-214`: `for change, match in zip(reversed(changes), reversed(matches))`
mit `sr, er` aus den **Original**-Ranges, aber `first = lines_out[sr][:sc] + replacement` und
`last = lines_out[er][ec:] if er < len(lines_out) else ""` gegen das **mutierte** `lines_out`. Sobald ein
innerer mehrzeiliger Treffer Zeilen kollabiert, sind alle `er`-Indizes der äußeren Treffer verschoben;
`er < len(lines_out)` ist dann wahr, aber `er` gehört zu einer fremden Zeile.

**Fixvorschlag.** Vor dem Anwenden eine Teilmengen-Auswahl bilden (`keep = [m for m in matches if not
any(other.start >= m.start and other.end <= m.end for other in matches if other is not m)]`), dann wie
bisher von unten nach oben anwenden — oder die Ersetzungen als Byte-Offsets auf den Original-String
anwenden (`text[:s] + repl + text[e:]` in absteigender Reihenfolge), was das Zeilen-Index-Problem
vollständig beseitigt.

**Severity-Begründung.** R44-A5 hat denselben Mechanismus („innere Ersetzung verschwindet still") als P2
geführt, weil die Datei dabei intakt blieb. Hier wird **fremder Code gelöscht**, die Datei bleibt
parsebar, und der Payload meldet Erfolg → P1 (Datenverlust, still).

---

## R45-A-02 — Fallback-`files_scanned` meldet 0 bei trefferlosem Lauf (P2)

**Reproduktion** (`p2_batch S3`, `p3_compare`): Verzeichnis mit 5 `*.py`-Dateien, Muster
`(?m)^([ \t]*)pass$`, keine Datei enthält `pass`, `dry_run=True`.

**Ist.** Fallback: `{"status":"ok","used_ast_grep":false,"files_scanned":0,"files_changed":0,"total_matches":0}`.
Derselbe Aufruf über den ast-grep-Zweig: `files_scanned: 5`. Ein Lauf, der 500 Dateien geprüft und
nichts gefunden hat, ist von „Scan lief nicht" nicht zu unterscheiden.

**Soll.** `files_scanned` = Zahl der geprüften Kandidaten, in beiden Zweigen gleich.

**Root-Cause.** `tools/batch.py:1067` füllt `files_scanned` nur aus `matches` (also nur Dateien **mit**
Treffern); die ehrliche Zählung sitzt in `if sg_path and not used_fallback:` (`1124-1131`,
`_probe_candidate_files`). Der Kommentar `1118-1122` behauptet „Der Text-Fallback zählt dagegen aus dem
Dateisystem" — das stimmt für `_fallback_scan` intern, wird aber nie in den Payload übernommen.

**Fixvorschlag.** `files_scanned` im Fallback-Zweig aus derselben Kandidatenmenge bilden, die
`_fallback_apply`/`_fallback_scan` benutzt (Rückgabe der geprüften Pfade statt nur der Treffer), oder
`_probe_candidate_files` für beide Zweige aufrufen.

---

## R45-A-03 — Ohne `file_glob` schreibt der Fallback in jede Datei des Baums (P2)

**Reproduktion** (`p20_noglob`): Baum mit `a.py` (`def f(): pass`), `NOTES.md` (`pass`) und
`.git/config` (`[core]\n    pass`). Aufruf
`code_batch_refactor(path=<dir>, pattern="pass", rewrite="raise SystemExit", dry_run=True)` — **ohne**
`file_glob`.

**Ist (Fallback).** `files_scanned: 3, files_changed: 3, total_matches: 3`; Treffer in
`['.git/config', 'NOTES.md', 'a.py']`. Mit `dry_run=False` (`p21_noglob2`) werden **alle drei**
geschrieben: `NOTES.md` → `raise SystemExit\n`, `.git/config` → `[core]\n    raise SystemExit\n`,
`a.py` → korrekt. Payload dabei `status: partial` mit
`files_pre_existing: 1` und „Der Rewrite ist so nicht anwendbar." — d. h. die einzige „Bremse" für
`.git/config` ist das Gate in der **falschen** Sprache (R45-A-04), das die Datei als „schon vorher
kaputt" einstuft und deshalb stehen lässt. Im ast-grep-Zweig: nur `a.py` (`p20`, CLI-Lauf:
`files_changed: 1`).

**Soll.** Das Schema verspricht für `file_glob` „Glob pattern (default: all source files, auto-detected)".
Der Fallback muss dieselbe Einschränkung anwenden (Sprach-/Endungsmenge aus `language`, mindestens aber
VCS-/Dependency-Verzeichnisse auslassen).

**Root-Cause.** `_glob_to_extensions("")` liefert die leere Menge; `tools/batch.py:618` überspringt den
Filter dann komplett (`if valid_extensions and …`). Es gibt keinen Skip für `.git`, `node_modules`,
`venv`. Die Endungsmenge, die `language` nahelegt (`_E2L`/`_AGL`), wird nicht benutzt.

**Fixvorschlag.** Im Fallback eine Kandidatenmenge aus `language` ableiten (wie `_code_refactor_directory`
mit `ext_lang_map`) und immer `{".git", "node_modules", ".venv", "venv", "__pycache__"}` ausschließen;
`files_scanned`/`skipped_files` wie im CLI-Zweig melden.

---

## R45-A-04 — Fallback-Gate prüft alle Dateien in einer Sprache (P2)

**Reproduktion** (`p9_x4`, `p4 C4/M1`): Verzeichnis mit `a.py` (`pass`) und `b.js`
(`const a = 1;` + `pass`), Aufruf ohne `file_glob`, Muster `(?m)^([ \t]*)pass$`,
Rewrite `\1raise SystemExit(0)`, `dry_run=False`.

**Ist.** `language: "python"` (vom ersten Kandidaten). Beide Dateien werden geschrieben;
`b.js` enthält danach `const a = 1;\nraise SystemExit(0)` — Python-Code in einer JS-Datei.
Der Payload: `status: partial`, `files_pre_existing: 1`,
`error: "1 Datei(en) haetten nach dem Rewrite nicht mehr geparst. 1 waren schon vor dem Rewrite nicht
parsebar (pre_existing, nicht zurueckgenommen). Der Rewrite ist so nicht anwendbar."` — d. h. die
Meldung behauptet „nicht anwendbar", obwohl **beide** Dateien geschrieben wurden, und sie behauptet,
`b.js` sei schon vorher kaputt gewesen (es war valides JS). Gegenrichtung (`p4 C4`): gültiges Python wird
in `NOTES.md` geschrieben, Gate schweigt, `status: ok`.

**Soll.** Das Gate muss die Sprache **der jeweiligen Datei** bestimmen (Endung), wenn `language` nicht
explizit vom Aufrufer kam; bei gemischtsprachigem Lauf darf eine Sprachangabe nicht auf alle Dateien
angewendet werden.

**Root-Cause.** `tools/batch.py:1208`: `syntax_problem(_now, _fp, language)` mit der **Lauf**-Sprache;
`detect_language` (`tools/base.py:349`) lässt `explicit_lang` die Endung überschreiben.

**Fixvorschlag.** In der Gate-Schleife `syntax_problem(_now, _fp)` ohne Sprachargument aufrufen, wenn
`language` nur auto-detectet war (Flag beim Ermitteln merken), sonst die explizite Angabe nur für
Dateien mit passender Endung verwenden.

---

## R45-A-05 — Dry-Run und Apply widersprechen sich bei Metavariablen ohne CLI (P2)

**Reproduktion** (`p17_silent`): `a.js` mit zwei `console.log(…)`, Aufruf
`pattern="console.log($ARG)", rewrite="log($ARG)", file_glob="**/*.js"`, `CODE_INTEL_NO_AST_GREP=1`.

**Ist.**
- `dry_run=True` (Default): `{"status":"ok","used_ast_grep":false,"files_scanned":0,"total_matches":0}`
  — kein `error`, kein `hint`. Von „das Muster kommt nicht vor" nicht unterscheidbar.
- `dry_run=False`: `{"status":"error","error":"Das Muster 'console.log($ARG)' nutzt die
  ast-grep-Metavariable '$ARG'. … es wurde nichts geaendert."}`.

**Soll.** Beide Modi müssen dasselbe sagen; der Dry-Run darf einen nicht auswertbaren Fallback nicht als
„0 Treffer / ok" verkaufen.

**Root-Cause.** Der Guard sitzt in `_run_fallback_subprocess` nur für `mode == "apply"`
(`tools/batch.py:490-499`). Der Scan-Modus läuft in `_fallback_scan`, wo
`_compile_fallback_pattern` → `None` still `return results` ergibt (`batch.py:333-339`).

**Fixvorschlag.** Den `_astgrep_var_in_pattern`-Guard vor der Modus-Verzweigung ziehen (für scan **und**
apply) und als `fmt_err` zurückgeben.

---

## R45-A-06 — CRLF-Datei + `$`-Anker: 0 Treffer, `status ok` (P2)

**Reproduktion** (`p14_write W1` vs. `p15 W1b`): Datei mit CRLF (`def f():\r\n    pass\r\n\r\n…`),
Muster `(?m)^([ \t]*)pass$`, Rewrite `\1return`, `dry_run=False`.

**Ist.** `{"status":"ok","files_actually_changed":0,"changes_applied":0}` — SHA und CRLF-Zähler
unverändert, kein Hinweis. Ohne `$` im Muster (`(?m)^([ \t]*)pass`) greift derselbe Aufruf und schreibt
2 Treffer, CRLF bleibt erhalten (`crlf: 5`, `lf_only: 0`).

**Soll.** Entweder Zeilenenden vor dem Matching normalisieren (und beim Schreiben wiederherstellen) oder
im Payload benennen, dass `$`/`^` gegen `\r\n` nicht greifen.

**Root-Cause.** `tools/batch.py:630`: `compiled.subn(template, text)` auf dem unnormalisierten Text aus
`read_source`; in Python matcht `$` (MULTILINE) nur vor `\n`, nicht vor `\r\n`.

**Fixvorschlag.** `text.replace("\r\n", "\n")` vor dem Match, Ersetzung danach wieder auf das
ursprüngliche Zeilenende bringen (wie `_apply_refactor_changes` es für `replacement` schon tut).

---

## R45-A-07 — `write_errors` fehlen im Early-Return-Payload (P3)

**Reproduktion** (`p14_write W3`): Baum mit `real.py` und `link.py` (Symlink auf `real.py`); Fallback
schreibt `real.py` (bricht dabei) und wird für `link.py` vom Symlink-Guard abgewiesen.

**Ist.** Der Payload des Parse-Fehler-Zweigs enthält `parse_errors`, `files_restored`, `error` — aber
**kein** `write_errors`; die abgewiesene Symlink-Datei verschwindet still. Im Normalpfad (`p15 W3b`) ist
`write_errors` vorhanden.

**Soll.** Der Early-Return muss `write_errors`/`write_error_count` mitnehmen.

**Root-Cause.** `tools/batch.py:1243-1264` baut ein eigenes Payload-Dict; die Zusammenführung von
`write_errors` (`1322-1324`) liegt dahinter und wird nicht erreicht.

**Fix.** `write_errors` (und `status: partial`) in das Early-Return-Dict aufnehmen.

---

## R45-A-08 — Irreführende Fehlertexte im Fallback (P3)

Zwei gemessene Fälle:

1. `tools/batch.py:1242` hängt **immer** „Der Rewrite ist so nicht anwendbar." an. In `p9_x4` wurden
   2 von 2 Dateien geschrieben (die dritte nur als `pre_existing` gemeldet) — die Aussage ist falsch und
   lädt zum Zurückdrehen ein. Ebenso `p19 G2`: `bad.py` wird korrekt geschrieben, Meldung sagt trotzdem
   „nicht anwendbar".
2. `tools/batch.py:495` sagt „Der Text-Fallback (ast-grep-py nicht installiert)", wenn in Wahrheit nur
   `CODE_INTEL_NO_AST_GREP=1` gesetzt ist (`p16_guard`). `p17` zeigt denselben Text.

**Fix.** Text abhängig vom Zustand wählen (`files_pre_existing`/`files_restored` im Satz nennen;
„ast-grep-py nicht installiert **oder CLI abgeschaltet**").

---

## R45-A-09 — `refactor`-Summary zählt Treffer weg, sobald ein Fehler dabei ist (P3)

**Reproduktion** (`p12_ref R1`): Verzeichnis mit zwei Dateien, Pattern `old($A)`, Rewrite `return $A +`
(bricht beide), `dry_run=False`.

**Ist.** Summary `{"status":"partial","files_scanned":2,"files_changed":0,"match_count":0,"errors":2}`,
obwohl `results` für **beide** Dateien `match_count: 1` listet (2 Treffer, 2 Änderungen geplant).
Der Zähler und die Ergebnisliste widersprechen sich.

**Root-Cause.** `tools/refactor_extractor.py:179-186`: `total_matches`/`files_changed` werden nur für
Results ohne `error` erhöht.

**Fix.** Geplante Treffer auch in der Summary zählen (`match_count` = Summe der `match_count` aus
`results`) und getrennt `applied`/`refused` ausweisen.

---

## R45-A-10 — `CODE_INTEL_NO_AST_GREP` gilt nur für `batch_refactor` (P3)

Docstring `tools/batch.py:88-91`: „`CODE_INTEL_NO_AST_GREP=1` erzwingt den Text-Fallback." Das gilt nur
für `code_batch_refactor`. `code_refactor` (`tools/refactor_extractor.py:39`) und `code_migration`
(`tools/migration.py:143`, `335`) importieren `ast_grep_py` direkt und ignorieren den Schalter
(gemessen `p18 E1`: Schalter gesetzt, `refactor` schreibt trotzdem über ast-grep, `status ok`).

**Fix.** Entweder den Schalter in den Docstrings/der Fehlermeldung auf `code_batch_refactor` begrenzen
oder in `refactor`/`migration` wenigstens einen Hinweis geben, dass kein Fallback existiert.

---

## R45-A-11 — `migration` ohne `ast_grep_py`: `partial` statt `error`, Dry-Run ohne Vorschau (P3)

**Reproduktion** (`p11 N3c`): `ast_grep_py` per Meta-Path-Blocker entfernt, `rules=[{"pattern":
"old_call($A)","rewrite":"new_call($A)"}]`, `dry_run=False`.

**Ist.** `{"status":"partial","errors":1,"error_messages":["ast-grep-py not installed"],"results":[]}`,
`total_matches: 0` — nichts geschrieben (korrekt), aber `partial` suggeriert „teilweise gelungen".
Der Dry-Run (`N2`) liefert `results[].matches/files_changed/errors`, aber **kein** `would_write`, `gate`
oder `preview` — anders als `refactor` (R44-04) und `safe_delete` (R44-03).

**Soll.** Fehlende Pflicht-Abhängigkeit = `status: error`; Dry-Run mit `would_write`/`preview` wie die
beiden anderen ast-grep-Ops.

**Positiv im selben Lauf:** das Dry-Run-Gate **läuft** (`migration.py:446-461`) und meldet
`"… dry-run waere schreiben scheitern — result would not parse (SyntaxError at line 1)"` (`N3b`); der
Apply verweigert und lässt die Datei unverändert (`N3`).

---

## R45-A-12 — Testlücke: der CLI-Schreibpfad wird von der r44-Suite nie gefahren (P3)

**Messung.** `pytest tests -q -k r44` in beiden Modi, dazu ein pytest-Plugin
(`laneA/plug/probe40.py`), das `_run_fallback_subprocess`, `_ast_grep_apply`, `_ast_grep_scan` und
`_apply_refactor_changes` pro Test zählt (`laneA/probe_ast.jsonl`, `probe_fb.jsonl`, `laneA/cmp.txt`).

**Ist.**
- Ergebnis identisch: **97 passed** mit und ohne `CODE_INTEL_NO_AST_GREP=1` — kein einziger Test
  unterscheidet die Zweige (0 von 70 Testfunktionen mit abweichenden Markern).
- 13 Tests fahren ausschließlich den **Fallback** (`test_r44_w1::*` 7×, `test_r44_w10::test_r44_w6_*` 3×,
  `test_r44_w4_batch_marks_pre_existing_separately`, `test_r44_w13_batch_fallback_leaves_no_broken_file`,
  `test_r44_w5_batch_escaped_dollar_no_indexerror`).
- 8 Tests fahren `_apply_refactor_changes` (ast-grep-**py**-Pfad, env-unabhängig): `test_r44_w4_refactor_*`
  2×, `test_r44_w5_refactor_writes_literal_dollar`, `test_r44_w13_refactor_apply_*` 2×,
  `test_r44_w12_refactor_dry_run_*` 3×.
- **0 Tests** fahren `_ast_grep_apply` — den CLI-Schreibpfad, der im Betrieb der Standardweg ist
  (`used_ast_grep: true`).
- Kein r44-Test fährt `code_migration`, keinen Fallback ohne `file_glob` und keinen gemischtsprachigen
  Lauf (R45-A-03/A-04 wären sonst aufgefallen).

**Soll.** Mindestens ein Test pro Schreibpfad, der den **Produktivzweig** (CLI vorhanden, `dry_run=False`)
und den gemischtsprachigen Fall abdeckt; `migration` mit mindestens einem Apply-Test.

---

# BELEGT GRÜN (was im Fallback hielt)

| Fix | Messung | Ergebnis |
|---|---|---|
| **R44-01** Gate im Text-Fallback | `p2_batch S1`: 3 Dateien, `c.py` wird durch `return` auf Modulebene kaputt | `status: partial`, `files_actually_changed: 2`, `files_restored: 1`, `parse_errors: [{…,"error":"SyntaxError at line 1: 'return' outside function","restored":true}]`. `c.py`-SHA vorher/nachher **identisch** (`9f56e761d79bfdb3`). |
| Rücknahme byte-identisch (CRLF + Modus) | `p15 W2b`: CRLF-Datei `0o640`, ein Treffer ok / einer kaputt | Datei nach Lauf `sha a58351d751e84f6f`, `crlf 4`, `lf_only 0`, `mode 0o640` — **alle** Werte wie vorher (`identical: True`). |
| Fallback schreibt korrekt (CRLF/Modus) | `p15 W1b` | `crlf 5`, `lf_only 0`, `mode 0o600` erhalten, 2 Treffer ersetzt, `compile` OK. |
| **R44-06** Latin-1 im Fallback | `p4 L1/L2`: latin-1-Datei mit `\xe9`, Dry-Run + Apply | Dry-Run zeigt das **Ergebnis** (`"new": "raise SystemExit(0)"`), nicht das Template; Apply: Bytes `b'# caf\xe9 cr\xe8me…'`, `e9` erhalten, kein `U+FFFD`, `compile` OK. `p18 E2`: Treffer **im** Nicht-UTF-8-Bereich (`print("café")`) + CRLF → Bytes korrekt (`log("caf\xe9")`, `crlf 2`). **Kein** „status ok mit leerer Änderungsliste". |
| **R44-10** Gate blockiert Reparatur nicht | `p2 M2` (Fallback) und `p19 G2` (refactor): bereits kaputte Datei, harmloser Rewrite | Wird geschrieben (`applied: true`), `pre_existing: true`, `restored: false` — die Behauptung „in kaputter Datei wird jeder unschuldige Rewrite abgelehnt" ist **widerlegt** (siehe WIDERLEGT). |
| Gate blockiert kaputtes Ergebnis (Gegenprobe) | `p19 G1`, `p12 R4` | `status: error`, „Refused, result would not parse", Datei unverändert; Dry-Run und Apply sagen dasselbe. |
| **R44-09** `\$`-Escape | `p4 C2` (Fallback), `p12 R2` (refactor) | `print("hello")` → `log("$HOME hello")` bzw. `log("$HOME", 1)` — literales `$`, **kein** Backslash, kein IndexError. |
| `$1`-Capture im Fallback | `p4 C1` | `x = 41` → `z = 41 + 1`; Regressionstest-Klasse `test_r44_w5`. |
| Platzhalter-Guards vor dem Schreiben | `p16_guard` | `$HOME` ohne Escape, `$B` (nicht im Pattern), `$$$BODY`, `$1` → alle vier `status: error` mit Handlungsanweisung, Datei unverändert. |
| Symlink-Schutz im Fallback | `p15 W3b` | `link.py` abgewiesen (`write_errors`, `status: partial`), `real.py` geschrieben, Symlink bleibt Symlink. |
| `safe_delete` Dry-Run nennt das fehlende Gate (**R44-04**) | `p19 G3` | `would_write: true`, `gate: "not evaluated in dry_run — apply runs the syntax gate"`; Apply löscht das Symbol, kaputte Datei wird reparieren gelassen. |
| `migration` Dry-Run-Gate (**R44-12**) | `p11 N3b` | Dry-Run meldet `dry-run waere schreiben scheitern — result would not parse (SyntaxError at line 1)`; Apply verweigert, Datei unverändert. |
| Gemischter Erfolg im `refactor` (3 Dateien) | `p13_mixed` | `ok1.py`/`ok2.py` geschrieben, `bad.py` verweigert, `status: partial`, `errors: 1`, `match_count: 2`, beide guten Dateien korrekt. |
| Fallback-Timeout-Isolierung | Code-Pfad `_run_fallback_subprocess` (Kindprozess + `start_new_session`), in `p4 C3` indirekt belegt (Kindprozess-RC wird als `status: error` gemeldet, Elternprozess überlebt) | — |

# WIDERLEGT (Verdacht + warum entkräftet)

1. **„Das Gate prüft nur das Ergebnis, in einer bereits kaputten Datei wird jeder unschuldige Rewrite
   abgelehnt (R44-10 offen)."** Widerlegt. `syntax_problem`/`_parse_check` prüfen zuerst das Original und
   geben dann `None` zurück (`_write_gate.py:99-102`, `ast_edit_tools/base.py:413-414`). Gemessen:
   `p2 M2` (Fallback, `bad.py` + `good.py`) und `p19 G2` (refactor) — der harmlose Rewrite landet in der
   kaputten Datei, `pre_existing: true`, `restored: false`. Der Fix hält in **allen drei** Pfaden
   (Fallback, refactor, safe_delete via `_parse_check`).
2. **„Latin-1 im Fallback → `status ok` mit leerer Änderungsliste (R44-06)".** Widerlegt für den
   Fallback: `p4 L1/L2` und `p18 E2` zeigen Änderungsliste, korrekte Bytes und `compile` OK. Der
   ursprüngliche R44-06-Fall betraf den **ast-grep-Scan** (R44-A6), nicht `_fallback_apply`.
3. **„Die Rücknahme aus dem Snapshot lässt Datei-Modus/Zeilenenden zurück".** Widerlegt: `p15 W2b`
   (CRLF `0o640`) ist nach der Rücknahme in SHA, CRLF-Zähler, `lf_only` und Modus identisch.
4. **„`\\$` im Muster macht den Fallback blind / matcht den Backslash mit".** Widerlegt: ein Backslash im
   Muster gilt als Regex-Hinweis (`_REGEX_HINT_RE`, `batch.py:433`), also **nicht** als Codefragment;
   `p7 M4` (`pattern=r"cost = \$5"`) trifft `cost = $5` und schreibt `cost = 6`.
5. **„Ein nicht auswertbarer Rewrite (`$HOME` ohne Escape) führt zu einer stillen Null."** Widerlegt für
   den Apply-Zweig: der Kindprozess stirbt mit `IndexError: unknown group name 'HOME'`, der Elternprozess
   meldet `status: error` mit RC und Traceback (`p4 C3`, Datei unverändert). Zu bemängeln ist nur der
   rohe Traceback als Fehlertext (nicht als Befund geführt: der Nutzer bekommt eine Absage, keine
   stille Wirkung).
6. **„`CODE_INTEL_NO_AST_GREP=1` und ein PATH ohne CLI erzwingen den Fallback in allen ast-grep-Ops."**
   Widerlegt: `refactor`/`migration` nutzen `ast_grep_py`, `safe_delete` tree-sitter (`p18 E1`). Nur
   `code_batch_refactor` reagiert — das ist als R45-A-10 (P3) notiert, nicht als stiller Schreibfehler.
7. **„`$`-Anker-Muster finden im Fallback mehr/weniger als im CLI-Zweig."** Widerlegt als
   Pfad-Divergenz: `p9 X6` zeigt für `raise SystemExit\(0\)$` im CLI-Zweig ebenfalls `total_matches: 0`
   (ast-grep kann das Regex-Muster nicht lesen und schließt fail-closed). Divergent ist nur das
   CRLF-Verhalten (R45-A-06), das der CLI-Zweig gar nicht erst erreicht.

---

## Offene Punkte / nicht gemessen

- `_ast_grep_apply` (CLI-Schreibpfad) wurde **nicht** verändert geprüft — er ist laut R45-A-12 in der
  r44-Suite ungetestet; eine eigene Messung (Backup/Rollback im CLI-Zweig) war nicht Teil dieses Auftrags.
- FIFO/Blockdevice im Fallback: `is_too_large`/`read_source` überspringen nicht-lesbare Kandidaten
  (`p14`-Nähe), ein eigener `timeout 20`-Lauf gegen ein FIFO wurde in dieser Lane nicht gefahren
  (R44-A-Lane C / R45-Lane C).
- `git status --porcelain` am Ende: nur `references/bughunt-runde45-*.md` (Berichte der Lanes) —
  kein Produktivcode angefasst.
