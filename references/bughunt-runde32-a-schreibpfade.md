# Bughunt Runde 32 — A: die sechs ungeprueften Schreibpfade

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `0895e28` (VERSION 0.6.90,
`main`, Baum clean ausser `references/`) · gemessen gegen die Live-Kopie
`/home/jo/.hermes/plugins/code_intel` (0.6.90, identisch)
· Harness `/home/jo/.hermes/cache/scratch/r32/a/probe.py`
· Fixtures **nur** unter `/home/jo/.hermes/cache/scratch/r32/a/sets/<Fall>/`
· Rohdaten `/home/jo/.hermes/cache/scratch/r32/a/results.json`, Lauf-Log `.../run.log`

## Aufbau

52 Faelle, jeder Aufruf durch den **echten Dispatcher**: `namespaces.build_catalog` +
`build_tool_specs`, `_fmt.set_output_mode("json")`, `code_edit` mit `op=` — nicht durch die
Tool-Funktionen direkt. Frischprozess je Lauf:

```
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/.hermes/plugins \
  HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 \
  /home/jo/.hermes/cache/scratch/r32/a/probe.py [FALL,FALL,...]
```

Je Fall nach dem Aufruf automatisch: SHA-256 (16 Stellen) vor/nach je Datei, Zeilendiff
(`difflib.SequenceMatcher`, gezaehlte +/-Zeilen), `py_compile`-rc, `import`-rc des
importierenden Moduls, UTF-8-Dekodierbarkeit, CRLF-/Lone-LF-Zaehler, Dateimodus,
vorhandene `<datei>.bak`, neu entstandene Dateien. `git status` der Werkstatt am Ende:
`?? references/bughunt-runde32-preflight.md` (plus dieser Bericht), sonst leer — Fixtures
liegen ausserhalb des Repos. Umgebung: Python 3.13.5; Formatter vorhanden `ruff 0.15.18`
und `black 26.10.1` (`/home/jo/.local/bin`), `prettier` fehlt; LSP `pylsp`.

Fall-IDs: `I*` = insert_before/insert_after, `M*` = move, `D*` = safe_delete,
`F*` = format, `G*` = migration. Buchstaben in der Nummer (I1b) sind Kontrollvarianten.

## Falltabelle

