# Bughunt Runde 57 — code_intel 0.6.177 (Hunt-only)

Datum: 2027-01-01. Repo `/home/jo/dev/plugins/code_intel`, HEAD `9ca2421`, Tag `v0.6.177`
(letzte Fixwelle = 0.6.177, Runde 56). Plan `2027-01-01-bughunt-runde-57-auf-code-intel-0-6-177`.
Bughunt-Session: `4da82123-ed9` — 13 Findings, alle `verified`, Status offen (Hunt-only, kein Fix).
Teilberichte: `bughunt-runde57-preflight.md`, `-a.md` (Schreibpfade), `-b.md` (Regression),
`-c.md` (Grenzargumente/Vertraege/Screening), `-verify.md` (Hauptprozess-Verifikation).

## Ergebnis

**13 unique Befunde: 1 P2, 12 P3, 0 P1.** Rohzahlen: Achse A 4, Achse B 4, Achse C 316
(79 Screening-Datensaetze + 237 Grenzproben) → nach Dedupe (A-01 == B-01) 13.

| R57-ID | Achse | Sev | Finding-ID | Titel | Ort |
|---|---|---|---|---|---|
| R57-01 | A/B-01 | P3 | `afda17d8` | `projects_bridge._write_fallback`: Modus-Erhalt haelt unter abweichender umask nicht (kein `fchmod`) | `projects_bridge.py:410-416` |
| R57-02 | A-02 | **P2** | `5bd42d95` | Legacy `bug_hunt_report format=markdown`: `cap_output` kuerzt Report ab ~8 KB auf 81 Zeichen | `_legacy_facade.py:439-443`, `_limits.py:469` |
| R57-03 | A-03 | P3 | `5b796a0c` | `projects_cleanup`: verwaiste `-wal`/`-shm` ohne `.db` werden nie gefunden | `projects_cleanup.py:150-185` |
| R57-04 | A-04 | P3 | `16b10cca` | `batch_refactor` Dry-Run meldet Symlink-Datei schreibbar, Apply verweigert | `tools/batch.py:944-1210` |
| R57-05 | B-02 | P3 | `09603039` | R56-29 unvollstaendig: `hover`/`document_symbols`/`highlight`/`signatures`/`type_hierarchy` auf Verzeichnis | `lsp/tools_handler.py:1323`, `lsp/tools_core.py`, `lsp/extra/signatures.py:61` |
| R57-06 | B-03 | P3 | `30e36544` | Doppelte `eager_tools`-Eintraege nicht dedupliziert (Steering doppelt, Deferred-Zahl falsch) | `__init__.py:1092-1095,733` |
| R57-07 | B-04 | P3 | `26abdde0` | Nudge-Filter verwirft erfolgreiche `read_file`-Inhalte mit `error`/`not found` in den ersten 300 Zeichen | `hooks.py:3255-3266` |
| R57-08 | C-01 | P3 | `8e37ca12` | `symbols`: `total_lines` zaehlt nur LF (CR-only 1 statt 6) | `tools/symbols_extractor.py:204-208`, `tools/symbols.py:328-332` |
| R57-09 | C-02 | P3 | `21319d13` | `code_search op=batch`: Envelope mit 10+ Sub-Ops > `MAX_OUTPUT_BYTES` (9198 > 8192) | `namespaces.py:1579-1621` |
| R57-10 | C-03 | P3 | `21b207a3` | Bughunt-Schema verspricht `format=markdown` fuer alle 14 Ops; `history`/`pattern`/`stats`/`list` lehnen ab | `namespaces.py:386-394` |
| R57-11 | C-04 | P3 | `b4366862` | Leerzeichen-`query` bei `code_search` liefert still `ok`/0 Treffer | `tools/search_extractor.py:1099-1129` |
| R57-12 | C-05 | P3 | `810cb9bb` | Default-Flaeche ignoriert unbekannte Argumente still (kein `ignored_fields`) | `_legacy_facade.py:360-465` |
| R57-13 | C-06 | P3 | `eceaf045` | `scripts/debug_all_ops.py` laesst Temp-Ordner `debug-ops-bughunt-*` liegen | `scripts/debug_all_ops.py:446` |

## Der P2 (R57-02) im Detail

