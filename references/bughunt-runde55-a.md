# Bughunt Runde 55 — Achse A (Schreibpfade) — code_intel 0.6.164

Hunt-only-Runde: kein Produktcode angefasst, kein Commit. Basis: HEAD `263b851`, Fixwelle 54 `26c6567` (Basis `8466c8e`).
Harness je Probe: `env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) TMPDIR=/dev/shm /home/jo/.hermes/hermes-agent/venv/bin/python3 <skript>`; erste Zeile `code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py`; `code_intel._fmt.set_output_mode("json")`; Katalog via `ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)`.
Alle Fixtures/Probes: `~/.hermes/cache/scratch/r55/a/`; Messwerte-Tabelle: `.../results.tsv`; Logs: `a01.log`, `a05.log`, `ev.log`, `sym2_cli.log`, `sym2_fb.log`, `rb.log`, `spans.log`, `batch_cli.log`, `batch_fb.log`, `migref.log`, `fmt.log`, `rename.log`, `edge.log`, `bom.log`, `matrix.log`, `diff.log`.

## Befunde

| ID | Sev-Vorschlag | Titel | Datei:Zeile |
|---|---|---|---|
| A-01 | P2 | `replace_body` auf CR-only: neuer Dekorator ersetzt alten nicht — alter + neuer Dekorator gleichzeitig im Code (`status ok`) | `tools/ast_edit_tools/replace_body.py:286` |
| A-02 | P2 | PEP-263-Cookie in Zeile 2 einer CR-only-Datei mit leerer Zeile 1 wird nicht erkannt -> `replace_body` schreibt UTF-8 unter latin-1-Cookie (Mojibake `'Ã¤'`, `status ok`) | `_offsets.py:136` |
| A-03 | P3 | `_line_starts`-Delegation an `_offsets.line_starts` laesst in `_apply_edits_by_file` eine Zeile hinter dem Dateiende zu (EOF-Sentinel), Edit wird still am EOF angehaengt statt abgelehnt | `lsp/bridge/server.py:377,403` |
| A-04 | P2 | `code_batch_refactor` folgt einer Symlink-Wurzel (Symlink-Verzeichnis als `path` oder Symlink im Elternpfad einer Datei) und schreibt ausserhalb des uebergebenen Baums; `guard_write_in_root` vergleicht gegen das aufgeloeste Ziel (`status ok`) | `tools/batch.py:1028,1125` (Fallback `:411`) |
| A-05 | P3 | CR-only-Methodenrumpf mit flachem `new_body`: R41-A7-Rettung (`_shift_body`) splittet an `\n` und scheitert -> sichtbare Absage, wobei LF-Kontrolle schreibt | `tools/ast_edit_tools/replace_body.py:74,333` |

### A-01 | P2 | replace_body: Doppel-Dekorator auf CR-only

- **Datei:Zeile:** `tools/ast_edit_tools/replace_body.py:286` (`_tree2 = _p2.parse(source_bytes)`), Bedingung `:291/:308`.
- **Repro:** `cd ~/.hermes/cache/scratch/r55/a && env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins FIXROOT=$PWD/fix/a01 TMPDIR=/dev/shm /home/jo/.hermes/hermes-agent/venv/bin/python3 probe_a01` (Fixture `fix/a01/cr_only/m.py`, Gegenprobe `fix/a01/crlf_control/m.py`).
- **Messwerte vorher -> nachher:** cr_only `sha 5a458030a4ac -> 8136fc3455bb`, Modus `0o664 -> 0o664`, Zeilenenden `crlf/lf/cr 0/0/6 -> 0/0/7`, `py_compile True -> True`; Inhalt danach `b'@old_dec\r@new_dec\rdef target(x):\r    return 9\r\rdef after():\r    return 2\r'`. CRLF-Kontrolle `9514fc88998d -> 5aba232d15c6`, `6/0/0 -> 6/0/0`, `@old_dec` korrekt durch `@new_dec` ersetzt.
- **Root Cause:** Der Dekorator-Start wird fuer `include_decorators=True` mit einem **rohen** `_p2.parse(source_bytes)` bestimmt. Tree-sitter kennt nur `\n`; in CR-only liefert der Baum `ERROR`, `named_descendant_for_byte_range` findet `identifier` mit Parent `ERROR` statt `function_definition` unter `decorated_definition` -> `_decorator_span_start` bleibt `None`; `start_byte` bleibt am `def`, der alte Dekorator bleibt stehen. `_find_symbol_in_ast` liefert bereits `decorator_start_byte` (normiert via `_prepare_parse`) — Beleg in `ev.log`: `EVID info decorator_start_byte=0`, `raw_parse root module error True node_at identifier parent ERROR`, `norm_parse ... parent decorated_definition`.