| Fall | Erwartung | Messwert | Urteil |
|---|---|---|---|
| I1 | UTF-8-Kontrolle: Einschub vor `b`, rc=0 | `ok`; a.py `c1490fd663e23158`→`a2f4d02c53dc6dd4` (2Z); `py_compile` 0; `import a` 0; kein `.bak`; Reihenfolge a,inj,b | **OK** |
| I1b | Einschub nach `b` | `ok`; a.py `c1490fd663e23158`→`ebc71e3ada0ef1e2` (2Z); `py_compile` 0 | **OK** |
| I2 | latin-1 bleibt byte-gleich | `ok`; legacy.py `503d6a30510a5ac9`→`d8f8863056b1fc4d` (3Z); `py_compile` 0; `byte_exact_latin1=False`; latin-1-Sicht: `"GrÃ¶Ã\x9fe in Âµm."` | **BEFUND A2** |
| I2b | latin-1 bleibt erhalten | `ok`; legacy.py `c5d6377068b23ba7`→`77be316187e04c15` (3Z); `py_compile` 0; `byte_exact_latin1=False` | **BEFUND A2** |
| I2c | Umlaut-Identifier bleibt, rc=0 | `ok`; legacy.py `c5d6377068b23ba7`→`8ae389d764ea5c73` (2Z); `py_compile` **1** `invalid character '¶' (U+00B6)`; `identifier_intact=False` | **BEFUND A2** |
| I3 | CRLF erhalten, kein lone LF | `ok`; crlf.py `cd990287b60ea1f3`→`57f574b4d192467a` (2Z); `py_compile` 0; `crlf=6`, `lone_lf=2`, `mixed=True` | **BEFUND A4** |
| I3b | CRLF erhalten | `ok`; crlf.py `cd990287b60ea1f3`→`7f9f9955cf91385e` (2Z); `py_compile` 0; `lone_lf=2` | **BEFUND A4** |
| I4 | BOM genau einmal, am Anfang, rc=0 | `ok`; bom.py `042008a518e18755`→`f5b2159b9580544a` (4Z); `head4 efbbbf64`; BOM-Zaehler 1; `py_compile` 0 | **OK** |
| I5 | Fehler, Datei unveraendert, kein `.bak` | `error` `Cannot write file: [Errno 13] Permission denied`; Datei byte-gleich (48 B, `py_compile` 0), Modus `0o444`; **`a.py.bak` bleibt liegen** (48 B, `0600`) | **BEFUND A5** |
| I6 | Symlink abgelehnt, real unveraendert | `error` `Write denied: '…/link.py' is a symlink to '…/real.py'`; real.py sha `c1490fd663e23158` gleich, Link bleibt Link | **OK** |
| I7 | newline=False: Trenner fehlt, Vertrag? | `ok`; a.py `c1490fd663e23158`→`4fe972e99b9c616d` (4Z); `py_compile` **1**; Text `return xdef inj():` | **BEFUND A15** |
| I8 | ohne name_path Modul-Funktion, name_path Methode | `ok`; `MARKER = 1` auf Zeile 1 (vor Modul-`target`); `C/target` im dry_run gefunden; `py_compile` 0 | **OK** |
| I9a | Einschub VOR `@deco` | `ok` "before function 'target' (line 9)"; Einschub auf Zeile **8**, `@deco` Zeile 7 → `@deco` steht jetzt vor `def inj`; `py_compile` 0 | **BEFUND A1** |
| I9b | Einschub nach Rumpf | `ok`; inj nach `target`; `py_compile` 0 | **OK** |
| I9c | `__future__` bleibt Direktive, rc=0 | `ok`; `from __future__` bleibt Zeile 2, `CONST` Zeile 4; `py_compile` 0 | **OK** |
| I9d | Methode: Spalte-0-Einschub, rc? | `ok` "before method 'b' (line 5)"; Text: `    def inj():` auf Spalte 0 nach Klassenrumpf, `def b` danach eingerueckt → `py_compile` **1** `IndentationError` | **BEFUND A3** |
| I11 | Symbol fehlt: Fehler, keine Aenderung | `error` `Symbol 'nixda' not found`; keine Datei geaendert | **OK** |
| M1 | Symbol wandert, Importe ok | `ok`; a.py `141b739c9b01069b`→`2d161de692f7e000` (3Z), b.py `d4e51452e4fcf07b`→`74180da8d3505943` (3Z); `py_compile` 0/0; `import use` 0; kein `.bak` | **OK** (Form: A16) |
| M2 | Dekorator wandert mit oder Fehler | `ok` "Moved function 'target'"; a.py endet `@deco\n\n` → `py_compile` **1** `SyntaxError`; b.py ohne `@deco`, `py_compile` 0 | **BEFUND A6** |
| M3 | dry_run: kein Schreiben, Diff | `ok` `dry_run=True`; beide SHA gleich; `diff` 214 Zeichen | **OK** |
| M4 | Ziel fehlt: Fehler, Quelle gleich | `error` `Target file not found`; pre == post | **OK** |
| M5 | Umlaute bleiben in Zielkodierung | `ok`; a.py `dfe74927958658dd`→`3da2ce9be5d1a2dd`, b.py `708aa64e0fd0a443`→`f815a74d26ef8599` (je 4Z); `py_compile` 0/0; b.py: `"Grï¿½ï¿½e fï¿½r Maï¿½."`, 4×U+FFFD, 0 latin-1-Umlautbytes | **BEFUND A7** |
| M5b | Identifier bleibt, Ziel parsebar | `error` `Symbol 'größe' not found` — die Op findet den Umlaut-Namen in der latin-1-Datei nicht | **BEFUND A7** |
| M6 | Fehler + Rollback, keine `.bak`-Reste | `error` `Cannot write …/b.py … bereits geschriebene Dateien zurückgerollt`; a.py sha `141b739c9b01069b` unveraendert, b.py `0o444`; `bak=[]` | **OK** |
| M7 | gleiche Datei: Ablehnung oder unveraendert | `ok` "Moved function 'target' from a.py:4 to a.py."; a.py `141b739c9b01069b`→`c373c3ae73c3cf8b` (3Z), `def_count=2` | **BEFUND A9** |
| M8 | Klasse parsebar, Methode in b | `ok`; a.py `d8bdd87c467840d6`→`9173288a9e194563` (3Z, endet `    \n`), b.py `07dbf66c3451eb0c`→`3680760089c5461b` (3Z, `def b(self)` auf Spalte 0); `py_compile` 0/0; `import b` 0 | **OK** (Form: A16) |
| M10 | Ziel ohne Newline bleibt parsebar | `ok`; b.py `ec49aa889a385452`→`74180da8d3505943`; `py_compile` 0 | **OK** |
| D1 | safe:false, keine Aenderung | `ok` `safe=False` `2 external reference(s) found`; keine Datei geaendert | **OK** |
| D2 | kein Waisen-`@deco`, rc=0 | `ok` `Deleted function 'target'`; a.py endet `@deco\n\n` → `py_compile` **1** `SyntaxError` | **BEFUND A8** |
| D3 | Kommentar-Waise? Datei parsebar | `ok` `safe=False` `1 external reference(s)` — der Kommentartext `# wichtige Notiz zu target` zaehlt als Referenz; keine Aenderung | **OK** (A13) |
| D3b | Kommentar-Waise sichtbar, parsebar | `ok`; a.py `26563d406684a88c`→`755adbb08ea58b39` (4Z); Kommentar bleibt, 3 Leerzeilen davor; `py_compile` 0 | **BEFUND A13** |
| D4 | Datei endet sauber | `ok`; a.py `759f06bd500f94ae`→`03fc7a4994288942` (3Z); **7** abschliessende Newlines; `py_compile` 0 | **BEFUND A13** |
| D5 | dry_run schreibt nicht | `ok` `dry_run=True`; keine Datei geaendert | **OK** |
| D6 | Fehler, Datei unveraendert, kein `.bak` | `error` `Cannot write file: [Errno 13] Permission denied`; sha `b195c04c0dfe5946` gleich, `0o444`; **`a.py.bak` bleibt liegen** (55 B) | **BEFUND A5** |
| D7 | klarer Fehler | `error` `Symbol 'nixda' not found`; keine Aenderung | **OK** |
| F1 | status != ok ohne Formatter | `error` `ruff not found — install it to enable CLI formatting fallback` (PATH=`/nonexistent`); Datei unveraendert | **OK** |
| F1b | status != ok, kein applied | `error` `Could not auto-detect language` (`.rb` nicht in der Endungsliste) | **OK** |
| F1c | status != ok ohne Formatter | **`ok`** mit Feld `error="No LSP bridge available for language=cobol"` + `hint`; Datei unveraendert | **BEFUND A11** |
| F2 | formatiert, Modus erhalten, idempotent | `ok` `applied=True has_changes=True method=cli_fallback formatter=ruff`; u.py `792013337a288ab6`→`64545701caa5b428` (4Z); Modus `0o664`; 2. Lauf `has_changes=False`, sha gleich | **OK** |
| F3 | dry_run schreibt nicht | `ok` `dry_run=True has_changes=True`; keine Datei geaendert; Diff 7 Zeilen | **OK** |
| F4 | Syntaxfehler: Fehler, unveraendert | `error` `ruff … (exit 2): Failed to parse …:1:12`; sha gleich | **OK** |
| F5 | 0444 respektiert oder Modus bleibt | `ok` `applied=True`; u.py `792013337a288ab6`→`64545701caa5b428`, Modus **`0o444` bleibt**; kein Hinweis in der Antwort | **BEFUND A14** |
| F6 | klarer Fehler | `error` `Path not found` | **OK** |
| F7 | keine Aenderung, kein applied | `ok` `has_changes=False` `No changes needed`; sha gleich | **OK** |
| G1 | Aufruf umbenannt, files_changed=1 | `ok` `total_files_changed=1 total_matches=1 errors=0`; m.py `a45c110f4a33d09c`→`fda94f0fd0825e89` (2Z); `def alt` bleibt (Pattern `alt($A)` trifft Aufrufe) | **OK** (Pattern-Semantik) |
| G2 | latin-1 bleibt, keine Ersatzzeichen | `ok` `total_files_changed=1`; m.py `9605867e8e422ff5`→`8467106b6c51cb99` (2Z); **`byte_exact_latin1=True`**, `py_compile` 0 | **OK** |
| G3 | CRLF erhalten | `ok`; m.py `ede6c38993b19281`→`840d348e299d6af7` (2Z); `crlf=5`, `lone_lf=0` | **OK** |
| G4 | 0444 respektiert oder Modus bleibt | `ok` `total_files_changed=1 errors=0`; m.py `1d8ccf5adbc359ae`→`911aa90d79f04fdc`, Modus **`0o444` bleibt** | **BEFUND A14** |
| G5 | Symlink uebersprungen, real einmal | `ok` `total_files_changed=2 errors=0`; real.py `1d8ccf5adbc359ae`→`911aa90d79f04fdc`; **`link.py` ist danach keine Symlink mehr** (`is_link=False`, `is_file=True`, Inhalt = Kopie) | **BEFUND A10** |
| G6 | `new(2, 1)`, kein literales `$A` | `ok` `total_files_changed=1`; m.py `a388e7c9a95a11ee`→`517d4f7d71f53c61` (2Z); `x = new(2, 1)`, `dollar_left=False`; `py_compile` 0 | **OK** |
| G7 | Teilzustand klar gemeldet | `ok` `total_files_changed=2 errors=0`; x.py `1d8ccf5a…`→`911aa90d…`, y.py **0444** `0dc53f8f…`→`06334e27…` — beide geschrieben | **BEFUND A14** |
| G8 | Backup vorhanden oder dokumentiert | `ok` `total_files_changed=1`; `CODE_INTEL_BACKUP_DIR` leer, kein `.bak` neben der Datei | **BEFUND A12** |

