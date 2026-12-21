# Runde 1-C — Scan-Pipeline & code-intel-Bridge (scout 0.6.13)

Analysiert: `bughunt/bughunt_scanrunner.py`, `shared/grep_batch.py`, `shared/regex_scan.py`,
`shared/scan_paths.py`, `shared/pattern_loader.py`, `bughunt/data/patterns_data.json`,
`bughunt/tools/scan.py`, `bughunt/core/patterns.py`, `analysis/tools/base.py`, `shared/registry.py`,
`shared/tool_alias.py`. Interpreter: `env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python`.
Alle Belege wurden ausgeführt, nicht abgeleitet. Bereits gemeldete Punkte (a) `registry.get_entry` in
`_run_code_intel_scan`, (b) `_add_auto_findings` zählt Duplikate, (c) `str(result)`-Prüfung in
`_retry_for_json_support` werden hier **nicht** wiederholt.

Kurzfassung: der grep-Pfad ist der aktive Pfad für 43 von 67 Patterns — und er findet auf einem
normalen Repo 5 Treffer, wo Python-Regex 54 findet. Ursache sind vier unabhängige Defekte
(Doppel-Escaping, BRE-vs-ERE, `--include`-Globs mit Pfadanteil, Literal-Fallback). Ein sauberer
Report „Keine Treffer (grep)“ ist damit **kein** Beleg für sauberen Code.

## F1 — 13 grep-Patterns sind doppelt escaped und können nie treffen (P1)

**Datei:** `bughunt/data/patterns_data.json` (Felder `S002`, `S004`, `S006`, `S008`, `C001`, `C002`,
`T002`, `R001`, `R002`, `R003`, `A001`, `A004`, `A005`)

**Beleg:** Die JSON-Werte enthalten `\\` (zwei reale Backslashes). Zur Laufzeit:
`corep.get_pattern("C002").scan_query == 'console\\.(log|warn|error)'` (2 Backslashes, gemessen:
`q.count(chr(92)) == 2`). In grep BRE bedeutet `\\` einen **literalen Backslash**, danach `.` ein
beliebiges Zeichen — das Muster verlangt also `console\<irgendwas>(log|warn|error)`.
Realer Batch-Lauf gegen `console.log("debug", user)`:
```
manual: ['ℹ️ C002 (console.log in Production): Keine Treffer (grep)',
         'ℹ️ S009 (Python eval()/exec() ohne Input-Validierung): Keine Treffer (grep)',
         'ℹ️ S012 (yaml.load() statt safe_load()): Keine Treffer (grep)']
auto_findings: []
```
Betroffen sind die *wertvollsten* Patterns der Bibliothek: S002 (Hardcodierte Secrets, P0),
S004 (SQL/Raw-Query Injection, P0), S006 (JWT Fallback Secret, P0), S008 (Error Leakage, P1),
C001 (Silent Catch, P1), A005 (Silent Error in UI, P1). Das ist genau die Gruppe der 13 Einträge,
die laut Kommentar in `bughunt_scanrunner.py:438-440` von „Regex“ auf „grep“ umgestellt wurde — beim
Umschreiben wurde eine Escaping-Ebene zu viel erzeugt.

**Fix-Skizze:** Beim Migrieren `json.loads(json.dumps(q))` einmal zu viel vermeiden; ein
Lade-Validator in `bughunt_patterns.BugPattern.from_dict` (oder `init_patterns`) lehnt
`"\\\\" in scan_query` ab. Zusätzlich Unit-Test, der für jedes Pattern mit `scan_type=grep` eine
kanonische Positivzeile gegen `grep_batch` prüft (Fixture-Tabelle), damit Escaping-Fehler beim
nächsten Umbau auffallen.

## F2 — ERE/PCRE-Syntax in BRE-grep: 29 von 43 Patterns mit unescaped `(`, `|`, `?`, `{n,}` (P1)

