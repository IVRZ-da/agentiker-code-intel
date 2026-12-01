# code_intel — Bughunt Runde 9, Welle B: Schreibpfade + LSP-Lebenszyklus

**Stand:** 2026-12-01, `VERSION` 0.6.54, Commit `bbaa985`.
**Auftrag:** R8-06 … R8-15 gegen den aktuellen Code prüfen (bestätigt/erledigt/teilweise)
plus neue Fehler in denselben Dateien.
**Methode:** jede Aussage unten ist entweder ein `Datei:Zeile`-Beleg oder ein
laufendes Repro. Alle Repros liegen unter
`/home/jo/.hermes/cache/scratch/r9b/` und laufen mit
`env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 <script>`.
Am Plugin-Code wurde **nichts** geändert.

**Kurzfassung:** 10 von 10 R8-Befunden sind **bestätigt**, keiner ist erledigt.
Dazu kommen **9 neue Befunde**: 5 × P2 (2 × stille Datenkorruption, 2 × leerer
Erfolg, 1 × Prozessleck) und 4 × P3 — überwiegend in denselben Schreibpfaden.

---

## 1. Status der zehn R8-Befunde

| ID | Kurzfassung | Status | Kernbeleg |
|---|---|---|---|
| R8-06 | Offset-Fehler bei Formfeed/Emoji in `_apply_workspace_edit` + `code_format` | **BESTÄTIGT** | `lsp/extra/actions.py:69-70`, `lsp/tools_handler.py:853-855` |
| R8-07 | `reject_symlink_target` fehlt auf mehreren Schreibpfaden | **BESTÄTIGT** (schlimmer als beschrieben) | `lsp/tools_handler.py:802/899`, `lsp/extra/actions.py:60/85`, `lsp/bridge/server.py:288/322`, `tools/pattern.py:105/117`, `tools/migration.py:296/301`, `tools/batch.py:723-724` (nur `guard_write_in_root:627`) |
| R8-08 | `O_NOFOLLOW` nur für `.bak`, Haupt- und Rollback-Writes offen | **BESTÄTIGT** | `insert.py:93`, `insert.py:203`, `replace_body.py:131`, `safe_delete.py:147`, `_backup.py:68`, `batch.py:723-724` |
| R8-09 | LSP-Lebenszyklus lässt Prozesse verwaisen (Heartbeat, Timeout, Reader-finally) | **BESTÄTIGT** (alle drei Teile, live mit PIDs) | `server.py:680-687`, `712-714`, `764`, `1177-1189`; `pool.py:111-113` |
| R8-10 | Timeout/Prozesstod sehen aus wie „nichts gefunden“, TS/JS verdoppelt, leeres Ergebnis 5 s gecacht | **BESTÄTIGT** | `server.py:981-1000`, `1525-1532`, `1573-1580`, `1538` |
| R8-11 | Systemisch leerer Erfolg (`fmt_ok({"error"})`, `applied: true`, halb umbenannt) | **BESTÄTIGT** | `_fmt.py` (`fmt_ok`), `actions.py:183-188`, `tools_handler.py:526-528` |
| R8-12 | `code_format(dry_run=False)` + CLI-Fallback schreibt nie | **BESTÄTIGT** | `tools_handler.py:815-819`, `826-830`, `_try_cli_formatter:712-762` |
| R8-13 | `is_too_large` fehlt in `tools/symbols.py` und `complexity.py` | **BESTÄTIGT** | `tools/symbols.py:205-232` (kein Import!), `complexity.py:139` |
| R8-14 | `changes_applied` gilt nicht für den ast-grep-Pfad | **BESTÄTIGT** (Fail-closed-Teil behoben) | `tools/batch.py:759` |
| R8-15 | `code_unused_finder` hält Nicht-ASCII-Funktionen für unbenutzt | **BESTÄTIGT** (Trigger präzisiert: gemischte Kodierung) | `tools/unused.py:401`, `423`, `486` |

---

## 2. Neue Befunde (R9B)

