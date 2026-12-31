# A/B Tool-Surface: Dispatcher eager vs. deferred Einzeltools (t4, 2026-12-31)

Messobjekt: Welche Tool-Flaeche fuer code_intel 0.6.176 kostet weniger Prompt
pro Turn, gibt dem Agenten sauberere Parameter und bleibt vollstaendig
erreichbar?

- **Arm A** = 8 Namespace-Dispatcher eager (`CODE_INTEL_NAMESPACES=1`):
  `code_search, code_lsp, code_graph, code_edit, code_review, code_git,
  code_meta, bughunt` mit `op`-Enum (78 sichtbare Ops).
- **Arm B** = Default: 79 Einzeltools im `tool_search`-Katalog, 4 eager
  (`code_search, code_symbols, code_overview, code_diagnostics`), 75 deferred
  (Hermes-Listing = `- name: <erster Satz <= 80 Zeichen>`).

Deterministisch, kein LLM; Token-Schaetzung `Zeichen / 4` (wie
`scripts/bench_code_intel.py`). Repro:

```
cd /home/jo/dev/plugins/code_intel
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/ab_tool_surface.py --dry-run --verbose
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/adoption_after_deferral.py
```

## Ergebnis (Version 0.6.176, 24 Fragen)

| Kennzahl                         | Arm A (8 Dispatcher) | Arm B (4 + 75 deferred) |
|----------------------------------|---------------------:|------------------------:|
| Tools im Prompt                  |                    8 |                      79 |
| davon eager / deferred          |                 8 / 0 |                    4 / 75 |
| Schema-Tokens eager              |                6.016 |                     790 |
| Listing-Tokens deferred          |                    0 |                   1.552 |
| **Prompt-Tokens pro Turn**       |            **6.016** |               **2.342** |
| Props je Frage (avg)             |                 18,2 |                     5,0 |
| irrelevante Props je Frage (avg) |                 15,5 |                     3,2 |
| Zuege je Frage (avg)             |                  1,0 |                     1,8 |
| erreichbare Fragen (24)          |                24/24 |                  24/24 |

Delta (A − B): **3.674 Tokens/Turn gespart**, **12,2 irrelevante Properties
weniger** pro Frage, **+0,83 Zuege** (20 von 24 Fragen brauchen den Deferral-
Weg `tool_search` -> `tool_call`; 4 landen auf einem Eager-Tool).

Schema-Definition: `sum(len(json.dumps(schema, sort_keys=True)))` der im Prompt
liegenden (eageren) Schemas; Listing = je deferred Tool `- name: short_desc`
(Hermes `_short_desc`: erster Satz, 80 Zeichen, Wortgrenze). t3 garantiert per
Test, dass kein Listing-Text gekuerzt wird (kein „…").

## 24-Fragen-Bench

Fragen decken alle 8 Gruppen und 24 verschiedene Ops ab; erwartetes Ziel ist
je Frage (Gruppe, op). Mapping Arm A = `group(op=..., args)`, Arm B =
`namespaces._op_tool_name(group, op)` (Einzeltool). Beide Arme erreichen
**24/24** (Arm B verdankt das den t3-Katalogtexten: 0 % DE / 77 % EN vorher,
100 % nachher). Beispiele (Props, Zuege):

| Frage | Arm A | Arm B |
|---|---|---|
| Welche Symbole definiert tools/impact.py? | code_search:symbols (22p, 1z) | code_symbols (6p, 1z eager) |
| Wo steckt die Hybridsuche? | code_search:find (22p, 1z) | code_find (6p, 2z) |
| Impact von code_find_tool? | code_graph:impact (19p, 1z) | code_impact (4p, 2z) |
| Sicherheitsluecken suchen | code_review:security_scan (19p, 1z) | code_security_scan (3p, 2z) |
| Autor dieser Zeile? | code_git:git_blame (8p, 1z) | code_git_blame (3p, 2z) |

Muster: Der Dispatcher zwingt den Agenten, im gemergten Gruppen-Schema die
Parameter **aller** Ops zu sehen (bis 22 Properties, davon 15+ irrelevant fuer
die Frage) — dieselbe Eigenschaft, die in frueheren Runden `ignored_fields`
und `unknown op`-Fehler erzeugt hat. Beim Einzeltool sind es 2–8 Properties.

## Adoptions-Baseline (vor Deploy)

`scripts/adoption_after_deferral.py`, Log `~/.hermes/logs/plugin-usage.jsonl`,
Stichtag 2026-12-31, Fenster vorher = 30 Tage:

| Kennzahl | vorher (30 d) |
|---|---:|
| code_intel-Aufrufe | 4.006 |
| Sessions | 376 |
| distinct Tools | 9 |
| Tools je Session (avg) | 1,31 |
| Deferred-Anteil % | 9,7 |
| Fehlerquote % | 7,4 |

Die Sessions laufen heute ueberwiegend ueber die 8 Dispatcher (9 distinct
Namen = 8 Dispatcher + `?`); die Tool-Breite von 1,31 Tools/Session zeigt, dass
das Potential fuer mehr Tool-Nutzung da ist. **Achtung:** Das Nachher-Fenster
ab 2026-12-31 ist noch vor dem Deploy — die dort sichtbaren 79 Aufrufe stammen
aus den Testsessions dieses Plans, sie sind kein Adoptionsmass. Die echte
Nachher-Messung macht t9 (14 Tage nach Deploy) mit demselben Script.

## Interpretation / Entscheidung

- Arm B ist die neue Default-Flaeche (t2): −3.674 Tokens pro Turn (≈ −61 %),
  −12,2 irrelevante Parameter pro Frage, 100 % Erreichbarkeit dank t3.
- Preis: +0,83 Zuege je Frage fuer die 75 deferred Tools (Listing + Bridge-
  Aufruf). Fuer die vier Arbeitstiere (Suche, Symbole, Uebersicht, Diagnostics)
  bleibt der Weg 1 Zug.
- Arm A bleibt als Opt-in (`CODE_INTEL_NAMESPACES=1` + Dispatcher-Budgets im
  Pre-Commit) erhalten — sinnvoll fuer gezielte Sessions, in denen ein Agent
  viele Ops einer Gruppe hintereinander faehrt.
- Offen fuer t5: Trigger-Hooks sollen die 2-Zug-Kosten senken (Auto-Diagnostics
  nach Edit, Pre-Commit-Hinweis, Workspace-Uebersicht beim Session-Start).
