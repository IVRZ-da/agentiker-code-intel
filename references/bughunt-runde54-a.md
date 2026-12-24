# Bughunt Runde 54 — Achse A Schreibpfade (code_intel 0.6.163, HEAD 8466c8e)

Hunt-only-Runde: kein Produktcode geaendert, kein Commit. Alle Proben gegen den Arbeitsbaum im Fresh-Prozess (`env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) ~/.hermes/hermes-agent/venv/bin/python3 <skript>`), erste Zeile `code_intel.__file__ == /home/jo/dev/plugins/code_intel/__init__.py`.

Fixture-/Skriptablage: `~/.hermes/cache/scratch/r54/a/`
- Harness: `lib` (Katalogbau, sha256/mode/nl/encoding/compile-Messung nach jedem Write)
- Matrixlaeufe: `probe_insert`, `probe_enc`, `probe_move`, `probe_refactor`, `probe_batch_mig`, `probe_dec`, `probe_lsp`, `probe_edge`, `probe_stub`, `probe_ren2`, `probe_dec2`, `probe_sym`
- Gebuendeltes Repro aller Befunde: `repro_r54a` (Ausgabe `repro_r54a.out`)
- Logs: `log_*.txt` in derselben Ablage

Umfang: **157 gemessene Fall-Aufrufe** (145 `RESULT` + 12 `REPRO`-Checks) ueber alle schreibenden Ops (`code_edit`: rename, refactor, batch_refactor, replace_body, insert_before, insert_after, move, safe_delete, format, action, migration) und deren Helfer (`tools/ast_edit_tools/`, `tools/pattern.py`, `tools/migration.py`, `tools/batch.py`, `lsp/tools_handler.py`, `lsp/extra/actions.py`, `lsp/bridge/server.py`).
Geprueft je Op: UTF-8, UTF-8-BOM, latin-1 mit `# -*- coding: latin-1 -*-`-Cookie + Umlaute, CRLF, CR-only, kein Trailing-Newline, Dekoratoren (mehrzeilig, Klammern/Strings, BOM, Methode), Dateimodus 0444, Symlink (Datei und Verzeichnis), `source==target`, `dry_run` Default vs `False`, Erhalt Modus/Kodierung/Zeilenenden, `compile()`/Parse-Check, Byte-Vergleich.

Diff-Befund `v0.6.135..HEAD` (`tools/ast_edit_tools` +115, `batch.py` +232, `migration.py` +108, u.a. R53-Welle): Die R53-Fixe halten in den geprueften Faellen (R53-01 Dekorator-Spanne inkl. Klammern in Strings/Kommentaren; R53-09 CRLF-Zeilenenden in migration/batch; R53-26 include_decorators-Vertrag fuer direkte `@`-Zeilen; R53-27 Symlink-Zaehlung; R53-28 Trailing-Leerzeilen in move). Zwei neue Luecken sitzen direkt in den R53-Aenderungen (R54-A-03: neue Zeilenenden-Helfer kennen nur CRLF/LF, kein CR; R54-A-06: neue Dekorator-Erkennung `lstrip().startswith('@')` uebersieht Kommentarzeilen davor). Die P1-Faelle sind aeltere, bisher ungetestete CR-only-Luecken der Byte-/AST-Spanne.

## Befunde (Tabelle)