**Datei:** `shared/grep_batch.py:156-163`
```python
# Bewusst kein "-E": die Patterns sind BRE ...
cmd = ["grep", "-rnI", *flags, *build_exclude_flags()]
for pattern in chunk:
    cmd.extend(["-e", pattern["scan_query"]])
```
**Beleg:** In BRE sind `(`, `|`, `?`, `{n,}` **literal**. Gemessen gegen eine Datei mit
`console.log("x")`:
```
'console\.(log|warn|error)'            -> exit 1 (kein Treffer)
'console\.\(log\|warn\|error\)'       -> exit 0 (Treffer)
'foo()|bar()'                          -> exit 1
'foo\(\)\|bar\(\)'                     -> exit 0
```
Quantifiziert auf dem scout-Repo selbst (43 grep-Patterns, dieselben Queries einmal durch
`grep_batch`, einmal durch `regex_batch`):
```
grep-Treffer gesamt: 5      Python-Treffer gesamt: 54
Nur Python findet: C007, C008, C009 (P1, "except: pass", 23 Treffer in Python, 0 in grep)
```
Betroffen u. a. S009 (`^(eval|exec)\(`, P0), C010 (`requests\.(get|post|...)`, P1),
C009 (`except(\s+\w+)?\s*:\s*pass\s*$`, P1), G002 (SQL-Bau per Konkatenation, P0).
Vollständig gezählt: 29 von 43 grep-Patterns enthalten `(`, `|`, `?` oder `{n,}` ohne
Backslash (22 davon mit `|`), die BRE literal nimmt.

**Fix-Skizze:** Entweder `-E` und alle Patterns auf ERE normalisieren (dann `eval\(` escapen),
oder — sauberer — `scan_type: regex` für alles, was Gruppen/Alternation/Quantoren braucht, und
`grep` nur für literale Teilstrings. Der Kommentar „BRE, weil `eval(` dort ein Literal ist“
begründet die Wahl, aber nicht die 22 Patterns, die genau diese BRE-Semantik nicht erfüllen.
Migrationsskript: Pattern kompilieren, gegen Positiv-/Negativ-Fixture prüfen, bei Abweichung
`scan_type` auf `regex` setzen.

## F3 — `--include` mit Pfadanteil: 7 Patterns scannen null Dateien (P1)

**Datei:** `shared/grep_batch.py:27-43` (`build_include_flags`), genutzt in `:151`

**Beleg:** `**/admin/**/*.tsx` wird zu `("--include", "admin/*.tsx")`. grep matcht `--include`
gegen den **Basename**; ein Glob mit `/` trifft nie:
```
'**/admin/**/*.tsx'   flags=('--include', 'admin/*.tsx')   -> 0 Treffer (Fixture: admin/page.tsx)
'**/api/**/route.ts'  flags=('--include', 'api/route.ts')  -> 0 Treffer
'**/*.{ts,tsx}'       flags=('--include','*.ts','*.tsx')   -> 3 Treffer
```
Betroffen: S007 (**P0, „Auth Bypass (Route ohne auth)“**, `**/api/**/route.ts`), S008
(`**/api/**/*.ts`), A001, A002, A003, A004, A005 (`**/admin/**...`). Ein P0-Auth-Bypass-Scan, der
strukturell nie eine Datei öffnet, ist die gefährlichste Form von „grün“.

**Fix-Skizze:** `build_include_flags` darf nur den letzten Pfadsegment-Teil als `--include` nehmen
und den Verzeichnisanteil als Scan-Wurzel bzw. `--include`-freie Pfadangabe; oder Pfad-Globs
generell über `iter_source_files` + `fnmatch` auf dem Relativpfad laufen lassen (dann muss
`_glob_matcher` in `regex_scan.py:134-141` ebenfalls auf Relativpfad statt `path.name` prüfen —
aktuell `fnmatch(name, "admin/*.tsx")` → `False`, gleicher Defekt).

## F4 — `_assign` prüft die ganze grep-Zeile: Falschtreffer über den Dateinamen (P2)

