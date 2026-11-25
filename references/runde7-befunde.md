# Runde 7 — Triage (2026-11-25)

Vier Quellen: automatischer Pattern-Scan (68 Treffer, alle FP), drei Tiefenanalysen
(Security, State, Performance). **27 Kandidaten.** Jeder P1 wurde vom Parent selbst
nachgeprüft; die P2/P3 tragen den Beleg des jeweiligen Analyse-Laufs.

Selbst nachgeprüft (`/tmp/r7verify/probe_a2.py`, `probe_c2.py`, direkte Regex-Messung):
SEC-K1, SEC-K2, STATE-K1, STATE-K3, PERF-K1, PERF-K2, PERF-K3, PERF-K4.

## Welle 1 — P1 (Datenverlust, Hänger, falsche Ergebnisse)

| ID | Befund | Ort | Selbst geprüft | Folge |
|---|---|---|---|---|
| R7-01 | `file_glob` bricht aus dem Projekt-Root aus, Migration schreibt beliebige Dateien | `tools/migration.py` | ja (`escape.py` → `OWNED = 1`) | Schreiben außerhalb des Projekts, Meldung `✅ Success` |
| R7-02 | User-`pattern` wird als Python-Regex über den ganzen Baum kompiliert, ohne Zeitbudget | `tools/batch.py:210` | ja (16→0,14 s / 18→0,83 s / 20→5,23 s) | Tool-Call hängt unbegrenzt, nicht abbrechbar |
| R7-03 | Fallback schreibt `$1` wörtlich statt Gruppe 1 | `tools/batch.py` `_fallback_apply` | ja (`let $1 = 1;`) | Datei zerstört, Meldung `✅ Success` |
| R7-04 | `changes_applied = changes_applied or total_matches` | `tools/batch.py:530` | ja (Code) | 0 geschriebene Änderungen werden als N gemeldet |
| R7-05 | `unused_finder(functions)` meldet bei `max_files`-Kappung 0 Referenzen | `tools/unused.py` | ja (`important_helper` → 0) | Lebender Code gilt als tot → Löschkandidat |
| R7-06 | `unused_finder` superlinear, `timeout`-Parameter wirkungslos | `tools/unused.py` | ja (60→1,0 s / 120→4,0 s / 240→8,3 s) | 300 Dateien ≈ 23 s, kein Abbruch |
| R7-07 | `code_duplicates`: `timeout` deckt nur die Sammelphase | `tools/duplicates_extractor.py` | Code-Beleg | 5 s Deckel, 116 s Laufzeit (Analyse-Lauf) |
| R7-08 | Kein Dateigrößen-Limit in den AST-Werkzeugen | `tools/*` `read_text` | Code-Beleg | 30 MB → 1,86 GB RSS; 500 MB → OOM |
| R7-09 | SQLite-Wissensgraph wird nie ungültig: neue Dateien unsichtbar, gelöschte bleiben | `_import_graph.py:464`, `knowledge_graph.py:173` | ja (`new.py` fehlt, `a.py`-Zeile bleibt) | Graph veraltet, jeder Aufruf rescannt |
| R7-10 | `_SYMBOL_CACHE` ohne Lock: Iteration vs. `clear()` | `tools/cache.py:211` | ja (Code) | `RuntimeError: OrderedDict mutated` nach erfolgreichem Write → Retry dupliziert Code |

## Welle 2 — P2

| ID | Befund | Ort |
|---|---|---|
| R7-11 | `pnpm-workspace.yaml` schiebt `../../../..` als LSP-WorkspaceFolder unter | `lsp/` |
| R7-12 | `graph.db` nach Projekt-Basename, kein Eviction (68 Dateien / 2 MB) | `_import_graph.py` |
| R7-13 | Symbol-Cache-Key = Pfad + mtime ohne Größe/Inhalt | `tools/cache.py` |
| R7-14 | `persist_symbol_cache` nicht atomar (`SIGKILL` → 734 KB Fragment, load still leer) | `tools/cache.py` |
| R7-15 | Persist-Datei am CWD-Root, relative Keys ohne Projekt-Präfix | `tools/base.py` |
| R7-16 | `code_overview(dir)` ohne Cap: 40k Dateien → 120 s, inkl. `node_modules` | `tools/overview*` |
| R7-17 | Zeilennummern um Nicht-ASCII-Anzahl verschoben (Byte-Offset auf `str`) | `tools/symbols_extractor.py` |
| R7-18 | Ähnlichkeitsgruppen per `break` auf Größe 2 gedeckelt (4 → 2×2) | `tools/duplicates_extractor.py` |
| R7-19 | Datei-Symlinks gelten als Duplikat ihrer selbst | `tools/duplicates_extractor.py` |
| R7-20 | Nicht-UTF-8: Symbolname stumm abgeschnitten (`grüße` → `gr`), `✅ Success` | `tools/symbols_extractor.py` |

## Welle 3 — P3 / INFO

| ID | Befund | Ort |
|---|---|---|
| R7-21 | Symlink im Repo als Zielpfad: Write landet außerhalb, Antwort nennt Repo-Pfad | `tools/edit*` |
| R7-22 | LSP-stderr-Log: vorhersagbarer Name in `gettempdir()`, `open("ab")` folgt Symlink | `lsp/bridge/server.py` |
| R7-23 | Ungefangene `NotImplementedError`/`TypeError` bei `file_glob`/`include_patterns` | `tools/*` |
| R7-24 | `guard_write` ohne Host-Modul = No-op (fail open) | `tools/*` |
| R7-25 | LSP-Response-Cache 5 s ohne Invalidierung (`_cache_invalidate_file` tot) | `lsp/` |
| R7-26 | `pre_llm_call`-Cache 120 s, abs-Pfad-Key, nie invalidiert | `usage.py`/`pre_llm_call` |
| R7-27 | TOCTOU im Backup-Pfad (Backup-Kopie kann symlink-swappen) — VERDACHT, nicht gewonnen | `tools/edit*` |

## Nicht reproduziert / offen

- **R7-07** (`duplicates`-Timeout): im eigenen Setup (40 Dateien, 160 Funktionen) 0,1 s —
  die Bedingung ist enger als im Analyse-Lauf. Der Code-Beleg bleibt: `timeout` wird nur an
  `_collect_function_definitions` gereicht, die Paarvergleiche laufen danach ohne Deckel.
- **R7-08** (Größenlimit): nicht mit 30 MB nachgefahren (Speicher), sondern im Code belegt —
  `read_text()` ohne `st_size`-Prüfung in den AST-Werkzeugen, während `lsp/tools_handler.py`
  `MAX_FILE_BYTES` hat.

## Zusätzlicher eigener Befund (nicht aus den Analysen)

| ID | Befund | Ort |
|---|---|---|
| R7-28 | Coverage-Gate im Pre-Commit-Hook steht auf 60 % statt der zugesagten 90 % | `scripts/pre-commit-hook:736` |
