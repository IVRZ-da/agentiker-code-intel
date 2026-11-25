# Runde 7 — Performance und stille Ausfälle

Methode: nur gelesen und in `/tmp/r7` gemessen. Kein Repo-Fix. Jeder Befund unten
wurde reproduziert; Beleg = exakter Aufruf + Messwert bzw. beobachtete Ausgabe.

Umgebung: `/home/jo/.hermes/plugins/code_intel`, Python 3.13.5, tree-sitter,
ast-grep unter `/usr/bin/ast-grep` vorhanden. Alle Proben mit
`PYTHONPATH=/home/jo/.hermes/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3`.

---

## K1 — `code_batch_refactor` (Fallback) schreibt `$1` wörtlich in die Datei und meldet ✅ Success — VERIFIZIERT (P1)
Datei: `tools/batch.py:280` (`new_val = compiled.sub(rewrite, old_val)`), `tools/batch.py:492`

Beleg:
```
/tmp/r7/rw/f.ts vorher:  const a = 1; / const b = 2; / const c = 3;
code_batch_refactor(path=…, pattern=r'const (\w+)', rewrite='let $1', dry_run=False,
                    file_glob='**/*.ts', language='typescript')   # _find_ast_grep() → None
→ ✅ Success, files_changed 1, changes_applied 3
/tmp/r7/rw/f.ts nachher:  let $1 = 1; / let $1 = 2; / let $1 = 3;
```
Der Fallback ruft `compiled.sub(rewrite, old_val)` auf — also die Ersetzungsvorlage
auf den *Treffertext* statt auf den Gesamttext. Der Treffertext hat keine Gruppen,
folglich bleibt `$1` als Literal stehen. `new_text` (Zeile 291-293) enthält
`"let $1 = 1;\nlet $1 = 2;…"`, und genau das wird geschrieben.

Folge: Auf Hosts ohne ast-grep (der dokumentierte Fallback-Pfad) zerstört jeder
Batch-Refactor mit `$1`/`$2` die Quelldatei — aus `const a = 1;` wird die
Syntaxfehler-Zeile `let $1 = 1;`. Der Agent bekommt `✅ Success` und
`changes_applied: 3` und arbeitet auf kaputtem Code weiter. Nur die `.bak`-Datei
rettet die Änderung. Der Vorschau-Wert `changes[].new` zeigt ebenfalls `let $1`
statt `let a`, die Dry-Run-Prüfung kann den Schaden also nicht aufdecken.

Fix: Vorlage pro Treffer mit `m.expand(rewrite)` auf das Match-Objekt anwenden
(`new_val = m.expand(rewrite)`), `new_text` als
`pattern.sub(rewrite, text)` über den **ganzen** Text bilden. Zusätzlich: wenn
`rewrite` `$1` enthält und die Pattern-Gruppen nicht dazu passen
(`compiled.groups < max(rückreferenz)`), mit `fmt_err` abbrechen statt schreiben.

---

## K2 — `code_batch_refactor` meldet fehlgeschlagene Writes als `changes_applied: N` — VERIFIZIERT (P1)
Datei: `tools/batch.py:530` (`result["changes_applied"] = changes_applied or total_matches`),
`tools/batch.py:502-507`

Beleg:
```
Verzeichnis 555, Datei 444 (chmod), dry_run=False, Fallback-Pfad:
Log:  WARNING Failed to write /tmp/r7/ro/f.ts: [Errno 13] Permission denied: 'f.ts.bak'
Ausgabe: ✅ Success | files_changed 1 | files_actually_changed 0 |
         changes_applied 3 | backups_created none
Datei danach unverändert: "const a = 1;" (cat geprüft)
```
Der Schreibfehler wird nur als Log-WARNING behandelt (`except (OSError,
UnicodeEncodeError)` → `continue`). `changes_applied` bleibt dadurch 0, und
`changes_applied or total_matches` ersetzt die 0 durch die Trefferzahl. Damit
stehen im gleichen Ergebnis zwei widersprüchliche Felder: `files_actually_changed: 0`
und `changes_applied: 3`, dazu `✅ Success`.

