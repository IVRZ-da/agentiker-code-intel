# Bughunt Runde 43 — Audit der R42-Fixwellen (Stand 0.6.114)

Repo: /home/jo/dev/plugins/code_intel · Dev == Live (byte-identisch, nur `.github`, `tests`,
`.deploy.json` unterscheiden sich) · 0.6.114 · Worktree sauber.
Runde: R43 · Datum 2026-12-10 · Methode: Baseline → Op-Screening → Query-Smoke →
Diff-first-Audit der R42-Wellen 1–5 → Probenachsen A/B/C (Subagenten) → Nachmessen im
Frischprozess. Bericht der Runde: `bughunt-runde43.md`.

## 1. Baseline (Wahrheit zuerst)

| Env | Interpreter | Ergebnis | Dauer |
|---|---|---|---|
| Werkstatt, Dev-venv | 3.13.5, tree_sitter + hypothesis | **4999 passed, 41 skipped, exit 0**, Coverage 91 % | 201 s |
| **Gate-Env** (facts.json `packages.venv.environment`) | 3.14.9, tree_sitter, **kein hypothesis** | **4989 passed, 41 skipped, exit 0** | 154 s |

Der Unterschied ist **kein** Versionsrauschen: `--collect-only` zählt 5040 Tests unter 3.13
und 5029 unter 3.14. Die 11 fehlenden liegen alle in `tests/test_property_based.py`
(Hypothesis). Sie werden im Gate nicht rot, nicht übersprungen — sie existieren nicht.
Damit prüft der Pre-Commit-Hook 11 Property-Tests nie.

## 2. Op-Screening (70 Ops, beide Modi, Timeout 180 s)

`scripts/debug_all_ops.py --mode both`: 65 ok, 4 `soft_error` aus der Probe selbst
(`format='text'` bei call_hierarchy, `direction='both'` bei dependency_graph) → LEGIT,
2 LSP-Methoden ohne Server-Support (`textDocument/implementation`,
`textDocument/linkedEditingRange` → JSON-RPC -32601) → LEGIT, Antwort ist ehrlich
beschriftet. Eine semantische Auffälligkeit: `replace_body` mit `dry_run` liefert
`would_write: null`, wenn die Datei > 4000 Zeichen hat (dokumentiertes Verhalten, P3).

Restfehler: `code_lsp(op=completion)` meldet an einer gültigen Codeposition
`status: error` / "No completions at position" (namespaces.py:179) — siehe R43-04.

## 3. Query-Smoke (9 Query-Texte)

5 kompilieren in keiner Grammatik, davon 4 in `tests/` (Fixture-Texte, dort nie
kompiliert) und 1 × `tools/export.py:340 param_pattern` (Regex, kein AST-Muster) → LEGIT.
`tools/symbols_extractor.py:39 query_text`: python- und TS-Knotentypen in einem Text
(`function_declaration` vs. `function_definition`) — bekannte R25-P3, wird nur debug-loggt.

## 4. Befunde aus dem Diff-Audit (eigene Messung, Frischprozess)

### R43-01 — batch-Envelope meldet `ok` trotz Fehler-Eintrag (P2)
`namespaces.py:758` und `:762` legen Fehler-Einträge als `{"index":…, "error":…}` **ohne**
`status` in `results` ab. Die Statusbildung `:839` filtert `if r.get("status")` und sieht
diese Einträge nicht:
```
code_search op=batch ops=[{"op":"batch"}]        -> status ok,  entry0: 'batch' cannot nest
code_search op=batch ops=[{"nix":1}]             -> status ok,  entry0: "each entry needs 'op'"
code_search op=batch ops=[overview(ok), batch]   -> status ok,  entry1: 'batch' cannot nest
```
R42-P2-04 („Totalausfall ist kein ok") ist damit nur für Sub-Ops mit eigenem Status
gefixt. Zusätzlich zählt die Warnung falsch: bei 2 Einträgen (1 ok + 1 Fehler-Eintrag)
steht `1 of 1 sub-ops`. Fix: den Fehler-Einträgen `status: "error"` mitgeben.

### R43-02 — Gate-Env ohne hypothesis: 11 Property-Tests laufen im Gate nie (P2)
Siehe §1. `tests/test_property_based.py:26` macht `pytest.importorskip("hypothesis")`;
in der Gate-Env fehlt das Paket, das Modul sammelt 0 Tests. Der Hook meldet „Release-Suite
gruen" mit 5029 statt 5040 Tests. Fix: `hypothesis` in `plugin.yaml:python_dependencies`
aufnehmen (Hermes installiert sie nie automatisch — Hook muss die Abhängigkeiten vor dem
Lauf prüfen) oder im Gate-Skript hart auf `collected >= N` prüfen.

### R43-03 — `cap_output` erzeugt Listenlabel `…{}` mit leeren Klammern (P3)
`_limits.py:141`: `lists.append((f"{path}{{}}", …))` — bei einer Daten-Map auf oberster
Ebene ist `path` leer, das Label wird `"{}"`. In der Antwort steht dann
`truncated.paths: ["findings", "grouped_by_file.CHANGELOG.md", …, "grouped_by_file{}"]`.
Gemessen an `code_search op=todo_finder`. Fix: leeres `path` → `"<root>"`.

### R43-04 — leeres LSP-Ergebnis wird als `status: error` gemeldet (P3)
`code_lsp op=completion` an einer Position ohne Identifier: `status: error`,
`"No completions at position"`. An echten Positionen liefert derselbe Op `ok` mit
`total`/`completions` (gemessen: `data.` → 45 Vorschläge, gekappt auf 20). Ein leeres
Ergebnis ohne Fehler sollte `ok` + `total: 0` sein, sonst liest ein Agent „Werkzeug
kaputt" statt „nichts zu vervollständigen". Der Deckel selbst ist ehrlich
(`total` 45 vs. 20 geliefert, kein `truncated`-Feld für die Liste — separater Punkt).

### R43-05 — Screenshot der R42-Offen-Liste (nur Kontext, keine Befunde)
Die Offen-Liste in `bughunt-runde42.md` nennt A6–A11/B4–B8/C8–C22 als „unangetastet",
obwohl Welle 5 genau diese abgearbeitet hat (CHANGELOG 0.6.114). Die Liste ist ein
Vorher-Stand; für R43 zählt der Code, nicht der Bericht.

## 5. WIDERLEGT (Verdacht aus dem Code, der sich beim Messen nicht hielt)

- `_literal_continuation_lines` gibt bei `IndentationError` ein leeres Set zurück —
  Verdacht: genau dann schiebt `_shift_body` Literalzeilen mit. Nachgemessen
  (Fixture `verify/lit/m_shift.py`, flacher Rumpf mit Doku-String): der Apply wird
  **abgelehnt** („result would not parse … Nothing was written"), Datei-SHA unverändert,
  `def n` erhalten. Der Fall scheitert laut, nicht still.
- `refactor_extractor._rewrite_placeholder_problem`: Verdacht, echte Regex-Rewrites mit
  `$`-Ankern würden geblockt. Offen bis Lane B (Form gemessen, nicht nur gelesen).
