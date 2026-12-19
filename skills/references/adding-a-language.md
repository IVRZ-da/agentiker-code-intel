# Neue Sprache in code_intel unterbringen

Es gibt KEINE zentrale Sprachregistry. Ein neues Sprach-Key beruehrt ca. 30 Stellen in vier
Schichten. Erst entscheiden welcher Weg, dann die vollstaendige Liste abarbeiten.

## Weg-Entscheidung

| Weg | Wann | Aufwand | Folgen |
|---|---|---|---|
| **Alias auf bestehende Grammatik** | Sprache ist Syntax-Superset/Verwandte einer unterstuetzten (z.B. C-Erweiterung, Rust-Dialekt) | ~1 Tag | Queries/AST funktionieren geschenkt; Dateien mit Fremd-Syntax erzeugen ERROR-Knoten |
| **Eigene tree-sitter-Grammatik** | Sprache stabil und eigener Syntax | 3-5 Tage + Wartung | Braucht publiziertes Wheel (plugin.yaml `python_dependencies` pinnt PyPI-Versionen); ast-grep-faehig via dynamischer `.so` (`tools/ast_grep_dynamic.py`, Weg unten) |
| **LSP-only** | Es gibt einen Server, aber keine Grammatik | klein | AST-Ops bleiben leer; LSP-Pfad hat Fallback-Kette |
| **Bewusst nicht** | Preview/instabil, kein Server, keine Grammatik | 0 | `detect_language` → None, nichts bricht |

## 🔴 Vorher messen, nicht raten: Grammatik-Probe

Bevor ein Alias versprochen wird, eine ECHTE Datei der Sprache mit der Zielgrammatik parsen:

1. Beispiel aus dem Upstream-Repo laden (`curl -sL <raw-url> -o ~/.hermes/cache/scratch/<x>.sample`).
2. Probe-Skript OHNE `.py`-Endung nach `~/.hermes/cache/scratch/` schreiben (sonst blockt der
   Shell-Guard `python3 x.py`), start mit `env -u PYTHONPATH /usr/bin/python3 <pfad>`
   (tree_sitter_rust et al. sind in der System-Python vorhanden).
3. `parser.parse(src)`, rekursiv `ERROR`/`is_missing`-Knoten zaehlen und die Ranges von
   `function_item`/`struct_item` ausgeben.

Woran das Ergebnis abzulesen ist:
- 0 ERROR + volle Ranges → Alias traegt.
- ERROR-Knoten in einer Klausel **zwischen** Signatur und Body (`requires { … }`, `ensures …`,
  neue Attribute/Modifier) → `function_item` endet an der Signaturzeile. Symbole werden noch
  gefunden, aber Body-Calls, Complexity, Impact und Unused liegen ausserhalb der Range. Das
  als Grenze dokumentieren, nicht schoenreden. Beispiel: Rust-Dialekt-Dateien (0 Fehler) vs.
  Rattle-Contracts (jede Function mit Contract kappt die Range).
- ERROR-Knoten ueber die ganze Datei → Alias ist keine Loesung.

## Touchpoints (alle Schichten, Stand 0.6.137)

Extension-Maps — 15 Kopien von `_EXT_TO_LANG`; keine ist Quelle der anderen:
`tools/language.py`, `tools/base.py`, `code_tools.py`, `tools/workspace.py`,
`tools/complexity.py`, `tools/duplicates_extractor.py`, `tools/git.py`, `tools/impact.py`,
`tools/migration.py`, `tools/search_by_error.py` (zwei Stellen), `tools/symbol_tests.py`,
`tools/unused.py`, `hooks.py`, `_import_graph.py` (Dict + Liste der Progress-Extensions),
`lsp/bridge/pool.py`, `lsp/tools_handler.py` (`_SMART_EXTENSIONS`),
`tools/ast_edit_tools/base.py`. Vollstaendige Liste immer frisch holen:
`code_search op=search query="rust"` (liefert alle Kopien; `search_files` auf Bezeichner ist
geguardet).