### A-02 | P2 | CR-only: Cookie in Zeile 2 mit leerer Zeile 1 ignoriert (Mojibake)

- **Datei:Zeile:** `_offsets.py:136` (`for line in raw.split(b"\n", 2)[:2]:`), `detect_encoding` `:175`.
- **Repro:** `cd ~/.hermes/cache/scratch/r55/a && env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins FIXROOT=$PWD/fix/ev TMPDIR=/dev/shm /home/jo/.hermes/hermes-agent/venv/bin/python3 probe_ev` (Fall `ev_cookie`; Fixture `fix/ev/ev_cookie/m.py`).
- **Messwerte vorher -> nachher:** Start `b'\r# -*- coding: latin-1 -*-\rdef target(x):\r    return x\r'` (`sha c7483ddd4889`, `0/0/4`) -> `b"\r# -*- coding: latin-1 -*-\rdef target(x):\r    return '\xc3\xa4'\r"` (`sha 5c3a7f323b7d`, `0/0/4`, Modus `0o664`, `py_compile True`). `replace_body(new_body="... return 'ä'")` meldet `status ok`; `ast` liest Konstante `'Ã¤'`. Gegenprobe gleicher Inhalt mit LF: `_detect_source_encoding` = `latin-1`.
- **Root Cause:** `_cookie_encoding` splittet nur an `b"\n"`; bei CR-only ist die ganze Datei ein Stueck. Bei leerer Zeile 1 beginnt es mit `\r`, die Regex `^[ \t\f]*#...` matcht nicht -> `detect_encoding` faellt auf UTF-8 (ASCII-Original) -> `new_body` mit `ä` wird UTF-8 kodiert, obwohl Python/PEP 263 den Cookie in Zeile 2 als latin-1 wertet (mit `compile(raw)` auf `\xe4` gegengeprueft). (Mit Shebang/Kommentar in Zeile 1 wirkt der `.*?`-Match zufaellig ueber `\r` hinweg.)

### A-03 | P3 | `_apply_edits_by_file` akzeptiert Out-of-Range-Zeile am Dateiende ohne Trailing-Newline

- **Datei:Zeile:** `lsp/bridge/server.py:377` (Delegation `return line_starts(content)`) und `:403-404` (Pad `lines_arr += [""]` auf `len(starts)`), Zugriff `:409-416`.
- **Repro:** `probe_ev` Fall `ev_ls` (Fixture `fix/ev/ev_ls/m.py`, Inhalt `a = 1` ohne Trailing-Newline).
- **Messwerte vorher -> nachher:** `b'a = 1'` (`sha b5bc1ffd9091`, `0/0/0`) -> `b'a = 1\n# inserted\n'` (`sha bdc521b4525c`, `0/1/0`), `py_compile True->True`; `_apply_edits_by_file({fp: [{range line 1 char 0 -> line 1 char 0}]})` liefert `status: ok`. Vor R54 (`8466c8e`: `starts=[0]`, `lines_arr=["a = 1"]`) war `ln=1 >= len(starts)` -> `ValueError("edit line 1 out of file (file has 1 lines)")`.
- **Root Cause:** `_offsets.line_starts("a = 1")` liefert `[0, 5]`; der zweite Eintrag ist nur bei einem Schluss-Umbruch eine gueltige LSP-Leerzeile. Die neue R54-Polsterung in `_apply_edits_by_file` prueft nicht, ob die Datei mit einem Umbruch endet; `_offset(1,0)` wird zu `len(content)` und haengt Text an. `position_to_offset` hat den `endswith("\n")`-Check weiterhin — nur dieser Pfad umgeht ihn.

### A-04 | P2 | `code_batch_refactor`: Symlink-Wurzel/Eltern-Symlink umgeht Confinement