Folge: Ein Agent, der einen Refactor über 400 Dateien fährt, liest „400 changes
applied", obwohl keine einzige Datei geschrieben wurde (read-only Mount,
fehlende Rechte, volles Dateisystem). Er berichtet Erfolg und hört auf.
`backups_created: none` ist der einzige schwache Hinweis.

Fix: `changes_applied` nur aus tatsächlich geschriebenen Änderungen setzen, nie
per `or` auffüllen; Schreibfehler in eine Liste `errors` sammeln und bei
`files_actually_changed < files_changed` mit `fmt_err` (oder mindestens
`status: partial` + `skipped_files`) zurückgeben.

---

## K3 — `code_unused_finder(kinds=["functions"])` behauptet `total_references: 0` für Funktionen, die außerhalb des `max_files`-Fensters aufgerufen werden — VERIFIZIERT (P1)
Datei: `tools/unused.py:497` (`for search_path, search_text in all_texts.items()`),
`tools/unused.py:552-561`

Beleg:
```
/tmp/r7/uf3/a_defs.py:      def important_helper(x): return x + 1
/tmp/r7/uf3/z_callers.py:   import a_defs; def run(v): return a_defs.important_helper(v)

_find_unused_functions('/tmp/r7/uf3', max_files=1)
→ [{"name": "important_helper", "file": ".../a_defs.py", "line": 1,
    "kind": "function", "total_references": 0}]

_find_unused_functions('/tmp/r7/uf3', max_files=0)
→ [{"name": "run", ...}]      # important_helper korrekt als benutzt erkannt
```
`_extract_functions_from_file(...)` baut `all_texts` aus genau der auf
`max_files` gekürzten Dateimenge; `_check_functions_for_unused` sucht
Referenzen ausschließlich in `all_texts`. Funktionen, deren Aufrufer hinter der
Kappungsgrenze liegt, haben deshalb zwangsläufig 0 Referenzen. Das Ergebnis
enthält kein `truncated`, kein `files_scanned`, kein `errors` — nur ein
Log-WARNING.

Folge: Bei Default `max_files=500` auf einem Repo mit 3000 Dateien werden alle
Definitionen aus den ersten 500 Dateien (sortiert, also alphabetisch) gegen
dieselben 500 Dateien geprüft. Jede Funktion, die nur von späteren Dateien
benutzt wird, erscheint als „unused" mit der **positiven Falschaussage**
`total_references: 0`. Ein Agent, der Dead Code entfernt, löscht lebenden Code.
Zusätzlich zählt `_check_functions_for_unused` auch Funktionsaufrufe in
Test-Dateien nicht, wenn diese hinter der Grenze liegen.

Fix: Beim Setzen von `max_files` die Referenzsuche nicht auf das gekürzte Set
beschränken — entweder `all_texts` immer vollständig aufbauen (nur die
*Definitionen* kappen) oder bei `limit_reached` die Funktionen aus dem letzten
gescannten Teil als „unknown" statt „unused" markieren und `truncated: true`
plus `files_scanned`/`files_matched` ins Ergebnis schreiben.

---

## K4 — `code_unused_finder(kinds=["functions"])` ist quadratisch und der `timeout`-Parameter ist tot — VERIFIZIERT (P1)
Datei: `tools/unused.py:497` (Schleife Funktionen × Dateien mit vollständigem Re-Parse),
`tools/unused.py:572` (`timeout: int = 60`), `:596` (`timed_out = False`), `:645` (`if timed_out:`)