Grammatik-Init — ZWEI `_init_languages()`: `tools/language.py` und `tools/base.py`.
Neuer Key muss in beide `langs`-Dicts (sonst haben AST-Tools und Extraktoren verschiedene
Sprachen).

LSP-Server (optional): fuer eigene Sprachen mit eigenem Server (Muster: `rattle-lsp`,
tree-sitter-basiert in Python, eigenes Repo, Launcher in `~/.local/bin`) —
`_LANGUAGE_SERVERS[lang]` in `lsp/bridge/server.py`, `_LSP_INSTALL_MAP`-Hinweis in
`lsp/auto_install.py` (install: False genuegt), und `_detect_language_for_lsp()` in
`lsp/bridge/pool.py` muss die Endung kennen (`.rt` → `rattle` steht bereits drin).
Ohne Server-Eintrag obwohl die Sprache in `pool.py` steht, meldet get_bridge
„no server config“ und der AST-Fallback uebernimmt.

Query-Dicts pro Sprache (Alias: Key auf denselben String wie Zielsprache zeigen lassen):
`tools/symbol_queries.py`, `tools/search_extractor.py`, `tools/complexity.py`,
`tools/impact.py`, `tools/unused.py`, `tools/duplicates_extractor.py`, `tools/diagram.py`,
`tools/metrics.py` (Kommentar-Praefixe), `tools/search_by_error.py`,
`tools/ast_edit_tools/base.py`, `_import_graph.py`, `tools/pattern.py`
(`_AST_GREP_LANG_MAP` — bei eigenen Sprachen mit dynamischer Library `key: key`, z. B.
`rattle: rattle`; sonst leer lassen).

Dependency-Listen: `pyproject.toml` dependencies, `plugin.yaml` `python_dependencies` und
`_dep_hint.py` `DEP_IMPORTS` (dort haengt `_AST_PACKAGES = DEP_IMPORTS[:8]`). **Nur Pakete
eintragen, die auf PyPI aufloesbar sind:** Hermes' Update/Reparatur loest
`python_dependencies` gegen die Registry auf. Ein nicht veroeffentlichtes Eigen-Wheel
(z.B. `tree-sitter-rattle==0.1.4`) laesst die Env-Builds scheitern; Hermes deaktiviert das
Plugin automatisch (`plugins.disabled_by_update`), schreibt `plugins.disabled` in
`config.yaml` um und die Tools verschwinden live. Ein eigenes Grammatik-Wheel bleibt aus den
Deklarationen heraus: Import im Plugin als try/except (fehlt es, fallen nur die Sprachen aus),
Wheel manuell in die aktive Runtime-venv installieren. Zusaetzlich prueft Hermes' Discovery
deklarierte Pakete gegen die laufende Gateway-venv; fehlt eines, loggt sie `Plugin ...
declares Python dependencies that are not installed` und laedt das Plugin nicht neu.
Hermes' Auto-Update kann die aktive Runtime-venv wechseln (facts.json +
`_dep_hint.active_venv()`); danach fehlen ALLE Plugin-Deps in der neuen Env. Nach dem
Installieren mit `hermes plugins enable <name>` das Plugin wieder einschalten (entfernt
auch `disabled_by_update`) und `reload-plugins` ausloesen. `plugin-verify` meldet bei
code_intel oft `0/7` als Artefakt, weil es `~/.hermes/plugin-host-deps` statt der
Runtime-venv benutzt — nicht als Ladefehler lesen.

Symbol-Cache-Falle: code_intel persistiert Symbol-Ergebnisse pro Projekt
(`<cache_dir>/symidx_<hash>.json`). Ein 0-Symbol-Ergebnis aus einem Zwischenzustand
(Dependency fehlt, Sprache noch unbekannt) ueberlebt Reload und Redeploy, bis die Datei-mtime
wechselt. Nach dem Fix betroffene Dateien `touch`en oder Cache-Eintrag loeschen — sonst sieht
der Live-Test (`code_search op=symbols` -> 0, waehrend eine frische Kopie korrekt liefert) wie
ein Codefehler aus.

