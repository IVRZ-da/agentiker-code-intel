# Bughunt Runde 32 — Achse B (Regression der R31-Fixwelle)

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `0895e28` (VERSION 0.6.90,
Tag `v0.6.90`) · Achse B des Auftrags aus `bughunt-runde31.md` („Naechster Schritt" 2./3.)
und `bughunt-runde32-preflight.md` (Hypothesen B1–B7).

## Methode

Diff-first gegen `git diff v0.6.89..HEAD` (10 Quelldateien, 769 Insertions, davon 328 Zeilen
Tests), **nicht** am CHANGELOG. Jeder Fix an seinem deklarierten Ort gelesen und, wenn
messbar, im Frischprozess nachgestellt.

```
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/.hermes/plugins \
    HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <probe>
```

Dispatcher: `build_catalog(_register_ast_tools, register_lsp_tools)`, `set_output_mode("json")`,
Aufruf ueber die sieben Dispatcher (`code_edit`, `code_lsp`, `code_graph`, `code_search`,
`code_review`). Fixtures unter `/home/jo/.hermes/cache/scratch/r32/b/fx/`.

Proben (jede mit Positiv- und Gegenfall, erste Ausgabezeile = aufgeloeste Wurzel):

| Probe | Inhalt |
|---|---|
| `p1_b1.py`, `p1b_b1.py` | `_syntax_error`/`replace_body` mit latin-1, Umlaut-Identifier, Gegenfall UTF-8 |
| `p2_b2.py`, `p2b_b2.py`, `p2c_b2.py`, `p2d_b2.py` | `rename`-Deckung, zwei Layouts, Namenslaengen 1/2/3/4 |
| `p3_b3.py`, `p9_rest.py` | `_looks_like_call`-Tabelle (18 Zeilen) + End-to-End + Textpfad |
| `p4_b4.py`, `p4b_b4.py` | `_changed_line_ranges` (6 Diff-Formen) + `pr_impact` in 4 echten Repo-Zustaenden |
| `p5_b5.py`, `p5b_b5.py` | `walk_files`-Statistiken, `scan_*`-Payload, `time_budget` |
| `p6_b6.py`, `p6b_b6.py`, `p9_rest.py`, `p10b.py` | `_build_rename_preview` gegen difflib, echter pylsp-Edit, Zaehler |
| `p7_b7.py` | `character` = None/0/1/2/-5/10⁹ ueber 4 Ops |
| `p8_fix.py` | Nachweise R31-01/03/09/10/12/13/14/15 |
| `p10_last.py` | latin-1 + nicht kodierbarer `new_body` |

Testlage: `pytest tests/test_bughunt_r31_fixes.py` → **17 passed** in 3,6 s. Die Tests
injizieren jedoch Fake-Bridges und synthetische `edits_by_file`; sie belegen die
**Mechanik**, nicht das Verhalten eines echten Servers (siehe R32-B3, R32-B6).

## Fixwelle 0.6.90 — Urteil (15 Fixes)

| Fix | Deklarierter Ort | Beleg | Urteil |
|---|---|---|---|
| R31-01 Scanwurzel | `lsp/heuristics.py:321` (`scan_root` `:333`) | `scan_root` = Dateiverzeichnis, 2 Refs aus 2 Dateien, Decoy nicht dabei | **haelt** |
| R31-02 rename-Deckung | `lsp/tools_handler.py:512`, Aufruf `:638` | Guard feuert im Zielfall nie (Refs fuer `f` = 1 Datei, `rename` = 1 Datei, `missing_files: null`, `ImportError`) | **haelt nicht** |
| R31-03 Kodierung Schreibpfad | `tools/ast_edit_tools/replace_body.py:32` (+`:150/180/231`) | latin-1 bleibt byte-exakt (`head b'# gr\xfc\xdfe'`), UTF-8 bleibt UTF-8 | **haelt** |
| R31-04 callers-Filter | `lsp/call_hierarchy.py:61` | 13 Zeilen mit Erwartung alle getroffen; `self.target(...)` → True, `@target` → False | **haelt teilweise** |
| R31-05 `character=0` | `lsp/extra/completion.py:46` | `_lsp_column`: None→0, 0→0, 1→0, 2→1; `character_defaulted` korrekt | **haelt** |
| R31-06 pr_impact | `tools/impact.py:597/605-627/705` | Doppelzaehlung behoben (transitive 1 bei 1 Importeur), unveraenderte Funktionen weiterhin gelistet | **haelt nicht** (Ziel verfehlt) |
| R31-07 `scan_truncated` | `tools/search_extractor.py:419` | nur Walk entscheidet; time_budget nur bei Abbruch | **haelt** |
| R31-08 exakt `max_files` | `tools/path_hints.py:95` | 3 Dateien/Cap 3 → `truncated False`; 4/Cap 3 → `max_files` | **haelt** |
| R31-09 `lines: [null]` | `tools/capsule.py:_location_line` | `top_references[0].lines = [5]` (int) | **haelt** |
| R31-10 Zeilenbasis | `tools/capsule.py:250/267` | `line_base: "1-based"` + `definition.line_base: "0-based (LSP raw)"` | **haelt** |
| R31-11 rename-Preview | `lsp/bridge/server.py:251` | 5 synthetische Faelle + Live-pylsp deckungsgleich mit difflib; Zaehler falsch (R32-B8) | **haelt** (Nebenbefund) |
| R31-12 Leerzeilen-Wachstum | `replace_body.py:204` | 3× apply → 29/29/29 Bytes | **haelt** |
| R31-13 Rechte/Schreibpfad | `replace_body.py:231` (`write_source`) | 0444 → ok, Modus 444; 0640 → Modus 640 | **haelt** |
| R31-14 leerer callHierarchy | `lsp/call_hierarchy.py:247` | `method: fallback_heuristic`, 1 Caller in `b.py:5` | **haelt** |
| R31-15 leerer LSP-Befund | `tools/capsule.py:89` | `capsule` fuer 1-Zeichen-`f` findet `b.py` Zeile 5 | **haelt** |

**Summe: 12 von 15 halten, 1 haelt teilweise (R31-04), 2 halten nicht (R31-02, R31-06).**

## Hypothesen

| Hypothese | Messwert | Urteil |
|---|---|---|
| **B1** `_syntax_error` kippt latin-1 | Unit: `_syntax_error(b"def gr\\xf6\\xdfe(x)...")` → `SyntaxError at line 1: invalid character '�' (U+FFFD)`; UTF-8-Gegenfall `None`. End-to-End: Ersetzen von `keep` in einer latin-1-Datei, die nur in `def größe` einen Umlaut hat → `status: error`, SHA unveraendert. Ersetzen mit Umlaut *nur in Kommentar* oder *Docstring* → `ok`. Zusaetzlich blockiert `_find_symbol_in_ast` schon die Symbolsuche (`Symbol 'größe' not found`) | **bestaetigt** (R32-B1, R32-B2) |
| **B2** rename-Deckung 1–2 Zeichen | Schwelle scharf: `f`/`fx` → `references` 1 Datei, `rename` 1 Datei, `status ok`, `missing_files: null`, `import b` → `ImportError`; `fxy`/`fxyz` → 3 Refs / 2 Dateien / Import ok. Guard feuert in keinem Fall. `refactor` ist ast-grep-basiert (kein Textpfad), schreibt Aufrufe, nicht den Import | **bestaetigt, schwerer als R31** (R32-B3) |
| **B3** `_looks_like_call`-Grenzfaelle | Tabelle (18 Zeilen): mehrzeilig `target(` True, `self.target(1)` True, `@target` False, `@target(1)` True, `await target(1)` True, `f"{target(1)}"` True, `x = 1  # target(2)` False, `x = target` False, `'target(1)'` (String) False. Textpfad-Callsites mit kuenstlicher Refliste: `[6, 10, 23, 24]` — Zeile 10 ist `self.target(3)` | **bestaetigt fuer Attribut-FP und Dekorator-FN**; Kommentar/String-FP **widerlegt** (R32-B7) |
| **B4** `_changed_line_ranges` | Unit: Loeschung → `{x.py: []}`; 2 Hunks → `[1,2,3,4,21,22,23]`; neue Datei → `1..10`; `+++ /dev/null` → `{}`; quoted Nicht-ASCII → `{}`. Echtes Repo: Hunk `@@ -7,4 +7,4 @@` (nur Zeilen 9/10 sind `+`/`-`) → `{7,8,9,10}`; `pr_impact` listet `f2` (Zeile 5) als geaendert, obwohl nur `f3` geaendert wurde | **bestaetigt** (R32-B4) |
| **B5** Scan-Statistiken | `walk_files` 3/3 → `truncated False`; 4/Cap 3 → `reason max_files`; `time_budget=-1` → `0 Dateien, time_budget`; Payload: `scan_truncated: true, scan_reason: max_files/time_budget, scan_hint` vorhanden, Gegenfall 3/3 ohne `scan_reason`; Early-Break: `stats` vor `close()` leer, danach gefuellt | **haelt** (kein Befund) |
| **B6** rename-Preview | Echter pylsp-Rename liefert **einen Volltext-Edit** (`start 0,0 end 2,0`, `newText` = ganze Datei) — der Zweig ist produktiv. 5 synthetische Faelle (5 Zeilen, ohne Trailing-Newline, 2 Zeilen, 1 Zeile, CRLF) und ein Live-Rename: `preview.lines` = difflib-Wahrheit (`[1,6]` = `[1,6]`). `edit_count` ist aber die **Substring-Zahl** von `new_name`: 8 statt 1 (`new_name="v"`), 3 statt 1 live (`f`→`ab` in Datei mit `abc`) | **haelt fuer Zeilen**; Zaehler falsch (R32-B8) |
| **B7** `_lsp_column` | `{None:0, 0:0, 1:0, 2:1, -5:0, 10**9:999999999}`, keine Exception in 24 Aufrufen. Echo: `completion` 1-basiert + `character_defaulted`, die anderen drei Ops `character or 0` (None → 0) ohne Flag; `-5`/`10**9` werden unveraendert zurueckgegeben, intern aber geklemmt (`max(0, …)`) | **haelt fuer die Umrechnung**; Echo-Vertrag inkonsistent (R32-B9) |

## Befunde

### R32-B1 (P2) — `replace_body` verweigert legitime Ersetzung in latin-1-Dateien

`tools/ast_edit_tools/replace_body.py:68` (`ast.parse(content.decode("utf-8-sig", errors="replace"))`),
Wirkung an `:214`.

Reproducer: `p1b_b1.py` — Datei (latin-1) `def größe(x): …` + `def keep(y): …`; Aufruf
`code_edit op=replace_body path=mod.py symbol=keep new_body="def keep(y):\n    return y * 3\n"
dry_run=False`.

* Erwartung: `status: ok`, nur `keep` geaendert, `größe` unberuehrt.
* Messwert: `Refused, result would not parse (SyntaxError at line 1: invalid character '�' (U+FFFD)).
  new_body must contain the complete definition …`, SHA unveraendert.
* Kontrolle: derselbe Aufruf in UTF-8 → `ok`; Umlaut nur im Kommentar oder Docstring → `ok`.

Die Meldung nennt zwar eine Zeile, diese zeigt aber auf den **unveraenderten** Bestand, und der
Hinweis („new_body must contain the complete definition") ist falsch — der Rumpf ist korrekt
und vollstaendig. Fuer den Agenten ist der Fehler nicht diagnostizierbar.

Fixvorschlag: `_syntax_error` dieselbe Kodierung bestimmen lassen wie der Schreibpfad
(`_detect_source_encoding(content)` → `content.decode(enc, errors="strict")`, `UnicodeDecodeError`
als eigenen Zweig), oder direkt `ast.parse(new_body_text)` statt des Gesamtinhalts pruefen und
das Umfeld separat parsen. Fehlermeldung: Kodierung nennen, nicht „def-Zeile".

### R32-B2 (P2) — Symbolsuche findet Nicht-ASCII-Identifier in latin-1-Dateien nicht

`tools/ast_edit_tools/base.py:77` (`name_text = name_node.text.decode("utf-8", errors="replace")`).

Reproducer: `p1_b1.py`, Fixture A — `code_edit op=replace_body symbol="größe"` auf
`def größe(x):` (latin-1 gespeichert).

* Erwartung: Symbol gefunden, Ersetzung moeglich (die Datei ist gueltiges UTF-8-freies Python;
  CPython selbst liest sie ohne Coding-Deklaration nur mit latin-1-Deklaration, siehe offene Fragen).
* Messwert: `{"status": "error", "error": "Symbol 'größe' not found in …/mod.py"}` — die
  Deklaration ist Zeile 1 der Datei. In UTF-8 identischer Inhalt → `ok`.
* Ursache: `b"\xf6\xdf"` → `"\ufffd\ufffd"` ≠ `"größe"`.

Fixvorschlag: wie `replace_body` kodierungsbewusst dekodieren (`read_source` liefert
`(text, encoding)` bereits) oder `name_node.text` gegen `leaf_name.encode(enc)` byteweise
vergleichen.

### R32-B3 (P1) — rename-Deckungspruefung ist blind: code_edit op=rename bricht Importe still

`lsp/tools_handler.py:512` (`_rename_missing_files`), Aufruf `:638`, Abbruch `:641`.

Reproducer: `p2b_b2.py` / `p2d_b2.py` — `a.py: def f(x): …`, `b.py: from a import f` + `f(1)`;
`code_edit op=rename path=a.py line=1 character=5 new_name=fx dry_run=False`.

* Erwartung (R31-02): `status: partial`, `missing_files: [b.py]`, keine Aenderung.
* Messwert: `{"status":"ok","files_affected":1,"missing_files":null}`, `a.py` → `def fx(x)`,
  `b.py` unveraendert, `python -c "import b"` → `ImportError: cannot import name 'f' from 'a'`.
  Gleiches Bild im Paket-Layout (`from pkg.a import f`).
* Schwelle exakt vermessen: `f`/`fx` → `references` 1 Datei / `rename` 1 Datei / Import kaputt;
  `fxy`/`fxyz` → 3 Refs / 2 Dateien / Import ok.
* Kern: der Guard fragt **dieselbe** Quelle (`bridge.find_references`), die im Zielfall selbst
  blind ist (jedi/pylsp liefert fuer 1–2-Zeichen-Namen nur die Definitionsdatei). Damit ist
  `missing` konstruktiv immer leer — die Pruefung kann den Fehler, den sie fixen soll, nicht sehen.
* Gegenbeweis, dass die fehlende Datei findbar ist: im **selben** Fixture liefert
  `code_search op=capsule symbol=f` → `top_references[{file: b.py, lines: [5]}]` und
  `code_graph op=callers symbol=f` → `b.py:5` (Text-/AST-Fallback). Der Fix koennte also decken.

Fixvorschlag: Deckung gegen `_ast_fallback_references`/`_callers_from_text_references`
(oder `code_references_tool` mit erzwungenem Textpfad) pruefen, nicht gegen
`bridge.find_references`; bei `missing` wie bisher `partial` + `hint` auf `op=refactor`.
Zusatz: `status: ok` fuer eine Aenderung, die den Aufrufer bricht, sollte ohnehin
`partial` heissen, sobald `files_affected == 1` und der Identifier kuerzer als 3 Zeichen ist.

### R32-B4 (P2) — `pr_impact` zaehlt Kontextzeilen des Hunks als geaenderte Funktionen

`tools/impact.py:705` (`_changed_line_ranges`), Hunk-Auswertung `:717-722`, Zuordnung `:620-626`.

Reproducer: `p4_b4.py` / `p4b_b4.py`, echtes Repo; nur `return c + 3` → `return c + 33` in `f3`
geaendert.

* Erwartung: `changed_functions = [f3]`, `lines_added 1`.
* Messwert: Rohdiff `@@ -7,4 +7,4 @@` (nur die Zeilen 9/10 sind `+`/`-`) →
  `_changed_line_ranges` = `{7,8,9,10}`; `pr_impact` → `changed_functions = [f2(line 5), f3(line 9)]`,
  `blast_radius.direct_callers = 2`.
* Zwei Ursachen: (a) `+start,count` des Hunk-Kopfes umfasst die 3 Kontextzeilen davor/danach;
  (b) die Funktionsspanne ist `[def-Zeile, naechste def-Zeile)` — die Kontextzeilen 7/8 liegen
  in `f2`s Spanne. Auch die reine Loeschung (`added 0 / removed 1`) meldet `f1` **und** `f2`.
* `+++ /dev/null` ist toter Code (siehe WIDERLEGT), `_changed_line_ranges` ist aber
  Grundlage jeder kuennftigen Nutzung.

Fixvorschlag: Hunk-Koerper auswerten (Zielzeilenzaehler ab `+start`, `" "`/`"+"` inkrementieren,
nur `"+"` sammeln; Loeschungen separat als „Beruehrungspunkt" fuehren) und die Funktionsspanne
aus der AST (`end_point` der Definition) statt aus der naechsten `def`-Zeile bilden.

### R32-B5 (P2) — `pr_impact` meldet „No source files changed", wenn der Pfad Nicht-ASCII enthaelt

`tools/impact.py:537` und `:712` (`line.startswith("+++ b/")`).

Reproducer: `p4_b4.py`, Fall 3 — Commit, der nur `größe.py` aendert.

* Erwartung: 1 geaenderte Datei, `groesse` als geaenderte Funktion.
* Messwert: Rohdiff `+++ "b/gr\303\266\303\237e.py"` (git quotet), beide Parser startswith-Checks
  greifen nicht → `{"message": "No source files changed", "changed_functions": []}`.
  Der Fehler ist still: `status: ok`, kein Hinweis auf den uebersprungenen Pfad.

Fixvorschlag: `git diff -c core.quotepath=false --no-color` aufrufen (oder `-z`/`--name-status`
mit NUL-Trennung) statt die Kopfzeile zu parsen; damit entfaellt auch das Quoting-Problem.

### R32-B6 (P3) — `pr_impact` sieht geloeschte und umbenannte Dateien nicht

`tools/impact.py:508` (`--diff-filter=AM`).

Reproducer: `p4_b4.py`, Fall 4 — Loeschen von `größe.py`.

* Erwartung: der groesste Impact-Fall (Modul weg) taucht auf.
* Messwert: `{"message": "No changes detected against HEAD~1"}`. `D`/`R` sind ausgefiltert,
  `+++ /dev/null` daher unerreichbar.

Fixvorschlag: `--diff-filter=AMDR` und fuer `D`/`R` die entfernten Symbole aus der Basisversion
listen (`git show <base>:<pfad>`) statt aus der Arbeitskopie.

### R32-B7 (P3) — `_looks_like_call`: Attributaufruf zaehlt, blosser Dekorator nicht

`lsp/call_hierarchy.py:88-90` (`func.attr if isinstance(func, ast.Attribute)`).

* `self.target(1)` → `True`: im Textpfad als Call-Site von `target` gezaehlt (gemessen:
  Callsites `[6, 10, 23, 24]`, Zeile 10 = `self.target(3)`). Der LSP-Pfad filtert das heraus,
  der Fallback nicht — zwei Antworten fuer dieselbe Frage.
* `@target` → `False`: ein Dekorator ohne Argumente ist zur Laufzeit ein Aufruf; er fehlt in
  der Caller-Liste (End-to-End `[6,7,11,23]`, Zeile 17 = `@target` fehlt, Zeile 24 `@target(7)`
  ist im Textpfad dagegen enthalten).

Fixvorschlag: `ast.Attribute` nur zaehlen, wenn das Objekt ein `Name` ist, der lokal an das
Ziel bindet (`self`/`cls` ausschliessen oder Attributnamen nur bei `obj is identifier`);
`ast.Name` in Dekoratorposition (`FunctionDef.decorator_list`) als Call zaehlen.

### R32-B8 (P3) — rename-Preview: `edit_count` zaehlt Vorkommen des neuen Namens, nicht Ersetzungen

`lsp/bridge/server.py:290-295` (`sum(line.count(new_name) for line in new_lines)`).

* Datei `def f(x): / abc = 2 / return x + abc`, `rename f→ab`: `edit_count: 3`, tatsaechlich
  1 Ersetzung. Synthetisch `new_name="v"` in einer Datei mit `v1/v2`: `8` statt `1`.
* `lines` ist in allen gemessenen Faellen korrekt.

Fixvorschlag: Ersetzungen aus dem Zeilenvergleich zaehlen (`sum(after.count(new_name) -
before.count(new_name))`) oder das Feld `edit_count` in `changed_lines`/`replacements` splitten.

### R32-B9 (P3) — `character`-Echo und Klemmung sind ueber die vier Ops inkonsistent

`lsp/extra/completion.py:46-52` (`_lsp_column`), Echo an `:108`, `:562`, `:672`, `:737`, `:754`.

* `completion`: `character` 1-basiert, `character_defaulted` gesetzt; `None → 1`, `0 → 0`.
* `selection_range`/`linked_editing`/`prepare_rename`: `character or 0` → bei `None` steht
  `0` im Payload (als 1-basierte Spalte ungueltig), kein Defaulted-Flag.
* `-5` → intern `max(0, -6) = 0`, Payload `character: -5`; `10**9` → intern `999999999`,
  Payload `character: 1000000000`. Keine Exception, aber die Antwort behauptet eine Position,
  die nicht abgefragt wurde.

Fixvorschlag: ein gemeinsamer Helfer fuer alle vier Ops (`lsp_char`, `character_echo`,
`character_defaulted`, `character_clamped`), 1-basierte Eingabe < 1 als Fehler oder mit
`character_clamped: true`.

### R32-B10 (P3) — `prepare_rename` sagt `renameable: false` fuer ein renamebares Symbol

`lsp/extra/completion.py:731-759`.

* Fixture `def f(x):` → `code_lsp op=prepare_rename` an jeder Spalte (`None/0/1/2/-5/10⁹`):
  `{"status":"ok","renameable":false}`. Derselbe Punkt, `code_edit op=rename`: `status ok`,
  Datei korrekt umbenannt.
* Der Zweig „Antwort ohne `range`" ist nicht von „Server kann prepareRename nicht" zu
  unterscheiden; der Agent, der laut Schema `prepare_rename` vor `rename` aufrufen soll,
  bekommt ein falsches Nein.

Fixvorschlag: `renameable: null` + `supported: false`, wenn die Antwort leer ist; oder
`renameable` aus `textDocument/rename` (nicht-leerer Edit) ableiten.

### R32-B11 (P3) — unbekannter `preset` wird als „No matches" maskiert

`tools/search_extractor.py:678-681` (Fehler wird als `fmt_ok({"error": …})` zurueckgegeben).

* `code_search op=search path=<4 Dateien> preset="functions"` → `status: ok`,
  `message: "No matches found in directory."`, `files_scanned: 0`, `match_count: 0`.
  Die vorhandene Liste der gueltigen Presets (`sorted(_CODE_SEARCH_PRESETS)`) erreicht den
  Aufrufer nie.

Fixvorschlag: `fmt_err` statt `fmt_ok` im Preset-Zweig und den Fehler in
`_code_search_directory` vor der Dateischleife propagieren.

## WIDERLEGT

* **B1-Teil „Umlaut im Kommentar/Docstring blockiert"**: gemessen `ok` — nur Nicht-UTF-8-Bytes
  *ausserhalb* von Strings/Kommentaren (Identifier) kippen den Parse.
* **B3 „String-Literal `'target(1)'` zaehlt als Aufruf"**: `False` (der AST-Parse gelingt, es gibt
  keinen `Call`). Ebenso `x = 1  # target(2)` → `False`, `x = target` → `False`.
* **B3 „`@target(1)`/`await`/f-string werden verpasst"**: alle drei `True`.
* **B4 „neue Datei falsch"**: `@@ -0,0 +1,10 @@` → `1..10`, korrekt. „Rename ohne Zeilenaenderung"
  ist mit `--diff-filter=AM` gar nicht erreichbar (R → ausgefiltert), `+++ /dev/null` ebenso.
* **B5 „time_budget-Fehlalarm"**: vollstaendiger Walk + gerissenes Auswertungsbudget markiert
  nicht mehr; nur der Walk selbst setzt `truncated`. Early-Break fuellt `stats` beim `close()`
  (CPython) — R31 hatte H4 schon widerlegt, hier erneut bestaetigt.
* **B6 „Preview nennt bei kurzen Dateien immer Zeile 1"**: 1-Zeilen-, 2-Zeilen-, CRLF-,
  ohne-Trailing-Newline-Fall und Live-pylsp-Rename sind deckungsgleich mit difflib.
* **B7 „`character=0` wird zu 1 verfaelscht"** und „`10**9`/`-5` werfen": kein Fall wirft,
  `0` bleibt `0` (R31-05 haelt).
* **B2 „`refactor` ist ein Textpfad mit anderer Deckung"**: `refactor` ist ast-grep-basiert
  (`tools/refactor_extractor.py:46`); es schreibt Aufrufe (`f($A)` → `fzz($A)`) um, aber nicht
  die Import-Zeile — kein Deckungscheck, aber auch kein Textpfad.
* **`capsule`/`callers` seien fuer 1-Zeichen-Namen blind**: `capsule f` → `b.py:5`,
  `callers f` → `b.py:5` (mit `method: fallback_heuristic`). Nur `rename` ist blind.

## Offene Fragen

1. **pyright wird nie benutzt.** `_LANGUAGE_SERVERS["python"]` listet `pylsp` an erster Stelle
   (`lsp/bridge/server.py:132-137`); `pyright-langserver` ist installiert (`/usr/bin`), wird aber
   nicht erreicht. Der Auftrag „R31-02 gegen pyright wiederholen" ist damit nicht messbar, ohne
   die Reihenfolge zu aendern. Strukturell aendert pyright die Diagnose nicht: der Guard fragt
   *dieselbe* Quelle wie der Rename und ist dann tautologisch statt blind — er kann eine Luecke
   nur finden, wenn `references` mehr sieht als `rename`.
2. **Kontextzeilen im Hunk.** Ist der Over-Report beabsichtigt (konservativ, kein Codebruch)?
   Dann gehoert er in die Doku von `changed_functions`; sonst siehe R32-B4.
3. **`edit_count`-Semantik**: Ersetzungen oder Treffer des neuen Namens? Der R31-Test prueft
   nur den Fall, in dem beide Zahlen zufaellig gleich sind.
4. **`_rename_conflicts` ist haerter als noetig**: `rename f→ff` wird abgelehnt, weil eine
   *lokale Variable* `ff` in der Datei existiert („'ff' already exists … (variable line 2)",
   `p10b.py`). Ein lokaler Schatten bricht keinen Import; als Bruch nicht gemessen, daher kein
   Befund, aber ein Kandidat fuer R33.
5. **Ist ein blosser Dekorator (`@target`) eine Call-Site?** Laufzeit ja; die Antwort haengt
   davon ab, ob `callers` „Aufrufe" oder „Referenzen in Aufrufposition" meint (R32-B7).
6. **latin-1 ohne Coding-Deklaration** ist fuer CPython selbst kein gueltiges Python 3
   (`SyntaxError: Non-UTF-8 code`). R32-B1/B2 sind trotzdem relevant, weil der Fix aus R31-03
   genau diese Dateien als bearbeitbar bewirbt — entweder man unterstuetzt sie ganz oder man
   lehnt sie mit klarer Meldung ab; der aktuelle Zwischenzustand (Schreibpfad kodierungsbewusst,
   Lesepfad und Symbolsuche nicht) ist der schlechteste der drei Zustaende.