| ID | Befund | Sev | Datei:Zeile | Beleg | Repro |
|---|---|---|---|---|---|
| R9B-01 | `LSPManager.get_bridge` löscht eine als tot markierte Bridge **ohne `shutdown()`** → laufender Serverprozess wird Waise, obwohl ein Ersatz startet | P2 | `lsp/bridge/pool.py:111-113` | `logger.debug("existing bridge dead, removing"); del self._bridges[key]` — kein `shutdown()`, kein Kill-Fallback (den hat nur `cleanup_stale_bridges:220-221`) | `repro11_pool.py`: 1 → **2 LSP-Prozesse** (1711143 Waise, 1711294 neu) |
| R9B-02 | `_apply_workspace_edit` und `code_format` lesen/schreiben ohne `newline=""` → **CRLF-Dateien werden komplett auf LF umgeschrieben** | P2 | `lsp/extra/actions.py:65`, `85`; `lsp/tools_handler.py:811`, `899` (`_try_cli_formatter:716`) | `with open(fp, "r", encoding="utf-8")` / `open(fp, "w", encoding="utf-8")` — Universal-Newlines wandeln `\r\n`→`\n` | `repro12_crlf.py`: `b'def alpha():\r\n    return 1\r\n'` → `b'def alpha():\n    return 9\n'` (2 → 0 CRLF); Kontrolle `_apply_edits_by_file` erhält beide |
| R9B-03 | Text-Fallback in `batch.py` und die Reads in `migration.py`/`refactor_extractor.py` nutzen `errors="replace"` und schreiben danach UTF-8 zurück → **Nicht-UTF-8-Dateien werden still transkodiert** (Bytes → U+FFFD) | P2 | `tools/batch.py:475`+`724`; `tools/migration.py:248`+`301`; `tools/refactor_extractor.py:36`+`117` | `filepath.read_text(encoding="utf-8", errors="replace")` … `write_text(new_text, encoding="utf-8")` | `repro10.py` I3: `gr\xfc\xdfe` → `gr\xef\xbf\xbd\xef\xbf\xbde`, `status: ok` |
| R9B-04 | `code_refactor`/`code_migration` melden `status: ok` bei `errors: N > 0` (leerer Erfolg, R8-11-Familie), inkl. komplett fehlgeschlagener Writes | P2 | `tools/refactor_extractor.py:129-139`, `178`; `tools/migration.py:317-330` | `return fmt_ok({... "errors": len(errors) ...})` | Code-Beleg (Pfad identisch zu R8-11) |
| R9B-05 | Kein Backup und kein atomarer Write in `code_format`, `code_rename` (`open("w")`), `code_refactor` (`write_text`): Abbruch mitten im Schreiben hinterlässt eine halbe Quelldatei — anders als bei den vier `ast_edit`-Ops | P2 | `lsp/tools_handler.py:899`, `lsp/bridge/server.py:322`, `tools/pattern.py:117` | direkte `open(...,"w")`/`write_text`-Writes ohne `_backup`/`os.replace` | Code-Beleg (`_backup.py` wird in diesen Modulen nicht importiert) |
| R9B-06 | `code_action` meldet bei **ungültigem `apply_index`** die Meldung `Path not found: <path>` | P3 | `lsp/extra/actions.py:166-167` | `if apply_index < 0 or apply_index >= len(actions): return fmt_err(f"Path not found: {path}")` | Code-Beleg |
| R9B-07 | `_offset` in `_apply_workspace_edit` gibt bei Zeile ≥ `len(lines_arr)` still `len(content)` zurück (Edit landet am Dateiende statt Fehler) — anders als der feste Zwilling `server.py:299-302`, der `ln < 0` behandelt | P3 | `lsp/extra/actions.py:69-70` | `return sum(len(line) for line in lines_arr[:ln]) + ch` (kein Range-Check) | Code-Beleg |
| R9B-08 | `code_format` liest die Datei ungeschützt als UTF-8: `UnicodeDecodeError` ist nicht gefangen und verlässt den Tool-Call als Exception (kein `fmt_err`, kein CLI-Fallback) | P3 | `lsp/tools_handler.py:811`; `_try_cli_formatter:716` | `original = target.read_text(encoding="utf-8")` — kein `errors=`, kein try/except | live: `code_format_tool()` auf einer latin-1-.py → `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xfc in position 6` |
| R9B-09 | `_symbols_extract_single` liest **auch bei Cache-Hit** die ganze Datei (`read_bytes().count(b"\n")`) — der billige Fall ist der teuerste (gleiche Klasse wie R8-25) | P3 | `tools/symbols.py:219` | `total_lines = target.read_bytes().count(b"\n") + 1` im `_cached is not None`-Zweig | Code-Beleg |

**Nicht bestätigt (negativ geprüft, damit es nicht erneut gemeldet wird):**

- `code_refactor`-Byte-Spalten: `ast_grep_py` liefert `range().start.column` als
  **Zeichen**-Offset, nicht als Byte-Offset. Test mit Emoji vor dem Match
  (`repro9.py` H1) ergibt korrekten Text — die Vermutung „ast-grep-Spalten sind Bytes"
  trifft für den Python-Binding-Pfad nicht zu.
- `_apply_edits_by_file` (`code_rename` apply) behandelt Zeilenenden korrekt
  (`newline=""` beim Lesen und Schreiben, `_line_starts`/`_utf16_col_to_index`).
- `create_backup` ist sauber: `is_symlink()`-Vorprüfung **und**
  `os.open(..., O_NOFOLLOW)` (`_backup.py:38-55`).