Beleg:
```
_find_unused_functions('/tmp/r7/uf2', max_files=150)  → 5.8 s
_find_unused_functions('/tmp/r7/uf2', max_files=300)  → 22.9 s   (Faktor 3.95 bei 2× Dateien)
100 Dateien/500 Funktionen → 2.7 s   (= 50 000 tree-sitter-Parses, ~54 µs/Parse)
```
Pro Funktion wird **jede** Datei neu geparst (`source_bytes = search_text.encode()`;
`parser.parse(...)` in der innersten Schleife). Aufwand = O(Def-Funktionen × Dateien).
Hochgerechnet: Default `max_files=500` ≈ 60-70 s, 1000 Dateien ≈ 4 min,
3000 Dateien ≈ 38 min (Extrapolation aus der gemessenen 4×-Skalierung).

Der Parameter `timeout` wird im gesamten Modul nur deklariert und an
`_find_unused_functions` gar nicht durchgereicht; `timed_out` wird nie auf True
gesetzt, der `if timed_out:`-Zweig bei Zeile 645 ist toter Code. Bei Zeile 616
steht sogar `pass  # limit_reached tracked within sub-functions via log` — die
Kappung wird bewusst nicht gemeldet.

Folge: Ein Agent ruft `code_unused_finder(kinds=["imports","functions"],
timeout=30)` auf, um die Laufzeit zu begrenzen, und blockiert mehrere Minuten.
Der Timeout ist wirkungslos; es gibt keinen Abbruch und keinen Hinweis.
`search_by_error.py:185` zeigt, wie es im selben Repo richtig geht (Prüfung in
der Schleife + `timed_out` im Ergebnis).

Fix: Bäume einmal pro Datei parsen und zwischenspeichern (`{path: tree}`), dann
je Funktion nur noch durch die gecachten Bäume laufen — oder besser einen
einzigen Durchlauf über alle Bäume, der Referenzzähler in einem
`dict[name, count]` sammelt (O(Summe der AST-Knoten) statt O(F × D)).
`timeout` in `_find_unused_functions` durchreichen, dort pro Datei prüfen, bei
Überschreitung `timed_out=True` + `warning` ins Ergebnis.

---

## K5 — `code_duplicates`: der `timeout` deckt nur die Sammelphase, die Ähnlichkeitsprüfung läuft unbegrenzt — VERIFIZIERT (P1)
Datei: `tools/duplicates_extractor.py:361-395` (Timeout nur in `_collect_function_definitions`),
`tools/duplicates_extractor.py:317` (`_detect_duplicate_groups`, kein Timeout)

Beleg:
```
120 Dateien / 360 Funktionen (je 38 Zeilen), code_duplicates_tool(path=…, timeout=5)
→ wall = 116.3 s, total_functions 360, total_duplicate_groups 0, kein Warnfeld

_detect_duplicate_groups direkt:
 n=25   0.426 s (    300 Paare)
 n=50   1.783 s (  1.225 Paare)   ×4.2
 n=100  7.083 s (  4.950 Paare)   ×4.0
 n=200 27.468 s ( 19.900 Paare)   ×3.9   → ~1,4 ms pro Paar, sauber quadratisch
```
Der Timeout wird ausschließlich in der Sammelschleife geprüft. Die
`difflib.SequenceMatcher`-Paarschleife läuft danach ohne jede Zeitkontrolle; der
Parameter `timeout` wird nicht an sie übergeben (Signatur:
`_detect_duplicate_groups(normalized, similarity_threshold)`).

Folge: Bei `max_files=200` (Default) und realistischen 3-4 Funktionen pro Datei
sind es 600-800 Funktionen → 180k-320k Paare → 4-8 Minuten für einen Aufruf, der
mit `timeout=60` abgesichert werden sollte. Der Aufrufer bekommt keinen Hinweis,
dass sein Timeout ignoriert wurde; ein Agent-Timeout killt den Prozess mitten in
der Arbeit. Zusätzlich fehlt im Ergebnis jedes Feld, das eine Kappung durch
`max_files` oder den Sammel-Timeout anzeigt.

