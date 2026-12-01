# Track C — Live-Proben auf Grenzfälle (Frischprozess-Dispatcher)

**Datum:** 2026-12-01 · **Version:** 0.6.59 · **Commit:** `3dc5354`
**Harness:** `/home/jo/.hermes/cache/scratch/r10probe/probe3.py`, `probe4.py`, `probe5.py`
(kein Gateway-Cache: eigenes `sys.path`, Katalog über `build_catalog` + `build_tool_specs`)

Alle Befunde unten sind reproduziert, nicht abgeleitet.

---

## Befunde

### C1 `code_search op=symbols` meldet eine 5,5-MB-Datei als „File is empty (0 bytes)" — 🔴 P1

- **Datei:** `tools/symbols.py` (Größen-Guard aus 0.6.59) → Meldung im Ergebnis
- **Repro:** 120 000 Funktionen in eine Datei schreiben (5,54 MB), dann
  `code_search op=symbols path=<datei> format=json`
- **Ist:**
  ```json
  {"path": "…/big.py", "total_lines": 0, "symbols": [],
   "message": "File is empty (0 bytes).", "status": "ok"}
  ```
  Die Datei hat **360 001 Zeilen**. `overview` auf derselben Datei liefert 63 Symbole,
  `complexity` liefert `status: error`. Drei Ops, drei Antworten — und die falscheste
  hat `status: ok`.
- **Ursache:** der `is_too_large`-Zweig springt auf denselben Rückgabepfad wie „leere
  Datei" und setzt `total_lines: 0`, statt den Grund zu nennen.
- **Fix:** eigener Zweig — `status: error` (oder `partial`) mit
  `error: "file too large (5.5 MB > MAX_FILE_BYTES 5 MB)"`, `total_lines` echt zählen
  oder weglassen, nie `0`.

### C2 `code_edit op=rename` verdoppelt das UTF-8-BOM — Datei danach nicht kompilierbar — 🔴 P1

- **Datei:** `code_edit`/`rename`-Pfad (BOM-Handling, vgl. `_offsets.write_source`)
- **Repro:** Datei mit `b"\xef\xbb\xbfdef alt():\r\n…"`, dann
  `code_edit op=rename path=<datei> symbol=alt new_name=neu line=1 dry_run=false`
- **Ist:** Datei beginnt danach mit **zwei** BOMs (`b"\xef\xbb\xbf\xef\xbb\xbfdef neu():…"`),
  alle `\r\n` sind `\n`. `py_compile` bricht ab
  (`SyntaxError: invalid non-printable character U+FEFF`).
- **Ursache:** der Rename-Pfad liest mit `utf-8-sig` (BOM entfernt → `encoding` merkt sich
  das) und schreibt dann die neue Quelle, die das BOM als Textzeichen wieder enthält.
- **Fix:** Rename über denselben zentralen `write_source(text, encoding)`-Pfad wie
  `_apply_workspace_edit`; Test: `test_rename_preserves_single_bom`.

### C3 `code_edit op=refactor` normalisiert CRLF vollständig auf LF — 🟡 P2

- **Repro:** `b"def calc(a):\r\n    return a + 1\r\n"`, dann
  `code_edit op=refactor pattern="return a + 1" rewrite="return a + 2" dry_run=false`
- **Ist:** danach `b"def calc(a):\n    return a + 2\n"` — **0** CRLF. Bei einer CRLF-Datei
  ist das ein stiller Umbau jeder Zeile (Diff im Git zeigt die ganze Datei als geändert).
- **Hinweis:** `replace_body` erhält CRLF in den *alten* Zeilen, fügt den neuen Body aber
  mit LF ein (`C9`) — der Fix aus 0.6.57 deckt nur `_apply_workspace_edit` ab, nicht die
  AST-Schreibpfade.
- **Fix:** `refactor` auf `read_source`/`write_source` umstellen (Encoding + `newline=""`).

### C4 `code_edit op=format` auf syntaktisch kaputter Datei: `status: ok` neben Fehlertext — 🟡 P2

- **Repro:** `def f(:\n    pass\n`, dann `code_edit op=format dry_run=false`
- **Ist:**
  ```json
  {"status": "ok", "formatter": "ruff", "method": "cli_fallback",
   "error": "error: Failed to parse …:1:7: Expected a parameter"}
  ```
  Datei unverändert. Ein Agent, der nur `status` liest, glaubt an einen Erfolg.
- **Ursache:** der Formatter-Rückgabestring landet im Feld `error`, der Status bleibt `ok`
  (`_ensure_status` setzt `ok` als Default).
- **Fix:** Formatter-Fehler → `status: error`; `info`/`hint` für „keine Änderung nötig".

### C5 `code_review op=unused_finder` auf einer Datei (statt Verzeichnis) — stiller Erfolg — 🟡 P2

