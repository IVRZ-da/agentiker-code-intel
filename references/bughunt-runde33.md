# code_intel — Bughunt Runde 33

Datum 2026-12-06 · Stand 0.6.91 (HEAD 3386607) · Hunt-Session `be2cefab-111` · 32 Befunde
(1 P1, 18 P2, 13 P3)

Messebene: Frischprozess (`PYTHONPATH=/home/jo/dev/plugins`, `HERMES_HOME`/`SCOUT_DATA_DIR`
auf `/dev/shm` gepinnt, JSON-Modus), Live-Gegenproben ueber den laufenden Dispatcher.
Artefakte: `~/.hermes/cache/scratch/r33/` (probe2–probe8), `/dev/shm/r33*/` der Subagenten.

## Baseline

- Arbeitsbaum clean, Repo == Deploy (0.6.91); `.deploy.json`/`.github` ausgenommen.
- `pytest -q --no-cov`: **4561 passed, 41 skipped**, 109.9 s.
- Katalog: 70 Ops, 7 Dispatcher. Eager-Budget laut Gate **4898 / 4900 Tokens** (2 Tokens Luft,
  deklariert in `tests/test_namespace_aliases.py`) — kein Befund, aber jede Schema-Aenderung
  muss an anderer Stelle kuerzen.

## Bilanz der Fixwelle 0.6.91 (Diff 4af6e82..HEAD, 18 Dateien, +548/-183)

Real geschrieben (`dry_run=False`) und `py_compile`/`ast.parse` geprueft — **haelt**:

| Fix | Beleg |
|---|---|
| A1 insert_before vor dekoriertem Symbol | Einschub landet vor `@deco`, `@deco` bleibt beim Ziel |
| A3 insert_before Methode | `indent: 4`, Rumpf eingerueckt |
| A2 insert in echter latin-1-Datei | Bytes bleiben latin-1, Umlaut-Symbol wird gefunden |
| A4 insert in CRLF-Datei | `lone_lf = 0` |
| A6 move nimmt Dekorator mit | Quelle behaelt nur die Dekofunktion |
| A8 safe_delete loest Dekoration auf | kein `@deco`-Rest |
| A9 move source==target | `status: error` mit klarer Meldung |
| A16 splice letztes Symbol | Datei 0 Bytes, kein Rest |
| C1 (4 Stellen) | FIFO blockiert dort nicht mehr |

