# Track B — Schema gegen gelesene Parameter

Version: code_intel 0.6.59 · Repo `/home/jo/.hermes/plugins/code_intel` · Stand 2026-12-01
Methode: (1) Schema aller 70 Ops und beider Gruppen-Schemata aus `build_catalog`/`build_tool_specs` gezogen,
(2) Parameter-Lesemengen je Handler per AST (inkl. Alias- und Callee-Weiterreichung) bestimmt,
(3) Differenz beider Richtungen gebildet, (4) 13 verdächtige Kombinationen live im Frischprozess
gegen den Handler gefahren (`env -u PYTHONPATH`, eigener Interpreter, keine Repo-Änderung).

Kernbefund vorweg: `ignored_fields` (R8-40) kann per Konstruktion **nur** Felder melden, die einer
*anderen* Op der Gruppe gehören. Ein Feld, das die Op selbst deklariert und dann nicht benutzt,
ist für die Erkennung unsichtbar — genau die vier aus Runde 9 plus drei neue Fälle laufen dort durch.

## Befunde

### B1 ignored_fields prüft gegen das Op-Schema, nicht gegen das, was der Handler liest — 🔴 P1
- **Alle 70 Ops** · Feld `ignored_fields` · Schema: `namespaces.py:512-515` · Handler: `namespaces.py:519`
- Repro: `code_review op=unused_finder path=<x> depth=3 bogus=1` → `ignored_fields: ["bogus"]`,
  `depth` (deklariert, aber wirkungslos, siehe B3) fehlt in der Liste.
- Ursache: `props` = `properties` des **eigenen** `code_<op>`-Schemas.
  `ignored = [k for k in payload if k not in props]` kann ein Feld, das in `props` steht,
  niemals als ignoriert melden — unabhängig davon, ob der Handler es liest.
- Auswirkung: R8-40 verspricht Ehrlichkeit über wirkungslose Parameter und hält das Versprechen
  nur für Fremdfelder. Jeder „deklariert, gelesen, aber folgenlos"-Fall (B2–B5) bleibt stumm,
  der Agent bekommt ein plausibles Ergebnis und keine Warnung.
- Fix: Erdung der Prüfung an der tatsächlichen Lesemenge. Praktikabel ohne Handler-Umbau:
  `_READ_FIELDS: dict[str, frozenset[str]]` je Op (aus dem Handler-Kopf generiert, per Test
  gegen den AST geprüft), dann
  `ignored = [k for k in payload if k not in read_fields[op]]` — das deckt beide Richtungen ab
  und macht B2/B3/B5 automatisch sichtbar. Alternativ: `props` um `"x-ignored": true` je Feld
  ergänzen und in `_param_meta` beim Merge entfernen.

### B2 workspace_symbols: `limit` ist tot, das funktionierende Feld heißt `max_results` — 🔴 P1
- **code_meta.op=workspace_symbols** · Feld `limit` (Schema) / `max_results` (Handler)
- Schema: `lsp/tools_handler.py:441` (`CODE_WORKSPACE_SYMBOLS_SCHEMA`), zusätzlich beworben in
  `tools/op_meta.py:114` (`optional: kind, language, limit, path`)
- Handler: `lsp/tools_handler.py:448-455`, liest `max_results` in Zeile 454
- Repro (Frischprozess, Handler-Kwargs mitgeschnitten):
  - `{"op":"workspace_symbols","query":"foo","path":…,"limit":2}` → Tool-Kwargs
    `max_results=50`, `ignored_fields=None` → **keine Warnung, Limit wirkungslos**
  - `{"op":"workspace_symbols","query":"foo","path":…,"max_results":3}` → Tool-Kwargs
    `max_results=3` (wirkt!), `ignored_fields=["max_results"]` → **falsche Warnung**
- Auswirkung: Doppelte Lüge. Der dokumentierte Name liefert still 50 Treffer statt 2;
  der funktionierende Name wird als „does not read" gemeldet. Der Agent schließt aus
  `limit: 2`, dass er 2 Treffer bekommt — bekommt aber bis zu 50 (Ausgabedeckel greift erst
  bei `max_items=100`).
