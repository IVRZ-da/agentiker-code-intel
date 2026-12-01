# Runde 8 — Analyse D: eigene Direktproben (Vertragsgrenzen)

Alle Proben read-only gegen den echten Code, ausgeführt im Plugin-venv
(`~/.hermes/hermes-agent/venv/bin/python`, dort sind die AST-Pakete vorhanden).
Baseline derselben Suite: 3757 passed, 41 skipped, 4 xfailed, 105 s, Coverage 90 %.

## R8-D1 — Der laufende Agent hat keine AST-Pakete: code_intel ist im Betrieb blind (P1)

Beleg (Log, jede Session-Ladung erneut — 18:32:18, 18:32:31, 18:34:55):

```
WARNING hermes_plugins.agentiker_code_intel: code_intel: 8 Python-Abhaengigkeit(en) fehlen:
tree-sitter, ast-grep-py, tree-sitter-python, -typescript, -javascript, -go, -rust, -java
Aktives venv: /home/jo/.hermes/tools/python-3.14.9+20261021-linux-x64
```

Beleg (Live-Aufruf, nicht reproduzierbar nachgestellt):

```
code_search op=overview path=…/_fmt.py  ->  "Tree-sitter not available."
code_search op=symbols  path=…/_fmt.py  ->  "Code intelligence dependencies are not installed.
                                             Please run: uv pip install 'hermes-agent[code-intel]'"
```

Wirkung: Jeder AST-Op (overview, symbols, capsule, query, search_by_error, impact,
blast_radius, edit, refactor, migration, duplicates, unused, deadcode, tests_for_symbol,
type_hierarchy) ist im Betrieb funktionslos. Die 3757 grünen Tests beweisen nichts
darüber, weil sie im venv laufen — genau die Klasse „Tests grün, Produkt blind“.

Ursache: Hermes-Update auf eine neue Runtime (`tools/python-3.14.9+…`) ohne
`hermes pm repair`; `python_dependencies` in plugin.yaml wird laut Kommentar dort nie
automatisch installiert.

## R8-D2 — Zwei Fehlermeldungen, und die sichtbare ist falsch (P2)

- `overview` sagt nur „Tree-sitter not available.“ — ohne Reparaturhinweis.
- `symbols` empfiehlt `uv pip install 'hermes-agent[code-intel]'`. Das ist **nicht** der
  Weg: `_ensure_deps()` (__init__.py:501-545) dokumentiert korrekt
  `hermes pm repair` bzw. `uv pip install --python <sys.executable> …`. Die Extra-Angabe
  installiert in ein fremdes Environment und lässt den Fehler bestehen.
- Beide Texte widersprechen der Logzeile, die den richtigen Befehl nennt.

Wirkung: Ein Agent, der dem Hinweis folgt, „repariert“ und bekommt denselben Fehler —
er sucht dann den Fehler beim Werkzeug oder beim Pfad.

## R8-D3 — Ungültiges Regex wird zu „nichts gefunden“ (P2)

```
code_search op=search path=/tmp/r8 pattern="["
  -> status ok, message "No matches found in directory.",
     files_scanned 0, files_with_matches 0, match_count 0
```

0 gescannte Dateien bei einem ungültigen Muster ist die ehrliche Kennzahl, die
`message` behauptet aber das Gegenteil („es gibt nichts“). Ein Modell schließt
„Muster kommt im Code nicht vor“. Kontrollprobe mit gültigem Muster auf demselben
Pfad: 2 Dateien, 2 Treffer.

## R8-D4 — `max_results=0` schneidet die Dateiliste leer (P2, Fortsetzung des R7-Bonus)

```
code_search op=search path=…/tools pattern="def " max_results=0   -> files_scanned 0, "No matches"
code_search op=search path=…/tools pattern="def " max_results=-1  -> files_scanned 0, "No matches"
code_search op=search path=…/tools pattern="def " max_results=50  -> Treffer, files_scanned 47
```

Derselbe Fehler wurde in Runde 7 Welle 2 in `_collect_function_definitions`
(`max_files=0` → `[:0]`) gefunden und dort behoben — in `tools/search.py` lebt er weiter.
`max_results` wirkt hier auf die **Dateiliste**, nicht auf die Trefferzahl.

## R8-D5 — Kein Hard-Cap: `max_results=10**9` liefert 259 685 Zeichen (P3)

`op_meta.py:48` deklariert für `search` „default 50, budget 1500“. Mit einem hohen
Modellwert liefert das Werkzeug 260 KB in einem Tool-Result. Ein Cap (z. B. 2 000) existiert
nicht; die Antwort kennzeichnet auch nicht, dass sie gekürzt wurde — sie wurde nicht gekürzt.

## R8-D6 — `symbols` auf ein Verzeichnis: 92 171 Zeichen ohne Deckel (P3)

```
code_search op=symbols path=…/plugins/code_intel -> len 92 171
```

R7-16 hat nur `code_overview(dir)` gedeckelt. Derselbe Aufruf über `symbols` liefert die
Symboltabelle aller Dateien ungebremst.

## R8-D7 — Datei-Randfälle: Zeilenzahl und Parse-Fehler (P3)

| Eingabe | Antwort |
|---|---|
| leere Datei (0 Byte) | `total_lines: 1`, `symbols: []`, message „File may be empty or language not supported“ |
| `def f(:` | `symbol_count: 1`, Symbol `f` mit `signature: 'def f(:'` — kein Hinweis auf Syntaxfehler |
| Binärdatei | korrekt: „Unsupported language …“ |
| `.VERSION` (keine Endung) | korrekt: „Unsupported language …“ |

`total_lines: 1` für 0 Byte und das erfundene Symbol bei kaputter Syntax sind klein, aber
sie täuschen einen gesunden Parse vor.

## R8-D8 — Vier xfail-Tests dokumentieren eine falsche Erwartung (P3)

`tests/test_type_hierarchy.py:723,780,830,871`:

```
@pytest.mark.xfail(reason="Pre-existing: fake AST nodes with out-of-range byte range
                          don't raise IndexError (Python slicing is safe)")
```

Der Test erwartet einen `IndexError`, den Python-Slicing nie wirft — er kann nur xfail sein.
Das ist ein grüner Lauf, der eine kaputte Erwartung als „bekannt“ archiviert (Hausregel:
kein xfail für aufgegebene Tests, entweder echtes Verhalten prüfen oder löschen).

## Offen (an Analyse C übergeben)

`format=json` an `_handle_code_duplicates` liefert ein Rich-Panel, identisch zu
`format=panel|bogus|None`. Ob das ein Fehler ist, hängt davon ab, ob die Auflösung im
Dispatcher (`namespaces._make_handler`) oder im `_fmt`-Dekorator sitzt — direkte
Handler-Aufrufe umgehen diese Schicht. Nicht als Befund notiert, bis der echte Tool-Pfad
geprüft ist.
