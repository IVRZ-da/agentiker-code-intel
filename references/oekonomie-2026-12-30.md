# Plugin-Oekonomie code_intel — Analyse und Massnahmen (2026-12-30)

Bezug: Plan `codeintel-oekonomie-2026-12-30`; Auftrag Johannes (30.12.): Recherche zur
Hermes-Plugin-Oekonomie, Analyse code_intel, Welle A + B1 + C1 umsetzen, Eager bleibt alle 8.

## 1. Rahmen (Recherche)
- Hermes-Doku "Tool Search": 30 Tools ≈ 15.200 Tok vs 168 Tools ≈ 61.195 Tok (6 % von 1M);
  Deferral ersetzt MCP/Plugin-Tools durch 3 Bridge-Tools.
- Anthropic "Advanced tool use" (24.11.2025): Tool-Definitionen + Ergebnisse koennen
  50.000+ Tokens vor der ersten Anfrage verbrauchen; "Code execution with MCP" bis -98,7 %.
- Katalog (hermes-agent plugin-catalog, Stand 29.12.2026): 1.575 Eintraege (1.538 community,
  21 official, 11 verified); Kategorien tools 721, desktop 278, models 115, memory 99;
  Trust: human-merged PR, exakter SHA-Pin, Security-Scan.
  ACHTUNG: Der lokale hermes-agent-Checkout ist 15.030 Commits hinter origin/main; im
  echten Katalog stehen agentiker-code-intel (PR #157345 MERGED, gepinnt 0.6.37) und
  agentiker-scout (PR #157391 MERGED). Der Katalog-Pin von code_intel war also veraltet
  (0.6.37, 7 Tools, keine Middleware) — kein Neuzugang, sondern Re-Pin (PR #179793).
- Gemessen 30.12.: 7 d 6.140 API-Calls, 32,8 M Input-Tok + 1,145 Mrd cache_read
  (≈191,8k Tok Kontext/Call; Tool-Flaeche ist ~10 % davon, code_intel ~2,4 %).

## 2. Massnahmen (Welle A + B1 + C1)
| ID | Massnahme | Ergebnis |
|---|---|---|
| A1 | Adoption-Report: ops_distinct nur valide Ops; help/batch/Fehlversuche getrennt; index aus echtem Store (16 DBs / 2.301 Knoten, Statusdatei nur Abgleich mit WARNUNG) | 54 valide Op-Paare, 20 mit >=5 Calls, invalid 1,1 %; Index 16/2.301 statt 14/1.614 |
| A2 | 106 tmp*.db + Alt-DB ~/.hermes/code_graph/code_intel.db entfernt; kein aktiver Erzeuger im Repo | 2,5 MB Muell weg |
| A3 | Unsupported-language-Dead-end: op=search auf Textdateien/endungslose Skripte -> Textsuche (mode text-search) statt Fehler; Meldung dreizweigig (Textdatei / Shebang / Supported-Liste) | 9 von 23 Fehlern der letzten 7 d betroffen |
| A4 | Plugin-Sektion: bei allen 8 eager kurze Zuordnung, keine "Ops je Dispatcher"-Zeile (op-Enum steht im Schema) | 3.475 -> 1.687 Zeichen (-447 Tok/Turn) |
| B1 | Kosten-Ledger je Op (calls, ok/error/partial, chars, Tok/Erfolg) im Adoption-Report | search 474 Tok/Erfolg (76,5 % ok); symbols 2158 (36,7 %); overview 3350 (38,2 %) |
| C1 | Katalogfaehigkeit: validate, public repo, Katalog-YAML | siehe t7 |
Eager bleibt alle 8 (Beschluss 29.12., bestaetigt 30.12.).

## 3. L5 — Prompt-Widerspruch (7 eager / 11-Ops-Enum) geklaert
Befund 30.12. 10:00 CET:
- `hermes-gateway` ActiveEnterTimestamp = 2026-12-30 09:51:39 CET -> nach Release-Commit
  dd2d27f (01:32) -> 0.6.168 ist LIVE (Neustart heute).
- Der zuletzt gespeicherte Tool-Prompt (system_prompts rowid 686, 77.678 Zeichen) zeigt
  8 Dispatcher direkt (7 code_* + bughunt = 0.6.168-Marke) aber ein 11-Ops-Enum fuer
  code_search (0.6.167-Schema). Dieser Mix passt zu keiner Version sauber und sein Hash
  (118dff...) ist keiner Session zugeordnet: er ist ein Vor-Neustart-/Nebenartefakt.
- Die aktuelle Session (Hash 092ab..., rowid 685, 41.490 Zeichen Text-Prompt, 2 Sessions
  09:53) zeigt: alle 8 Dispatcher direkt, Plugin-Sektion 3.475 Zeichen (alte Fassung —
  A4 ist erst nach Deploy aktiv).
- Folge fuer die 06.01.-Messung: Baseline frisch ziehen mit
  `~/.hermes/skills/software-development/plugin-tool-surface-economics/scripts/prompt_surface.py`
  nach Deploy 0.6.169; erwartet: code_intel 8 Tools 26.817 Zeichen ~6.704 Tok
  (assert_audit), Sektion 1.687 Zeichen (~421 Tok) statt 3.475.
- Empirische Konsequenz: das 81-Ops-Enum (6.704 Tok) ist live, aber im state.db-JSON erst
  nach dem naechsten Tool-Prompt sichtbar zu messen.

## 4. Offen (Welle B2)
- Output-Oekonomie: symbols (36,7 % ok, Median 3.872 Zeichen) und overview
  (38,2 %, Median 7.007 Zeichen) sind die groessten Ergebnis-Token-Fresser; partial-Anteil
  hoch. Kandidat fuer eigene Welle mit Qualitaetsmessung vor Kappung.

## 5. Release, Deploy, Katalog (Stand 2026-12-30 10:15 CET)
- Release 0.6.169: Commit 09be8c7, Tag v0.6.169, GitHub-Release
  https://github.com/IVRZ-da/agentiker-code-intel/releases/tag/v0.6.169
- plugin-deploy: live 0.6.169 (dirty wegen fremdem WIP adoption-auto-begleiter Doc).
  Gateway-Neustart ausstehend (Prozess 09:51:39 < Commit) -> A3-Textsuche und
  A4-Sektionskuerzung erst nach `hermes gateway restart` aktiv; Smoke: prompt_surface.py
  erwartet Sektion 1.687 Zeichen.
- Katalog: Re-Pin PR https://github.com/NousResearch/hermes-agent/pull/179793
  (sha 09be8c7, 8 Tools, 7 Hooks, middleware tool_execution).
- Katalogeintrag war auf 0.6.37 gepinnt (7 Tools, keine Middleware) — PR #157345 war
  gemerged, der lokale Checkout nur stale.