**Datei:** `shared/grep_batch.py:197`
```python
if matcher.search(parsed["match"]) or matcher.search(line):
```
**Beleg:** `line` ist die komplette Ausgabe inkl. Pfad. Datei `auth_token.py` mit Inhalt `import os`,
zwei Patterns im selben Chunk:
```
IMPORT: [{'file': '.../auth_token.py', 'line': 1, 'match': 'import os'}]
AUTH  : [{'file': '.../auth_token.py', 'line': 1, 'match': 'import os'}]   <-- Falschtreffer
```
Das Pattern `auth_token` hat im Inhalt nicht gematcht, nur im Pfad. Konsequenz: jedes Pattern, dessen
Query auch als Verzeichnis-/Dateiname plausibel ist (`auth`, `admin`, `secret`, `token`, `test`),
produziert Geister-Findings auf jeder Zeile, die ein *anderes* Pattern im selben Chunk gefunden hat.
Der Zweig `matcher.search(line)` sollte laut Docstring nur Pfade mit Doppelpunkt retten.

**Fix-Skizze:** `matcher.search(line)` entfernen; falls Pfad-Sonderfälle gemeint waren, nur den
Dateiteil präzise vergleichen (`matcher.search(parsed["file"])` bleibt ebenfalls falsch — ganz
streichen). Regressionstest: Pattern, das nur im Dateinamen vorkommt, muss `[]` liefern.

## F5 — Nicht existierender Pfad wird als „ungültiges Pattern“ fehlinterpretiert (P2)

**Datei:** `shared/grep_batch.py:96-100` und `:167-177`

**Beleg:** `grep` liefert für einen fehlenden Pfad Exit 2 (wie für ein kaputtes `-e`). `_run_grep`
meldet `None` = „grep hat den Ausdruck abgelehnt“, der Aufrufer startet Einzelläufe, die ebenfalls
Exit 2 liefern und via `_run_grep(single) or []` zu `[]` werden:
```
grep_batch([{"pattern_id":"X","scan_query":"import"}], "/tmp/does-not-exist-xyz")
-> {'X': []}
```
Der Report sagt danach „ℹ️ X: Keine Treffer (grep)“. Verhalten ist sogar festgeschrieben:
`tests/test_bughunt/test_scanrunner.py:77-80` (`test_invalid_path` → `assert results == []`).

**Fix-Skizze:** Vor dem Lauf `os.path.isdir(project_root)` prüfen und einen Fehlerstatus
zurückgeben (`{"error": "scan path missing"}`), den `batch_grep_scans` als
„⚠️ Scan übersprungen“ statt „Keine Treffer“ ausgibt. `_run_grep` sollte Exit 2 mit
`stderr`-Unterscheidung trennen (`No such file or directory` vs. `Invalid regular expression`).

## F6 — Timeout wird zu „Keine Treffer“ (P2)

**Datei:** `shared/grep_batch.py:86-88`

**Beleg:** `except subprocess.TimeoutExpired: ... return []` — identisch zur leeren Trefferliste;
`grep_batch` hat keinen Kanal für „unvollständig“. `batch_grep_scans`
(`bughunt_scanrunner.py:482-485`) schreibt daraus `ℹ️ {id}: Keine Treffer (grep)`.
Bei 43 Patterns über einen großen Monorepo-Baum ist ein Timeout realistisch, und der Report
behauptet danach Vollständigkeit.

**Fix-Skizze:** Rückgabetyp um `{"_status": {"<pattern_id>": "timeout"}}` erweitern (oder
Sentinel-Objekt), `batch_grep_scans` mapped das auf „⚠️ Timeout — nicht geprüft“.

## F7 — `_parse_grep_line`: Dateiname mit `:<Zahl>:` zerlegt Datei und Zeile falsch (P2)