- **Repro:** `code_review op=unused_finder path=<datei.py> format=json`
- **Ist:** `{"status": "ok", "total_unused": 0, "files": [], "max_files_limit": 500}`
  Der Pfad existiert, ist aber kein Verzeichnis. Kein Hinweis, kein Fehler — sieht aus wie
  „Datei ist sauber".
- **Abgrenzung:** R9-04 (nicht existierender Pfad) ist gefixt (`status: error`). Diese
  Variante fehlt weiterhin.
- **Fix:** `if not path.is_dir(): fmt_err(...)`.

### C6 `overview` ignoriert `MAX_FILE_BYTES`, `symbols` nicht — 🟡 P2

- **Repro:** dieselbe 5,54-MB-Datei: `overview` → `status: ok`, 63 Symbole, `truncated`;
  `symbols` → übersprungen (C1); `complexity` → `status: error`.
- **Wirkung:** `overview` liest 5,5 MB ein, obwohl der Guard in den Nachbarmodulen greift
  (genau der Befund R8-13, nur für `overview` noch offen).
- **Fix:** Größenzweig zentral in den Extractor; `overview` meldet `skipped_files`.

### C7 `rename`, `call_hierarchy`, `diagram_symbol` verlangen `line`, obwohl `symbol` eindeutig ist — 🟢 P3

- **Repro:** `code_edit op=rename path=X symbol=foo new_name=baz dry_run=true`
  → `code_edit: op 'rename' requires line (got: dry_run, new_name, path, symbol)`
- **Wirkung:** der im Schema beworbene Aufruf (nur `symbol`) scheitert; der Agent braucht
  einen zweiten Versuch. Betrifft auch `code_graph op=call_hierarchy|diagram_symbol`.
- **Einordnung:** kein Widerspruch — 68 von 68 Ops haben Pflichtfelder, die das
  Gruppenschema nicht als `required` führen (Union-Grenze); jeder Fehler nennt das Feld und
  `op=help` dokumentiert es. Bei diesen drei Ops ist `line` aber **vermeidbar**: das Symbol
  ist über den Namen eindeutig auflösbar.
- **Fix:** `line` optional; bei mehreren Treffern Fehler mit Kandidatenliste
  (Datei:Zeile), damit der zweite Aufruf trifft.

### C8 `refactor` zeigt im Diff eine verdoppelte Originalzeile — 🟢 P3

- **Repro:** `code_edit op=refactor pattern="return 1" …` →
  `"original": "return 1    return 1"`
- **Wirkung:** nur Anzeige (die Datei wird korrekt ersetzt), aber der Diff-Beleg im
  Ergebnis ist unbrauchbar, wenn ein Agent ihn prüft.

### C9 `replace_body` hinterlässt gemischte Zeilenenden — 🟢 P3

- **Repro:** CRLF-Datei, `replace_body` mit `new_body="def foo():\n    return 99\n"`
- **Ist:** `def foo():\n    return 99\n\r\n\r\ndef bar():\r\n…` — 2 LF-only, 4 CRLF.
  Kein Datenverlust, aber die Datei ist danach gemischt.

---

## Widerlegt (geprüft, in Ordnung)

| Prüfung | Ergebnis |
|---|---|
| latin-1-Datei über `code_edit op=insert_after` | bleibt latin-1, kein U+FFFD (`b"gr\xfc\xdfe"` erhalten) |
| UTF-8-BOM über `insert_after`/`replace_body` | BOM einfach erhalten (nur `rename` bricht, C2) |
| Symlink **als Blattdatei** (alle von `code_edit` erreichbaren Ops) | `Write denied`, Ziel unverändert |
| Symlink **im Elternverzeichnis** | `Write denied: '…' resolves outside` — alle vier getesteten Ops |
| `overview format=json` auf Verzeichnis mit 1 und mit 2 Dateien | genau **ein** JSON-Dokument, `count` korrekt (R9-01/R9-02 halten) |
| `max_results=0` = unbegrenzt, `ignored_fields` für wirkungslose Felder | hält |
| leere Datei → `total_lines: 0`, `symbols: []`, `status: ok` | hält (Welle-3-Fix) |
| `.bak`: `replace_body` legt eine Sicherung an und löscht sie nach Erfolg (`drop_backup`) | **by design**, kein fehlendes Backup — der erste Verdacht war falsch |
| `direction`-Union (`LR|TD` + `incoming|outgoing|both`) | Schema vereinigt korrekt, Fehlwert wird abgelehnt |

## Was diese Proben über die Methode sagen

Drei der neun Befunde (C1, C2, C6) sind **Regressionen des Runde-9-Fixcodes** selbst:
der Größen-Guard meldet den falschen Grund, der BOM-Fix deckt nur einen von mehreren
Schreibpfaden ab, und ein Nachbarmodul bekam den Guard nicht. Genau deshalb zielt Runde N+1
zuerst auf den Fixcode von Runde N.
