# Adoption-Nachmessung 2026-12-29 — m5 (Wiedervorlage, gezaehlt 2026-12-31)

Datenstand: 2026-12-31 10:52 CET. Live: code_intel 0.6.175; Experiment 0.6.162
(deployt 2026-12-22 20:05 CET, eager code_lsp) laeuft seit 9 Tagen.
Fenster: 7 d (14.821 Tool-Calls), 30 d (102.761).
Quelle: `python3 ~/.hermes/scripts/code_intel_adoption.py --last 7 --json` (+ `--last 30`),
Subagenten-Quote aus `~/.hermes/state.db` (sessions.source='subagent', 7 d).

## 1. Entscheid eager code_lsp (Regel: references/eager-experiment-2026-12.md)

Regel: KEEP wenn code_lsp >= 70 Calls / 7 d ODER code_near_share_pct >= 10 %.
REVERT wenn code_lsp <= 45 UND code_near_share_pct < 8 %.

Gemessen 7 d: code_lsp 18 Calls (Baseline 35) -> unter der KEEP-Schwelle;
code_near_share_pct 21,6 % (Baseline 9,3 %) -> deutlich ueber 10 %.

**Entscheid: KEEP** (zweites Kriterium erfuellt; REVERT-Bedingung nicht erfuellt, da
code_near_share_pct nicht < 8 %). code_lsp selbst bleibt schwach genutzt
(diagnostics 7, document_symbols 3, references 3, 5 help/batch); die Gesamt-Konversion
(code_nahe Calls -> code_intel) hat sich mit dem Experiment mehr als verdoppelt.

## 2. Kennzahlen (Vormessung 2026-12-23 in Klammern)

| Kennzahl | 30 d | 7 d |
|---|---|---|
| code_*-Calls | 3.693 | 1.093 (7 d vorher 642) |
| Anteil an allen Tool-Calls | 3,59 % | 7,37 % (2,85 %) |
| code_near_share_pct (Ziel 25 %) | 11,9 % | 21,6 % (9,3 %) |
| source_grep_share_pct (Ziel 15 %) | 18,8 % | 21,1 % (24,9 %) |
| Patch-Sessions ohne code_* | 40,0 % | 18,0 % (6/33; 48 %) |
| guard_blocks (absolut) | 2.341 | 238 |
| guard_blocks / Tag | 78 | 34 (83,7) |
| guard_served | 572 | 491 in 83 Sessions (overview 401, search 90) |

7 d by_tool: code_search 935, code_edit 67, code_review 30, code_lsp 18, code_graph 17,
code_git 14, code_meta 12. 43 valide Op-Paare im Fenster, 12 mit >=5 Calls;
Op-Fehlversuche 0,6 % (7 Calls, ueberwiegend help/batch).
30 d by_tool: code_search 3.262, code_lsp 130, code_edit 118, code_graph 73, code_review 44,
code_meta 38, code_git 27.

## 3. Subagenten-Quote

7 d: 69 Subagenten-Sessions, 57 (83 %) mit mindestens einem code_*-Call
(Vormessung 2026-12-23: 28/88 = 32 %); nur 11 Sessions mit >=3 Source-Reads und 0 code_*-Calls.
Die Quote ist stark arbeitsmix-abhaengig (Bughunt-/Plugin-Sessions in diesem Fenster);
der Trend deckt sich aber mit der gesunkenen Patch-ohne-code_*-Quote.

## 4. Guard

- 7 d: 238 Blocks = 34/Tag, gegen 83,7/Tag am 23.12.; Ziel aus der Voranalyse war
  <= 10,6/Tag -> weiter ueber Ziel, aber klar ruecklaeufig.
- guard_served 7 d: 491 (overview 401, search 90) in 83 Sessions; 30 d: 572 (search 132,
  overview 440) in 108 Sessions.
- terminal-grep 7 d: 1.064 von 4.040 terminal-Calls (26,3 %), davon Source-Code 292
  (source_grep_share_pct 21,1 %, Ziel < 15 %).

## 5. Restbefunde / offen

- source_grep_share_pct 21,1 % (Ziel < 15 %) und guard_blocks 34/Tag (Ziel <= 10,6/Tag)
  weiter offen -> Kandidat fuer einen Nachfolge-Plan (Guard/Source-grep).
- code_lsp-Nutzung trotz eager low (18 Calls/7 d); kein REVERT, aber kein Wachstumstreiber.
- Index: 17 Projekte, 2.350 Knoten (graph_cache), db_errors 0.

## 6. Umsetzung

Plan `codeintel-nutzung-2026-12-23`: m5 (dieser Messpunkt, KEEP entschieden);
m6 Release 0.6.163 bereits erledigt. Plan damit abschliessbar.
