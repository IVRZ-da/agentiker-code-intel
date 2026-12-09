# Lane C — tree-sitter-Query-Fläche (R39)

Repo: /home/jo/dev/plugins/code_intel, VERSION 0.6.102, HEAD c2c9d98
Methode: Frischprozess `env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins venv/python3`, echte Grammatiken
(tree-sitter-python/typescript/tsx/javascript/go/java/rust), Fixtures in
`~/.hermes/cache/scratch/r39/laneC/` (`fixtures.{ts,tsx,js,jsx,mjs,py}`, `proj/`, `proj2/`).
Skripte: `measure_supers.py`, `measure_subtypes.py`, `measure_asym.py`, `measure_e2e.py`,
`smoke_final.py`, `probe_ts_rust.py`, `probe_fixes.py`, `probe_cexpr*.py`, `probe_unused.py`.

Inventar-Methode: alle `Query(`-Aufrufstellen (`hooks.py` ausgenommen, dort Regex) über die
konstanten Dicts `_SYMBOL_QUERIES`, `_FUNCTION_QUERIES`, `_ERROR_QUERIES` (2×),
`_IMPORT_QUERIES` (2×), `_CODE_SEARCH_PRESETS` (8 Presets × Sprache), die 3
`type_hierarchy`-Queries, das Inline-Dict `impact._find_functions_in_file.fn_queries`
(per `ast`) und die Inline-Fallbacks in `base.py`/`symbols_extractor.py`/`duplicates_extractor.py`.
`tools/diagram.py:_FUNC_PATTERNS` und `tools/security.py:_VULNERABILITY_PATTERNS` sind
`re.compile`-Objekte, keine tree-sitter-Queries (nicht gezählt).

## Query-Smoke-Test (Auftrag 4)

**83** Query-Literale sind an eine installierte Grammatik gebunden, **76 kompilieren**, **7 sind
unmöglich**. Dazu 1 toter Sprach-Key (`jsx`, keine Grammatik) und 5 Literale des
Mehrsprach-Fallbacks, die für keine Sprache mit Grammatik erreichbar sind.

| # | Herkunft | Sprache | Fehler |
|---|---|---|---|
| 1 | `search_by_error._ERROR_QUERIES` | typescript | Invalid node type: `catch_parameter` |
| 2 | `search_by_error._ERROR_QUERIES` | tsx | Invalid node type: `catch_parameter` |
| 3 | `duplicates_extractor._ERROR_QUERIES` | typescript | Invalid node type: `catch_parameter` (Konstante unbenutzt) |
| 4 | `duplicates_extractor._ERROR_QUERIES` | tsx | Invalid node type: `catch_parameter` (Konstante unbenutzt) |
| 5 | `_import_graph._IMPORT_QUERIES` | rust | Invalid node type: `use_path` |
| 6 | `_import_graph._IMPORT_QUERIES` | java | Impossible pattern (`import_declaration name:`) |
| 7 | `search_extractor._CODE_SEARCH_PRESETS[member_calls]` | python | Invalid field name: `attr` |

---

## F1 — P2 — TS/TSX `code_search_by_error` ist komplett tot (Query unmöglich + stiller Skip)

- Datei: `tools/search_by_error.py:56` (TS), `:81` (TSX); Verschlucken `:202-206`
- Root-Cause: Die installierte Grammatik kennt keinen Knoten `catch_parameter`.
  `catch (e: Error)` parst zu `catch_clause → "(", identifier, type_annotation, ")"`
  (AST-Dump belegt). `Query()` wirft daher für die **ganze** Datei-Query; der
  `except Exception: continue` schluckt das ohne jede Meldung.
- Beleg: `fixtures.ts` mit `throw new Error("x")` → `{"total": 0, "files_scanned": 0,
  "results": {"raise/throw": [], "catch/except": [], "custom_classes": []}}`. Ein
  `raise`/`throw`-Vorkommen ist vorhanden, `files_scanned: 0` beweist den Skip.
- Fix-Skizze (kompiliert + matcht, verifiziert):
  `(catch_clause parameter: (identifier) @error_name) @catch_site`
  bzw. mit Typ: `(catch_clause parameter: (identifier) @p (type_annotation (type_identifier) @error_name))`
  → liefert `e` bzw. `ValidationError`.