| ID | Severity | Titel | file:line |
|---|---|---|---|
| R54-A-01 | P1 | CR-only-Dateien: AST-Schreibops loeschen/verschieben fremden Code still (`replace_body`, `safe_delete`, `move`), `insert_after` haengt am Dateiende an — `status: ok` | `tools/ast_edit_tools/base.py:267,358,779`; `replace_body.py:232,303`; `safe_delete.py:88,163`; `move.py:98`; `insert.py:224` |
| R54-A-02 | P2 | `format`-CLI-Fallback wandelt CR-only-Datei komplett in LF um, `status: ok`, keine Warnung | `lsp/tools_handler.py:1423` |
| R54-A-03 | P2 | `batch_refactor` (CLI) und `migration`: mehrzeiliges Rewrite bringt LF in CR-only-Datei, `_restore_uniform_line_endings`/`_file_newline` ignorieren CR | `tools/batch.py:288-291`; `tools/migration.py:48-55,510` |
| R54-A-04 | P2 | `rename` auf CR-only-Datei scheitert mit falscher Zeilenzahl (`edit line 4 out of file (file has 1 lines)`) | `lsp/bridge/server.py:398-408` |
| R54-A-05 | P2 | `action` umgeht Symlink-Guard: `path` wird vor dem LSP aufgeloest, WorkspaceEdit schreibt das Ziel ausserhalb mit `status: ok` | `lsp/extra/actions.py:211` (Guard fehlt vor Aufloesung; `_apply_workspace_edit` prueft nur den bereits aufgeloesten Pfad) |
| R54-A-06 | P2 | `replace_body` erkennt Dekorator in `new_body` nur per `lstrip().startswith('@')`: fuehrende Kommentarzeile -> alter+neuer Dekorator bleiben (auch `include_decorators=False`), `status: ok` | `tools/ast_edit_tools/replace_body.py:281-290` |
| R54-A-07 | P3 | Dry-Run ignoriert Ziel-Kodierung: `refactor` meldet `would_write: true`, `migration` `status: ok`/`file_errors: 0`; Apply scheitert an `UnicodeEncodeError` (latin-1 + `€`) | `tools/pattern.py:338-364`; `tools/migration.py:545-557` |
| R54-A-08 | P3 | `migration` Dry-Run: Gate-/Guard-Fehler landen nur in `results[].errors`, Kopf meldet `status: ok`, `errors: 0`, `rule_error_count: 0` | `tools/migration.py:536-558` |
| R54-A-09 | P3 | `migration` ohne `file_glob`/`language`: Verzeichnis mit nur symlinkten `.py`-Dateien liefert `status: ok`, 0 Treffer, `skipped_symlinks: []` (Symlinks werden von `_rule_globs` still verworfen) | `tools/migration.py:164-191` |

---

## Details

### R54-A-01 | P1 | CR-only: AST-Schreibops zerstören fremden Code still

**Ort:** `tools/ast_edit_tools/base.py:267` (`_detect_newline`), `:358` (`_expand_symbol_span`), `:779` (`_splice_out`), `tools/ast_edit_tools/replace_body.py:232,303`, `safe_delete.py:88,163-166`, `move.py:98-103`, `insert.py:224`.

**Root Cause:** tree-sitter wertet nur `\n` als Zeilenende. Eine Python-Datei mit reinem `\r` (gueltiges Python) wird als eine Zeile/verzerrter Baum geparst; `_find_symbol_in_ast` liefert fuer top-level Definitionen eine `end_byte` bis Dateiende oder in den Nachbarblock. `_expand_symbol_span`/`_detect_newline` kennen `\r` nicht, `_splice_out` strippt nur `\r\n`. `replace_body` und `safe_delete` schneiden daher mit der falschen Spanne, `move` extrahiert den falschen Bereich, `insert_after` setzt `end_byte` als Einfuegepunkt, `insert_before` findet das Symbol oft gar nicht (weil die Dekorator-/Zeilenlogik mit `\r`-Zeilen nicht greift). Alle Ergebnisse: `status: ok` (ausser insert_before), Datei kompiliert weiter.

**Repro:** `repro_r54a` Faelle `01a_cr_replace`, `01b_cr_delete`, `02a_cr_insbefore`, `02b_cr_insafter`, `02c_cr_move` (Fixture-Generator: `mk(text, "\r")`). Zusaetzlich `probe_sym` zeigt die Spannen direkt (`target` in `def target...\rdef after...` -> `end_byte=54` bei Dateigroesse 55).

**Beobachtet:**
- `replace_body` auf `b'def target(x):\r    return x\r\rdef after():\r    return 2\r'` -> `b'def target(x):\n    return 9\r'` (`has_after_fn: false`), `status: ok`, `compile: true`. `def after()` ist still geloescht, `new_body` mischt LF.
- `safe_delete` auf derselben Datei -> `b''` (0 Bytes, ganze Datei weg), `status: ok`, `compile: true`.
- `move` (ASCII-Quelle, CR-only) -> Quelle `b''`, Ziel enthaelt `def helper...` **und** `def stay...` (unbeteiligte Funktion mitverschoben), `status: ok`; bei non-ASCII-Quelle bleibt `stay` in der Quelle, aber der CR-Zeilenvorschub wandert in die LF-Zieldatei (`nl: lf 4 / cr 4`).
- `insert_after` -> `status: ok`, Einfuegung am Dateiende (nach `after()`), mischt `\n` in die CR-only-Datei (`nl: lf 3 / cr 4`), `insert_after_line: 1`.
- `insert_before` -> `status: error`, `Symbol 'after' not found` obwohl vorhanden.