**Datei:** `bughunt/bughunt_scanrunner.py:407` und `shared/grep_batch.py:46`
```python
match = re.match(r"^(.+?):(\d+):(.*)$", line)
```
**Beleg:** Der nicht-greedy Prefix stoppt am **ersten** `:<Zahl>:` — auch mitten im Pfad:
```
_parse_grep_line("/tmp/a:12:b.py:5:import os")
-> {'file': '/tmp/a', 'line': 12, 'match': 'b.py:5:import os'}
```
Realer Lauf mit Datei `mod:3:x.py`:
```
{'file': '.../colon2fld5cs9/mod', 'line': 3, 'match': 'x.py:1:import os'}
```
Findings landen dann in einer nicht existierenden Datei mit falscher Zeile — Auto-Fix und
`bug_hunt_verify` (die `file`/`line` ungeprüft weiterreichen, `scan.py:203`) arbeiten ins Leere.
Betroffen sind nur Pfade mit `:<Ziffern>:` (selten, aber z. B. bei generierten Artefakten,
Timestamps oder `backup:2:`-Ordnern möglich). Windows-Laufwerke (`C:\...`) sind **nicht** betroffen,
weil nach dem Laufwerksdoppelpunkt keine Ziffer folgt.

**Fix-Skizze:** Von rechts parsen (`rsplit(":", 2)` scheidet am Inhalt, nicht am Pfad) oder besser:
`grep -Z`/`--null` mit `-H` verwenden und am NUL trennen — dann ist die Grenze eindeutig.
Mindestens: `re.match(r"^(.+):(\d+):(.*)$")` greedy, plus Existenzprüfung von `file`.

## F8 — Nicht kompilierbare Patterns laufen als Literal-Suche und treffen garantiert nie (P2)

**Datei:** `shared/grep_batch.py:133-141`

**Beleg:** Drei `scan_query` sind als Python-Regex ungültig — gemessen über alle 67 Einträge:
```
nicht als Python-Regex kompilierbar: 3
  S004 (P0) 'execute\\(.*\\${'                -> missing ), unterminated subpattern at position 9
  R001 (P1) 'useEffect\\(\\s*\\(\\)\\s*=>...'  -> missing ), unterminated subpattern at position 11
  R002 (P2) '\\.map\\s*\\(\\s*\\([^)]*\\)...'  -> missing ), unterminated subpattern at position 12
```
Der Fallback `re.compile(re.escape(query))` macht daraus eine Suche nach dem **wörtlichen**
Pattern-Text. Für S004 verifiziert:
`regex_batch([S004], tmpdir_mit_$x_=_execute($y))` → `{'S004': []}`.
Der `logger.debug` (Zeile 139) ist im Normallauf unsichtbar; niemand erfährt, dass das P0-Pattern
SQL-Injection nicht mehr prüft.

**Fix-Skizze:** Beim Laden (`init_patterns`) `re.compile(scan_query)` versuchen und bei Fehler
**laut** warnen + Pattern als `broken` markieren (im Report als „⚠️ Pattern defekt“), statt still
auf Literal umzuschalten. Für grep-Patterns ist der Python-Compile nur für `_assign` nötig — dort
besser `re.escape`, aber mit Flag `literal_fallback=True` und Report-Hinweis.

## F9 — 7 Patterns ohne `scan_query` verschwinden lautlos (P2)

**Datei:** `bughunt/bughunt_scanrunner.py:441-445` (`p.get("scan_query")` im Filter),
`shared/grep_batch.py:131-132`, `shared/regex_scan.py:88-89`

**Beleg:** Von 67 Patterns haben 7 kein `scan_query`, alle mit `scan_type` aus dem code-intel-Set:
```
C020 code_todo_finder, C021 code_duplicates, C023 code_search_by_error, C024 code_unused_finder,
C025 code_search_by_error, T001 code_diagnostics, J002 code_search_by_error
```
Sie werden in `grep_patterns`/`regex_patterns` gefiltert und landen auch nicht in
`manual_instructions` als Hinweis — sie erscheinen schlicht nicht. Zusammen mit (a) bedeutet das:
7 von 67 Patterns sind heute vollständig wirkungslos, ohne dass der Report es erwähnt.

