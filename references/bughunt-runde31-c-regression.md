# Bug-Hunt Runde 31 — Probe C: Rueckfallpfade der R30-Fixwelle

**Projekt** `code_intel` 0.6.88, Commit `a75fcdf`, Arbeitsbaum clean (vor dieser Datei).
**Frage** Nicht die Erfolgsfaelle der R30-Fixes, sondern die Grenzfaelle, die jeder Fix offenlaesst.
**Harness** Jede Probe im Frischprozess, nie ueber den Tool-Dispatcher:

```bash
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins \
    HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <script>
```

Erste Ausgabezeile jedes Probes: `RESOLVED /home/jo/dev/plugins/code_intel/__init__.py` (Python 3.13.5),
d. h. gemessen wurde der Repo-Stand, nicht die installierte Kopie unter `~/.hermes/plugins`.
Fixtures und Skripte: `/home/jo/.hermes/cache/scratch/r31/c-probe/` (`c1_completion.py`,
`c2_cache.py`, `c2c_window.py`, `c3b_h3.py`, `c3f_both.py`, `c4_walk.py`, `c4b_ops.py`,
`c4e_boundary2.py`, `c5_primpact.py`, `c5b_ctrl.py`). Umgebung: ext4, mtime-Granularitaet ≈ 4 ms.

## Uebersicht

| Hypothese | Fall | Messwert | Urteil |
|---|---|---|---|
| H1 `character=0` wird still zu 1 | `character=0` | payload `character=1`, `character_defaulted=false`; LSP-Aufruf `(line=2, char=0)` — identisch zu `character=1` | **BEFUND C-01** |
| H1 | `character=None` | payload `character=1`, `character_defaulted=true` | OK |
| H1 | `character` weggelassen | payload `character=1`, `character_defaulted=true` | OK |
| H1 | `character=2` (Kontrolle) | payload `character=2`, LSP `(2, 1)` | OK |
| H1 | Doku vs. Verhalten | Schema sagt „1-based column (auto-detected if omitted)"; es gibt keine Auto-Erkennung, nur Spalte 1 | **BEFUND C-01** (Nebenbefund) |
| H2 Cache-Gleichstand | normaler Write, andere Laenge | `fresh=true`, `2 → 3` Zeilen | OK |
| H2 | gleiche Laenge, mtime per `os.utime` zurueckgesetzt | `fresh=false`, liefert alten Inhalt (`return AA`) | Grenze (dokumentiert) |
| H2 | gleiche Laenge, **ohne** utime, Write im selben Uhr-Tick | `fresh=false`, liefert alten Inhalt — Stamp `(mtime_ns, size)` identisch | Grenze (≤ 3 ms) |
| H2 | gleiche Laenge, Write 3 ms spaeter | `fresh=true` (Stamp wechselt) | OK |
| H2 | nur `touch`, Inhalt gleich | Inhalt identisch | OK |
| H2 | Datei zwischen zwei Aufrufen geloescht | `FileNotFoundError` (Aufrufer faengt sie) | OK/Grenze |
| H3 Text-Fallback-Filter | (a) echter Aufruf `target(1)` | akzeptiert | OK |
| H3 | (b) Zuweisung `x = target` | akzeptiert (wegen `"=" in stripped`) — **kein Aufruf** | **BEFUND C-02** |
| H3 | (c) Kommentar `# target(x) ist alt` | im reinen Textpfad akzeptiert (wegen `"("`) | **BEFUND C-02** |
| H3 | (d) mehrzeilige `def target(\n a,\n):` | nur Zeile 1 gefunden, via `startswith("def ")` verworfen; Folgezeilen erscheinen gar nicht | OK |
| H3 | (e) zwei Aufrufe in einer Zeile `run(target(3), target(4))` | Textpfad: 1 Eintrag (Zeilen-, nicht Aufruf-Granularitaet); LSP-Pfad: 2 Eintraege | Grenze |
| H3 | f-string `print(f'{target}')` | akzeptiert (wegen `"("`), LSP-Pfad: 2 von 6 Eintraegen falsch | **BEFUND C-02** |
| H4 `walk_files`-Finalizer | (a) vollstaendig | `files=8, truncated=false, reason=null` | OK |
| H4 | (b) `max_files=3` | `files=3, reason=max_files, truncated=true` | OK |
| H4 | (c) Konsument bricht inline per `break` | `break` schliesst den Generator (CPython-Refcount): `stats={"files":2,"truncated":false}` — gefuellt | OK |
| H4 | (c2) Generator wird in einer Variablen gehalten | `stats={}` bis `del` + GC; kein Produktions-Codepfad haelt die Referenz | Grenze |
| H4 | (d) `max_depth=0` | `depth_limited=1, reason=depth, truncated=true`; op-level `scan_reason=depth` | OK |
| H4 | (f) Endung passt nie | `files=0, truncated=false` | OK |
| H4 | (g) Wurzel existiert nicht | `files=0, truncated=false` (stiller Leerlauf; Aufrufer pruefen den Pfad vorher) | Grenze |
| H4 | exakte Grenze: 8 Dateien, `max_files=8`, Rest-Verzeichnis ohne Treffer | `yielded=8` (alle!), trotzdem `reason=max_files, truncated=true`; `max_files=9` → `false` | **BEFUND C-03** |
| H5 Pr-Impact-Doppelzaehlung | 2 geaenderte Funktionen in `a.py`, 1 importierende Datei | `transitive_importers=2` (Wahrheit: 1), `direct_callers=2` (Wahrheit: 1 Aufrufstelle) | **BEFUND C-04** |
| H5 | nur `alpha` geaendert (Kontrolle) | `changed_functions=[alpha, beta]`, `transitive_importers=2` — unveraendertes `beta` wird mitgezaehlt | **BEFUND C-04** |
| H5 | Ground Truth `ImportGraph` | `analyze_blast_radius(a.py).total == 1` (`levels={1:[b.py]}`) | Kontrolle |
| H6 `scan_truncated`-Nachlauf | 3 Dateien, Walk vollstaendig, Parsing 3×2,1 s | `files_scanned=3, match_count=3, scan_truncated=true, reason=time_budget`, Hint „nicht alle Unterbaeume wurden geprueft" | **BEFUND C-05** |
| H6 | gleiche Fixture, ohne Verzoegerung (Kontrolle) | `files_scanned=3, match_count=3, scan_truncated=false, reason=null` | Kontrolle |
| H6 | flacher Baum, 8 Dateien | `files_scanned=8, scan_truncated=false` | OK |
| H6 | 15-fach verschachtelt (`max_depth=12`) | `scan_truncated=true, reason=depth` | OK |

