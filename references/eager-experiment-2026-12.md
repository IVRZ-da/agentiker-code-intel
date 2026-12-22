# Eager-Experiment 0.6.162 — code_lsp zusaetzlich eager (Task t3)

Datum: 2026-12-22. Bezug: references/adoption-nachmessung-2026-12-22.md (t0, Baseline).

## Aenderung
EAGER_TOOLS von ("code_search",) auf ("code_search", "code_lsp").
- Kosten: code_lsp-Schema 482 Tok/Turn (nach t2-Ops-Diaet; vorher 589) zusaetzlich
  zu code_search 786 — eager gesamt 786 -> 1.268 Tok/Turn (+482).
- Verdrahtung: __init__._mark_tools_eager traegt beide in toolsets._HERMES_CORE_TOOLS
  ein; __init__ Steering-Sektion und hooks.py _build_intent_hint sind dynamisch
  (nennen genau die eager Dispatcher; Bridge-Beispiel waehlt einen deferred Op,
  wenn code_lsp eager ist -> code_graph).

## Hypothese
Der zweithaeufigste Dispatcher (code_lsp: 30 d 112 Calls / 7 d 35; diagnostics 49/16,
references 38/3) scheitert am Bridge-Umweg (tool_search -> tool_describe -> tool_call).
Direkt sichtbar sollte die Nutzung steigen.

## Baseline (t0, Fenster bis 2026-12-22 13:40, 7 d)
- code_* Calls 583; code_lsp 35 (6,0 %), davon diagnostics 16, references 3, definition 2.
- Bridge-Quote 41,6 % (code_*-Calls ueber tool_call-Wrapper).
- code_near_share_pct 7,7 %.

## Messung und Entscheidung (Wiedervorlage 7 Tage nach Deploy 0.6.162, Task t12)
Kommando: python3 ~/.hermes/scripts/code_intel_adoption.py --last 7
plus by_tool-BY_TOOL:
- KEEP, wenn code_lsp-Calls >= 70 in 7 d (2x Baseline 35) ODER code_near_share_pct >= 10 %.
- REVERT auf ("code_search",) und __init__/Steering-Text zurueck, wenn code_lsp <= 45
  (<= 1,3x) UND code_near_share_pct < 8 % nach 7 Tagen.
- Zwischenwert: 7 d weiterlaufen, zweite Messung.

Hinweis: Das Experiment startet erst mit dem Deploy von 0.6.162 (Task t12); bis dahin
laeuft live 0.6.161 (nur code_search eager).