## Befunde

### R32-A1 (P1) — `insert_before` setzt hinter vorhandene Dekoratoren; die Funktion verliert ihren Dekorator, `status: ok`

**Datei:Zeile** `tools/ast_edit_tools/insert.py:68` (`insert_at = symbol_info["start_byte"]`).
Ursache: `tools/symbol_queries.py:39-44` bindet `@def` an die innere `function_definition`;
`tools/ast_edit_tools/base.py:124` uebernimmt deren `start_byte`. Die `decorated_definition`
beginnt eine Zeile frueher und wird nie verwendet.

**Reproducer** (I9a): Datei `dec.py` mit `def deco`, dann `@deco` / `def target(x)`;
`code_edit op=insert_before symbol=target code="def inj():\n    return 0"`, `dry_run=False`.

**Messwerte**

```
@deco            <- Zeile 7
def inj():       <- Zeile 8, Einschub
    return 0
def target(x):   <- Zeile 9, jetzt OHNE @deco
```

`status: ok`, Antwort sagt "Inserted code before function 'target' (line 9)." (die genannte
Zeile ist die `def`-Zeile, eingefuegt wurde Zeile 8), `py_compile` rc=0. `@deco` dekoriert
jetzt `inj`. Bei `@app.route`, `@pytest.fixture`, `@dataclass` ist die Registrierung damit
still weg — die Datei bleibt syntaktisch gueltig, das Verhalten aendert sich.

**Erwartung vs. Messwert** Erwartet: Einschub vor der ersten Dekoratorzeile (oder Ablehnung).
Gemessen: Einschub zwischen Dekorator und `def`, `status: ok`.

**Fixvorschlag** `_find_symbol_in_ast` zusaetzlich `outer_start_byte`/`outer_start_line`
liefern (`def_node.parent.type == "decorated_definition"` → `parent.start_byte`), und
`insert_before`/`insert_after`/`move`/`safe_delete` auf diesen Bereich umstellen; die
Antwortzeile aus demselben Wert fuellen.

### R32-A2 (P1) — `insert_before`/`insert_after` kodieren den Einschub hart als UTF-8: latin-1-Dateien werden gemischt bzw. unparsebar