- **Datei:Zeile:** `tools/batch.py:1028-1029` (`directory`/`scan_root` bleiben symlink-Pfade; `abspath`), `:1059` (`guard_write(directory)` loest auf), `:1125` (`guard_write_in_root(candidate, directory)`), Fallback-Resolve `tools/batch.py:411` (`root = Path(directory).expanduser().resolve()`), CLI-Apply `:1153`.
- **Repro:** `cd ~/.hermes/cache/scratch/r55/a && rm -rf fix/sym2_cli fix/sym2_fb && mkdir -p fix/sym2_cli/proj fix/sym2_fb/proj && env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins FIXROOT=$PWD/fix/sym2_cli/proj TMPDIR=/dev/shm /home/jo/.hermes/hermes-agent/venv/bin/python3 probe_sym2` (CLI) und dieselbe Zeile mit `CODE_INTEL_NO_AST_GREP=1 FIXROOT=$PWD/fix/sym2_fb/proj` (Fallback). Fixtures: `fix/sym2_cli/proj/dlink1 -> ../outside/d1` (`a.py`), `fix/sym2_cli/proj/sub/plink -> ../../outside` (`out2.py`).
- **Messwerte vorher -> nachher:** Beide Faelle (`batch_dir`, `batch_parent_symlink_file`) `status ok, files_changed=1`; Ziel jeweils ausserhalb `FIXROOT` (`.../sym2_cli/outside/d1/a.py`, `.../outside/out2.py`): `b'old_fn()\n'` (`sha e1c7d8c9cab7`, `0/1/0`, Modus `0o664`) -> `b'new_fn()\n'` (`sha 70b7d214b0c0`, `0/1/0`, `py_compile True`), Symlink bleibt Symlink. CLI und Fallback identisch. Kontrolle `replace_body` mit Eltern-Symlink: `status error Write denied ... directory '.../dlink4' is a symlink`, Ziel unveraendert (`sha 65f843e51bd5`).
- **Root Cause:** Der Symlink-Root wird nirgends mit `reject_symlink_target(path)` abgelehnt. `guard_write_in_root` ruft `is_within_root`, das **beide** Seiten (`_resolved(filepath)`, `_resolved(root)`) realpath-aufloest; ist `directory` selbst (oder ihr Elternpfad) ein Symlink, wird das fremde Ziel zur Vergleichswurzel -> `True`. Die ast-grep-CLI folgt dem Symlink-Argument und schreibt; der Text-Fallback loest `scan_root` in `_fallback_scan` auf. Ein reiner Datei-Symlink mit Ziel innerhalb des Elternroots wird ebenfalls beschrieben (Matrix `batch_cli_file_symlink`, Ziel `fix/matrix/outside/out.py`); Ziel ausserhalb des Elternroots wird dagegen sichtbar abgelehnt (`sym2_cli.log` `batch_file`). R33-C5-Kommentar (`:961-965`) bezweckt genau die Vermeidung fremder Verzeichnis-Writes, erreicht das aber nicht.

### A-05 | P3 | CR-only: flacher Methodenrumpf scheitert an `_shift_body.split("\n")`

- **Datei:Zeile:** `tools/ast_edit_tools/replace_body.py:74` (`lines = text.split("\n")` in `_shift_body`), Aufruf `:333`.
- **Repro:** `probe_a05` mit `FIXROOT=$PWD/fix/a05` (Fixtures `fix/a05/cr_only/m.py`, `fix/a05/lf_control/m.py`; identischer CR-only-Fall auch in `fix/bom/cr_method_flat/m.py`, Log `bom.log`).
- **Messwerte vorher -> nachher:** cr_only: `status error`, `Refused, result would not parse (SyntaxError at line 3: expected an indented block after function definition on line 2)`, `sha 0b230429dad9` unveraendert, Modus `0o664`, `0/0/6`, `py_compile True`. LF-Kontrolle: `status ok`, `sha b3049ac1c582 -> 52679f939841`, `0/6/0`, Rumpf korrekt auf 8 Spalten (`b'...\\n        return 9\\n...'`), `py_compile True`.
- **Root Cause:** R54-01 normalisiert `new_body` vorab auf `\r`; `_shift_body` zerlegt aber nur an `\n` -> eine Zeile -> `len(lines) < 2` -> unveraendert; der Parse-Fehler bleibt, die R41-A7-Rettung greift nicht. Kein Schaden (Absage), aber CR-only-Paritaetsluecke der Schreib-Op.

## WIDERLEGT (geprueft und verworfen)

