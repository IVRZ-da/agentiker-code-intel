# Bughunt Runde 8-B — LSP-Bridge: Lebenszyklus, Nebenläufigkeit, Schreibpfade

**Ziel:** `/home/jo/.hermes/plugins/code_intel` (Version 0.6.53)
**Frage:** Was decken die R7-Fixes (R7-21 Symlink-Ziel, R7-22 stderr-Symlink, R7-27
O_NOFOLLOW im Backup, R7-24 guard_write-Fallback) **nicht** ab — insbesondere
Prozess-Lebenszyklus, Nebenläufigkeit, Zeitbudgets, Guard-Kette und Fehler-Semantik?

**Methode:** Quelltext gelesen (`lsp/bridge/server.py`, `lsp/bridge/pool.py`,
`_write_guard.py`, `_atomic.py`, `lsp/tools_handler.py`, `lsp/extra/actions.py`,
`tools/{batch,migration,pattern}.py`, `tools/ast_edit_tools/*`), zusätzlich
ausgeführte Proben in `~/.hermes/cache/scratch/r8b` (eigener Fake-LSP-Server,
kein echter Language-Server gestartet, alle Proben mit `timeout`).

**Nichts geändert.** Kein Produktivcode, keine Tests, kein Commit. Die Proben
schreiben ausschließlich unter dem Scratch-Verzeichnis.

**Kurzfassung:** Die R7-Fixes sind an den Stellen, an denen sie landeten, korrekt —
aber die Guard-Kette hat **zwei Implementierungen von „WorkspaceEdit anwenden"**
(`server._apply_edits_by_file`, gefixt; `actions._apply_workspace_edit`, nicht gefixt),
**sechs von elf Schreibpfaden ohne `reject_symlink_target`**, und der
LSP-Lebenszyklus hat **drei Wege, auf denen ein Language-Server als Waise
weiterläuft**. Der häufigste Fehler nach außen ist der „leere Erfolg":
`status: "ok"` bei abgelehnten, fehlgeschlagenen oder gar nicht ausgeführten
Schreibvorgängen.

---

## Befunde

### R8-B1 Ein Heartbeat-Fehler macht die Bridge „tot", tötet aber den Prozess nicht — der nächste Aufruf startet einen zweiten Server

**Datei:** `lsp/bridge/server.py:680-687`, `:704-709`, `:736-760`; `lsp/bridge/pool.py:104-113`
**Severity:** P2

```python
        except LspRequestError as exc:
            self._alive = False
            self._initialized = False
            logger.warning(
                "LSP server %s heartbeat failed (%s) — marking as dead",
```

`_send_heartbeat()` setzt bei einem Heartbeat-Timeout nur die Flags. Es folgt
**kein** `shutdown()`, kein `_reap_process()`, kein `terminate()`. Der Prozess
läuft weiter, sein Reader-Thread auch.

Ablauf:

1. Server hängt (z. B. tsserver indiziert ein Riesen-Repo). Nach
   `_LSP_HEARTBEAT_INTERVAL` (60 s) feuert `ensure_initialized` den Heartbeat
   (`server.py:704-709`), der nach 10 s `LspRequestError` wirft → `_alive=False`.
2. `is_alive` liefert ab jetzt `False` (`server.py:919-920`: `if not self._alive … return False`).
3. `LSPManager.get_bridge` löscht die Bridge aus dem Pool (`pool.py:111-113`:
   `del self._bridges[key]`) — der einzige Halter des Prozesses verschwindet,
   **ohne** dass `shutdown()` je lief.
4. Der nächste Tool-Aufruf legt eine neue Bridge an und startet **einen zweiten
   Prozess** auf demselben Workspace. Beim Start wird `self._stderr_file`
   überschrieben (`server.py:756-762`), ohne das alte Handle zu schließen → ein
   FD-Leak pro Neustart, dazu zwei pyright/tsserver im Speicher.

Mini-Repro (ausgeführt; Fake-LSP antwortet auf `initialize`, danach nie):

```
pid1: 4114618
ensure_initialized (Heartbeat faellig) -> False
nach Heartbeat-Fehler: _alive = False | is_alive = False
alter Prozess lebt weiter: True
ensure_initialized erneut -> True
pid2: 4114669 | verschieden: True
nach Neustart: alter Prozess lebt noch: True | neuer lebt: True
Anzahl lsp-reader-Threads: 2
```

Zwei Prozesse, zwei Reader-Threads, ein Waise. Aufgeräumt wird er nie:
`atexit` → `shutdown_all` iteriert nur `self._bridges` (`pool.py:180-183`), und
die Waise ist dort nicht mehr enthalten.

**Fix-Richtung:** in `_send_heartbeat` bei Ausfall `self.shutdown()` (oder
`_reap_process()`) aufrufen, nicht nur Flags setzen; `_start_and_init` soll ein
vorhandenes `_stderr_file` schließen, bevor es ersetzt wird.

---

### R8-B2 Ein Request-Timeout räumt nichts auf: kein Backoff, kein Reconnect, und der Idle-Reaper kann nie greifen

**Datei:** `lsp/bridge/server.py:981-1000`, `:1008-1014`, `:917-928`, `:633-654`
**Severity:** P2

