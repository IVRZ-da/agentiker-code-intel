# Bughunt Runde 44 — Diff-first-Audit der R43-Fixwellen

Stand: HEAD `26c3d13`, VERSION 0.6.118. Basis des Diffs: `git diff v0.6.114..HEAD`
(46 Dateien, 2332 insertions, 222 deletions). Methode: Fix-Tabelle bauen, jede
Aufrufstelle im Code suchen, dann die Stelle lesen — nicht den Test, der den Fix
behauptet.

Die Messungen der Achsen stehen in `bughunt-runde44-laneA.md`, `-laneB.md`,
`-laneC.md`; eigene Nachstellungen in `../scratch/r44-code-intel/verifiziert.md`.

## 1. Aufrufstellen-Inventar (Vollständigkeit)

`_write_gate.syntax_problem` (neu in 0.6.115) hat vier Aufrufer. Alle vier sind im
Diff, keiner fehlt:

| Aufrufer | Datei:Zeile | Gate sitzt |
|---|---|---|
| `code_refactor` (ast-grep-Zweig) | `tools/pattern.py:217-228` | vor `write_source`, Absage ohne Schreiben |
| `code_batch_refactor` | `tools/batch.py:959-999` | **nach** dem ast-grep-Schreiben, Rollback aus `pre_bytes` |
| `code_migration` | `tools/migration.py:452-464` | vor `write_source(..., backup=True)` |
| `code_replace_body` | `tools/ast_edit_tools/replace_body.py:98-107` | Shim auf denselben Helfer |