## F2 — P2 — Dieselbe Query hat einen ZWEITEN unmöglichen Teil; F1 allein reicht nicht

- Datei: `tools/search_by_error.py:64-66`, `:87-89` (identisch in `tools/duplicates_extractor.py:84-86`, `:107-109`)
- Root-Cause: `(class_heritage (identifier) @error_name)` — `class_heritage` enthält in
  tree-sitter-typescript nur `extends_clause`/`implements_clause`, nie `identifier`.
  Das ist exakt die R38-01-Fehlerklasse, nur in einem anderen Modul. Weil eine Query
  atomar kompiliert, verdeckt `catch_parameter` diesen zweiten Defekt: wer nur F1 fixt,
  bekommt sofort „Impossible pattern".
- Beleg: `probe_ts_rust.py` → `FAIL ts custom-error class pattern only: Impossible pattern
  at row 0, column 63`; `class_heritage → extends_clause → identifier` → OK.
- Fix-Skizze (verifiziert, matcht `class MyError extends Error`):
  `(class_declaration name: (type_identifier) @custom_name (class_heritage (extends_clause (identifier) @error_name))) @custom_site`

## F3 — P2 — Rust-Imports immer leer (`use_path` existiert nicht)

- Datei: `_import_graph.py:83-93`; Verschlucken `:157-159` (nur `logger.debug`)
- Beleg: `parse_imports_in_file("f.rs")` mit `use std::collections::HashMap;` → `[]`.
  Damit sind `dependency_graph`/`impact` für Rust strukturell blind.
- Fix-Skizze (verifiziert, liefert `std::collections::HashMap`):
  `(use_declaration argument: (_) @import_name)`; zusätzlich `(extern_crate_declaration (identifier) @import_name)`.

## F4 — P2 — Java-Imports immer leer (Impossible pattern)

- Datei: `_import_graph.py:94-99`
- Root-Cause: `(import_declaration name: (scoped_identifier))` — `import_declaration`
  hat kein Feld `name`; tree-sitter meldet „Impossible pattern". Gleicher stiller Skip (`:157`).
- Beleg: `parse_imports_in_file("F.java")` mit zwei Imports → `[]`.
- Fix-Skizze (verifiziert, liefert `java.util.List`): `(import_declaration (scoped_identifier) @import_name)`.

## F5 — P2 — Preset `member_calls` für Python ist ein harter Nutzerfehler

- Datei: `tools/search_extractor.py:89`
- Root-Cause: `(call function: (attribute attr: (identifier) @method) @call)` —
  tree-sitter-python nennt das Feld `attribute`, nicht `attr` → `Invalid field name`.
- Beleg: `code_search(preset="member_calls")` auf `fixtures.py` →
  `❌ Error … Invalid field name at row 0, column 27: attr`.
- Fix-Skizze (verifiziert, liefert `method`):
  `(call function: (attribute attribute: (identifier) @method) @call) @member_call`

## F6 — P2 — Kein einziges Preset kennt `tsx` → jede Preset-Suche auf .tsx scheitert

- Datei: `tools/search_extractor.py:36-94` (`_CODE_SEARCH_PRESETS`), `:132-138` (`_resolve_preset`)
- Root-Cause: 8 Presets, 0 mit Key `tsx`; `detect_language(".tsx")` liefert aber genau
  `"tsx"`. Die Grammatik ist in Ordnung — eine explizite Query auf derselben Datei
  funktioniert (`probe_unused.py`: `explicit query on tsx: True`).
- Beleg: `presets lacking tsx: ['function_calls','string_literals','imports','decorator_calls',
  'try_catch','return_stmts','assignments','member_calls']`; `.tsx`-Fixture →
  `❌ Invalid tree-sitter query: Invalid syntax at row 0, column 0`.
- Fix-Skizze: `tsx`-Einträge mit den typescript-Queries füllen (oder
  `_resolve_preset` auf `tsx → typescript` fallen lassen; Queries sind grammatikgleich,
  das hat F8-Query auf tsx bereits bewiesen).

## F7 — P3 — Fehler-Payload wird per `startswith("{")` erkannt und dann als Query kompiliert