LSP-Schicht: `_LANGUAGE_SERVERS` in `lsp/bridge/server.py`, Auto-Install-Hints in
`lsp/auto_install.py`, Workspace-Marker in `lsp/discovery.py`. Gibt es keinen Server:
nichts eintragen; rust-analyzer auf fremde Extensions zu zeigen scheitert an der Syntax.
Discovery-Marker nie generic waehlen (`BUILD.bazel` wuerde jedes fremde Bazel-Repo als Root
markieren).

Doku: `README.md` (Languages-Badge + Sprachtabelle) und ggf. `skills/SKILL.md`.

## Zusaetzlich: Query-Smoke-Gate erweitern

`tests/test_query_smoke.py` sammelt Query-Dicts aus den Modulen und braucht den neuen
Sprach-Key selbst: `_grammar()` um den `tree_sitter_<lang>`-Import ergaenzen und den Key
in die Rueckfall-Kandidatenliste (`("python", "typescript", ..., "rattle", "go", "java")`)
aufnehmen. Sonst fallen neue Queries auf fremde Grammatiken zurueck (Fehlermeldung nennt
zuletzt Java) und das Test-Gate schlaegt fehl, obwohl die Query korrekt ist.

## Was NICHT zu tun ist

- Kein Enum in `namespaces.py` anfassen — dort gibt es keinen Sprach-Enum, das
  4.900-Token-eager-Budget bleibt unberuehrt.
- Keine Konsistenzpruefung erwarten: die Tests pruefen nur `len(_EXT_TO_LANG) >= 14` und
  dass jeder Schluessel mit `.` beginnt (`tests/test_code_intel_tools.py`,
  `tests/test_core_symbols.py`). Dass eine Kopie fehlt, faellt erst bei einem
  Rand-Op auf — die Kopienliste oben ist Pflicht, nicht Vorschlag. Eine neue Fixture-Datei
  mit der Endung plus ein `detect_language`-Test ist der einzige echte Schutz.
- Kein Pre-Mapping in `code_search`/`code_lsp`-Schemas: `language` wird als freier String
  durchgereicht.

## Fallnotiz Rattle (Anthropic, Research Preview)

`.rt` (Rattle) und `.antt` (AnTT-Proofs). Rust-aehnlich, dependently typed, Contracts
`requires { … }` / `ensures { … }`, `#[total]`, `ghost`-Felder, `#![dialect(Rust)]`-Dateien
sind pures Rust. Upstream kein LSP (nur Formatter/Tracer); eigener tree-sitter-LSP
`rattle-lsp` (Repo `IVRZ-da/rattle-lsp`, Python + stdlib-JSON-RPC + tree-sitter-rattle,
~1 Tag aufsetzbar) ueber die code_intel-Bridge (`_LANGUAGE_SERVERS["rattle"]`,
Launcher `~/.local/bin/rattle-lsp` via `scripts/install-local.sh`); Compiler-Bootstrap 4-6 h/32 GiB, Preview
nimmt keine Contributions und ist unmaintained. Weg-Messung: Alias `rattle` → `tree-sitter-rust` parst nur ~42 % der Werk-Corpus-.rt (die
Kontraktklauseln kappen die `function_item`-Range); der eigene Fork `tree-sitter-rattle`
(tree-sitter-rust + Klausel-/ghost/prove!/pin-Regeln + Scanner-Token fuer balancierte
AnTT-Bloecke) erreicht 100 % der lesbaren Corpus-.rt. Das Repo liefert die Bausteine fuer eine
eigene Grammatik selbst (keyword.rt: 56 Keywords, `requires`/`ensures`/`ghost` nur in `.rt`
Keywords — in `.rs` Identifier; token.rt; formale Spezifikation `specs/Grammar.antt`;
AnTT-tree-sitter unter `antt/editors/tree-sitter/`; mindestens 5.564 `.rt`-Dateien als
Konformitaets-Corpus). Eine tree-sitter-rattle-Grammatik existierte nicht; Fork-Aufwand
~4-6 Personentage, time-boxed nach PoC.

