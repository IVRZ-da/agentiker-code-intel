# Track D — Runde-9-Rest gegen den Code geprüft

**Datum:** 2026-12-01 · **Version:** 0.6.59 · **Commit:** `3dc5354`
**Methode:** Frischprozess-Harness (`/home/jo/.hermes/cache/scratch/r10d/harness.py`,
`sys.path` auf `/home/jo/.hermes/plugins`, Katalog via
`build_catalog(_register_ast_tools, register_lsp_tools)` + `build_tool_specs`) — kein
Gateway-Cache. Repros: `repro_writes.py`, `repro/*`. Repo unverändert (`git status`:
nur untracked Referenz-Dateien).

**Ergebnis in Zahlen:** 7 der 9 notierten Punkte sind ganz oder teilweise offen,
2 sind erledigt. Dazu 3 Aussagen aus CHANGELOG/Welle-Abschluss, die am Code nicht halten.

## Befunde (noch offen)

### D1 Latin-1 wird in drei Schreibpfaden weiter still transkodiert — 🔴 P1

- **Ursprung:** R9B-03-Rest (R9-08c), P2; Welle 1 meldete „Fix“, die Gegenprobe fehlt.
- **Datei:Zeile:** `tools/pattern.py:117` (`_apply_refactor_changes` →
  `target.write_text("\n".join(lines_out), encoding="utf-8")`),
  `tools/batch.py:506` + `:755`, `tools/migration.py:248` + `:301`.
- **Repro:** latin-1-Datei `# grüße` + `return 1` (bzw. `value = 1`), dann
  `code_edit op=refactor` (Verzeichnis, ohne `file_glob`), `op=batch_refactor` mit
  abgeschaltetem ast-grep (Fallback) bzw. `op=migration` mit
  `{"pattern":"return 1","rewrite":"return 7","file_glob":"**/*.py","language":"python"}`,
  jeweils `dry_run=false`.
- **Was der Code heute tut:** Alle drei antworten `status: ok` und schreiben
  `b'# gr\xef\xbf\xbd\xef\xbf\xbde'` — zwei U+FFFD statt `ü`/`ß`. Betroffen sind
  `code_refactor` (der Haupt-Refactor-Op!), der Text-Fallback von
  `code_batch_refactor` und `code_migration`.
  `code_edit op=replace_body` und `code_format` erhalten latin-1 dagegen korrekt
  (gemessen: `b'# gr\xfc\xdfe'`, 0 × U+FFFD) — nur die drei genannten Pfade nutzen
  `errors="replace"` + `write_text(...,"utf-8")` statt `read_source`/`write_source`.
- **Fix:** `read_source`/`write_source` (aus `_offsets.py`) auch in
  `pattern.py`, `batch.py`-Fallback und `migration.py` verwenden; `errors="replace"`
  in Schreibpfaden verbieten (analog `_write_guard`). Regressionstest:
  latin-1-Datei → `op=refactor` → Bytes identisch bis auf den Rewrite.

### D2 CRLF wird weiter normalisiert (code_format, refactor, migration) bzw. gemischt (ast_edit) — 🟡 P2

- **Ursprung:** R9B-02, P2.
- **Datei:Zeile:** `lsp/tools_handler.py:753`+`:785` (`formatted = result.stdout` →
  `write_source`), `tools/pattern.py:117`, `tools/batch.py:755`,
  `tools/migration.py:301`; für den Mischfall `tools/ast_edit.py` (schreibt über
  `write_source`, der eingefügte Text kommt aber mit `\n` vom Aufrufer).
- **Repro/Ergebnis:**
  - `code_edit op=format` auf `b"def alpha( a,b ):\r\n    return a+b\r\n"` →
    `b"def alpha(a, b):\n    return a + b\n"` (2 → 0 CRLF, `method: cli_fallback`).
  - `op=refactor` / `op=migration` / `op=batch_refactor` (Fallback) auf CRLF-Datei →
    0 CRLF, `status: ok`.
  - `op=insert_before` auf CRLF-Datei → 5 × CRLF und 2 × LF: die Datei ist danach
    **gemischt** (`b'...\r\n\r\ndef helper():\n    return 0\ndef beta():\r\n...'`).
  - Nur `_apply_workspace_edit` erhält CRLF (Test `test_crlf_survives_an_edit`, grün).
