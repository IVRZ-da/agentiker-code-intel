# Benchmark 2026-12: code_intel vs. read_file + search_files

Datum: 2026-12-22 · Repo: `/home/jo/dev/plugins/code_intel` · Version: 0.6.161 · Fragen: 24

## Methode

- **code_intel**: Aufruf ueber den Namespace-Dispatcher (JSON-Modus, `_ensure_status` + Output-Caps aktiv),
  also genau der Pfad, den ein Agent geht. Semantische Ops (`impact`, `blast_radius`, `hot_paths`,
  `cycle_detector`, `graph_query`, `metrics`, `complexity`) ueber `op=advanced subop=...`.
- **Baseline**: was ein Agent ohne code_intel tut — ganze Dateien lesen (`read_file`, Cap 200 KB)
  und/oder grep-artige Trefferzeilen mit 2 Kontextzeilen (`search_files`, Cap 200 Zeilen, 8 s Budget).
  Die Grep-Muster sind die Fragebegriffe (kein Ortswissen); wo nur semantische Analyse antwortet
  (Call-Graph, PageRank, Zyklen, Metriken), liefert die Baseline keine Daten.
- **token** = Zeichen / 4 (Schaetzung; ein Token entspricht ~4 Zeichen). **Erfolgsquote** = Antwort enthaelt alle erwarteten Belege.
  Latenz = In-Prozess-Millisekunden; der Call-Graph startet je Lauf kalt (Temp-Index), d. h.
  enthaelt die Ersteinzahlung von `callgraph.db` und `graph_*.db`.

## Ergebnis-Tabelle

| # | Frage | CI Tokens | Basis Tokens | Token-Ersparnis | CI ms | Basis ms | CI ok | Basis ok |
|---|---|---|---:|---:|---:|---:|:--:|:--:|
| 01 | Welche Funktionen/Klassen definiert tools/impact.py? | 1417 | 10910 | +87.0% | 32 | 0 | ✅ | ✅ |
| 02 | Wie ist tools/search_index.py aufgebaut? | 1911 | 5310 | +64.0% | 22 | 0 | ✅ | ✅ |
| 03 | Signatur und Kontext von ensure_index? | 211 | 5310 | +96.0% | 1496 | 0 | ✅ | ✅ |
| 04 | Signatur/Kontext der Klasse ImportGraph? | 351 | 9218 | +96.2% | 1192 | 0 | ✅ | ✅ |
| 05 | Wo steckt die Hybridsuche (FTS5/BM25/Graph-Rerank)? | 485 | 3120 | +84.5% | 294 | 240 | ✅ | ✅ |
| 06 | Wo ist die PageRank-Repo-Map mit Tokenbudget? | 468 | 2895 | +83.8% | 225 | 311 | ✅ | ✅ |
| 07 | Wo wird der persistente Call-Graph inkrementell gebaut? | 515 | 3049 | +83.1% | 238 | 243 | ✅ | ✅ |
| 08 | Wo kommt reason_code ins Ergebnis? | 1311 | 3031 | +56.7% | 48 | 276 | ✅ | ✅ |
| 09 | Wo wird ensure_call_graph definiert? | 1413 | 1735 | +18.6% | 870 | 310 | ✅ | ✅ |
| 10 | Welche Funktionen baut die Repo-Map? | 842 | 4263 | +80.2% | 16 | 0 | ✅ | ✅ |
| 11 | Repo-Map mit Fokus 'hybrid search index'? | 978 | 2895 | +66.2% | 9576 | 336 | ✅ | ✅ |
| 12 | Wer ruft ensure_call_graph auf? | 467 | 1735 | +73.1% | 350 | 341 | ✅ | ✅ |
| 13 | Impact von code_find_tool? | 820 | 3379 | +75.7% | 3262 | 317 | ✅ | ✅ |
| 14 | Blast radius von ensure_index (Zeile 256)? | 1098 | 717 | -53.1% | 1058 | 391 | ✅ | ✅ |
| 15 | Welche Dateien/Funktionen sind die Hot Paths? | 1329 | 17 | -7717.6% | 4065 | 0 | ✅ | ❌ |
| 16 | Gibt es Import-Zyklen im Projekt? | 879 | 17 | -5070.6% | 3784 | 0 | ✅ | ❌ |
| 17 | Import-Graph-Uebersicht (Dateien/Kanten/Zyklen)? | 1919 | 17 | -11188.2% | 229 | 0 | ✅ | ❌ |
| 18 | Wie gross sind die tools-Module (Zeilen/Funktionen)? | 292 | 17 | -1617.6% | 394 | 0 | ✅ | ❌ |
| 19 | Komplexitaets-Hotspot in tools/search_index.py? | 76 | 5310 | +98.6% | 17 | 0 | ✅ | ❌ |
| 20 | Wo werden partial-Gruende definiert (infer_reason_code)? | 557 | 2594 | +78.5% | 251 | 211 | ✅ | ✅ |
| 21 | Aufbau von _call_graph.py? | 1921 | 5399 | +64.4% | 21 | 0 | ✅ | ✅ |
| 22 | Wo werden partial-Gruende (truncated/heuristic) bestimmt? | 562 | 2594 | +78.3% | 235 | 213 | ✅ | ✅ |
| 23 | Signatur/Kontext von code_hot_paths_tool? | 235 | 3089 | +92.4% | 371 | 0 | ✅ | ✅ |
| 24 | Wer ruft _chunk_lines auf? | 166 | 805 | +79.4% | 353 | 306 | ✅ | ✅ |