## Eigene tree-sitter-Grammatik bauen (Fork-Entscheidung)

Erst die Upstream-Quellen nach fertigen Grammatik-Bausteinen absuchen, bevor ein Fork
beschlossen wird — oft ist die halbe Grammatik schon dokumentiert:

- **Lexer-Quellen:** Keyword-Tabelle, Token-Enum, Identifier-Regeln
  (`keyword.rt`, `token.rt`, `scan.rt` im Syntax-Crate) liefern Keyword- und
  Punctuation-Satz exakt. Kontextuelle Keywords beachten (z. B. in `.rt` Keyword, in `.rs`
  Identifier) → in die `_reserved_identifier`-Mechanik der Upstream-Grammatik einhaengen,
  nicht global als Keyword eintragen. Ein ASCII-only `is_word` vereinfacht die Grammatik.
- **Formale Grammatikspezifikation**, falls vorhanden (z. B. `specs/Grammar.antt` mit
  Submodulen Expressions/Items/Patterns/Types/Words) — autoritative Quelle fuer
  Klausel-Reihenfolgen und Sonderfaelle statt Raten aus Beispielen.
- **Editor-Bausteine im Repo:** `**/editors/tree-sitter/` suchen. Existiert eine
  Grammatik fuer eine eingebettete Sprache (hier AnTT, ~7 KB `grammar.js` + highlights/tags
  queries), ist sie per `queries/injections.scm` fuer die Contract-Bloecke direkt nutzbar
  und macht `.antt` fast zum Abfallprodukt.
- **Konformitaets-Corpus:** alle Quelldateien der Sprache im Repo zaehlen ueber die
  GitHub-API (`git/trees/main?recursive=1`; `truncated: true` heisst Untergrenze) und als
  `tree-sitter test`-Corpus plus „parsed alle, zaehlt ERROR-Knoten"-Skript nutzen. Ein Repo,
  das den eigenen Compiler in der Sprache schreibt, liefert tausende Testdateien.

Fork vom Upstream (Beispiel tree-sitter-rust, MIT):

- **Groesse zuerst messen:** `grammar.js` ~1.700 Zeilen, `src/scanner.c` ~400 Zeilen
  (externe Token fuer raw strings, float literals, nested block comments — der Teil, der
  nicht in grammar.js ausdrueckbar ist und mitgepflegt werden muss), `src/parser.c` ~6,5 MB
  generiert (nie von Hand pflegen), `queries/*.scm`, `test/corpus/*.txt`.
- **Aenderungen bleiben lokalisiert:** Signatur-Regeln (`function_item`,
  `function_signature_item`, Closure-Ausdruck) um optionale Klausel-Liste hinter
  `where_clause` erweitern; `field_declaration` und `parameters` um `ghost`-Varianten;
  neue Item-Rule (`ghost { … };`); Statement (`prove! { … }`); `function_modifiers`
  (`asm`, `&pin mut`); neue Keywords in die Reserved-Identifier-Mechanik.
- **Eingebettete Fremdsprache in `{ … }` nicht mit Regex parsen:** balanciertes
  Bracket-Token im externen Scanner (~40-60 Zeilen C, Strings/Kommentare beachten) als
  opaker Knoten; fuer Highlights optional Injection in die vorhandene Fremdsprachen-Grammatik.