- ast-grep-Schreibfehler (rc ≥ 2, z. B. `chmod 444`) sind **fail-closed**:
  `fmt_err("ast-grep rewrite failed — es wurde nichts geändert")`
  (`batch.py:633-638`, live in `repro3b.py`).

---

## 3. Details der R8-Befunde

### R8-06 — Offset-Fehler bei Formfeed/Emoji: BESTÄTIGT

Der Fix (R7-14 aus Runde 5, `_utf16_col_to_index`/`_line_starts`) sitzt **nur** im
LSP-Bridge-Pfad:

```
lsp/bridge/server.py:245  def _utf16_col_to_index(line: str, utf16_col: int) -> int:
lsp/bridge/server.py:266  def _line_starts(content: str) -> List[int]:
lsp/bridge/server.py:295      starts = _line_starts(content)
lsp/bridge/server.py:303      column = _utf16_col_to_index(lines_arr[ln], ch)
```

Die beiden anderen Pfade rechnen weiter mit `str.splitlines()` und addieren die
LSP-Spalte roh auf einen Zeichen-Offset:

```
lsp/extra/actions.py:67            lines_arr = content.splitlines(keepends=True)
lsp/extra/actions.py:69-70         def _offset(ln, ch):
                                       return sum(len(line) for line in lines_arr[:ln]) + ch
lsp/tools_handler.py:853           lines_arr = original.splitlines(keepends=True)
lsp/tools_handler.py:854-855       def _offset(ln, ch):
                                       return sum(len(x) for x in lines_arr[:ln]) + ch
```

`splitlines()` trennt zusätzlich an `\x0b`, `\x0c`, `\x1c`, `\x85`, `\u2028`,
`\u2029` — LSP kennt nur `\n`.

**Repro** (`repro1_symlink_offset.py` A2/A3, `repro2_code_format.py` B1/B2):

```
# Emoji: Edit soll das schliessende " in Spalte 9 (UTF-16) treffen
vorher :  'x = "🚀🚀"\ny = 1\n'
erwartet: 'x = "🚀🚀Z\ny = 1\n'
nachher : 'x = "🚀🚀"\nZ = 1\n'      <- y wurde ersetzt, status: ok

# Formfeed: LSP-Zeile 2 == 'c = 3' (dritte Zeile)
vorher :  'a = 1\n\x0cb = 2\nc = 3\n'
nachher : 'a = 1\n\x0cC = 2\nc = 3\n'   <- falsche Zeile, status: ok
```

Wirkung: `code_format(dry_run=False)` und `code_action`/`code_rename`-WorkspaceEdits
schreiben an der falschen Stelle und melden Erfolg. Bei `apply_format_edits` ist
zusätzlich die Zeile mit dem Zeilenende betroffen (`character == len(line)`
landet eine Zeile tiefer, siehe `repro12_crlf.py`).

**Fix-Vorschlag:** `_line_starts`/`_utf16_col_to_index` aus
`lsp/bridge/server.py` in ein gemeinsames Modul ziehen (z. B. `lsp/_offsets.py`)
und in `actions._apply_workspace_edit` und `tools_handler.code_format_tool`
importieren — exakt der Code aus `server.py:295-304`, inkl. `lines_arr = content.split("\n")`.

---

### R8-07 — `reject_symlink_target` fehlt auf mehreren Schreibpfaden: BESTÄTIGT

Bestandsaufnahme aller Schreib-Senken im Quellcode (ohne Tests):

| # | Pfad | Symlink-Check | O_NOFOLLOW | atomar | Root-Confinement |
|---|---|---|---|---|---|
| 1 | `insert.py:93` (insert_before) | ✓ `:48` | ✗ | ✗ | ✗ |
| 2 | `insert.py:203` (insert_after) | ✓ | ✗ | ✗ | ✗ |
| 3 | `replace_body.py:131` | ✓ `:53` | ✗ | ✗ | ✗ |
| 4 | `safe_delete.py:147` | ✓ `:64` | ✗ | ✗ | ✗ |
| 5 | `move.py:139/179/192` | ✓ `:28`, `:40` | ✗ | teilw. | ✗ |
| 6 | `_backup.py:48` (create) | ✓ `:38` | ✓ | – | ✗ |
| 7 | `_backup.py:68` (rollback) | ✗ | ✗ | ✗ | ✗ |
| 8 | `batch.py:723` (`shutil.copy2` .bak) | ✗ | ✗ | ✗ | ✓ `:627` |
| 9 | `batch.py:724` (Haupt-Write) | ✗ | ✗ | ✗ | ✓ `:627` |
| 10 | `pattern.py:117` (`code_refactor`) | ✗ (nur `guard_write:105`) | ✗ | ✗ | ✗ |
| 11 | `migration.py:301` | ✗ (nur `guard_write`+`guard_write_in_root:296`) | ✗ | ✗ | ✓ |
| 12 | `tools_handler.py:899` (`code_format`) | ✗ (nur `guard_write:896`) | ✗ | ✗ | ✗ |
| 13 | `actions.py:85` (`code_action`) | ✗ (nur `guard_write:60`) | ✗ | ✗ | ✗ |
| 14 | `server.py:322` (`code_rename` apply) | ✗ (nur `guard_write:288`) | ✗ | ✗ | ✗ |

