# Bughunt Runde 30 — code_intel

Datum: 2026-12-05 · Basis `fb5d7bd` (0.6.87) · Werkstatt `/home/jo/dev/plugins/code_intel`
· Hunt-Session `e3239674-49b` · 8 Befunde (4×P2, 4×P3)

## Messebene

| Probe | Ergebnis |
|---|---|
| Baseline-Suite (Dev-venv, `TMPDIR=/dev/shm`, `env -u PYTHONPATH`) | **4446 passed, 41 skipped** in 111 s |
| Screening `scripts/debug_all_ops.py --mode both` (70 Ops) | 68 ok, 2 error, 1 semantisch auffaellig |
| Ground-Truth-Fixture (py/go/ts, pyproject + `.git`) | 20 Faelle, 4 echte Abweichungen (nach Harness-Korrektur) |
| Staleness (Edit zwischen zwei Aufrufen, gleicher Prozess) | stale bei `callers`, frisch bei `graph_query`/`hot_paths` |

### Harness-Lehre (wichtig fuer die naechste Runde)

Erster Durchlauf meldete 15/18 „broken“ — alle falsch. Zwei Fehler im eigenen Harness:

1. **Panel-Text statt JSON.** `fmt_ok` liefert im Default-Modus eine Rich-Tabelle; ein
   Namens-Parser darauf findet nichts. Richtig ist `code_intel._fmt.set_output_mode("json")`
   vor dem Handler-Aufruf (der Agenten-Pfad setzt denselben Modus).
2. **`names()` war zu eng.** `callers` liefert `{file,line,column,text}` — keine
   Symbolnamen. Ein Set-Vergleich gegen `{mid, top}` kann nur scheitern. Bewertet wird
   jetzt ueber `caller_count` + Trefferzeilen.

Ohne diese Korrektur waeren vier falsche P1 in den Report gewandert.

## Befunde

### R30-01 — `blast_radius.transitive_callers` sind Datei-Importeure (P2)

`tools/impact.py:317-328` fuellt `transitive_callers` aus
`ImportGraph(target.parent).analyze_blast_radius(target)`. Das ist laut Docstring
(`_import_graph.py:771`) „transitive Importeure **einer Datei**“ — Ebenen sind
Dateipfade, `count` zaehlt Dateien, waehrend `direct_callers` daneben Funktionen
zaehlt. In einer Datei ohne Importeure bleibt `count` 0, obwohl eine Aufrufkette
existiert (`leaf <- mid <- top`). `recommendation: "Untested transitive callers"`
verstaerkt die falsche Lesart.

Live-Beleg (`_read_file_safe`): `transitive_callers.count = 9`, `levels` = 9 Dateipfade
(`call_hierarchy.py`, `tools_core.py`, …), keine einzige Funktion.

### R30-02 — `_cached_read_lines` ist mtime-blind (P2)

`lsp/bridge/server.py:181-216`: TTL 30 s, Schluessel nur der Pfad. Nach einer
Datei-Aenderung liefern `definition`/`references`/`callers`/`diagnostics` bis zu 30 s
lang den alten Inhalt, `status: ok`, ohne Warnung. Docstring behauptet noch „TTL 5s,
max 10 files“.

Beleg: `b.py` mit `return target(x)`, dann geleert, `c.py` mit Aufruf angelegt.
`callers` nennt weiterhin `b.py` mit dem alten Zeilentext; ein **Frischprozess** auf
demselben Dateistand nennt korrekt `c.py`.

Der Fall trifft den Normalbetrieb: Agent aendert Datei (`code_edit`, `patch`), fragt
danach Struktur ab — genau im 30-s-Fenster.

**Vorgeschichte:** R7 hatte denselben Cache geprueft und als wirkungslos verworfen
(„null Produktionsaufrufer (nur Tests)“, `references/runde7-state.md:234`). Das war
falsch — es gibt vier Produktionsaufrufer (`heuristics.py:65`, `heuristics.py:152`,
`call_hierarchy.py:90`, `tools_core.py:191`). Der Befund war also seit R7 bekannt und
nur falsch entlastet.

### R30-03 — `callers` ohne Language-Server ist blind (P2)

`lsp/call_hierarchy.py:54-76`: `_fallback_reference_callers` nutzt ausschliesslich
`bridge.find_references`. Ist keine Bridge initialisiert, ist `locations` leer und die
Funktion gibt `[]` zurueck — der Text-Fallback von `code_references_tool`
(`method: fallback_text`) wird nie erreicht.

Live-Beleg, dieselbe Datei: `code_lsp references` → `reference_count: 3` (Treffer in
`b.py`, darunter der echte Aufruf), `code_graph callers` → `[]` mit
„Could not identify call sites via LSP/AST. Use code_references for raw usages.“ —
der Hinweis nennt genau das Werkzeug, das die Stellen findet.

### R30-04 — Depth-Cut im Verzeichnis-Scan wird nicht gemeldet (P2)

`tools/path_hints.py:59-60`: `depth > max_depth` beendet den Walk ohne Signal;
`_code_search_directory` setzt `scan_truncated` nur bei Datei-/Zeitbudget. Ein Baum mit
14 Ebenen und einer Trefferdatei in Ebene 14 ergibt `match_count: 0`,
`scan_truncated: false` — ein stilles falsches Negativ, obwohl R29-06 genau diese
Klasse („Budget muss sichtbar sein“) adressiert hat.