**Fix-Skizze:** In `batch_grep_scans` eine dritte Liste „ohne Query / delegiert“ führen und pro
Pattern eine Zeile `⚠️ {id}: kein scan_query — manuell/code-intel prüfen` ausgeben; das ist
gleichzeitig die Sichtbarkeit, die (a) fehlt.

## F10 — Framework-Filter ignoriert `frameworks_required` (P2, latent)

**Datei:** `bughunt/tools/scan.py:55-63`
```python
if pat.frameworks == ["*"]:
    return True
return any(fw in fw_list for fw in pat.frameworks)
```
**Beleg:** Das Datenfeld `frameworks_required` (33× `True`, 34× `False`) wird nie gelesen. Ein
Pattern mit `frameworks=['go']` und `frameworks_required=False` wird in einem Python-Projekt
ausgeschlossen — gemessen:
```
_pattern_matches_frameworks(pat(frameworks=['go'], required=False), ['python']) -> False
```
Aktuell existiert kein Pattern mit genau dieser Kombination (geprüft: 0 Treffer), der Defekt ist
also latent. Zwei weitere latente Varianten: `frameworks="*"` als String (statt Liste) wird
ausgeschlossen (`-> False`, Daten nutzen heute Listen), und Namensvettern (`'next'` vs.
detektiertes `'nextjs'`) matchen nie (`-> False`).

**Fix-Skizze:** `if not getattr(pat, "frameworks_required", False): return True` vor dem
Framework-Vergleich; `frameworks` beim Laden auf `list[str]` normalisieren und `"*"` in der Liste
als Wildcard behandeln (`if "*" in pat.frameworks`). Framework-Namen gegen `FRAMEWORK_MAP`-Werte
validieren, damit Tippfehler auffallen.

## F11 — `_call_tool`-Fehler werden von Aufrufern zu leeren Ergebnissen (P2)

**Datei:** `analysis/tools/base.py:126-175`, `analysis/tools/inspect.py:63-67`,
`analysis/tools/base.py:430-441` (`_summarize_symbols`)

**Beleg:** `_call_tool` liefert bei unbekanntem Tool ein sauberes Dict:
```
_call_tool("voellig_unbekannt_xyz") -> {'error': 'Unknown tool: voellig_unbekannt_xyz'}
_call_tool("code_search", op="symbols")  -> {'error': 'Unknown tool: code_search'}
```
Der Aufrufer prüft das nicht: `_summarize_symbols({"error": ...})` liest `symbols.get("symbols")`
→ `None` → `[]`. `analysis_inspect` meldet dann `1_symbols: {"symbols": [], "count": 0}` und
`_build_summary` zählt 0 Symbole. Gleiches Muster in `perf_sec.py:124/163` und
`arch_deadcode.py:164/187`. Von außen ist „code_intel fehlt“ nicht von „Datei hat keine Symbole“
zu unterscheiden.

**Fix-Skizze:** In `_call_tool` bei `isinstance(result, dict) and result.get("error")` ein
Sentinel zurückgeben; `_summarize_symbols`/`_summarize_diagnostics` reichen es als
`{"error": ...}` in den Layer durch (die Struktur `layers[capa]["error"]` existiert bereits).
Alternativ ein zentraler Decorator `@tool_result` für die Analyse-Layer.

## F12 — `scan_count` wird geschrieben, aber nie gelesen oder zurückgesetzt (P3)

**Datei:** `bughunt/tools/scan.py:169`, `bughunt/core/model.py:121`

**Beleg:** Volltextsuche über das Plugin (ohne `tests/`) findet genau zwei Stellen:
`scan.py:169 session.scan_count += 1` und `model.py:121 self.scan_count = 0`. Es gibt keinen
Leser in `report.py`, `stats`, `export` oder der Summary — der Zähler wandert nur via
`to_dict()` in die Session-JSON. Ein Session-weiter Zähler ohne Reset ist damit kein „Scans pro
Lauf“, sondern ein Lebenszeit-Zähler, den niemand auswertet.