Also **8 der 14 gelisteten Pfade** (10 der 16 einzelnen Write-Aufrufe, weil
`move.py` dreimal schreibt) ohne Symlink-Prüfung — R8 nennt „6 von 11". Live belegt:

```
# repro1 A1 / repro8 G3 / repro2 B3 — Link zeigt nach draussen
reject_symlink_target(link) -> "Write denied: ... is a symlink to ..."
guard_write(link)           -> None                     <- der Guard sieht es nicht
_apply_workspace_edit(...)  -> [{"status": "ok", ...}]
fremde Datei nachher        -> 'def victim():\n    return HIJACKED\n'
```

**Neue, härtere Variante:** `reject_symlink_target` prüft nur die **letzte**
Pfadkomponente (R8-43). Ein Symlink im **Elternverzeichnis** umgeht deshalb auch
die vier „geschützten" Pfade (`repro5.py` E1):

```
proj/linkdir -> ../outside           (linkdir ist ein Symlink)
code_insert_before(path="proj/linkdir/mod.py", dry_run=False)
-> {"status": "ok", "success": true, "message": "Inserted code before function 'alpha'"}
outside/mod.py -> '# HIJACKED\ndef alpha():\n    return 1\n'
```

**Fix-Vorschlag:** (a) `reject_symlink_target` auf die fehlenden neun Senken
anwenden; (b) die Prüfung auf **jede** Komponente des Pfads ausdehnen
(`for part in Path(path).parents: if part.is_symlink()`), sonst bleibt E1 offen;
(c) idealerweise ein gemeinsamer Helper `open_for_write(path)` in
`_write_guard.py`, der `guard_write` + Komponenten-Check + `O_NOFOLLOW` +
`os.replace` bündelt — dann kann kein neuer Pfad die Prüfung „vergessen".

---

### R8-08 — `O_NOFOLLOW` nur für `.bak`: BESTÄTIGT

Nur `create_backup` nutzt es:

```
_backup.py:48-52   fd = os.open(str(backup),
                       os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
```

Alle anderen Writes sind `Path.write_bytes`/`write_text`/`open("w")` und folgen
einem Symlink, der zwischen Prüfung und Write entsteht:

```
insert.py:93        target.write_bytes(new_content)
insert.py:203       target.write_bytes(new_content)
replace_body.py:131 target.write_bytes(new_content)
safe_delete.py:147  target.write_bytes(new_content)
_backup.py:68       target.write_bytes(source_bytes)        # Rollback!
batch.py:723        shutil.copy2(str(filepath), str(bak_path))
batch.py:724        filepath.write_text(new_text, encoding="utf-8")
```

**Repro 1 (TOCTOU, `repro9.py` H2):** `_find_symbol_in_ast` wird gepatcht, sodass
es die Zieldatei durch einen Symlink auf eine fremde Datei ersetzt — genau das
Fenster, das R7-27 für `.bak` geschlossen hat:

```
code_insert_before(path=t, symbol="alpha", code="# INJECTED", dry_run=False)
-> {"status": "ok", "success": true, ...}
fremde Datei -> '# INJECTED\n# FREMD\n'
```

**Repro 2 (Rollback, `repro5.py` E2):** `restore_from_backup` schreibt durch einen
Symlink:

```
_link.py -> outside/rollback_victim.py
restore_from_backup(Path(link), b"ROLLBACK-BYTES\n") -> None
outside/rollback_victim.py -> 'ROLLBACK-BYTES\n'
```

**Fix-Vorschlag:** ein `_atomic_write(path, data)` in `_write_guard.py`
(`os.open(tmp, O_CREAT|O_EXCL|O_NOFOLLOW)` im Zielverzeichnis, `fsync`,
`os.replace`) und alle sieben Senken darauf umstellen; `restore_from_backup`
mindestens auf `O_NOFOLLOW` + `guard_write` heben.

---

### R8-09 — LSP-Lebenszyklus: BESTÄTIGT (drei Teile, live mit PIDs)

**Teil 1 — Heartbeat setzt `_alive=False` ohne `shutdown()`:**

```
server.py:680-687  except LspRequestError as exc:
                       self._alive = False
                       self._initialized = False
                       logger.warning("LSP server %s heartbeat failed (%s) — marking as dead", ...)
server.py:706-709  if not self._send_heartbeat():
                       self._alive = False
                       self._initialized = False
                       return False
```