**Erwartet:** CR-only-Dateien entweder mit klarer Meldung ablehnen oder als Zeilenende behandeln: `_detect_newline` muss `\r` liefern, `_splice_out` auch `\r` strippen, und `_find_symbol_in_ast` muss fuer die Parse-Version `\r`->`\n` (laengengleich, Byte-Offset bleibt identisch) normalisieren. Kein `status: ok` mit Datenverlust.

**Fix-Skizze:** In `_prepare_parse` (bzw. vor tree-sitter-Parse) reines CR-Encoding erkennen (`b"\r" in src and b"\n" not in src`) und die Parse-Bytes 1:1 `\r`->`\n` ersetzen (Offset-Map Identitaet); `_detect_newline` um CR-Zweig (`cr > 0 and lf == 0` -> `"\r"`) erweitern; `_splice_out` mit `newline`-Zeichen bzw. CR-set strippen; Tests fuer replace_body/safe_delete/move/insert_before/insert_after auf CR-only inkl. Byte-Vergleich Nachbardefinition.

---

### R54-A-02 | P2 | format-CLI-Fallback wandelt CR-only komplett in LF um

**Ort:** `lsp/tools_handler.py:1421-1424` (`_try_cli_formatter`).

**Root Cause:** Die Zeilenenden-Wiederherstellung nach ruff/prettier prueft nur `"\r\n" in original and "\r\n" not in formatted` und ersetzt dann `\n`->`\r\n`. CR-only (`\r`) faellt durch; ruff gibt LF aus, `write_source` schreibt LF, `status: ok`, `applied: true`.

**Repro:** `repro_r54a` Fall `03_cr_format` (oder `probe_lsp` `fmt_cr`).

**Beobachtet:** CR-only `b'x=1+2\rdef f( a,b ):\r  return a+b\r'` -> `status: ok`, `method: cli_fallback`, Datei danach `b'x = 1 + 2\n\n\ndef f(a, b):\n    return a + b\n'` (`nl: crlf 0, lf 5, cr 0`). Alle Zeilenenden still geaendert.

**Erwartet:** Zeilenenden der Quelldatei erhalten oder Datei mit Hinweis ablehnen; mindestens CR-only wie CRLF behandeln (`\r` pruefen und Rueckwandlung `\n`->`\r`).

**Fix-Skizze:** `_detect_newline`-Logik nutzen: wenn `original` nur CR enthaelt, `formatted` auf CR zurueckfuehren; LSP-Pfad (`format_document`) ebenso absichern; Test mit CR-only.

---

### R54-A-03 | P2 | batch/migration: mehrzeiliges Rewrite mischt LF in CR-only-Datei

**Ort:** `tools/batch.py:265-296` (`_restore_uniform_line_endings`, v.a. `:288-291`), `tools/migration.py:48-55` (`_file_newline`) + `:510`.

**Root Cause:** Beide neuen R53-09-Helfer betrachten nur CRLF und LF-only. Fuer CR-only (`\r` ohne `\n`) liefern sie: batch beide Bedingungen false (`continue`), migration `"\n"` als Default. Ein mehrzeiliges Rewrite (`new_name(\n    $A\n)`) bringt LF in die Datei; bestehende CRs bleiben -> gemischt, `status: ok`.

**Repro:** `repro_r54a` Faelle `04a_cr_batch`, `04b_cr_migration` (Pattern `old_name($A)`, Rewrite `new_name(\n    $A\n)`, CR-only-Datei).

**Beobachtet:** Beide `status: ok`, Datei danach `b'def f():\r    return new_name(\n    1\n)\r'` (`nl: crlf 0, lf 2, cr 2`). `compile: true`.

**Erwartet:** Einheitliches CR-only (`\r`) erhalten oder Rewrite ablehnen; `_file_newline` sollte CR erkennen, `_restore_uniform_line_endings` einen CR-Zweig haben.

**Fix-Skizze:** `_file_newline`: `if cr > 0 and lf == 0: return "\r"`; `_restore_uniform_line_endings`: Zweig `b"\r" in old and b"\n" not in old` -> `now.replace(b"\r", b"").replace(b"\n", b"\r")` (bzw. ueber `_offsets`-Logik); Tests CR-only je Pfad.