**Fix-Skizze:** Entweder in `bug_hunt_stats`/Report als `scans` ausgeben (dann ist der Name
gerechtfertigt), oder Feld entfernen. Wenn „Scans pro Lauf“ gemeint ist: `scan_count` vor dem
Batch zurücksetzen und `scan_id` je Lauf speichern.

## F13 — `match_count` in `patterns_data.json` bleibt für immer 0 (P3)

**Datei:** `shared/patterns.py:20,174-181`, `bughunt/core/patterns.py:188`

**Beleg:** `increment_match_count` schreibt in `SHARED_PATTERNS_FILE =
PATTERNS_DIR / "shared_patterns.json"` (`shared/patterns.py:20`) — ein **anderer** Store als
`bughunt/data/patterns_data.json`, aus dem die 67 Built-in-Patterns kommen. Der Bughunt-Pfad
(`batch_grep_scans`) ruft `increment_match_count` gar nicht auf; nur
`analysis/tools/base.py:317` tut das. Alle 67 `"match_count": 0` in der JSON sind damit tote
Metadaten — jede Priorisierung nach Trefferhäufigkeit läuft ins Leere.

**Fix-Skizze:** Entweder `match_count` im Bughunt-Pfad nach `batch_grep_scans` für die
Built-in-Patterns hochzählen (Persistenz in `patterns_data.json` nur lesend behandeln → besser in
eine separate `pattern_stats.json` schreiben), oder das Feld aus der Bibliothek entfernen, damit
es nicht als Signal missverstanden wird.

## F14 — `run_grep_scan` ist toter Code, enthält aber die korrekte Pfad-Behandlung (P3)

**Datei:** `bughunt/bughunt_scanrunner.py:31-92`

**Beleg:** Referenzen nur in `tests/test_bughunt/test_scanrunner.py` und
`test_scanrunner_error_paths.py` — kein Produktionsaufrufer (`bug_hunt_scan` nutzt
`batch_grep_scans`). Ironie: diese Funktion macht zwei Dinge richtig, die `grep_batch` falsch macht:
`"-e", scan_query, "--", project_root` (Zeile 64-65, `--` schützt vor Pfaden mit führendem `-`)
und `if not line or "Binary file" in line: return None` (Zeile 403-404).

**Fix-Skizze:** `run_grep_scan` löschen oder als dünnen Wrapper auf `grep_batch` umbauen und dabei
`--` sowie den Binary-Filter nach `grep_batch` portieren — sonst driften die zwei Parser weiter
auseinander (siehe F18).

## F15 — `grep_batch` hängt die Projektwurzel ohne `--` an (P3)

**Datei:** `shared/grep_batch.py:163`

**Beleg:** `cmd.append(project_root)` — bei einem Pfad, der mit `-` beginnt (z. B. `-projekt`,
möglich bei `session.project` aus Nutzereingabe), interpretiert grep ihn als Option. `run_grep_scan`
hat für genau dieses Problem bereits `--` (Zeile 64-65); der aktive Pfad nicht. Zusätzlich fehlt
`--` in den Einzelläufen (`:171-172`).

**Fix-Skizze:** `cmd.extend(["--", project_root])` in beiden Aufrufen; Test mit
`tmp_path`-Ordner namens `-scan`.

## F16 — `tests/` ist nicht ausgeschlossen: Fixture-Code wird als Fund gemeldet (P3)

**Datei:** `shared/scan_paths.py:26-61` (`EXCLUDE_DIRS`)