Fix: Zeitbudget an `_detect_duplicate_groups` übergeben und in der inneren
Schleife prüfen (`if time.time() - start > deadline: timed_out = True; break`);
Ergebnis um `truncated`, `timed_out`, `functions_compared` erweitern. Paarzahl
vorher begrenzen (z. B. `min(len(singletons), 400)`), da die Ähnlichkeitsprüfung
über Singleton-Funktionen ohnehin nur maximal ein Partnerelement findet (siehe K9).

---

## K6 — Kein Dateigrößen-Limit: 30-MB-Datei erzeugt 1,86 GB RSS und blockiert 12 s — VERIFIZIERT (P1)
Datei: `tools/symbols.py:216-218`, `tools/symbols_extractor.py:258-260`,
`tools/overview.py:276`, `tools/complexity.py:137`, `tools/security.py:419`,
`tools/duplicates_extractor.py:201`, `tools/unused.py:212` — überall `read_bytes()`/`read_text()` ohne `st_size`-Prüfung

Beleg:
```
/tmp/r7/huge.py: 30,5 MB, 400 000 Funktionsdefinitionen
code_symbols_tool(path='/tmp/r7/huge.py', max_results=20)
→ 11.9 s, maxrss 1 861 MB (vorher 30 MB), Ergebnis 7 370 Zeichen, ✅ Success
```
Der RSS-Faktor ist ~62× der Dateigröße (tree-sitter-Baum + Query-Captures +
Symbol-Dicts, die trotz `max_results=20` erst nach vollständiger Extraktion
gekürzt werden). Hochgerechnet auf eine 500-MB-Datei (generierter Bundle, SQL-
Dump, minifiziertes Vendor-JS) sind das ~30 GB — auf diesem Host (62 GB, 12 GB
frei) killt der OOM-Killer den Agent-Prozess ohne Fehlermeldung.

Bemerkenswert: `lsp/tools_handler.py:167-168` hat für `workspace_symbols` genau
diese Schutzschichten (`_WSS_MAX_FILES = 2000`, `_WSS_MAX_FILE_BYTES = 1_000_000`,
`_WSS_TIMEOUT_S`) und prüft sie in der Schleife. Die AST-Werkzeuge haben keine
einzige davon — grep nach `st_size|MAX_FILE|max_bytes` findet außer
`tools_handler.py` nichts.

Folge: Ein `code_symbols`/`code_complexity`/`code_overview` auf ein Verzeichnis
mit einer großen generierten Datei reißt den Prozess mit; der Agent sieht keinen
Fehler, sondern einen Verbindungsabbruch. `code_symbols` liest die Datei zudem
zweimal (`read_bytes().count(b"\n")` bei Zeile 216, dann `read_bytes()` bei 218).

Fix: Einheitliche Helfer `_read_source(path, max_bytes=2_000_000)` mit
`st_size`-Vorprüfung und `fmt_err("file too large …")` bzw. einem
`skipped: [{file, reason}]`-Feld; in Verzeichnisläufen die Datei skipen und
melden statt abzubrechen. Zeilenzahl aus dem bereits gelesenen Puffer ableiten.

---

## K7 — `code_overview(directory)` hat kein Limit: 40 000 Dateien → 120 s und 2,17 MB Ausgabe — VERIFIZIERT (P2)
Datei: `tools/overview.py:256-262` (Rekursion über alle Dateien, keine Kappung),
Schema `CODE_OVERVIEW_SCHEMA` (Zeile 27-57, nur `path`/`depth`/`language`)

Beleg:
```
/tmp/r7/bigtree: 40 200 Dateien (200 × .py in src/, 40 000 × .js unter node_modules/)
code_overview_tool(path='/tmp/r7/bigtree')
→ 120.2 s, Ausgabestring 2 171 888 Zeichen, ✅ Success
```
Die Verzeichnisverzweigung iteriert `for ext in _EXT_TO_LANG` (19 Durchläufe) und
ruft `code_overview_tool` pro Datei auf; es gibt weder `max_files` noch
`max_results` noch eine Ausgabegrenze, und `node_modules`/`.git`/`dist` werden
nicht ausgeschlossen (anders als in `complexity.py:133`, `unused.py:298`,
`_import_graph.py:116`).