`bug_hunt_report format=markdown` liefert den Report als **einen** String; seit R56-24 laufen die
Bughunt-Einzeltools durch `_legacy_facade`/`cap_output` (8 KB). Passt der String nicht ins Budget,
kappt Stufe 2 (`MIN_STRING_CHARS=80`) ihn hart. Hauptprozess-Probe (`probe_report_cap.py`):
20 Findings → 6069 Z ok; 30 Findings (9313 B roh) → **leg_report_len 81, `status partial`,
`truncated {"strings": ["report"]}`**; 40 Findings → 81 Z. `format=json`/`bug_hunt_export`/
`bug_hunt_list` sind nicht betroffen. Fix: Strings budgetbezogen kuerzen (Kopf + `…` + Fuss)
statt auf 80 Z — oder Report von der String-Schrumpfung ausnehmen und `hint` auf
`bug_hunt_export` setzen.

## Fixwellen-Bilanz 0.6.177 (Achse B)

32 gepruefte Fixpunkte (31 CHANGELOG + R56-32 im selben Commit, nicht im CHANGELOG-Text):
**28 halten / 4 halten teilweise (R56-07, -18, -29, -30) / 0 halten nicht.**
Jeder Punkt mit eigenem Fixture am echten Pfad. Die 4 Restluecken sind R57-01/-07/-05/-06.
Rueckfallpfade der 0.6.176-Vertraege (Eager-Schnitt, Steering, health_check, plugin.yaml): halten
(Randfall R57-06).

## Bekannte offene Punkte (nicht neu gezaehlt)

- **R56-32** (Commit-Gate Session-Ops, Legacy-Toolnamen): verifiziert erledigt (Achse B, echter
  Gate-Pfad). Vorrunden-Session `60fff99d-f21` nachtriagiert: 32/32 `fixed` (Notiz mit Verweisen).
- **Weiter offen:** R56-11-Reste CR-Normalisierung in 7 Tools (`type_hierarchy`, `complexity`,
  `unused`, `duplicates_extractor`, `search_by_error`, `impact`, `metrics`); `capsule`/`explain`
  auf Verzeichnis (`not_regular`, Vertrag r47); `scripts/version_check.py` ignoriert
  `dashboard/manifest.json`; `CODE_INTEL_POLICY=0` als Kommando-Praefix wirkt nicht;
  Cross-Prozess-Session-Ops unsichtbar (`usage._SESSION_OPS` prozesslokal);
  `tests/test_lsp_gaps.py::test_no_completions` Integration-Markierung.
- **Altbestand-Stichprobe** (6 von 27 offenen R54/R55-P3): 5 reproduziert (R54-21, R54-30, R54-33,
  R55-15, R55-16), 1 geheilt (R54-19).
- **Laufzeit-Env:** kein pytest in der aktiven Env ist **kein** Vertragsproblem — der Hook nutzt
  das Testtools-Overlay `~/.cache/code_intel-runtime-testtools/py3.14-pytest9_1_1` (pytest 9.1.1
  mit 3.14.9).

## Screening / Baseline

- Baseline Dev-venv (3.13): 8142 passed, 42 skipped, 0 failed (213,65 s) — identisch zur Release-Zahl.
- Op-Screening `/dev/shm/r57_ops.json`: 79 Ops (65 Code + 14 Bughunt, R56-22-Fix wirkt), 77 ok,
  1 soft_error (`code_search.overview`, bekannter FP), 1 error (`code_lsp.folding_range`, editor-only);
  gegenueber R56 sind alle 6 Harness-Fehler weg.

## Empfehlung Fixwelle R58

1. **R57-02 (P2)** zuerst: `cap_output`-String-Schrumpfung oder Report-Ausnahme + Test mit 40 Findings.
2. Paket Schreibpfade: R57-01 (`fchmod`), R57-03 (Waisen-Glob), R57-04 (Dry-Run-Guard).
3. Paket Hooks/Surface: R57-05 (directory_message), R57-06 (Dedup), R57-07 (Fehlererkennung),
   R57-12 (`ignored_fields`).
4. Paket Grenzen: R57-08 (`_count_lines`), R57-09 (Batch-Envelope), R57-10 (`_param_meta`),
   R57-11 (`strip`), R57-13 (rmtree).
5. Backlog weiter tragen: R56-11-Reste, capsule/explain-Verzeichnis, version_check manifest,
   POLICY-Praefix, Cross-Prozess-Session-Ops.

## Artefakte

- Teilberichte: `references/bughunt-runde57-{preflight,a,b,c,verify}.md`.
- Proben: `~/.hermes/cache/scratch/r57/{a,b,c}/`, Hauptprozess-Logs `/dev/shm/r57_*.log`.
- Bughunt-Session R57 `4da82123-ed9` (13 verified), R56-Session `60fff99d-f21` triagiert.
- Kein Produktcode, keine Tests, kein Git-Index geaendert (Hunt-only).
