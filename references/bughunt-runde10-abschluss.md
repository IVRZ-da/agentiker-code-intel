# Bughunt Runde 10 — Abschluss

Stand: 2026-12-02, code_intel 0.6.62

## Zahlen

| Kennzahl | Wert |
|---|---|
| Rohbefunde | 44 (Track A 12, B 13, C 9, D 10) |
| nach Dedupe | 39 (5 P1, 16 P2, 18 P3) |
| in der Session erfasst | 22 (5 P1, 17 P2) |
| gefixt | **22 / 22** |
| neue Regressionstests | 50 |
| Suite | 3983 → **4043 passed**, 41 skipped, 4 xfailed |
| Schema-Budget | 4.890 / 4.900 Tokens (eager, 7 Tools) |
| Coverage | 91 % |

## Wellen und Commits

| Welle | Version | Commit | Inhalt |
|---|---|---|---|
| 1 | 0.6.60 | `ff5ee81` | R10-1/2/3/4/5 — Kodierung, BOM, Größe, `ignored_fields`, `max_results` |
| 2 | 0.6.61 | `3c70687` | R10-6…R10-22 (13 P2) — Ehrlichkeit, stille No-Ops, wirkungslose Felder |
| 3 | 0.6.62 | `29810ef` | R10-10/14/17/18 — `depth`, `op=batch`, letzte Leerzeile, Grep-Guard |

Doku-Nachträge: `94462da`, `165edd8` (Roadmap), `29810ef` (README-Testzahl).

## Was die Runde über das Plugin gesagt hat

Drei der fünf P1 waren Regressionen des Runde-9-Fixcodes. Das Muster wiederholte
sich in Welle 2: neun bestehende Tests hielten alte Verträge fest (Default
`**/*.ts`, `caps.max_items=1`, `status: ok` bei gekürzter Antwort, 4-Tuple bei
`_collect_function_definitions`). Wer ein Feld ändert, muss die Tests suchen, die
das alte Verhalten zusichern — `pytest` findet sie erst hinterher.

Zwei Mechaniken haben sich in dieser Runde bewährt und gehören in jede Welle:

1. **Frischprozess-Dispatch statt Gateway-Cache.** `build_catalog` +
   `build_tool_specs` im eigenen Prozess; der laufende Gateway hält alte
   Handler-Module im Cache und misst den Stand von gestern.
2. **Ein Regressionstest pro Befund, der ohne den Fix rot ist.** Bei R10-16
   (max_items) war der erste Test grün, weil er das falsche Feld prüfte — erst
   `caps_for("capsule")["max_items"] is None` traf den Kern.

## Offen

18 P3 aus dem Sammelreport (`bughunt-runde10.md`) — keine davon blockiert eine
Zusage des Tools. Sie stehen für eine eigene Runde oder als Beifang.

Bewusst nicht gefixt: `max_items` kürzt weiterhin jede Liste, wo es gesetzt ist
(`symbols` 200, `search` 50) — das ist gewollt, nur für `capsule`/`explain`/
`workspace_summary` war es falsch.

## Session

`cfd7296e-913` — geschlossen am 2026-12-02.
