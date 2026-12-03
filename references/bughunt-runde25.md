# Bughunt Runde 25 — Bericht

2026-12-03, Session `9722d3b7-ddd`, Scope comprehensive, Ziel
`/home/jo/dev/plugins/code_intel` @ **0.6.80** (Fixwelle 0.6.78/0.6.79/0.6.80, HEAD `64b1934`).
Vorgänger: R24 (0.6.79 → 0.6.80). Prüfpfad: `bug-hunt-ivory-green/references/fixwelle-pruefen.md`.

Baseline vor der Hunt: **4334 passed, 41 skipped, 0 failed** (4480 collected, 105 deselected).
Gates: `version_check` konsistent (0.6.80 in CHANGELOG/VERSION/plugin.yaml/pyproject.toml),
`validate_gate` 14/15 (Allowlist: security scan), Schema-Budget 4.900 eager Tokens — exakt ausgeschöpft.

## Prüfmatrix

| Welle | Umfang | Ergebnis |
|---|---|---|
| 1 — Diff-first | `v0.6.78..v0.6.80` gelesen, jede Fixstelle als Regressionskandidat | 2 neue Befunde (R25-01, R25-02) + 1 FP (R25-03) |
| 2 — R24-Restpunkte | `export default class`, `declare module`, Dataclass/`__slots__`, `git_blame ref` | 1 Befund (R25-05), 2× kein Befund |
| 3 — Symbol-Queries | 7 Sprachen, Grundformen, Mehrfach-Deklaratoren, Klassenfelder, Go-`const` | 3 Befunde (R25-04, -05, -06) |
| 4 — Guard-Grenzfälle | 20 Kommandos: Heredoc, Redirect, Substitution, Bit-Shift, fd-Dup | 2 Befunde (R25-02, R25-03) |
| 5 — Vakuum-Probe | Fix einzeln revertieren, Zieltest laufen lassen (Kopie) | 1 Befund (R25-09) |
| 6 — Scan + Triage | `preset=python-backend`, 500 Treffer | 0 echte Treffer, 484 FP / 16 wont_fix |

Proben: `~/.hermes/cache/scratch/r25/probe_{symbols,guard,kinds,symlink}.py`, Logs gleicher Ordner,
Vakuum-Kopie `~/.hermes/cache/scratch/r25/code_intel`, Vakuum-Transcript `deleg_0f3e9512`.

## Befunde

| ID | Sev | Datei:Zeile | Kurz |
|---|---|---|---|
| R25-01 | P2 | `tools/base.py:381` | Mehrfach-Deklaration: alle Symbole werden `function` |
| R25-02 | P2 | `hooks.py:515` | Guard-Bypass: `<<` als Bit-Shift in Quotes startet Heredoc-Strip |
| R25-03 | P3 | `hooks.py:636` | Guard-FP: `<` + Source-Pfad im Segment blockt legitime Aufrufe |
| R25-04 | P3 | `tools/symbol_queries.py:452` | Go: `const`/`const`-Gruppe liefert kein Symbol |
| R25-05 | P3 | `tools/symbol_queries.py:61` | TS: `declare const` (ambient_declaration) fehlt |
| R25-06 | P3 | `tools/symbol_queries.py:163` | TS: Klassenfelder (`public_field_definition`) fehlen |
| R25-07 | INFO | `lsp/heuristics.py:390` | Diagnostics meldet `__future__`-Importe als unbenutzt |
| R25-08 | INFO | `README.md:6` | „4113 Tests" gegen 4480 in Zeile 96 |
| R25-09 | P3 | `tests/test_bughunt_r24_queries.py` | TSX-Variante von R24-01 und T/I-Klassifikation ungetestet |

### R25-01 — TS/JS Mehrfach-Deklaration (P2, Regression aus R24-01)

`_classify_symbol_kind` bekommt nur den Statement-Knoten (`lexical_declaration`) und gibt
„function" zurück, sobald **irgendein** Deklarator des Statements ein Arrow/Function-Expression
ist. Der Klassifikator kennt den Deklarator des jeweiligen Symbols nicht.

```
const a = 1, f = () => 2, b = 3;   ->  a=function, f=function, b=function
let c = 4, g = function () {};     ->  c=function
```

Fix: über `name_node.parent` (variable_declarator) entscheiden statt über alle Kinder.
Wirkung: `kind=function`-Filter und `code_graph` liefern Variablen als Funktionen.

### R25-02 — Heredoc-Strip macht den Guard blind (P2, Sicherheit)

`_strip_heredocs` läuft auf dem **rohen** Befehl, vor `_strip_quoted`, und matcht
`<<-?\s*['"]?([A-Za-z_][A-Za-z0-9_]*)` auch innerhalb eines Strings. Ein Bit-Shift mit
Identifier setzt einen Delimiter, der nie wieder auftaucht — alles danach verschwindet aus der
Analyse:

```
python -c "print(1 << n)"\ncat src/app.py     -> allow   (erwartet: block)
python -c "x = y << shift"\ncat src/app.py   -> allow
awk 'BEGIN{print 1 << n}'\ncat src/app.py    -> allow
```

Fix: Heredoc-Erkennung nur außerhalb von Quotes und nur als Redirect-Operator am Segmentende.

### R25-03 — Redirect-Check blockt zu viel (P3, aus R24-02)

Der Check prüft nur „`<` irgendwo im Segment" **und** „Source-Pfad irgendwo im Segment".
Damit fällt jeder Aufruf durch, bei dem der Source-Pfad Argument ist:

