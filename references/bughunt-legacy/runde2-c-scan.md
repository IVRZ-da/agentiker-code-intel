# Runde 2-C — Scan-Pipeline E2E (scout 0.6.16, `e57021c`)

Geprüft: `shared/grep_batch.py`, `shared/regex_scan.py`, `shared/scan_paths.py`,
`bughunt/bughunt_scanrunner.py`, `bughunt/tools/scan.py`,
`bughunt/data/patterns_data.json` sowie der echte `code_intel`-Dispatcher
(`~/.hermes/plugins/code_intel`, via `build_catalog`/`register_namespaces` in-process
nachgebaut). Testprojekte unter `~/.hermes/cache/scratch/cscan/` (Next.js-artig,
Go, Python, 11,7-MB-Zeile, Binärdateien, unlesbare Datei, Dateiname mit `:1:`).

Aufruf immer: `PYTHONPATH=/home/jo/.hermes/plugins /home/jo/.hermes/hermes-agent/venv/bin/python`.

## Was der Umbau tatsächlich leistet (verifiziert)

| Behauptung | Status | Beleg |
|---|---|---|
| `-E` statt BRE | ✅ | `C009 except: pass`, `S009 eval(`, `S021`-Alternation treffen; vorher 29/43 blind |
| Eskalation auf `-F` bei ungültigem Muster | ✅ (Mechanik) | `grep -E "eval("` → rc 2 → Einzellauf → `-F`; Treffer in `c.ts` |
| `--include` nur mit Basisname + Glob gegen Relativpfad | ✅ | `**/admin/**/*.tsx` → `--include *.tsx`, Treffer nach `_glob_match` in `src/admin/widget.tsx` |
| Treffer gegen vollen Zeileninhalt (`_raw`) | ✅ | `api_key` hinter Spalte 400 wird gefunden, `match` bleibt 300 Zeichen |
| Kein Falschtreffer über den Dateinamen | ✅ | Datei `console.log.ts` ohne `console.log` → 0 Treffer |
| PCRE (`(?`) → Python-Engine | ✅ (Routing), aber siehe C7 | `grep -E "(?i)foo"` → rc **1**, Warnung, 0 Treffer (lautlos) |
| 13 doppelte `scan_query` entdoppelt | ✅ | 67 Patterns, 0 doppelte `(query, type)`; nur die 3 leeren `code_search_by_error` sind gleich (siehe C3) |
| Ausgabe-Verlust beim Matching | ✅ | 14 298 Dateien / 159 MB: `grep_batch` 10 965 Zeilen, direkter `grep` mit identischen Excludes 10 965 — 0 fehlend, 0 extra |
| 1 Subprozess pro Include-Gruppe | ✅ (13 statt 43), aber siehe C12 | 43 grep-Patterns → 13 `grep`-Läufe |

Erwartete Treffer im Testprojekt kamen vollständig (26 Auto-Findings aus 43 grep- +
17 regex-Patterns), inklusive Negativprobe: `for (const payload of items) {}` matcht
C003 **nicht**, `for (const x of await this.list())` schon.

---

### C1 — Ein unlesbares File löscht alle Treffer des grep-Laufs (P1)

**Datei:Zeile:** `shared/grep_batch.py:160-164` (`if proc.returncode == 2: … return None`),
verstärkt durch `:232-249` (Eskalation) und `:146-152`.

**Root Cause:** `_run_grep` behandelt **jedes** `rc=2` als „Pattern ist kein gültiges ERE"
und verwirft dabei `proc.stdout`. `grep` nutzt `rc=2` aber auch für
„Keine Berechtigung", „No such file", „Is a directory". Der Chunk wird danach
patternweise und dann als `-F` wiederholt — jeder Lauf endet erneut mit `rc=2`,
das Ergebnis ist `[]`. Die bereits gefundenen Zeilen sind weg.

**Repro:**
```python
d = tmpdir(); open(d+"/good.py","w").write("eval(x)\n")
open(d+"/locked.py","w").write("eval(y)\n"); os.chmod(d+"/locked.py", 0)
grep_batch([{"pattern_id":"X","scan_query":"eval"}], d)
# → {'X': []}          erwartet: good.py:1
# direkt: grep rc=2  stdout="/…/good.py:1:eval(x)\n"  stderr="… Keine Berechtigung"
```
Real trifft das jede Baumwurzel mit fremden/rechtlosen Dateien (Docker-Mounts,
`/root`-Reste, Sockets) — der Scan meldet dann „Keine Treffer".

