# Bughunt Runde 26 — code_intel

Datum: 2026-12-03
Basis: 0.6.81 (HEAD 4143a27), Werkstatt `/home/jo/dev/plugins/code_intel`
Scout-Session: `900903f3-0c5`
Vorrunde: R25-Analyse + Fixwelle 0.6.81 (9 Befunde, Commit bc5ee77)

## Messebene

| Kanal | Ergebnis |
|---|---|
| Baseline im Repo | **4352 passed, 41 skipped** in 120 s (`env -u PYTHONPATH … venv/bin/python3 -m pytest -q --no-cov`) |
| Werkzeug-Live-Probe | `code_search op=overview/symbols` gegen Repo-Dateien liefert Symbole (Tree-sitter vorhanden), Live-VERSION = 0.6.81 = HEAD |
| Vakuum-Probe R25 | Testdatei aus 0.6.81 im 0.6.80-Worktree: **18 failed / 18** — keine Vakuum-Tests |
| Guard-Matrix | 42 Kommandos, davon 24 mit fester Erwartung: **24/24 korrekt**; 18 Grenzfälle |
| Deklarations-Matrix | 7 Sprachen, je ~15 Formen; Lücken einzeln isoliert (`scratch/r26/varianten.py`) |
| Pattern-Scan | 63 Treffer, alle geprüften widerlegt (siehe „Widerlegt") |

Reproduktionen: `scratch/r26/{probe_kinds,varianten,guard_matrix}.py`, Rohdaten in
`scratch/r26/{vakuum,queries,guard,scan}.md`. Alle Befunde sind selbst nachgestellt.

## Befunde

### R26-01 (P2) Guard-Bypass: `_ALLOWED` gilt global statt je Segment
`hooks.py:644` prüft `_ALLOWED.search(low)` auf dem **ganzen** Kommando, bevor
segmentiert wird. Jede Verkettung mit `git`, `pytest`, `/etc/` oder `/var/log/`
öffnet damit alle übrigen Segmente.

    classify("git status --short; cat src/app.py")      -> allow
    classify("pytest -q; cat hooks.py")                 -> allow
    classify("cat /etc/nginx/nginx.conf; cat src/app.py")-> allow

Root-Cause: `_ALLOWED` ist als Kontext-Ausnahme für ein *Kommando* gedacht, wird aber
für beliebig verkettete Zeilen angewandt. Fix: Ausnahme nur für das Segment, das sie
trägt (gleiche Segment-Schleife wie der Lese-Zweig), oder `_ALLOWED` erst nach dem
Split je Segment prüfen.

### R26-02 (P2) Guard-Bypass: `git grep` wird nie als Code-Scan erkannt
`_GREP` trifft `git grep`, aber die Rekursiv-Erkennung (`hooks.py:661`) kennt nur
`grep -r` und `rg`. Ohne Source-Endung außerhalb von Quotes bleibt es bei `allow`;
`git grep` ist aber immer rekursiv.

    classify("git grep -n 'def '")              -> allow
    classify("git grep -n 'def ' -- '*.py'")    -> allow

### R26-03 (P2) R25-01-Fix fehlt in overview und ast_edit
`overview.py:131` und `ast_edit_tools/base.py:128` rufen `_classify_symbol_kind(def_node)`
ohne `name_node`. Damit greift der R25-01-Fix (Deklarator dieses Symbols statt Statement)
dort nicht — nur `symbols.py:143` und `symbols_extractor.py:168` reichen den Namen durch.

    "const a = 1, f = () => 2, b = 3;"
      code_search op=overview -> a=function, f=function, b=function   (falsch)
      code_search op=symbols  -> a=variable, f=function, b=variable   (richtig)

Folge für den meistgenutzten Op: `kind`-Filter liefern die falschen Treffer, und der
Guard-Hinweis (`_replacement_payload`) zeigt den falschen Baum. Fix: `name_node` an
beiden Stellen durchreichen (Servername bleibt kompatibel, Parameter hat Default).

### R26-04 (P3) Guard: gequotetes Redirect-Ziel wird nicht geprüft
Der R25-03-Check läuft auf `_strip_quoted(raw_seg)` (`hooks.py:684-687`). Steht das
Ziel in Quotes, ist es vor dem Regex entfernt.

    while read l; do echo "$l"; done < "src/app.py"   -> allow
    while read l; do echo "$l"; done < src/app.py     -> block

### R26-05 (P3) Heredoc-Erkennung kennt weder Backslash- noch Bindestrich-Delimiter
`_heredoc_delimiter` (`hooks.py:549`) akzeptiert `[A-Za-z_][A-Za-z0-9_]*` mit
optionalem Quote. Gültige Shell-Heredocs fallen durch — mit zwei Folgen: der Body wird
als Shell gewertet (Fehlblockade) oder als Text gestrippt, obwohl er ausgeführt wird
(Bypass).

    cat <<\EOF … cat src/app.py … EOF              -> block   (Text, kein Lesen)
    cat <<'END-OF-TEXT' … cat src/app.py …         -> block   (Text)
    bash <<'EOF' \n cat src/app.py \n EOF          -> allow   (Body wird ausgeführt)

### R26-06 (P3) Guard: Pfad im Schleifenkopf, Lesen im Rumpf bleibt frei
`_split_segments` trennt am Semikolon; der Pfad steht dann im einen, `cat` im anderen
Segment. Die Segmentprüfung findet keinen Pfad mehr.

    for f in src/*.py; do cat $f; done   -> allow

### R26-07 (P3) Guard-False-Positive: `sed -i` hinter dem Script
`_SED_EDIT` (`hooks.py:455`) erwartet `-i` direkt nach `sed`. `sed 's/x/y/' -i datei`
ist ein In-Place-Edit (schreibt, liest nichts) und wird geblockt.

### R26-08 (P3) JavaScript: private Klassenfelder fehlen
`field_definition` matcht `property_identifier`; private Felder tragen
`private_property_identifier`.

    class K { #priv = 3; static #sp = 4; method() {} } -> K:class, method:method

### R26-09 (P3) JavaScript: Destructuring-Deklarationen liefern kein Symbol
Objekt- und Array-Muster erzeugen keinen Treffer; der Deklarator-Block verlangt einen
`identifier` als Namen.

    const { d1, d2: d3 } = obj; const [d4, ...d5] = arr;  -> <leer>

### R26-10 (P3) TypeScript: `declare function` fehlt
R25-05 deckte `declare const/class/namespace` ab; `declare function df(): void;` hängt
in `function_signature` und wird nicht erfasst (dc und DC werden korrekt geliefert).

### R26-11 (P3) Go: `var ( … )`-Gruppen liefern kein Symbol
`var_spec` steht in `_NODE_KIND_MAP`, der Go-Query matcht aber nur `var_declaration`.
R25-04 hat const-Gruppen gefixt, var-Gruppen nicht.

    var ( V1 = 1 )      -> <leer>
    var ( V1, V2 int )  -> <leer>
    var A, B = 1, 2     -> A:variable, B:variable
    var V = 1           -> V:variable

### R26-12 (P3) Rust: `static`, `union`, `macro_rules!` fehlen
`static S: i32 = 1;` ist unsichtbar (nur `const C` erscheint), `union U { … }` und
`macro_rules! mac { … }` ebenfalls.

### R26-13 (P3) Java: Konstruktoren, `record`, `@interface`, Default-Methoden fehlen
`constructor_declaration`, `record_declaration` und `annotation_type_declaration`
fehlen in Query und `_NODE_KIND_MAP`; Default-/Static-Methoden in Interface-Bodies
werden nicht erfasst.

    class C { C() {} void m() {} }                       -> C:class, m:method
    record R(int x) {}                                   -> <leer>
    @interface Ann {}                                    -> <leer>
    interface I2 { void m(); default void d() {} }       -> I2:interface

### R26-14 (P3) Python: Tuple-Zuweisung `x, y = 1, 2` fehlt
Nur die einfache Zuweisung daneben erscheint (`z:variable`); das Muster-Ziel
(`pattern_list`) erzeugt kein Symbol.

### R26-15 (P3) Unbekannter `language`-Wert liefert still eine leere Liste
`_setup_query` gibt bei unbekanntem Key `None` zurück, `extract_symbols` daraus `[]`.
`language="py"` statt `"python"` sieht wie „keine Symbole" aus — kein Fehler, kein
Hinweis. Gleiches Muster bei `detect_language`, wenn die Endung unbekannt ist.

### R26-16 (P3) `replace_body` verweigert Dateien mit UTF-8-BOM
Die Datei wird als Ganzes geparst; das BOM erzeugt `SyntaxError: U+FEFF` und der
Aufruf endet mit `status: error` (Datei bleibt unverändert — das Verhalten ist sicher,
nur unnötig restriktiv). Ohne BOM geht derselbe Aufruf. Betroffen: UTF-8-SIG-Dateien
(Windows-Editoren).

### R26-17 (P3) `code_edit` verspricht `.bak`, schreibt aber keins
Schema-Text bei `dry_run=False`: „write changes and create .bak backup files".
Nach einem erfolgreichen `replace_body` existiert keine `.bak`-Datei. Entweder
implementieren oder die Zusage streichen.

### R26-18 (P3) Guard-Ersatzleistung endet mitten im Symbol, `depth` wirkungslos
`_replacement_payload` schneidet hart auf 1800 Zeichen (`hooks.py:762`). Der Textbaum
von `code_overview_tool` ist bei `tools/base.py` 3264 Zeichen; der Schnitt endet mit
`…_init_langu`. Zusätzlich ignoriert `code_overview_tool` den Parameter `depth`
vollständig (0/1/2 -> identische 3264 Zeichen), während der Dispatcher-Op ihn kennt.

## Widerlegt

| Verdacht | Urteil | Grund |
|---|---|---|
| S023 Command Injection (P0) `_fallback_worker.py:6` | falsch | `subprocess` ohne `shell`, Argumente sind interne tempfile-Pfade |
| S022 Path Traversal (P1) `_fallback_worker.py:22` | falsch | in/out-Pfade kommen aus dem eigenen Elternprozess |
| S024 weak hash (P2) `lsp/bridge/server.py:381/1526` | falsch | sha1 als Dokument-Hash für LSP-Sync, kein Krypto |
| C007 print() `review_assistant.py:104` | falsch | Treffer ist ein String-Literal mit `print(`/`logger.debug(` |
| C011 assert `heuristics.py:445/482` | INFO | Type-Narrowing nach `is None`-Guard |
| C009 except: pass (7x) | INFO | Best-effort-Aufräumen (Cache, pidfile) |
| C021 duplicate blocks (3x) | INFO | gewollte tsx/typescript-Fallback-Paare |
| R25-Fixwelle als Vakuum | widerlegt | 18/18 Tests im 0.6.80-Worktree rot |
| R25-02/03 als Regression | widerlegt | 24/24 Kernfälle der Guard-Matrix korrekt |
| CRLF/BOM beim Schreiben zerstört | teilweise | CRLF + Umlaute bleiben intakt; BOM verweigert (R26-16) |
| `code_search op=overview` mit `depth=1` als Vertragsbruch | kein Befund | liefert Symbole inkl. Locals; `partial` + `truncated` werden signalisiert |

## Wellen für R27

| Welle | Inhalt | Aufwand | Status |
|---|---|---|---|
| A | R26-01, R26-02 — Guard-Bypass (Segment-Scope, git grep) | klein | **gefixt 0.6.82** |
| B | R26-03 — `name_node` in overview/ast_edit durchreichen | klein | **gefixt 0.6.82** |
| C | R26-04..07, R26-18 — Guard-Restlücken + Payload-Schnitt | mittel | offen |
| D | R26-08..15 — Query-/Map-Abdeckung je Sprache (8 Einzelbefunde) | mittel | **R26-08..14 gefixt 0.6.83**, R26-15 nach E |
| E | R26-16, R26-17 — Schreibpfad-/API-Verträge | klein | offen |

Reihenfolge: A, B (P2 zuerst), dann D (größter Nutzer-Effekt), dann C/E.

### Fix-Status A+B (0.6.82, Commit dfc147d)

| Befund | Fix | Beweis |
|---|---|---|
| R26-01 | `_ALLOWED` je Kommando-Einheit, `_split_segments(split_pipes=False)`; Pipe erbt Kontext | 6 Tests; live: `git status --short; cat hooks.py` blockt |
| R26-02 | `\bgit\s+grep\b` zählt als rekursiv | 2 Tests; live: `git grep -n "def extract_symbols"` blockt |
| R26-03 | `name_node` an overview.py:131 und ast_edit_tools/base.py:128 | 3 Tests; live: overview auf `const a=1, f=()=>2` -> a=variable |

Roter Gegenbeweis: 8 der 12 neuen Tests fielen vor dem Fix (4 sind Kontrollen).
Volle Suite 4364 passed; Release-Suite in der Laufzeit-Env grün (4352 passed, 43 skipped —
Python-3.14-Sammlung zählt 10 Tests weniger); die 30 R25+R26-Tests laufen dort grün.
Live-Deploy `agentiker-code-intel 0.6.82` mit doctor-Gate und Control-Socket-Reload.

### Fix-Status D (0.6.83)

| Befund | Fix | Beweis |
|---|---|---|
| R26-08 | JS `field_definition` + `private_property_identifier` | 1 Test, `#priv`/`#sp` als field |
| R26-09 | 4 Destructuring-Blöcke (shorthand, pair_value, array, rest) | 2 Tests |
| R26-10 | `ambient_declaration > function_signature` + Map-Eintrag | 1 Test, `df` als function |
| R26-11 | `var_declaration > var_spec_list > var_spec` | 2 Tests, mehrzeilig |
| R26-12 | `static_item`/`union_item`/`macro_definition` + Map | 2 Tests |
| R26-13 | Konstruktor, record, @interface, interface_body-Methoden | 3 Tests |
| R26-14 | `pattern_list`/`tuple_pattern` | 1 Test, `x`/`y` als variable |

Roter Gegenbeweis: 12/12 Tests vor den Fixes rot (erster Lauf) — die späteren fünf
Restfehler waren der Map-Duplikat-Befund R26-19 (`symbol` statt Kind), kein Testfehler.
Volle Suite 4376 passed, 41 skipped.

### R26-19 (P3, Zusatzbefund) `_NODE_KIND_MAP` existiert doppelt

`code_tools.py:74` und `tools/language.py:48` halten je eine Kopie; wirksam ist language.py
(`tools/base.py:371`). Ein Eintrag nur in code_tools.py bleibt wirkungslos. Beide Kopien sind
in 0.6.83 synchron (44 Einträge); ein Test, der die Gleichheit erzwingt, fehlt noch.

### Grenzen der Welle D

- Go-einzeilige `var ( … )` erzeugt in der Grammatik einen ERROR-Knoten — nicht fixbar,
  mehrzeilige Gruppen sind abgedeckt.
- Java: Klasse und Konstruktor mit gleichem Namen in derselben Zeile teilen `(name, line)`,
  der Dedupe-Schlüssel verwirft den zweiten Treffer.

## Runde 27 (0.6.85) — Restpunkte abgeschlossen

| Befund | Ergebnis |
|---|---|
| R26-19 Kind-Map doppelt | **gefixt**: eine Quelle `code_intel/_kind_map.py`, Test prueft Identitaet (`is`). Die alte `code_tools.py`-Kopie hatte 37 statt 44 Eintraege — echte Drift, kein Schoenheitsfehler. |
| R26-20 `depth` wirkungslos | **Fehlbefund** (`false_positive`): depth wirkt, sobald es Kindknoten gibt. An `tools/base.py` (klassenlos) sind 0/1/2 zwangslaeufig gleich. Vertrag jetzt getestet. |
| R26-21 Sprachliste | **gefixt**: Liste kommt aus `_SYMBOL_QUERIES` (c/cpp haben keine Query). |

6 Vertragstests in `tests/test_runde27_contracts.py`, volle Suite 4397 passed.

## Offen für Runde 27

### Fix-Status C+E (0.6.84)

| Befund | Fix | Beweis |
|---|---|---|
| R26-04 | Redirect-Check auf Roh- und Stripped-Segment | 3 Tests |
| R26-05 | Delimiter mit `\` und `-`; Shell-Heredoc-Body wird geprüft | 3 Tests |
| R26-06 | for-Kopf mit Source-Endung + Lese-Rumpf blockt | 2 Tests |
| R26-07 | `_SED_EDIT` findet `-i` auch hinter dem Script | 2 Tests |
| R26-15 | unbekannter `language`-Override -> `status: error` | 2 Tests |
| R26-16 | `ast.parse` mit `utf-8-sig`, BOM bleibt erhalten | 1 Test |
| R26-17 | Schema-Text: temporary `.bak`, wird nach Erfolg entfernt | 1 Test (Verhalten) |
| R26-18 | Payload-Schnitt an Zeilengrenze + Hinweis | 1 Test |

15 Tests, 10 davon vor den Fixes rot (5 Kontrollen). Volle Suite 4391 passed.
Guard-Matrix nach den Fixes: 24/24 Kernfälle korrekt, 0 Abweichungen.

**R26-18b (offen):** `code_overview_tool(depth=…)` liefert für 0/1/2 dieselbe Ausgabe —
der Parameter wird akzeptiert, aber die Textformatierung zeigt immer alle Ebenen.

- Fixwellen-Review der R26-Fixes (Diff-first, Vakuum-Probe je neuem Test).
- Danach unberührt: die `_replacement_payload`-Kopplung an `code_overview_tool`
  (Textbaum vs. Dispatcher-JSON) ist nur kosmetisch bewertet; ein eigener Kanal
  (Symbol-Liste statt Baum) wäre der saubere Fix.
- Nicht geprüft in R26: `code_graph`/`code_git`/`code_review`-Handler, MCP-Server,
  Batch-Refactor-Schreibpfade unter Last, Windows-Pfade.