**Datei:Zeile** `insert.py:69` (`code.encode("utf-8")`) und `insert.py:93`
(`target.write_bytes`), identisch `insert.py:179`/`:203` fuer `insert_after`. Die Datei-
Kodierung wird nie bestimmt, obwohl `_offsets.detect_encoding`/`write_source` existieren.

**Reproducer** (I2, I2b, I2c): `legacy.py` mit `# -*- coding: latin-1 -*-` und `"""Modul für
Größen."""` als latin-1-Bytes; Einschub mit `"Größe in µm"` (I2) bzw. `def größe():` (I2c).

**Messwerte**

| Fall | Einschub | Ergebnis | `py_compile` |
|---|---|---|---|
| I2 | Docstring `Größe in µm` | `status: ok`; Datei gemischt; latin-1-Sicht `GrÃ¶Ã\x9fe in Âµm` | 0 |
| I2b | Docstring `Größe` | `status: ok`; `byte_exact_latin1=False` | 0 |
| I2c | Identifier `größe` | `status: ok`; `def grÃ¶Ãe():`; `identifier_intact=False` | **1** `invalid character '¶' (U+00B6)` |

I2c zeigt die harte Variante: die Datei ist nach `status: ok` nicht mehr importierbar.
I2/I2b sind stiller Textschaden (Umlaute dauerhaft ersetzt).

**Erwartung vs. Messwert** Erwartet: Einschub in der Kodierung der Zieldatei (so wie
`replace_body` es seit R31-03 macht). Gemessen: UTF-8-Bytes in einer latin-1-Datei.

**Fixvorschlag** `text, enc = read_source(target)`, `code.encode(enc)` mit `UnicodeEncodeError`
→ `fmt_err`; schreiben ueber `write_source(target, text, enc)` statt `write_bytes`.

### R32-A3 (P1) — `insert_before` vor eine Methode schreibt auf Spalte 0 und meldet `ok` bei kaputter Datei

**Datei:Zeile** `insert.py:68` — der Byte-Offset liegt **innerhalb** des Klassenrumpfs, der
Einschub wird aber nicht eingerueckt und nicht geprueft.

**Reproducer** (I9d): `c.py` mit `class C:` / `def a` / `def b`; `insert_before symbol=C/b
code="def inj():\n    return 0"`.

**Messwerte**

```
class C:
    def a(self):
        return 1

    def inj():        <- Einschub, 4 Leerzeichen vom Rumpf geerbt, Rumpf auf Spalte 0
    return 0
def b(self):          <- rutscht aus der Klasse
        return 2
```

`status: ok`, `py_compile` **rc=1**: `IndentationError: expected an indented block after
function definition on line 5`. `insert_after` pruefte ich nur am Modulrand (I1b/I3b, ok).

**Erwartung vs. Messwert** Erwartet: Ablehnung bei Einrueckungs-Konflikt oder Uebernahme der
Ziel-Einrueckung (`insert.py` kennt die Spalte von `start_byte`). Gemessen: Datei kaputt,
Antwort `ok`. `replace_body` lehnt nicht parsebare Ergebnisse ab (R31-A10), `insert_*` nicht.

**Fixvorschlag** Spalte aus `source_bytes` vor `insert_at` bestimmen; ist sie > 0 und beginnt
`code` nicht mit derselben Einrueckung, entweder automatisch einruecken oder `fmt_err`
("target is indented by N spaces"). Zusaetzlich `py_compile`-Vorpruefung des Ergebnisses.

### R32-A4 (P2) — `insert_*` mischt Zeilenenden in CRLF-Dateien

**Datei:Zeile** `insert.py:71` (`code_bytes += b"\n"`) und `insert.py:181`
(`b"\n" + code_bytes`).

**Reproducer** (I3, I3b): `crlf.py` vollstaendig CRLF; Einschub vor `b` bzw. nach `a`.

**Messwerte** I3: `crlf=6`, `lone_lf=2`; Bytes `def inj():\n    return 0\n` zwischen
CRLF-Zeilen. I3b: `crlf=6`, `lone_lf=2`; `return x\ndef inj():`. `status: ok`,
`py_compile` 0 in beiden Faellen.

**Erwartung vs. Messwert** Erwartet: Zeilenende der Quelldatei (bzw. der Nachbarzeile).
Gemessen: LF in einer CRLF-Datei; git zeigt die Zeilen als geaendert, Werkzeuge mit
striktem CRLF (Windows-Checkout, manche Linter) brechen.

**Fixvorschlag** `eol = b"\r\n" if b"\r\n" in source_bytes[:insert_at] else b"\n"` und
diesen fuer den Trenner verwenden; bei `insert_after` zusaetzlich den Newline-Zustand am
`end_byte` uebernehmen.

### R32-A5 (P3) — Fehlerpfad laesst `<datei>.bak` liegen (`insert_*`, `safe_delete`)

**Datei:Zeile** `insert.py:86-96` und `safe_delete.py:142-150`: `create_backup` legt die
Sicherung an, im `except` folgt `restore_from_backup(...); return fmt_err(...)` — ohne
`drop_backup`.

**Reproducer** (I5, D6): Datei `chmod 0444`, dann `insert_before` / `safe_delete`
`dry_run=False`.

**Messwerte** I5: `status: error`, Ziel byte-gleich (48 B), aber `a.py.bak` (48 B, `0600`)
bleibt im Verzeichnis. D6: dito, `a.py.bak` 55 B. `move` hat das Problem nicht (M6: `bak=[]`),
weil `_write_pair_atomic` die Backups im Fehlerpfad loescht.

