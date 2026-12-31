# Bughunt Runde 56 — Hauptprozess-Verifikation

Frischprozess-Harness: `env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins
HERMES_HOME=$(mktemp -d) ~/.hermes/hermes-agent/venv/bin/python3 <skript>`; Skripte unter
`~/.hermes/cache/scratch/r56/verify/`. Jede Probe prueft `code_intel.__file__` =
`/home/jo/dev/plugins/code_intel/__init__.py`.

## V1 — review_assistant: `includes_working_tree` fehlt im Leer-Pfad (REPRODUCED)

- Skript: `v1_review_assistant_working_tree.py`, Log `v1.log`.
- Sauberer Klon (kein uncommitteter Stand), `code_review op=diff_analysis|review_assistant
  path=<klon> base=HEAD head=HEAD`:
  - `diff_analysis` → `{"status":"ok","files_changed":0,"summary":"No changes detected",
    "includes_working_tree":true}`
  - `review_assistant` → `{"status":"ok","summary":{"files_changed":0,"message":"No changes detected"}}`
    — kein `includes_working_tree`, weder top-level noch unter `summary`.
- Nicht-Leer-Pfad (Klon mit einer gestagten Datei): `review_assistant` liefert
  `summary.includes_working_tree=true`; `diff_analysis` top-level `true`.
- Root-Cause: `tools/review_assistant.py:211-214` (early return `No changes detected`) vs.
  `tools/diff_analysis.py:212-217` (setzt das Feld). Der Fix aus 0.6.171-t6 wurde nur im
  Nicht-Leer-Pfad nachgezogen (`review_assistant.py:293`).
- Folge: `tests/test_bughunt_r28_fixes.py::TestGitRefs::test_head_equals_head_meint_arbeitsbaum
  [review_assistant]` ist im sauberen Arbeitsbaum ROT (Baseline). Achtung: der Test ist
  arbeitsbaum-abhaengig — sobald irgendeine uncommittete/untracked Datei im Repo liegt, nimmt der
  Aufruf den Nicht-Leer-Pfad und der Test wird gruen, obwohl der Leer-Pfad defekt bleibt
  (in dieser Runde durch `references/bughunt-runde56-preflight.md` maskiert).
- Fixidee: `includes_working_tree` in den Leer-Pfad (und symmetrisch top-level) aufnehmen;
  Regressionstest mit sauberem Klon (tmp git repo, kein untracked File).

## V2 — health_check: Dispatcher-Erwartung bricht in der Default-Flaeche (REPRODUCED)

- Kommando (Live-Installation `~/.hermes/plugins/code_intel`, VERSION 0.6.176, ohne
  `CODE_INTEL_NAMESPACES`):
  `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/health_check.py`
  → `🔴 DEGRADED — 1 critical, 3 warnings`
  → `🔴 registry: MISSING TOOLS: code_edit, code_git, code_graph, code_lsp, code_meta, code_review`
  → `🟡 registry: Erwartet 7 Dispatcher, gefunden 1`
  → `✅ registry — 1/7 tools active: code_search`
- Gegenprobe mit `CODE_INTEL_NAMESPACES=1`: `✅ registry — 7/7 tools active: code_edit, code_git,
  code_graph, code_lsp, code_meta, code_review, code_search` (kein DEGRADED).
- Root-Cause: `scripts/health_check.py:456-462` erwartet fest die 7 Dispatcher und kennt den
  Default-Umschalter (0.6.176: deferred Einzeltools, 4 eager) nicht. `tests/test_r11_health_check.py`
  (Zeilen 26-29, 60) nagelt denselben Erwartungswert fest → Test ROT in der Baseline.
- Fixidee: Erwartungsmenge modusabhaengig (`namespaces_enabled()`): Dispatcher-Set bzw.
  Einzeltool-Set (4 eager + Stichprobe der Deferred-Tools, oder Katalog gegen
  `plugin.yaml provides_tools`); Test auf beide Modi parametrisieren.

## V3 — Guard-Texte in der Default-Flaeche nennen Dispatcher-Aufrufe (REPRODUCED)

- Registrierungs-Gegenprobe (Default, kein `CODE_INTEL_NAMESPACES`): `_register_lsp_and_cache`
  registriert **79** Tools; `code_search`-Schema hat `props: path, query, preset, pattern,
  language, max_results` — **kein `op`**; `code_lsp`/`code_review`/`code_graph` existieren als
  Toolnamen nicht.
- Aufruf des registrierten `code_search`-Handlers mit `{"op": "overview", "path": ".../policy.py"}`
  und `{"op": "symbols", ...}` → `❌ Error: Provide 'query', 'preset', or 'pattern'. ...`.
- `hooks.on_grep_guard` im Frischprozess (HERMES_HOME tmp, Default-Modus):
  - `terminal: grep -n decide_read policy.py` → block, Meldung
    `Konkret fuer diesen Aufruf:\n  code_search op="search" query="decide_read" path="..."`.
  - `search_files(pattern=namespaces_enabled, path=namespaces.py)` → block,
    `code_search op="search" query="namespaces_enabled" path="..."` plus Payload-Kopf
    `--- code_search op="search" ... (Ergebnis schon hier, kein Turn noetig) ---`.
  - `read_file(path=policy.py)` (687 Zeilen, ohne offset/limit) → block; Payload-Kopf
    `--- code_search op="overview" ...`.
