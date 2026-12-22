# Adoption-Nachmessung nach 0.6.157 — Guard-Einschraenkung, origin=guard, Bridge

Datum: 2026-12-22, Datenstand 13:40 CET (Task t0 aus Plan codeintel-verbesserung-2026-12-22)
0.6.157 deployt: 2026-12-22 08:59:26 CET (Commit 4187a34, Docs c63755c); Live-Stand bei Messung 0.6.161.
Fenster: 30 d (13:15), 7 d rollierend (13:40), seit Deploy (4,67 h — kleines n, nur Kurzfenster).
Quellen: ~/.hermes/state.db (messages), ~/.hermes/logs/plugin-usage.jsonl,
~/.hermes/scripts/code_intel_adoption.py (collect(7/30/0.196), usage_guard_served), CHANGELOG/Git.

Hinweis: 0.6.157 wurde am Messmorgen ausgeliefert; eine echte 7-Tage-Nachmessung ist erst am
2026-12-29 moeglich (siehe Abschnitt 3). Die Werte „seit Deploy“ sind eine Stichprobe.

## 1. Kennzahlen

| Kennzahl | 30 d | 7 d | seit Deploy (4,67 h) |
|---|---|---|---|
| code_*-Calls | 2.475 | 583 | 90 |
| Anteil an allen Tool-Calls | 2,65 % | 2,50 % | 3,04 % |
| code_near_share_pct (Skill-Ziel >= 25 %) | 9,0 % | 7,7 % | 10,9 % |
| Patch-Sessions ohne code_* | 48 % | 55 % (36/66) | 22 % (2/9) |
| guard_blocks (roh, GUARD_MARK) | 2.013 | 688 | 71 (69 echte + 2 execute_code-Fehlzaehler) |
| guard_served (origin=guard) | 37 | 38 | 38 (search 26, overview 12, 10 Sessions) |

code_near_share_pct = code_*-Calls / (code_*-Calls + grep_source + cat_sed_source +
read_full_source + read_partial_source + search_files) aus collect().

Bridge-Quote (Definition: Anteil der code_*-Calls, die ueber den deferred-Weg
tool_call({"calls":[{"name":"code_*"}]}) kommen, statt direkt aufgerufen zu werden):

| Kennzahl | 30 d | 7 d | seit Deploy |
|---|---|---|---|
| code_* direkt | 871 | 343 | 92 |
| code_* ueber tool_call-Wrapper | 1.609 | 244 | 2 |
| Bridge-Anteil | 64,9 % | 41,6 % | 2,1 % |
| tool_search Calls (mit code-Bezug) | 37 (12) | 15 (7) | 1 (1) |
| tool_describe Calls (mit code_*) | 172 (84) | 57 (14) | 14 (2) |

Der Einbruch des Bridge-Anteils seit Deploy kommt daher, dass fast nur noch code_search
(eager) gerufen wurde: by_tool seit Deploy = code_search 88, code_graph 2, sonst 0.

## 2. Guard-Blocks nach Typ (GUARD_MARK in content[:200])

30 d (Quelle references/adoption-guard-aliases-2026-12-21.md): terminal 1.411
(grep 775, read 586, sonstige 50); guard_blocks gesamt 2.013 -> search_files + read_file ~ 602.

7 d (688): terminal_grep 249, terminal_read 182, search_files 139, read_file 117 (Summe 687 + 1).

seit Deploy (4,67 h): 69 echte Blocks:
- terminal_grep 27
- terminal_read 4
- search_files 26
- read_file 12

Terminal-Blocks (grep + read):
- 30 d: 1.411 -> 47,0/Tag (30 d-Schnitt).
- 7 d: 431 -> 61,6/Tag.
- seit Deploy: 31 in 4,67 h = 6,6/h. Normiert auf Terminal-Calls: 7 d 431/6.458 = 6,7 %;
  seit Deploy 31/818 = 3,8 % (30 d: 4,9 %, 1.411/28.674). Heute ist die Terminal-Aktivitaet
  stark erhoeht (818 Terminal-Calls in 4,67 h vs. ~956/Tag im 30-d-Schnitt).
- Ziel aus der 0.6.157-Analyse: <= 318 Terminal-Blocks/30 d (~10,6/Tag, -77 %).
  Das Kurzfenster bestaetigt das nicht (6,6/h hochgerechnet ~159/Tag), aber die
  Zusammensetzung passt zur Regel: 26 von 27 grep-Blocks sind plain-Bezeichner (weiterhin
  absichtlich blockiert, u. a. -rn), 1 Ausreisser: `grep -rn "sys.modules"` (Regex-Kandidat,
  pruefen ob _PLAIN_IDENT Punkt akzeptiert — ggf. Fix in t9). Read-Blocks: 4 (cat/full-read).
- Ersatz-Payloads: guard_served 38 = 100 % der search_files+read_file-Guard-Blocks im Fenster
  (26+12). Der terminal-Guard liefert keine Payload (nur Text) — er ist damit weiter Block,
  der terminal-Guard ist der einzige Kanal, der Reibung ohne Konversion erzeugt.

## 3. Entscheidungsregel Guard (festgeschrieben)

Messpunkt: 2026-12-29 (7 Tage nach Deploy), Kommando:
  python3 ~/.hermes/scripts/code_intel_adoption.py --last 7
sowie dieselbe Typzaehlung (GUARD_MARK -> terminal_grep/terminal_read/search_files/read_file).

Schwellen:
A) Terminal-Blocks/Tag: Ziel <= 10,6/Tag (318/30 d). Alarm, wenn > 23/Tag (halber
   30-d-Schnitt 47/Tag) oder wenn nach 7 Tagen keine Richtung (< 25/Tag) erkennbar.
B) code_near_share_pct >= 10 % (7 d). Heute 7,7 % (7 d) / 10,9 % (seit Deploy, n=90).
C) Ersatzquote = guard_served / (search_files + read_file Blocks) >= 30 %
   (heute 100 %, n=38).
D) Einzel-Ausreisser `sys.modules`-Block pruefen (Regex-Grep soll frei sein).

Konsequenz:
- A verletzt UND C < 30 % -> terminal-Guard auf advisory umstellen (nur Hinweis, kein Block)
  oder abschalten; read_file-/search_files-Guard bleiben (Payload-Quote 100 %).
- A verletzt, C ok -> Ursachen pruefen (plain-grep-Anteil), kein Rueckbau.
- A ok -> Guard behalten; B/C weiter beobachten.
- read_file-/search_files-Guard werden in keinem Fall abgeschaltet (liefern Payload).

## 4. Offene Punkte aus dieser Messung

- 7-Tage-Nachmessung am 2026-12-29 (Wiedervorlage; Task-Notiz an t0).
- Bridge-Quote 7 d 41,6 % vs. seit Deploy 2,1 %: nach einer Woche erneut messen, ob der
  Eager-Anteil haelt oder nur ein Tageseffekt ist.
- `sys.modules`-Block (Regex-Grep) als Einzelfall in t9 mitpruefen.