```python
            else:
                with self._lock:
                    self._pending.pop(req_id, None)
                    self._responses.pop(req_id, None)
                    self._errors.pop(req_id, None)
                proc = self._process
                died = proc is not None and proc.poll() is not None
```

Der Timeout-Zweig räumt nur die eigenen Dict-Einträge ab und gibt `None` zurück.
Er tut **nicht**: `_record_lsp_failure()` (Circuit-Breaker), `_alive = False`,
`terminate()`. Der Circuit-Breaker wird ausschließlich aus
`ensure_initialized`/`_start_and_init` gespeist (`server.py:714-717`), also nie
von einem hängenden Server.

Dazu der zweite Teil — im `finally`:

```python
        finally:
            with self._lock:
                self._pending.pop(req_id, None)
            self._last_activity = time.monotonic()
            self._last_used = time.monotonic()
```

`_last_activity` wird **auch nach einem Timeout** vorgespult. `is_alive` prüft
genau darauf (`server.py:925`: `if time.monotonic() - self._last_activity > _LSP_IDLE_TIMEOUT`).
Ein Server, der jede Anfrage in den Timeout laufen lässt, gilt damit als
„aktiv" und wird nie durch den Idle-Timeout beendet — jeder Tool-Aufruf zahlt
erneut 15 s (`_LSP_REQUEST_TIMEOUT`, `server.py:107`), bis der 60-s-Heartbeat
zuschlägt (und dann Befund R8-B1 auslöst).

Mini-Repro (ausgeführt):

```
request -> None in 0.40s
alive-Property: True | _alive: True | _initialized: True
failure_count: 0 | circuit_open_until: 0.0
_last_activity wurde vorgespult: True
Prozess laeuft noch: True
2. request -> None in 0.40s, failure_count=0
```

**Fix-Richtung:** im Timeout-Zweig `_record_lsp_failure()` aufrufen und
`_last_activity` **nicht** bei Timeout setzen (oder einen separaten
`_last_success`-Stempel für den Idle-Reaper verwenden).

---

### R8-B3 Nur der Heartbeat ist `strict` — Timeout und Prozesstod sehen für den Aufrufer aus wie „nichts gefunden", und bei TS/JS wird der Timeout verdoppelt und das leere Ergebnis 5 s gecacht

**Datei:** `lsp/bridge/server.py:671` (einziger `strict=True`), `:1487`, `:1525-1532`,
`:1537-1539`, `:1561`, `:1573-1587`
**Severity:** P2

```python
            result = self._send_request("textDocument/definition", {
                "textDocument": {"uri": f"file://{file_path}"},
                "position": {"line": line, "character": character},
            })
```

Kein `strict=True`. Damit ist ein Timeout (`None`), ein toter Prozess (`None`)
und „Server sagt: nicht gefunden" (`None`/leer) derselbe Wert. Suche über den
ganzen Baum: `strict=True` kommt genau einmal vor, im Heartbeat
(`server.py:667-672`).

Verschärfend, direkt danach:

```python
        # Cache the result (even None/empty — verhindert Wiederholungen)
        self._cache_set("definition", file_path, line, character, normalized)
        return normalized
```

Ein Timeout wird als `[]` **in den Antwort-Cache geschrieben** (`_CACHE_TTL = 5.0`).
Fünf Sekunden lang beantwortet die Bridge dieselbe Frage mit „keine Definition",
ohne den Server zu fragen — ein transienter Hänger wird zur Tatsache.

Und für TypeScript/JavaScript wird bei leerem Ergebnis sofort ein **zweiter**
Request mit vollem Timeout nachgeschoben (`server.py:1525-1532`, ebenso
`find_references` `:1573-1582`): aus 15 s Hänger werden 30 s + 0,5 s
`_wait_for_document_ready`, danach 5 s „nichts gefunden".

**Fix-Richtung:** `strict=True` in den Nutz-Anfragen verwenden und
`LspTimeout`/`LspServerDied` bis ins Tool-Ergebnis durchreichen; Fehler-/
Timeout-Ergebnisse nicht cachen.

---

### R8-B4 `fmt_ok({"error": ...})` liefert `status: "ok"` — Fehler werden als Erfolg ausgegeben

**Datei:** `_fmt.py:111-125`; Aufrufer: `lsp/tools_handler.py:493-507`, `:815-834`;
`lsp/extra/actions.py:166-167`, `:183-188`; `lsp/tools_handler.py:726-787`
**Severity:** P2

```python
    if json_mode():
        payload: dict = {"status": "ok", **data}
```

`status` wird zuerst gesetzt; ein von `data` mitgebrachtes `status` gewinnt
(absichtlich, siehe Docstring), aber ein `error`-Key ändert nichts. Wer als
Agent auf `status` verzweigt — und das ist der dokumentierte Vertrag — liest
einen Fehlschlag als Erfolg.

Mini-Repro (ausgeführt):

```
--- fmt_ok mit error-Key (code_rename ohne LSP) ---
{
  "status": "ok",
  "error": "No LSP bridge available for language=python",
  "hint": "LSP server is required for semantic rename."
}
```