Ergebnis: **32 Einzelmessungen, 5 Befunde (1× P2, 4× P3)**, 4 R30-Fixes halten im Regelfall.

---

## BEFUND C-01 — `completion`: explizite Spalte 0 wird als Default getarnt (P3, Regression zu R30-08)

`lsp/extra/completion.py:66` `lsp_char = (character or 0) - 1`, `:98` `int(character) if character else 1`,
`:99` `"character_defaulted": character is None`, `:116` Schema „1-based column (auto-detected if omitted)".

Messung (`c1_completion.py`, Fake-Bridge protokolliert die LSP-Position):

| Eingabe | LSP-Aufruf | Payload `character` | `character_defaulted` |
|---|---|---|---|
| `character=0` | `(line=2, char=0)` | 1 | **false** |
| `character=None` | `(line=2, char=0)` | 1 | true |
| weggelassen | `(line=2, char=0)` | 1 | true |
| `character=1` | `(line=2, char=0)` | 1 | false |
| `character=2` | `(line=2, char=1)` | 2 | false |

`character=0` und `character=1` sind ununterscheidbar: derselbe LSP-Aufruf, derselbe Payload — und
`character_defaulted=false` behauptet, 0 sei ein gueltiger, unveraenderter Wert. Der Aufrufer (der
Agent, der Spalten 0..n durchprobiert) sieht zweimal „Spalte 1" und kann die Dopplung nicht erkennen.
Zweiter Teil: das Schema verspricht „auto-detected if omitted"; `completion` ruft
`_auto_detect_identifier_column` nirgends auf — es wird hart Spalte 1 benutzt. Bei einem Bezeichner ab
Spalte 8 liefert der Default also Completions an der falschen Stelle (im Gegensatz zu
`_fallback_reference_callers`, `lsp/call_hierarchy.py:118`, das die Spalte tatsaechlich raet).

**Root-Cause** `if character else` / `or 0` behandeln 0 als „nicht gesetzt"; `character_defaulted`
prueft nur `is None` und widerspricht damit dem Wert, der tatsaechlich benutzt wurde.

