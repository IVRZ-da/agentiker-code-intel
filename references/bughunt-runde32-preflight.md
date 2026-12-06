# Bughunt Runde 32 — Preflight

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `0895e28` (VERSION 0.6.90,
Tag `v0.6.90`) · Live `~/.hermes/plugins/code_intel` 0.6.90 (identisch; Unterschiede nur
`.deploy.json`, `tests/`, Notiz in `references/bughunt-runde31.md`) · Hunt-Session
`24986cf5-d45` · Plan `bughunt-r32-code-intel`

## Baseline

| Pruefung | Ergebnis |
|---|---|
| Volle Suite (Dev-venv 3.13.5, `TMPDIR=/dev/shm`, `env -u PYTHONPATH`) | **4532 passed, 41 skipped, 10 warnings in 108,12 s**, RC 0 |
| Arbeitsbaum vor dem Hunt | clean (`git status --porcelain` leer), `main` 3 Commits vor `origin/main` |
| Screening `scripts/debug_all_ops.py --mode both` | **68 ok, 2 error, 0 semantisch auffaellig** (70 Ops). Rot: `code_lsp.implementations`, `code_lsp.linked_editing` (seit R28 als legitime Leerantwort gefuehrt) |
| Auffaellig im Screening-Log | `code_duplicates` reisst auf dem eigenen Repo zweimal das 60-s-Zeitbudget (2 Namespace-Laeufe) — Ergebnis unvollstaendig; R9C-10 bleibt offen |
| Vorrunde | R31 (15 Befunde, Fixwelle 0.6.90) |

Rohdaten: `/dev/shm/r32-baseline.log`, `/dev/shm/r32-ops.log`. Das Screening liefert in dieser
Runde keinen Einstieg; alle Befunde kommen aus gezielten Proben.

## Auftrag der Runde (aus R31 „Naechster Schritt")

1. Die sechs ungepruefte Schreibpfade `insert_before`, `insert_after`, `move`, `safe_delete`,
   `format`, `migration` (R31 deckte nur `rename`/`refactor`/`replace_body`, 27 Faelle).
2. R31-02 (`rename`-Deckung) gegen pyright/tsc wiederholen — die Schwelle war pylsp-spezifisch.
3. `_syntax_error` dekodiert weiter hart UTF-8; R31-03 hat nur den Schreibpfad geheilt.

## R31-Fixwelle am Code (diff-first, `git diff v0.6.89..HEAD`)

10 Quelldateien, 769 Insertions (davon 328 Zeilen Tests):

| Fix | Deklarierter Ort | Befund beim Lesen |
|---|---|---|
| R31-01 Scanwurzel | `lsp/heuristics.py:_ast_fallback_references` | haelt: `root = Path(file_path).resolve().parent`, `scan_root` im Payload |
| R31-02 rename-Deckung | `lsp/tools_handler.py::_rename_missing_files` | haelt mechanisch; greift auch im Preview, `status: partial`, schreibt nichts |
| R31-03 Kodierung | `tools/ast_edit_tools/replace_body.py:_detect_source_encoding` | haelt im **Schreibpfad**; `_syntax_error` (Z. 68) dekodiert weiter `utf-8-sig, errors="replace"` |
| R31-04 callers-Filter | `lsp/call_hierarchy.py::_looks_like_call` | AST fuer Python, Regex sonst; mehrzeilige Aufrufe und Attribute offen |
| R31-05 `character=0` | `lsp/extra/completion.py::_lsp_column` | haelt in allen vier Ops |
| R31-06 pr_impact | `tools/impact.py::_changed_line_ranges` | zaehlt nur Zielseite; reine Loeschung (`+1,0`) ergibt leere Menge |
| R31-07/08 Scans | `tools/search_extractor.py::_scan_truncated`, `tools/path_hints.py` | haelt; Abbruch jetzt vor `produced += 1` |
| R31-11 rename-Preview | `lsp/bridge/server.py::_build_rename_preview` | Volltext-Erkennung heuristisch (`text.count("\n") >= end`) |
| R31-13 Rechte | `write_source` in `rename`/`replace_body` | haelt dort; `insert_*`/`move`/`safe_delete` schreiben weiter `write_bytes` |
| R31-14/15 LSP-Leerbefund | `lsp/call_hierarchy.py`, `tools/capsule.py` | haelt: `if callers:` bzw. Fallback bei leerem Befund |