Meine erste Messung meldete A1 als Regression — das war ein falsches Testkriterium
(erwartet: Einschub **vor** `@deco`, nicht dahinter). Lehre: Kriterium erst am echten
Payload festmachen (Harness-Regel „beide Richtungen"), sonst entsteht ein P1, der keiner ist.

## Der P1

**R33-C1a — FIFO blockiert ~18 Ops unbegrenzt.** `_offsets.read_source:135` liest
`read_bytes()` ohne `is_too_large`/`S_ISREG`; `lsp/bridge/server.py:223`
(`_cached_read_lines`) tut dasselbe und wird aus `lsp/heuristics.py:64` gerufen. Gemessen
(subprocess, `timeout 8`): `code_format`, `code_diagnostics`, `code_definition`,
`code_hover`, `code_document_symbols` → rc=124. R32-C1 hat nur vier Lesestellen geheilt
(`overview`, `symbols_extractor`, `_import_graph`, `_limits`); die zwei zentralen Helfer
sind ungeschuetzt, damit trifft es alle Edits und fast alle pruefenden LSP-Ops.
Fix: Guard **in** `read_source` und `_cached_read_lines` (eine Stelle statt 18).

## Die 18 P2

**Schreibpfade (Welle C)**

- **C4** `batch` legt `<file>.bak` per `shutil.copy2` an: folgt einem haengenden Symlink und
  schreibt ausserhalb von `path`; `guard_write_in_root` prueft nur `filepath`.
- **C5** `batch` loest `Path(path).resolve()` auf: bei einem Symlink-Pfad wird im **fremden**
  Verzeichnis gescannt und geschrieben, der Guard prueft gegen genau dieses Fremdverzeichnis.
- **C6** `batch` meldet `status: ok`, obwohl 0 Dateien geschrieben wurden (Schreibfehler nur
  geloggt, `files_changed` kommt aus den Treffern). Beleg: chmod 555 → `ok`, `applied 0`.
- **A1** `op=batch` schickt den fertigen Batch-JSON durch `cap_output`: Listeneintraege
  (ganze Sub-Results) werden gedroppt (`truncated.paths:['batch']`), ohne `dropped_indices`.
- **B6** `fmt_err`/`fmt_warn`/`fmt_info` geben `msg` als str an `Panel()`: im Panel-Modus
  wird die Fehlermeldung als Rich-Markup interpretiert. Live belegt:
  `format="panel" path="/tmp/nope[/x].py"` → „closing tag '[/x]' doesn't match any open tag",
  die eigentliche Ursache (Path not found) ist weg.

**Vertragsbrueche (Welle A/B)**

- **B2** `workspace_summary(path=<Datei>)` → `NotADirectoryError` (Guard prueft nur `exists`).
- **A9** `workspace_symbols query=123` → `AttributeError: 'int' object has no attribute 'lower'`
  (`_TYPE_CHECKS` kennt nur integer/number/boolean).
- **B5** `git_blame line=1 limit=10` → `TypeError: object of type 'int' has no len()`
  (ohne `line` funktioniert derselbe Op).
- **B1** `code_timeline(path)` ohne `line` → `KeyError 'line'` als Traceback (einziger Handler
  ohne `.get`-Sentinel).
- **A7** `docstring_generate`: `dict[str, int]` wird zu `{"name":"a","type":"dict[str"}` +
  `{"name":"int]","type":"Any"}` (split am Komma ohne Generik-Tiefe).
- **A3** `diagram_symbol(symbol=register_namespaces, line=910)` zeichnet `catalog`:
  ohne `character` wird `len(zeile)//2` als Spalte genommen und ueberschreibt `symbol=`.
- **A5** `tests_for_symbol(build_tool_specs)` → 0 Testdateien, `coverage_estimate:"none"` bei
  `status:ok`, obwohl 56 Zeilen in `tests/` den Namen nennen (nur LSP-Quelle, kein Fallback).
- **A2** `dependency_risk.import_edges` = `len(dict)` = **Dateizahl** statt Kanten
  (51 vs. 203 im selben Baum); speist `import_complexity` und `risk_score`.
- **B7** `migration`: Schema `required:["rules"]`, Handler akzeptiert `rules` **oder**
  `rules_file` — der Alternativpfad ist im Schema nicht abbildbar.
- **B8** `batch_refactor`: Schema-Default `**/*.ts`/`ts`, Implementierung arbeitet mit
  Auto-Detect (R10-22 hat den Code-Default entfernt, das Schema blieb).
- **S2** `code_symbols` kappt hart bei 200 Symbolen: 300 `def`s → `symbol_count: 200`, kein
  `truncated`, kein `total` (der Agent haelt 200 fuer die Gesamtzahl).
- **B7-callers** `callers(symbol=target)` findet **weder** `return self.target()` **noch**
  `@target` (`callers: []`, note „Could not identify call sites"). R32 hatte das umgekehrt
  gemeldet (self.target zaehle mit) — der Fallback findet den echten Aufruf jetzt gar nicht.
- **B3-rename** `_rename_missing_files` prueft die Deckung mit
  `_ast_search_references(str(Path(target).parent))`: Suchwurzel ist das Elternverzeichnis,
  nicht die Projektwurzel. Dieselbe Fehlerklasse, die `safe_delete` in 0.6.91 als
  „frueher nur target.parent" behoben hat. R32-B3 bleibt damit offen.

## Die 13 P3

`code_symbols` ohne `status`-Feld · `search` liefert `matches: null` statt `[]` ·
`prepare_rename` verneint Umbenennbarkeit trotz funktionierendem `rename` · FIFO als
„ueberschreitet MAX_FILE_BYTES" diagnostiziert · `dependency_graph` kuerzt ohne Groesse/Quelle ·
`index` auf eine Datei `ok` mit 0 Dateien · `explain(line=99999)` erfindet Komplexitaet ·
`graph_query callers` liefert Importeure · `impact` (Dateiebene) zaehlt Referenzen ohne Dateien ·
`git_blame limit` quantisiert auf 3/5 Zeilen · `timeline max_commits=0` behauptet fehlende
Historie · sieben Ops verlangen „line oder symbol", das Schema sagt es nicht (kein `anyOf`) ·
`testgen framework=jest` erzeugt vitest-Import · `kind`-Enum (export/workspace_symbols) kennt
`trait`/`type` nicht · README ohne `op=`-Quickstart und ohne `CODE_INTEL_NAMESPACES=0` ·
Gate-Docstring nennt veraltete Zahlen (3.891/3.282 statt 3.952/3.255).

## Die 20 offenen R32-Punkte — Status nach Nachmessung

- **Bestaetigt:** C5 (definition out-of-range `ok` ohne Feld; `capsule line=-1` Null-Record),
  C7 (`blame limit=0` → 0 Zeilen, `limit=500` → 200 still), B10 (`prepare_rename`),
  B11 (`preset="gibtsnicht"` → `ok`, `text-fallback`), C17 (`metrics path=""` analysiert CWD),
  C19 (`format="text"` ignoriert), B9 (Echo 0/1/None uneinheitlich).
- **Widerlegt/neu formuliert:** C8 (search `/` scannt 5000 Dateien, kein „No matches bei 0";
  neu: `matches: null`), C11 (kein 181-Byte-Stub mehr, aber Kuerzung ohne Groesse),
  A14 (`code_format` hat `dry_run=True` als Default — die unveraenderte 0444-Datei war
  korrektes Preview, kein Befund), C12/C14 (Fixture zu klein, bleibt Code-Beleg).
- **Verschlechtert:** B7 (siehe oben).
- **Unveraendert offen, aber nicht neu gemessen:** C10 (Panel + `max_results=0`, 83 s),
  C13 (`workspace_summary` ohne Felder), C15 (Schema-Default 200 = Implementierungsdeckel,
  jetzt als S2 konkret), C16 (`0/-1` je Op anders), C18 (`query`-Feld vs. `op=query`).

## Widerlegte Hypothesen

- **String-Parameter generell ungeprueft:** stimmt fuer `string`/`array`, aber `integer`/
  `number`/`boolean` werden geprueft; unbekannte Enum-Werte lehnt der Dispatcher mit
  Werteliste ab (36 Werte live geprueft).
- **Alias-Felder still ignoriert:** unbekannte Keys landen in `ignored_fields`; `_raw` ist
  der einzige Alias.
- **Doku vs. Katalog:** 70/70 deckungsgleich, Profile 70/22/15/10/25 == `_profiles`.
- **`search` ohne `query`:** sauberer `fmt_err` mit Preset-Liste (kein „Invalid tree-sitter
  query") — der Subagent-Befund war an dieser Stelle falsch.
- **R9B-08 (`format` auf latin-1):** laeuft, Datei bleibt latin-1, Backup im zentralen
  Backup-Verzeichnis. Kein `UnicodeDecodeError` mehr.
- **Dateimodus:** `insert` 0600→600, `replace_body` 0755→755, `safe_delete` 0640→640;
  keine `.tmp`-Reste.
- **`merge_conflict_finder total=100`:** in meiner Fixture `total: 0` (nicht getrackte Datei);
  Subagent-Beleg (120 Marker, `total:100`) nicht unabhaengig reproduziert → nicht gemeldet.

## Empfehlung: Fixwelle 0.6.92 in drei Paketen

**Welle 1 — Guards (P1 + P2, kleinster Eingriff, groesster Effekt).**
`is_too_large`/`S_ISREG` in `_offsets.read_source` und `lsp/bridge/server._cached_read_lines`
(eine Stelle statt 18 Ops); `is_dir`-Guard in `workspace_summary`; `_TYPE_CHECKS` um
`string`/`array` erweitern; `.get`-Sentinel in `timeline`; `git_blame`-Argumenttypen;
`_fmt` escaped `msg` (auch im Panel-Modus). Damit fallen C1a, B2, A9, B1, B5, B6.

**Welle 2 — Schreibpfade `batch`.** Symlink-Schutz wie `_backup.py` (O_NOFOLLOW), Scan-Root
ohne `resolve()`, Backup ueber `write_source(..., backup=True)` statt `.bak` im Baum,
Schreibfehler → `status: partial` + `write_errors[]`, Sub-Result-Budget je Eintrag.
Damit C4, C5, C6, A1, plus die bekannte `.bak`-Hygiene.

**Welle 3 — Vertrag/Kosmetik.** `dependency_risk`-Kantenzaehlung, `docstring_generate`-
Generik-Split, `diagram_symbol`-Symbolauflösung, `tests_for_symbol`-Fallback,
`code_symbols` `truncated`/`total`/`status`, rename-Scanwurzel (B3), dann die P3-Liste.
Schema-Aenderungen nur mit Gegenkuerzung: das Eager-Budget hat 2 Tokens Luft.

## Umsetzung (0.6.92, 2026-12-06)

Alle drei Wellen umgesetzt. Gewaehlte Loesungen und Abweichungen von der Planung:

**Welle 1 (Guards).** Statt 18 Ops einzeln zu schuetzen, ist die Klassen-Heilung zentral:
`_limits.file_problem()` klassifiziert (`not_regular`/`too_large`/`unreadable`),
`_offsets.read_source`, `lsp/bridge/server._cached_read_lines`, `lsp/heuristics._read_file_safe`
und `pool.get_bridge` pruefen `S_ISREG`. FIFO-Probe: vorher rc=124 nach 8 s, jetzt
`OSError: not a regular file` bei allen acht geprueften Ops.
Zusaetzlich Catch-all im Namespace-Dispatcher (`_make_handler`) — jeder Handler-Fehler wird
`status: error` statt Traceback-Abbruch des Turns.

**Welle 2 (batch).** `.bak` ersetzt durch `write_source(backup=True)` ins zentrale Backup-Dir;
`abspath` statt `resolve()` (Symlink-Scanwurzel); `status: partial` + `write_errors[]`.
`batch`-Sub-Results haben jetzt ein eigenes Budget — vorher verschluckte `cap_output` ganze Eintraege.

**Welle 3 (Vertrag).** `import_edges = sum(len(v or ()))`; `_split_top_level` fuer Generika;
`diagram_symbol` behaelt explizites `symbol=`; `tests_for_symbol` mit Text-Fallback
(Wurzel = naechstes Elternverzeichnis mit `tests/`, max. 4 Ebenen — ohne Grenze lief `rglob`
bis `/home/jo` und lieferte fremde Testdateien); rename-Scanwurzel = Projektwurzel;
`migration` `anyOf(rules|rules_file)`; `batch_refactor` ohne `ts`-Default.

**Nebenbefund.** `tools/op_meta.py` fuehrte `migration` mit `required=('path','rules')` —
die statische Registry war die zweite Wahrheit und liess den Katalog-Drift-Test scheitern.
Mitkorrigiert, sonst waere der Schema-Fix nur halb angekommen.

**Schema-Budget.** Die neuen Texte kosteten 27 Tokens ueber dem Limit (4.918/4.900).
Gegenkuerzung: `batch_refactor`-Beschreibung und drei Parameter-Texte verdichtet → 4.891.

**Gate.** Ruff clean. Tests: 4.591 passed, 41 skipped (Basis 4.561 + 30 neue).
Angepasste Alt-Tests, die das alte Verhalten festschrieben: `test_risk_high_edge_count`
(Knoten statt Kanten, plus neuer Gegenfall), `test_batch` (`.bak`), `test_regression_panel_json`
(`status` im raw-Zweig), `test_code_migration` (required), `test_test_coverage`/`test_tool_edge_cases`
(Symbolname kommt jetzt immer aus dem AST).

## Stand je Befund (0.6.92, live verifiziert)

Behoben und deployt (19): C1a (FIFO, live: 0.00 s + „not a regular file“), C1 (`file_problem`
unterscheidet now not_regular), S1 (`status`), S2 (`truncated{dropped,of}` live an
`namespaces.py`: 148 Symbole, 113 gedroppt), B2, A9, B1, A1, C4, C5, C6, B6 (live:
`/tmp/nope[/x].py` → „Path not found“), B7-migration, B8, A2, A7, A3, A5, B3.

Bewusst offen (13, naechste Runde): B5 `git_blame` line+limit TypeError, S3 `matches:null`,
callers `self.method()`/Dekorator (B7 war doppelt vergeben — nur migration ist gefixt),
B10 `prepare_rename`, C11 `dependency_graph`-Groesse, A4 `index` auf Datei, A10 `explain`
Zeilenbereich, A11 `graph_query` callers/importers, A12 `impact` Dateiebene, A13
`blame`-Limit-Quantisierung, A14 `timeline max_commits=0`, B9 `line|symbol` anyOf,
B10 `testgen` jest.

## 0.6.93 — die 13 offenen Befunde

**Behoben (11):** A13 (blame `limit_capped`), B11 (unbekanntes Preset →
`status: error`, Vorabpruefung statt 51× `None`), B10 prepare_rename
(Symboltabellen-Fallback, `source: symbol-table`), B10 testgen (jest ohne
vitest-Import), A4 (index auf Datei → `fmt_err`), A11 (graph_query nennt
`granularity: file`/`edge_kind: import` + note), A12 (impact Dateiebene =
Umkehrkanten des Import-Graphen in `files`), A10 (explain-Zeile ausserhalb →
`fmt_err`), A14 (`max_commits < 1` → `fmt_err`, Schema `minimum: 1`), C11
(dependency_graph begrenzt selbst: 500 Kanten + `edge_count` + `truncated`),
B7b (callers: dritte Quelle `_callers_from_ast_tree`, `self.method()` und
`@decorator`).

**Nicht reproduzierbar (2):** B5 (`git_blame` line+limit TypeError — in 0.6.92
nicht mehr ausloesbar), S3 (`matches: null` — `results: []`, das Symptom kam vom
Preset-Pfad).

**Root-Cause B7b:** `_looks_like_call` haette `self.target()` per AST erkannt,
aber `code_references` lieferte die Zeile gar nicht (unaufgeloestes Symbol im
Probe-Repo, `identifier = ""`). Deshalb greift jetzt eine dritte Quelle direkt
auf `_ast_search_references` zu, mit Symboltabellen-Fallback fuer den Namen,
und wird *immer* zusaetzlich genommen — nicht nur bei leerem Ergebnis. Der
erste Versuch (`if not fallback`) brachte 1 statt 3 Treffern, weil der
Text-Fallback ja einen Treffer hatte.

**Schema-Budget:** 4.876/4.900 nach Kuerzung der blame-`limit`-Beschreibung
(die neuen Felder kosteten 24 Tokens).

## Methodik-Lehren

1. **Ein Fix an einer von vier Stellen ist keine Klassen-Heilung.** R32-C1 hat die Fundstellen
   geheilt, nicht den Helfer — R33 trifft dieselbe Luecke mit 18 Ops. Nach jedem Guard-Fix
   nach dem zentralen Lese-/Schreibhelfer suchen, nicht nach dem Befund-Ort.
2. **Der Dry-Run-Default taeuscht den Pruefer.** Mein erster Durchlauf meldete fuenf
   „Regressions", weil `insert_*`/`move`/`safe_delete`/`format` `dry_run=True` defaulten.
   Jede Schreibprobe explizit `dry_run=False` setzen und die Datei danach lesen.
3. **Live und Frischprozess unterscheiden sich im Ausgabemodus.** Der MarkupError trat live nur
   mit `format="panel"` auf, im JSON-Dispatcher gar nicht — beide Modi gehoeren in die Probe.
4. **Katalog-Namen != Gateway-Namen.** Im Frischprozess heissen die Ops
   `code_workspace_summary`, `code_index`, `code_docstring_generate`; `code_meta` ist nur der
   Gateway-Dispatcher. Falsche Namen sehen wie Plugin-Fehler aus (KeyError im eigenen Skript).

## Naechster Schritt

Fixwelle 0.6.92 nach Freigabe, Reihenfolge Welle 1 → 2 → 3, je Paket ein Regressionstest,
der ohne den Fix rot ist (FIFO-Probe als Testfall: `os.mkfifo` + `read_source` mit Timeout).
Gate wie immer: Pre-Commit 13 Punkte, Coverage ≥ 90 %, Schema-Budget 4 900 Tokens.