**Erwartung vs. Messwert** Erwartet: keine Artefakte nach einem fehlgeschlagenen Lauf.
Gemessen: Quelltext-Kopie neben der Datei, die beim naechsten `git add -A` im Commit landet.

**Fixvorschlag** `drop_backup(target)` vor jedem `return fmt_err` im Schreib-`except`
(oder `create_backup` erst nach einer Trockenpruefung der Schreibbarkeit).

### R32-A6 (P1) — `code_move` laesst Dekoratoren in der Quelldatei zurueck: `status: ok`, Quelle danach `SyntaxError`

**Datei:Zeile** `move.py:86` (`symbol_code = source_bytes[start_byte:end_byte]`) und
`move.py:99` (`new_source = source_bytes[:start_byte] + source_bytes[end_byte:]`) — beide
Grenzen sind die der inneren `function_definition` (siehe A1).

**Reproducer** (M2): `a.py` mit `def deco`, `@deco`, `def target`; `move symbol=target`
nach `b.py`.

**Messwerte** a.py endet nach dem Lauf mit `def deco(fn):\n    return fn\n\n\n@deco\n\n`;
`status: ok`, Antwort "Moved function 'target' from a.py:6 to b.py."; `py_compile` a.py
**rc=1** `SyntaxError`, b.py 0. Im Ziel fehlt `@deco` (die Semantik des Symbols ist weg).

**Erwartung vs. Messwert** Erwartet: Dekoratoren wandern mit (oder die Op verweigert).
Gemessen: Waisen-Dekorator in der Quelle, Ziel ohne Dekorator.

**Fixvorschlag** wie A1 (`outer_start_byte`), zusaetzlich nach dem Schreiben
`ast.parse(new_source)` und bei Fehler Rollback + `fmt_err` — `_write_pair_atomic` rollt
nur bei Schreibfehlern zurueck, nicht bei kaputtem Ergebnis.

### R32-A7 (P2) — `code_move` dekodiert mit `errors="replace"`: Umlaute werden zu U+FFFD, latin-1-Symbole sind gar nicht adressierbar

**Datei:Zeile** `move.py:86` (`source_bytes[...].decode("utf-8", errors="replace")`) und
`move.py:89` (`target_bytes.decode(...)`), Rueckweg `insertion_code.encode("utf-8")` in
`move.py:96`. Zusaetzlich `base.py:47` (rohe Bytes an tree-sitter) und `base.py:77`
(`name_node.text.decode("utf-8", errors="replace")`).

**Reproducer** (M5, M5b): `a.py` als latin-1 mit `"""Größe für Maß."""` (M5) bzw.
`def größe(x)` (M5b); `move` nach `b.py` (ebenfalls latin-1-Header).

**Messwerte**

| Fall | Ergebnis | `py_compile` |
|---|---|---|
| M5 | `status: ok`; b.py enthaelt `"Grï¿½ï¿½e fï¿½r Maï¿½."`, 4× U+FFFD, 0 latin-1-Umlautbytes | 0/0 |
| M5b | `status: error` `Symbol 'größe' not found in …/a.py` — die Datei ist unveraendert | 0/0 |

M5 ist stiller Datenverlust im verschobenen Docstring; M5b zeigt die zweite Seite: jede
latin-1-Datei mit Nicht-ASCII-Identifiern ist fuer `move`/`insert`/`safe_delete` unsichtbar
(gleiche Wurzel wie R31-B1, hier im Lese-/Suchpfad).

**Erwartung vs. Messwert** Erwartet: Kodierung der Quelle/Zieldatei erhalten
(`read_source`/`write_source`). Gemessen: Ersatzzeichen bzw. Symbol nicht gefunden.

**Fixvorschlag** `read_source` in `_compute_new_file_contents` und `_find_symbol_in_ast`
verwenden (Bytes → Text mit erkannter Kodierung, nie `errors="replace"`); Ziel mit
`detect_encoding(target_bytes)` schreiben.

### R32-A8 (P1) — `code_safe_delete` hinterlaesst den Dekorator als Waise: `status: ok`, Datei `SyntaxError`

**Datei:Zeile** `safe_delete.py:79-80` (`start_byte`/`end_byte` aus `_find_symbol_in_ast`)
und `safe_delete.py:140` (`new_content = source_bytes[:start_byte] + source_bytes[end_byte:]`).

**Reproducer** (D2): `a.py` mit `def deco`, `@deco`, `def target` (keine Aufrufer).

**Messwerte** Datei endet `@deco\n\n`; `status: ok` "Deleted function 'target' (lines 6-7).";
`py_compile` **rc=1** `SyntaxError`. Gleiche Byte-Regel wie A6.

**Erwartung vs. Messwert** Erwartet: Dekorator mitloeschen. Gemessen: Waise + kaputte Datei.

**Fixvorschlag** wie A1; zusaetzlich die Kommentarzeile(n) direkt ueber dem Symbol
mitnehmen (siehe A13).

### R32-A9 (P2) — `code_move` mit `source == target` dupliziert die Definition

**Datei:Zeile** `move.py:208-235`: keine Pruefung auf Gleichheit; `new_source` und
`new_target` werden aus denselben Bytes berechnet und nacheinander geschrieben.

**Reproducer** (M7): `a.py` mit `target` und `keep`; `move source=a.py target=a.py
symbol=target`.