- **Bauen/Packen:** `npx tree-sitter` oder `cargo install tree-sitter-cli` fuer
  `generate`/`test`; Python-Wheel wie das Upstream-Paket (`pyproject.toml` + `setup.py`,
  `Extension` aus `binding.c` + `parser.c` + `scanner.c`, abi3).
  `plugin.yaml`-`python_dependencies` pinnen PyPI-Namen — ein Eigenpaket muss als Wheel
  bereitstehen (Forgejo/PyPI), sonst bleibt es ein Dev-only-Import.
- **Aufwand-Richtwerte:** PoC (Keywords + Klauseln opak + eine Fixture mit 0 ERROR)
  0,5-1 Tag; volle Corpus-Abdeckung 2-4 Tage; ast-grep ✅ via dynamischer Library
  (`scripts/build_ast_grep_lib.sh` im Grammatik-Repo + `data/ast_grep/` in code_intel),
  LSP ✅ via eigenem tree-sitter-Server (Muster `rattle-lsp`, eigenes Repo + Bridge-Eintrag;
  Syntax-Ebene in ~1 Tag, Proofs/Typecheck nur mit Rattle-Compiler).
- **Risiko/Time-box:** Preview-Sprachen ziehen Syntax nach — auf Commit pinnen, CI gegen
  den neuen Upstream-Commit fahren; Fork-Drift vom tree-sitter-Upstream nur bei Bedarf
  mergen (eigene Aenderungen in markierten Bloecken halten). Scheitert nach dem PoC mehr
  als ein Drittel der Corpus-Dateien an Eigenheiten, auf den Alias-Weg zurueckfallen.

## Umsetzungs-Pitfalls beim echten Fork

Konkrete Fallen beim Bau der eigenen Grammatik (Scanner-Dispatcher, 80-Zeichen-Corpus-Header,
Konflikt-Deklarationen, `binding.c`/`scanner.c`-Symbole, py-tree-sitter-0.26/CPython-3.14
Query-GC-Crash, `captures()`-Form) stehen im Skill `tree-sitter-grammar-authoring` mit
`references/corpus-validation.md` und `references/python-binding-and-runtime.md`.
Beim Einbau der neuen Sprache: Grammatik-Import im Plugin IMMER optional halten (try/except
um `import tree_sitter_<lang>`), damit ein fehlendes Wheel nur die neue Sprache ausfallen
laesst und nicht die bestehenden 7 Sprachen deaktiviert.

**Plugin-Skills nicht nur live patchen:** `skill_manage` schreibt bei einem Plugin-Skill in
die LIVE-Kopie (`~/.hermes/plugins/<plugin>/skills/...`), nicht in den Workshop-Checkout.
Aenderungen dort in den Workshop (`skills/references/...`) kopieren und committen, sonst
entfernt der naechste `plugin-deploy` (rsync aus dem Workshop) sie wieder.

## ast-grep fuer eigene Sprachen (dynamische Library)

ast-grep kennt nur seine Built-ins. Eine eigene Sprache (rattle) kommt ueber eine
kompilierte tree-sitter-Library hinein, nicht ueber das Python-Wheel-Binding:

- **Library bauen:** `gcc -shared -fPIC -O2 -std=c11 -I src -o dist/rattle.so -xc
  src/parser.c src/scanner.c` (im Grammatik-Repo `scripts/build_ast_grep_lib.sh`);
  Symbol `tree_sitter_rattle` muss exportiert sein (`nm -D`). Das Wheel-`_binding*.so` ist NICHT
  nutzbar — es baut mit `TREE_SITTER_HIDE_SYMBOLS`.
- **Ablage als Language Pack (nicht mehr in code_intel gebuendelt):** Das eigene Repo
  `rattle-ast-grep` haelt `rattle.so`, `rattle.so.version`, `manifest.json`, `sgconfig.yml`
  (`customLanguages.rattle: {libraryPath: rattle.so, languageSymbol: tree_sitter_rattle,
  extensions: [rt], expandoChar: "µ"}`), `rules/`, `outline/` und `scripts/install-local.sh`.
  Die Installation kopiert das Pack (keine Symlinks) nach
  `~/.local/share/code-intel/ast-grep-languages/rattle/` und den Launcher nach
  `~/.local/bin/rattle-ast-grep`. Fuer Dev/Tests zeigt
  `CODE_INTEL_AST_GREP_LANGUAGE_DIRS` auf den Checkout.
