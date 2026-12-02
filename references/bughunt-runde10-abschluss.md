# Bughunt Runde 10 — Abschluss

Stand: 2026-12-02, code_intel 0.6.63

## Zahlen

| Kennzahl | Wert |
|---|---|
| Rohbefunde | 44 (Track A 12, B 13, C 9, D 10) |
| nach Dedupe | 39 (5 P1, 16 P2, 18 P3) |
| in der Session erfasst | 22 (5 P1, 17 P2) — **alle gefixt** |
| P3 nachgezogen | 15 von 18 |
| neue Regressionstests | 75 |
| Suite | 3983 → **4068 passed**, 41 skipped, **0 xfailed** |
| Schema-Budget | 4.899 / 4.900 Tokens (eager, 7 Tools) |
| Coverage | 91 % |

## Wellen und Commits

| Welle | Version | Commit | Inhalt |
|---|---|---|---|
| 1 | 0.6.60 | `ff5ee81` | R10-1/2/3/4/5 — Kodierung, BOM, Größe, `ignored_fields`, `max_results` |
| 2 | 0.6.61 | `3c70687` | R10-6 … R10-22 — Ehrlichkeit, stille No-Ops, wirkungslose Felder |
| 3 | 0.6.62 | `29810ef` | R10-10/14/17/18 — `depth`, `op=batch`, letzte Leerzeile, Grep-Guard |
| P3 | 0.6.63 | `705ec98` | 15 P3 — Schema/Handler, Schreiben, Envelopes, LSP-Journal, Test-Hygiene |

Doku-Nachträge: `94462da`, `165edd8`, `b77b833` (Roadmap/Abschluss), README-Testzahl
self-healing über `pytest --collect-only`.

## Offen (bewusst)

- **B10** — `_ENUM_CONFLICT_FIELDS` ist handgepflegt. Der einzige reale Konflikt
  (`direction`) steht drin und ist getestet; der nächste käme still falsch an.
  Automatische Erkennung beim Merge wäre der Fix, kostet aber einen Umbau von
  `_param_meta` und Schema-Budget.
- **C7** — `rename`/`call_hierarchy`/`diagram_symbol` verlangen `line`, obwohl
  `symbol` eindeutig ist. Korrekt wäre `line` optional plus Kandidatenliste bei
  Mehrdeutigkeit; das ändert drei Op-Verträge und braucht eigene Tests.
- **D9** — Pattern-Scan über `tests/`: kein Plugin-Code. Der Aufruf entscheidet
  (`bughunt op=scan path=<src>` statt `path=.`); als Prozessregel im Skill
  festgehalten.

## Was die Runde über das Plugin gesagt hat

Drei der fünf P1 waren Regressionen des Runde-9-Fixcodes. Das Muster wiederholte
sich in Welle 2: neun bestehende Tests hielten alte Verträge fest (Default
`**/*.ts`, `caps.max_items=1`, `status: ok` bei gekürzter Antwort, 4-Tuple bei
`_collect_function_definitions`). Wer ein Feld ändert, muss die Tests suchen, die
das alte Verhalten zusichern — `pytest` findet sie erst hinterher.

In der P3-Runde zeigte sich dasselbe auf Testebene: vier `xfail`-Tests prüften
Fehlerpfade, die es nie gab, und ein Concurrency-Test konnte nicht rot werden,
weil Exceptions aus Threads nur im stderr landeten. Beide waren formal grün und
inhaltlich leer.

Zwei Mechaniken haben sich bewährt und gehören in jede Welle:

1. **Frischprozess-Dispatch statt Gateway-Cache.** `build_catalog` +
   `build_tool_specs` im eigenen Prozess; der laufende Gateway hält alte
   Handler-Module im Cache und misst den Stand von gestern.
2. **Ein Regressionstest pro Befund, der ohne den Fix rot ist.** Bei R10-16
   (`max_items`) war der erste Test grün, weil er das falsche Feld prüfte.

## Session

`cfd7296e-913` — geschlossen am 2026-12-02 (22/22 P1/P2 gefixt).