**Teil 1b — der Neustart überschreibt den Prozess, statt ihn zu beenden:**

```
server.py:712-714  if self._alive:            # <- False nach Heartbeat-Fehler
                       self.shutdown()        #    wird uebersprungen
                   success = self._start_and_init()
server.py:764      self._process = subprocess.Popen(...)   # kein _reap_process, kein Poll auf den alten
```

**Live (`repro6_lsp_lifecycle.py`, pyright-langserver):**

```
Start 1        : ensure_initialized True | pid1 1701309 | Nachfahren [1701309]
SIGSTOP pid1   : _send_heartbeat() -> False | _alive False | _initialized False
                 Prozess lebt noch: True | _process weiterhin gesetzt: True
ensure_init()  : pid2 1701479 | pid1 lebt noch (Waise): True
Nachfahren     : [1701309, 1701346, 1701479]  -> 3 statt 1
```

**Teil 2 — Timeout räumt nichts auf:** `server.py:981-1000` protokolliert nur
(`logger.warning("LSP request %s: timed out ...")`) und gibt `None` zurück; weder
`shutdown()` noch ein Reinit, `_alive` bleibt `True` (`repro7.py` F2 bestätigt:
`_alive: True` nach 15 s Timeout).

**Teil 3 — Exception im Reader-`finally` überspringt `_reap_process`:**

```
server.py:1177-1189  finally:
                         if generation == self._generation:
                             self._alive = False
                             for event in list(self._pending.values()):   # <- ungeschuetzt
                                 event.set()
                         self._reap_process(proc)
```

`_pending` wird von `_send_request` unter `self._lock` mutiert, hier aber **ohne**
Lock als `list(...)` gelesen → `RuntimeError: dictionary changed size during
iteration` (oder jeder andere Fehler in `event.set()`) reißt das `finally` ab,
`_reap_process` läuft nie. Deterministisch nachgestellt (`repro7.py` F1):

```
_read_loop warf RuntimeError: dict changed size during iteration
_process nach dem finally gesetzt: True
Prozess 1702861 lebt noch: True   -> WAISE
```

**Teil 4 (neu, R9B-01) — der Pool verwirft die tote Bridge ohne `shutdown()`:**
`pool.py:104-113` löscht den Eintrag, sobald `bridge.is_alive` False ist (und das
wird es nach einem Heartbeat-Fehler sofort, `server.py:918-923`), ohne den Prozess
zu beenden — der Kill-Fallback existiert nur in `cleanup_stale_bridges:220-221`
und im Eviction-Zweig `pool.py:166-172`. Live (`repro11_pool.py`): 1 → **2**
laufende LSP-Prozesse.

**Fix-Vorschlag:** `_mark_dead()` als einzigen Übergang einführen, der
`shutdown()` (bzw. `_reap_process(self._process)`) aufruft; `ensure_initialized`
und `get_bridge` dürfen einen Prozess nur verwerfen, nachdem er beendet ist
(`if self._process and self._process.poll() is None: self._reap_process()`).
Das `finally` in `_read_loop` in `try/except Exception: pass` um die
Waiter-Schleife legen und `_reap_process` **zuerst** oder in einem eigenen
`finally` ausführen. `_pending` unter `self._lock` kopieren.

---

### R8-10 — Timeout/Prozesstod sehen wie „nichts gefunden" aus: BESTÄTIGT

```
server.py:988-1000   logger.warning("LSP request %s: %s (id=%d, timeout=%.1fs)", ...)
                     if strict: raise LspTimeout(...)
                     return None                      # <- Default: stiller None
```

`goto_definition`/`find_references` rufen `_send_request` **ohne** `strict=True`,
normalisieren `None` zu `[]` und cachen das Ergebnis:

```
server.py:1537-1539  # Cache the result (even None/empty — verhindert Wiederholungen)
                     self._cache_set("definition", file_path, line, character, normalized)
```

TS/JS verdoppeln das Warten, weil der Retry denselben 15-s-Timeout erneut abwartet:

```
server.py:1525-1532  if not normalized and self.language_id in ("typescript", ..., "javascript", ...):
                         self._wait_for_document_ready()
                         result2 = self._send_request("textDocument/definition", {...})
server.py:1573-1580  dito fuer textDocument/references
```

**Live (`repro7.py` F2):** normaler Aufruf → echte Definition; Server per SIGSTOP
angehalten → `goto_definition` liefert nach 15,1 s `None`, `_alive` bleibt `True`,
und der Schlüssel liegt im 5-s-Cache (`_CACHE_TTL = 5.0`, `server.py:520`).

**Fix-Vorschlag:** in `goto_definition`/`find_references` `strict=True` verwenden,
`LspTimeout`/`LspServerDied` in ein strukturiertes Ergebnis
(`{"status": "timeout"|"server_died"}`) übersetzen und **nicht** cachen; TS/JS-Retry
nur bei Erfolg (`normalized == []` **und** kein Fehler).