**Fix-Skizze** `character is None` als einzigen Default-Trigger nehmen, 0 nicht schlucken:
`ch = int(character) if character is not None else None`; wenn `ch is not None and ch < 1` →
`fmt_err("character is 1-based; 0 is not a valid column")`; `lsp_char = (ch - 1) if ch else 0`;
`"character_defaulted": ch is None`. Schema-Text auf „defaults to 1 (start of line)" korrigieren oder
die Auto-Erkennung wirklich aufrufen.

---

## BEFUND C-02 — `callers`: Filter testet Zeichen, nicht Aufrufe (P2, Rueckfallpfad von R30-03)

`lsp/call_hierarchy.py:93` (Textpfad) und `:152` (LSP-Pfad), identisches Praedikat:
`if "(" in stripped or "=" in stripped or "return" in stripped`.

Reiner Textpfad (`c3b_h3.py`, ohne Language-Server, `_find_workspace_root` → Fixture-Wurzel):
von 5 akzeptierten Zeilen in `use.py` sind **3 keine Aufrufe** —

```
line 3  | target(1)                  echt
line 4  | x = target                 Zuweisung   → FP (wegen "=")
line 5  | # target(x) ist alt        Kommentar   → FP (wegen "(")
line 6  | s = "target(2)"            String      → FP (wegen "(")
line 7  | r = run(target(3), ...)    echt
```

LSP-Pfad, gleiche Fixture mit `pylsp` (`c3f_both.py`): 6 Eintraege, davon
`line 4 x = target` und `line 10 print(f'{target}')` falsch → **2 von 6 (33 %)**. Der Kommentar faellt
hier nur heraus, weil `pylsp` ihn nicht als Referenz meldet, nicht wegen des Filters. Der `callers`-
Payload traegt kein `warning`-Feld (anders als `code_references`), der Agent sieht also eine
selbstsichere Liste. Ein Rename-/Refactor-Vorlauf, der sich auf `callers` stuetzt, fasst danach
Zuweisungsziele und f-Strings als Aufrufstellen an.

**Root-Cause** `in`-Tests auf dem Zeilentext: `=` kommt in jeder Zuweisung vor, `(` in jedem
Funktionsaufruf *und* in Kommentaren/Strings/f-Strings. Kein Bezug zum identifizierten Symbol.

**Fix-Skizze** Zeile durch tree-sitter/`ast` parsen (Sprache ist bekannt) und nur Knoten
`call`/`call_expression` akzeptieren, deren `function`-Kind den Bezeichner traegt; Fallback ohne
Parser: Praedikat auf `re.search(rf"(?<![\w.]){re.escape(name)}\s*\(", stripped)` **und** Zeile nicht in
Kommentar/String (einfacher `#`-Prefix-Check plus Quote-Balance). Bei Verbleib der Heuristik mindestens
`"evidenz": "text"` + `warning` in den `callers`-Payload.

---

## BEFUND C-03 — `walk_files`: „truncated" bei exakt erreichter Dateizahl (P3)

`tools/path_hints.py:66-68` (und identisch `:79-81`) pruefen `produced >= max_files` am
Schleifenkopf, bevor feststeht, ob ueberhaupt noch Treffer folgen.

Messung (`c4e_boundary2.py`): Wurzel mit 8 `.py`-Dateien in `a_files/` und einem trefferfreien
`z_only_md/`. Scandir-Reihenfolge `[z_only_md, a_files]`:

| `max_files` | geliefert | `reason` | `truncated` |
|---|---|---|---|
| 7 | 7 | max_files | true (korrekt) |
| **8** | **8 (alle)** | **max_files** | **true (falsch)** |
| 9 | 8 | null | false |

Alle vorhandenen Treffer wurden geliefert, trotzdem meldet der Scan „unvollstaendig". Ueber den Op
wirkt das als `scan_truncated: true` + `scan_hint` („nicht alle Unterbaeume wurden geprueft"), ohne
dass etwas fehlt. Betroffen ist der Randfall „Dateizahl == Budget" (`_DIR_SCAN_MAX_FILES = 3000`,
`_identifier_search` 5000); bei jedem echten Cut bleibt das Signal korrekt.

**Root-Cause** Budget-Pruefung vor dem `stack.pop()`, also ohne Wissen, ob der Rest Treffer enthaelt.

**Fix-Skizze** `reason="max_files"` erst setzen, wenn der Generator tatsaechlich noch einen weiteren
Treffer liefern wuerde: Treffer um einen Schritt puffern (`pending = next(inner, None)`) und beim
Abbruch nur dann `max_files` melden, wenn `pending is not None`; alternativ beim `return` pruefen, ob
im restlichen `stack` (rekursiv) noch eine passende Datei liegt.

