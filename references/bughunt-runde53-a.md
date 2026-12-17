# Runde 53 — Achse A (Schreibpfade) — code_intel 0.6.135 @ 45daec8

Harness: Frischprozess mit `/home/jo/.hermes/hermes-agent/venv/bin/python3`, `env -u PYTHONPATH`, `PYTHONPATH=/home/jo/dev/plugins`, `HERMES_HOME=$(mktemp -d)`. Alle Proben melden zuerst `code_intel_file: /home/jo/dev/plugins/code_intel/__init__.py` / `root: /home/jo/dev/plugins/code_intel/namespaces.py`. Fixtures nur unter `lane-a/`, Repo unveraendert.

Repro-Skripte (alle unter `/home/jo/.hermes/cache/scratch/r53-code_intel/lane-a/`):
`probe_findings` (kompakte Beweise A01–A07, Ausgabe `probe_findings.out`), `probe_ast` (+`.out`), `probe_writers` (+`.out`), `probe2`, `probe3`, `probe4`.

---

### R53-A01 | P1 | Dekorator-Spanne: Klammerbilanz zaehlt Klammern in Strings/Kommentaren — Dekorator wandert still auf die falsche Funktion
Datei:Zeile: `tools/ast_edit_tools/base.py:282-286` (`_bracket_counts`), verwendet `:345-350` (`_expand_symbol_span`)
Root-Cause: `_bracket_counts(stripped)` zaehlt jedes Byte aus `([{` / `)]}` in der Dekoratorzeile bzw. ihren Fortsetzungszeilen — auch innerhalb von String-Literalen und Kommentaren. Ein unpaariger `)` in einem String (z. B. `@dec(")")`, `help="... :)"`) oder `(` in einer mehrzeiligen Argument-Zeile macht `new_need > 0`; die `@`-Zeile wird nie als Dekorator akzeptiert, `good_pos` bleibt auf der `def`-Zeile. `insert_before` schiebt den neuen Code dann ZWISCHEN Dekorator und Funktion (der Dekorator dekoriert die neue Funktion), `safe_delete`/`move` schneiden nur die `def` heraus und lassen den Dekorator als Waise stehen, der sich still an das naechste Symbol haengt. Jeweils `status ok`, `compile()` gruen.
Repro: `lane-a/probe_findings` Fälle A01a (insert_before), A01b (safe_delete), A01c (move); mehrzeilig: `lane-a/probe3` DBS4 (`@route(\n    "/users(",`).
Beweislauf-Ausgabe (`probe_findings.out:11-13`):
```
--- A01a: status=ok compile=ok bytes=b'@dec(")")\ndef neu():\n    return 9\n\ndef foo():\n    return 1\n...'
--- A01b: status=ok compile=ok bytes=b'@dec(")")\n\ndef bar():\n    return 2\n'
--- A01c: status=ok src=b'@dec(")")\n\ndef bar():\n    return 2\n' tgt=b'def baz():\n    return 3\n\ndef foo():\n    return 1\n' compile=ok compile=ok
```
Fix-Vorschlag: Klammerbilanz nur auf Code ausserhalb von Strings/Kommentaren rechnen (sprachbewussten Scanner/tokenize nutzen, mindestens String-Literale und `#`/`//`-Kommentar vorher entfernen) — oder die Spanne direkt aus dem tree-sitter-Knoten `decorated_definition` beziehen (wie `replace_body.py:266-272`). Tests mit `@dec(")")`, mehrzeiligen Args mit `"("`.

