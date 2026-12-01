# Track A — Regression des Runde-9-Fixcodes

**Geprüft:** `79bb9b7..3dc5354` (0.6.56–0.6.59), 70 Dateien, +5142 Zeilen.
**Methode:** Diff-Lesung plus Frischprozess-Proben gegen den Repo-Stand
(`sys.path` auf `/home/jo/.hermes/plugins`, Katalog über
`build_catalog(_register_ast_tools, register_lsp_tools)`); Skripte unter
`/home/jo/.hermes/cache/scratch/r10probe/` (`a_probe*.py`, `a_fmt.py`).
**Testsuite:** mit `env -u PYTHONPATH … pytest tests -q --cov` → 3983 passed,
TOTAL 90 %, 129,8 s.

Ergebnis: **1× P1, 6× P2, 5× P3**. Kein Absturz, aber drei Wege mit
Datenverlust bzw. falscher Vollständigkeits-Anzeige.

## Befunde

### A1 Batch-Refactor-Fallback überschreibt Kodierung und Zeilenenden — 🔴 P1

- **Datei:** `tools/batch.py:231` (`read_text(..., errors="replace")`), `:506`
  (dito in `_fallback_apply`), `:755` (`filepath.write_text(new_text, …)`).
- **Ursache:** Der Text-Fallback von `code_batch_refactor` liest die Datei mit
  `errors="replace"` (Nicht-UTF-8-Bytes werden zu U+FFFD) und universellen
  Newlines (CRLF → LF), schreibt anschließend **die ganze Datei** mit
  `Path.write_text(..., encoding="utf-8")` zurück. `_offsets.write_source`
  (temp + fsync + `os.replace`, gleiche Kodierung) ist im selben Release für
  alle anderen Schreibpfade eingeführt worden, hier aber nicht verwendet. Der
  Pfad läuft immer, wenn ast-grep fehlt (`used_fallback`).
- **Repro:**
  ```python
  # ast-grep abschalten, Datei mit latin-1-Byte + CRLF
  batch._find_ast_grep = lambda: None
  f.write_bytes(b"// caf\xe9 latin1 comment\r\nconsole.log(x);\r\n")
  H["code_edit"]({"op":"batch_refactor","path":str(tmp),"pattern":r"console\.log\(x\)",
                  "rewrite":"console.info(x)","file_glob":"**/*.ts","dry_run":False})
  ```
  Vorher `b'// caf\xe9 …\r\nconsole.log(x);\r\n'`,
  nachher `b'// caf\xef\xbf\xbd …\nconsole.info(x);\n'`,
  Antwort `{"status": "ok", "files_changed": 1, "changes_applied": 1}`.
- **Auswirkung:** Datenverlust in **nicht** gematchten Zeilen (U+FFFD statt
  Originalbyte), Verlust aller CRLF, kein atomarer Write (Abbruch hinterlässt
  eine halb geschriebene Datei). Genau die Klasse, die Welle 1 (R9-08) und
  Welle 2 (R9B-05) für die Edit-Pfade zugesagt haben — der Batch-Fallback war
  nicht dabei.
- **Fix:** Datei über `_offsets.read_source` lesen, Änderung als Textersetzung
  anwenden, mit `write_source(fp, new_text, encoding)` schreiben (inkl.
  `backup=True` statt eigenem `.bak`-Copy); Worker-Ergebnis dann nicht mehr als
  `new_text`, sondern als Ersetzungsliste zurückgeben.

### A2 `status` bleibt „ok“, obwohl die Antwort gekürzt ist — 🟡 P2

- **Datei:** `namespaces.py:534` (`_ensure_status(cap_output(…))`),
  `namespaces.py:359` (`if … or "status" in data: return out`),
  `_limits.py:163` (`_annotate` setzt `truncated`).
- **Ursache:** `_ensure_status` steigt aus, sobald die Antwort **irgendein**
  `status` trägt. `fmt_ok` setzt `status: "ok"` **vor** dem Cap; der
  `truncated`-Block kommt danach dazu. Die Regel „`truncated` → `partial`“
  greift deshalb nur bei Handlern, die ihr JSON selbst bauen.