---

### R54-A-04 | P2 | rename auf CR-only: falsche Zeilenzahl, Edit abgelehnt

**Ort:** `lsp/bridge/server.py:398-408` (`_apply_edits_by_file`).

**Root Cause:** `content.split("\n")` und `_line_starts(content)` zaehlen nur `\n`; im Gegensatz zu `_offsets.split_lines` (das `\r` kennt) hat eine CR-only-Datei fuer `_apply_edits_by_file` genau 1 Zeile. pylsp liefert Edits fuer Zeile 4 -> `ValueError: edit line 4 out of file (file has 1 lines)`, Datei unveraendert, `status: error`.

**Repro:** `repro_r54a` Fall `05_cr_rename` (Datei `b'alpha = 1\r\rdef f():\r    return alpha\r'`, `code_edit op=rename symbol=alpha new_name=beta dry_run=False`).

**Beobachtet:** `status: error`, `errors: [{"status": "error: edit line 4 out of file (file has 1 lines)"}]`, Bytes unveraendert. Log zeigt zusaetzlich Traceback `ValueError: edit line 4 out of file (file has 1 lines)`.

**Erwartet:** CR-only akzeptieren (Zeilen wie `_offsets.split_lines` zaehlen) oder mit klarer Meldung ablehnen; nicht mit falscher Zeilenzahl.

**Fix-Skizze:** In `_apply_edits_by_file` `_offsets.split_lines`/`line_starts` verwenden und `lines_arr` ebenfalls daraus bilden (oder gemeinsamen Helper `line_texts(content)` einfuehren).

---

### R54-A-05 | P2 | code_action umgeht Symlink-Guard

**Ort:** `lsp/extra/actions.py:181-211` (`code_action_tool`), `:227` (`get_lsp_manager`), `_apply_workspace_edit` `:70-160`.

**Root Cause:** Im Unterschied zu `rename` (`reject_symlink_target` vor `resolve`), `format`, `refactor`, `insert_*`, `safe_delete`, `move` fehlt in `code_action_tool` jeder Symlink-/Guard-Check auf `path` vor `target = Path(path).expanduser().resolve()`. Der LSP bekommt den aufgeloesten Zielpfad und liefert einen WorkspaceEdit fuer das Ziel; `_apply_workspace_edit` prueft `reject_symlink_target(fp)`/`guard_write(fp)` nur auf diesem bereits aufgeloesten (nicht-Symlink-)Pfad und schreibt. Auch ein Symlink im Elternpfad wird so aufgeloest. Ergebnis `status: ok`, `applied: true`, `applied_files` nennt die Zieldatei ausserhalb; der Symlink bleibt.

**Repro:** `probe_stub` / `repro_r54a` Fall `06_act_symlink`: `link.py -> r54_act_symlink_out/real.py` (Ziel ausserhalb des Fixture-Verzeichnisses), `code_edit op=action path=link.py line=1 apply_index=0`; ein Stub-Bridge liefert genau die WorkspaceEdit-Form, die ein LSP-Server zurueckgibt (pylsp 1.15 liefert auf den Testdateien keine Actions, daher Stub; Code-Pfad ist unveraendert `code_action_tool` -> `_apply_workspace_edit`).

**Beobachtet:** `status: ok`, `applied: true`, `applied_files: [".../r54_act_symlink_out/real.py"]`, `real.py` von `alpha = 1` zu `beta = 1` geaendert, `link.py` bleibt Symlink. Kontrollfall ohne Symlink (`act_real_ctl`) verhaelt sich erwartungsgemaess.

**Erwartet:** Wie `rename`/`format`: `reject_symlink_target(path)` (inkl. Elternkette) vor `resolve` und `guard_write(path)`; zusaetzlich `guard_write` auf `path` (nicht nur Ziel) analog Format.

**Fix-Skizze:** Am Anfang von `code_action_tool` (vor Zeile 211): `_denied = reject_symlink_target(path) or guard_write(path); if _denied: return fmt_err(_denied)`. Test mit Datei-Symlink und Eltern-Symlink.

---

### R54-A-06 | P2 | replace_body: führende Kommentarzeile versteckt Dekorator -> Doppeldekoration status ok

**Ort:** `tools/ast_edit_tools/replace_body.py:281-290`.