### R53-A02 | P1 | code_migration schreibt unaufgeloeste Platzhalter (`$1`, `${X}`, `$lower`) woertlich in die Datei (status ok)
Datei:Zeile: `tools/migration.py:35-58` (`_expand_rewrite`); kein Gegenstueck zu `tools/pattern.py:77-130` (`_rewrite_placeholder_problem`)
Root-Cause: `_META_SINGLE = \$\$?([A-Z_][A-Z0-9_]*)` ersetzt nur Gross-Metavariablen. `$1` (numerischer Capture) oder andere `$`-Formen bleiben unveraendert stehen und werden geschrieben; anders als `code_refactor` (R42-P1-01/R43-P1-01) und `code_batch_refactor` gibt es vor dem Schreiben keine Platzhalterpruefung. In JavaScript ist `$1` ein gueltiger Identifier (`bar($1);` kompiliert), in Python bleibt `'$1'` in einem String-Literal gueltig — Syntax-Gate passiert, `status ok`, `files_changed 1`.
Repro: `lane-a/probe_findings` A02a (`a.js`, pattern `foo($A)`, rewrite `bar($1)`) und A02b (`a.py`, pattern `print($A)`, rewrite `print('$1')`).
Beweislauf-Ausgabe (`probe_findings.out:14-15`):
```
--- A02a: status=ok files_changed=1 rule_errors=0 bytes=b'bar($1);\n'
--- A02b: status=ok files_changed=1 rule_errors=0 bytes=b"print('$1')\n"
```
Fix-Vorschlag: Pro Regel vor dem Lauf `_rewrite_placeholder_problem(pattern, rewrite)` aus `tools/pattern.py` aufrufen (inkl. `\$`-Schutz) und zusaetzlich das expandierte Rewrite auf verbliebene `$`-Metamuster pruefen; Ablehnung mit `rule_error`, nichts schreiben. Tests: JS `$1`, Python-String `$1`, `${A}`.

### R53-A03 | P2 | code_migration mischt Zeilenenden bei mehrzeiligem Rewrite in CRLF-Dateien
Datei:Zeile: `tools/migration.py:444-457` (`m.replace(_expand_rewrite(...))`, `commit_edits`) und `:522` (`write_source`); keine Newline-Anpassung (Gegenteil: `tools/pattern.py:236-244`, `tools/batch.py:658-676`)
Root-Cause: Literale `\n` in der Rewrite-Vorlage bleiben LF; `ast-grep-py` fuegt sie in den CRLF-Quelltext ein. `write_source` erhaelt die gemischten Bytes; das Syntax-Gate prueft nur Parsebarkeit, nicht Zeilenenden. Ergebnis: `status ok`, Datei halb CRLF/halb LF.
Repro: `lane-a/probe_findings` A03 (Datei `b"foo(1)\r\nfoo(2)\r\n"`, rewrite `"if ok:\n    bar($A)"`).
Beweislauf-Ausgabe (`probe_findings.out:16`; `crlf`/`lf`-Zaehler im Skript doppelt escaped, Bytes sind eindeutig):
```
--- A03: status=ok bytes=b'if ok:\n    bar(1)\r\nif ok:\n    bar(2)\r\n'
# 2x CRLF + 2x bare LF in derselben Datei
```
Fix-Vorschlag: Dominantes Zeilenende der Quelldatei bestimmen und das expandierte Rewrite (wie `pattern.py:243-244`: `\r\n`->`\n`->`\r\n`) anpassen, bevor `m.replace`/`commit_edits` laeuft; danach auf gemischte Enden pruefen (Warnung oder Absage).

### R53-A04 | P2 | code_batch_refactor (ast-grep-CLI-Pfad) mischt Zeilenenden bei mehrzeiligem Rewrite in CRLF-Dateien
Datei:Zeile: `tools/batch.py:221-272` (`_ast_grep_apply` nutzt `sg run --update-all` direkt); der Fallback-Pfad behandelt CRLF korrekt (`:658-676`)
Root-Cause: Die CLI schreibt die Rewrite-Zeilenumbrueche als LF in die CRLF-Datei; es gibt keine CRLF-Normalisierung und keinen Mixed-Ending-Check. `status ok`, `used_ast_grep=True`, Datei gemischt.
Repro: `lane-a/probe_findings` A04; zusaetzlich `lane-a/probe3` BACRLF.
Beweislauf-Ausgabe (`probe_findings.out:17` und `probe3.out:62-63`):
```
--- A04: status=ok used_ast_grep=True bytes=b'if ok:\n    bar(1)\r\n'
# crlf=1, lf=2 => 1 bare LF
```
Fix-Vorschlag: Vor dem CLI-Lauf CRLF-Dateien erkennen und die Rewrite-Vorlage fuer sie auf `\r\n` normalisieren (oder diese Dateien ueber den Rewrite-Pfad mit Newline-Anpassung schreiben); nach dem Lauf gemischte Enden pruefen und im Zweifel aus dem Snapshot zurueckrollen.