- **Repro (gleiche Gruppe, gleicher Cap):**
  ```
  code_search op=search   path=. query="(identifier) @id"   → status "ok",     truncated {dropped: 110677, of: 110710}
  code_search op=symbols  path=<1,3-MB-Datei>               → status "partial", truncated {dropped: 150, of: 200}
  code_search op=explain  path=… line=1                     → status "ok",     truncated {dropped: 2, of: 3}
  ```
- **Auswirkung:** Ein Agent, der auf `status` verzweigt (der dokumentierte
  Vertrag seit Welle 2), hält eine auf 50 von 110 710 Treffern gekürzte Suche
  für vollständig. Dasselbe Muster bei `syntax_errors: true` (Symbolbaum laut
  eigener Antwort „partial or invented“) → `status: "ok"`.
- **Fix:** In `_ensure_status` zuerst `truncated`/`syntax_errors` auswerten und
  ein vorhandenes `status: "ok"` auf `partial` heben (nur ok→partial, nie
  error überschreiben).

### A3 `max_items` kürzt jede Liste auf N — nicht „N Ergebnisse“ — 🟡 P2

- **Datei:** `_limits.py:243` (`_shrink(data, 1.0, max_items)` in Stufe 1),
  `_limits.py:144` (`_keep_fn`), Registry `tools/op_meta.py` (`capsule: 1`,
  `explain: 1`, `workspace_summary: 1`).
- **Ursache:** Die von Welle 1 durchgesetzte Op-Zusage `max_items` wird auf
  **jede Liste im Payload** angewandt, auch wenn die Antwort klein ist. Bei
  Ops, deren „1“ die Anzahl der *Ergebnisobjekte* meint, werden damit alle
  Unterlisten auf ein Element geschnitten.
- **Repro:**
  ```
  code_search op=capsule  path=many.py line=1   → reference_count 3, top_references Länge 1, status "partial"
  code_search op=explain  path=many.py line=1   → top_references Länge 1, status "ok"
  code_meta   op=workspace_summary path=<4 Apps> → "apps": [app0]  (4 vorhanden), truncated {dropped: 3, of: 4}
  ```
- **Auswirkung:** Falsches Ergebnis: `capsule` liefert genau **eine** der
  Top-Referenzen, `workspace_summary` genau ein App-Verzeichnis — der Agent
  hält das für die vollständige Liste (bei `explain` sogar mit `status: ok`).
- **Fix:** `max_items` nur auf die *Ergebnisliste* anwenden (Pfad aus
  `caps_for`/`paths`), oder für diese drei Ops auf `None` setzen und den
  Byte-Deckel allein arbeiten lassen.

### A4 `position_to_offset` verwirft die letzte (leere) Zeile — Formatieren scheitert — 🟡 P2

- **Datei:** `_offsets.py:95` (`if line >= len(lines): return None`), benutzt in
  `lsp/tools_handler.py:887-893` (`code_format`) und
  `lsp/extra/actions.py:76-89` (Workspace-Edits).
- **Ursache:** `split_lines("a\n")` liefert **eine** Zeile; LSP kennt für
  dieselbe Datei zwei (Zeile 1 = leer). Eine Whole-Document-Formatier-Edit mit
  `end = {line: N, character: 0}` (N = Zeilenzahl) wird deshalb als „out of
  file“ abgelehnt. Der ältere Pfad `lsp/bridge/server.py:267-311`
  (`_line_starts` = `[0] + eine Marke je "\n"`) akzeptiert dieselbe Position.