- Fix: Schema-Property `limit` → `max_results` (Name wie im Handler und wie bei
  `code_search`/`code_lsp`), `op_meta.py:114` mitziehen, `CODE_WORKSPACE_SYMBOLS_SCHEMA`
  und `_handler` angleichen. Ein Test, der für jede Op `set(schema) == set(gelesen)` prüft,
  verhindert die Wiederkehr.

### B3 unused_finder: `depth` wird durchgereicht und in beiden Scannern verworfen — 🟡 P2
- **code_review.op=unused_finder** · Feld `depth`
- Schema: `tools/unused.py:742` · Handler: `tools/unused.py:751-758` (`depth=args.get("depth", 5)`)
- Weiterreichung: `tools/unused.py:666` → `_find_unused_imports` (`:266`), `:671` →
  `_find_unused_functions` (`:578`) — **beide Signaturen nehmen `depth`, kein Body nutzt es**.
  `_find_unused_imports` scannt mit `root.rglob(...)` ohne Tiefenbegrenzung (`:293-294`),
  `_find_unused_functions` delegiert an `_extract_functions_from_file` ohne `depth`.
- Repro (Fixture `top.py` + `l1/mod.py` + `l1/l2/mod.py` + `l1/l2/l3/mod.py`):
  `depth=1` → 4 Dateien / `total_unused=7`; `depth=9` → **identisch** 4 Dateien / 7.
- Auswirkung: Auf einem Monorepo behauptet `depth=1`, nur die oberste Ebene zu prüfen;
  real wird der ganze Baum gelesen (Laufzeit, `max_files`-Deckel, falsche Vollständigkeits-
  Annahme). `ignored_fields` meldet nichts (Feld steht im Op-Schema).
- Fix: entweder `depth` in beiden Scannern implementieren (Pfadteile zählen wie
  `tools/metrics.py:174-176`), oder aus Schema/Handler/`op_meta.help_text` entfernen.