```
python src/tool.py < /tmp/in.json   -> block (erwartet allow)
node src/app.js < input.txt         -> block
python src/tool.py 2<&1             -> block
```

Fix: rechte Seite des Redirects prüfen (Ziel muss Source-Endung haben), fd-Duplikation ausnehmen.

### R25-04 — Go-Konstanten (P3)

Der Go-Query hat function/type/var, aber keinen `const_declaration`/`const_spec`-Block.
`const C = 2` und `const ( C1 = iota; C2 )` liefern kein Symbol; `DefaultPort`-Konstanten fehlen
in `symbols`, `overview`, `code_graph`.

### R25-05 / R25-06 — TS-Abdeckung (P3)

`declare const X: string` hängt in `ambient_declaration`, das keiner der vier R24-01-Blöcke
erfasst (`program`/`export_statement`). Klassenfelder sind `public_field_definition` — der Query
kennt nur `method_definition` und `abstract_method_signature`. Eine Klasse mit fünf Feldern und
einer Methode liefert genau zwei Symbole.

### R25-09 — Regressionstests decken nicht alle Varianten (P3)

Vakuum-Probe in einer Kopie, Fix einzeln revertiert:

| Testdatei | Fix weg | Ergebnis |
|---|---|---|
| `test_bughunt_r24_paths.py` | R24-04 | 1 failed, 2 passed → hält |
| `test_bughunt_r24_guard.py` | R24-05 | 2 failed, 8 passed → hält |
| `test_bughunt_r24_guard.py` | R24-02 | 4 failed, 6 passed → hält |
| `test_bughunt_r24_queries.py` | R24-01 / R24-03 | **7 passed in beiden Stufen → Vakuum** |
| `test_bughunt_r24_symbols_files.py` | R24-01 Query (TS) | 1 failed → hält |
| `test_bughunt_r24_symbols_files.py` | R24-01 Query (TS+JS) | 2 failed → hält |
| `test_bughunt_r24_symbols_files.py` | R24-01 Kind (`base.py`/`language.py`) | 3 failed → hält |
| `test_bughunt_r24_symbols_files.py` | R24-03 Go | 1 failed, nur `Alias` (T/I grün) → teilweise |

`test_bughunt_r24_queries.py` prüft nur „Namen nicht leer" und „kein `kind=symbol`" — das
erfüllen die Fixtures über ihre bestehenden function/class/struct-Symbole. Die Datei ist ein
Query-Syntax-Smoke-Test und fängt **keinen** der beiden Fixes. Die TSX-Variablenblöcke aus
R24-01 sind von keinem Test abgedeckt (eigene Gegenprobe: tsx-Blöcke entfernt → 12 passed).
Fix: konkrete Namen/Kinds je Sprachvariante asserten statt „nicht leer".

## Verworfen (kein Befund)

- **`export default class` / `export default function` / `namespace`** — liefern `class`,
  `function`, `module` + inneres `variable`. R24-Restpunkt damit erledigt.
- **Dataclass-Felder** — `@dataclass class C` liefert Klasse **und** Felder als `variable`;
  `__slots__` erscheint als Attribut (Slot-Namen nicht, erwartbar).
- **`git_blame ref`** — `code_git_blame_tool(path, line, limit)` hat keinen `ref`-Parameter und
  `op_meta` bewirbt keinen: kein Vertragsfehler, nur Feature-Lücke (P4-Wunsch).
- **README Zeile 96 (4480)** — stimmt mit `--collect-only`.
- **`tools/base.py:18`** „possibly unused import" — bewusster Re-Export mit `# noqa: F401`.
- **Pattern-Scan** — 500 Treffer, 484 `false_positive` (davon 420 Fixtures unter `tests/`,
  105 `print()` in CLI-Skripten, 3× sha1/md5 als Slug/Dedupe-Schlüssel, Path-Traversal aus
  Betreiber-Env bzw. Worker-`argv`, Command-Injection-Docstring-Match), 16 `wont_fix`
  (`except: pass` an 6 Fallback-Stellen geprüft, alle ohne Zustandsänderung).
- **`iter_source_files(<nicht existierender Pfad>)` → `[]`** — R9-04-Familie, auf dieser Ebene
  unverändert; `code_unused_finder` meldet dagegen sauber „path not found" (`tools/unused.py:706`).

## Zahlen

- Findings: 509 total, **9 offen** (P2=2, P3=5, INFO=2), 484 `false_positive`, 16 `wont_fix`.
- Suite unverändert **4334 passed** (keine Code-Änderung in dieser Runde).
- Kein Fix, kein Commit, kein Version-Bump — Runde 25 ist reine Analyse.

## Offen für Runde 26

- Fixwelle für R25-01/02/03 (Guard + Klassifikation) mit Vakuum-Tests für **alle** Varianten.
- Query-Abdeckung systematisch: pro Sprache alle Deklarationsknoten gegen `_NODE_KIND_MAP`
  abgleichen (Go `const`, TS `ambient_declaration`, `public_field_definition`, JS
  Destructuring-Bindings).
- `tests/` aus dem Pattern-Scan ausschließen (`SCOUT_SCAN_EXCLUDES`) — seit R9 offen, spart
  je Lauf ~420 Triage-Entscheidungen.
- Scout kennt kein `P4` (`SEVERITY_ORDER` endet bei P3 + INFO) — P4-Funde werden als INFO geführt.
