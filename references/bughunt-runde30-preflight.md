# Bughunt Runde 30 — Preflight

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `fb5d7bd` (0.6.87)
· Hunt-Session `e3239674-49b` · Plan `2026-12-05-bughunt-runde-30-auf-code-intel-werkst…`

## Ausgangslage

| Punkt | Wert |
|---|---|
| VERSION Werkstatt | 0.6.87 |
| VERSION Live (`~/.hermes/plugins/code_intel`) | 0.6.87 |
| letzter Commit | `fb5d7bd bughunt runde 29: fixwelle … (0.6.87)` |
| Tag | `v0.6.87` |
| Arbeitsbaum | clean (`git status --short` leer) |
| vorherige Runde | R29, 6 Befunde (1×P2, 5×P3), Fixwelle in 0.6.87 |

## R29-Fixwelle gegen den Code geprueft (nicht gegen CHANGELOG)

`git diff fb5d7bd^..fb5d7bd` gelesen, jeder Fix am deklarierten Ort:

| Befund | erwarteter Ort | Befund im Diff |
|---|---|---|
| R29-06 | `lsp/heuristics.py::_ast_fallback_definition` + `tools/search_extractor.py::_code_search_directory` | `root = Path(file_path).parent`; `walk_files(max_files=3000, max_depth=12, time_budget_s=5)`, Antwort traegt `scan_budget`/`scan_truncated`/`scan_hint` |
| R29-01 | `tools/test_coverage.py` | `symbol`-Parameter, `locate_symbol`, Schema `required: [path]` |
| R29-02 | `tools/git.py::code_git_log_symbol_tool`, `tools/timeline.py` | beide `is_dir()`-Guards mit klarer Meldung |
| R29-03 | `lsp/heuristics.py::_read_file_safe` | `error`-Schluessel neben `warning` |
| R29-04 | `tools/complexity.py` | `is_dir() and not directory` → Hinweis auf `directory=true` |
| R29-05 | `lsp/tools_handler.py::code_rename_tool` | Meldung nennt Workspace-Kontext + `op=refactor` |

Alle sechs Fixes sitzen an der deklarierten Stelle. Offene Punkte aus R29: **keine**
(Report-Abschnitt „Naechster Schritt" ist vollstaendig abgearbeitet).

## Fruehere Hunt-Sessions

`bughunt(op=history)` nennt fuenf Sessions; die zwei formal noch offenen
(`900903f3-0c5` 21 Findings, `bc45ec23-a2b` 5 Findings, beide 2026-12-03) haben
**keine** Findings im Status `open` — Chronik ist leer, keine Altlast.

## Messachsen dieser Runde (bewusst neu)

Bisherige Runden deckten: Deklarationsluecken je Sprache (R26), kind-map/depth (R27),
Status-Vertrag/Markup (R28), Schema-Vertragsprobe aller (Op,Feld)-Paare (R29).

Neu in R30:

1. **Semantik-Wahrheit** — nicht „akzeptiert die Op das Feld", sondern „ist die Antwort
   inhaltlich richtig". Ground-Truth-Fixture (py + go + ts) mit bekannten Aufrufern,
   Referenzen, Vererbung und Komplexitaetswerten; jede Lese-Op gegen die Wahrheit.
   Ein `status: ok` mit falscher Kantenliste ist P1, nicht P3.
2. **Staleness** — `code_meta op=index` / LSP-Cache: Datei aendern, Op erneut; liefert
   sie das alte Ergebnis mit `status: ok`?
3. **R29-Regression** — gezielt die neuen Guards (`walk_files`-Budget, `is_dir`,
   `_read_file_safe`) auf Grenzfaelle: Symlink-Schleife, 0 Dateien, Budget exakt
   erreicht, `remaining<=0`-Abbruch (setzt `scan_truncated` dann nicht).

## OFFEN (Auftrag der Runde)

- [ ] Baseline-Suite Dev-venv (TMPDIR=/dev/shm, `env -u PYTHONPATH`)
- [ ] Screening 70 Ops (`scripts/debug_all_ops.py --mode both`)
- [ ] Ground-Truth-Probe
- [ ] Staleness-Probe
- [ ] Triage + Report

## Harness-Regeln (aus `references/proben-harness.md`)

- Proben im Frischprozess (`env -u PYTHONPATH PYTHONPATH=~/.hermes/plugins`), nie im
  Gateway — sonst misst man gecachte Module.
- Datenwurzel pinnen (`HERMES_HOME=$(mktemp -d)`), erste Ausgabezeile = aufgeloeste Wurzel.
- Jede Probe mit Positiv- und Gegenfall; leerer Lauf = Harness verdaechtig.
- Reverts/Vakuum nur in `git worktree`-Kopie, nie im Arbeitsbaum.
