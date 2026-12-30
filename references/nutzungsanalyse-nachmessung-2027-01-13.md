# Nachmessung code_intel P1/P2 — Stand 2026-12-30 (Fenster 14d)

Messung: `code_intel_adoption.py --last 14 --json` am 2026-12-30 18:53 (Window 14d,
generated_at 2026-12-30T18:53:40). **Achtung:** Deploy 0.6.171 erfolgte erst am Ende des
Fensters (Commit `53e901e`, plugin-deploy 18:53); das Fenster enthaelt ueberwiegend
Plan-/Entwicklungsarbeit (Self-Referenz) und noch keinen belastbaren Post-Deploy-Zeitraum.

| Kennzahl (14d) | Wert | 30d-Basis / Ziel |
|---|---|---|
| Tools total | 37.061 | — |
| `code_*`-Calls | 1.641 = 4,4 % | 3.289 = 3,3 % |
| code-nahe Quote | 13,9 % (11.820 code-nahe von Source-Tools) | 11 % / Ziel 25 % |
| self-referential | 1.621 von 1.641 code_calls (98,8 %; 173 Sessions Plugin-Repo) | 78 % |
| Guard-Blocks | 889 | 2.255 (30d) |
| guard_served | 515 (search 115, overview 400; 90 Sessions) | grep 4,5 %, Shell-Read 10,5 %, Bezeichner 89,5 % |
| `ops_invalid` | 10 (0,6 %): code_search:- 3, code_search:references 2, code_review:advanced 2, code_graph:advanced 2, code_meta:advanced 1 | 33 (1,0 %) |
| `guard_blocks` code_intel | 889 | — |
| Terminal calls | 10.223; grep 2.284; source_grep 550 | — |

## Bewertung

- Die 14d-Zahlen sind ein **Vor-Deploy-Basisfenster** (viele Tests/Plan-Calls im Plugin-Repo):
  self_referential 98,8 % verzerrt die Alltagsquote. Kein Wirksamkeitsnachweis fuer P1/P2.
- Messbar nach Deploy (ab 2027-01-13, 14d-Fenster): code-nahe Quote (Ziel 25 %), guard_served
  je Blockart, FP-Quote (Terminal 422/1.658), Blocktextlaenge (Ø 1.870 -> <=900), symbols/
  overview partial (284/582), ops_invalid (Umleitung statt Fehler; advanced/Mehrbesitzer),
  Nudge-Fehltreffer, Query-Fehler mit `query_error` statt nacktem "Invalid tree-sitter query".

## Offene Restpunkte

1. Gateway-Neustart durch Johannes von aussen noetig, damit der laufende Prozess die
   0.6.171-Module/Hooks/Schemata laedt (Live-Dateien sind 0.6.171; Prozessstand vor Deploy).
2. Echte Post-Deploy-Messung am 2027-01-13 (14d), Vergleich gegen diese 14d-/30d-Basis.
3. Beobachtung: `ops_invalid` enthaelt noch `code_review:advanced`/`code_graph:advanced`-Faelle
   (kein Cross-Group-Ziel, advanced ohne subop) — ggf. eigene Defaults/Hinweise pruefen.
4. `code_meta:advanced`-Fall analog; `code_search:-` faellt seit 0.6.171 auf Default `search`
   zurueck (Erfolg statt Fehler) — nach Neustart nachmessen.

Verdict: offen — P1/P2-Wirkung im 14d-Fenster vor Deploy nicht abschliessend bewertbar
(Deploy erst 2026-12-30); keine belastbare ja/nein-Aussage moeglich, Wiedervorlage 2027-01-13
mit echtem Post-Deploy-Fenster und Verdict.