**Root Cause:** R53-26 fuehrt `_body_has_decorator = new_body.lstrip().startswith("@")` ein. `lstrip()` entfernt nur Whitespace, keine Kommentarzeilen. `new_body = "# leading comment\n@new_dec\ndef target..."` gilt daher als "ohne Dekorator": bei `include_decorators=True` bleibt `@old_dec` stehen und `@new_dec` kommt dazu; bei `include_decorators=False` greift die ablehnende Pruefung nicht und es entsteht dasselbe Doppel-Dekorat. Beides `status: ok`, Datei parst (Kommentar zwischen Dekoratoren ist syntaktisch erlaubt), Semantik still veraendert.

**Repro:** `probe_dec2` (Faelle `r54_dec_comment_True`, `r54_dec_comment_False`; Quelle `@old_dec\ndef target(x):...`, `new_body="# leading comment\n@new_dec\ndef target(x):..."`).

**Beobachtet:** beide `status: ok`, Datei `b'@old_dec\n# leading comment\n@new_dec\ndef target(x):\n    return x\n'`. Erwartet: bei `True` nur `@new_dec` (alte Dekoratoren ersetzt), bei `False` klare Ablehnung wie bei direktem `@`-Beginn (Blank-Line-Variante wird korrekt behandelt: `\n@new_dec...` -> True ersetzt, False lehnt ab).

**Fix-Skizze:** Dekorator-Erkennung auf die erste nicht-leere, nicht-Kommentar-Zeile stuetzen (z.B. Zeilen splitten, fuehrende Leer-/Kommentarzeilen ueberspringen, dann `startswith("@")`; alternativ AST/tokenize). Tests mit fuehrendem Kommentar, mehreren Kommentaren, Blank-Zeilen.

---

### R54-A-07 | P3 | Dry-Run ignoriert Ziel-Kodierung (refactor + migration)

**Ort:** `tools/pattern.py:338-364` (`_apply_refactor_changes`), `tools/migration.py:542-557`.

**Root Cause:** Beide Dry-Run-Zweige rufen `encode_for_gate(candidate, encoding)`; gibt es `None` zurueck (Zeichen nicht in Dateikodierung, hier `€` in latin-1), wird das als "kein Syntaxproblem" behandelt (`_problem is None`, kein `denied`). Refactor meldet `would_write: true` + Preview, Migration `status: ok`, `total_matches: 1`, `file_errors: 0`, `rule_error_count: 0`. Der Apply scheitert danach mit `UnicodeEncodeError` (refactor `status: error`; migration `status: partial`, `file_errors: 1`).

**Repro:** `repro_r54a` Faelle `07a_refactor_dry_enc`, `07b_migration_dry_enc` (latin-1-Cookie-Datei, Rewrite `new_name('€', $A)`).

**Beobachtet:** `07a`: `dry_status: ok`, `dry_would_write: true`, Apply `status: error`, `error: "Failed to apply: 'latin-1' codec can't encode character '\\u20ac'..."`, Datei unveraendert. `07b`: `dry_status: ok`, `dry_match_count`/`total_matches: 1`, `dry_file_errors: 0`; Apply `partial`, `file_errors: 1`, Datei unveraendert.

**Erwartet:** Dry-Run meldet denselben Enkodier-Fehler wie Apply (`would_write: false`/Fehlertext), damit die Vorschau nicht "ok" sagt, wo der Apply sicher scheitert.

**Fix-Skizze:** `encode_for_gate`-Rueckgabe `None` im Dry-Run als Problem behandeln (z.B. `encoding_problem` aus `encode_for_gate`/`UnicodeEncodeError`-Text an `set`/`results.errors`), in `pattern.py` vor `dry_run`-Return einen Fehlerdict/`would_write: False` liefern; in `migration.py` `_gb is None` -> `_problem_dry` setzen.

---

### R54-A-08 | P3 | migration Dry-Run: Fehler im results-Array, Kopf meldet 0 Fehler/ok

**Ort:** `tools/migration.py:536-558` (v.a. `:551-557`).

**Root Cause:** Im Dry-Run werden `_denied_dry` und `_problem_dry` zwar in `rule_errors` gehaengt, aber weder `total_rule_errors` noch `errors`/`file_errors` erhoeht (anders als im Apply-Zweig, wo `file_errors += 1`). Der Report hat `errors: 0`, `error_messages: []`, `rule_error_count: 0`, `status: ok`, waehrend `results[0].errors` den Satz "dry-run würde schreiben scheitern — result would not parse (SyntaxError ...)" enthaelt.