## Hypothesenliste

Aus dem Code abgeleitet; jede Probe belegt oder widerlegt. Widerlegtes gehoert als `WIDERLEGT`
in den Probebericht.

### Achse A — ungepruefte Schreibpfade

- **A1 Kodierung.** `insert.py:69` `code.encode("utf-8")`, dann `write_bytes` (Z. 90/93) — in
  einer latin-1-Datei entsteht gemischte Kodierung (gleiche Klasse wie R31-03).
- **A2 Zeilenenden.** `newline=True` haengt `b"\n"` an; in CRLF-Dateien gemischte Zeilenenden.
- **A3 Schreibweise.** `write_bytes` statt `write_source` — 0444-Verhalten, Atomaritaet,
  Modus-Erhalt, Backup-Rest bei Fehler.
- **A4 `safe_delete`.** Loescht nur den Symbolbereich — Dekoratoren, Docstring-Kommentare und
  Leerzeilen davor bleiben als Waisen; Aufrufer im gleichen Verzeichnis bleiben kaputt (erwartet).
- **A5 `move`.** Cross-File-Importe am alten Ort, `py_compile`/`import` nach dem Move.
- **A6 `migration`.** Schreibpfad-Kodierung, Backup, Teilfehler bei mehreren Dateien.
- **A7 `format`.** Existiert die Op-Antwort ohne installierten Formatter? `dry_run`?
- **A8 Insert-Position.** `insert_before` auf ein Symbol nach `from __future__`/Modul-Docstring
  bzw. vor eine dekorierte Funktion — Positionierung an `start_byte` (Dekorator?) und
  resultierende Parsebarkeit.

### Achse B — R31-Regression und offene Punkte

- **B1 `_syntax_error`.** latin-1-Datei mit Umlaut im Identifier (`groesse` als `größe`) wird
  mit Ersatzzeichen geparst → falscher SyntaxError blockiert eine legitime Ersetzung.
- **B2 rename-Deckung.** Greift `_rename_missing_files` bei 1–2-Zeichen-Namen (Fixture neu
  bauen, nicht das R31-Fixture voraussetzen)? Verhaelt sich `refactor` (Textpfad) gleich?
- **B3 `_looks_like_call`.** Mehrzeiliger Aufruf, `self.target(...)`, `@target`, `await target(...)`,
  `f"{target(1)}"`, `x = 1  # target(2)`.
- **B4 `_changed_line_ranges`.** Reine Loeschung, Rename ohne Zeilenaenderung, mehrere Hunks,
  neue/geloeschte Datei.
- **B5 Scan-Statistiken.** `max_files` exakt erreicht, `time_budget`-Abbruch, `scan_reason`.
- **B6 rename-Preview.** Volltext-Erkennung bei kurzer Datei / mehreren Edits je Datei.
- **B7 `_lsp_column`.** `character` = 0, 1, `None`, 10**9, -5.

### Achse C — Vertrag und Grenzargumente quer ueber die Ops

- **C1 Eingaben.** `path` leer/Verzeichnis/`None`, `max_results` 0/-1/10**9, `line` 0/-1/10**9,
  `symbol` leer/unbekannt, `language` falsch, unbekannter `op`, Duplikat-Argument.
- **C2 Ausgabeformat.** `format=json|panel|text` im selben Prozess, `cap_output`-Deckel (8 KB).
- **C3 Sonderdateien.** Leere Datei, Binaerdatei, FIFO, Symlink, Pfad mit Leerzeichen/Umlaut.
- **C4 Zaehler.** `total`/`count` gegen Listenlaenge, `truncated`-Feld gegen echte Kappung.

## Harness-Regeln

- Proben im Frischprozess: `env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/.hermes/plugins`,
  `HERMES_HOME=$(mktemp -d)`, Dev-venv `/home/jo/.hermes/hermes-agent/venv/bin/python3`,
  `_fmt.set_output_mode("json")`, Aufruf durch `namespaces.build_catalog(register_ast, register_lsp)`.
- Fixtures nur unter `/home/jo/.hermes/cache/scratch/r32/<achse>/`.
- Positiv- und Gegenfall im selben Skript, erste Ausgabezeile = aufgeloeste Wurzel.
- Kein Schreiben in die Werkstatt ausser der eigenen Berichtsdatei; `git status --porcelain` am
  Ende leer bis auf `references/`.