**Beleg:** Die Liste enthält `node_modules`, `vendor`, `.venv`, `.git`, `dist`, `build`, `target`,
`coverage` — aber kein `tests`/`test`/`__tests__`/`spec`. Die Docstring begründet das bewusst
(„kein `docs/` oder `examples/`“), nennt Tests aber nicht. Folge: `parse_error`-Fixtures,
absichtlich verwundbare Beispiel-Snippets und `except: pass` in Test-Helfern erzeugen Findings auf
P0/P1-Patterns, die im Report wie echte Funde aussehen. Auf dem scout-Repo selbst stammen die
54 Python-Treffer aus F2 zu einem großen Teil aus `tests/`.

**Fix-Skizze:** `tests`, `__tests__`, `spec`, `fixtures`, `testdata` in `EXCLUDE_DIRS` aufnehmen
(per `SCOUT_SCAN_EXCLUDES` bleibt es überschreibbar), oder Findings aus Testpfaden als
`severity=P3, category=test` markieren statt zu unterdrücken.

## F17 — `_call_tool_direct` und der JSON-Retry laufen ohne Timeout (P3)

**Datei:** `analysis/tools/base.py:210-243` und `:191-206`

**Beleg:** `_call_tool` dispatcht in `_timeout_executor` mit `future.result(timeout=...)`;
`_call_tool_direct` ruft `registry.dispatch(...)` **direkt** im aktuellen Thread — ein hängendes
Tool (LSP-Index über ein großes Repo) blockiert den Agent unbegrenzt. Dasselbe gilt für die
Retry-Dispatches in `_retry_for_json_support` (Zeile 195 und 202-204): sie laufen ohne
`future.result(timeout=...)`, ein zweiter Vollaufruf kann das Zeitbudget verdoppeln.

**Fix-Skizze:** `_call_tool_direct` mit `signal.alarm`/`SIGALRM` (Hauptthread) oder einem
separaten Executor absichern; die Retries über denselben `_timeout_executor.submit(...)` wie der
Erstaufruf führen (Restbudget `timeout - elapsed`).

## F18 — Zwei `_parse_grep_line`-Kopien mit abweichender Truncation (P3)

**Datei:** `bughunt/bughunt_scanrunner.py:396-419` vs. `shared/grep_batch.py:46-62`

**Beleg:** Beide implementieren dasselbe Format, aber: 200 vs. 300 Zeichen Evidence
(`content[:200]` vs. `[:300]`), `line.strip()` vs. kein Strip, `"Binary file" in line` als
Vorprüfung nur in der Bughunt-Version, und `content.strip()` entfernt in beiden die Einrückung
(nützlich wäre sie für die Klassifikation). Je nach Aufrufpfad sieht dieselbe Fundstelle
unterschiedlich aus — das erschwert Diff-Vergleiche zwischen `bug_hunt_scan` und
`analysis_security`.

**Fix-Skizze:** Nur `shared/grep_batch._parse_grep_line` behalten und in
`bughunt_scanrunner` importieren (dort `from scout.shared.grep_batch import _parse_grep_line`);
Truncation als Konstante `MAX_EVIDENCE_CHARS = 300` an einer Stelle.

## F19 — Toter Zweig in der Scan-Typ-Weiche (P3)

**Datei:** `bughunt/bughunt_scanrunner.py:519-523`

**Beleg:** `elif scan_type in ("code_search", "code_diagnostics")` ist für `code_diagnostics`
unerreichbar: `code_diagnostics` steht in `_CODE_INTEL_SCAN_MAP` (Zeile 134) und wird schon vom
`elif` in Zeile 487 abgefangen. Für `code_search` greift der Zweig nur, wenn **kein**
`scan_query` gesetzt ist — also praktisch nie bei den Built-ins. Der „Bitte führe … aus“-Hinweis
für Diagnostics erscheint damit nie.

**Fix-Skizze:** Zweig auf `("code_search",)` reduzieren und den Kommentar ergänzen, dass
Diagnostics über `_CODE_INTEL_SCAN_MAP` läuft; oder den Map-Eintrag entfernen, wenn Diagnostics
bewusst nur als Instruktion ausgegeben werden soll.

## F20 — Pattern-Validierung prüft kein Regex (P3)