- **Generische Verdrahtung in code_intel:** `tools/ast_grep_languages.py` entdeckt Manifeste
  (Schema 1, Pfad-/sha256-Pruefung, Duplikat-Fehler) und liefert `LanguagePackSpec`;
  `tools/ast_grep_dynamic.py` nutzt diese Specs fuer `ensure_dynamic_languages`,
  `custom_language_cli_args` und `dynamic_language_unavailable_reason`. Aufrufstellen:
  `tools/refactor_extractor.py`, `tools/migration.py`, `tools/batch.py`; die Sprachauflösung
  (`_AST_GREP_LANG_MAP` + Pack-Namen) sitzt in `tools/pattern.py`
  (`resolve_ast_grep_language`). Details: `references/language-packs.md`.
- **`expando_char` ist Pflicht fuer Rust-Derivate:** ohne Expando parsen `$NAME`/`$$$VAR` als
  Makro-Metavariablen (`$$$ARGS` wird ERROR) und Patterns matchen 0 Treffer. Wert ist `"µ"`
  (U+00B5), NICHT `"_"` — mit `"_"` werden literale Identifier wie `_N`/`_T` als Metavariablen
  `$N`/`$T` gelesen. `extensions` ist ein Pflichtfeld von `register_dynamic_language`.
- **CLI:** `-c <sgconfig.yml aus dem Manifest>` mitgeben; ab CLI 0.50 zusaetzlich
  `--custom-languages allow` (`trust` wirkt nur interaktiv, ist an den Config-Pfad gebunden und
  fuer Updates ungeeignet). Die relative `libraryPath` wird gegen die Config-Datei aufgeloest.
  Der Versionsgate mit `run --help`-Fallback bei unbekanntem Banner sitzt in
  `custom_language_cli_args`.
- Fehlt das Pack oder ist es defekt (Library/Config fehlt, sha256 falsch), ist das ein
  ehrlicher Fehler (`dynamic_language_unavailable_reason`) — kein stiller 0-Treffer-Lauf,
  kein Text-Fallback fuer AST-Muster.

### Regelobjekte in code_edit op=refactor

`code_edit op=refactor` nimmt statt `pattern` optional ein ast-grep-Regelobjekt `rule`
(kind, has, inside, regex, all, any, not, matches, ...; `top-level` nur diese Felder).
Verschachtelte `pattern`-Strings liefern wie bisher die Meta-Variablen fuer den Rewrite
(`$NAME`), `pattern` und `rule` schliessen sich gegenseitig aus. Wichtig fuer Rattle:
Funktionen mit `clause_list` treffen Pattern-Strings nicht — Regeln wie
`{"kind": "function_item", "has": {"kind": "clause_list", "stopBy": "end"}}` schon.
ast-grep-Semantik beachten: `has`/`inside` pruefen ohne `stopBy` nur direkte
Nachbarschaft; `"stopBy": "end"` durchsucht alle Nachfahren/Vorfahren. Der Rewrite-Pfad
prueft Platzhalter weiter gegen die deklarierten Einzel-Captures; Schema und
`op_meta` fuehren `pattern`, `rule` als optional (Pflicht nur `path`, `rewrite`).
`code_edit op=batch_refactor` (CLI-Pfad ueber `ast-grep scan --inline-rules` mit
`fix`-Template; braucht `language=`) und `code_migration` (Regel-Dict mit
`"rule": {...}`) akzeptieren ebenfalls `rule` statt `pattern`; `pattern` und `rule`
schliessen sich gegenseitig aus.