---

### R8-11 — Systemisch leerer Erfolg: BESTÄTIGT (3 von 3 Teilen)

**a) `fmt_ok({"error": ...})` → `status: ok`** (live, `repro9.py` H3):

```
{"status": "ok", "error": "boom", "hint": "x"}
```

Instanzen: `tools_handler.py:495-498` (`code_rename` ohne Bridge),
`:504-507` (kein Rename-Ergebnis), `:727-734`/`:765-787` (`code_format`-CLI-Fehler),
`:820-823` (keine Bridge), `:831-834` (keine Änderungen),
`actions.py` (Workspace-Edit-Fehler laufen nur in `edits_applied`).

**b) `code_action` meldet `applied: true` bei abgelehnten Edits** —
`actions.py:183-188` setzt `"applied": True` unbedingt; `_apply_workspace_edit`
liefert `{"status": "error: ..."}` pro Datei (`actions.py:62`, `89`).

**c) `code_rename` hinterlässt ein halb umbenanntes Projekt** (live,
`repro8.py` G1/G2 mit pyright):

```
status        : ok
files_affected: 2
applied       : [{"file": ".../a_mod.py", "status": "ok"},
                 {"file": ".../z_mod.py", "status": "error: [Errno 13] Permission denied"}]
a_mod.py: 'def new_name():\n    return 1\n'
z_mod.py: 'from a_mod import old_name\n\nold_name()\n'   <- kaputter Import
```

`_apply_edits_by_file` (`server.py:280-328`) sammelt Fehler pro Datei, rollt aber
nichts zurück; `code_rename_tool:526-528` verpackt das in `fmt_ok`.

**Fix-Vorschlag:** (a) `fmt_ok` soll einen `error`-Schlüssel ablehnen bzw.
`status` auf `"error"` setzen (ein zentraler Ort, `_fmt.py`);
(b) `applied` nur `True`, wenn **alle** Dateien `status == "ok"` haben;
(c) `code_rename` zweiphasig: erst alle Dateien lesen und schreiben können
(Schreibprobe/`os.access` + Backup), dann anwenden, bei Teilfehler aus den
Sicherungen zurückrollen.

---

### R8-12 — `code_format(dry_run=False)` + CLI-Fallback schreibt nie: BESTÄTIGT

```
tools_handler.py:815-819  if bridge is None or not bridge.ensure_initialized():
                              cli_result = _try_cli_formatter(str(target), lang)
                              if cli_result is not None:
                                  return cli_result          # <- vor jedem Write
tools_handler.py:826-830  if not edits:
                              cli_result = _try_cli_formatter(...)
                              if cli_result is not None:
                                  return cli_result
```

`_try_cli_formatter` (`:712-762`) kennt keinen `dry_run`-Parameter und schreibt
nie; es liefert `has_changes: True` (`:761`). Der Write steht ausschließlich in
`code_format_tool:899`.

**Live (`repro2_code_format.py` B4, ruff als Fallback):**

```
roh: ✅ Success | method: cli_fallback | formatter: ruff | diff: ...
applied im Text: False
Datei danach: "x=1\nif x==1:\n    print( 'a' )\n"      <- unveraendert
```

**Fix-Vorschlag:** `_try_cli_formatter(path, lang, dry_run)` und im
`dry_run=False`-Zweig das Ergebnis mit `guard_write` + atomarem Write anwenden
(oder `status: "dry_run_only"` melden, wenn nicht geschrieben wurde).

---

### R8-13 — `is_too_large` fehlt in `tools/symbols.py` und `complexity.py`: BESTÄTIGT

```
tools/symbols.py:205  def _symbols_extract_single(...)
tools/symbols.py:221      source = target.read_bytes()          # kein Guard, kein Import
tools/complexity.py:139   source_bytes = fpath.read_bytes()      # kein Guard
```

Der Fix aus R7-08 sitzt nur im Zwilling:

```
tools/symbols_extractor.py:20   from .._limits import MAX_FILE_BYTES, is_too_large
tools/symbols_extractor.py:271  if is_too_large(target):
tools/symbols_extractor.py:276      return [], 0
```

`tools/symbols.py` importiert `is_too_large` **nirgends** (verifiziert per Suche über
das ganze Paket: Treffer nur in `batch.py:22`, `duplicates_extractor.py:8`,
`unused.py:15`, `symbols_extractor.py:20`). Die live genutzten Importeure sind
`tools/capsule.py:170` und `tools/export.py:63`, `:76` — alle drei aus
`..tools.symbols`, also aus dem ungeschützten Zwilling.

**Live (6,0-MB-Python-Datei, `repro3_limits_unused_batch.py` bzw. Messung):**

