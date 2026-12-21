# Bughunt Runde 2 — Baseline (scout v0.6.16)

Hunt-Session: `e8ffeb36-551`
Datum: 2026-12-02

## Stand

| Punkt | Wert |
|---|---|
| Version | 0.6.16 |
| HEAD | `e57021c` |
| Letzter Tag der Vorgänger-Runde | `v0.6.13` (`188953e`) |
| Commits im Fenster | 3 (`44285e7`, `aeb2671`, `e57021c`) |
| Diff | 76 Dateien, +5621 / −1254 |
| Produktivcode | 21.496 Zeilen in 99 Dateien |
| Tests | 2870 passed, 42 skipped (2912 gesammelt) |
| Coverage | ≥ 69 % (Hook-Gate) |

## Was sich seit Runde 1 geändert hat (das Hunt-Fenster)

1. **`shared/honcho.py` gelöscht, `shared/memory.py` neu** (248 Zeilen) — die
   komplette Persistenz: `Store.add`/`Store.search` direkt, `scope` je Domain,
   `origin=scout/<domain>/<id>`, `on_session_end`, `_reset_analysis_session`,
   `SCOUT_MEMORY_BACKEND=off`, `_warn_once`.
2. **20 Produktivdateien** von Honcho-Texten/Aufrufen auf fts5 umgestellt
   (analysis, research, bughunt, `__init__.py`).
3. **Store-Härtung** (`bughunt/core/persistence.py`): `mkstemp`+`fsync`+
   `os.replace`+Dir-fsync, `flock` je Session, Merge-on-save, kanonische
   `session_id` für Pfad und Lock, `resolve()`-Traversal-Schutz.
4. **Scan-Pipeline** (`shared/grep_batch.py`): `grep -E`, `-F`-Eskalation,
   `--include` nur Basisname + Glob-Prüfung auf Relativpfad, Match gegen vollen
   Zeileninhalt, PCRE-Routing in die Python-Engine.
5. **13 entdoppelte `scan_query`-Werte** in `patterns_data.json` (14 Zeilen Diff).
6. **Tool-Vertrag**: `bug_hunt_verify` setzt `verified` (+ `finding_status`,
   `verified_findings`, `remaining_open`, `total_findings`), `preset`/`frameworks`
   im Schema mit `required: ["session_id"]`, `group_by=status` mit
   Fallback-Bucket, `frameworks`-Erkennung gegen den Scan-Pfad.
7. **Gate** `scripts/gate_memory_migration.py` (Check 14 im Hook, Historien-Span
   in der README, `rindex`-Fix im Generator).
8. **Hook**: `run_tests` reicht `env` durch, README-Regeneration vor der
   `only_docs`-Weiche, Generator-Fehler blockieren.

## Hunt-Fokus dieser Runde

Die Migration hat Persistenz, Vertrag und Scan gleichzeitig angefasst. Erwartete
Fehlerklasse: **Regressionen an den Nahtstellen** — Stellen, die vorher über
Honcho liefen und jetzt über fts5 laufen, sowie Stellen, die den alten Zustand
(kein Schreiben, kein Statuswechsel) als gegeben annahmen.

Bekannte, dokumentierte Restpunkte aus Runde 1 (nicht erneut melden, außer sie
sind schlimmer geworden):
- grep-Timeout wird als „Keine Treffer" gemeldet (P2)
- 29 von 43 grep-Patterns haben Fixtures (Rest ohne)
- Glob mit führendem `./` matcht nie
- feldweiser Last-Write-Wins bei parallelen Edits desselben Findings
- `bug_hunt_finding(status='banana')` speichert den Wert unvalidiert (B05)
- Antwort spiegelt ignorierte `patterns` neben `preset` (`patterns_requested`)