### R53-A05 | P2 | code_migration lehnt escaped Dollar (`\$HOME`) als unbekannte Metavariable ab
Datei:Zeile: `tools/migration.py:51-56` (`_META_SINGLE.sub(_sub, template)`)
Root-Cause: `\$HOME` wird nicht vor der Substitution geschuetzt; `_META_SINGLE` matcht das `$HOME` auch mit fuehrendem Backslash und `get_match("HOME")` liefert `None` -> `ValueError: Metavariable $HOME kommt im Treffer nicht vor`. Vergleich: `code_refactor` (`pattern.py:48-55`, `97-101`) und `code_batch_refactor` liefern `log('$HOME')` korrekt. Datei bleibt unveraendert, aber die gueltige Regel schlaegt fehl (`status: partial`).
Repro: `lane-a/probe_findings` A05 (JS: `log($A)` -> `log('\$HOME')`), `lane-a/probe_writers` R10 als Gegenbeispiel.
Beweislauf-Ausgabe (`probe_findings.out:18`):
```
--- A05: status=partial rule_error_count=1 ... errors=['... rewrite failed: Metavariable $HOME kommt im Treffer nicht vor'] bytes=b'log(1);\n'
```
Fix-Vorschlag: `\$` vor `_META_SINGLE.sub` mit Sentinel schuetzen und danach zurueckwandeln (analog `_protect_escaped_dollars`/`_unescape_dollars` in `tools/pattern.py`).