**Messwerte** `status: ok` "Moved function 'target' from a.py:4 to a.py."; Datei
`141b739c9b01069b`→`c373c3ae73c3cf8b`; `def target` **2×**, `py_compile` 0. Die zweite
Definition ueberschreibt die erste (hier identisch, aber bei spaeterer Bearbeitung eine
Zeitbombe bzw. toter Code).

**Erwartung vs. Messwert** Erwartet: klare Ablehnung ("source and target are the same file").
Gemessen: Duplikat mit `ok`.

**Fixvorschlag** Fruehpruefung `source_path == target_path` → `fmt_err`; alternativ als
"move within file" implementieren, aber nicht als Kopie.

### R32-A10 (P2) — `code_migration` ersetzt Symlinks im Baum durch regulaere Dateien

**Datei:Zeile** `migration.py:232` (`target.rglob(file_glob)` liefert den Link) und
`migration.py:302` (`write_source` → `os.replace` ersetzt das Link-Objekt). Es gibt keinen
`reject_symlink_target`-Aufruf; `guard_write` (Zeile 297) prueft nur die Denylist.

**Reproducer** (G5): Verzeichnis mit `real.py` und `link.py -> real.py`; Regel
`alt($A)` → `neu($A)`, `dry_run=False`.

**Messwerte** `status: ok` `total_files_changed=2 total_matches=2 errors=0`;
`real.py` `1d8ccf5adbc359ae`→`911aa90d79f04fdc`; **`link.py`: `is_link=False`,
`is_file=True`**, Inhalt identisch zu real.py. Die Migration zaehlt eine physische Datei
als zwei und zerstoert den Link (git sieht Loeschung + neue Datei).

**Erwartung vs. Messwert** Erwartet: Symlink ueberspringen und melden (so wie
`insert`/`move`/`safe_delete` es bei direkter Pfadangabe tun, I6). Gemessen: stiller Ersatz.

**Fixvorschlag** In der rglob-Schleife `if fpath.is_symlink(): rule_errors.append(...);
continue`; zusaetzlich `fpath.resolve()` gegen bereits verarbeitete Pfade deduplizieren.

### R32-A11 (P2) — `code_format` meldet `status: ok`, wenn gar kein Formatter verfuegbar ist

**Datei:Zeile** `lsp/tools_handler.py:1008-1011`: ohne Bridge und ohne CLI-Rueckfall
(`_try_cli_formatter` → `None`) wird `fmt_ok({"error": ...})` zurueckgegeben.

**Reproducer** (F1c): `u.cob`, `language="cobol"`, `PATH=/nonexistent`, `dry_run=False`.

**Messwerte** Antwort `{"status": "ok", "error": "No LSP bridge available for language=cobol",
"hint": "…"}`, Datei unveraendert. Gegenprobe F1 (python, PATH leer): `status: error`
`ruff not found` — der Fehlerpfad existiert also, wird hier aber nicht benutzt.

**Erwartung vs. Messwert** Erwartet: `status: error` (wie F1/F4) oder ein eigenes Feld
`supported: false`. Gemessen: `ok` mit `error`-Feld; ein Agent, der nur `status` liest,
glaubt an eine Formatierung.

**Fixvorschlag** `return fmt_err("No formatter available for language=…")`; der `hint`
bleibt als `hint` erhalten.

### R32-A12 (P3) — `code_migration` schreibt ohne Backup

**Datei:Zeile** `migration.py:302`: `write_source(fpath, new_source, source_encoding)` —
`backup=True` wird nicht gesetzt, obwohl `write_source` es unterstuetzt (R9B-05).

**Reproducer** (G8): `CODE_INTEL_BACKUP_DIR` auf ein leeres Scratch-Verzeichnis gesetzt,
eine Datei migriert, `dry_run=False`.

**Messwerte** `status: ok` `total_files_changed=1`; `backup_files=[]`, kein `.bak` neben der
Datei. `code_format` legt dagegen bei jedem Apply ein Backup an (aus den Laeufen dieser Runde
liegen fuenf `…-u.py`-Dateien in `~/.hermes/cache/scratch/code_intel_backups`, insgesamt 378).

**Erwartung vs. Messwert** Erwartet: Backup oder ein dokumentiertes "kein Backup".
Gemessen: weder noch — inkonsistent zu `format`/`rename`.

**Fixvorschlag** `backup=True` setzen und den Pfad im Regel-Ergebnis melden; oder in der
Tool-Beschreibung ausdruecklich "no backup" dokumentieren.

### R32-A13 (P3) — `code_safe_delete`-Hygiene: Kommentar-Waisen, Leerzeilen, Namensnennung im Kommentar blockiert

**Datei:Zeile** `safe_delete.py:140` (nur `[start_byte, end_byte)`), Referenzsuche als
`grep -rn` in `base.py:182`.

**Reproducer** (D3, D3b, D4).

**Messwerte**

| Fall | Ergebnis |
|---|---|
| D3 | `safe=False` "1 external reference(s)": der **Kommentar** `# wichtige Notiz zu target` zaehlt als Aufruf → Loeschung verweigert |
| D3b | `ok`, 4Z; Kommentar bleibt als Waise, 3 Leerzeilen davor, 2 danach; `py_compile` 0 |
| D4 | `ok`, 3Z; Datei endet mit **7** Newlines (`return 0\n` + 6 Leerzeilen) |

