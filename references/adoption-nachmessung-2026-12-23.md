# Adoption-Nachmessung 2026-12-23 — Nutzung code_intel (Welle A Planung)

Datenstand: 2026-12-23 16:30 CET. Live: 0.6.162 (deployt 2026-12-22T20:05:06+0100, 20,4 h).
Fenster: 30 d (89.359 Tool-Calls), 7 d (22.532), seit 0.6.162 (20,4 h, 515).
Quellen: `~/.hermes/scripts/code_intel_adoption.py` (collect 30/7/0.851), `~/.hermes/state.db`,
`~/.hermes/plugin-data/agentiker-code-intel/{code_graph,callgraph,search}`, 
`~/.hermes/scripts/code_intel_index_status.json` (Stand 15:48), `~/.hermes/logs/plugin-usage.jsonl`.

## 1. Kennzahlen

| Kennzahl | 30 d | 7 d | seit 0.6.162 |
|---|---|---|---|
| code_*-Calls | 2.520 | 642 | 15 |
| Anteil an allen Tool-Calls | 2,82 % | 2,85 % | 2,91 % |
| code_near_share_pct (Ziel 25 %) | 9,6 % | 9,3 % | 10,1 % |
| Patch-Sessions ohne code_* | 44 % (154/351) | 48 % (26/54) | 0/1 |
| source_grep_share_pct (Ziel 15 %) | 23,4 % | 24,9 % | 40,0 % |

Das Plugin ist faktisch ein Tool: 30 d code_search 2.248 (89,2 %), code_lsp 112 (4,4 %),
code_graph 54 (2,1 %), code_edit 51 (2,0 %), code_meta 27, code_review 14, code_git 13;
7 d: code_search 570 (88,8 %), code_lsp 35, code_edit 14, code_review 8, code_graph 6,
code_meta 6, code_git 3. Seit 0.6.162 nur code_search (search 11, overview 3, symbols 1),
kein code_lsp, kein advanced, kein find (n klein, ruhiger Tag).

## 2. Subagenten

- 7 d: 88 Subagenten-Sessions; 28 (32 %) mit code_*-Calls; 57 Sessions mit >=3 Source-Reads
  und 0 code_*-Calls.
- 2 d: 21/33 (64 %) gegen Tag 3–7: 7/55 (13 %) — Arbeitsmix unterscheidet sich (Bughunt/dev).
- `_child_intent_hint` feuert nur bei existierenden absoluten Dateipfaden im Auftrag;
  Verzeichnisauftraege („am Projekt /home/jo/unitos-planer") erzeugen keinen Aufrufplan.
- Grosse Pools ohne Ersatzpfad: read_partial_source 14.004/30 d (7 d 3.787);
  patch 3.097 + write_file 916 (7 d) gegen code_edit 14 (7 d); search_files 6.028/30 d.

## 3. Index / Callgraph / Suche

- `code_intel_index_status.json`: 13 Ziele, 9 ok (1.333 Dateien), `edges_total` = 0.
  Fehler: scout „not a directory", agentiker.de + kanzlei „index empty (0 files)",
  hermes-agent „skipped: >12000 source files".
- Real-DBs (6 Repos) haben je Datei-Row `imports='[]'` → 0 Kanten. Gesamt ueber alle
  graph_*.db: 16.601 Zeilen, 7.123 mit imports, 12.804 Kanten — davon stammt der Grossteil
  aus Test-DBs (Projekt `/tmp`: 15.133 Zeilen; `pytest-of-jo/...`-Repos) im Produktions-
  Datenverzeichnis. Ursache fuer 0 Kanten der realen Repos (Cache-Skip vs. alte Rows) offen.
- Callgraph: 236 `callgraph_*.db` (21,6 MB), alle Test-Fixtures (a.py/b.py, pytest), keine
  realen Projekte; `code_graph op=callers` antwortet `method: "fallback_heuristic"`.
- Suchindex: 1 DB (search_fe3af6ddfcba.db, 21,8 MB, 784 Dateien, 13.973 Chunks, Doku 4.525)
  fuer das code_intel-Projekt selbst; kein Arbeitsprojekt. op=find 0 Calls.
- Index-Skript (`~/.hermes/scripts/code_intel_index_all.py`) zielt auf `~/.hermes/plugins/*`
  (Live-Kopien); die heissen Arbeitsverzeichnisse fehlen: ~/dev/plugins/plan_follow
  (3.471 Zugriffe/7 d), ~/dev/plugins/code_intel (2.946), stage (589), tree-sitter-rattle
  (292), rattle-lsp (209), fts5_memory (110), rattle-ast-grep (83).

## 4. Guard

- Seit 0.6.157 (31,6 h): 112 Blocks ≈ 83,7/Tag (`guard_blocks`; davor 5,7 d: 542 ≈ 95,3/Tag).
  Ziel aus Voranalyse: ≤318/30 d (10,6/Tag).
- Zusammensetzung seit 0.6.157: terminal 51 (46 %; 35 grep, 7–8 Ganzdatei-Reads, 6 sonstige),
  search_files 34, read_file 23, execute_code 3.
- `guard_served` 7 d: 56 (overview 23, search 33) = 100 % der search_files-/read_file-Blocks
  (34+23 = 56; Differenz Timing) als origin=guard; terminal-Guard liefert weiterhin keine
  Payload — der groesste Blockanteil erzeugt Reibung ohne Konversion.
- Korrektur aus der Planung: der vermeintliche Guard-Ausreisser `grep -i -E` war kein Bug;
  der geblockte Compound-Aufruf enthielt einen zweiten, absichtlich plain-ident-Grep.
- Fehlerquote code_* 7 d: 44/640 ≈ 6,9 % (fast alles code_search: „unsupported language"
  bei extensionlosen Skripten, `op=query` ohne intent, ungueltige tree-sitter-Query).

## 5. Einordnung extern

Anthropic „Writing effective tools for agents" (2025-09-11): Tool-Verbesserung ist
evaluationsgetrieben, wenige konsolidierte Tools mit praezisen Beschreibungen. Guardrail-
Literatur (dev.to 03/2026): Prompt-Regeln bleiben Vorschlaege, Erzwingung braucht Hooks.
Deckt sich mit der Messung: Belehrung ohne erzwungenen Ersatzpfad konvertiert kaum.

## 6. Umsetzung

Plan `codeintel-nutzung-2026-12-23`:
m1 A1 Subagenten-Verzeichnis-Hint; m2 Test-Isolation der Datenverzeichnisse; m3 Index-
Reparatur (0 Kanten); m4 Index-Ziele + Kaltlauf; m5 Messpunkt 2026-12-29 (eager code_lsp
KEEP/REVERT + Guard-Entscheidung); m6 Release 0.6.163.
