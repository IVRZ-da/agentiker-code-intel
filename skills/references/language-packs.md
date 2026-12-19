# ast-grep Language Packs (generischer Mechanismus)

Custom ast-grep-Sprachen (z. B. Rattle) werden nicht mehr in code_intel
mitgeliefert. Ein **Language Pack** ist ein Verzeichnis mit `manifest.json`,
Shared Library und `sgconfig.yml` und wird zur Laufzeit ueber Manifeste
entdeckt. `rattle-ast-grep` ist das erste Pack; code_intel ist Rattle-agnostisch.

## Discovery

Reihenfolge (erste passende Quelle gewinnt):

1. expliziter `roots`-Parameter von `discover_packs()` (nur intern/Tests)
2. Umgebungsvariable `CODE_INTEL_AST_GREP_LANGUAGE_DIRS`: `os.pathsep`-getrennte
   Wurzeln (ersetzt die Default-Quelle, wenn gesetzt)
3. Default: `${XDG_DATA_HOME:-~/.local/share}/code-intel/ast-grep-languages`

Jede Wurzel darf selbst ein `manifest.json` enthalten und/oder Unterverzeichnisse
mit `<kind>/manifest.json`. Reihenfolge ist deterministisch sortiert. Doppelte
Sprachnamen sind ein Fehler; das erste Pack gewinnt.

## manifest.json (Schema 1)

```json
{
  "schema": 1,
  "name": "rattle",
  "description": "Rattle (.rt) language pack",
  "version": "0.1.0",
  "grammar_version": "0.1.6",
  "extensions": ["rt"],
  "expando_char": "µ",
  "library": "rattle.so",
  "library_sha256": "<64 hex>",
  "config": "sgconfig.yml",
  "rules_dir": "rules",
  "outline": "outline/rattle.yml"
}
```

Pflicht: `schema`, `name` (`[a-z][a-z0-9_-]*`), `extensions`, `expando_char`
(genau ein Zeichen), `library`, `library_sha256`, `config`, `version`.
Optional: `description`, `grammar_version`, `rules_dir`, `outline` (muessen
existieren, wenn deklariert).

Alle Dateipfade sind relativ zum Manifest-Verzeichnis, duerfen nicht absolut
sein und nicht per `..` herausfuehren. `code_intel.tools.ast_grep_languages`
liefert `LanguagePackSpec`-Objekte, prueft beim Laden Schema/Pfade/Duplikate
und meldet ueber `pack_error(spec)` fehlende Dateien oder falsche sha256 ehrlich
als Fehler — nie als stille 0-Treffer-Suche. `pack_error` prueft zusaetzlich
den Inhalt von `sgconfig.yml` gegen das Manifest: Eintrag
`customLanguages.<name>` mit passendem `libraryPath`, `extensions`,
`expandoChar` (und, falls gesetzt, `languageSymbol: tree_sitter_<name>`);
unlesbare Configs sind ein Fehler, kein stiller Fallback.

Fehlschlaege bei `register_dynamic_language` (z. B. inkompatible Library)
werden pro Prozess negativ gecacht: das Pack wird nicht bei jedem Aufruf
erneut registriert, die Warnung erscheint nur einmal. Ein Prozess-Neustart bzw.
`_reset_state_for_tests()` in Tests erlaubt einen neuen Versuch.

Multiplattform: Die ausgelieferte `rattle.so` ist ein x86-64-Linux-ELF
(tree-sitter-rattle 0.1.6). Auf anderen Architekturen (z. B. ARM) ist sie
nicht ladbar — dort muss `scripts/build.sh` auf der Zielplattform laufen bzw.
ein eigenes Pack/`libraryPath`-Mapping bereitgestellt werden; es gibt keinen
stillen Fallback auf eine gebuendelte Library.

## Installation eines Packs

Packs bringen ein `scripts/install-local.sh` mit. Konvention (rattle-ast-grep):

- kopiert Manifest, sgconfig, Library, Stamp und `VERSION` als echte Dateien
  (keine Symlinks) nach
  `~/.local/share/code-intel/ast-grep-languages/<name>/`
- synct optionale `rules/`/`outline/` ohne Altlasten
- legt einen Launcher unter `~/.local/bin/<name>-ast-grep` an, der
  `ast-grep <subcommand> -c <sgconfig> --custom-languages allow ...` aufruft

Fuer Entwicklung/Tests kann `CODE_INTEL_AST_GREP_LANGUAGE_DIRS` direkt auf
einen Repo-Checkout zeigen (Wurzel mit `manifest.json` oder Unterverzeichnis).

## Sicherheit und CLI

- Native Libraries brauchen ab CLI 0.50 `--custom-languages allow` pro Aufruf;
  `trust` ist an den Config-Pfad gebunden, nicht an den Inhalt, und ist fuer
  Updates ungeeignet.
- code_intel registriert Packs per Python-API (`register_dynamic_language`) mit
  `library_path`, `extensions`, `expando_char` aus dem Manifest.
- Keine non-PyPI-Wheels in `plugin.yaml` pinnen: Hermes-Runtime-Rebuilds wuerden
  sonst das Plugin deaktivieren. Packs liegen ausserhalb der venv.
- `library_sha256` wird gegen die tatsaechliche Datei geprueft.