Folge: Ein Agent, der sich „einen Überblick" über ein Projekt verschaffen will
(die Schema-Beschreibung sagt „More token-efficient than code_symbols"), bekommt
nach zwei Minuten 2,17 MB Text — das überschreitet jedes Tool-/Kontextlimit und
wird abgeschnitten oder verworfen. In einem echten Next.js-Projekt mit ~200 000
Dateien unter `node_modules` sind es ~10 Minuten und ~10 MB.

Fix: `max_files` (Default 200) und `max_output_chars` (Default ~40 000) in
Schema und Signatur; `_EXCLUDE_DIRS` beim `rglob` prüfen (Muster aus
`_import_graph.py:116` übernehmen); bei Kappung `truncated: true` +
`files_shown`/`files_total` zurückgeben.

---

## K8 — Zeilennummern um die Anzahl der Nicht-ASCII-Zeichen davor verschoben (Byte-Offset auf `str`) — VERIFIZIERT (P2)
Datei: `tools/duplicates_extractor.py:249`, `tools/unused.py:100`, `tools/unused.py:113`, `tools/unused.py:415`

Beleg:
```
/tmp/r7/umlaut.py: Zeile 4 = def äääööö_erste(), Zeile 10 = def zweite()
_collect_function_definitions('/tmp/r7/umlaut.py', …)
→ äääööö_erste → line 4      (richtig)
→ zweite        → line 11    (falsch, tatsächlich 10)

Ursache: start_line = source_text[:def_node.start_byte].count("\n") + 1
source_text ist ein str (dekodiert), def_node.start_byte ein Byte-Offset.
Jeder Umlaut davor (3 Umlaute in "äääööö" + 3 in der Docstring-Zeile) verschiebt
den Schnittpunkt nach hinten; der Fehler wächst monoton mit dem Nicht-ASCII-Anteil.
```
Korrekt machen es die Nachbarmodule: `symbols_extractor.py:53`,
`complexity.py:171`, `metrics.py:127`, `search_by_error.py:236`,
`impact.py:638` nutzen alle `node.start_point[0] + 1`.

Folge: In deutschsprachigen Codebasen (Umlaute in Docstrings/Kommentaren, hier
der Normalfall) zeigen Duplikat- und Unused-Befunde auf die falsche Zeile — umso
stärker, je weiter oben im File Umlaute stehen. Ein Agent springt mit
`code_definition`/`read_file` auf die gemeldete Zeile und landet im falschen
Kontext, ohne dass ein Fehler sichtbar wird.

Fix: Überall `node.start_point[0] + 1` verwenden (bzw.
`source_bytes[:node.start_byte].count(b"\n") + 1`, wenn der Byte-Puffer vorliegt).

---

## K9 — Ähnlichkeitsgruppen werden durch `break` auf Größe 2 gedeckelt — VERIFIZIERT (P2)
Datei: `tools/duplicates_extractor.py:318-323`

Beleg:
```
4 Funktionen, die sich nur im Namen unterscheiden (identischer Rumpf), threshold 0.8:
_detect_duplicate_groups(...) → [{"size": 2, "names": ["f0","f1"]},
                                 {"size": 2, "names": ["f2","f3"]}]
erwartet: eine Gruppe mit size 4
```
Nach dem ersten Treffer wird `break` ausgeführt, `group` kann nie mehr als zwei
Elemente enthalten. Verschärfend: der Exact-Hash (`md5` über den normalisierten
Text, Zeile 279-282) enthält den Funktionsnamen, weil
`_normalize_duplicate_text` nur Strings und Zahlen entfernt — namensgleiche
Rümpfe landen daher nie im Exact-Pfad, sondern immer im gedeckelten
Ähnlichkeitspfad.

Folge: `total_duplicate_groups` ist zu hoch und `duplicates[].size` zu niedrig.
Ein Agent liest „2 Duplikatgruppen à 2 Funktionen" statt „1 Muster an 4 Stellen"
und plant entsprechend falsch (zweimal Refactor statt einmal gemeinsamer Helfer).

Fix: Nach dem ersten Match nicht abbrechen, sondern alle `j > i` mit
`ratio >= threshold` einsammeln (oder Union-Find über die Ähnlichkeitskanten);
den Funktionsnamen aus dem normalisierten Text entfernen, damit namensgleiche
Rümpfe in den Exact-Pfad fallen.

---

## K10 — Symlink-Dateien werden als Duplikat ihrer selbst gemeldet — VERIFIZIERT (P2)
Datei: `tools/duplicates_extractor.py:178` (`root.rglob(f"*{ext}")`),
analog `tools/unused.py:291`, `tools/complexity.py:132`

Beleg:
```
/tmp/r7/symtest/a/x.py                 (echte Datei)
/tmp/r7/symtest/x_copy.py → a/x.py     (Symlink auf dieselbe Datei)

code_duplicates_tool(path='/tmp/r7/symtest', min_lines=1)
→ total_functions 2, total_duplicate_groups 1,
  duplicates: [{"size": 2, "functions": [{"name":"x","file":"…/a/x.py","line":1},
                                        {"name":"x","file":"…/x_copy.py","line":1}]}]
```
`Path.rglob` steigt nicht in symlinkte *Verzeichnisse* ab (gut), listet aber
symlinkte *Dateien* als eigenständige Treffer. Es gibt keine Deduplizierung über
`st_dev`/`st_ino` oder `Path.resolve()`.

Folge: Repos mit verlinkten Vendor-/Shared-Dateien bekommen Phantom-Duplikate
und doppelt gezählte `total_functions`; `code_unused_finder` und
`code_complexity` zählen dieselbe Funktion zweimal.

Fix: Beim Sammeln `f.resolve()` als Schlüssel in ein `set` legen (oder
`os.stat`-`(st_dev, st_ino)`), Symlinks auf bereits gesehene Ziele überspringen.

---

## K11 — Nicht-UTF-8-Dateien liefern stumm abgeschnittene Symbolnamen aus, mit ✅ Success — VERIFIZIERT (P2)
Datei: `tools/symbols_extractor.py:68` (Namensdekodierung mit `errors="replace"`),
`tools/symbols.py:218`

Beleg:
```
/tmp/r7/legacy.js (latin-1): function grüße() { … }   function zweite() { … }
code_symbols_tool(path='/tmp/r7/legacy.js')
→ ✅ Success, symbol_count 2
  [{'name': 'gr', 'kind': 'function', 'line': 1,
    'signature': 'function gr\ufffd\ufffde() {\n  return 1;'}, …]

analog /tmp/r7/win1252.py: name 'gr' statt 'grüße'
```
tree-sitter arbeitet auf Bytes; 0xFC/0xDF sind keine Identifier-Zeichen, der
Identifier-Knoten endet deshalb vor dem Umlaut. Der Name wird als `'gr'`
zurückgegeben, die Signatur quittiert die kaputten Bytes mit
Ersatzzeichen. Es gibt keine Encoding-Erkennung und keinen Hinweis
(`encoding`/`warning`) im Ergebnis.

Folge: Ein Agent, der `code_references(name='grüße')` oder
`code_definition(symbol='gr')` aufruft, bekommt entweder nichts oder
Falschtreffer auf jedes andere Symbol, das mit `gr` beginnt. Die Datei gilt als
fehlerfrei analysiert. Betroffen sind alte PHP-/JS-/Ruby-Bestände mit
latin-1/cp1252 — genau die Bestände, für die man ein Code-Intel-Tool aufruft.

Fix: Beim Lesen die Dekodierung prüfen (`source_bytes.decode("utf-8")` in
`try`, bei `UnicodeDecodeError` einmal `cp1252`/`latin-1` versuchen und **den
Puffer für tree-sitter neu enkodieren**), sonst die Datei mit
`skipped: [{file, reason: "non-utf8"}]` melden. `security._read_file_content`
(Zeile 415-421) hat den latin-1-Fallback bereits — er fehlt nur im AST-Pfad.

---

## Geprüft und unauffällig

- **`search_by_error`-Timeout**: korrekt umgesetzt — Prüfung in der Schleife
  (`tools/search_by_error.py:185`) und `timed_out` im Ergebnis (`:265`). Taugt
  als Referenzmuster für K4/K5.
- **`code_search`**: `max_results` (Default 50) wird durchgesetzt und als
  `truncated` gemeldet (`tools/search_extractor.py:215`). Nur die Dateigröße ist
  unbegrenzt (Teil von K6).
- **Symbol-Cache**: `_SYMBOL_CACHE` ist ein `OrderedDict` mit LRU-Eviction bei
  2000 Einträgen (`tools/base.py:138-141`); 2005 Einfügungen ohne Exception
  geprüft. Kein Leck.
- **`ImportGraph`**: schließt `node_modules`/`.git`/`dist`/… aus
  (`_import_graph.py:116`) und respektiert `depth`.
- **`Path.rglob` und Symlink-Verzeichnisse**: steigt nicht in symlinkte
  Verzeichnisse ab (Python 3.13.5 geprüft) — keine Endlosrekursion, kein
  Doppelzählen über Verzeichnis-Symlinks (nur über Datei-Symlinks, siehe K10).
- **Minifizierte Einzelzeile**: 3,6 MB JavaScript in *einer* Zeile →
  `code_symbols` 1,7 s / 304 MB RSS, 5 Symbole korrekt. Lange Zeilen allein sind
  kein Problem; das Problem ist die Dateigröße (K6).
- **NUL-Bytes / Syntaxfehler**: tree-sitter erholt sich, `code_symbols` liefert
  Symbole aus fehlerhaften Dateien. `root_node.has_error` wird nirgends geprüft
  (grep nach `has_error` findet nur `_ERROR_QUERIES`-Treffer) — das ist bewusst
  tolerant, aber es gibt kein Feld, das „Parse mit Fehlern" signalisiert. Kein
  eigener Befund, weil die gelieferten Symbole in den Proben korrekt waren.
- **`code_complexity(directory=True)`**: 3000 Dateien → 7,2 s. Schließt
  `node_modules` aus, keine Kappung nötig bei dieser Größenordnung.
- **`_fallback_scan` Zeilennummern**: 20 000 Treffer in 1 MB → 3,2 s
  (`text[:m.start()].count("\n")` pro Treffer, quadratisch in Textlänge ×
  Trefferzahl). Bei realistischen Dateigrößen unkritisch, nur bei
  generierten/minifizierten Dateien spürbar.
- **`code_pr_impact` Test-Suche**: `root.rglob("*test*")` läuft pro geänderter
  Funktion (kein Cache), gemessen 0,04 s pro Lauf auf 40 000 Dateien → 1,8 s bei
  50 Funktionen. Kein Performance-Befund. (Der Substring-Vergleich
  `func["name"] in content` erzeugt Falsch-Positive — z. B. `run` in `runner` —
  das ist ein Korrektheits-, kein Performance-Thema und hier nicht priorisiert.)
- **Encoding-Fallback in `security.py`**: `_read_file_content` (UTF-8 →
  latin-1 → `None`) funktioniert; nicht lesbare Dateien werden allerdings still
  übersprungen und `files_scanned` zählt nur die erfolgreichen — kein
  `files_matched`, also nicht unterscheidbar von „nichts gefunden". Grenzfall zu
  K6/K11, hier nicht als eigener Befund geführt, weil `files_scanned` im
  Ergebnis sichtbar ist und bei einem echten Scan deutlich unter der
  Dateizahl liegt.