- **CR-only/CRLF/LF-Matrix der uebrigen Schreibpfade** (replace_body ohne neuen Dekorator, safe_delete, insert_before/after, move, refactor, batch CLI+Fallback, migration, format-CLI, rename, action): Zeilenenden und `compile()` korrekt; keine stillen Verluste. Belege `spans.log`, `batch_cli.log`, `batch_fb.log`, `migref.log`, `fmt.log`, `rename.log`, `bom.log`, `matrix.log`.
- **BOM + CRLF/CR, Multibyte, Dekorator in Zeile 1** (insert/safe_delete/replace_body): genau ein BOM vorn, kein U+FEFF in Mitte, Spannen korrekt, CR-only-Methode mit korrekt voreingeruecktem Block schreibt sauber (`bom.log`). Dekorator-Duplikat in `bom_cr_rb` ist A-01, nicht BOM-spezifisch.
- **Kodierungsmatrix** latin-1 mit Cookie (Zeile 1), cp1252 mit Euro, UTF-8-BOM, UTF-16/UTF-32-Ablehnung, Cookie-Zeile-2-mit-Shebang CR-only: kodierungserhaltend bzw. sichtbarer Fehler, Datei unveraendert (`ev.log`, `edge.log`, `rb.log`, `migref.log`). UTF-16 wird von replace_body/insert_before/insert_after/safe_delete mit `Editing utf-16 files is not supported` abgelehnt.
- **Offset-/Spannenmap `_prepare_parse`/`_find_symbol_in_ast`**: 80 Zufallsfixtures (UTF-8/latin-1/BOM x LF/CRLF/CR, Umlaute/Emoji vor dem Symbol, Dekorator ja/nein) — 0 Abweichungen bei `start_byte`, `decorator_start_byte`, `_detect_newline` vs. `detect_newline_text` (`diff.log`). `_expand_symbol_span`-Kommentar-/Dekoratorspannen in CR-only, BOM+CRLF, latin-1: Nachbarfunktionen, Kommentare und Leerzeilen korrekt behandelt (`spans.log`, `bom.log`).
- **Modus/Dry-Run**: 0600 bleibt bei replace_body/insert_before/insert_after/safe_delete/move/batch CLI+Fallback/migration/format/rename erhalten; 0444 bleibt erhalten (write_source) bzw. batch-CLI scheitert sichtbar mit rc=6; `_restore_uniform_line_endings`-CR-Zweig stellt CR-only nach Multiline-Rewrite wieder her (`batch_cli.log` `cr_only_multi_rewrite` 0/0/3). Dry-Run-Default aller 8 Write-Ops: SHA identisch (`matrix.log`). Migration-Modus in `edge.log` nur wegen Datei-statt-Verzeichnis-Eingabe nicht gemessen, Fall in `migref.log` belegt Inhalt/Enden.
- **Symlink-Dateien in normalen Pfaden**: replace_body/insert/safe_delete/move/refactor-Einzeldatei/format/rename/action/batch-Fallback+CLI mit Datei-Symlink ausserhalb -> `Write denied`/`partial`/`skipped_symlinks`, Ziel unveraendert, Link bleibt (`matrix.log`, `sym2_*.log`). Nur die Symlink-Wurzel/Eltern-Symlink-Faelle in A-04 und die dokumentiert erlaubte Symlink-Verzeichnis-Arbeitswurzel bei `refactor` (`tools/refactor_extractor.py:316-325`) folgen dem Link.
- **refactor/migration mit Symlink-Verzeichnis als `path`**: schreiben in das Link-Ziel (`sym2_cli.log refactor_dir/migration_dir`). Bei `refactor` ist das per Kommentar als Arbeitswurzel ausdruecklich erlaubt; `migration` loest den Root identisch auf. Als Design-/Vertragsfrage notiert, nicht als separater Defekt gezaehlt.
- **Batch-Einzeldatei-Symlink mit Ziel innerhalb des Elternroots**: wird durchgelassen (`matrix.log`), Ziel innerhalb Root; R54-A hatte diese Konstellation als „Symlink ausserhalb des Scan-Roots" bereits als haltend notiert. Nur Ziel-ausserhalb-Root via Symlink-Verzeichnis/Elternpfad ist A-04.
- **`_restore_uniform_line_endings`-Schreibweise** (`Path.write_bytes`, nicht atomar, OSError geschluckt): wie R54-A bereits als Risiko notiert; im gemessenen Matrix-Lauf kein reproduzierbarer Inhaltsfehler, kein neuer Befund.

## Zahlen

- 17 Probeskripte/Fresh-Prozess-Laeufe, ~210 gemessene Einzeloperationen (SHA, Modus, Zeilenendzaehler, UTF-8/latin-1-Dekodierbarkeit, `compile()`/`py_compile`), ausschliesslich unter `~/.hermes/cache/scratch/r55/a/`.
- 5 Befunde (0 P1, 3 P2, 2 P3). Kein Produktcode geaendert; einzige neue Datei im Repo ist dieser Bericht.