Betroffene Stellen mit echtem Fehlerinhalt in `fmt_ok`:

* `code_rename_tool` ohne LSP: `fmt_ok({"error": "No LSP bridge available ..."})`
  (`lsp/tools_handler.py:494-498`) — ein Rename, der nie stattfand, ist `ok`.
* `code_rename_tool` mit fehlgeschlagenen Edits: `fmt_ok(result)` mit
  `result["applied"] = [{... "status": "error: ..."}]` (`:526-528`) — siehe R8-B6.
* `code_format_tool` ohne LSP: `fmt_ok({"error": ...})` (`:820-823`) und
  `fmt_ok({"info": "no changes"})` (`:831-834`).
* `code_action` bei `apply_index` außerhalb des Bereichs:
  `fmt_err("Path not found: <path>")` (`extra/actions.py:166-167`) — falscher Text,
  siehe R8-B16.
* `_try_cli_formatter`: jeder Ausnahmefall wird `fmt_ok({... "error": ...})`
  (`lsp/tools_handler.py:726-787`) — siehe R8-B10.

**Fix-Richtung:** `fmt_ok` soll bei vorhandenem `error`-Key auf
`status: "error"` umschalten (oder die Aufrufer auf `fmt_err`/`fmt_warn`
umstellen); ein Test, der `fmt_ok({"error": ...})["status"] == "error"` prüft.

---

### R8-B5 `code_action apply_index=N` meldet `applied: true`, auch wenn jeder Datei-Edit abgelehnt wurde

**Datei:** `lsp/extra/actions.py:183-188`
**Severity:** P2

```python
    return fmt_ok({
        "applied": True,
        "action": {"title": action.get("title", ""), "kind": action.get("kind", "")},
        "edits_applied": applied_edits,
        "command_result": cmd_result,
    })
```

`applied_edits` enthält pro Datei `status: "error: ..."` — der Gesamtergebnis
bleibt `applied: true`. Ebenso, wenn die Action **weder** `edit` **noch**
`command` hat: dann sind beide Listen leer und trotzdem steht `applied: true`.

Mini-Repro (ausgeführt, Aktion mit Edit auf `/etc/passwd`):

```
{"status": "ok", "applied": true,
 "action": {"title": "Fix", "kind": "quickfix"},
 "edits_applied": [{"file": "/etc/passwd", "edits": 1,
                    "status": "error: Write denied: '/etc/passwd' is a protected file. ..."}],
 "command_result": null}
```

Der Agent liest: Quick-Fix angewandt. Tatsächlich: nichts geschrieben.

**Fix-Richtung:** `applied = bool(applied_edits) and all(s["status"] == "ok" …)`,
plus `errors`-Liste; bei komplettem Fehlschlag `fmt_err`.

---

### R8-B6 `code_rename` (apply) ist über Dateien nicht atomar: eine abgelehnte Datei hinterlässt ein halb umbenanntes Projekt — mit `status: "ok"`

**Datei:** `lsp/bridge/server.py:280-328` (Schleife `for fp, tedits in edits_by_file.items()`)
**Severity:** P2

```python
    for fp, tedits in edits_by_file.items():
        _denied = guard_write(fp)
        if _denied:
            applied.append({"file": fp, "edits": len(tedits), "status": f"error: {_denied}"})
            continue
```

Jede Datei wird separat geschrieben, es gibt kein Rollback und keinen
Abbruch bei Fehlern. Ein Rename über 12 Dateien, bei der die siebte abgelehnt
wird, lässt sechs Dateien mit `new_name` und sechs mit `old_name` zurück — das
Projekt ist danach nicht kompilierbar. Nach außen: `status: "ok"` (R8-B4), die
Fehler stehen nur in der `applied`-Liste.

Mini-Repro (ausgeführt, zwei Dateien, eine davon `.env` = von der Denylist geschützt):

```
applied: [{"file": ".../a.py", "edits": 1, "status": "ok"},
          {"file": ".../.env", "edits": 1, "status": "error: Write denied: ..."}]
a.py  -> new_name()
.env  -> old_name()
Tool-Antwort: {"status": "ok", "dry_run": false, "files_affected": 2, "applied": [...]}
```

**Fix-Richtung:** erst **alle** Ziele prüfen (`guard_write` + `reject_symlink_target`
+ Schreibbarkeit), dann schreiben; bei Teilfehler die bereits geschriebenen
Dateien aus einem In-Memory-Backup zurücksetzen und `fmt_err` liefern.

---

### R8-B7 Die Symlink-Ablehnung aus R7-21 fehlt auf sechs von elf Schreibpfaden — `code_rename` schreibt durch einen Symlink in eine fremde Datei

**Datei:** `lsp/bridge/server.py:288` (nur `guard_write`), `lsp/extra/actions.py:60`,
`lsp/tools_handler.py:896`, `tools/pattern.py:105`, `tools/batch.py:640`,
`tools/migration.py:296` — jeweils ohne `reject_symlink_target`
**Severity:** P2

```python
        _denied = guard_write(fp)
        if _denied:
            applied.append({"file": fp, "edits": len(tedits), "status": f"error: {_denied}"})
            continue
        try:
            with open(fp, "r", encoding="utf-8", newline="") as f:
```