- **Repro:**
  ```python
  p.write_text("x=[1,2,3]\ndef  f(a,b):\n    return a+b\n")     # endet mit \n
  br.format_document = lambda path: [{"range": {"start": {"line":0,"character":0},
                                                "end": {"line":3,"character":0}},
                                      "newText": "x = [1, 2, 3]\n\n\ndef f(a, b):\n    return a + b\n"}]
  code_edit op=format path=p dry_run=True
  → {"status":"error","error":"edit range out of file: line 0..3 (file has 3 lines)"}
  _apply_edits_by_file({p: [edit]}) → status ok, Datei korrekt geschrieben
  ```
  (pylsp in dieser Umgebung liefert `null` für `textDocument/formatting`, daher
  der injizierte Edit — genau die Form, die ruff/prettier/gofmt liefern.)
- **Auswirkung:** `code_format` und Workspace-Edits schlagen für jede Datei mit
  abschließendem Newline fehl, sobald der Formatter einen Gesamt-Edit liefert;
  die Fehlermeldung behauptet zusätzlich eine falsche Zeilenzahl. Die beiden
  Implementierungen desselben Fixes divergieren.
- **Fix:** In `position_to_offset` `line == len(lines)` als Position
  `len(text)` akzeptieren (nur `character == 0`), und beide Pfade auf
  `_offsets.*` umstellen.

### A5 Formatter-Fehler wird als Erfolg gemeldet — 🟡 P2

- **Datei:** `lsp/tools_handler.py:743-751` (`fmt_ok({… "error": …})`),
  `:785-786`, `:934-937`; `scripts/health_check.py` nicht betroffen.
- **Ursache:** Bei `returncode != 0` (Syntaxfehler im Ziel) und bei
  `FileNotFoundError` gibt `_try_cli_formatter` `fmt_ok(...)` mit einem
  `error`-Feld zurück; `fmt_ok` setzt `status: "ok"` und gewinnt gegen
  `_ensure_status`. Zusätzlich setzt `code_format` `result["applied"] = True`
  unbedingt, auch wenn `write_source` `None` (nichts geändert) zurückgab.
- **Repro:**
  ```
  p.write_text("def f(:\n    pass\n")
  code_edit op=format path=p dry_run=False
  → {"status":"ok","method":"cli_fallback","formatter":"ruff",
     "error":"error: Failed to parse … Expected a parameter …","applied":null}
  (ruff rc=2, Datei unverändert)
  ```
- **Auswirkung:** Genau der „leere Erfolg“, den Welle 4 für `refactor`,
  `migration` und `export` abgeschafft hat — hier bleibt er stehen. Ein Agent
  liest `status: ok` und glaubt, die Datei sei formatiert.
- **Fix:** `fmt_err(...)` in beiden Zweigen; `applied` nur setzen, wenn
  `write_source` einen Backup-Pfad oder eine Änderung signalisiert.

### A6 Grep-Guard: neuer Bypass und neue Fehlblocks — 🟡 P2

- **Datei:** `hooks.py:374-401` (`_strip_quoted`), `:418` (`_SRC_EXT.search`),
  `:430` (`if recursive_cmd: return "block"`).
- **Ursache:** `_strip_quoted` entfernt den Inhalt von Anführungszeichen, bevor
  `_SRC_EXT` geprüft wird. `find . -name '*.py' | xargs grep foo` hat die
  Endung **im Quote** → kein Source-Signal, und das grep-Segment hat kein `-r`
  → `allow`. Umgekehrt blockiert `:430` jetzt **jeden** rekursiven Lauf ohne
  Allow-List-Treffer, nicht nur `.`/`src/` (Kommentar sagt „`src/` genauso wie
  `.`“).
- **Repro:** `classify_terminal_command` liefert
  `allow  find . -name '*.py' | xargs grep -n foo`   ← liest Quellcode
  `block  grep -rn TODO ~/notes`                     ← liest Notizen, kein Code
  `block  rg 'def ' .` / `allow  python3 -c "…"|grep foo`
- **Auswirkung:** Der Guard lässt den üblichen Umweg über `find|xargs` durch
  (vor Runde 9 blockte das ungestrippte Kommando wegen `*.py`) und blockiert
  gleichzeitig legitime rekursive Suchen außerhalb von Code-Bäumen.