**Fix:** `stdout` auch bei `rc=2` auswerten; nur bei `stderr`-Muster
(`Invalid regular expression`, `Unmatched`, `Trailing backslash`, `unterminated`)
auf `-F` eskalieren; „Permission denied"/„No such file" als Warnung + Status
(`partial`) weiterreichen, nicht als Syntaxfehler.

---

### C2 — `code_lsp op=diagnostics` bekommt ein Verzeichnis: T001 (P0-Pattern) meldet immer „sauber" (P1)

**Datei:Zeile:** `bughunt/bughunt_scanrunner.py:135-146` (Extractor),
`:344-366` (`kwargs["path"] = scan_path`, `op="diagnostics"`),
`:334-341` (`_interpret` akzeptiert `status:"ok"` trotz `warning`).
Daten: `C…`/`T001` in `bughunt/data/patterns_data.json` (`T001` = „TypeScript Compiler Errors", P0).

**Root Cause:** `code_lsp op=diagnostics` arbeitet **pro Datei**. Scout übergibt
`project_root`. Der Dispatcher antwortet:
`{"path":"…/proj","method":"fallback","warning":"[Errno 21] Is a directory","status":"ok"}`.
`_interpret` sieht `status=ok` → `(True, payload)`; der Extractor sucht
`diagnostics`/`data`, findet nichts → `tool_status="ok"`, 0 Findings →
„ℹ️ T001 … Keine Treffer (code_diagnostics)". Das P0-Pattern kann nie anschlagen.

**Repro:**
```python
handlers['code_lsp']({"op":"diagnostics","path":proj,"format":"json"})
# {"method":"fallback","warning":"… Is a directory","status":"ok"}
_run_code_intel_scan('code_diagnostics', proj)
# {'findings': [], 'tool_status': 'ok', 'raw_count': 0}
```

**Fix:** Dateiliste aus dem Scanpfad bilden (`iter_source_files` + `scan_file_glob`)
und je Datei `op=diagnostics` rufen (Ergebnisse mischen, Fehler zählen); `_interpret`
muss `warning`/`method=="fallback"`/`timed_out` als **nicht verwertbar** werten.

---

### C3 — Drei code_intel-Patterns sind strukturell tot, C020 meldet „sauber" trotz Funden (P1)

**Datei:Zeile:** `bughunt/bughunt_scanrunner.py:147-158` (C020-Extractor: `r.get("matches", r.get("data", []))`),
`:123-134` (C023/C025/J002-Extractor: `r.get("errors", r.get("data", []))`, `kwargs={}`),
`:110-122` (`code_security_scan`-Extractor: `evidence/description`). Daten: C020, C023, C025, J002, T001.

**Root Cause 1 (Key-Mismatch):** `code_search op=todo_finder` liefert `{"status":"ok","total":2,"findings":[…],"grouped_by_file":{…}}`.
Scout liest `matches`/`data` → immer leer → 0 Findings, `ok`.
**Root Cause 2 (fehlender Pflichtparameter):** `search_by_error` verlangt
`path` **und** `error` (`op_meta.py:100`). Scout sendet nur `path`, weil die Patterns
`scan_query=""` haben → Antwort `{"status":"error","error":"… requires error (got: path)"}`
→ Scan übersprungen (C023, C025, J002). Selbst mit `error` liefert die Op `results`
(dict), nicht `errors`/`data`.
**Root Cause 3 (falsche Felder):** `security_scan` liefert
`pattern_id, severity, message, file, line, snippet`; der Extractor liest
`evidence`/`description` → `evidence` ist bei **jedem** Security-Finding leer.

**Repro:**
```python
_run_code_intel_scan('code_todo_finder', repo)   # {'findings':0,'tool_status':'ok'}
# direkte Op: {"total": 2, "findings":[{"file":"CHANGELOG.md","line":848,"text":"…TODO…"}]}
```

**Fix:** je Op eine explizite Key-Liste (`findings`→C020, `results`→search_by_error,
`snippet`/`message`→security_scan); `search_by_error` braucht ein echtes Argument
(z. B. Fehlerklasse aus C023/C025 im Pattern hinterlegen, `scan_query="ValueError"`);
Erfolg = „erwarteter Key vorhanden", nicht „Response ist dict".

---

### C4 — grep-Timeout wird weiterhin zu „Keine Treffer" (P2, offen aus Runde 1/F6)

**Datei:Zeile:** `shared/grep_batch.py:146-152` (`except TimeoutExpired: return []`),
`:24` (`DEFAULT_TIMEOUT = 60`), Aufruf `bughunt_scanrunner.py:468`.

**Root Cause:** `[]` ist von „nichts gefunden" nicht unterscheidbar; ein Timeout
killt den ganzen Include-Chunk (bis zu 9 Patterns), Teilstdout wird verworfen.
Es gibt keinen Statuskanal nach oben (`batch_grep_scans` kennt nur Treffer/keine).

**Repro:**
```python
grep_batch([{ "pattern_id":"TS","scan_query":"console\\.log",
              "scan_file_glob":"**/*.{ts,tsx}"}], proj, timeout=0.001)
# {'TS': []}   + Logzeile "grep batch timeout nach 0s"
```

**Fix:** Timeout als Sentinel (`TIMEOUT`) bzw. drittes Rückgabefeld `status`;
Aufrufer meldet „⚠️ Timeout — Scan unvollständig" statt „Keine Treffer";
Chunk bei Timeout in Einzel-Pattern mit Restbudget zerlegen.

---

### C5 — Fehlender Pfad / fehlende Rechte werden stumm zu 0 Treffern (P2, offen aus Runde 1/F5)

**Datei:Zeile:** `shared/grep_batch.py:160-164`, `bughunt/bughunt_scanrunner.py:463-468`, `:510-513`.

**Root Cause:** Wie C1, aber ohne unlesbares File: existiert `project_root` nicht,
liefert jeder grep-Lauf `rc=2` → Eskalation → `[]`. `batch_grep_scans` schreibt
für alle Patterns „ℹ️ Keine Treffer (grep)".

**Repro:**
```python
grep_batch([{"pattern_id":"X","scan_query":"import"}], "/tmp/gibt-es-nicht-xyz")
# {'X': []}  — Log: "grep Syntaxfehler: … Datei oder Verzeichnis nicht gefunden"
```
**Fix:** Pfad vor dem Lauf validieren (`os.path.isdir`) und als Fehlerstatus
zurückgeben; `run_grep_scan` (Legacy) hat dasselbe Loch (`:76-84`).

---

### C6 — Framework-Filter halbiert `all` und macht `medusa-admin` unbenutzbar (P2)

**Datei:Zeile:** `bughunt/tools/scan.py:27-40` (Detection gegen `scan_path`),
`:42-54` (Filter), `:59-67` (`_pattern_matches_frameworks`), `:160-161` (Fehlertext).
`bughunt/bughunt_patterns.py:13-39` (Preset → IDs, ohne Framework-Bezug).

**Root Cause:** Der Filter läuft **auch bei explizit genanntem Preset**. Ein Preset
wie `go-backend` verspricht Go-Patterns; sind sie im erkannten Stack nicht enthalten,
fallen sie lautlos raus. `all` („Vollscan") verliert alle sprachspezifischen Patterns,
sobald die Erkennung nur einen Teil-Stack sieht (Monorepo!). Liefert der Filter 0,
bricht der Scan mit `Keine Patterns gefunden für: []` ab — `pattern_ids` ist an der
Stelle leer, weil das Preset schon aufgelöst wurde (irreführende Meldung).

**Repro (Testprojekte):**

| Projekt | Preset | resolved | erwartet |
|---|---|---|---|
| `proj/` (ts+py+go+tsx) | `all` | **37** von 67 | 67 (Go/Rust/Java/C++/Ruby/Medusa fehlen) |
| `proj/goapp` (mit `go.mod`) | `all` | 39 | 67 |
| `proj/` | `go-backend` | **34** von 39 | 39 (G001-G005 fehlen) |
| `proj/` | `medusa-admin` | **Fehler** „Keine Patterns gefunden für: []" | 5 |
| `proj/nextapp` | `nextjs-storefront` | 37 | 37 |

**Fix:** Bei explizitem `preset`/`patterns` den Framework-Filter nur *abschwächen*
(Pattern behalten, als „fremder Stack" markieren), `all` = kein Filter. Bei 0
aufgelösten Patterns die Differenz melden (`preset=… ergab 0 nach Filter
[typescript,python]; entfernt: G001…)`. `frameworks_required` endlich auswerten
(offen aus Runde 1/F10).

---

### C7 — Verzeichnis-Globs wirken in `regex_scan` nicht (P2)

**Datei:Zeile:** `shared/regex_scan.py:105` + `:116` (`glob_check(path.name)`),
`:134-141` (`fnmatch` gegen Basename), `shared/scan_paths.py:124-135`
(`file_patterns`: `"**/admin/**/*.tsx".replace("**/","")` → `"admin/*.tsx"`).

**Root Cause:** `fnmatch("x.tsx", "admin/*.tsx")` ist immer `False`. Jedes
regex-Pattern mit Verzeichnisanteil trifft **nie** — betrifft alle `scan_type:regex`
sowie alle `grep`-Patterns mit `(?`, die seit dem Umbau hierher geroutet werden
(`bughunt_scanrunner.py:472-482`).

**Repro:**
```python
regex_batch([{"pattern_id":"DIR","scan_query":"const",
              "scan_file_glob":"**/admin/**/*.tsx"}], d)   # {'DIR': []}
# gleiche Datei, Glob "**/*.tsx" → Treffer
```
**Fix:** `_glob_match` aus `grep_batch` wiederverwenden (relativer Pfad statt
Basename) — die Logik existiert bereits und ist getestet.

---

### C8 — `regex_batch` hat kein Zeitbudget (P2)

**Datei:Zeile:** `shared/regex_scan.py:65-131` (kein `timeout`-Parameter),
`:28-32` (nur `MAX_FILE_BYTES`, `MAX_MATCHES_PER_PATTERN`).

**Root Cause:** grep-Läufe sind auf 60 s begrenzt, die Python-Engine nicht. Ein
rückverfolgungsintensives Muster (Alternation + `[^;]{0,400}?` in S021, `.*`
in S022/S023) kann auf einer 1-MB-Zeile beliebig lange laufen; der Tool-Call
hängt bis zum Host-Timeout, ohne Teilergebnis.

**Messung:** 17 regex-Patterns über 14 298 Dateien / 159 MB = 12,4 s (normal).
Ein Zeitbudget fehlt trotzdem; `MAX_FILE_BYTES` schützt nur gegen Größe, nicht
gegen Backtracking.

**Fix:** Deadline (`time.monotonic()`) pro `regex_batch`, Restdateien als
`timeout` markieren; `re`-Muster einmalig gegen eine 64-KB-Kanarien-Zeile
messen und verdächtige Muster (Laufzeit > X) nur zeilenweise anwenden.

---

### C9 — `_interpret_code_intel_result` akzeptiert Nicht-Dict-Payloads als „ok" (P3)

**Datei:Zeile:** `bughunt/bughunt_scanrunner.py:316-341` (nur `None`, `str`,
`dict` werden geprüft; alles andere fällt auf `return True, result`).

**Root Cause:** `json.loads("null")` → `None`, `"[]"` → `list`, `"5"` → `int`:
alle drei gelten als verwertbar, der Extractor liefert `[]`, Status `ok`,
Meldung „Keine Treffer". Ebenso `{"status":"ok","timed_out":true}` und
`{"status":"ok","warning":"…"}` (siehe C2).

**Repro:**
```python
I('t', "null")      -> (True, None)
I('t', "[]")        -> (True, [])
I('t', [{"file":"a"}]) -> (True, [...])   # Extractoren: isinstance dict → []
```
**Fix:** nach dem Parse **nur** `dict` akzeptieren; `timed_out`/`warning`/
`method=="fallback"`/`status in {"error","partial"}` als unbrauchbar behandeln;
`return True` nur, wenn der erwartete Ergebnis-Key existiert.

---

### C10 — `scan_path` als einzelne Datei: grep-Treffer werden verworfen (P3)

**Datei:Zeile:** `shared/grep_batch.py:104-126` (`_GREP_LINE` verlangt `datei:zeile:`),
`:226` (`-rnIE` ohne `-H`); `shared/regex_scan.py:107` (`os.walk` über eine Datei = 0 Dateien).

**Root Cause:** Bei genau einem Datei-Argument druckt `grep` `zeile:inhalt` ohne
Dateinamen. Der Parser matcht dann nicht (`None`) und die Zeile fällt weg.
Für regex-Patterns liefert `os.walk(datei)` gar nichts.

**Repro:**
```python
open(d+"/one.py","w").write("subprocess.run(cmd, shell=True)\n")
grep_batch([{"pattern_id":"S010","scan_query":"subprocess\\..*shell=True",
             "scan_file_glob":"**/*.py"}], d+"/one.py")   # {'S010': []}
# grep direkt: rc 0, stdout "1:subprocess.run(cmd, shell=True)"
```
**Fix:** `-H` (bzw. `--with-filename`) immer setzen; `scan_path` bei Datei auf
`os.path.dirname` + `--include basename` normalisieren (beide Engines).

---

### C11 — `_parse_grep_line` zerlegt Dateinamen mit `:1:` falsch (P3, offen aus Runde 1/F7)

**Datei:Zeile:** `shared/grep_batch.py:104-126`; zweite Kopie
`bughunt/bughunt_scanrunner.py:418-441` (Truncation dort 200 statt 300 Zeichen).

**Repro:** Datei `a:1:b.py` mit `eval(x)` →
`{'file': '…/a', 'line': 1, 'match': 'b.py:1:eval(x)'}`; der Glob-Filter
(`**/*.py`) verwirft den Treffer → 0.
**Fix:** von rechts parsen (`rsplit(":", 2)` + `isdigit`) oder `grep -Z`
(NUL-getrennte Pfade) verwenden; die 200-Zeichen-Kopie löschen.

---

### C12 — Include-Gruppen werden nicht normalisiert: derselbe Baum wird doppelt durchlaufen (P3)

**Datei:Zeile:** `shared/grep_batch.py:213-219` (Gruppierung über das Tupel
`build_include_flags(...)` in Originalreihenfolge).

**Root Cause:** `**/*.{ts,tsx}` → `(*.ts, *.tsx)`, `**/*.{tsx,ts}` →
`(*.tsx, *.ts)`: semantisch gleich, zwei Gruppen, zwei vollständige
Baumdurchläufe. Gemessen: 43 Patterns → 13 Läufe, davon 1 echtes Duplikat
(`(*.ts,*.tsx)` vs `(*.tsx,*.ts)`). Zusätzlich sind `(*.ts)`, `(*.ts,*.js)`,
`(*.ts,*.tsx)` und `(*.ts,*.js,*.py,*.go)` Teilmengen voneinander — pro Lauf
wird derselbe Baum 4× gelesen.
**Fix:** Flags als `frozenset` gruppieren (Reihenfolge erst beim Kommando-Bau
sortieren) → 12 Läufe; wer mehr will, gruppiert nach *Obermenge* und filtert
per `_glob_match` nach (3–4 Läufe, dafür mehr Dateien pro Lauf — messen).

---

### C13 — `all`/Presets sind nicht framework-neutral, `FRAMEWORK_MAP` ist tote Daten (P3)

**Datei:Zeile:** `bughunt/data/patterns_data.py:102-103` (lädt `FRAMEWORK_MAP`),
`bughunt/bughunt_patterns.py:33-37` (nutzt nur `categories`), `preset["frameworks"]`
von `python-backend` wird nie gelesen, `frameworks_required` wird nie geprüft.
**Root Cause:** Die JSON-Schlüssel `FRAMEWORK_MAP` und `PRESETS.*.frameworks`
suggerieren Steuerung, die es nicht gibt; einziger wirksamer Filter ist
`pat.frameworks` in `scan.py:59-67`.
**Fix:** entweder implementieren (Kategorie→Framework-Aliase, `required`-
Semantik) oder aus der Datei entfernen, damit die Daten nicht lügen.

---

### C14 — Pattern-Qualität: Anker treffen keinen echten Code (P3)

**Datei:Zeile:** `patterns_data.json` C007 `^print\(`, C011 `^assert `, C009
`except(\s+\w+)?\s*:\s*pass\s*$`, T003 `: any[^\w]|as any[^\w]`.

**Repro:** `def f():\n    print("x")` → C007 **0 Treffer** (Anker auf Spalte 0);
zweizeiliges `except:\n    pass` → C009 0 (grep ist zeilenbasiert);
`const v = props as any` am Zeilenende → T003 0 (`[^\w]` verlangt ein Folgezeichen).
Alle vier melden im Scan „sauber" (C009 ist als P1, die übrigen als P2 deklariert).
**Fix:** `\bprint\(` statt `^print\(`, `\bassert\b`, C009 auf
`except[^:]*:\s*$` + Folgezeile `pass` (regex-Engine), T003 auf `\bas any\b`.

---

### C15 — Zwei grep-Implementierungen, ein toter Zweig (P3, offen aus Runde 1/F14/F19)

**Datei:Zeile:** `bughunt/bughunt_scanrunner.py:32-93` (`run_grep_scan`: `-rnI`
**ohne** `-E`, `--include admin/*.tsx` aus dem Pfadanteil, `--` vor dem Pfad) und
`:547-551` (Zweig `scan_type in ("code_search","code_diagnostics")` —
`code_diagnostics` wird von `:515` abgefangen, `code_search` ist seit 0.6.12
nicht mehr in der Bibliothek).
**Root Cause:** Der Legacy-Lauf wird nur noch von Tests benutzt, ist aber exportiert
und in `skills/SKILL.md:354` dokumentiert; wer ihn aufruft, bekommt die alten
Fehler (BRE, Verzeichnis-Glob blind) zurück.
**Fix:** `run_grep_scan` auf `grep_batch` delegieren (eine Zeile) und den toten
Weichen-Zweig entfernen.

---

## Presets & Framework-Erkennung (Task 6)

`resolve_preset` (nach `init_patterns()`) — plausibel, nicht leer, nicht alles:

| Preset | Patterns |
|---|---|
| all | 67 |
| medusa-full | 42 |
| medusa-admin | 5 |
| medusa-backend | 37 |
| nextjs-storefront | 37 |
| go-backend | 39 |
| python-backend | 34 |
| typescript-generic | 37 |

`medusa-admin` = 5 ist korrekt im Sinne der Kategorie, aber irreführend: die
Admin-Security-Patterns (S020–S024) liegen in `security` und fehlen im Preset.

Framework-Erkennung gegen den **Scan-Pfad** (`detect_fast`):

| Projekt | erkannt | resolved |
|---|---|---|
| `nextapp` (package.json next/react) | frontend nextjs/react, language ts/js/jsx, npm | 37 ✅ |
| `goapp` **mit** `go.mod` | language go (conf 1.0) | 39 ✅ |
| `goapp` **ohne** `go.mod` (nur `main.go`) | `{}` (conf 0.0) | 67 (kein Filter) ✅ |
| `scout` selbst | backend fastapi, language python/bash | 34 |
| Monorepo-Wurzel mit ts+py+go | language typescript/python/jsx | **37 von 67** ⚠️ (C6) |

Fazit: Erkennung funktioniert für echte Projektwurzeln, aber sie **schneidet**
Sprach-Patterns ab, sobald der Stack nur teilweise erkannt wird — inklusive `all`.

## Nicht bestätigt / unauffällig

- **ERE- vs. Python-Semantik:** 43 grep-Patterns einzeln gegen `grep -E` und gegen
  `grep_batch` über den scout-Baum verglichen — 0 Divergenzen. Restrisiko bleibt
  für künftige Muster mit `[[:alpha:]]`, Backrefs oder `\d` (GNU-Extensions; auf
  BSD/macOS-grep sind `\b`, `\s`, `\w` **nicht** ERE → dort lautlos 0 Treffer).
- **Große Dateien:** 11,7-MB-Einzelzeile → 0,13 s, korrekt zugeordnet; `_assign`
  über 43 Patterns auf dieser Zeile 1,44 s (kein Absturz, keine Rekursion).
  500 × 20 KB-Zeilen: 1,05 s.
- **Binärdateien:** `-I` (grep) und NUL-Check (regex) überspringen sie sauber,
  0 Mülltreffer.
- **`_interpret` bei Rich-Text:** korrekt als „nicht verwertbar" erkannt, außer
  dem Sonderfall „No Vulnerabilities Found" (bewusst).

## Empfohlene Reihenfolge

1. **C1 + C5 + C4** (ein Umbau von `_run_grep`: Status statt `[]`, stdout behalten,
   rc=2 nach stderr klassifizieren) — das ist die Wurzel der meisten „sauber"-Lügen.
2. **C2 + C3 + C9** (Erfolg = erwarteter Key; `diagnostics` pro Datei) —
   entscheidet, ob P0/P1-Patterns überhaupt laufen.
3. **C6** (Preset-Versprechen halten) und **C7** (Glob-Parität regex/grep).
4. C8–C15 als Aufräumarbeiten.