`guard_write` prüft den **realpath** gegen die Denylist — ein Symlink auf eine
harmlose Projektdatei passiert die Prüfung. Geschrieben wird danach mit
`open(fp, "w")`, also **durch** den Link. Genau das sollte R7-21 verhindern;
die Funktion existiert (`_write_guard.py:103-117`) und wird von den fünf
`ast_edit_tools` benutzt, hier nicht.

Mini-Repro (ausgeführt):

```
reject_symlink_target(link) -> Write denied: '.../mod.py' is a symlink to '.../real/mod.py'. Pass the target path itself.
_apply_edits_by_file        -> [{'file': '.../mod.py', 'edits': 1, 'status': 'ok'}]
Ziel-Datei (real/mod.py): def new_name():
link ist noch Symlink: True
```

Der Nutzer editiert „mod.py", geändert wird `real/mod.py`; die Antwort nennt
den Link-Pfad und `status: ok`.

**Vollständige Matrix (Stand 0.6.53):**

| Schreibpfad | `guard_write` | `reject_symlink_target` | atomar (tmp+rename) | Backup |
|---|---|---|---|---|
| `replace_body` / `insert_before` / `insert_after` / `move` / `safe_delete` | ja | **ja** | nein (`write_bytes`) | ja (`_backup.py`, O_NOFOLLOW) |
| `server._apply_edits_by_file` (code_rename apply) | ja | **nein** | nein | nein |
| `actions._apply_workspace_edit` (code_action apply) | ja | **nein** | nein | nein |
| `tools_handler.code_format_tool` | ja | **nein** | nein | nein |
| `tools/pattern._apply_refactor_changes` (code_refactor apply) | ja | **nein** | nein | nein |
| `tools/batch` Text-Fallback | ja (`guard_write_in_root`) | **nein** | nein | `.bak` **ohne** Guard (R8-B11) |
| `tools/migration` | ja + `guard_write_in_root` | **nein** | nein | nein |
| `_atomic.atomic_write_json` (Symbol-Cache) | – | – | **ja** | – |

Kein einziger Nutzerdatei-Schreibpfad ist atomar; `_atomic.py` wird
ausschließlich für JSON-Caches benutzt (`_atomic.py:1-42`). Ein Absturz
zwischen `open(fp, "w")` (truncate!) und `f.write()` hinterlässt eine leere
oder halbe Quelldatei — bei `replace_body` rettbar über die `.bak`, bei den
übrigen sechs Pfaden nicht.

**Fix-Richtung:** `reject_symlink_target` in alle sechs Pfade; einen gemeinsamen
Helfer `write_text_atomic(path, text)` (tmp + `os.replace`, Modus/Owner vom
Original übernehmen) statt `open(..., "w")`/`write_text`.

---

### R8-B8 `_apply_workspace_edit` hat die F14-Korrekturen nicht: Formfeed und Emoji verschieben die Offsets — Datei wird an der falschen Stelle geändert, `status: ok`

**Datei:** `lsp/extra/actions.py:64-87` — im Gegensatz zu `server.py:266-304`
**Severity:** P2

```python
            lines_arr = content.splitlines(keepends=True)

            def _offset(ln: int, ch: int) -> int:
                return sum(len(line) for line in lines_arr[:ln]) + ch
```