```
Datei: 5 897 809 Bytes (> MAX_FILE_BYTES 5 242 880)
code_symbols   : 2,57 s  peakRSS=440 MB  symbol_count=200  total_lines=340002
code_complexity: 5,93 s  peakRSS=614 MB
Kontrolle      : tools/symbols_extractor._symbols_extract_single -> 0 Symbole
                 (WARNING "ueberschreitet MAX_FILE_BYTES (5242880) — uebersprungen")
```

Präzisierung des Symptoms: bei einer Übergröße-Datei **mit** Symbolen wird nicht
„No symbols found" gemeldet (die Meldung `symbols.py:139` greift nur, wenn die
Extraktion leer bleibt) — der Befund ist der fehlende Guard und der
Speicherverbrauch, nicht die Meldung.

**Fix-Vorschlag:** `from .._limits import is_too_large` + Guard am Anfang von
`symbols.py:_symbols_extract_single` und in `complexity.py` vor `read_bytes`
(identisch zu `symbols_extractor.py:271-276`); besser: den Zwilling in
`symbols.py` durch einen Re-Export aus `symbols_extractor.py` ersetzen, damit es
nur noch eine Implementierung gibt.

---

### R8-14 — `changes_applied` gilt nicht für den ast-grep-Pfad: BESTÄTIGT

```
tools/batch.py:735-736  if not dry_run and sg_path and not used_fallback:
                            files_actually_changed = len(files_changed)     # aus dem Vorscan
tools/batch.py:759      result["changes_applied"] = changes_applied if used_fallback else total_matches
```

`total_matches` kommt aus dem **Vorscan** (`_ast_grep_scan`, `:612`), nicht aus dem,
was ast-grep geschrieben hat.

**Live 1 (`repro10.py` I1)** — Rewrite identisch zum Match, es wird nichts geändert:

```
status: ok | used_ast_grep: True | total_matches: 2 | changes_applied: 2 | files_actually_changed: 1
Datei byte-identisch: True
```

