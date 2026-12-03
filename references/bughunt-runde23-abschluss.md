# Bughunt Runde 23 — Abschluss (0.6.77 → 0.6.78)

2026-12-03, Session `53328dc2-565`, Scope comprehensive, Ziel
`/home/jo/dev/plugins/code_intel` (Werkstatt). Vorgänger R19 (0.6.74);
0.6.75–0.6.77 waren gezielte Fixes ohne Hunt.

## Prüfmatrix

| Welle | Umfang | Ergebnis |
|---|---|---|
| 1 — Regressionen 0.6.75–0.6.77 | Guard-Rework, Index-Excludes, Env-Stamp | 4 Befunde (2 P2, 2 P3) |
| 2 — offene R19-Reste | R19-07 Go-references, R19-08 `match_count`, kind-Map, `git_blame ref` | 2 offen bestätigt, 1 erledigt |
| 3 — Deckel/Ausgabe | `dependency_graph`, `export`, `hot_paths`, `overview<dir>` | kein Befund |
| 4 — Schreibpfade | R19-01/02/05-Regressionen, Fehlerpfade, Nullbyte | 3 halten, 1 Befund |
| Beifang | `overview`-Duplikate, doppelte kind-Map | 2 Befunde |

Proben: `~/.hermes/cache/scratch/r23/*.py`, Rohlogs `r23-baseline.log`,
`r23-suite1.log`, `r23-suite-final.log`.

## Befunde

| ID | Sev | Datei:Zeile | Status |
|---|---|---|---|
| R23-01 | P2 | `tools/search_extractor.py:365`, `_paths.py` (neu) | gefixt |
| R23-02 | P2 | `hooks.py` (`_split_segments`) | gefixt |
| R23-03 | P3 | `hooks.py:571` | gefixt |
| R23-04 | P3 | `hooks.py:560` | gefixt |
| R23-05 | P3 | `tools/search_extractor.py:429`, `:339` | gefixt |
| R23-06 | P3 | `tools/base.py:283` + `tools/language.py:48` | gefixt, R23-06b offen |
| R23-07 | P3 | `_write_guard.py:103` | gefixt |
| R23-08 | P3 | `tools/overview.py:133` | gefixt |
| R23-09 | P3 | `tools/base.py:283` (Duplikat der Map) | gefixt |
| R23-10 | P2 | `tests/` (40 Dateien) | gefixt |

## Der wichtigste Befund

R21-01 hatte den Exclude an der falschen Stelle eingebaut: nur im
`ImportGraph`. Alle Tools, die der Agent tatsächlich aufruft (`search`,
`symbols`, `overview`), sammelten ihre Dateien mit blankem `rglob`. Messung am
Fixture mit 7 Quell- und 10 Build-Dateien: `search` las 13 Dateien, 5 von 6
Treffern kamen aus Vite-Chunks. Nach dem Fix: 7 Dateien, ein Treffer.

Lehre: **ein Filter, der an einer von zwölf Sammelstellen sitzt, ist kein
Filter.** `_paths.is_generated_file`/`iter_source_files` ist jetzt die eine
Quelle; `_import_graph` re-exportiert nur noch.

## Lehren

1. **Ein Fix an einer Kopie ist kein Fix.** R19-04 notierte „kind für
   `abstract_class_declaration` nachziehen" — die Map existierte zweimal, der
   Nachtrag wäre wirkungslos geblieben. Duplikate vor dem Fix suchen
   (`search_files` auf den Konstantennamen).
2. **Eigene Sonde zuerst gegenprüfen.** Ein Zwischenlauf meldete „TS `symbols`
   liefert null Symbole" — das Feld hieß `symbols`, nicht `results`. Zweiter
   Fall: `search` war im Bezeichner-Fallback, nicht in der Funktion, die ich
   gepatcht hatte. Beides war ein Messfehler, kein Produktfehler.
3. **Der Guard muss den `-c`-Fall abbilden, nicht nur `cat`.** Zwei der vier
   Welle-1-Befunde entstanden durch den 0.6.75-Rework selbst.

## Offen für Runde 24

- R23-06b: `abstract run(): void;` fehlt im Symbol-Baum — `_SYMBOL_QUERIES`
  für TypeScript erfasst `abstract_method_signature` nicht.
- `while read … < datei` bleibt erlaubt (kein Lese-Kommando im Segment) —
  bewusste Grenze, kein Shell-Workflow für Agenten.
- Python-Instanzattribute (`self.x = …`) weiter keine Symbole (aus R19).
- `git_blame`: `ref` aufnehmen oder ignorierte Felder melden (P4).