`str.splitlines` trennt zusätzlich an `\x0b`, `\x0c`, `\u2028`, `\x85`; LSP-Zeilen
enden nur an `\n`. Und `ch` ist eine UTF-16-Spalte, kein Python-Index. Beides
wurde in `_apply_edits_by_file` repariert (`_line_starts`, `_utf16_col_to_index`,
`server.py:245-277`) — in der zweiten Implementierung nicht. Der Kommentar in
`server.py:249-251` beschreibt genau diesen Fehler („landet bei jedem Emoji um
eins daneben, mit `status: ok`").

Mini-Repro (ausgeführt, beide Fälle `status=ok`):

```
[WorkspaceEdit + Formfeed] status=ok richtig=False
   erwartet: 'a\x0cb\nZ\n' | geschrieben: 'a\x0cZ\nc\n'
[WorkspaceEdit + Emoji-Spalte] status=ok richtig=False
   erwartet: "x = '😀'; Q = 1\n" | geschrieben: "x = '😀'; yQ= 1\n"
```

Der zweite Fall ist kaputtes Python (`yQ= 1`) nach einem „erfolgreichen"
`code_action`-Quick-Fix.

**Fix-Richtung:** `_apply_workspace_edit` auf `server._apply_edits_by_file`
delegieren (eine Implementierung, ein Fix) — die R7-15-Lehre aus
`tools/cache.py:133-144` gilt hier genauso.

---

### R8-B9 `code_format` korrumpiert Dateien mit Formfeed oder Emoji und meldet `applied: true`

**Datei:** `lsp/tools_handler.py:842-868`
**Severity:** P2

```python
    content = list(original)  # character-level list
...
        lines_arr = original.splitlines(keepends=True)
        def _offset(ln: int, ch: int) -> int:
            return sum(len(x) for x in lines_arr[:ln]) + ch
```

Dieselbe Ursache wie R8-B8, hier zusätzlich gegen `list(original)` (Zeichenliste
des Originals) angewendet. `_offset` ist die Position in der *splitlines*-
Zerlegung, nicht die LSP-Zeile.

Mini-Repro (ausgeführt, Fake-Bridge liefert die Edits):

```
[Formfeed in Zeile 0]
  original : 'a\x0cb\nc\n'
  erwartet : 'a\x0cb\nZ\n'
  Ergebnis : 'a\x0cZ\nc\n' | identisch: False
  status: ok | applied: True
[Emoji-Spalte (LSP zaehlt UTF-16)]
  original : "x = '😀'; y = 1\n"
  erwartet : "x = '😀'; Q = 1\n"
  Ergebnis : "x = '😀'; yQ= 1\n" | identisch: False
  status: ok | applied: True
```

**Fix-Richtung:** wie R8-B8 — die vorhandenen Helfer (`_line_starts`,
`_utf16_col_to_index`) benutzen, nicht neu erfinden.

---

### R8-B10 `code_format(dry_run=False)` mit CLI-Fallback schreibt nie, meldet aber `status: ok` + `has_changes: true`

**Datei:** `lsp/tools_handler.py:690-787`, Aufruf `:815-834`
**Severity:** P2

```python
        formatted = result.stdout
        if formatted == original:
...
        return fmt_ok({
            "path": path,
            "language": lang,
            "method": "cli_fallback",
            "formatter": cmd[0],
            "diff": diff_lines[:100],
            "has_changes": True,
        })
```

`_try_cli_formatter` ruft `ruff format -`/`prettier --stdin-filepath` mit
`input=original` auf und gibt **nur den Diff** zurück. Kein Schreibvorgang —
weder hier noch im Aufrufer. `code_format_tool(dry_run=False)` liefert genau
dieses Dict als Endergebnis: „formatiert" ohne Formatierung.

Mini-Repro (ausgeführt, ruff ist installiert):

```
Tool-Antwort: {"status": "ok", ..., "method": "cli_fallback", "formatter": "ruff",
               "diff": ["--- a/ugly.py", ..., "+x = 1\n", "+if x == 1:\n", "+    print(\"a\")\n"],
               "has_changes": true}
Datei unveraendert: True
```

**Fix-Richtung:** entweder den Fallback tatsächlich schreiben lassen (durch
`guard_write` + atomaren Write) oder das Ergebnis klar als Vorschlag markieren
(`applied: false`, `status: "info"`) und im Tool-Text sagen, dass nichts
geändert wurde.

---

### R8-B11 `code_batch_refactor` (Text-Fallback) schreibt die `.bak` durch einen baumelnden Symlink nach außerhalb des Projektbaums

**Datei:** `tools/batch.py:643-648`
**Severity:** P2

```python
            try:
                bak_path = filepath.with_suffix(filepath.suffix + ".bak")
                if not bak_path.exists():
                    shutil.copy2(str(filepath), str(bak_path))
                filepath.write_text(new_text, encoding="utf-8")
```

`bak_path.exists()` folgt dem Link. Ein **baumelnder** Symlink `m.py.bak →
../../irgendwohin.py` liefert `False` → `shutil.copy2` legt die Zieldatei an
und schreibt den Dateiinhalt dorthin. Kein `guard_write`, kein
`guard_write_in_root`, kein `O_NOFOLLOW` — genau die Klasse, die R5-F13 für
`_backup.py` geschlossen hat (`tools/ast_edit_tools/_backup.py:30-62`, mit
`O_NOFOLLOW` und `errno.ELOOP`-Behandlung); dieser Pfad wurde nicht mitgezogen.

Mini-Repro (ausgeführt; `$A`-freies Muster, `_find_ast_grep` auf `None` gepatcht):

```
status: ok | changes_applied: 1 | files_changed: 1
m.py -> new_fn()()
Ziel des .bak-Symlinks existiert jetzt: True
Inhalt (Kopie der Datei, ausserhalb des Baums): 'old_fn()\n'
bak bleibt Symlink: True
```

**Fix-Richtung:** `create_backup()` aus `ast_edit_tools/_backup.py` benutzen
(guard + `O_NOFOLLOW`), nicht `shutil.copy2`.

---

### R8-B12 `code_batch_refactor` (Text-Fallback) behandelt das ast-grep-Muster als Python-Regex: `$ARG` findet nie etwas, `old_fn()` erzeugt `new_fn()()` — beides `status: ok`

**Datei:** `tools/batch.py:216-218` (`_fallback_scan`), `:375-381` (`_fallback_apply`)
**Severity:** P1

```python
        try:
            compiled = re.compile(pattern)
        except re.error:
            compiled = re.compile(re.escape(pattern))
```

Das übergebene Muster ist laut Signatur/Docstring ein **ast-grep**-Muster
(`console.log($ARG)`, siehe `tools_handler`-Schema und Modul-Docstring). Im
Text-Fallback wird es unverändert als Python-Regex kompiliert. `$` ist dort ein
Endanker — `$ARG` kann nie matchen. Und `old_fn()` ist eine leere
Capture-Gruppe, matcht also nur `old_fn`; der Rest `()` bleibt stehen und der
Rewrite wird angehängt.

Mini-Repro (ausgeführt):

```
pattern='console.log($ARG)'      -> Treffer: 0
pattern='console.log'            -> Treffer: 1
```

```
status: ok | changes_applied: 1 | files_changed: 1
m.py -> new_fn()()
```

Der dokumentierte Standardfall (`console.log($ARG)` → `console.info($ARG)`)
liefert im Fallback also „0 Treffer, alles ok"; ein Mustern mit Klammern
zerstört die Datei und meldet Erfolg. `_rewrite_to_python_template`
(`batch.py:256-281`) übersetzt nur die **Rewrite**-Seite, nicht das Muster.

**Fix-Richtung:** im Fallback entweder `re.escape` + gezielte `$VAR`-Übersetzung
(`$A` → `(?P<A>...)`) für das Muster, oder den Fallback für Muster mit
Metavariablen ablehnen (fail closed) statt sie als Regex zu interpretieren.

---

### R8-B13 `is_alive` läuft unter dem Pool-Lock und führt dort `shutdown()` aus — bis ~10 s globaler Stillstand aller LSP-Tools

**Datei:** `lsp/bridge/pool.py:102-113`, `:146-153`; `lsp/bridge/server.py:917-928`, `:870-894`
**Severity:** P3

```python
        with self._lock:
            # Check for existing bridge
            if key in self._bridges:
                bridge = self._bridges[key]
                if bridge.is_alive:
```

`is_alive` ist keine reine Abfrage: bei Idle-Timeout ruft es `shutdown()`
(`server.py:925-928`). `shutdown()` schickt einen `shutdown`-Request mit
`timeout=5` und ruft danach `terminate()` + `wait(timeout=5)`. Beides passiert,
während der Aufrufer `LSPManager._lock` hält — jeder andere `get_bridge`-Aufruf
(jede Sprache, jedes Projekt) wartet so lange.

Gemessen (Fake-Server, der `shutdown` nicht beantwortet): der `shutdown`-Request
läuft in den 5-s-Timeout — genau das ist der Normalfall bei einem hängenden
Server, also dem Fall, für den der Idle-Timeout gedacht ist.

Kein Deadlock (die Lock-Reihenfolge ist überall `manager._lock` →
`bridge._init_lock`), aber ein globaler Stall. **Fix-Richtung:** in `get_bridge`
nur den Zustand lesen (`bridge._alive and bridge._process.poll() is None`), das
Aufräumen außerhalb des Locks erledigen — so wie es die Eviction
(`pool.py:161-173`) schon macht.

---

### R8-B14 Eine Ausnahme im Reader-`finally` überspringt `_reap_process` — der Server überlebt seinen Reader

**Datei:** `lsp/bridge/server.py:1177-1189`
**Severity:** P3

```python
        finally:
            if generation == self._generation:
                self._alive = False
                # Wake up any pending waiters — nur die der eigenen Generation.
                for event in list(self._pending.values()):
                    event.set()
            self._reap_process(proc)
```

Die Iteration läuft **ohne** `self._lock`, während `_send_request` `_pending`
unter dem Lock poppt (`server.py:1009-1010`). `list(dict.values())` wirft bei
gleichzeitiger Größenänderung `RuntimeError: dictionary changed size during
iteration` — und dann wird der Rest des `finally`, inklusive
`_reap_process(proc)`, übersprungen. Der Prozess lebt weiter, `_alive=False`,
`is_alive=False` → der Pool entfernt die Bridge (R8-B1, Schritt 3) → Waise.

Repro (Determinismus durch Injektion der Ausnahme an genau dieser Zeile; ein
Reader-Abbruch durch `os.read`-Fehler bei lebendem Server ist der reale Auslöser):

```
Exception in thread lsp-reader:
  File ".../lsp/bridge/server.py", line 1184, in _read_loop
    for event in list(self._pending.values()):
RuntimeError: dictionary changed size during iteration
_alive nach Reader-Abbruch: False | is_alive: False
Server-Prozess lebt noch (kein _reap_process): True
```

Ehrlich dazu: das *Rennen* selbst habe ich in 10 s nicht getroffen (siehe
„Verworfen"); belegt ist die Folge — eine Ausnahme an dieser Stelle lässt den
Prozess stehen.

**Fix-Richtung:** `try/except` um die Waiter-Schleife, `_reap_process` in ein
eigenes `finally`; Snapshot unter `self._lock` bilden.

---

### R8-B15 Falscher Fehlertext: „Path not found" für LSP-Ausfall und für `apply_index` außerhalb des Bereichs

**Datei:** `lsp/extra/actions.py:137-138`, `:166-167`; `lsp/extra/actions.py:129-130`
**Severity:** P3

```python
    manager = get_lsp_manager()
    bridge = manager.get_bridge(lang, str(target))
    if bridge is None or not bridge.ensure_initialized():
        return fmt_err(f"Path not found: {path}")
```

Der Pfad existiert (zwei Zeilen vorher geprüft, `:125-126`); es fehlt der
Language-Server. Der Agent sucht daraufhin den Fehler im Pfad. Dieselbe
Copy-Paste-Zeile steht für „Index außerhalb des Bereichs" (`:166-167`) und
liefert bei nicht erkannter Sprache `"No LSP bridge for None"` (`:129-130`),
weil `lang` dort garantiert `None` ist.

**Fix-Richtung:** Text und Ursache auseinanderhalten („LSP server for python
unavailable — install pyright", „apply_index 7 out of range (3 actions)").

---

## Verworfen

* **ID-Kollision / Antwort geht an den falschen Aufrufer.** `_req_id` ist ein
  monoton wachsender `int` ohne Wiederverwendung (`server.py:942-946`), Python-Ints
  laufen nicht über. `_dispatch` trennt Response (`method is None`), Server-Request
  (`id` **und** `method`) und Notification strikt (`server.py:1221-1241`); eine
  Server-Anfrage kann eine pending Client-ID also nicht mehr konsumieren (das war
  R5-F8/F9). Eine Key-Drift (Server echot `"7"` statt `7`) wäre theoretisch
  tödlich — `json.loads` liefert für Zahlen `int`, und alle Zielserver
  (pyright, tsserver, gopls) echotieren die Zahl; kein Beleg, keine Reproduktion.
* **Unbekannte IDs hängen einen Aufrufer.** Sie tun es nicht: `_responses[msg_id]`
  wird gesetzt, `_pending.get(msg_id)` ist `None`, es wird nur geloggt
  (`server.py:1232-1236`). Der Waiter hat immer ein eigenes Timeout. Der
  *Speicher*-Effekt (verspätete Antworten sammeln sich in `_responses`, bis
  `shutdown()` sie räumt) ist **bereits R6-P3** („Verspätete Antworten sammeln
  sich unbegrenzt") und unverändert offen — hier nicht doppelt gezählt.
* **Doppel-Start durch ein Rennen in `get_bridge`.** Der Verlierer baut eine
  `LSPBridge`, die im Konstruktor **keinen** Prozess startet (Dataclass ohne
  `__post_init__`, `server.py:456-516`), und wird beim Race-Check verworfen
  (`pool.py:146-153`). Kein zweiter Prozess. (Der Doppel-Start aus R8-B1 ist
  kein Rennen, sondern ein Zustandsfehler.)
* **Pool-Erschöpfung blockiert ohne Timeout.** Nein: `max_bridges = 8`, die
  Eviction läuft außerhalb des Locks und hat einen `kill()`-Fallback mit
  `wait(timeout=3)` (`pool.py:155-173`). Offen bleibt nur, dass eine Eviction
  einen *laufenden* Request treffen kann — die Folge ist der leere Erfolg aus
  R8-B3, kein Hänger.
* **Symbol-Cache: Sperre nicht wirksam / nicht reentrant.** `_SYMBOL_CACHE` und
  `_SYMBOL_LOCK` existieren genau einmal und werden von `tools/cache.py`
  importiert (`tools/cache.py:46-52`); der Lock ist ein `RLock`
  (`tools/base.py:40`), passend für `_invalidate_cache` → `_set_cache`-Verschachtelung.
  Die R5-F20/R7-10-Fixes halten.
* **`_DIR_SYMBOL_CACHE` doppelt definiert** (`tools/cache.py:57` vs.
  `code_tools.py:34`): die Kopie in `code_tools` wird von niemandem mehr
  geschrieben, also nur eine wirkungslose Alt-Referenz (Cache-Miss, kein falsches
  Ergebnis). Der Dir-Cache validiert sich über `_dir_signature`
  (`symbols_extractor.py:340-348`), deshalb nach Edits nicht veraltet.
* **`symbols.py:261-262` (`if cache_key in _SYMBOL_CACHE: … _SYMBOL_CACHE[cache_key]`)
  als KeyError-Rennen:** das Fenster ist zwei Bytecode-Instruktionen; in 8 s mit
  zwei schreibenden Threads nicht getroffen. Strukturell möglich (Eviction
  `popitem` unter Lock, Leser ohne), aber ohne Beleg → nicht als Befund geführt.
* **Writer-Sentinel wird nie gesendet** (`server.py:1071`, `put(None)` existiert
  nicht): bereits R6-P4. Konsequenz unverändert — pro evicteter Bridge bleibt ein
  daemon-Thread an `q.get()` hängen; bei 8 Bridges + Evictions wächst die
  Thread-Zahl über die Sitzung.
* **`auto_install` blockiert `get_bridge` minutenlang:** hinter
  `CODE_INTEL_LSP_AUTO_INSTALL=1` (Default aus, `lsp/auto_install.py:29-31`, `:117`)
  und mit eigenen Timeouts (60-120 s). Kein Befund im Defaultbetrieb.

---

## Geprüft-ohne-Befund

* **`shutdown()` ist reentrant und räumt auf:** `_init_lock` ist `RLock`
  (`server.py:493`), die Fehlerpfade in `_start_and_init` (Binary fehlt, sofortiger
  Exit, Init-Timeout) rufen `shutdown()` unter gehaltenem Lock und laufen nicht
  in einen Selbst-Deadlock; `_process` wird auf `None` gesetzt, `_stderr_file`
  geschlossen, `_pending`/`_responses` geleert (`server.py:862-915`).
  Probe: `init → True`, `shutdown → process=None, _alive=False`.
* **Init-Timeout tötet den Prozess:** `server.py:830-841` → `shutdown()` →
  `terminate()`; im Versuch mit einem nicht antwortenden Server war der Prozess
  danach weg.
* **`atexit.register(_lsp_manager.shutdown_all)`** existiert (`pool.py:232`) und
  erfasst alle noch im Pool stehenden Bridges.
* **Lock-Reihenfolge:** `LSPManager._lock` → `LSPBridge._init_lock` → `LSPBridge._lock`;
  keine Stelle nimmt sie in umgekehrter Reihenfolge (alle `shutdown`-Aufrufe aus
  dem Pool erfolgen unter `manager._lock`, `bridge`-intern immer
  `_init_lock` vor `_lock`, `pool.py:178-227`, `server.py:870-904`).
* **Schreib-Queue blockiert nicht unbegrenzt:** `queue.Queue(maxsize=64)` +
  `put(..., timeout=10)` → `RuntimeError` statt Endlos-Write (`server.py:1043-1048`),
  seit R5-F10 zusätzlich ausgelagert in einen Writer-Thread.
* **`create_backup` (R7-27) hält:** `O_NOFOLLOW` beim Öffnen, `ELOOP`/`EMLINK`
  werden als Symlink abgelehnt, die `.bak` bekommt `0o600`
  (`tools/ast_edit_tools/_backup.py:47-62`).
* **`_atomic.atomic_write_json`** (R7-14) ist korrekt: `mkstemp` im Zielverzeichnis,
  `fsync`, `os.replace`, Aufräumen im `except BaseException`.
* **`guard_write`-Fallback (R7-24)** greift ohne Host-Modul und lehnt
  `.env`/`/etc/passwd` ab — in den Proben oben mehrfach sichtbar
  („Host write-guard unavailable — generic denylist applied").
* **`sequential`-Pfad von `code_edit`/`ast_edit_tools`:** alle fünf Ops gehen
  durch dieselbe Kette (`reject_symlink_target` → `guard_write` →
  `create_backup` → `write_bytes` → `_invalidate_cache`), z. B.
  `tools/ast_edit_tools/replace_body.py:52-141`.
* **`code_migration`** prüft pro Datei `guard_write` **und** `guard_write_in_root`
  (`tools/migration.py:296`), Fehler landen als Text in `error_messages`
  (`:326`) — nur Atomarität/Symlink fehlen (R8-B7).
* **Mehrfach-Symlink auf dieselbe Datei / Hardlinks:** der Guard prüft den
  realpath, zwei Links auf ein Ziel werden also gleich behandelt; ein Hardlink
  ist von der echten Datei nicht unterscheidbar (inode-gleich) — das ist bei
  diesen Werkzeugen kein eigener Fehlerfall, sondern dieselbe Datei.
* **`chmod`/Owner-Erhalt:** `open(path, "w")` und `write_bytes` behalten Inode,
  Modus und Owner (kein Neuanlegen) — nur `create_backup` legt neu an (`0o600`).
  Ein Wechsel auf `os.replace` (R8-B7) muss den Modus deshalb explizit
  übernehmen, sonst entsteht genau hier eine Regression.
* **stderr-Log:** `_stderr_log_path` hasht den Root (R7-22), `open_stderr_log`
  hängt an, Größe wird bei >64 KB zurückgesetzt (`server.py:357-372`, `:756-762`);
  das Handle wird in `shutdown()` geschlossen.
* **`preload`/„zweiter Server auf demselben Socket":** die Bridge spricht
  ausschließlich über `stdin`/`stdout` (`subprocess.PIPE`, `server.py:764-772`),
  es gibt keinen Socket und keine Pipe-Datei, die zwei Prozesse teilen könnten.
* **`_cache_invalidate_file`** iteriert eine Liste, nicht das Dict — kein
  RuntimeError; `_response_cache`-Wachstum ist auf 100 Einträge begrenzt
  (`server.py:566-572`).

---

## Empfohlene Reihenfolge

1. **R8-B12** und **R8-B4/B5** — Code-Vernichtung bzw. Fehler-als-Erfolg; beides
   billig zu beheben und sofort wirksam.
2. **R8-B8/B9** — eine Implementierung für TextEdits, dann fallen beide.
3. **R8-B7/B6** — `reject_symlink_target` + atomarer Write + Vorab-Prüfung aller
   Ziele (eine gemeinsame Funktion für alle sieben Pfade).
4. **R8-B1/B2/B3/R8-B14** — Lebenszyklus: Heartbeat räumt auf, Timeout feedet den
   Circuit-Breaker, `strict=True` in den Nutz-Anfragen, `_reap_process` in ein
   eigenes `finally`.
5. **R8-B10/B11/B13/B15** — Kleinigkeiten mit klarer Meldung.

Jeder Fix braucht einen Test, der ohne echten Language-Server auskommt: der
Fake-Server aus dieser Runde (`fake_lsp.py`, 40 Zeilen, antwortet nur auf
`initialize`) deckt R8-B1, R8-B2, R8-B3 und R8-B14 ab.