### B4 safe_delete: `language` filtert die Referenzsuche nicht — Löschung wird falsch blockiert — 🟡 P2
- **code_edit.op=safe_delete** · Feld `language`
- Schema: `tools/ast_edit_tools/schemas.py:76-79` (`CODE_SAFE_DELETE_SCHEMA`, `language` deklariert,
  Beschreibung „Language override (auto-detected from extension)")
- Handler: `tools/ast_edit_tools/safe_delete.py:89` → `_ast_search_references(root, leaf_name, language)`
- Ignoriert in: `tools/ast_edit_tools/base.py:145-149` (Param `language` unbenutzt);
  die Extension-Liste ist fest verdrahtet (`:165`), der `grep` läuft über alle Sprachen (`:172`).
- Repro: Projekt mit `mod.py` (`def helper`) und `client.ts` (`helper(1)`);
  `{"op":"safe_delete","path":"…/mod.py","symbol":"helper","language":"python","force":false}`
  → `safe:false`, Referenz gemeldet aus `client.ts:1`. Mit `language=null` **dasselbe**.
- Auswirkung: `language` suggeriert Einschränkung; tatsächlich zählen Referenzen fremder
  Sprachen als Blockade. Richtung ist sicher (nichts wird gelöscht), aber der Aufrufer
  bekommt eine unwahre Begründung und kann sie nicht auflösen, außer mit `force=true` —
  was die Schutzfunktion komplett abschaltet. `ignored_fields` meldet nichts.
- Fix: `_ast_search_references` auf `language` filtern (Extension-Liste aus
  `_EXT_TO_LANG` je Sprache ableiten) oder `language` aus dem `safe_delete`-Schema nehmen
  und im Handler nicht weiterreichen.

### B5 explain: `character` ist ein toter Parameter — 🟡 P2
- **code_search.op=explain** · Feld `character`
- Schema: `tools/explain_extractor.py:93-96` (`CODE_EXPLAIN_SCHEMA`, `character` mit
  Beschreibung „1-based column (optional, **for disambiguation**)"),
  zusätzlich beworben in `tools/op_meta.py:55` (`optional: character, language`)
- Handler: `tools/explain_extractor.py:107-113` reicht `character` weiter an
  `code_explain_tool` (`:18-22`), dort **nie referenziert** (AST: Parameter ohne jede Ladung).
- Repro: Datei `alpha = 1; beta = 2` (eine Zeile), `line=1`:
  `character=1` → `symbol: "alpha"`, `character=14` (zeigt auf `beta`) → **`symbol: "alpha"`**.
- Auswirkung: Bei mehreren Symbolen pro Zeile (Minified JS, `a = 1; b = 2`, Dekoratoren)
  liefert explain immer das erste Symbol der Zeile — ohne Hinweis. `ignored_fields` schweigt.
- Fix: `character` in `code_explain_tool` auswerten (Symbolsuche auf Spalte eingrenzen, wie
  `_find_symbol_in_ast` es für andere Ops tut) oder Feld aus Schema + `op_meta` streichen.

### B6 code_graph: `format` wird für 11 von 12 Ops als Ausgabe-Modus geschluckt — 🟡 P2
- **code_graph** (alle Ops außer `dependency_graph`) · Feld `format`
- Schema: `namespaces.py:414-415` (`payload.pop("format")`), Enum-Quelle
  `dependency_graph` → `namespaces.py:255-263`; `_op_owns_format` `:393-401`
- Repro: `code_graph op=dependency_graph format=tree|mermaid|json` → Baum / `graph LR` / JSON
  (korrekt). `code_graph op=hot_paths format=tree` → **JSON**, `ignored_fields: null`.
- Auswirkung: Das Gruppen-Schema wirbt `format` mit `enum: [mermaid, tree, json]` für alle
  12 Ops; bei 11 davon landet der Wert in `set_output_mode()`, wird dort als unbekannt
  verworfen und fällt still auf JSON zurück. Kein `ignored_fields`, weil der Pop **vor**
  der Ignored-Berechnung passiert (`:415` vs. `:514`). Dasselbe gilt für `_raw` (`:411`).
- Fix: `format` nur dann poppen, wenn die Op es nicht deklariert **und** der Wert ein
  gültiger Ausgabe-Modus ist (`{"json","panel"}`); unbekannte Werte in `ignored` aufnehmen.
  Zusätzlich: `format` nicht über den Gruppen-Merge vererben, sondern als reines
  Steuerfeld außerhalb von `_param_meta` führen.

### B7 op=batch ist implementiert, aber im Schema nicht aufrufbar — 🟡 P2
- **alle 7 Dispatcher** · Feld `op` (Enum) und `ops`/`calls` (fehlende Properties)
- Handler: `namespaces.py:425-470` (Batch-Pfad, `_MAX_BATCH`, `ops`/`calls`-Pop `:428`)
- Schema: `namespaces.py:562` `"enum": ["help", *ops]` — `batch` fehlt in **allen 7** Gruppen;
  `ops`/`calls` sind in keiner Gruppe als Property deklariert (geprüft: 0/7).
- Repro: Enum-Auszug `code_meta` = 8 Werte, `batch in enum == False`; `{"op":"batch","ops":[…]}}`
  funktioniert am Handler (Tests `tests/test_batch_op.py` rufen ihn direkt), passiert aber
  keine Schema-Validierung.
- Auswirkung: Je nach Client-Validierung ist das Feature unbenutzbar (Enum-Ablehnung) oder
  nur durch Raten des nicht deklarierten Feldes `ops` erreichbar. `ops` wird vor der
  Ignored-Berechnung gepoppt (`:428`) → auch bei Erfolg keine Meldung über die Herkunft.
- Fix: `"batch"` in das `op`-Enum aufnehmen und `ops` (Typ `array<object>`, `maxItems: 10`)
  in `properties` deklarieren — oder den Batch-Pfad entfernen, wenn er nicht Teil der
  Oberfläche sein soll.

### B8 highlight: Handler liest `language`, das Schema kennt es nicht — 🟢 P3
- **code_lsp.op=highlight** · Feld `language`
- Schema: `lsp/tools_core.py:590-600` (`CODE_HIGHLIGHT_SCHEMA`, nur `path`/`line`/`character`)
- Handler: `lsp/tools_handler.py:23-30` liest `language` (Zeile 29) und reicht es an
  `code_highlight_tool` weiter, wo es den LSP-Bridge-Lookup steuert.
- Repro: `{"op":"highlight","path":…,"line":1,"language":"python"}` → Handler erhält
  `language="python"`; Antwort `ignored_fields: ["language"]`.
- Auswirkung: Umgekehrte Richtung von B1. Der Aufrufer kann die Sprachwahl nicht über das
  Schema treffen (Client lehnt unbekannte Properties ab), und wenn er es doch tut, wird
  ihm gemeldet, das Feld werde ignoriert — obwohl es wirkt.
- Fix: `language` in `CODE_HIGHLIGHT_SCHEMA` ergänzen (wie bei `hover`, `definition`,
  `references` längst der Fall).

### B9 ignored_fields verschwindet im Panel-Modus und auf Fehlerpfaden — 🟢 P3
- **alle Ops** · Feld `ignored_fields`
- `_add_ignored`: `namespaces.py:380-389` — `json.loads(payload)` schlägt bei Panel-Text fehl
  → `return payload` unverändert, kein Hinweis.
- Fehlerpfade: `namespaces.py:501-507` (fehlendes Pflichtfeld) und `:485-494` (unbekannte Op)
  kehren vor `_add_ignored` zurück.
- Repro: `{"op":"unused_finder","path":…,"bogus_field":1}` → JSON enthält
  `ignored_fields: ["bogus_field"]`; mit `"format":"panel"` → Panel-Text, weder
  `ignored_fields` noch `bogus_field` kommen vor.
- Auswirkung: Wer `format=panel` nutzt (SKILL.md empfiehlt das für Menschen), verliert die
  einzige Rückmeldung über wirkungslose Parameter vollständig. Der Fehlerpfad ist
  halbwegs kompensiert (`got: bogus_field` in der Meldung).
- Fix: `ignored` vor dem Rendern an das Panel-Fmt durchreichen (z. B. als letzte Zeile
  `ignored: k1, k2`) und in `_error` als Feld `ignored_fields` mitgeben.

### B10 Enum-Konflikt-Whitelist ist handgepflegt und ungeprüft — 🟢 P3
- **code_graph** (Mechanik für alle Gruppen) · Feld `direction`
- `_ENUM_CONFLICT_FIELDS` `namespaces.py:229`; Union nur für gelistete Felder `:258-263`
- Ist-Zustand korrekt: Der einzige reale Konflikt (`direction`: `LR|TD` bei
  `dependency_graph`, `incoming|outgoing|both` bei `call_hierarchy`) steht auf der Whitelist,
  das gemergte Enum enthält alle fünf Werte (live geprüft), Test vorhanden
  (`tests/test_call_hierarchy_contract.py:36-40`).
- Auswirkung: Der nächste Konflikt (z. B. ein zweites `query`-Enum oder ein `format`-Enum
  in einer weiteren Op) wird **still** zu einem falschen Enum: `merged` behält das Enum
  designigen Feldes mit der längeren Beschreibung, die anderen Werte werden abgelehnt
  (exakt der Fehler R9-03, nur unbemerkt).
- Fix: Konflikt-Erkennung automatisieren — in `_param_meta` beim Merge prüfen, ob beide
  `enum`-Mengen ungleich sind; wenn ja und nicht in der Whitelist: `logger.warning` +
  Union (statt stilles Gewinnen). Ein Test, der über alle Gruppen läuft und
  `set(whitelist) == set(erkannte Konflikte)` behauptet, hält die Liste ehrlich.

### B11 code_meta.kind verliert sein Enum, export.kind ist enger als das Tool — 🟢 P3
- **code_meta** · Feld `kind`
- Merge: `namespaces.py:250-254` — die längere Beschreibung (`workspace_symbols`, ohne Enum)
  gewinnt, `merged_enum` wird nur für Whitelist-Felder angewandt → **Enum fällt weg**.
- Ergebnis: `code_meta` deklariert `kind` als freien String mit der Beschreibung
  „class, function, method, interface, enum, variable, constant, module, struct".
  `code_export` selbst deklariert `enum: [all, function, class, method]`
  (`tools/export.py:196-200`), unterstützt aber nachweislich mehr.
- Repro: `{"op":"export","path":…,"kind":"interface"}` → `total_symbols: 1`, `ok`
  (TS-Datei mit `interface Foo`); `{"op":"export","kind":"banana"}` → `status: error`,
  `error: "No symbols found"`.
- Auswirkung: Ungültige Werte werden nicht als ungültig gemeldet, sondern als „keine Symbole
  gefunden" — der Agent schließt auf ein leeres Projekt. Für `function`/`class`/`method`
  funktioniert alles.
- Fix: engeres Enum der Op nicht verwerfen, sondern vereinigen (wie `direction`) und
  `export` auf die real unterstützten Kinds erweitern; im Tool unbekannte Kinds mit
  eigener Meldung (`unknown kind 'banana'; valid: …`) ablehnen.

### B12 callers: `character` fällt im Fallback-Pfad weg — 🟢 P3
- **code_graph.op=callers** · Feld `character`
- Handler: `lsp/tools_handler.py:102-109` reicht es weiter; `lsp/call_hierarchy.py:113-120`
  nutzt es auf dem LSP-Pfad korrekt.
- Fallback: `lsp/call_hierarchy.py:134` → `_fallback_reference_callers(target, line, character, lang)`
  (`:52`), dort ignoriert; die Spalte wird immer neu geraten (`:62`).
- Auswirkung: Nur wenn kein LSP-Server antwortet, liefert `character` ein anderes Symbol als
  angefragt — und zwar ohne Kennzeichnung. Der Treffer sieht gültig aus.
- Fix: `character` im Fallback verwenden (`col = character or _auto_detect_identifier_column(...)`).

### B13 refactor: `language` wirkt im Verzeichnis-Modus nicht (dokumentiert) — 🟢 P3
- **code_edit.op=refactor** · Feld `language`
- `tools/refactor_extractor.py:203`: „Override language auto-detection (**single file only**)"
  — die Einschränkung steht im Schema, ist also nicht still.
- `_code_refactor_directory` (`:76-84`) nimmt `language`, nutzt es nicht; die Dateisuche
  iteriert **alle** Sprachen (`:93-97`).
- Auswirkung: Ein Aufruf mit `path=<dir>, language="python"` ändert bei `dry_run=false`
  auch `.ts`/`.go`-Dateien. Die Doku im Schema ist die einzige Bremse; `ignored_fields`
  meldet nichts (Feld ist deklariert).
- Fix: `language` im Verzeichnis-Modus anwenden (nur passende Extensions sammeln) — die
  Einschränkung ist bei einem Schreib-Tool zu teuer für einen Klammerzusatz.

## Matrix

Nur Auffälligkeiten. `S` = im Op-Schema deklariert, `H` = vom Handler gelesen, `W` = wirkt
auf das Ergebnis, `IF` = von `ignored_fields` gemeldet (bei Übergabe).

| Dispatcher.Op | Feld | S | H | W | IF | Befund |
|---|---|---|---|---|---|---|
| code_meta.workspace_symbols | `limit` | ✅ | ❌ | ❌ | ❌ | B2 (still) |
| code_meta.workspace_symbols | `max_results` | ❌ | ✅ | ✅ | ✅ (falsch) | B2 (Fehlmeldung) |
| code_review.unused_finder | `depth` | ✅ | ✅ | ❌ | ❌ | B3 |
| code_edit.safe_delete | `language` | ✅ | ✅ | ❌ | ❌ | B4 |
| code_search.explain | `character` | ✅ | ✅ | ❌ | ❌ | B5 |
| code_graph.* (11 Ops) | `format` | ✅ (Gruppe) | ❌ | ❌ | ❌ | B6 |
| code_lsp.highlight | `language` | ❌ | ✅ | ✅ | ✅ (falsch) | B8 |
| alle | `op=batch` + `ops` | ❌ | ✅ | ✅ | ❌ | B7 |
| code_meta.kind | `kind`-Enum | ✅ (ohne Enum) | ✅ | ✅ | ❌ | B11 |
| code_graph.callers | `character` | ✅ | ✅ | ⚠️ nur LSP-Pfad | ❌ | B12 |
| code_edit.refactor | `language` | ✅ | ✅ | ⚠️ nur Datei-Modus | ❌ | B13 |
| code_graph.direction | Enum-Union | ✅ | ✅ | ✅ | – | B10 (Mechanik) |

## Widerlegt

Kombinationen, die im Verdacht standen und sich als korrekt erwiesen (mit Beleg):

- **`code_lsp.references` `max_results`**: `0` → 5 Treffer (unbegrenzt), `1` → 1, `2` → 2.
  Semantik „0 = unbegrenzt" ist eingehalten (Live-Probe an Datei mit 5 Referenzen).
- **`code_search` `max_results`**: `0` → `10**9` (`tools/search_extractor.py:140-141`,
  Kommentar R8-17); `code_symbols` ebenso (`tools/symbols_extractor.py:331`
  `max_results > 0 and len > max_results`). Die Semantik-Kollision aus Runde 9 besteht
  nur noch in der **Beschreibung** (gemergt gewinnt „default 200, 0 = unlimited" aus
  `symbols`, für `op=search` ist der Default real 50) — Verhalten ist konsistent.
- **`code_graph.dependency_graph` `format`**: `tree` → ASCII-Baum, `mermaid` → `graph LR`,
  `json` → JSON. `_op_owns_format` funktioniert für genau diesen Op.
- **`code_graph.complexity` `directory`**: `false` → Einzeldatei-Modus, `true` → `mode:
  "directory"` mit Hotspots. Wirkt.
- **`code_review.unused_finder` `max_files`/`kinds`**: `max_files=1` vs. `500` liefert
  unterschiedliche Ergebnisse; `kinds=["imports"]` filtert wie dokumentiert.
- **`code_review.duplicates` `min_lines`**: `2` vs. `30` → unterschiedliche Trefferzahl.
- **`code_graph.hot_paths` `top_n`/`depth`** und **`cycle_detector` `depth`**: verändern
  die Ausgabe (Byte-Vergleich), `max_cycles` blieb im 0-Zyklen-Fixture unentschieden —
  nicht als Befund gewertet.
- **`code_meta.index` `force_rescan`** und **`export` `kind`** (`function`/`class`/
  `interface`) wirken.
- **`code_meta.generate_tests`**: alle vier Felder (`path`, `line`, `framework`, `language`)
  werden gelesen — der erste Analyse-Durchlauf meldete hier fälschlich 0 Treffer, weil der
  Handler `p = args or kwargs` als Alias bindet. Nach Alias-Verfolgung: 4/4.
- **Kein kwarg-Mismatch**: für alle 70 Handler geprüft, dass jeder übergebene Keyword-Name
  im Ziel-Signatur steht (kein stiller `**kwargs`-Schluckauf, kein `TypeError`-Kandidat).
- **Keine Typ-Konflikte** in den 7 gemergten Schemata: für jedes gleichnamige Feld innerhalb
  einer Gruppe ist `type` (und `items`) identisch; nur die Beschreibungen divergieren
  (`depth` in `code_graph` hat 4 Varianten, „max: 5" aus `blast_radius` gewinnt und ist für
  `metrics`/`hot_paths` falsch — reine Doku-Abweichung, kein Verhaltensfehler).
- **`code_metrics` `directory`**: toter Parameter in `code_metrics_tool`
  (`tools/metrics.py:156`), aber **nicht** im Schema einer Op — kein Aufrufer kann ihn
  setzen, also kein Schema-Befund (nur toter Code).
- **`code_graph.direction`**: Union enthält live alle fünf Werte
  (`LR`, `TD`, `incoming`, `outgoing`, `both`); der einzige Enum-Konflikt ist korrekt
  gewhitelistet.