### R30-05 — `unused_finder` labelt Klassen als `kind: "function"` (P3)

`tools/unused.py` (functions-Zweig): `class Child(Base)` erscheint als
`{"name": "Child", "kind": "function", "line": 21}`. Konsumenten filtern nach `kind`
und behandeln eine Klasse als Funktion.

### R30-06 — `cycle_detector` meldet „Directory not found“ fuer eine Datei (P3)

`path=<fixture>/cycle.py` existiert; Antwort:
`status: error, error: "Directory not found: …/cycle.py"`. Die Op braucht ein
Verzeichnis, die Meldung behauptet aber, der Pfad existiere nicht.

### R30-07 — `implementations`-Fehlertext nennt „caller analysis“ (P3)

`code_lsp op=implementations` endet mit
`"Failed to resolve references for caller analysis"` (Screening, beide Ebenen).
Falsche Zuordnung, schickt den Agenten auf die falsche Spur.

### R30-08 — `completion` liefert `character: null` (P3)

Erfolgsfall enthaelt `"character": null` (`semantic_check`: „None-Felder: character“).
Ein null-Feld im ok-Payload ist von „nicht ermittelt“ nicht zu unterscheiden.

## Verworfene Kandidaten (geprueft, kein Befund)

| Kandidat | Gegenbeleg |
|---|---|
| `callers` findet Same-File-Aufrufe nicht | tut es: `leaf` → Zeilen 9/13, `_read_file_safe` → 2 Treffer, Go-Fixture → 1 |
| `unused_finder` findet keinen toten Code | Default ist `kinds=["imports"]`; mit `kinds=["functions"]` findet es `unused_helper`, `top`, `caller` korrekt |
| `duplicates` verschweigt den 60-s-Abbruch | Payload traegt `timed_out: true`, `warning`, `truncated` und `max_files_reached` |
| `linked_editing` error | Fixture-Zeile hat keine Linked-Editing-Ranges — erwartbar |
| `impact` ohne `status`-Feld | Vertrag der Op liefert `risk_level`/`reference_count`; Screening klassifiziert nur JSON-Envelopes mit `status` |

## Naechster Schritt

Fixwelle in dieser Reihenfolge (Nutzlast zuerst):

1. R30-03 Text-Fallback in `_fallback_reference_callers` (auch `impact`/`blast_radius`
   nutzen den Pfad).
2. R30-02 Cache-Invalidierung ueber `(mtime_ns, size)`; Docstring nachziehen.
3. R30-01 `transitive_callers` auf Aufrufkette umstellen, Import-Ebene separat als
   `importers` ausgeben.
4. R30-04 `scan_truncated`/`scan_hint` auch beim Depth-Cut.
5. R30-05…08 Einzeiler mit Regressionstests.

## Fixwelle (erledigt, 0.6.88)

| Befund | Fix | Regressionstest |
|---|---|---|
| R30-01 | `transitive_importers` (unit/method/hint), `pr_impact` gleich | `TestBlastRadiusImporters` (1) |
| R30-02 | Cache-Stamp `(mtime_ns, size)` | `TestReadCacheFreshness` (2) |
| R30-03 | `_callers_from_text_references` | `TestCallersTextFallback` (1) |
| R30-04 | `walk_files(stats=…)` + `scan_reason`/`scan_hint` | `TestWalkStats` (2) |
| R30-05 | `_definition_kind` | `TestUnusedKind` (1) |
| R30-06 | `_directory_error` (drei Ops) | `TestDirectoryError` (1) |
| R30-07 | Fehlertext `implementations` | `TestImplementationsMessage` (1) |
| R30-08 | `character` + `character_defaulted` | `TestCompletionCharacter` (1) |

**Vakuum-Probe:** Worktree `/home/jo/.hermes/cache/scratch/r30-vacuum/code_intel`
auf `fb5d7bd`, Testdatei kopiert → **10 failed**; im Arbeitsbaum **10 passed**.
Damit ist jeder Test an seinen Fix gebunden.

## Release 0.6.88

| Gate | Ergebnis |
|---|---|
| Suite (Dev-venv, `--no-cov`) | 4456 passed, 41 skipped |
| Coverage | 90 % (Hook: 91 %) |
| Pre-Commit-Hook (15 Checks) | alle bestanden, inkl. Release-Suite Python 3.14.9 |
| Commit / Tag | `1f8d9ad` / `v0.6.88` |
| Deploy | `plugin-deploy code_intel` → live 0.6.88, 7 Tools, 4 Hooks |
| Push | origin + GitHub-Mirror (`main` + Tag) |

**Live-Anker** (nach Deploy):

- `code_graph op=blast_radius` liefert `transitive_importers` mit `unit: "files"`,
  `method: "import_graph"` und dem `call_hierarchy`-Hinweis.
- Frischprozess gegen `~/.hermes/plugins`: `walk_files(stats=…)` →
  `{"reason": "depth", "truncated": true}`; `_cached_read_lines` liefert nach
  einem Schreibvorgang sofort den neuen Inhalt; `_directory_error` sagt
  „is a file, not a directory“.

Lehren fuer die naechste Runde: `references/groundtruth-proben.md` im Skill
`bug-hunt-ivory-green` (JSON-Modus erzwingen, `callers` liefert keine Namen,
Fixture braucht Projektkontext, Vakuum-Worktree muss `code_intel` heissen).