**Repro:** `probe_edge` Fall `mg_dry_bad` (Pattern `old_name($A)`, Rewrite `new_name($A` = unbalancierte Klammer); Compare `mg_apply_bad` (`status: partial`, `file_errors: 1`).

**Beobachtet:** Dry-Run `status: ok`, `errors: 0`, `rule_error_count: 0`, `skipped_files_count: 0`, aber `results[0].errors: ["... dry-run würde schreiben scheitern — result would not parse (SyntaxError at line 2: '(' was never closed)"]`. Apply derselben Regel: `status: partial`, `file_errors: 1`, Datei unveraendert.

**Erwartet:** Konsistenter Kopfbericht: entweder `rule_error_count`/`status: partial` zaehlen oder das Feld klar als reine Vorschau kennzeichnen; ein Lauf, dessen Apply ausnahmslos scheitert, sollte im Dry-Run nicht wie fehlerfrei aussehen.

**Fix-Skizze:** Im Dry-Run einen eigenen `preview_errors`/`would_fail`-Zaehler setzen oder `total_rule_errors += 1` (dann `status: partial`); Zaehler in `report` aufnehmen.

---

### R54-A-09 | P3 | migration: symlink-only Verzeichnis still als ok/0 Treffer gemeldet

**Ort:** `tools/migration.py:164-191` (`_rule_globs`), `:384-393`, `:428-430`.

**Root Cause:** Ohne `file_glob`/`language` leitet `_rule_globs` die Endungen ueber `target.rglob("*")` ab und ueberspringt dabei `path.is_symlink()`. Enthaelt ein Verzeichnis nur symlinkte `.py`-Dateien (z.B. Link auf ein Ziel ausserhalb), ist `counts` leer -> `[]`; `rule_files` bleibt leer; die Datei erreicht nie den `skipped_symlinks`-Zweig. Ergebnis: `status: ok`, `total_matches: 0`, `skipped_symlinks: []`, `skipped_symlinks_count: 0` — der Lauf verschweigt, dass es Kandidaten gab, die absichtlich uebersprungen wurden.

**Repro:** `probe_batch_mig` Fall `mg_symlink` (`mg_symlink/link.py -> mg_symlink_out/real.py`, keine weitere Datei im Root). Gegenprobe `mg_sym_mix` (echte `a.py` + `real_b.py` + Symlinks) zaehlt die Symlinks korrekt (`total_files_changed: 2`, `skipped_symlinks` gefuellt, Ziel unveraendert).

**Beobachtet:** `mg_symlink`: `status: ok`, `errors: 0`, `total_matches: 0`, `rule_error_count: 0`, `skipped_symlinks: []`, `skipped_symlinks_count: 0`; Ziel unveraendert. Erwartet: Link in `skipped_symlinks` zaehlen oder `skipped_files`-Hinweis.

**Fix-Skizze:** In `_rule_globs` Symlinks nicht fuer die Endungsstatistik mitzaehlen (gewollt), aber bei `rule_files`-leer und vorhandenen Symlink-Kandidaten einen `skipped_symlinks`-Eintrag erzeugen bzw. `_rule_globs` Symlink-Endungen mit beruecksichtigen, damit der bestehende `fpath.is_symlink()`-Zweig sie zaehlt.

---

## WIDERLEGT (geprueft und verworfen)

