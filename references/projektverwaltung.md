# Projektverwaltung (Projektregister + Status-Cockpit)

Seit 0.6.173 (Plan `codeintel-projektverwaltung-2026-12-30`, Welle 1, t01–t06).
Read-only: zeigt die registrierten Coding-Projekte mit Status und verweist auf die
vorhandenen Quellen, statt ein zweites Register zu erfinden.

## Datenquellen

1. **Hermes-Projektregister** `$HERMES_HOME/projects.db` (Tabelle `projects`,
   `project_folders`, `project_meta.active_id`) ueber `hermes_cli.projects_db`
   (`list_projects`, `get_project`, `project_for_path`, `get_active_id`).
   Pfad-Aufloesung: laengster passender Ordner gewinnt. Fehlt die DB, gilt die leere
   Liste — beim Lesen wird keine DB angelegt.
2. **Fallback-JSON** `$HERMES_HOME/plugin-data/agentiker-code-intel/projects/projects.json`
   (`{version: 1, projects: [...], active_id}`), wenn `hermes_cli.projects_db` nicht
   importierbar ist (Standalone, Tests). Gleicher Rueckgabe-Vertrag.
3. **Status je Projekt** aus vorhandenen Quellen:
   - Git (branch, dirty, ahead/behind, HEAD-Sha/Datum/Subject; Runner injizierbar,
     Timeout 2.5 s, `GIT_TERMINAL_PROMPT=0`),
   - Version (`VERSION` > `plugin.yaml` > `pyproject.toml` > `package.json`),
   - Sprachen/Manifeste (Extension-Zaehlung, max. 4000 Dateien, Exclude-Dirs),
   - Verify-Kommandos (`scripts/run_tests.sh`, package.json-Scripts mit Lockfile-PM,
     `pytest` bei pytest-Config, `make`-Ziele),
   - code_intel-Caches je Ordner-Hash `sha256(resolved root)[:12]`:
     `cache/symidx_<h>.json`, `search/search_<h>.db`, `code_graph/graph_<h>.db`,
     `callgraph/callgraph_<h>.db` (Env-Overrides `CODE_INTEL_SEARCH_DIR`,
     `CODE_INTEL_CALLGRAPH_DIR` beachtet),
   - bughunt-Sessions (`bughunt/sessions/*.json`, Feld `project`, offene Findings),
   - plan_follow-Plaene (`PLAN_FOLLOW_PLANS_DIR` bzw. `~/.hermes/plans/*.json`,
     `repo`/`repos`, offen = nicht finished).

## Module

- `projects_bridge.py` — Projektregister lesen (stdlib-only, keine relativen Importe;
  per `_load_module` im Dashboard ladbar).
- `projects_status.py` — Aggregator je Projekt, TTL-Cache 60 s + Lock (`reset_cache()`),
  `build_projects_status(projects=None, ...)`.
- `tools/projects_tool.py` — Schemas/Handler der Ops (Registrierung in `__init__.py`,
  `namespaces.GROUPS["code_meta"]`, `tools/op_meta._ROWS`, `_profiles`).

## Ops (Dispatcher `code_meta`)

- `projects` — Liste (query filtert Slug/Name/Pfade, `max_results` Default 30, max 200):
  `{count, matched, total, active_slug, truncated, projects: [{slug, name, active, archived,
  path, version, branch, dirty, languages, index_mb, plans_open, findings_open}]}`.
- `project` — Detail fuer `query` = id/Slug/Name/Pfad: `{project: <voller Status>,
  backend}`. Unbekannt -> Fehler mit verfuegbaren Slugs.

## HTTP (Dashboard-Backend, `/api/plugins/agentiker-code-intel`)

- `GET /projects` -> `{count, active_slug, version, generated_at, projects: [Summary]}`.
  Fehlerisolation: faellt der Aggregator aus, werden Projekte einzeln geholt und
  kaputte uebersprungen; Bridge-Fehler -> leere Liste, nie 500.
- `GET /projects/{slug}` (Slug oder id) -> `{project: <voller Status>, backend, version}`;
  404 bei unbekanntem Projekt, 500 mit `detail` bei Bridge-/Statusfehler.

## Desktop

Route `/projects` + Sidebar-Nav „Projekte" (`desktop/plugin.js`, kein Build):
Kartenliste, Detailansicht (Zurueck-Button), Lade-/Fehlerzustand.

## Grenzen / Ausblick

- 0.6.173 ist read-only. Schreibende Aktionen (anlegen, aktiv setzen, Discovery-Scan,
  Cache-Cleanup) folgen in 0.6.174; Detail-Listen (Plaene/Sessions), Default-Pfad und
  Prompt-Zeile in 0.6.175.
- Schema-Budget: zwei Ops im code_meta-Enum, keine neuen Parameter (query/max_results
  vorhanden); Token-Gate `assert_audit --max-eager 7200 --max-total 7200
  --max-tool-tokens code_edit=1100`.
- Tests: `tests/test_projects_bridge.py`, `tests/test_projects_status.py`,
  `tests/test_projects_ops.py`, `tests/test_dashboard_projects_api.py`,
  `tests/test_desktop_plugin.py`.