## Zusammenfassung

| Kennzahl | code_intel | Baseline (read_file+search_files) |
|---|---:|---:|
| Token gesamt | 20223 | 77426 |
| Token-Ersparnis gesamt | **73.9%** | — |
| Median Token-Ersparnis je Frage | **77.0%** | — |
| Erfolgsquote | **100.0%** (24 von 24) | 79.2% (19 von 24) |
| Mittlere Latenz | 1183.4 ms | 145.7 ms |

Verlierer der Baseline-Erfolgsquote: `q15_hot_paths`, `q16_cycle_detector`,
`q17_graph_query_summary`, `q18_metrics_tools` (semantische Analysen, fuer die
read_file/search_files keine direkte Antwort haben) und `q19_complexity`
(Komplexitaets-Breakdown statt Quelltext).

## Einordnung

- **Token-Ersparnis: 73.9% gesamt, Median 77.0%.** Der groesste
  Hebel ist Kontext statt Volltext: `capsule`/`overview`/`symbols` liefern 200–2.000 Token
  statt 4.000–18.600 Token ganzer Dateien (`q03`, `q04`, `q23`, `q20`/`q21`).
- **Erfolgsquote 100.0% vs. 79.2%**: Alle 24 Fragen wurden mit
  code_intel beantwortet; die Baseline scheitert an Call-Graph-/PageRank-/Metrik-Fragen.
- **Wo die Baseline billiger ist:** gezieltes grep auf einen bekannten Namen (1–2 Zeilen) oder
  schmale Grep-Treffer (`q09`, `q14`, `q15`–`q18` mit „keine direkte Textantwort“). Bei
  `q14_blast_ensure_index` ist der CI-Output (1.098 Token) groesser als der Grep (717 Token) —
  dafuer enthaelt er Impact, Tests und Risiko-Score, die die Baseline nicht hat.
- **Latenz:** Mittel 1183.4 ms vs. 145.7 ms; der Unterschied kommt aus
  Call-/Import-Graph-Aufbau (kalt) und `find`-Index (erster Lauf). Warme Folgeabfragen liegen
  laut Probe bei 0,2–0,4 s. Token kosten im Agenten-Loop teurer als Millisekunden — bei 73.9%
  Token-Ersparnis lohnt der Aufpreis fuer semantische Fragen klar.
- **Nebenbefund:** `symbols`/`overview` treffen ihre 1.500-Token-Caps (z. B. `q01`, `q02`, `q21`
  sind `status=partial` mit `reason_code=truncated`); mit `kind=function` (q10) passt das
  Ergebnis ohne Kuerzung — ein Argument fuer die neuen Filter.

## Reproduktion

```bash
cd /home/jo/dev/plugins/code_intel
env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python3 scripts/bench_code_intel.py --verbose --json /tmp/bench.json
```

Grenzen: Ein-Repo-Selbstbenchmark (Fragen zielen auf dieses Plugin), Token-Schaetzung
Zeichen/4, Baseline ohne LLM-Kosten/Antwortzeit; belastbare Außenproben (fremdes Repo,
Agent-Eval) stehen in t11/t12 auf der Roadmap.