| Kandidat / Pruefung | Ergebnis |
|---|---|
| latin-1 mit `# -*- coding: latin-1 -*-` + Umlaute in insert_before/insert_after/replace_body/safe_delete/move/refactor/batch-fallback/migration/rename | **haelt**: Kodierung bleibt latin-1 (Bytes `\xfc` etc.), Cookie bleibt Zeile 1/2, kein Mojibake, `compile` gruen; unmoegliche Zeichen (`€`) fuehren sichtbar zu Fehler/`partial` (nur Dry-Run-Abweichung R54-A-07) |
| UTF-8-BOM in allen Ops (auch Symbol/Dekorator in Zeile 1, `insert_before`/`after`, replace_body, safe_delete, move, refactor, batch CLI+Fallback, migration, format, rename) | **haelt**: genau ein BOM am Dateianfang, kein U+FEFF in der Mitte, Symbol gefunden, Byte-Vergleich ok |
| CRLF in allen Ops inkl. mehrzeilige Rewrites (batch CLI `_restore_uniform_line_endings`, migration, refactor, format, rename, insert/move/delete) | **haelt**: durchgehend CRLF, keine gemischten Enden, `_restore_uniform_line_endings` repariert CLI-Rewrite korrekt |
| Kein Trailing-Newline (insert_before/after, replace_body, safe_delete, move, refactor, batch CLI+Fallback, migration) | **haelt**: kein zusaetzlicher Abschlussumbruch, Bytes verglichen |
| Dateimodus 0444 (insert_before/after, replace_body, safe_delete, move, refactor, format, migration, batch-Fallback) | **haelt**: Modus bleibt `0o444` (atomarer Replace via `write_source`); batch-CLI scheitert sichtbar an Schreibrechten (kein stiller Teilschritt) — kein Befund |
| Symlink-Datei-Guard in insert_before/after, replace_body, safe_delete, move, refactor (Einzel + Verzeichnis), format, rename, batch-Fallback, batch-CLI, migration | **haelt**: `Write denied`/`partial`/`skipped_symlinks`, Ziel unveraendert, Link bleibt Link (refactor-Directory-Fall `08_rf_dir_sym`: `errors: 1`, echtes Ziel unveraendert). Einzige Luecke: `action` -> R54-A-05 |
| `source==target` bei move | **haelt**: klare Fehlermeldung, keine Datei geschrieben |
| `dry_run` Default vs `False` (insert_before/after, replace_body, safe_delete, move, refactor, migration, format, rename) | **haelt**: Default schreibt nichts (sha identisch), `False` schreibt; Apply-Gate-Fehler auch im Dry-Run sichtbar bei insert/replace (`| R43-W4-P3-03`) |
| Dekorator-Spanne mehrzeilig mit `)`/`]` in Strings und Kommentaren (safe_delete/insert_before/insert_after/replace_body), inkl. Latin-1/BOM/CRLF | **haelt**: R53-01-Fix wirkt; keine Waise-Dekoratoren, Nachbarfunktionen intakt |
| R53-26-Vertrag `include_decorators` fuer direkte `@`-Zeile / ohne `@` / Blank-Zeile | **haelt** ausser Kommentar-Variante R54-A-06 |
| R53-28 move Trailing-Leerzeilen | **haelt**: `def existing...\n\n\n` bleibt erhalten, nur Trennspacing vor Symbol ergaenzt |
| R53-27 migration Symlink ausserhalb Root (mit normaler Datei im Root) | **haelt**: `skipped_symlinks` zaehlt, Ziel unveraendert (nur symlink-only Luecke R54-A-09) |
| batch-CLI Symlink ausserhalb des Scan-Roots | **haelt**: CLI scannt Symlink nicht (`files_changed 0`), Ziel unveraendert (entgegen der Notiz in R53-A, die einen Link im Scan-Root mit Ziel im Root meinte) |
| batch-Fallback latin-1 / BOM / CRLF / kein Trailing-Newline | **haelt** (Kodierung/Modus/Zeilenenden erhalten, Ziel bei Symlink unveraendert) |
| `action`-Argumentvalidierung `end_line < line` | **haelt** (R53-33-Wrapper greift; im Namespace-Dispatcher uebersprungen nur bei fehlender Datei) |
| `_restore_uniform_line_endings` via `Path.write_bytes` (nicht atomar, schluckt OSError) | als Risiko notiert, aber im normalen Ablauf (Modus/Kodierung/Inhalt) kein reproduzierbarer Fehler; nicht als Befund gefuehrt |

## Zahlen

- Gepruefte Fall-Aufrufe: 157 (145 RESULT-Messungen + 12 REPRO-Checks), 12 Probeskripte, 21 Fixture-Gruppen; jede Schreibprobe mit sha256, `stat`-Modus, `is_symlink`, Zeilenendzaehler, UTF-8/latin-1-Dekodierbarkeit und `compile()`/Parse-Check nachgemessen.
- Befunde: 9 (1 P1, 5 P2, 3 P3) — alle mit ausfuehrbarem Repro unter `~/.hermes/cache/scratch/r54/a/`.
- Kein Produktcode geaendert, kein `git add/commit`; Arbeitsbaum vor Bericht `git status --short` leer.
