# Bughunt Runde 12 — Abschluss

Datum: 2026-12-02
Version: 0.6.65 → **0.6.66**
Hunt-Session: `79ca560e-df4` (8 Findings)

## Ergebnis in einer Zeile

Sieben R11-Fixes halten der Nachmessung stand, acht neue Befunde belegt — zwei P2
im Vertrag zwischen Dispatcher und Handler, vier P3, zwei INFO. Alle gefixt außer
den beiden INFO; Suite **4112 passed, 41 skipped, 0 failed, Coverage 90,61 %**.

## Phasen

| Task | Ergebnis |
|---|---|
| t0 Baseline | 0.6.65 konsistent, 4134 Tests sammelbar, Werkzeug live (AST vorhanden) |
| t1 Regression | 7 von 8 R11-Fixes halten, R11-10 erledigt; ein Rest bei R11-09 |
| t2 Schema/Handler | 103 Felder, 0 Leichen, 0 Tracking-Umgehungen, 0 falsche `ignored_fields` |
| t3 Grenzfälle | 42 Proben, 0 durchgereichte Exceptions; 5 Befunde |
| t4 Gates | 14 Checks, Validate-Gate verdrahtet, Budget 4.899/4.900 Tokens |
| t5 Findings | 8 erfasst, triagiert; 4 R11-Einträge auf `verified` |
| t6 Fixes | sieben Fixes, 18 neue Tests, Suite grün |
| t7 Abschluss | VERSION/CHANGELOG, dieser Bericht |

## Die Befunde

| ID | Sev | Titel | Status |
|---|---|---|---|
| R12-01 | P2 | `dependency_graph` liefert Roh-Text statt JSON | **gefixt** |
| R12-02 | P2 | `symbol` bei 5 von 6 Graph-Ops kaputt | **gefixt** |
| R12-03 | P3 | `kind`-Enum nicht durchgesetzt → „Datei ist leer" | **gefixt** |
| R12-04 | P3 | Typfehler leaken Python-Interna | **gefixt** (Zahlen/Bools + `path`) |
| R12-05 | P3 | LSP-Heartbeat erzeugt pylsp-Tracebacks | **gefixt** |
| R12-06 | P3 | Dry-Run meldet Erfolg für nicht gelaufene Checks | **gefixt** |
| R12-07 | INFO | `requires path (got: path)` | **gefixt** |
| R12-08 | INFO | negative `line`/`limit` → ganze Datei | offen (dokumentiert) |

## Umsetzung

- `namespaces.py`: `_wrap_text`/`_is_json_object` (Envelope für Text-Antworten im
  JSON-Modus), `_validate_params` (Typ + Enum gegen das **Gruppen**-Schema),
  `_PATH_FIELDS`, `got`-Liste ohne leere Werte.
- `tools/symbols_extractor.py`: `locate_symbol` (Symbol → **Datei** + Zeile, Datei
  oder Projektbaum), `resolve_target_line`, `line_from_symbol`,
  `_resolve_symbol_in_tree` (Cap 300 Dateien, Mehrdeutigkeit als Kandidatenliste).
- `lsp/call_hierarchy.py`: `callers`/`callees` mit `symbol`, Schemas auf
  `required: ["path"]` + `symbol`-Property (identischer Text wie `call_hierarchy`,
  damit das Namespace-Schema unverändert bleibt); `call_hierarchy` nimmt die
  aufgelöste Datei mit.
- `tools/impact.py`: `blast_radius` mit `symbol`, `line`-Default 0 statt 1.
- `tools/diagram.py`: Symbol vor der Spracherkennung auflösen, Datei übernehmen.
- `lsp/bridge/server.py`: `_send_heartbeat` prüft `proc.poll()`, kein RPC mehr.
- `scripts/pre-commit-hook`: `get_head_files()`, Dry-Run prüft den HEAD-Baum.

**Schema-Budget unverändert: 19.597 Zeichen ≈ 4.899 Tokens** (Grenze 4.900). Die
neue Validierung ist Code, kein Schema-Text; `symbol` stand bereits in der Union.

## Testarbeit — inklusive einer echten Eigenregression

18 neue Tests in `tests/test_r12_fixes.py`. Der erste Suite-Lauf war **nicht**
grün (4103 passed, 8 failed). Zwei davon waren echte Fehler meines Fixes:

- `test_migration_keeps_latin1`: Meine generische Typ-Prüfung wies `rules`
  (Liste) ab, weil das Schema `string` deklariert — der Handler akzeptiert
  beides. **Typ-Prüfung auf Zahlen/Booleans eingeschränkt**, Pfadfelder
  separat. Das war der lehrreichste Fehler der Runde: eine Validierung gegen
  Legacy-Schemata, die toleranter sind als ihre Deklaration.
- `test_output_mode`: `format="panel"` wird jetzt vom Dispatcher abgewiesen
  (Enum von `dependency_graph`), nicht mehr vom Handler. Absicht erfüllt,
  Prüfstelle verschoben — Test entsprechend umgeschrieben.

Sechs weitere waren veraltete Erwartungen an bewusst geändertes Verhalten:
`blast_radius`-Handler-Defaults, die vier Heartbeat-Tests (RPC → `poll()`),
`resolve_symbol_position` bei Verzeichnissen, und die auf „19 Symbole"
festgenagelte Health-Check-Zahl (real 22, jetzt per Regex geprüft).

## Verifikation

```
pytest tests -q --cov --cov-fail-under=90
→ 4112 passed, 41 skipped, 4 warnings, Coverage 90.61 %, exit 0
ruff check namespaces.py tools/ lsp/ tests/ scripts/ → All checks passed
version_check.py → 0.6.66 konsistent in CHANGELOG.md, VERSION, plugin.yaml, pyproject.toml
```

Nicht committet und nicht getaggt: Der Commit über den vollen Hook ist der
nächste Schritt und gehört abgesegnet.

## Lehren für den nächsten Hunt

1. **Registry-Mock: Parameter muss `name` heißen.** Der Host ruft
   `register(name=...)` als Keyword; ein Mock mit `def register(self, n, ...)`
   scheitert mit „missing 1 required positional argument" und sieht wie „0/7
   registriert" aus — dieselbe Falle wie R11-06.
2. **Typ-Validierung gegen Legacy-Schemata ist gefährlich.** Die Schemas sind
   enger als die Handler. Nur prüfen, wo der Fehler wirklich entsteht
   (Vergleiche/Arithmetik auf Zahlen), nicht pauschal.
3. **`symbol` braucht die Datei, nicht die Zeile.** Ein Symbol im Projektbaum
   liegt in einer anderen Datei als der übergebene `path`; wer nur die Zeile
   zurückgibt, lässt den Aufrufer mit einem Verzeichnis weiterarbeiten.
4. **Der `required`-Check des Dispatchers liest das Ziel-Tool-Schema, nicht
   `op_meta`.** `op_meta` ist Doku; Fixes an `required` müssen ins Schema.
5. **Nach jedem Release den Diff hunten.** Der Gesamtcode war sauber; alles
   Neue lag eine Ebene tiefer, dort wo R10/R11 die Semantik verschoben haben.