- **Fix:** Extension-Prüfung zusätzlich auf das **rohe** Kommando anwenden
  (Quote-Strip nur für die grep-Erkennung), und `recursive_cmd` wieder an ein
  Source-/Repo-Signal binden (`.`/`src/` oder `_SRC_EXT` im Segment).

### A7 Fallback kompiliert Punkt-Muster als Regex → stille 0 Treffer — 🟢 P3

- **Datei:** `tools/batch.py:320` (`_REGEX_HINT_RE` enthält `.`),
  `:323-330` (`_is_code_fragment`), `:186-200` (`_compile_fallback_pattern`).
- **Ursache:** `console.log(x)` enthält `.` → gilt als Regex und matcht
  `console<any>logx`, also nichts; `foo(bar)` (ohne `.`) wird dagegen literal
  escaped. Dry-Run und Apply sind jetzt konsistent — beide liefern 0.
- **Repro:** `_is_code_fragment("console.log(x)") → False`,
  `_compile_fallback_pattern(...) → re.compile('console.log(x)')`;
  `code_edit op=batch_refactor pattern="console.log(x)"` → `total_matches: 0`,
  `status: ok` (Datei mit passender Zeile vorhanden).
- **Auswirkung:** Falsches Negativ bei den häufigsten ast-grep-Mustern
  (Methodenaufrufe), ohne Hinweis; ein Rewrite wird stillschweigend nicht
  angewandt.
- **Fix:** Im Fallback-Ergebnis `"mode": "regex-fallback"` + Hinweis setzen
  (oder `$`-freie Muster mit Klammern immer escapen und nur bei echten
  Regex-Signalen `\ ^ $ [ ] * + ?` als Regex behandeln).

### A8 Zu große Datei wird als „leer“ gemeldet — 🟢 P3

- **Datei:** `tools/symbols_extractor.py:301-306` (Rückgabe `([], 0)` bei
  `is_too_large`), `:194-198` (`_syntax_note` → `"File is empty (0 bytes)."`).
- **Repro:** 5,4-MB-`.py` → `code_search op=symbols` liefert
  `{"total_lines": 0, "symbols": [], "message": "File is empty (0 bytes).", "status": "ok"}`;
  `code_search op=capsule` liefert `symbol: null, reference_count: 0` ohne
  Hinweis.
- **Auswirkung:** Falsche Diagnose (Datei ist nicht leer, sie wurde
  übersprungen). Der Agent hört auf zu suchen, statt `MAX_FILE_BYTES` zu
  erhöhen.
- **Fix:** Beim Skip einen eigenen Zustand (`too_large: true` + `message:
  "file exceeds MAX_FILE_BYTES (5 MB) — skipped"`) durchreichen.

### A9 `overview` umgeht `MAX_FILE_BYTES` weiterhin — 🟢 P3

- **Datei:** `tools/overview.py:329` (`source = target.read_bytes()` ohne
  `is_too_large`), im selben Release in `symbols.py`/`complexity.py`
  nachgerüstet (R8-13).
- **Repro:** 5,4-MB-Datei → `code_search op=overview` parst sie vollständig
  (`total_lines: 900001`, 4 s), während `op=symbols` sie überspringt.
- **Auswirkung:** Dritter Leser derselben Klasse bleibt ungedeckelt; bei
  300 MB ist es ein Speicher-/Zeitproblem statt einer Meldung.
- **Fix:** Denselben Guard (plus `too_large`-Meldung) in `code_overview_tool`
  vor `read_bytes`.

### A10 UTF-16/32: BOM bleibt als Zeichen im Text und wandert beim Edit — 🟢 P3

- **Datei:** `_offsets.py:101-115` (`detect_encoding` → `utf-16-le`/`utf-32-le`),
  Kommentar `:128-131` behauptet „Diese Codecs liefern kein BOM im Text“.