---

## BEFUND C-04 — `code_pr_impact`: Importeure werden je Funktion summiert (P3, Rueckfallpfad von R30-01)

`tools/impact.py:602-611` ruft `g.analyze_blast_radius(abs_path, depth=2)` **pro Funktion** der
geaenderten Datei auf und addiert `tr.get("total")` in `total_blast["transitive"]` (`:607`).
`:618` setzt `total_blast["direct"] = len(changed_functions)`. `:601` benutzt
`_find_functions_in_file`, das **alle** Funktionen der Datei liefert — nicht die geaenderten.

Fixture (`c5_primpact.py`): `a.py` mit `alpha`, `beta`; `b.py` importiert beide und ruft sie auf.
`git diff main` zeigt nur `a.py`.

| Fall | `blast_radius` | `changed_functions` | Wahrheit |
|---|---|---|---|
| `alpha` + `beta` geaendert | `{"direct_callers": 2, "transitive_importers": 2}` | `[(alpha,1), (beta,1)]` | 1 Datei, 1 Aufrufstelle |
| nur `alpha` geaendert (Kontrolle) | `{"direct_callers": 2, "transitive_importers": 2}` | `[(alpha,1), (beta,1)]` | 1 Datei, 1 Aufrufstelle |
| `ImportGraph.analyze_blast_radius(a.py)` | — | — | `{"total": 1, "levels": {1: [b.py]}}` |

Zwei Defekte in einem Feld: (1) derselbe Datei-Importeur wird pro Funktion einmal gezaehlt
(2 statt 1); (2) eine unveraenderte Funktion (`beta`) erscheint als geaendert, was `test_gaps`,
`direct_callers` und die Empfehlung mitskalieren laesst. `code_blast_radius` (R30-01) ist korrekt,
`code_pr_impact` ist der nicht mitgefixte Zwilling — dieselbe Zahl bedeutet an zwei Ops etwas anderes.

**Root-Cause** Aggregation auf Funktions- statt Dateiebene, ohne Dedupe; „changed functions" aus dem
Datei-AST statt aus den Diff-Hunks.

**Fix-Skizze** `importers: set[str] = set()` ausserhalb der Funktionsschleife,
`importers |= set(tr.get("levels", {}).get(1, []))`, `total_blast["transitive"] = len(importers)`.
`changed_functions` aus den `+`-Hunks des Diffs ableiten (Zeilennummern gegen `_find_functions_in_file`
schneiden) und `direct_callers` aus `tr` statt aus `len(changed_functions)` setzen; Feldname sonst
`functions_changed`.

---

## BEFUND C-05 — `scan_truncated` durch Nachlaufzeit statt durch Abbruch (P3)

`tools/search_extractor.py:426-433`:
`scan_truncated = bool(scan_stats.get("truncated") or walked >= _DIR_SCAN_MAX_FILES or (time.monotonic() - scan_start) >= _DIR_SCAN_TIME_S)`.
Der dritte Term misst die Gesamtlaufzeit des Op — inklusive Parsing —, nicht den Walk.

Messung (`c4b_ops.py`): flaches Verzeichnis mit 3 `.py`, `query="(call) @c"`;
`_search_single_file` durch eine Variante mit `time.sleep(2.1)` ersetzt (realistisch: wenige grosse
Dateien auf langsamem FS).

| Lauf | Laufzeit | `files_scanned` | `match_count` | `scan_truncated` | `scan_reason` |
|---|---|---|---|---|---|
| mit Verzoegerung | 6,3 s | 3 | 3 | **true** | **time_budget** |
| ohne Verzoegerung | 0,0 s | 3 | 3 | false | null |

Identisches Ergebnis-Set, aber der eine Lauf behauptet „Scan unvollstaendig (Grund: time_budget) —
nicht alle Unterbaeume wurden geprueft". Der Walk war vollstaendig (`walk_files(stats=...)` meldet
`truncated=false`); das Zeitbudget wurde beim Parsen verbraucht, nicht beim Suchen. Ein Agent, der
`scan_truncated` respektiert, verwirft oder wiederholt hier ein vollstaendiges Ergebnis — und die
Ursache ist nicht behebbar (kein Parameter macht den Scan schneller).

**Root-Cause** Zeitbudget des Walks (`time_budget_s`, im Generator gemessen) und Laufzeit des Op
werden vermischt; der `or`-Term ueberschreibt das Urteil des Generators.

