# Bughunt Runde 12 — Gates und Pre-Commit (t4)

Datum: 2026-12-02
Prüfobjekt: `.githooks/pre-commit` (1093 Zeilen, 14 Checks),
`scripts/validate_gate.py`, `.woodpecker.yml`.

## Aufbau

Der Hook führt 14 Checks aus, davon 13 wirksam (11 ist der Fallback für 10):

| # | Check | blockierend |
|---|---|---|
| 1 | README-Generator | nein |
| 2 | Version-Consistency | nein |
| 3-4 | YAML-/TOML-Syntax | nein |
| 5 | Large-File-Warnung | nein |
| 6 | CHANGELOG-Disziplin | nein |
| 7 | Trailing Whitespace / Conflict-Marker (`git diff --cached --check`) | ja |
| 8 | Merge-Conflict-Scan | ja |
| 9 | Secrets (Regex) | ja |
| 10 | Schema-Budget (`tool_schema_audit.py`) | ja |
| — | Token-Gate (fail-closed) | ja |
| 13 | Validate-Gate (Hermes-Plugin-Validator) | ja |
| 11 | `debug`-Statements | ja |
| 12 | Ruff | ja |
| 14 | Pytest (selektiv) | ja |
| 13b | Coverage-Gate | ja |

Abbruch bei allen blockierenden Checks (`return 1`). `only_docs` (kein `.py`
staged) beendet nach Ruff mit `return 0` und überspringt Tests und Coverage.

## Lauf vom 2026-12-02

```
✅ Version 0.6.65 konsistent
✅ Schema-Budget: code_intel: 7 Tools, 19,597 Zeichen ≈ 4,899 Tokens (alle eager)
✅ Token-Gate: code_intel: 7 Tools, eager 4,899 Tok, gesamt 4,899 Tok
🧩 Validate-Gate (hermes plugins validate)... ✅
→ exit 0
```

Der Validate-Gate aus R11-07 ist wirklich eingehängt (Zeile 1027) und läuft
blockierend; bei Rot ist der einzige Ausweg die Allowlist in
`references/core_override_allowlist.txt`, kein Flag. Genau wie deklariert.

## Was ich falsch vermutet hatte

Erster Verdacht: `SKIP_PRECOMMIT=1` stehe nur im Docstring und werde nie
ausgewertet. Falsch — die Auswertung steht in Zeile 962-965, mein Grep war
abgeschnitten. Ebenso die Zeitmessung: `start_time` wird in Zeile 967 gesetzt,
der `dir()`-Trick in der Ausgabe funktioniert, weil die Variable lokal ist.
Beides **kein Befund**.

## Befund R12-06 (P3): `--dry-run` prüft bei leerem Index nur drei Checks

`only_docs = not has_any(staged, ".py")` (Zeile 972). Bei `--dry-run` mit
_leerem_ Index ist `staged` leer, also `only_docs=True` — der Lauf endet nach
Ruff mit „Nur Dokumentation geändert — Tests übersprungen". Ein Dry-Run auf
einem sauberen Arbeitsbaum suggeriert damit „alles grün", geprüft wurden aber
nur Version-Consistency, Schema-/Token-Budget und Validate-Gate. Tests, Coverage,
Ruff und Secret-Scan laufen nicht.

Kein Produktionsfehler, aber ein irreführendes Signal — der Hook meldet Erfolg
für Prüfungen, die er nicht ausgeführt hat. Sev P3, Fix: bei `dry_run` ohne
staged Dateien die Python-Dateien aus `HEAD` nehmen oder die Ausgabe als
„3 von 14 Checks" kennzeichnen.

## Betriebsbefund: Schema-Budget hat ein Token Luft

`4,899 Tokens` eager bei einem Deckel von `4,900`. Das Gate ist damit am
Anschlag: jede neue Property-Beschreibung, jedes zusätzliche Enum-Mitglied im
Schema bricht den Commit. Für Runde 12 heißt das konkret: Fixes dürfen das
Schema nicht verlängern. `symbol` für `callers`/`callees`/`blast_radius` ist
deshalb **nicht** über neue Property-Texte zu lösen — die Property existiert
schon im Schema, es geht nur um `op_meta.required` und die Handler-Logik.

## Fazit

Die Gates sind scharf und tatsächlich verdrahtet: Validate-Gate blockierend,
Coverage fail-closed, Token-Budget bei 99,98 % Auslastung. Ein einziger
Befund bleibt — der Dry-Run meldet Erfolg für nicht gelaufene Checks (P3).
Alles andere, was ich zunächst für kaputt hielt, war mein eigener abgeschnittener
Grep.