- **Ursache:** `"utf-16-le".decode` entfernt den BOM **nicht**; das erste
  Zeichen ist U+FEFF. `position_to_offset(text, 0, 0)` ist damit 0, also
  **vor** dem BOM.
- **Repro:**
  ```python
  p.write_bytes("def a():\n    return 1\n".encode("utf-16"))   # mit BOM
  text, enc = read_source(p)           # enc "utf-16-le", text[0] == "\ufeff"
  write_source(p, "# hi\n" + text, enc)
  # vorher b'\xff\xfed\x00…', nachher b'#\x00 \x00h\x00i\x00\n\x00…'
  # BOM nicht mehr am Dateianfang, sondern bei Byte 10
  ```
- **Auswirkung:** Jeder Edit in Zeile 0 verschiebt den BOM in die Dateimitte;
  Leser erkennen die Kodierung nicht mehr (Byte-Vergleich: Datei beginnt mit
  dem editierten Zeichen). Spalten in Zeile 0 sind um 1 verschoben.
- **Fix:** Beim Dekodieren BOM abtrennen und beim Schreiben wieder voranstellen
  (`codecs.BOM_UTF16_LE + text.encode("utf-16-le")`), oder `"utf-16"`/`"utf-32"`
  verwenden (strip+add) und die Länge in `position_to_offset` um 1 korrigieren.

### A11 LSP-Fehlschlag-Journal wird zeitlich falsch zugeordnet — 🟢 P3

- **Datei:** `lsp/tools_core.py:22-53` (`_with_lsp_note`), Aufrufe `:121`,
  `:475`, `:527`; `lsp/bridge/server.py:958-975` (`last_failure`, TTL 120 s).
- **Ursache:** `_with_lsp_note` hängt den **neuesten** Journal-Eintrag an jedes
  AST-Fallback-Ergebnis, auch wenn die aktuelle Anfrage sauber mit 0 Treffern
  geantwortet hat (0 Locations ist kein Fehlschlag, `tools_core.py:116-117`).
- **Repro:** `_note_failure("timeout", …)` vor 30 s, dann
  `_with_lsp_note('{"status":"ok","references":[],"reference_count":0}', bridge)`
  → `{"status":"ok", …, "lsp_error":{"kind":"timeout",…}, "hint":"LSP request
  failed … retry before trusting it"}`.
- **Auswirkung:** Ein korrektes „nichts gefunden“ trägt bis zu 2 Minuten lang
  einen falschen Fehler und die Aufforderung zu wiederholen; der Befund, den
  Welle 3 beheben wollte, kehrt in invertierter Form zurück.
- **Fix:** Journal-Eintrag nur verwenden, wenn `last_failure()` **nach** dem
  Start der aktuellen Anfrage entstanden ist (Sequenznummer/`monotonic`
  mitgeben), und JSON-RPC-Fehler nicht als „nichts gefunden“ behandeln.

### A12 Coverage-Gate: fail-closed, aber am Limit — 🟢 P3

- **Datei:** `scripts/pre-commit-hook:758` (`COVERAGE_THRESHOLD = 90`),
  `:789-796` (Timeout/Fehler → `False`), `:1016-1020` (blockierend).
- **Messung:** exakt der Hook-Befehl, `env -u PYTHONPATH`, 180-s-Timeout:
  `3983 passed … TOTAL 10590 1036 90%` in **129,8 s**, `RC=0`.
- **Ursache/Wirkung:** Schwelle und Ist-Wert sind identisch (90 %), das
  Zeitbudget hat 50 s Luft. Eine einzige neue ungetestete Zeile oder ein
  ausgelasteter Rechner (rc 124) blockiert **jeden** Commit; der Hook läuft
  die Suite vorher noch einmal (`run_tests`), ein Commit kostet ~4 min.
- **Fix:** Schwelle auf den gemessenen Ist-Wert minus Marge setzen (z. B. 88)
  oder den Timeout auf 300 s; die Suite nicht zweimal starten (Ergebnis von
  `run_tests` für die Coverage wiederverwenden).

## Widerlegt