- Datei: `tools/search_extractor.py:247`, `:641`
- Root-Cause: `fmt_err()` liefert im Panel-Modus einen String, der mit `╭` beginnt, nicht
  mit `{`. Die Prüfung greift nie, das Fehler-Panel wird an `Query()` übergeben und der
  echte Grund („Unknown preset 'function_calls' for tsx") wird durch
  „Invalid syntax at row 0, column 0" ersetzt.
- Beleg: `repr(fmt_err("boom")[:60])` → `'╭────── ❌ Error ───────'`; `startswith("{") == False`.
- Fix-Skizze: `_resolve_query` soll `(query_str, error)` zurückgeben oder ein Sentinel
  (`None`) — kein String-Prefix-Sniffing auf ein Anzeigeformat.

## F8 — P2 — supertypes: `implements`/`interface extends` mit Typargumenten oder Qualifier → None

- Datei: `tools/type_hierarchy.py:59-75` (nur `(implements_clause (type_identifier))`,
  `(extends_type_clause (type_identifier))`)
- Beleg (`measure_supers.py`, `fixtures.ts`):
  `class D3 implements Store<Product>` → `null` (erwartet `Store`);
  `interface I2 extends BaseT<string>` → `null` (erwartet `BaseT`);
  `interface I3 extends a.b.Base` → `null` (erwartet `a.b.Base`).
  Nackte Formen funktionieren (`implements A1, B1` → `[A1,B1]`, `interface I extends A1, B1` → `[A1,B1]`).
- Fix-Skizze (verifiziert, liefert `Store<Product>`, `A` bzw. `BaseT<string>`, `a.b.Base`, `Other`):
  `(implements_clause [(type_identifier) (generic_type (type_identifier)) (nested_type_identifier)] @extends_name)`
  `(extends_type_clause [(type_identifier) (generic_type (type_identifier)) (nested_type_identifier)] @extends_name)`

## F9 — P2 — supertypes: `abstract class` und Klassen-Ausdruck werden nie gefunden

- Datei: `tools/type_hierarchy.py:38-76` (nur `class_declaration`/`interface_declaration`),
  `:84-100` (JS-Pfad ebenso)
- Root-Cause: `abstract class E extends Base {}` ist `abstract_class_declaration`,
  `const H = class extends Base {}` ist Knoten `class` (kein `class_expression` — im
  AST-Dump verifiziert, beide Grammatiken). Beide Formen fehlen in allen drei Queries.
- Beleg: `abstract class E extends Base` → `null`; `const H = class extends Base` → `null`
  (TS, TSX, JS, JSX identisch). `export default class G extends Base` → `[Base]` (ok).
- Fix-Skizze (verifiziert): `(abstract_class_declaration name: (type_identifier) @class_name (class_heritage (extends_clause (identifier) @extends_name)))`
  für TS; für JS/TS-Ausdruck
  `(variable_declarator name: (identifier) @class_name value: (class (class_heritage [(identifier) (member_expression)] @extends_name)))`
  → liefert `H`/`Base`, `F`/`Base`, `Q`/`ns.Base`.

## F10 — P2 — supertypes: Python-Basen als Subscript oder Splat → None

- Datei: `tools/type_hierarchy.py:16-32` (nur `(argument_list (identifier))` und `(argument_list (attribute))`)
- Beleg (`fixtures.py`): `class E(Generic[T])` → `null` (erwartet `Generic`);
  `class F(*Base.__bases__)` → `null` (erwartet `Base`); `class G(**{})` → `null`.
  `class D(Base, metaclass=ABCMeta)` → `[Base]` (ok), `class C(Base, Mixin)` → `[Base, Mixin]` (ok).
- Fix-Skizze (verifiziert, liefert **nur** `Generic` bzw. `Base.__bases__` — ohne `value:`-Feld
  liefert die Subscript-Variante zusätzlich das Typargument `T`):
  `(argument_list (subscript value: (identifier) @extends_name))`
  `(argument_list (list_splat (attribute) @extends_name))`

## F11 — P2 — subtypes: Interface als Wurzel liefert immer None (asymmetrisch zu supertypes)

- Datei: `tools/type_hierarchy.py:213-215` (`if "class" not in str(node.type): continue`)
- Root-Cause: `_class_name_at_line` filtert auf Knotentypen, die „class" enthalten.
  `interface_declaration` fällt raus, also findet die Subtypes-Richtung den Wurzelnamen
  nicht — obwohl `_declaration_line` (`:235`) `interface` ausdrücklich kennt.
- Beleg (`measure_subtypes.py`): `subtypes("ts/base.ts", Zeile von `interface IBase`)` →
  `null`, während `supertypes("ts/sub.ts", Zeile von `interface I1`)` → `["IBase"]` ist.
- Fix-Skizze: Filter auf `("class" in t or "interface" in t)` erweitern.

## F12 — P2 — subtypes-Scan kennt .jsx/.mjs/.cjs/.mts/.cts nicht

- Datei: `tools/type_hierarchy.py:307` (`for ext in [".py", ".ts", ".tsx", ".js"]`)
- Beleg (`measure_subtypes.py`, `proj/ts`): 5 Subklassen von `Base` in
  `sub.ts`, `sub.tsx`, `sub.js`, `sub.jsx`, `sub.mjs` → gefunden `["S1","S2","S3"]`
  (die .jsx- und .mjs-Datei fehlen). `proj/js`: 3 Dateien mit `extends Base`
  (`sub.js`, `sub.jsx`, `sub.mjs`) → gefunden nur `["S1"]`.
  `detect_language` mappt `.jsx/.mjs/.cjs` auf `javascript`, `.mts/.cts` auf `typescript`
  — die Endungen sind also unterstützt, nur der Scan-Glob nicht.
- Fix-Skizze: Endungsliste aus `_EXT_TO_LANG` ableiten (`set(_EXT_TO_LANG)`).

## F13 — P2 — subtypes-Budget wird von Dateien der falschen Sprache verbraucht

- Datei: `tools/type_hierarchy.py:307-327`
- Root-Cause: (a) `.py` wird zuerst gelaufen, unabhängig von der Zielsprache;
  (b) `seen += 1` steht **vor** dem Verzeichnis-Filter, übersprungene Dateien zählen mit;
  (c) eine 2000-Datei/2-s-Grenze gilt für alle Sprachen gemeinsam.
- Beleg: Verzeichnis mit 2200 `m*.py` + `base.ts` + `sub.ts` → `subtypes({"class Base"})`
  liefert `null` mit `stats = {"limit_reached": true, "files_scanned": 2000, "elapsed_s": 0.08}`
  — das eine relevante `.ts`-Paar wurde nie erreicht (0.08 s von 2.0 s Budget: rein die
  Dateizahl hat zugeschlagen).
- Fix-Skizze: Glob-Liste nach `lang_key` filtern (`[ext for ext, l in _EXT_TO_LANG.items() if l == lang_key]`),
  `seen += 1` hinter den Skip ziehen.

## F14 — P3 — `code_unused_finder` Imports: Go/Rust/Java still leer, toter `jsx`-Key

- Datei: `tools/unused.py:33-60` (`_IMPORT_QUERIES`), `:249-251`
- Root-Cause: `_IMPORT_QUERIES` hat nur python/typescript/tsx/javascript und den toten
  Key `jsx` (keine Grammatik, wird von `detect_language` nie erzeugt). Für `.go/.rs/.java`
  gibt `_validate_and_parse_file` `None` → `[]`, ohne Hinweis.
- Beleg: `u.go` mit ungenutztem `import "os"` → `[]`; `u.rs` mit ungenutztem
  `use std::collections::HashMap` → `[]`.

## F15 — P3 — Stale Duplikat der R38-kaputten Queries liegt weiter in `code_tools.py`

- Datei: `code_tools.py:80-105` (`_TYPE_HIERARCHY_FALLBACK_LANGS`, `_PYTHON_CLASS_EXTENDS`,
  `_TS_CLASS_EXTENDS` mit `class_heritage → identifier`)
- Root-Cause: Die R38-Korrektur landete in `tools/type_hierarchy.py`; die alte Kopie mit
  der unmöglichen Query blieb stehen. Kein Modul referenziert sie (nur Tests importieren
  aus `tools.type_hierarchy`), also heute wirkungslos — aber ein Fix am falschen Ort wäre
  stumm, und `tests/test_type_hierarchy.py:6` verweist im Kommentar noch darauf.
- Fix-Skizze: Block löschen.

## INFO — weitere Beobachtungen (kein eigener Bug)

- Decorator-Zeile: `supertypes` auf der Zeile von `@deco` → `None`, auf der `class`-Zeile →
  `[Base]` (Query-Vorkommen ist die `class_definition`, deren `start_point` die class-Zeile ist).
- `class X extends mixin(Base)` / `extends require('m')` (call_expression) → `None` in JS und TS.
  Mixin-Idiom, aber ohne Query-Abdeckung.
- `_scan_subtypes_in_project` parst jede gefundene Datei mit dem Parser der Zielsprache
  (`:334`) — fremdsprachige Dateien werden mit dem falschen Parser gelesen (Budget-Verschwendung,
  kein bekannter Falschtreffer).
- `duplicates_extractor._ERROR_QUERIES` ist definiert, aber nirgends benutzt (F1-Nr. 3/4 ohne Nutzerwirkung).

---

## Widerlegt (nicht als Befund melden)

1. **„`class_heritage` ist in TS unmöglich" gilt nicht mehr.** `_TS_CLASS_EXTENDS` kompiliert
   gegen `typescript` **und** `tsx`; gemessene Kanten: `class A extends Base` → `[Base]`,
   `extends BaseT<string>` → `[BaseT]`, `extends a.b.Base` → `[a.b.Base]`, `implements A1, B1`
   (zwei in EINEM clause) → `[A1,B1]`, `extends Base implements A1, B1` → `[Base,A1,B1]`,
   `class F<T> extends BaseT<T>` → `[BaseT]`, `export default class G extends Base` → `[Base]`,
   `export class J` → `[Base]`.
2. **Python qualifizierte Basis ist gefixt:** `class B(collections.abc.Sized)` →
   `["collections.abc.Sized"]` (R38-02 hält).
3. **Eigener JS-Pfad hält:** `class A extends Base` → `[Base]`, `class B extends ns.Base` →
   `[ns.Base]`, `export class D extends Base` → `[Base]` (R38-07 hält; `.jsx/.mjs` werden als
   `javascript` erkannt und liefern dieselben Ergebnisse).
4. **`class C(Base, Mixin)` verliert keine Basis** (beide), **`metaclass=` stört nicht**
   (`[Base]`), **inner class** (`Outer.Inner(Base)` → `[Base]`) und **decorated class** auf der
   class-Zeile → `[Base]` funktionieren.
5. **Die 5 Mehrsprach-Fallback-Literale** (`tools/base.py`, `tools/symbols_extractor.py`,
   `tools/duplicates_extractor.py`, `unused._FALLBACK_QUERY`) sind für jede Sprache mit
   Grammatik unerreichbar: `_SYMBOL_QUERIES` enthält alle 7 Grammatik-Sprachen, der Fallback
   greift nur für `c`/`cpp`, die keinen Parser haben (`_setup_query` returned vorher `None`).
   Kaputt, aber ohne Wirkung.
6. **Kein Falschtreffer durch den Ein-Parser-Scan** nachweisbar: fremdsprachige Dateien
   liefern keine `extends_name`-Matches (nur Budget-Effekt, siehe F13).
7. **Subtypes finden alle Python-Kanten der Supertypes-Richtung** (Base → S1, S2 mit
   `metaclass=`, S3 mit Mixin, S4 decorated) — Asymmetrie entsteht erst bei Interface-Wurzeln
   (F11) und fehlenden Endungen (F12).

## Kanten-Bilanz (Auftrag 5)

Identische Fixtures (`proj2/`, beide Richtungen auf demselben Quelltext):

| Sprache | erwartete Kanten | supertypes | subtypes |
|---|---|---|---|
| TypeScript | 8 | 6 | 6 |
| JavaScript | 5 | 3 | 2 |
| Python | 6 | 4 | 4 |
| **Summe** | **19** | **13** | **12** |

Differenz: **1 Kante** (JS `class Q extends ns.Base` — die Subtypes-Richtung vergleicht den
Rohtext `ns.Base` gegen den Wurzelnamen `Base`).
Zusätzlich verliert die Subtypes-Richtung durch F12 (Endungen) 2 TS- und 2 JS-Kanten in
`proj/`, und durch F11 eine Interface-Kante.