- **Was der Code heute tut:** `read_source`/`write_source` sind newline-treu, aber
  (a) Formatter- und ast-grep-Ausgaben sind LF und werden unverändert geschrieben,
  (b) eingefügter Nutzertext wird nicht an das dominante Zeilenende angepasst.
- **Fix:** dominantes EOL der Datei ermitteln (`read_source` gibt es mit, z. B.
  `\r\n`-Anteil > 0), `formatted`/`new_text` vor dem Write darauf normalisieren
  (oder bewusst dokumentieren, dass Formatierung EOL vereinheitlicht). Test:
  `code_format`/`insert_before`/`refactor` auf CRLF → CRLF-Anteil unverändert.

### D3 `code_duplicates`: `max_files`-Kappung unsichtbar, Zeitbudget gilt pro Phase (2×) — 🟡 P2

- **Ursprung:** R9C-10, P2 (zwei Verträge + Zeitbudget).
- **Datei:Zeile:** `tools/duplicates_extractor.py:194-195`
  (`source_files = source_files[:max_files]` — kein Zähler), `:426-428` +
  `:446-448` (Sammelphase und Vergleich bekommen **je** `timeout`).
- **Repro/Ergebnis:**
  - `code_review op=duplicates path=<repo> timeout=1` → wall **2,0 s**;
    `timeout=2` → wall **3,2 s** (je `timed_out: true`). Das Budget ist nicht
    gesamt, sondern pro Phase.
  - `max_files=2` auf `tools/` (50 Dateien) → `total_functions: 1`,
    `status: ok`, **kein** `truncated`/`skipped`/Hinweis. Ein abgeschnittener Scan
    sieht aus wie ein kleines Projekt.
  - Der „Zwei-Verträge“-Teil ist dagegen **behoben**: Frühabbruch- und
    Normalpfad haben jetzt identische Schlüssel
    (`project, total_functions, total_duplicate_groups, duplicates, timed_out, status`,
    Normalpfad zusätzlich `warning`) — der `timed_out`-Fix aus 0.6.59 hält.
- **Fix:** Deadline einmal am Anfang bilden und an beide Phasen weiterreichen
  (`remaining = deadline - monotonic()`); gescannte vs. verworfene Dateien in
  `files_scanned`/`files_skipped` melden und `truncated` setzen. Test: `max_files=1`
  auf 3 Dateien → `truncated.dropped == 2`; `timeout=1` → wall < 1,5 s.

### D4 `code_graph op=call_hierarchy` ignoriert `format=json` — 🟢 P3

- **Ursprung:** R9C-15, P3.
- **Datei:Zeile:** `lsp/call_hierarchy.py:296-323` — `return "\n".join(result_lines)`,
  kein `json_mode()`/`fmt_*`-Zweig; das Schema (`:330-348`) hat kein `format`-Feld.
- **Repro:** `code_graph {'op':'call_hierarchy','path':…'_limits.py','line':210,'format':'json'}`
  → `Incoming Calls (_limits.py:210):\n  (none)\n\nOutgoing Calls …` — `json.loads`
  scheitert (`Expecting value: line 1 column 1`).
- **Was der Code heute tut:** Prosa in beiden Modi; als einziges Op der Gruppe ohne
  Envelope. Der Dispatcher reicht `format` durch, die Op liest es nicht (und meldet
  es auch nicht als `ignored_fields`, weil `format` im Schema fehlt).
- **Fix:** `direction`-Ergebnis als `{status, path, line, direction, incoming:[…],
  outgoing:[…], warnings:[]}` bauen und `fmt_report`/`fmt_json` nutzen; Test auf
  `json.loads` in beiden Modi.

### D5 `code_search op=overview`: `count` widerspricht `files` nach dem Cap — 🟢 P3

- **Ursprung:** R9A-11, P3.
- **Datei:Zeile:** `tools/overview.py:303-309` (`count` = Anzahl `status=="ok"` **vor**
  dem Cap) vs. `_limits.py:130-137` + `:243-247` (Cap kürzt nur `files`).
- **Repro:** `code_search op=overview path=<repo>/tools format=json` →
  `count: 50`, `files: 11`, `truncated: {dropped: 39, of: 50}`. Der Agent liest
  „50 Dateien“ und bekommt 11.