- Weitere fest verdrahtete Stellen: `hooks.py:1376-1383` `_GUARD_MESSAGE`, `1412-1421`
  `_READ_FILE_GUARD_MESSAGE`, `1487-1489` `_SEARCH_FILES_GUARD_SHORT`, `2310-2316`
  `_READ_GUARD_MESSAGE`, `2375` Overview-Header, `policy.py:549-555` `_EXECUTE_CODE_MESSAGE`;
  Commit-Gate-Meldung (`CHANGELOG 0.6.176`, `code_review op="security_scan"`).
  Modusabhaengig sind nur `hooks._build_intent_hint` (434-448, Legacy-Zweig) und die
  Child-Steering (1279-1283).
- Folge: in der ausgelieferten Default-Flaeche fuehrt jeder Guard-Block zu einem garantiert
  fehlschlagenden Folge-Call (`code_search op=...`/`code_lsp op=...`).
- Fixidee: gemeinsamer Hint-Builder, der `namespaces_enabled()` respektiert (Legacy:
  `code_overview`/`code_symbols`/`code_search path=/query=`, `code_references`; Dispatcher nur
  im Namespace-Modus).

## V4 — projects_bridge._write_fallback: Symlink + Nebenlaeufigkeit (A-02/A-01 REPRODUCED)

Skripte `v4_projects_bridge_fallback.py` (Log `v4.log`), `v4b_projects_bridge_race.py`
(Log `v4b.log`); `HERMES_HOME`=tmp, `sys.modules["hermes_cli.projects_db"]=None` (Fallback-JSON),
`backend: none`.

- **A-02 (Symlink am Temp-Pfad):** `projects.json.tmp -> victim.txt` gepflanzt, `create_project`
  → `status ok`, `victim.txt` enthaelt danach das Projekt-JSON (`victim changed: True`),
  `projects.json` ist selbst ein Symlink (`store is_symlink: True`, `tmp is_symlink: False`).
- **A-01 (Nebenlaeufigkeit):** 5 Runden x 6 Prozesse `create_project` mit je eigenem Ordner:
  `ok_reported=23, lost_ok_but_missing=3, child_errors=7` (`FileNotFoundError .../projects.json.tmp`
  beim `os.replace`); z. B. Runde 0 `missing=['P0-4','P0-5']`, Runde 1 `missing=['P1-1']`.
  (Lane A mit 8 Prozessen x 20 Runden: 20/20 Runden mit Fehlern, mehrere verlorene Projekte.)

## V5 — batch_refactor Text-Fallback: Dry-Run vs. Apply auf CRLF/CR-only (A-04 REPRODUCED)

Skript `v5_batch_dryrun_crlf.py`, Log `v5.log`; `CODE_INTEL_NO_AST_GREP=1`,
`CODE_INTEL_NAMESPACES=1`, `code_edit op=batch_refactor pattern='old\(\)$' rewrite='new()'
file_glob='*.py'`.

| Fixture | dry_run=True | dry_run=False | Datei danach |
|---|---|---|---|
| LF   | status ok, matches 1, changed 1 | ok, 1/1 | `def f():\n    return new()\n` |
| CRLF | status ok, **matches 0, changed 0** | ok, **1/1** | `def f():\r\n    return new()\r\n` |
| CR   | status ok, **matches 0, changed 0** | ok, **1/1** | `def f():\r    return new()\r` |

→ gleicher Widerspruch wie R55-A-04-Klasse: Dry-Run says nothing to do, Apply writes.

## V6 — CR-only Restluecke in code_search overview/search (B-01 REPRODUCED)

Skript `v6_cr_only_overview_search.py`, Log `v6.log`; `CODE_INTEL_NAMESPACES=1`, Fixture CR-only
`b"def a():\r    return b()\r\rdef b():\r    return 1\r"` vs. LF-Kontrolle.

| Op | CR-only | LF-Kontrolle |
|---|---|---|
| `code_search op=overview` | status ok, `total_lines=1`, symbols `[('a',1,1),('b',1,1)]` | `total_lines=6`, `[('a',1,2),('b',4,5)]` |
| `code_search op=symbols` | korrekt `[('a',1,2),('b',4,5)]` (R55-06-Fix haelt) | `[('a',1,2),('b',4,5)]` |
| `code_search op=search` | 4 Treffer, **alle `line=1`** | Treffer an 1 und 4 |

## V7 — eager_tools modusfremd (C-01) + format-Alias text (C-02) (beide REPRODUCED)

Skript `v7_eager_and_format.py`, Log `v7.log`.

- C-01: Default-Modus (kein `CODE_INTEL_NAMESPACES`), `CODE_INTEL_EAGER_TOOLS=code_lsp` →
  `eager_default=('code_search','code_symbols','code_overview','code_diagnostics')`,
  `eager_tools=('code_lsp',)` (in der Default-Flaeche nicht registriert).
  `CODE_INTEL_EAGER_TOOLS=code_lsp,code_capsule` → `('code_lsp',)` (capsule still verworfen);
  `code_capsule` allein → Default-Eager zurueck.
- C-02: `code_graph op=dependency_graph format=text` → `status error  does not accept
  format='text' (valid: json, tree, mermaid)`; `call_hierarchy format=text` ebenso;
  `call_hierarchy format=panel` → panel ok.
- C-08 (Screening-Harness): Hauptlauf `/dev/shm/r56_ops.json` `catalog_size=65`, Log
  `bughunt has no ops in catalog, skipped`; Gegenlauf `CODE_INTEL_NAMESPACES=1` funktional
  identisch (65/65) laut Lane C (`/dev/shm/r56_c_ops.json`).
