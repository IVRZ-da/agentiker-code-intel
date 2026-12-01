# code_intel — Bughunt Runde 10: Baseline

**Datum:** 2026-12-01 · **Version:** 0.6.59 · **Commit:** `3dc5354`
**Session:** `cfd7296e-913` · **Scope:** comprehensive

## Testsuite (vor dem Hunt, unverändert)

```
cd /home/jo/.hermes/plugins/code_intel
env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q --no-cov
→ 3983 passed, 41 skipped, 4 xfailed, 4 warnings in 107.95s
```

Arbeitsbaum bei Hunt-Beginn: sauber (einzige Änderung: diese Datei plus
`bughunt-runde9-abschluss.md`).

## Werkzeug-Liveprobe im Frischprozess

Harness: `/home/jo/.hermes/cache/scratch/r10probe/dispatch_probe.py` und `probe2.py`.
Kein Gateway-Cache: eigenes `sys.path` auf `/home/jo/.hermes/plugins`, Katalog über
`build_catalog(code_intel._register_ast_tools, register_lsp_tools)` + `build_tool_specs`.

| Prüfung | Ergebnis |
|---|---|
| Gruppen im Katalog | 7 (`code_search`, `code_lsp`, `code_graph`, `code_edit`, `code_git`, `code_meta`, `code_review`) |
| Schema-Größe (JSON, ohne Handler) | 20 891 Bytes |
| `ignored_fields` (R8-40) | wirkt: `symbols depth=3` → `["depth"]`, `overview character=5` → `["character"]`, `metrics max_depth=2` → `["max_depth"]`; gelesene Felder nicht gemeldet |
| `max_results=0` (R8-17) | „unbegrenzt" bestätigt (2 Symbole bei 0 und bei 10^6) |
| leere Datei (Welle 3) | `total_lines: 0`, `symbols: []`, `status: ok` |
| Syntaxfehler (Welle 3) | `symbols: 1`, `syntax_errors: true`, `status: ok` |
| fehlender Pfad | `status: error` bei `unused_finder`, `search`, `lsp diagnostics`, `callers` — kein „0 Treffer" mehr |
| `dependency_graph format=json` auf 259 Dateien | 7 701 Bytes, `status: partial`, `truncated` gesetzt, `edges` gekürzt — Cap greift, Nutzlast bleibt (R9-01 hält) |
| `code_search op=search` mit tree-sitter-Query | funktioniert (`(function_definition) @fn` → 2 Treffer, `(identifier) @id` → 7); Feld heißt `match_count`, nicht `matches` |
| `code_search op=search` mit `alpha` / `def ` | `status: error` „query rejected by tree-sitter" — erwartetes Verhalten, aber siehe Track C (UX) |

**Nebenbefund des Harness-Baus (kein Plugin-Fehler):** `build_catalog` mit nur
`_register_ast_tools` und einem No-op für LSP lässt `code_lsp` stillschweigend aus dem
Katalog fallen und loggt „code_lsp has no ops in catalog, skipped". Der Plugin-Entry macht
es richtig (`_register_lsp`). Ein Test, der nur sechs Gruppen prüft, würde das nicht
bemerken — Kandidat für Track B.

## Ausgangslage für die Tracks

- Runde 9 hat 70 Dateien / +5142 Zeilen seit `79bb9b7` angefasst — Track A prüft diesen Code.
- Die Schema-Gruppen vereinigen die Felder aller Ops (766 op×Feld-Kombinationen, davon in
  Runde 9 vier wirkungslose gefunden) — Track B prüft, ob die Liste vollständig ist.
- Track C: Live-Proben auf Grenzfälle im Frischprozess (Symlink, Emoji, CRLF, latin-1,
  große Dateien, Verzeichnis mit einer Datei).
- Track D: welche der im Runde-9-Abschluss als „offen" notierten Punkte sind am Code
  tatsächlich offen — nicht am CHANGELOG.