- **Fix:** `count` nach dem Cap auf `len(files)` setzen oder in
  `count_before_truncation` umbenennen und `count` = gelieferte Dateien. Test:
  `count == len(files)` bei jeder gekappten Antwort.

### D6 Vier `xfail`-Tests archivieren weiter falsche Erwartungen — 🟢 P3

- **Ursprung:** R8-31, P3.
- **Datei:Zeile:** `tests/test_type_hierarchy.py:723, 780, 830, 871`.
- **Beleg:** `pytest -k indexerror -rxX` → `4 xfailed` in 0,93 s; die Marker-Begründung
  lautet weiter „don't raise IndexError (Python slicing is safe)“. Bei zwei der vier
  (`:830`, `:871`) passt die Begründung nicht einmal mehr zum Rumpf — der prüft
  `result[0]["name"] == "?"`, nicht `IndexError`.
- **Fix:** Die vier Fälle auf das tatsächliche Verhalten umschreiben (kein
  `pytest.raises(IndexError)`, sondern Fallback-Wert `"?"` bzw. leere Liste) und
  `xfail` entfernen; oder löschen, wenn der Codepfad nicht mehr existiert.

### D7 Concurrency-Test ist weiter eine Tautologie — 🟢 P3

- **Ursprung:** R8-32 (b), P3.
- **Datei:Zeile:** `tests/test_bughunt_r7.py:267` (`errors = []`), `:296`
  (`assert not errors, errors`); keine der drei Thread-Funktionen (`:270-284`) hat
  `try/except` oder `errors.append`.
- **Beleg:** Demo in `/home/jo/.hermes/cache/scratch/r10d` — ein Thread, der
  `RuntimeError` wirft, lässt `errors == []` und `assert not errors` grün
  (Exception landet nur im stderr von `threading`). Der Test kann also nicht rot
  werden, egal wie der Cache kaputtgeht.
- **Fix:** Im Thread `try/except BaseException as exc: errors.append(exc)`; am Ende
  zusätzlich prüfen, dass alle drei Threads beendet sind (`not t.is_alive()`), sonst
  `pytest.fail("thread did not finish")`.

### D8 Testzahlen widersprechen sich weiter (README gegen sich selbst) — 🟢 P3

- **Ursprung:** R8-38, P3.
- **Datei:Zeile:** `README.md:6` (»70 Tools, **4113** Tests«) vs. `README.md:96`
  (**4133** tests) vs. `skills/SKILL.md:3` (»4100+ Tests«).
- **Messung (2026-12-01, Commit `3dc5354`):**
  `pytest --collect-only -q` → **4133 collected / 105 deselected = 4028**;
  Lauf: **3983 passed, 41 skipped, 4 xfailed** (= 4028). 4113 ist keine dieser
  Zahlen und auch nicht 4133 − 20.
- **Fix:** eine Quelle (z. B. `scripts/test-count`) und beide README-Stellen daraus
  füllen; SKILL als „4100+“ belassen oder auf dieselbe Zahl setzen.

### D9 Pattern-Scan scannt `tests/` weiter — 64 von 71 Treffern sind Fixtures — 🟢 P3 (Config/Prozess)

- **Ursprung:** Runde-9-Abschluss, letzter Punkt.
- **Datei:Zeile:** `scout/shared/scan_paths.py:26-61` (`EXCLUDE_DIRS` enthält bewusst
  nur generierten/fremden Code, kein `tests`), `:80-84` (einziger Hebel ist
  `SCOUT_SCAN_EXCLUDES`); im Repo/Environment nirgends gesetzt.
- **Messung:** `batch_grep_scans(alle 67 Patterns, '<repo>')` →
  **71 auto_findings, davon 64 unter `tests/`** (Top: S020 41×, S024 14×) — exakt die
  Zahl aus dem Abschluss.
- **Einordnung:** kein code_intel-Defekt; `tests` pauschal auszuschließen wäre auch
  falsch (Test-Bugs sind Funde). Für dieses Repo gehört
  `SCOUT_SCAN_EXCLUDES=fixtures` (oder ein Session-Feld „exclude“) in die
  Scout-Konfiguration, damit die Statistik echte Treffer zeigt.
- **Fix:** projektspezifischen Exclude in der Scout-Config setzen und im
  Bu-hunt-Report `files_scanned`/`excluded` ausweisen.