- **`direction`-Union + Validierung (R9-03):** Schema-Enum ist
  `['incoming','outgoing','both','LR','TD']`; `call_hierarchy direction=LR`
  liefert `status: error` mit klarem Text, `incoming` funktioniert — kein
  stilles Leer-Ergebnis mehr.
- **`max_results=0` = unbegrenzt (R8-17):** `search`, `symbols`,
  `workspace_symbols` liefern mit `0` alle Treffer (2/1 in der Probe), der
  Deckel greift danach sichtbar (`truncated`).
- **`ignored_fields` (R8-40):** `symbols depth=3` → `["depth"]`,
  `overview character=5` → `["character"]`, `metrics max_depth=2` →
  `["max_depth"]`; `format` wird korrekt nicht als ignoriert gemeldet, weil es
  der Modusschalter ist.
- **`op=batch` durch den Deckel (R9A-02):** Batch-Antwort wird gekürzt
  (`truncated.paths = ["batch","batch.result.symbols"]`) und bleibt parsebar;
  Status dort korrekt `partial`, weil das Batch-Dict selbst kein `status` hat.
- **Symlink-Kette im Schreibguard (R8-07):** `insert_after` auf
  `linkdir/m.py` → `Write denied … directory 'linkdir' is a symlink`, Datei
  unverändert; derselbe Aufruf auf dem realen Pfad schreibt. (Nebenwirkung:
  Projekte unter einem symlinkten Elternverzeichnis sind nur noch über den
  realen Pfad editierbar — sicherheitsseitig gewollt, UX siehe A6.)
- **Atomarer Write `_offsets.write_source` (R9B-05):** temp + `fsync` +
  `os.replace`, Modus wird übernommen, identischer Inhalt → `None` (Tests
  `test_atomic_write.py`); keine Temp-Reste in den Proben.
- **Leere Datei / Syntaxfehler (R8-30):** 0-Byte-Datei → `total_lines: 0` +
  `message`, `symbols: []`; `def f(:` → `syntax_errors: true` + Hinweis in
  `symbols` **und** `overview`. (Der Status bleibt dort `ok` — siehe A2.)
- **Cap schützt die Nutzlast (R9-01):** `dependency_graph format=json` auf dem
  Repo → 7 705 Bytes, `status: partial`, `edges` 58 von 331, `mermaid`-String
  gekürzt und in `truncated.strings` benannt — kein JSON-Verlust.
- **`_ensure_status`/`_add_ignored` zerstören kein JSON:** beide geben bei
  Nicht-JSON/Panel-Text bzw. Nicht-Dict unverändert zurück (Proben auf
  `op=help`, Panel-Modus).
- **`export`-Teilausfall (R9C-09):** `file_errors` + `status: partial` bei
  Teilausfall, `status: error` mit erstem Pfad wenn alle Dateien scheitern
  (Codepfad `tools/export.py:99-118`, `:172-178`).
- **`pre-commit`-Löschung (R8-23):** `.githooks/pre-commit → ../scripts/pre-commit-hook`
  ist der einzige aktive Hook; kein Skript/Test referenziert
  `scripts/pre-commit` mehr (Suche über Repo).

## Verdacht (nicht reprodziert)

- `_write_guard.reject_symlink_target` prüft die Elternkette per
  `is_symlink()` auf **jedem** Pfadsegment bis `/`. Auf Systemen, deren Home
  oder Arbeitsverzeichnis ein Symlink ist (macOS `/tmp`, `~/work → /mnt/…`),
  werden alle Schreib-Ops verweigert. Konsistent und mit klarer Meldung, aber
  ein Verhaltensbruch gegenüber 0.6.55 — hier nicht reproduzierbar, weil
  `/home/jo` kein Symlink ist.
- `_with_lsp_note` überschreibt ein vorhandenes `hint` des Fallbacks
  (`data["hint"] = …`), statt zu ergänzen — Informationsverlust nur dann,
  wenn der Fallback selbst einen Hinweis setzt.