### R53-A06 | P3 | replace_body: `include_decorators`-Vertrag widerspricht Schematext/Verhalten
Datei:Zeile: `tools/ast_edit_tools/replace_body.py:273-278`, Schematext `tools/ast_edit_tools/schemas.py:44-49` („True (default) replaces decorators too; False keeps them")
Root-Cause: Der Code ersetzt Dekoratoren nur, wenn `new_body.lstrip().startswith("@")`; `True` mit einer `def`-Zeile ohne `@` behaelt den alten Dekorator (still), `False` mit `@new` im Rumpf ergibt `@old\n@new` (doppelte Dekoration), jeweils `status ok`. Entweder Vertragstext praezisieren („ersetzt Dekoratoren nur, wenn new_body selbst mit @ beginnt") oder Verhalten: `True` entfernt alte Dekoratoren auch ohne `@` im new_body, `False` lehnt Dekoratorzeilen in `new_body` ab.
Repro: `lane-a/probe_findings` A06a/A06b.
Beweislauf-Ausgabe (`probe_findings.out:19-20`):
```
--- A06a: status=ok bytes=b'@old\ndef foo():\n    return 2\n'
--- A06b: status=ok bytes=b'@old\n@new\ndef foo():\n    return 2\n'
```
Fix-Vorschlag: Schematext angleichen oder Verhalten an den Text koppeln; bei `include_decorators=False` + `new_body` beginnend mit `@` klare Absage statt Doppel-Dekoration.

### R53-A07 | P3 | code_migration: Symlink ausserhalb des Roots erscheint in `results.errors`, aber top-level `errors=0`, `rule_error_count=0`, `status ok`
Datei:Zeile: `tools/migration.py:373-379` (Branch „liegt ausserhalb … uebersprungen" erhoeht `total_rule_errors` nicht; vgl. `:433-435`, `:449-453`)
Root-Cause: Der Zweig haengt an `rule_errors` an, aber `total_rule_errors` bleibt unveraendert; zudem greift die Pfadpruefung vor dem Symlink-Check, sodass der Link nicht in `skipped_symlinks`, sondern als „ausserhalb" in `errors` landet. Die Meldung ist im Detail sichtbar, der Kopfbericht behauptet aber 0 Fehler/ok.
Repro: `lane-a/probe_findings` A07 (Symlink auf Datei ausserhalb des Migrationsroots, daneben `real.py`).
Beweislauf-Ausgabe (`probe_findings.out:21`):
```
--- A07: status=ok errors=0 rule_error_count=0 skipped_symlinks=[] results_errors=[{... 'errors': ['.../link.py: liegt ausserhalb von ... — uebersprungen']}]
```
Fix-Vorschlag: Symlink-Check vor die Relative-Pruefung ziehen und in `skipped_symlinks` zaehlen (kein Fehler), oder im Outside-Zweig `total_rule_errors += 1` / Status `partial` setzen, damit Kopf- und Detailbericht konsistent sind.

### R53-A08 | P3 | move entfernt Trailing-Leerzeilen der Zieldatei still
Datei:Zeile: `tools/ast_edit_tools/move.py:104-107` (`target_body = target_text.rstrip("\r\n")`)
Root-Cause: `rstrip("\r\n")` schneidet alle vorhandenen Leerzeilen am Dateiende ab, bevor das Symbol angehaengt wird. Unbeteiligte Bytes der Zieldatei aendern sich (27 -> 19 Bytes Inhalt), `status ok`.
Repro: `lane-a/probe_writers` MV3 (`lane-a/probe_writers.out:139-142`).
Beweislauf-Ausgabe:
```
before tgt: size=27 crlf=0 lf=5 (endet mit 'return 2\n\n\n\n')
after  tgt: size=49 ... bytes=b'def bar():\n    return 2\n\ndef foo():\n    return 1\n'  (Trailing-Leerzeilen weg)
```
Fix-Vorschlag: Nur einen Trennabstand vor der Einfuegestelle sicherstellen (`target_text` unveraendert lassen; ggf. `\n` ergaenzen, wenn kein Zeilenende am EOF steht) statt `rstrip("\r\n")`.

---

## WIDERLEGT (geprueft, fuer korrekt befunden)

- **Kodierung latin-1 mit coding-cookie + UTF-8-BOM** bei insert_before/insert_after/replace_body/safe_delete/move/refactor/migration/batch_fallback/rename: Bytes und BOM bleiben erhalten, kein U+FFFD, `compile()` gruen (u. a. `probe_ast` A1/A2/B2/B3/C1-C3/D2/D3, BOM-Dekorator Zeile 1/2; `probe_writers` R2/R5, M1/M2, BF1/BF2; `probe3` L1NAME/BABOM; `probe_writers.out:153-165` RN1-RN3).
- **CRLF** bei insert_before/insert_after/replace_body/safe_delete/move/rename, bei refactor (auch mehrzeiliges Rewrite, `pattern.py:236-244`), beim batch-Fallback (`batch.py:658-676`) und bei einzeiligen migration-Rewrites: keine gemischten Enden, `crlf == lf` (probe_ast A3/B1/C4/D4, `probe_writers` R4/M2, `probe2` BFCRLF, `probe_findings` nur A03/A04 als Gegenbefund).
- **Dekoratoren mehrzeilig mit Argumenten (balancierte Klammern)**: insert_before (A4), insert_after (DBOK2), replace_body (C6) und safe_delete (DBOK1) lassen den Dekorator korrekt an der Funktion; Kommentarzeilen ueber dem Symbol werden mitbewegt/geloescht, Coding-Cookie/Shebang nicht (`_expand_symbol_span` bricht dort ab, R35-W8).
- **replace_body-Dekoratorerkennung mit latin-1-Bytes/Strings davor**: `_tree2` parst die Originalbytes, `decorated_definition.start_byte` passt zu den Originaloffsets; C1/C10 und RBlat1/RBlat2 (latin-1-String/Identifier mit Umlaut-Bytes vor `@old`) ersetzen `@old` korrekt.
- **Methoden/Tab-Einrueckung/Mix Tab-Space**: tab-indentierte Dateien erhalten Tabs (`insert_before` A5, `insert_after` B6, `replace_body` TABCLS, `safe_delete` D5); Spaces-Code in Tab-Datei wird visuell korrekt (Tab+Restspaces, `compile()` ok); `_indent_block`/`_strip_columns` rechnen Tab=8 und schuetzen Literalzeilen (`base.py:590-673`).
- **Literale**: Triple-Quote, f-String (auch mehrzeilig, verschachtelte Ausdruecke), Raw-Strings, Escapes, JS-Backtick-Template bleiben beim Insert in Methoden byte-gleich; Python-Maske nutzt `tokenize` inkl. FSTRING_START/END, JS-Scanner schuetzt Template-Zeilen (`probe_ast` A10, `probe2` RBlit/IBjs, `probe3` MLIT). `_shift_body`/`_normalize_preindented` schuetzen Fortsetzungszeilen via `_literal_continuation_lines` (inkl. Schlusszeile).
- **0444-Dateien**: `write_source` ersetzt atomar per temp+`os.replace` und erhaelt Modus 0o444 (dokumentiert R31-13, Test `test_r31_13_replace_body_writes_read_only_file`); bei insert/replace/delete/move/rename/refactor/migration/batch-Fallback beobachtet: Modus 0o444 bleibt, `status ok` — kein Fehler laut Vertrag.
- **Symlinks**: Datei- und Elternketten-Links werden von insert_before/replace_body/safe_delete/insert_after/refactor/move/rename abgelehnt (`Write denied: ... is a symlink to ...`), Ziel byte-gleich. Batch-Fallback: `status partial`, `write_errors` nennt den Link, Ziel unveraendert. Batch-ast-grep: Link bleibt Link, Ziel einmal umgeschrieben (kein Doppel-Rewrite). Migration: Link im Root -> `skipped_symlinks`, Ziel unveraendert; Link nach aussen -> uebersprungen (Zaehlerproblem siehe A07, kein Schreiben).
- **source == target / dry_run**: move mit `source==target` liefert Fehler ohne Write; dry_run bei insert/replace/delete/move/refactor/migration/batch laesst Dateien byte-gleich (`probe_ast` A9/B7/C8/D6; `probe_writers` R7/M6/BA3; `probe3`/`probe2` MV dry).
- **refactor**: UTF-8- und latin-1-Dateien mit Non-ASCII vor dem Match in derselben Zeile werden korrekt ersetzt (ast-grep-py-Spalten sind Zeichenindizes, keine Bytes); verschachtelte Treffer wenden nur die aeussersten an (`nested_skipped`); `\$` wird zu `$`; `$1`/`$$$BODY` werden vor jedem Schreiben abgelehnt (`_rewrite_placeholder_problem`); Syntax-Gate `compile()` greift.
- **batch-Fallback**: escaped `\$` korrekt, `\\`-Escapes im Codefragment korrekt, Syntax-Gate rollt kaputte Rewrites aus dem Vorher-Snapshot zurueck (`restored=True`, Datei byte-gleich), `$`/`^`-Anker mit CRLF-Normalisierung funktionieren; ast-grep-Pfad mit kaputtem Rewrite rollt aus Snapshot zurueck (`probe4` ba_break).
- **rename-Apply (`_apply_edits_by_file`)**: CRLF, BOM, latin-1, UTF-16-Spalte mit Emoji (`s = '😀'; foo`), 0444-Modus bleiben korrekt; Edits werden absteigend angewandt, Zeile hinter Dateiende -> Fehler.
- **migration Grundfunktion**: BOM+CRLF einzeilig, latin-1, 0444, dry_run (kein Write, Gate-Hinweis), Sprachwahl je Datei in gemischtem Baum (a.py + b.js), `$$$`-Absage, Typvalidation `rules` — korrekt.
- **move**: latin-1-Quelle -> UTF-8-Ziel transkodiert korrekt; BOM bleibt in Quelle/Ziel; Ziel-CRLF uebernommen; Methode aus Tab-Klasse in Modul-Ziel wird vom Syntax-Gate abgelehnt (kein Halbschreiben, Rollback-Pfad); Dateimodus 0444 erhalten.