### D10 Nebenbefund (nicht aus der Runde-9-Liste): `file_glob` macht `code_refactor` zum stillen No-Op — 🟡 P2

- **Datei:Zeile:** `tools/refactor_extractor.py:101-117` —
  `target.rglob(f"{file_glob}{glob_pat.lstrip('*')}")`; aus `**/*.py` + `.py` wird
  `**/*.py.py`.
- **Repro:** `code_edit op=refactor path=<dir> file_glob='**/*.py'` →
  `files_scanned: 0, match_count: 0, status: ok`. Mit `'*.py'` ebenfalls 0; nur
  `'**/*'` funktioniert (1 Datei, 1 Treffer). Der Parameter ist im Schema beworben
  (`*_test.py` als Beispiel) und liefert „nichts gefunden“.
- **Fix:** `rglob(file_glob)` direkt (ohne `glob_pat`-Anhang) oder
  `file_patterns()` aus `scout`-Analogie nachbauen; Test: `file_glob='**/*.py'`
  findet dieselbe Datei wie ohne Glob.

## Erledigt

- **R9-04 — `unused_finder` auf nicht existierendem Pfad** — Beleg: `code_review
  {'op':'unused_finder','path':'/tmp/gibtsnicht'}` → `{"status":"error","error":
  "code_unused_finder: path not found: … a non-existent path is not a clean project"}`.
  Code: `tools/unused.py:646-657` (Existenz-Check vor dem Scan), Test
  `tests/test_error_contracts.py` 6 passed (2026-12-01).
- **R9A-13 — `cap_output` serialisiert kleine Dicts nicht mehr neu** — Beleg:
  `cap_output(json.dumps({"status":"ok","symbols":[{"name":"x"}]}, indent=2), max_items=50)`
  ist **byte-identisch** zur Eingabe (`out == s → True`); bei `max_items=5` und 200
  Elementen wird weiter gekürzt (`symbols: 5`, `truncated.dropped: 195`). Code:
  `_limits.py:248-252` (Rückgabe des Originals, wenn nichts zu kürzen ist).

## Widerlegt

- **„Welle 1 hat die stillen Schreiber (Symlink/Emoji/Latin-1/CRLF) umgestellt —
  `_apply_workspace_edit`, `_apply_edits_by_file`, `code_format`, CLI-Fallback“**
  (`bughunt-runde9-welle1-abschluss.md:16`, CHANGELOG 0.6.56). Falsch für die
  wichtigsten Schreibpfade: `code_refactor`, `code_batch_refactor`-Fallback und
  `code_migration` transkodieren latin-1 weiterhin zu U+FFFD (`tools/pattern.py:117`,
  `tools/batch.py:755`, `tools/migration.py:301`), und `code_format` schreibt die
  LF-Ausgabe von ruff unverändert zurück (`lsp/tools_handler.py:753-785`, gemessen
  2 → 0 CRLF). Die Tests der Welle decken nur `_apply_workspace_edit` und
  `read_source`/`write_source` ab (`tests/test_edit_offsets.py:78,138,145`), keinen
  der drei defekten Pfade.
- **„R9B-03-Rest — Fix in Welle 1 gemeldet“** (Runde-9-Abschluss:44). Der Fix gilt
  für 2 von 5 Schreibpfaden (siehe D1); die Behauptung „stille Schreiber“ ist damit
  nur teilweise wahr.
- **„README-Kopf und `skills/SKILL.md` … jetzt die echten Zahlen (R8-38)“**
  (CHANGELOG 0.6.59, Abschnitt „Aufgeräumt“). `README.md:6` nennt weiter **4113**
  Tests, `README.md:96` **4133**; real sind 4133 collected / 4028 gelaufen
  (`pytest --collect-only`, voller Lauf 3983 passed + 41 skipped + 4 xfailed,
  2026-12-01). Die Welle hat die Zeile angefasst, aber nicht korrigiert.
- **„`code_duplicates`: … auch der Frühabbruch-Pfad trägt `timed_out`“**
  (CHANGELOG 0.6.59) — **stimmt** (nicht widerlegt), aber der Abschluss führt R9C-10
  als „Zeitbudget offen“ weiter; offen bleibt nur die 2×-Deadline und die unsichtbare
  `max_files`-Kappung (D3), nicht der Envelope.