**Erwartung vs. Messwert** Erwartet: angrenzende Kommentarzeilen und Leerzeilen mitnehmen;
Referenzpruefung auf AST-Knoten (nicht auf Textvorkommen). Gemessen: Waise bzw. falsch
positives "external reference".

**Fixvorschlag** Startzeile rueckwaerts ueber zusammenhaengende `#`-Zeilen und Leerzeilen
erweitern; Referenzsuche fuer Python ueber `_ast_search_references`/Call-Graph statt grep.
(Die grep-Variante ist bewusst konservativ; dann sollte die Meldung "text match" sagen.)

### R32-A14 (P3) — 0444: `format`/`migration` ueberschreiben still, `insert`/`move`/`safe_delete` scheitern — Erweiterung von R31-F5

**Datei:Zeile** `_offsets.py:170-186` (`mkstemp` + `os.replace`, Modus wird nur kopiert,
nicht geprueft) gegen `insert.py:93`/`safe_delete.py:147`/`move.py:139` (`write_bytes`).

**Reproducer** (F5, G4, G7; Gegenprobe I5, D6, M6).

**Messwerte**

| Op auf 0444 | Ergebnis | Inhalt | Modus danach |
|---|---|---|---|
| `format` (F5) | `ok`, `applied=True` | `792013337a288ab6`→`64545701caa5b428` | `0o444` |
| `migration` (G4) | `ok`, `files_changed=1` | `1d8ccf5adbc359ae`→`911aa90d79f04fdc` | `0o444` |
| `migration` (G7, 2. Datei) | `ok`, `errors=0` | y.py 0444 geaendert | `0o444` |
| `insert` (I5) | `error`, `Permission denied` | unveraendert | `0o444` |
| `safe_delete` (D6) | `error`, `Permission denied` | unveraendert | `0o444` |
| `move` (M6, Ziel) | `error`, Rollback | Quelle unveraendert | `0o444` |

**Erwartung vs. Messwert** Kein Datenschaden (atomar, Modus erhalten), aber sechs Ops, zwei
Verhalten: "0444 schuetzt" gilt nur fuer drei davon. R31-F5 hat das fuer
`rename`/`refactor`/`replace_body` beschrieben; hier kommen drei weitere Ops je Seite dazu.

**Fixvorschlag** In `write_source` bei fehlendem `S_IWUSR` ein `warnings`-Feld in die
Antwort setzen ("was read-only, rewritten via atomic replace"); `insert`/`safe_delete`
koennten denselben Hinweis liefern, statt hart zu scheitern.

### R32-A15 (P3) — `insert_*` prueft das Ergebnis nie auf Parsebarkeit; `newline=False` erzeugt kaputten Code mit `ok`

**Datei:Zeile** `insert.py:70-71` / `:180-181` (`newline`), danach direkt `write_bytes`
ohne Validierung — im Gegensatz zu `replace_body`, das unparsebare Ergebnisse ablehnt
(R31-A10).

**Reproducer** (I7): `insert_after symbol=a code="def inj():\n    return 0\n"`,
`newline=False`.

**Messwerte** Text `def a(x):\n    return xdef inj():…`; `status: ok`, `py_compile` **rc=1**.
Der Parameter ist dokumentiert ("newline: Add newline …"), die Folge ist also
benutzergewollt — aber die Antwort behauptet Erfolg fuer eine unparsebare Datei.

**Erwartung vs. Messwert** Erwartet: `status: error` oder mindestens `warning` wie bei
`replace_body`. Gemessen: `ok`.

**Fixvorschlag** Nach dem Zusammensetzen `ast.parse(new_content, filename)` (Python) bzw.
tree-sitter-Parse; bei Fehler nicht schreiben und den Parse-Fehler mit Zeile melden.

### R32-A16 (P3) — Formathygiene in `code_move`: Quell-Leerzeilen bleiben, Ziel bekommt eine statt zwei

**Datei:Zeile** `move.py:90-92` (`target_text.rstrip()` + `"\n\n"`), `move.py:99`
(Schnitt ohne angrenzende Leerzeilen).

**Reproducer** (M1, M8).

**Messwerte** M1: a.py `import math\n\n\n\n\n\ndef keep` (5 Leerzeilen), b.py
`return 42\n\ndef target` (1 Leerzeile, PEP8 verlangt 2). M8: a.py endet `    \n` (Leerzeile
mit 4 Leerzeichen), b.py `def b(self)` auf Spalte 0 (Semantik unklar: freie Funktion mit
`self`). Beide `py_compile` 0.

**Erwartung vs. Messwert** Erwartet: saubere Trennung (2 Leerzeilen), keine Whitespace-
Zeilen. Gemessen: Diff-Rauschen.

**Fixvorschlag** Beim Schnitt angrenzende Leerzeilen mitnehmen (`\n{3,}` um den Bereich),
im Ziel `\n\n\n` normalisieren, Source mit `rstrip(" \t")` je Zeile.

## WIDERLEGT (naechste Runde nicht nochmal pruefen)

