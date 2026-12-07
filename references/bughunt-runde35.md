# Bughunt Runde 35 — code_intel

Datum: 2026-12-06 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `5ca445c` (VERSION 0.6.94,
Tag `v0.6.94`) · Live `~/.hermes/plugins/code_intel` 0.6.94 (identisch, `tools/symbol_tests.py`
vorhanden, keine `test_coverage`-Reste, keine alten pyc) · Hunt-Session `2ceaaacc-6f2` ·
Plan `2026-12-06-bughunt-runde-35-auf-dem-code-intel-plug`

Auftrag aus R34 („Naechster Schritt"): erstens den R34-Diff als Regressionskandidat pruefen,
zweitens die Aufruf-Flaeche mit Grenzargumenten abklopfen, drittens die in R33 offen gebliebenen
P3 nachmessen. Keine Fixwelle in dieser Runde.

## Baseline

| Pruefung | Ergebnis |
|---|---|
| Volle Suite (Dev-venv 3.13.5, `TMPDIR=/dev/shm`, `env -u PYTHONPATH`) | **4623 passed, 41 skipped, 10 warnings in 120,01 s**, RC 0 |
| Arbeitsbaum | clean (`git status --porcelain` leer), HEAD `5ca445c` |
| Screening `scripts/debug_all_ops.py --mode both` | **68 ok, 2 error, 0 semantisch auffaellig** (70 Ops) |
| Rot im Screening | `code_lsp.implementations`, `code_lsp.linked_editing` — seit R28 als legitime Leerantwort gefuehrt, Semantik siehe R35-T (Tiefenanalyse) |
| Auffaellig | `code_duplicates` reisst auf dem eigenen Repo zweimal das 60-s-Zeitbudget; Antwort ist inzwischen ehrlich (`status: partial`, `timed_out: true`, `warning`, `truncated.dropped/of`) — R9C-10 damit erledigt |
| Vorrunde | R34 (3 Befunde, Fixwelle 0.6.94) |

Rohdaten: `~/.hermes/cache/scratch/r35/proben.json` (83 Faelle aus sechs Proben-Skripten),
`probe_b.out`, `probe_c.out`, `probe_d2.out`, `probe_e.out`, `probe_f.out`.

## Proben-Harness

Frischprozess, weil der laufende Gateway gecachte Plugin-Module haelt:

    cd ~/.hermes/cache/scratch/r35
    env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins \
        HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 probe_f.py

Bootstrap: `build_catalog(register_ast, register_lsp)` liefert die 70 Op-Tools (Keys
`code_<op>`), `namespaces._make_handler(group, GROUPS[group]["ops"], cat)` die sieben
Dispatcher **mit** Validierung und Read-Tracking. Zwei Messfehler sind im Bericht als
WIDERLEGT vermerkt (falsche Naht: Op-Tool statt Dispatcher, `GROUPS`-Struktur).

Fixtures ausschliesslich unter `~/.hermes/cache/scratch/r35/fx/`; `git status --porcelain`
im Repo am Ende leer bis auf `references/`.

## Die 4 P2

**R35-01 `ignored_fields` meldet das Pflichtfeld `path`** — `callers`, `callees`,
`call_hierarchy`. Fehlt `line` **und** `symbol`, bricht der Handler ab, bevor er `path` liest.
`_ReadTrackingDict` zaehlt nur gelesene Felder, `_add_ignored` (`namespaces.py:465`) meldet
deshalb `ignored_fields: ["path"]` mit dem Hinweis *„this op does not read: path"* — auf dem
einen Parameter, der die Op ueberhaupt adressiert. Ein Agent, der dem Hinweis folgt, verliert
den Pfad. Beleg: `DISP['code_graph']({'op':'callers','path':MOD})`. Sweep ueber alle Ops mit
gesetzten Pflichtfeldern: genau diese drei. Testluecke: `tests/test_r10_ignored_fields.py:77`
prueft `test_required_fields_are_never_flagged` nur auf dem Erfolgspfad.
Fix: Pflichtfelder der Op aus der Meldung ausschliessen (oder `ignored` nur bei
`status: ok|partial` anwenden).

**R35-02 `symbol` neben gueltiger `line` wird hart abgelehnt** — `definition`, `references`,
`hover`, `highlight`, `type_hierarchy`. `_require_line` (`lsp/tools_handler.py:36`) prueft

    elif args.get("symbol"):
        return fmt_err(f"code_{op}: symbol is not supported here — …")

ohne zu sehen, ob eine brauchbare `line` daneben steht. Bis 0.6.93 wurde der Extra-Key still
ignoriert und die Antwort war korrekt; R34-E1 hat die Ablehnung eingefuehrt und damit einen
natuerlichen Aufruf (`line` **und** `symbol`, wie Modelle ihn formulieren) zum Fehler gemacht.
Beleg: `definition(path=MOD, line=9, symbol='target')` → `status: error`, ohne `symbol` → `ok`.
Der Test `tests/test_r34_line_guard.py:38` deckt nur `symbol` **ohne** `line` ab.
Fix: Ablehnung nur, wenn keine gueltige `line` vorliegt; Test fuer die Kombination.

**R35-03 `explain`: „line or symbol" dokumentiert, `symbol` nicht implementiert** — drei
Quellen der Wahrheit widersprechen sich: `op_meta._REQUIRED_ANY["explain"] = "line or symbol"`,
die Registry `_ROWS` (`tools/op_meta.py:55`) fordert `("path","line")`, und
`code_explain_tool(path, line, language)` (`tools/explain_extractor.py:18`) kennt gar kein
`symbol`. Folge: ueber den Dispatcher wird `symbol` abgelehnt („requires line … unbekannt:
symbol"), direkt am Op-Tool kommt **`status: ok` mit lauter Nullen** — `symbol: null`,
`signature: null`, `reference_count: 0`, `files_affected: 0`. Ein stiller Leerlauf, den ein
Agent als „kein Treffer" liest.
Fix: entweder `symbol` in `explain` implementieren (wie `capsule`, das ueber `locate_symbol`
aufloest) oder `_REQUIRED_ANY` und die Tool-Beschreibung korrigieren und `explain` ohne
`line` mit Fehler statt `ok` antworten lassen.

**R35-04 `git_blame` verliert Autor und Zeitstempel** — `_parse_blame_porcelain`
(`tools/blame.py:81`) setzt bei jedem Blockanfang `current = {}` und fuellt die Metadaten nur
aus den Zeilen, die im Block stehen. `git blame --porcelain` schreibt `author`,
`author-mail`, `author-time` aber **nur beim ersten Block eines Commits**; Folgezeilen
desselben Commits bestehen nur aus `<hash> <orig> <final> <group>`. Ergebnis: Zeile 8 eines
Commits hat den Autor, Zeilen 9–11 denselben `commit_hash` und `author: "Unknown"`,
`author_email: ""`, `timestamp: ""`. Beleg: `git_blame(_fmt.py, line=10, limit=4)` → Zeilen
9–11 alle `8f382481`, nur Zeile 8 mit `agentiker-code-intel`.
Fix: Metadaten-Cache pro `commit_hash`, beim neuen Block aus dem Cache vorbelegen; die
`group_size` aus der Kopfzeile ist ebenfalls verfuegbar.

## Die 3 P3

**R35-05 `blamed_lines` ueberschreitet `limit`** — bei `line > 0` rechnet
`code_git_blame_tool` `context = max(1, limit // 2)`, `start = line - context`,
`end = line + context` (`tools/blame.py:176-180`), also `2*context+1` Zeilen. `limit=4`
liefert 5 Zeilen und meldet `limit: 4, limit_requested: 4, blamed_lines: 5`; `limit=1`
liefert 3. Entweder Feld umbenennen (`context_lines`) oder `end = start + limit - 1`.

**R35-06 `search`: `max_results=0` und `-1` bedeuten „alles"** — beide liefern 486 Treffer,
kommentarlos; bei `symbols` fallen beide still auf den Default zurueck. Das widerspricht der
R12-08-Entscheidung fuer `blame` („negative Werte sind keine Kurzform fuer alles").
Zusaetzlich meldet `search` bei Kappung nur `truncated: true`, waehrend `symbols` und
`duplicates` `{dropped, of, hint}` liefern.

**R35-07 `kind`-Enum driftet** — `export` und `workspace_symbols` kennen `type` und `trait`
nicht, `symbols` schon. Die Enum-Pruefung im Dispatcher lehnt dort ab, was beim Nachbar-Op
gueltig ist. Seit R33 offen, hier bestaetigt.

## Die 1 INFO

**R35-08 Skill-Referenz nennt umbenanntes Modul** — `skills/references/handler-raw-contract.md:18`
fuehrt `code_tests_for_symbol_tool` unter `tools/test_coverage.py`; seit R34-E3 heisst die
Datei `tools/symbol_tests.py`. Nur diese eine lebende Doku ist betroffen — CHANGELOG und die
`references/bughunt-*`-Berichte sind historisch korrekt und bleiben.

## Offen aus Vorrunden (unveraendert)

| Befund | Stand in R35 |
|---|---|
| R32-C17 `metrics path=""` analysiert das Arbeitsverzeichnis | reproduziert, weiter still |
| R33-B9 `line|symbol` ohne `anyOf` im Schema | reproduziert: kein Schema nennt die Alternative, nur der Fehlertext |
| R33-S3 `matches: null` bei `search` | siehe WIDERLEGT — kein Vertrag verlangt `matches` |

## WIDERLEGT

- **„Der R34-Rename hinterlaesst tote Importe"** — alle fuenf Stellen importieren
  `tools.symbol_tests`, `analysis.py`/`impact.py`/`code_tools.py`/`__init__.py` sind
  umgestellt, Live-Deploy enthaelt `symbol_tests.py` und keine `test_coverage`-pyc.
- **„`format=text` wird ignoriert"** (R32-C19) — `_fmt.normalize_mode` loest `text` als
  Panel-Alias auf; `json`→JSON, `panel`/`text`→Rich-Panel. Bei Ops, die `format` selbst
  deklarieren (`dependency_graph`: `mermaid|tree`), gewinnt das Op (`namespaces.py:684-690`).
- **„`search` ohne Treffer liefert `matches: null` als Defekt"** (R33-S3) — der Key heisst
  `results`; `matches` existiert in keiner Doku und kein Handler schreibt ihn. Altlast,
  kein Fehler.
- **„`index` auf eine Datei ist ein stiller Fehlschlag"** — klare Fehlermeldung mit
  Ausweich-Op (`code_search op=overview`), R33-A4 haelt.
- **„`timeline max_commits=0` behauptet fehlende Historie"** — der Dispatcher lehnt vorher
  mit „requires line" ab; die R33-A14-Reparatur ist ueber den Dispatcher unerreichbar, aber
  es gibt kein Fehlverhalten.
- **„Sweep ueber alle 70 Ops findet Dutzende falsche `ignored_fields`"** — erster Sweep
  lieferte 0, weil `_ReadTrackingDict` nur im Dispatcher-Pfad greift; korrekt gemessen sind
  es genau drei Ops (R35-01).

## Zwischenbilanz meiner Achse

9 Befunde: 4×P2, 3×P3, 1×INFO, plus 3 bestaetigte Altlasten. Der R34-Diff war in der Sache
richtig (kein stiller `status: ok` mehr), greift aber zu hart (R35-02) und hat die
`ignored_fields`-Falschmeldung nur sichtbarer gemacht (R35-01). Die schwersten Funde liegen
ausserhalb des R34-Diffs: `git_blame` (R35-04) und `explain` (R35-03) liefern plausible,
aber falsche Daten bzw. einen stillen Leerlauf.

## Tiefenanalyse

Zwei Subagenten, je eigene Fixtures (`~/.hermes/cache/scratch/r35-lsp/`, `r35-write/`), je
Frischprozess. Die fuenf schwersten Claims habe ich unabhaengig nachgemessen
(`~/.hermes/cache/scratch/r35/verify_p1.py` → `verify.json`); Spalte *Beleg* sagt, was
verifiziert ist und was Subagent-Beleg bleibt.

### Achse LSP

| ID | Befund | Sev | Ursache | Beleg |
|---|---|---|---|---|
| R35-L1 | `type_hierarchy` liefert fuer Python/TS immer `(none)` — AST-Fallback ist tot | **P1** | `lsp/tools_core.py:843` `from .code_tools import …` — `lsp/code_tools.py` existiert nicht (richtig: `from ..code_tools`), `except Exception` + `logger.debug` verschluckt | verifiziert: `class Child(Base)` → `(none)/(none)`, `ls lsp/code_tools.py` fehlt |
| R35-L2 | Subtypes bleiben fuer Wurzelklassen leer | **P1** | `tools/type_hierarchy.py:124` sucht den Zielnamen mit dem `extends`-Query, der nur Klassen **mit** Basisklasse matcht | verifiziert: `class Base` mit `Child(Base)` → `Subtypes: (none)` |
| R35-L3 | Supertypes nennen die Zeile des Kindes | P2 | `type_hierarchy.py:73` nutzt `class_def` des Kindes fuer `start_point` | Subagent |
| R35-L4 | Qualifizierte Basen (`collections.abc.Sized`) fallen aus | P2 | Query verlangt `(identifier)`, kein `attribute` (`type_hierarchy.py:19`) | Subagent |
| R35-L5 | `implementations`/`linked_editing`/`type_definition`: leeres Ergebnis = `status: error`; ein Timeout wird als „kein Interface" ausgegeben | **P1** | `lsp/extra/definition.py:199-203` u.a. `if not locs: return fmt_err(...)`; `last_failure()` wird nicht gelesen (Bridge laeuft `strict=False`) | Symptom verifiziert (Screening-Rot), Timeout-Teil Subagent |
| R35-L6 | `implementations` meldet „Path not found" fuer eine existierende Datei | P2 | `definition.py:213` faellt nach dem Skip-Block in die Copy/Paste-Meldung | Subagent (Mock-Bridge) |
| R35-L7 | `_location_to_dict` erfindet eine Location, wenn `uri` fehlt | P2 | `lsp/bridge/pool.py:319` prueft `uri`/`range` nicht, `_uri_to_path(None)` → `""` | Subagent |
| R35-L8 | `diagnostics`: leere `publishDiagnostics`-Liste gilt als „server unavailable" — 0 Fehler ist nicht von „nicht geprueft" zu unterscheiden | **P1** | `lsp/tools_core.py:521` `if cached:` (leere Liste ist falsy) → Heuristik-Zweig; `heuristics.py:455` setzt die Warnung unbedingt | Code gelesen + Subagent (pyright findet 1 Fehler, pylsp meldet 0) |
| R35-L9 | `inlay_hints` vertauscht Pfad- und Sprachmeldung | P2 | `tools_core.py:249`/`:260` vertauscht | Subagent |
| R35-L10 | `signatures`: „No LSP bridge for None" | P3 | `lsp/extra/signatures.py:63`/`:73` | Subagent |
| R35-L11 | `prepare_rename`: `line=0` → `ok`/`renameable:false`; `renameable` ist eine AST-Behauptung, kein LSP-Urteil (pylsp implementiert `prepareRename` nicht) | P2 | `lsp/extra/completion.py:791-797`, Fallback `:703-742` | Subagent |
| R35-L12 | `prepare_rename`-Fallback: `character` 0-basiert im 1-basierten Feld, `range` anders definiert als im LSP-Zweig | P3 | `completion.py:732` (`signature.find(...)`) | Subagent |
| R35-L13 | `character`-Semantik je Op verschieden: `references(0)` → Auto-Erkennung, `hover(0)` → Fehler; `400` teils Fehler, teils Treffer | P3 | Auto-Erkennung nur in `references`/`definition`; Bereichspruefung nur in `hover` | Subagent |
| R35-L14 | R34-Guard deckt 7 LSP-Ops nicht ab — `line=0` geht als `-1` an den Server | P3 | `_require_line` fehlt in `implementations`, `type_definition`, `linked_editing`, `prepare_rename`, `completion`, `selection_range`, `signatures`; Dispatcher akzeptiert 0 | Subagent |
| R35-L15 | `references`-Fallback ignoriert `include_declaration`, anderes Payload, falsche „unavailable"-Warnung bei 0 Treffern | P3 | `tools_core.py:484-491` | Subagent |
| R35-L16 | `diagnostics` liefert 0-basierte Ranges, alle anderen Ops 1-basierte Zeilen | P3 | `tools_core.py:528-536` ohne `+1`-Konvertierung | Subagent |
| R35-L17 | Off-by-one: 1-basierte Zeile geht an die 0-basierte Spaltenerkennung | P3 | `tools_core.py:577` ← `call_hierarchy.py:242` | Subagent |
| R35-L18 | Subtypes-Scan laeuft rekursiv ueber das Elternverzeichnis, ohne Cap/Timeout (Symlinks doppelt) | P2 | `type_hierarchy.py:256` + `:168` | Subagent (783 Dateien/1,66 s, extrapoliert Minuten auf `/home/jo`) |
| R35-L19 | Auto-Install blockiert den Aufruf bis 120 s pro Kommando (opt-in) | P3 | `lsp/bridge/pool.py:147` | Subagent (Installer gepatcht) |
| R35-L20 | `semantic_tokens`: rohes `data` ohne Legende, Leerergebnis als `status: info` | P4 | `lsp/extra/tokens.py:68` | Subagent |

### Achse Schreibpfade

Ausgangsannahme widerlegt: `insert_*`/`move`/`safe_delete` gehen **nicht** mehr ueber
`write_bytes`, sondern ueber `write_source` — latin-1, CRLF, 0444, Symlink-Guard und
Atomaritaet/Rollback halten (14 Gegenproben, siehe WIDERLEGT). Die Defekte liegen woanders.

| ID | Befund | Sev | Ursache | Beleg |
|---|---|---|---|---|
| R35-W1 | `batch_refactor` schreibt teilweise und behauptet „es wurde nichts geaendert" | **P1** | `tools/batch.py:743-749` fester Fehlertext; `:864` zaehlt aus dem Vorab-Scan, nicht am Dateisystem | verifiziert: 0444-Datei im Set → `status: error` + „nichts geaendert", `a.py`/`b.py` enthalten `return 2` |
| R35-W2 | `move`: Namenskollision im Ziel wird still zur zweiten Definition | **P1** | `move.py:102-110` haengt unconditional an; keine Kollisionspruefung | verifiziert: 2× `def helper`, `helper(10)` = 20 statt 11, `status: ok` |
| R35-W3 | `move` nimmt Importe nicht mit — Ziel kompiliert, scheitert zur Laufzeit | **P1** | `move.py:218-227` verschiebt nur die Symbolspanne, kein Namensabgleich | verifiziert: `dump()` → `NameError: name 'json' is not defined`, `status: ok` |
| R35-W4 | UTF-16/UTF-32: `safe_delete`/`insert`/`move` zerstoeren die Datei und melden Erfolg | **P0** | `ast_edit_tools/base.py:38` rechnet die Offset-Map mit `len(char.encode(encoding))` — BOM-Codecs zaehlen 4 Byte pro Zeichen; `insert.py:79` kodiert das Fragment mit dem Datei-Codec (BOM mitten im Stream) | verifiziert: 94 → 12 Byte, `status: ok`/`success: true`, Resttext `'rn 2\n'` |
| R35-W5 | `insert_before`/`insert_after` auf UTF-8-BOM-Dateien immer „Refused, result would not parse" (zweites BOM in der Dateimitte), waehrend `replace_body`/`move`/`safe_delete` dort funktionieren | P2 | `insert.py:79`/`:196` `block.encode(encoding)` mit `utf-8-sig` | Subagent |
| R35-W6 | latin-1-Datei mit PEP-263-Cookie: UTF-8-Bytes landen in einer als latin-1 deklarierten Datei (Mojibake) | **P1** | `_offsets.py:108-127` `detect_encoding` liest den Cookie nie | Subagent (`tgt.pfeil.__doc__` → `'Zeigt â\x86\x92 rechts.'`) |
| R35-W7 | `move`: nicht kodierbares Zeichen kommt als roher `UnicodeEncodeError` durch | P2 | `move.py:104` ohne `try/except` | Subagent (gleicher Fall bei `insert` hat eine gute Meldung) |
| R35-W8 | Shebang gilt als Symbolkommentar: `insert_before` schiebt Code darueber, `safe_delete` loescht sie | P2 | `base.py:288-300` `line.startswith(b"#")`, nur der Coding-Cookie ist geschuetzt | Subagent |
| R35-W9 | `migration`: Schreibfehler einzelner Dateien bleibt `status: ok`, `errors: 0` | P2 | `migration.py:314-323` sammelt in `rule_errors`; `:352` schaltet `partial` nur an `errors` | Subagent |
| R35-W10 | `migration`: unbeschreibbares Backup-Ziel wird still ignoriert, Write laeuft | P3 | `_offsets.py:224` `backup_file` schluckt `OSError`, `write_source` liest `None` als „kein Backup" | Subagent |
| R35-W11 | `action`: `WorkspaceEdit` dateiweise, Teilfehler → `applied: true`/`status ok`, kein Rollback | P3 | `lsp/extra/actions.py:60-99`, `:191-196` | Subagent |
| R35-W12 | `batch_refactor` legt im ast-grep-Pfad keine Backups an, obwohl Docstring und Schema sie zusagen | P3 | `batch.py:646`/`:925` vs. `:822-860` (Backup nur im Fallback) | Subagent |
| R35-W13 | `insert_after` klebt an den Vorgaenger, danach bis zu drei Leerzeilen | P4 | `insert.py:192-194` | Subagent |

### Tiefenanalyse: WIDERLEGT

LSP: Percent-Encoding in `file://`-URIs (Leerzeichen/Umlaut-Pfade funktionieren mit pylsp und
pyright), Symlinks brechen die Aufloesung nicht (nur der Subtypes-Scan zaehlt doppelt),
Nicht-Code-Dateien und leere/binaere Dateien stuerzen nicht ab, kein Op haelt gar kein
Zeitbudget (15 s Request, 10 s Diagnostics; Restrisiko nur R35-L18/L19), `prepare_rename`
wirft nicht, `type_hierarchy` versucht fuer Python keinen LSP-Pfad.

Schreibpfade: latin-1 bleibt latin-1 (insert/safe_delete/move, 0 UTF-8-Sequenzen), CRLF bleibt
CRLF (insert/safe_delete/move/format/batch), 0444 wird nicht zu einem Fehler und der Modus
bleibt erhalten, Symlinks werden mit klarer Meldung abgelehnt (Ziel unveraendert), Atomaritaet
haelt (0555-Verzeichnis → Datei byte-identisch, kein `.tmp`-Rest; `move` rollt bereits
geschriebene Dateien zurueck), dekorierte Symbole und Symbole nach Docstring/`__future__` werden
korrekt positioniert, `safe_delete` entfernt Dekorator und Docstring und laesst die Datei
parsebar, `format`/`action` erhalten Kodierung und Zeilenenden.

## Bilanz

41 Befunde: **1×P0, 8×P1, 17×P2, 13×P3, 2×INFO** — plus 3 bestaetigte Altlasten und
21 widerlegte Verdachte (7 aus meiner Achse, 14 aus den Schreibpfaden). Der R34-Diff war in der
Sache richtig (kein stiller `status: ok` mehr), greift aber zu hart (R35-02) und hat die
`ignored_fields`-Falschmeldung sichtbarer gemacht (R35-01). Die schweren Funde liegen
ausserhalb: `git_blame` (R35-04) und `explain` (R35-03) liefern plausible falsche Daten,
`type_hierarchy` ist fuer Python/TS tot (R35-L1/L2), `diagnostics` kann 0 Fehler behaupten
(R35-L8), und in den Schreibpfaden stehen stiller Datenverlust (R35-W4) und Teilwrites mit
falscher Erfolgsmeldung (R35-W1/W2/W3).

Vorschlag fuer die Reihenfolge der Fixwelle: R35-W4 (Datenverlust) → R35-W1/W2/W3 (stille
Teilwrites) → R35-L1/L2 (toter Op) → R35-L8 (Gate-Sicherheit) → R35-02/W5 (BOM-Insert) →
R35-01/03/04 (irrefuehrende Antworten) → Rest.

Reproduktion: `~/.hermes/cache/scratch/r35/` (meine Achse, `proben.json` + `verify.json`),
`r35-lsp/verify_all.py`, `r35-write/` (Subagenten-Fixtures). Im Repo wurde nur diese
Berichtsdatei angelegt.

## Fixwelle 0.6.95 — nur P0/P1

Behoben, je mit Regressionstests (`tests/test_r35_*.py`, 55 Tests):

| Befund | Umsetzung | Beleg nach dem Fix |
|---|---|---|
| R35-W4 (P0) | `_offsets.check_edit_encoding` + `base._edit_encoding_problem`, Guard in `insert_*`/`safe_delete`/`replace_body`/`move` (nicht in `write_source` — `format` kann UTF-16 korrekt schreiben) | UTF-16-save_delete: `status: error`, 94 → 94 Byte |
| R35-W1 | `batch._snapshot_files`/`_files_changed_since`; Fehlerpfad liefert `status: partial` + `files_changed_by_failed_run`, Erfolg zaehlt am Dateisystem | 0444-Set: `partial`, `files_actually_changed: 1`, nennt `a.py` |
| R35-W2 | Kollisionspruefung gegen den Ziel-AST in `code_move_tool` (auch im Dry-Run) | `status: error`, Ziel behaelt 1 Definition |
| R35-W3 | `move._missing_imports` (Python, `ast`), `missing_imports` + `status: partial` | `missing_imports: [{name: json, import: "import json"}]` |
| R35-L1 | `lsp/tools_core.py`: `from ..code_tools` | `via AST analysis` erscheint, Supertypes gefuellt |
| R35-L2 | `type_hierarchy._class_name_at_line` als Fallback | `Base` listet `Child`, `Child` listet `Grand` |
| R35-L8 | `cached is not None` + `lsp_answered` | leere Server-Antwort → `method: lsp`, `diagnostic_count: 0`, keine Warnung |
| R35-L5 | `heuristics.empty_lsp_answer` in `implementations`/`type_definition`/`linked_editing` | leer → `ok` + Notiz; frischer `last_failure` → `error` mit `kind` |
| R35-W6 | `_offsets._cookie_encoding` (PEP 263, BOM gewinnt) + sauberer `UnicodeEncodeError` in `move` | latin-1-Ziel mit `→`: `error` mit Codec und Zeichen, Ziel unberuehrt |

Drei bestehende Tests kodierten den alten Vertrag und wurden auf die neue Semantik
umgestellt (`test_batch.py::test_non_dry_run_with_ast_grep`,
`test_lsp_extra_tools.py::test_linked_editing_empty_result`,
`test_bughunt_r30_fixes.py::test_error_message_names_implementations`); ein
`write_source`-Test prueft jetzt, dass die Kodierung dort weiter funktioniert.

Stand: Suite 4678 passed / 41 skipped (Dev-venv), Release-Suite in der Laufzeit-Env
4666 passed / 43 skipped, 15/15 Pre-Commit-Checks, Tag `v0.6.95`, live deployed.
Die P2/P3-Gruppe aus der Bilanz bleibt offen.

## Fixwelle 0.6.96 — P2/P3-Gruppe

Behoben (Regressionstests in `tests/test_r35_p2_contract.py`,
`test_r35_p2_blame.py`, `test_r35_p3_output.py`, `test_r35_s_rest.py` — 57 Tests):

| Befund | Umsetzung |
|---|---|
| R35-01 (P2) | Pflichtfelder der Op sind von `ignored_fields` ausgenommen |
| R35-02 (P2) | `symbol` neben gueltiger `line` ist wieder erlaubt (Ablehnung nur ohne brauchbare `line`) |
| R35-03 (P2) | `explain` loest `symbol` via `resolve_symbol_position`; ohne Treffer Fehler mit Ausweich-Op, Antwort enthaelt `path`/`line` |
| R35-04 (P2) | `meta_cache` pro `commit_hash` fuellt `author`/`author_email`/`timestamp` der Folgebloecke |
| R35-05 (P3) | Fenster `start + limit - 1`, `context_start`/`context_end` aus derselben Rechnung |
| R35-06 (P3) | zentrale Regel in `_validate_params`: negativ = Fehler, 0 = unbegrenzt + `max_results_note`; Kappung -> `match_count_is_capped` + `hint` |
| R35-07 (P3) | `export`/`workspace_symbols` kennen `type` und `trait` (Test: alle drei Deklarationen gleich) |
| R35-08 (INFO) | Skill-Referenz nennt `tools/symbol_tests.py` |
| R35-L3 (P2) | `_declaration_line` nennt die Elternklasse, `null` wenn nicht in der Datei |
| R35-L6 (P2) | `implementations` nennt unaufloesbare Locations statt „Path not found" |
| R35-L7 (P2) | `_location_to_dict` ohne `uri` -> benannter Fehler statt leerer Pfad |
| R35-L9 (P2) | `inlay_hints`-Meldungen nicht mehr vertauscht |
| R35-L10 (P3) | `signatures`: „Cannot detect language" statt „No LSP bridge for None" |
| R35-L11/L14 (P2/P3) | `line`-Guard zentral im Dispatcher fuer alle Ops mit `line` in der Pflichtliste |
| R35-L16 (P3) | `one_based_diagnostics` fuer LSP-Cache und AST-Fallback, plus `line`/`line_base` |
| R35-L18 (P2) | Subtypes-Scan: 2.000 Dateien / 2 s |
| R35-W5 (P2) | `_encode_fragment` kodiert ohne BOM |
| R35-W8 (P2) | Shebang wie Coding-Cookie geschuetzt |
| R35-W9 (P2) | `file_errors` im Report, `status: partial` |
| R35-W10 (P3) | Backup-Fehler loggt Warnung |

Zwei Alt-Tests kodierten den alten Vertrag und wurden im selben Commit umgestellt:
`test_code_migration.py::test_write_failure` (jetzt `partial`) und
`test_custom_tools.py::TestCodeExplainTool` (Capsule-Mock ohne `line`).

Der Blame-Test war zuerst hook-abhaengig: das Fixture putzt `GIT_DIR`, aber
`code_git_blame_tool` laeuft im selben Prozess und erbte es — zusaetzlich prueft der
Test jetzt „Autor ist nicht leer/Unknown" statt eines festen Namens, weil der Hook
`GIT_AUTHOR_*` aus der Umgebung setzt.

Offen und begruendet: R35-L4 (qualifizierte Basen), R35-L12/L13 (`character`-Semantik),
R35-L15 (`references`-Fallback ohne `include_declaration`), R35-L17 (Spalten-Off-by-one),
R35-L19 (Auto-Install-Blockade, opt-in), R35-W11 (`action` ohne Rollback), R35-W12
(`batch_refactor`-Backups im ast-grep-Pfad), R35-W13 (P4).

Stand: Suite 4735 passed (Dev), 4723 passed in der Hook-Laufzeit-Env, Commit 35afa97,
Tag `v0.6.96`, live deployed, Forgejo + GitHub gepusht, Release veroeffentlicht.
