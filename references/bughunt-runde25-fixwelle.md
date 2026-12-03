# Bughunt Runde 25 — Fixwelle 0.6.81

2026-12-03. Basis 0.6.80, Ziel alle neun offenen Befunde aus
`bughunt-runde25.md` (Session `9722d3b7-ddd`).

## Was geändert ist

| ID | Datei | Änderung |
|---|---|---|
| R25-01 | `tools/base.py`, `tools/symbols.py`, `tools/symbols_extractor.py` | `_classify_symbol_kind(def_node, name_node)`: Kind am Deklarator des Symbols statt am ganzen Statement |
| R25-02 | `hooks.py` | `_heredoc_delimiter` mit Quote-State; `<<`/`<<<`/`<<=` innerhalb von Quotes zählen nicht |
| R25-03 | `hooks.py` | Redirect-Check prüft das Ziel (`<\s*pfad`), fd-Dup `2<&1` ausgenommen |
| R25-04 | `tools/symbol_queries.py`, `tools/language.py` | Go `const_declaration`/`const_spec` → `constant` |
| R25-05 | `tools/symbol_queries.py` | `ambient_declaration`-Blöcke für typescript und tsx |
| R25-06 | `tools/symbol_queries.py`, `tools/language.py` | `public_field_definition` (TS/TSX) und `field_definition` (JS) → `field` |
| R25-07 | `lsp/heuristics.py` | `__future__`-Importe aus der Unused-Diagnostik |
| R25-08 | `README.md` | 4113 → 4480 Tests |
| R25-09 | `tests/test_bughunt_r24_queries.py` | konkrete Namen/Kinds je Sprache statt „nicht leer" |

## Tests

Neu: `tests/test_bughunt_r25_fixes.py` — 18 Tests in sieben Klassen
(`mehrfach`, `heredoc_shift`, `redirect`, `go_const`, `declare`, `felder`, `future`).
Verschärft: `tests/test_bughunt_r24_queries.py`.

Vakuum-Probe der verschärften Datei (Kopie `scratch/r25/vac2b/code_intel`, Blöcke entfernt):

```
mit Bloecken:   7 passed
ohne Bloecke:   4 failed (go, javascript, tsx, typescript), 3 passed (java, python, rust)
```

Die drei grünen sind die Sprachen, deren Blöcke unangetastet blieben — genau das erwartete
Verhalten. Vorher blieb die Datei in beiden Revert-Stufen mit 7 passed grün.

## Zahlen

- Suite: **4334 → 4352 passed**, 41 skipped, 0 failed (125 s).
- `version_check`: 0.6.81 konsistent in CHANGELOG/VERSION/plugin.yaml/pyproject.toml.
- `validate_gate`: 14/15 (Allowlist: security scan).
- Pre-Commit-Hook: alle 15 Checks, Coverage 91 %, Laufzeit-Suite (Python 3.14) 4341 passed, 42 skipped.
- Release **0.6.81**, Commit `bc5ee77`, Tag `v0.6.81`, gepusht auf `origin/main`.
- Deploy: `plugin-deploy code_intel` — doctor 7 Tools / 4 Hooks, Live jetzt 0.6.81, 68 Plugins neu geladen.
- Live-Anker im Frischprozess (12 Prüfungen, alle OK): Mehrfach-Deklaration (a=variable,
  f=function, b=variable), Shift-Bypass → block, `python src/tool.py < /tmp/in.json` → allow,
  while-read → block, Go `C`/`C2` = constant, TS `DECL` = variable, TS `field` = field,
  `__future__` ohne Diagnose, `os` weiterhin gemeldet.

## Nicht in dieser Welle

- `iter_source_files(<nicht existierender Pfad>)` → `[]` (R9-04-Familie, P4).
- `code_git op=git_blame` ohne `ref` (Feature-Wunsch, kein Vertragsfehler).
- `SCOUT_SCAN_EXCLUDES` für `tests/` im Pattern-Scan (Scout, nicht code_intel).