| Punkt | Beleg |
|---|---|
| **`insert_*` funktioniert im UTF-8-Normalfall.** | I1/I1b: Reihenfolge a,inj,b bzw. a,b,inj; `py_compile` 0; `import a` 0; kein `.bak`. |
| **BOM bleibt genau einmal, am Dateianfang.** | I4: `head4 efbbbf64`, BOM-Zaehler 1, `py_compile` 0 (start_byte liegt hinter dem BOM). |
| **Symlink als direktes Ziel wird abgelehnt.** | I6: `status:error` `… is a symlink to …/real.py. Pass the target path itself.`; real.py byte-gleich; Link bleibt Link. |
| **Gleichnamige Methode/Funktion: Auswahl ist deterministisch und `name_path` greift.** | I8: `MARKER` landet vor der Modul-Funktion (Zeile 1); `C/target` wird im dry_run gefunden, `py_compile` 0. |
| **`insert_after` hinter einer dekorierten Funktion ist korrekt.** | I9b: Einschub nach dem Rumpf, `@deco` bleibt an `target`, `py_compile` 0. |
| **Einschub nach `from __future__`/Modul-Docstring bleibt gueltig.** | I9c: `__future__` Zeile 2, `CONST` Zeile 4, `py_compile` 0. |
| **`move` rollt bei Schreibfehler vollstaendig zurueck und laesst keine `.bak` zurueck.** | M6: a.py sha unveraendert, b.py `0o444`, `bak=[]`, Meldung "bereits geschriebene Dateien zurückgerollt". |
| **`move` `dry_run` schreibt nicht und liefert einen Diff.** | M3: beide SHA gleich, `diff` 214 Zeichen. |
| **`move` auf nicht existierendes Ziel aendert nichts.** | M4: `status:error Target file not found`; pre == post. |
| **`move` haengt an ein Ziel ohne abschliessenden Newline parsebar an.** | M10: b.py `"def helper():\n    return 42\n\ndef target…"`, `py_compile` 0. |
| **`move` erhaelt die Importfaehigkeit des Ziels (Normalfall).** | M1: `import use` rc=0 (nutzt `target` aus b.py); M8: `import b` rc=0. |
| **`safe_delete` verweigert bei echten Aufrufern und schreibt nicht.** | D1: `safe:false`, `2 external reference(s)`, keine Datei geaendert. |
| **`safe_delete` `dry_run` schreibt nicht; unbekanntes Symbol ist ein Fehler.** | D5: `dry_run=True`, keine Aenderung; D7: `Symbol 'nixda' not found`. |
| **`format` ohne Formatter (python) ist ein Fehler, kein stiller Erfolg.** | F1: `status:error` `ruff not found — install it…`. |
| **`format` formatiert, erhaelt den Modus und ist idempotent.** | F2: `applied=True`, 4 Zeilen, Modus `0o664`, 2. Lauf `has_changes=False`. |
| **`format` `dry_run` schreibt nicht; Syntaxfehler und fehlender Pfad sind Fehler.** | F3 (keine Aenderung), F4 (`ruff … exit 2`, sha gleich), F6 (`Path not found`). |
| **`format` auf bereits formatierter Datei ist ein No-op.** | F7: `has_changes=False`, sha gleich. |
| **`migration` erhaelt latin-1 byte-exakt.** | G2: `byte_exact_latin1=True`, Umlaute intakt; die Hypothese A6 aus dem Preflight (Schreibpfad-Kodierung) ist fuer `migration` widerlegt. |
| **`migration` erhaelt CRLF.** | G3: `crlf=5`, `lone_lf=0` nach dem Rewrite. |
| **`migration` expandiert `$VAR` korrekt (auch getauscht).** | G6: `x = new(2, 1)`, `dollar_left=False`, `py_compile` 0. |
| **`migration` meldet Treffer/Zahlen konsistent.** | G1/G2/G4/G7: `total_files_changed` == tatsaechlich geschriebene Dateien; `errors=0` ohne Fehler. |
| **`code_migration`-Pattern `alt($A)` ist kein Def-Renamer.** | G1: `def alt` bleibt, nur der Aufruf wird ersetzt — ast-grep-Semantik, kein Defekt. |

## Offene Fragen

1. **Vertrag "before the symbol" vs. Dekoratoren.** Soll `insert_before` vor `@deco` oder vor
   `def` einsetzen? A1/A6/A8 haengen alle an derselben Entscheidung; die Antwort sollte die
   gewaehlte Grenze nennen (`insert_before_line` war in I9a die `def`-Zeile, eingefuegt wurde
   eine Zeile darueber).
2. **`_find_symbol_in_ast` benutzt `read_bytes` + `errors="replace"`** (`base.py:47/77`).
   R31-03 hat nur den Schreibpfad von `replace_body` geheilt; soll die Erkennung zentral auf
   `read_source` umgestellt werden (betrifft `insert`/`move`/`safe_delete` und die
   Namenssuche in latin-1-Dateien, M5b)?
3. **0444-Semantik.** R31-F5 empfahl eine Warnung; hier sind es sechs Ops mit zwei
   Verhalten. Soll `write_source` generell warnen, oder sollen `insert`/`safe_delete` auf
   `write_source` umgestellt werden (dann schreiben sie 0444 auch)?
4. **Backup-Politik.** `format` legt bei jedem Apply ein Backup ab
   (`~/.hermes/cache/scratch/code_intel_backups`, aktuell 378 Dateien, keine Retention),
   `migration` keins, `insert`/`move`/`safe_delete` `.bak` neben der Datei. Gewuenscht ist
   vermutlich ein Modell (Ort, Retention, Fehlerpfad).
5. **`move` einer Methode.** M8 erzeugt eine freie Funktion mit `self`-Parameter. Soll das
   erlaubt sein (Extraktion) oder abgelehnt werden?
6. **`newline=False`.** Soll die Op den Parameter behalten, aber unparsebare Ergebnisse
   ablehnen (A15), oder ist der Parameter als "du weisst, was du tust" gedacht?