**Fix-Skizze** Nur `scan_stats` entscheiden lassen:

```python
scan_truncated = bool(scan_stats.get("truncated") or walked >= _DIR_SCAN_MAX_FILES)
```

und fuer den Abbruch am Treffer-Deckel (`remaining <= 0`) bei Bedarf ein eigenes Feld
`scan_stopped: "match_limit"` setzen, statt `time_budget` zu behaupten. Falls die Gesamtlaufzeit
gemeldet werden soll: `elapsed_s` als Zahl, ohne Truncation-Semantik.

---

## WIDERLEGT

| Behauptung / R30-Item | Gegenprobe | Ergebnis |
|---|---|---|
| H2 „normales Schreiben ist fresh" (R30-02) | `a.py` neu schreiben, zweiter `_cached_read_lines` im selben Prozess | **haelt**: `fresh=true`, 2 → 3 Zeilen, neuer Text |
| H4 (c) „`break` laesst `stats` leer" | Produktionsform `for p in walk_files(..., stats=s): break` | **widerlegt**: `break` schliesst den Generator (Refcount), `stats={"files":2,"truncated":false}` ist gefuellt. Leer bleibt es nur, wenn der Aufrufer die Generator-Referenz haelt — kein Codepfad tut das (alle drei Produktionsaufrufer nutzen die Inline-Form) |
| H3 (d) „mehrzeilige def-Signatur erzeugt False Positives" | `def target(\n a,\n):` in der Fixture | **widerlegt**: nur Zeile 1 matcht, `startswith("def ")` verwirft sie; Folgezeilen enthalten den Bezeichner nicht |
| H3 „`_find_workspace_root` greift auf `/home/jo` und liefert Fremdprojekte" | `c3c_root.py`, `c3d_rg.py` | **widerlegt**: Wurzel war `/home/jo/.hermes/cache/scratch` (stray `package.json`), `rg` liefert 1152 Treffer, **0** davon ausserhalb der Wurzel. Die „Fremdpfade" im ersten Lauf waren Zeilentexte, keine Pfade |
| R30-04 Depth-Cut-Signal | `max_depth=0` bzw. 15-fach verschachtelt | **haelt**: `reason=depth`, `depth_limited=1`, op-level `scan_reason=depth` |
| R30-01 `blast_radius.transitive_importers` | `code_blast_radius`-Feldnamen + `unit/method/hint` | **haelt** (C-04 betrifft nur `code_pr_impact`) |
| R30-06 `_directory_error` | Datei statt Verzeichnis an `hot_paths`/`cycle_detector`/`dependency_graph` | haelt (nur gelesen, nicht neu gemessen — kein Rueckfall im Diff sichtbar) |

## Grenzen (kein Befund, dokumentiert)

- **H2**: gleiche Laenge **und** Write innerhalb desselben Uhr-Ticks (Granularitaet dieses ext4 ≈ 4 ms;
  gemessen: 0–2 ms → Stamp identisch, 3 ms → neuer Stamp) liefert alten Inhalt, auch **ohne**
  `os.utime`. Der R30-02-Test prueft nur „andere Laenge" und „utime +10 s", deckt das Fenster also
  nicht ab. Praxisrisiko klein (zwei Schreibvorgaenge < 4 ms auseinander), Fix waere `st_ctime_ns`
  (gleiche Granularitaet, hilft nicht) oder ein TTL/Content-Hash fuer kleine Dateien.
- **H4 (c2)**: `stats` wird erst beim Schliessen des Generators gefuellt; ein Aufrufer, der den
  Generator aufbewahrt (`it = walk_files(...); next(it)`), sieht `{}` und damit `scan_truncated=false`.
  Heute kein solcher Aufrufer.
- **H4 (g)**: nicht existierende Wurzel → `files=0, truncated=false` (kein Signal). Aufrufer pruefen
  `exists()` vorher, deshalb nicht als Befund gefuehrt.
- **H3 (e)**: im reinen Textpfad ein Eintrag pro Zeile, nicht pro Aufruf (`column: null`), zwei
  Aufrufe in einer Zeile kollabieren zu einem Eintrag.
- **H6**: nicht ueber echtes Zeitverhalten erzwungen, sondern durch Verzoegerung in
  `_search_single_file` (gleiche Codestrecke, gleicher Zaehler); ein Uhr-Shim waere der ungenauere
  Weg gewesen, weil `walk_files` dasselbe `time`-Modul benutzt.
