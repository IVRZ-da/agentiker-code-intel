# Bughunt Runde 56 — code_intel 0.6.176 (HEAD `ecf974b`)

Datum: 2026-12-31. Hunt-only (kein Code-Fix, kein Commit). Repo `/home/jo/dev/plugins/code_intel`.
Letzte Fixwelle 0.6.165 (`3538c35`, Runde 55). Plan
`2026-12-31-bughunt-runde-56-auf-code-intel-0-6-176`.
Bughunt-Session: **60fff99d-f21** — 31 Findings: **10 P2 verified, 21 P3 open**, 0 P1.

## Vorgehen

1. Preflight (`references/bughunt-runde56-preflight.md`): Baseline-Suite **ROT** (8009 passed,
   42 skipped, 2 failed in 202,12 s, RC 1; R55: 7065/43/0), Op-Screening 65 Ops (58 ok,
   6 error, 1 soft_error, 2 semantisch), Diff-first `v0.6.165..HEAD` (57 Quelldateien ohne
   tests/references, +11001/-1888; gesamt 175 Dateien, +22291), offene Findings der Vorrunden.
2. Drei parallele Hunt-Achsen (Subagenten):
   - A Schreibpfade → `references/bughunt-runde56-a.md` (7 Rohbefunde: 3 P2, 4 P3)
   - B Regression 0.6.165 + offene P3 + Rueckfallpfade → `references/bughunt-runde56-b.md`
     (9 Rohbefunde: 1 P2, 8 P3; Fixwelle 11/11 haelt; offene P3 25 von 27 reproduziert)
   - C Grenzargumente/Vertraege/Screening → `references/bughunt-runde56-c.md`
     (12 Rohbefunde: 3 P2, 9 P3; 912 Grenz-Calls, 0 Handler-Exceptions)
3. Hauptprozess-Verifikation (`references/bughunt-runde56-verify.md`, V1–V7, Skripte
   `~/.hermes/cache/scratch/r56/verify/`): alle 10 P2 im Frischprozess nachgestellt
   (REPRODUCED), 3 davon eigene Neufunde aus dem Preflight.

## Bilanz

- Rohbefunde: 31 = 3 (Preflight/Hauptprozess) + 7 (A) + 9 (B) + 12 (C). Keine Dubletten ueber
  Achsen (Lane A/B/C haben unabhaengig gearbeitet; thematische Nachbarn: R56-06 batch-Text-Dry-Run
  vs. R56-12/17 Kappungs-Meldungen, R56-03 Guard-Texte vs. R56-15/16/19 Guard-Randfaelle —
  getrennt aufgenommen, Fixpunkte verschieden).
- **10 P2, 21 P3, 0 P1.** Alle 10 P2 im Hauptprozess REPRODUCED.
- **2 rote Baseline-Tests** auf 0.6.176 = R56-01, R56-02 (Release 0.6.176 ist mit roter Suite
  ausgeliefert worden).
- Fixwelle 0.6.165 (11 Fixes R55-01..09, 11, 14): **11 halten, 0 halten nicht** (Lane B).
  Zwei Restluecken derselben Klasse: R56-11 (R55-06 overview/search) und R56-12 (R55-09-Randfall).
- Offene P3 der Runden 54/55 (27): 25 reproduziert (R54-18 teilweise), 1 geheilt (R54-19),
  1 Altlast (R54-20). Keine weitere Nebenheilung.

## P2-Befunde (alle REPRODUCED)