**Datei:** `shared/pattern_loader.py:86-111` (`BugPattern.__post_init__`), `:315-405`
(`_parse_entry`)

**Beleg:** Validiert werden `id`, `scan_query` (nur „nicht leer“), `severity`, `confidence`, `cwe`,
`languages` — **nicht** die Kompilierbarkeit von `scan_query`. Ein kaputtes Muster fällt erst beim
Scan auf (F8: `logger.warning` in `regex_scan.py:94`, `logger.debug` in `grep_batch.py:139`).
Gemessen: 3 von 67 Patterns sind nicht kompilierbar, 7 ohne Query — alle fünf Prüfungen des
Loaders laufen daran vorbei.

**Fix-Skizze:** `re.compile(scan_query)` in `__post_init__` mit `try/except re.error` →
`ValueError` (dann greift die bestehende Skip-Logik in `_load_file:308`), plus eigenes Feld
`query_is_literal: bool` für bewusste Literal-Suchen.

## Nicht bestätigt

- **Pfad mit Leerzeichen:** funktioniert. `grep_batch` übergibt eine Argumentliste (kein `shell=True`);
  Test mit `…/mit leer zeichen 7akwx563/a b.py` liefert den Treffer korrekt.
- **Binaerdateien:** `-I` verhindert `Binary file … matches`; Test mit `\x00`-Datei → `[]`, keine
  Fehlzeile. Der zusätzliche `"Binary file"`-Filter in `bughunt_scanrunner.py:403` ist damit toter
  Schutz, kein Bug.
- **Windows-Pfade:** `C:\repo\a.py:12:code` parst korrekt (Laufwerksdoppelpunkt hat keine Ziffer
  dahinter); nur `:<Zahl>:` im Namen ist problematisch (F7).
- **`frameworks=['*']` als Liste:** wird korrekt als Wildcard behandelt (`-> True`); nur die
  String-Variante wäre falsch (F10, latent).
- **`registry.get_entry` in `_run_code_intel_scan`**, **`_add_auto_findings`-Duplikate** und
  **`str(result)`-Prüfung in `_retry_for_json_support`:** bereits als (a)/(b)/(c) gemeldet.
- **`Registry.dispatch` → `None` bei Host-Fehler:** im Test liefert der Host einen String
  (`'{"error": "Unknown tool: …"}'`), kein `None`; der `None`-Pfad in
  `registry.py:161-167` greift nur ohne Context und ohne Host — nicht als aktiver Fehler belegt.

## Repro-Schnipsel (alle Befunde nachvollziehbar)

```bash
cd /home/jo/.hermes/plugins/scout
# F1/F2: Runtime-Escaping + Treffer-Divergenz
env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python - <<'PY'
import sys; sys.path.insert(0,'/home/jo/.hermes/plugins')
from scout.bughunt.core import patterns as c; c.init_patterns()
p=c.get_pattern("C002"); print(repr(p.scan_query), p.scan_query.count(chr(92)))
PY
# F3: Glob-Auflösung
python -c "import sys;sys.path.insert(0,'/home/jo/.hermes/plugins');from scout.shared.grep_batch import build_include_flags;print(build_include_flags('**/admin/**/*.tsx'))"
# F8: Regex-Kompilierbarkeit aller Patterns
python - <<'PY'
import json, re
d=json.load(open('bughunt/data/patterns_data.json'))
bad=[]
for lst in d['patterns'].values():
    for p in lst:
        q=p.get('scan_query') or ''
        if not q: continue
        try: re.compile(q)
        except re.error as e: bad.append((p['pattern_id'], str(e)))
print(len(bad), bad)
PY
# F5: fehlender Pfad
python -c "import sys;sys.path.insert(0,'/home/jo/.hermes/plugins');from scout.shared.grep_batch import grep_batch;print(grep_batch([{'pattern_id':'X','scan_query':'import'}],'/tmp/gibt-es-nicht-xyz'))"
```