Das ist die Stelle, an der die Vorrunde traditionell patzt („Helfer-Fix heilt die
Geschwister nicht") — hier ist sie sauber. `_write_gate` selbst: Python über
`compile()` (nicht `ast.parse`), andere Sprachen über tree-sitter-`ERROR`-Knoten,
fehlender Parser blockiert bewusst nicht.

## 2. Fix-Tabelle Welle 1 (0.6.115)

| Fix | Ort | Code-Befund | Messung |
|---|---|---|---|
| R43-P1-1 Platzhalter-Guard multi/single | `tools/pattern.py` `_rewrite_placeholder_problem` | Fix vorhanden, eigener Zweig für multi→single | offen (Lane A) |
| R43-P1-2 FIFO in `code_explain` | `tools/explain_extractor.py:42` | `file_problem()`-Guard vor `open()` | offen (Lane B, Frischprozess) |
| R43-P2-11 Syntax-Gate | `_write_gate.py` + 4 Aufrufer | vollständig verdrahtet | **V2: Gate wird bei nicht kodierbarem Text übersprungen** (s. §4) |
| R43-P2-4 `include_decorators` | `replace_body.py:199-215` | wirkt nur, wenn `new_body` selbst mit `@` beginnt | Vertrag enger als der Name (s. §4.4) |
| R43-P2-5 BOM-`insert_before` | `tools/ast_edit_tools/base.py` `_expand_symbol_span` | Span beginnt hinter dem BOM | offen (Lane A) |
| R43-P2-6 rename-Gegenprobe | `lsp/tools_handler.py` `_module_only_reference` | Filter für Modulnamen im Import | offen (Lane B) |
| R43-P2-7/18 `rule_error_count` | `tools/migration.py:482-484` | Doppelzählung entfernt, Rewrite-Fehler zählen | offen (Lane B) |

## 3. Fix-Tabelle Wellen 2–4

| Fix | Ort | Code-Befund |
|---|---|---|
| R43-P2-12/15 `line`-Bounds | `_guards._line_range_problem` (neu, +79 Zeilen) | zentral für jedes Op mit `line` im Schema, auch optional; `<1` abgelehnt außer `_LINE_ZERO_OK` |
| R43-P2-9 unused-Timeout | `tools/unused.py` | `partial`/`timed_out`/`timed_out_branches` im functions-Zweig |
| R43-P2-8 `.mjs`-Walker | `tools/unused.py` | `.mjs/.cjs/.mts/.cts/.pyi` nachgezogen |
| R43-P2-1 batch-Envelope | `namespaces.py:772-840` | Fehler-Einträge tragen `status: error` + `ok: False`, auch der Deckel-Eintrag |
| R43-P2-13 `symbol_count` | `namespaces._reconcile_count` | zieht den Zähler auf die gelieferte Liste, alter Wert nach `symbol_count_before_truncation` |
| R43-P2-14 `files_scanned` | `tools/search_extractor.py` | zählt Dateien ohne Treffer mit |
| R43-P3-2 LSP-Leerantwort | `lsp/extra/completion.py` | `ok` + `total: 0`; **im Op-Screening 0.6.118 ist `completion` grün** (R43 war rot) |
| R43-W4 dry-run-Parität insert | `tools/ast_edit_tools/insert.py:86-118` | Parse-Check vor dem Dry-Run, `insertion` = geschriebener Block, `raw_code` nur bei Abweichung |
| R43-W4 dry-run-Parität batch | `tools/batch.py:961-975` | Template in beiden Zweigen, `new_is_template` |
| R43-W4 `impact`-Fallback | `tools/impact.py:109-141` | ab `_find_project_root`, `depth_note`, ehrliche Warnung |
| R43-P3 Eigenschaft `{}`-Label | `_limits.py:141` | `<root>{}` |

Nebenbefund aus dem Code: der Kommentar in `impact.py:110` behauptet „hoechstens eine
Ebene ueber ``target.parent``" — `_find_project_root` (`tools/base.py:52-82`) laeuft
dagegen bis zum naechsten Marker hoch (`.git`, `pyproject.toml`, `Cargo.toml`,
`go.mod`). Der Code ist korrekt, der Kommentar luegt; fuer ein Scratch-Verzeichnis
ohne Marker bleibt es bei `target.parent`. Kosmetik (P3).

## 4. Eigene Proben am Fix-Code (Frischprozess, 3.13.5)

Aufbau: `PYTHONPATH=/home/jo/dev/plugins`, `code_intel.__file__` im Repo bestaetigt,
Katalog ueber `build_catalog(_register_ast_tools, _register_lsp_and_cache)`,
`_fmt.set_output_mode("json")`. Skript: `../scratch/r44-code-intel/probe_v123`.

### 4.1 V1 — CR-only-Dateien werden überall als EINE Zeile gesehen
Datei `a = 1\rb = 2\rc = 3\r`: `symbols` meldet `total_lines: 1`, drei Symbole alle
auf `line: 1`, `signature: "a = 1\rb = 2\rc = 3"`. CPython liest dieselbe Datei als
drei Zeilen (universal newlines). Der neue `line`-Guard zählt per
`open(..., "rb")` — also ebenfalls 1 — und lehnt `line >= 2` als „outside (1..1)" ab,
während der Extractor (tree-sitter) die Datei genauso als eine Zeile sieht.
**Selbstkonsistent, aber nicht sprachkonform.** Ein Agent, der `line: 3` aus einem
Editor übernimmt, bekommt eine Absage. Kein Schaden, Fehlbedienung moeglich → P3.

### 4.2 V2 — `encode_for_gate` → `None` schaltet das Gate ab
`pattern.py:219` und `migration.py:454`: `_problem = syntax_problem(...) if _gate_bytes
is not None else None`. Ist der Kandidat in der Zieldatei-Kodierung nicht darstellbar
(latin-1-Datei + `€` im Rewrite), wird **nicht geprüft**, sondern direkt geschrieben.
Gemessen: `write_source` wirft `UnicodeEncodeError`, Antwort
`{"status": "error", "error": "Failed to apply: 'latin-1' codec can't encode character
'\u20ac' …"}`, **Datei byte-identisch unveraendert**. Kein Datenverlust.
Befund ist die Meldung: der Agent liest einen Codec-Fehler statt „das Rewrite enthaelt
Zeichen, die die Zielkodierung nicht kennt — Datei unveraendert". P3.
Die stille Variante (Gate aus, Write gelingt mit Ersatzzeichen) ist auf diesem Pfad
nicht erreichbar, weil `write_source` strikt kodiert.

### 4.3 V3 — explizite `language` gewinnt gegen die Dateiendung
`detect_language("x.ts", "python") -> "python"`. In `code_batch_refactor` wird die
Aufrufer-Sprache an das Gate durchgereicht (`batch.py:969`), also wird jede geänderte
Datei gegen diese Grammatik geprüft, egal welche Endung sie hat. Messung mit
`language="python"` ueber ein Verzeichnis mit `a.py` + `b.ts`: `files_scanned 2`,
`files_changed 1`, `b.ts` unberuehrt, kein falscher Rollback.
Der Fehlfall waere ein Rollback einer **gesunden** Datei fremder Sprache — dafuer muss
ast-grep die Fremddatei erst aendern, was mit fremder Grammatik selten trifft.
**Nicht bestaetigt**, bleibt als Design-Hinweis: das Gate sollte die Sprache pro Datei
bestimmen und die Aufrufer-Sprache nur als Fallback nehmen.

### 4.4 `include_decorators` ist jetzt „ersetzt den Dekorator nur, wenn der neue Text
selbst einen mitbringt"
`replace_body.py:210-215`: `if include_decorators and _decorator_span_start is not
None: if new_body.lstrip().startswith("@")`. Damit ist der Parameter nicht mehr
wirkungslos (R43-Befund behoben), aber `include_decorators=True` mit nacktem Rumpf
verhaelt sich weiter wie `False`. Das ist als Schutz vor stillem Dekorator-Verlust
begruendet und im Kommentar dokumentiert — aber der Name verspricht mehr. P3
(Vertragstext), Messung in Lane A.

## 5. Query-Smoke (Exit 1 = Verdacht, nicht Befund)

`scripts/query_smoke.py` (Skill-Kopie, `SKILL_EXIT=1`), 5 rote Literale — alle
klassifiziert, **kein Befund**:

| Literal | Fundstelle | Klasse |
|---|---|---|
| `TS_CLASS_EXTENDS` | `tests/test_type_hierarchy.py:63` | Test-Fixture (TS-Quelltext als String) |
| `TS_INTERFACE_EXTENDS` | `tests/test_type_hierarchy.py:73` | Test-Fixture |
| `TS_EXTENDS_QUERY` | `tests/test_type_hierarchy.py:551` | echter Query, aber **Test-Fixture**: der `interface_declaration`-Zweig nutzt `class_heritage`/`extends_clause`, was für TS-Interfaces `Impossible pattern` ergibt. Der Produktivpfad nutzt eine andere Query. → P3-Kandidat (die Fixture prüft weniger, als sie soll), kein Produktivfehler |
| `param_pattern` | `tools/export.py:340` | Regex (`r"def\s+\w+\s*\(…"`), kein Query |
| `TS_…` (Zählrest) | `tests/` | wie oben |

## 6. Was dieser Audit NICHT leistet


- Keine Aussage ueber Ops, deren Fix nur im Test existiert (Fake-Bridge-Verdacht) —
  das ist Lane B.
- Keine Aussage ueber Randwerte (Lane C) und keine ueber Schreibpfade auf der Platte
  (Lane A; jede Aussage dort braucht SHA/`py_compile` nach dem Apply).
- Die Zahlen der Baseline (5055 passed, 40 skipped, 140 s) und das Op-Screening
  (66 ok, 4 legitim error) sind der Bezugspunkt, gegen den die Achsen messen.