| ID | Quelle | Titel | Ort |
|---|---|---|---|
| R56-01 | Preflight/V1 | `review_assistant` Leer-Pfad („No changes detected") ohne `includes_working_tree` → Test `test_head_equals_head_meint_arbeitsbaum[review_assistant]` rot; Test ist arbeitsbaum-abhaengig (untracked Datei macht ihn gruen) | `tools/review_assistant.py:211-214` |
| R56-02 | Preflight/V2 | `health_check` erwartet fest die 7 Dispatcher; in der Default-Flaeche (seit 0.6.176) live `DEGRADED — 1 critical: MISSING TOOLS code_edit…code_meta`, „Erwartet 7 Dispatcher, gefunden 1"; Gegenprobe `CODE_INTEL_NAMESPACES=1` → 7/7; Test `test_r11_health_check` rot | `scripts/health_check.py:456-462`, `tests/test_r11_health_check.py:26-29,60` |
| R56-03 | Hauptprozess/V3 | Guard-/Ersatztexte nennen Dispatcher-Aufrufe (`code_search op="…"`, `code_lsp …`), die in der Default-Flaeche fehlschlagen (`code_search(op=overview)` → „Provide 'query', 'preset', or 'pattern'"); modusabhaengig sind nur Intent-Hint und Child-Steering | `hooks.py:1376-1383,1412-1421,1487-1489,2310-2316,2375`; `policy.py:549-555`; Commit-Gate (0.6.176) |
| R56-04 | A-01/V4 | `projects_bridge._write_fallback`: fester Temp-Pfad `projects.json.tmp` ohne Lock — 5×6 Prozesse `create_project`: 7× `FileNotFoundError`, 3 Projekte „OK" aber nicht gespeichert (still verloren) | `projects_bridge.py:367-378` |
| R56-05 | A-02/V4 | `_write_fallback` folgt gepflanztem Symlink am Temp-Pfad: `victim.txt` ueberschrieben, `projects.json` wird selbst ein Symlink, status ok | `projects_bridge.py:371-378` |
| R56-06 | A-04/V5 | `batch_refactor` Text-Fallback: Dry-Run meldet auf CRLF/CR-only `matches 0, changed 0` (status ok), Apply schreibt dieselben Dateien (`matches 1, changed 1`) | `tools/batch.py:400-468` vs. `763-774` |
| R56-11 | B-01/V6 | CR-only Restluecke: `code_search op=overview` `total_lines=1`, Symbole alle Zeile 1; `op=search` alle Treffer Zeile 1 (LF-Kontrolle 6 Zeilen, 1/4); `op=symbols` ist korrekt | `tools/overview.py:413-418`; `tools/search_extractor.py:1017` |
| R56-20 | C-01/V7 | `eager_tools` akzeptiert Namen der jeweils anderen Flaeche: Default + `CODE_INTEL_EAGER_TOOLS=code_lsp` → `('code_lsp',)` (nicht registriert), alle 4 Default-Eager-Tools deferred; `code_lsp,code_capsule` → nur `('code_lsp',)` | `__init__.py:992-1004` |
| R56-21 | C-02/V7 | Output-Modus-Alias `text` wird von Ops mit eigenem `format` (`dependency_graph`, `call_hierarchy`, `bughunt report/export`) als ungueltig abgelehnt („valid: json, tree, mermaid"); `panel` geht | `namespaces.py:1324-1350,1390-1404`; `_legacy_facade._ALLOWED_FMT` |
| R56-22 | C-08 | Op-Screening blendet alle 14 Bughunt-Ops aus (`bughunt has no ops in catalog, skipped`, `catalog_size=65`), erzeugt 3 Pfad-Fehler (`ui_gap`/`repo_map`/`framework` nicht in `DIR_OPS`) + `call_hierarchy format=text`; `CODE_INTEL_NAMESPACES` wirkungslos | `scripts/debug_all_ops.py:343-351,60-76,79-137` |

## P3-Befunde (Lane-Belege, nicht im Hauptprozess nachgestellt)

| ID | Quelle | Titel | Ort |
|---|---|---|---|
| R56-07 | A-03 | `projects_bridge._write_fallback` verliert Dateimodus (0600 → 0664) | `projects_bridge.py:371-378` |
| R56-08 | A-05 | `_atomic.atomic_write_json` drueckt bestehende Datei auf 0600 (Symbol-Cache) | `_atomic.py:27-36` |
| R56-09 | A-06 | `projects_cleanup` laesst SQLite `-wal`/`-shm` liegen (Waisen, Bytes falsch) | `projects_cleanup.py:150-190` |
| R56-10 | A-07 | `bug_hunt_export` folgt Symlink innerhalb EXPORTS_DIR, nicht atomar | `bughunt/tools/session.py:846-871` |
| R56-12 | B-02 | `symbols`-Scan meldet `scan_truncated`/`partial`, wenn `max_results` exakt erreicht ist | `tools/symbols.py:444-447`; `symbols_extractor.py:783-786` |
| R56-13 | B-03 | Textsuch-Fallback wirkt nicht, wenn `.c`/`.h`/`.antt` im Verzeichnis liegen (0 Treffer, `files_scanned=0`) | `tools/search_extractor.py:828-831,895-900` |
| R56-14 | B-04 | `code_search files_scanned` zaehlt nur Dateien mit Treffern (R43-Fix wirkungslos) | `tools/search_extractor.py:833-840` |
| R56-15 | B-05 | read_file-Bereichsregel: `offset=1`/`limit=100000`/`offset="0"`/`-5` gelten als Zeilenbereich → Voll-Read durch Policy/Guard | `policy.py:175-177`; `hooks.py:1453-1454` |
| R56-16 | B-06 | `search_files`-Guard/Policy greift auf Projektwurzeln mit `src/` nicht (nur eine Verzeichnisebene) | `hooks.py:1645-1647`; `policy.py:464-466` |
| R56-17 | B-07 | Textsuch-Fallback meldet `truncated=true` bei exakt `max_results` Treffern | `tools/search_extractor.py:743-746` |
| R56-18 | B-08 | Nudge zaehlt fehlgeschlagene `read_file`-Aufrufe, empfiehlt nicht existierendes Ziel | `hooks.py:3056-3145` |
| R56-19 | B-09 | `search_files`-Guard blockt trotz `file_glob` fuer `.json`/`.md`-Filter (Policy laesst durch) | `hooks.py:1627-1640` vs. `policy.py:193-194` |
| R56-23 | C-03 | `_param_meta` vereinigt `format`-Enums: Schema verspricht `mermaid` fuer `call_hierarchy`, Dispatcher lehnt ab | `namespaces.py:342-380` |
| R56-24 | C-04 | Bughunt-Einzeltools umgehen `legacy_facade`/`cap_output` (13 KB Antworten in der Default-Flaeche) | `__init__.py:564-619` |
| R56-25 | C-05 | `completion`-Leerpfade liefern `character: null`, kein `character_defaulted` | `lsp/extra/completion.py:134-152` |
| R56-26 | C-06 | `export` `truncated.of/dropped` spiegelt nur eine Datei-Liste (281) statt Gesamtsumme (284) | `_limits.py:283-346` |
| R56-27 | C-07 | `cap_output`-Randwerte: limit < ~140 B wird ueberschritten; `max_items=-1` → `dropped > of` | `_limits.py:377-440,188-197` |
| R56-28 | C-09 | `plugin.yaml`-Vertragstexte widersprechen der Default-Flaeche (Kommentar 7 Dispatcher, hooks-Liste 3 von 7) | `plugin.yaml:80-83,8-11` |
| R56-29 | C-10 | Datei-Ops mit Verzeichnis als `path`: teils `status ok` + leere Liste, teils `not_regular` | `_legacy_facade.py:61-107,117-135` |
| R56-30 | C-11 | Deferred-Steering-Text ignoriert konfiguriertes `eager_tools`-Setting | `__init__.py:700-720` |
| R56-31 | C-12 | Grenzwert-Luecken: `context_lines < 0` und `character < 0` auf Graph-Ops unvalidiert | `namespaces.py:1234-1257` |

## WIDERLEGT / geprueft ohne Befund

- Tool-Surface-Flip 0.6.176: Default-Registrierung exakt 79 Tools (`code_*` 65 + `bug_hunt_*` 14),
  Namespace-Registrierung exakt 8 Dispatcher; `provides_tools` deckt die 79 exakt;
  `DEPRECATED_TOOLS` (11) in keinem Katalog/Schema/Gruppen-Op; `catalog_texts` 79 Eintraege,
  79/79 angewandt; 7 Hooks + `tool_execution` decken `provides_hooks`/`provides_middleware`.
- Grenzmatrix 912 Calls (39 Ops mit Pflichtfeldern): keine Handler-Exception; Typ-/Enum-/Bereichs-
  fehler sauber `invalid_param`; `1_000_000_000` geklemmt; Whitespace-Pflichtfelder wirken.
- LSP-Grenzen (`line`/`character` 0/-1/jenseits Dateiende), `format`-Matrix, Op-Umleitung
  (code_lsp op=rename → code_edit, op=git_blame → code_git), Batch-Envelope, Zaehlerabgleich,
  Datei-Sonderfaelle (leer/binaer/badutf/perm/FIFO/Symlink im Frischprozess, kein Haenger).
- Read-Pfade CR-only in `symbols`/`document_symbols`/Call-Graph: halten (R55-06).
- Fixwelle 0.6.165: 11/11 (Lane B, eigene Fixtures); `tests/test_r55_*.py` 27 passed.
- Screening-Fehlalarm `code_search.overview soft_error` = Klassifizierer-FP (Symbolname
  `function _error:400` matcht `"error:"`).
- Altlasten nicht neu gezaehlt: R55-15 (Pattern-Filter truncated), R54-29/33/34, R55-12
  (`dependency_graph` bricht bei unlesbarer Datei ab).

## Fixwellen-Empfehlung (Runde 56 → 0.6.177)

Block 1 (Default-Flaeche / Vertraege — zuerst, weil 0.6.176-Nutzer es sofort treffen):
- R56-03 Guard-/Ersatztexte modusabhaengig (gemeinsamer Hint-Builder) · R56-21 `format=text`-Alias
  · R56-01 `includes_working_tree` im Leer-Pfad · R56-06 batch-Dry-Run-Normalisierung ·
  R56-11 CR-only overview/search · R56-02 health_check + test_r11 modusabhaengig.

Block 2 (Datenpfade):
- R56-04 + R56-05 + R56-07 (`projects_bridge._write_fallback`: `mkstemp` + `fsync` + Lock +
  Symlink-Guard + Modus) · R56-08 `_atomic` Modus · R56-09 `-wal`/`-shm` · R56-10 Export-Symlink.

Block 3 (Diagnose/Tooling):
- R56-20 eager_tools-Schnittmenge · R56-22 Screening-Harness (Bughunt mitregistrieren, DIR_OPS,
  format je Op) · R56-26/27 `_limits`-Korrekturen · R56-28 Manifest-Texte.
- P3 R56-12..19, 23..25, 29..31 in den Backlog (mit R54/R55-Bestand).

## Lehren fuer die Methodik

- Baseline zuerst: 0.6.176 ging mit ROTER Suite raus (2 Tests) — beide Tests sind
  umgebungs-/modusabhaengig (Arbeitsbaum-Sauberkeit, Dispatcher-Modus), deshalb blieben sie in
  den Entwicklungs-Runden unentdeckt.
- Der Tool-Surface-Flip ist die groesste Regressionsquelle der Runde: 3 der 10 P2
  (R56-02, R56-03, R56-20) entstehen nur dadurch, dass Hooks/Texte/Tests/Tools-Sets noch die
  Dispatcher-Welt annehmen. Bei kuenftigen Surface-Flips: `grep`-Inventar ueber Tool-Namen in
  Texten/Tests/Manifest nicht als Code-Grep, sondern systematisch (Katalog gegen Ist, beide Modi).
- Lane-Belege zuerst gegen die Lane-Logs pruefen: C-02 war im Screening nur ein
  `call_hierarchy format=text`-Fehler; die Ursache (Alias-Pop nur fuer `panel`) fand die Achse.
- Projekt-Register-Fallback (JSON) ist der einzige Schreibpfad ohne mkstemp/Symlink-Guard —
  `_write_guard.write_source` ist dort nicht verdrahtet.