**Live 2 (`repro10.py` I2)** — `_ast_grep_apply` liefert `True` (entspricht rc==1
„keine Treffer") bei vorhandenem Vorscan:

```
status: ok | total_matches: 1 | changes_applied: 1 | files_actually_changed: 1
Datei: 'old_name(1)\n'          <- unveraendert
```

Der frühere Repro (schreibgeschützte Datei) ist **behoben**: rc ≥ 2 → `fmt_err`
(`batch.py:633-638`), live bestätigt (`repro3b.py`).

**Fix-Vorschlag:** nach dem ast-grep-Lauf die betroffenen Dateien erneut hashen
(mtime+Größe oder Inhalt) und `changes_applied`/`files_actually_changed` daraus
ableiten; rc==1 bei nicht-leerem Vorscan als Fehler behandeln.

---

### R8-15 — `code_unused_finder` hält Nicht-ASCII-Funktionen für unbenutzt: BESTÄTIGT

```
tools/unused.py:401  source_text = source_bytes.decode("utf-8", errors="replace")   # all_texts
tools/unused.py:423  name = source_bytes[...].decode("utf-8", errors="replace")     # Def-Name
tools/unused.py:486  text = source_bytes[node.start_byte:node.end_byte].decode("utf-8")  # strikt
tools/unused.py:531  source_bytes_c = search_text.encode("utf-8")
```

`_ensure_utf8` (R7-20) existiert in `tools/symbols_extractor.py:86`, wird hier aber
nicht verwendet.

**Präzisierung des Triggers:** solange **alle** Dateien dieselbe (fehlerhafte)
Kodierung haben, kompensieren sich die beiden `errors="replace"`-Dekodierungen
(Def-Name aus Rohbytes → `gr��e`, Aufrufstelle über den re-enkodierten Text → ebenfalls
`gr��e`) — der Befund tritt bei **gemischter** Kodierung auf, dem realistischen
Legacy-Fall (latin-1-Modul + UTF-8-Modul). Live (`repro4.py`):

```
D1  Def latin-1, Aufruf in UTF-8-Datei:
    [{"name": "gr", "file": ".../legacy.py", "line": 1, "total_references": 0}]
    (der Name ist sogar auf "gr" abgeschnitten — tree-sitter trennt am ungueltigen Byte)
D2  Def UTF-8, Aufruf in latin-1-Datei:
    [{"name": "grüße", "file": ".../modern.py", "line": 1, "total_references": 0}]
D3  Kontrolle, alles UTF-8: []   (kein Falschpositiv)
```

**Fix-Vorschlag:** `_ensure_utf8(source_bytes)` (aus `symbols_extractor.py`) vor
`parse`/Dekodierung an allen drei Stellen anwenden; die strikte Dekodierung in
`_walk_ast_for_function_ref:486` durch `errors="replace"` **auf denselben
normalisierten Bytes** ersetzen, damit Def- und Ref-Seite garantiert identisch
dekodieren.

---

## 4. Weitere Beobachtungen an denselben Dateien (nicht als Befund geführt)

- `server.py:918-929` `is_alive` ruft `shutdown()` **innerhalb** des Pool-Locks
  (`pool.py:102/106`) → bis zu 5 s globaler Stillstand aller LSP-Tools. Das ist der
  bereits bekannte **R8-35** und weiterhin offen; er verstärkt R9B-01, weil jeder
  Tool-Call im Stillstand die tote Bridge verwirft.
- `server.py:933` `_send_request(..., timeout=_LSP_REQUEST_TIMEOUT)` bindet den
  Default zur Definitionszeit — ein späteres Setzen von
  `bridge._LSP_REQUEST_TIMEOUT` wirkt nicht (im Repro7 aufgefallen). Nur relevant
  für Tests/Tuning, keine Laufzeitwirkung.
- `migration.py:307` `total_files_changed += file_changes` zählt pro **Regel**:
  eine Datei, die zwei Regeln ändern, zählt zweimal. Reine Zähl-Semantik (P3),
  nicht in die Tabelle aufgenommen.
- `refactor_extractor.py:63` `# Apply changes if not dry-run` ist falsch eingerückt
  (Kommentar auf Spalte 0 mitten in der Funktion) — kosmetisch.
- `pool.py:118-134` startet für jede Config einen Auto-Install-Versuch; bei
  fehlendem `sudo` wird das pro Tool-Call wiederholt (kein negatives Caching).
  Nicht verifiziert, nur aufgefallen.

---

## 5. Reproduktion

```bash
cd /home/jo/.hermes/cache/scratch/r9b
P="env -u PYTHONPATH $HOME/.hermes/hermes-agent/venv/bin/python3"
$P repro1_symlink_offset.py     # R8-06 (Emoji/Formfeed), R8-07 (_apply_workspace_edit)
$P repro2_code_format.py        # R8-06 + R8-07 + R8-12 in code_format
$P repro3_limits_unused_batch.py# R8-13 (RSS-Messung)
$P repro3b.py                   # R8-14 Fail-closed, R8-15 Vorstufe
$P repro4.py                    # R8-15 (gemischte Kodierung) + Kontrolle
$P repro5.py                    # Parent-Symlink (E1), Rollback-Symlink (E2), Fallback
$P repro6_lsp_lifecycle.py      # R8-09 Teil 1/1b, 3 PIDs -> 1 erwartet (pyright)
$P repro7.py                    # R8-09 Teil 3 + R8-10 (Timeout == nichts gefunden)
$P repro8.py                    # R8-11 halb umbenannt, R8-07 code_rename apply
$P repro9.py                    # R8-08 TOCTOU live, fmt_ok(error), ast-grep-Spalten (negativ)
$P repro10.py                   # R8-14 live (2 Varianten), R9B-03 Transkodierung
$P repro11_pool.py              # R9B-01 Pool-Waise (2 PIDs)
$P repro12_crlf.py              # R9B-02 CRLF-Verlust
```

`repro6`/`repro11` starten echte Language-Server (pyright-langserver / pylsp) und
beenden sie am Ende selbst; `pytest` wurde für diese Prüfung nicht benötigt, die
bestehende Suite bleibt unberührt.

---

## 6. Empfohlene Reihenfolge

1. **R8-09 / R9B-01** (Prozesslecks, 1 Fix an einer Stelle: `_mark_dead()` +
   `get_bridge` reapt vor dem Verwerfen) — jeder Heartbeat-Fehler kostet heute
   einen dauerhaft laufenden Language-Server.
2. **R8-07 / R8-08 / R9B-05** als ein Umbau: gemeinsamer
   `open_for_write()`/`atomic_write()` in `_write_guard.py` (Komponenten-Symlink-
   Check + `O_NOFOLLOW` + `os.replace`), dann alle 14 Senken darauf umstellen.
   Vorher bleibt E1 (`linkdir/mod.py`) auf **jedem** Pfad offen, inklusive der vier
   „geschützten".
3. **R8-06 / R9B-02** (Offset + Zeilenenden): `_line_starts`/`_utf16_col_to_index`
   zentralisieren, `newline=""` überall.
4. **R8-11 / R8-12 / R8-14 / R9B-04** (Erfolgsmeldungen): `fmt_ok` mit
   `error`-Schlüssel ablehnen, `applied`/`changes_applied` aus echten Writes ableiten.
5. **R8-13 / R8-15 / R9B-03 / R9B-09** (Größen- und Kodierungs-Guards, ein
   gemeinsamer `_read_source()` mit `_ensure_utf8` + `is_too_large`).
6. **R8-10** (Timeout-Semantik) und die P3-Reste (R9B-06/07/08).
