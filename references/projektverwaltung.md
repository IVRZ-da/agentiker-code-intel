# Projektverwaltung (Projektregister + Status-Cockpit)

Seit 0.6.173 (Plan `codeintel-projektverwaltung-2026-12-30`, Welle 1, t01–t06) read-only
Status-Cockpit ueber dem Hermes-Projektregister; seit 0.6.174 (Welle 2, t07–t11)
schreibende Aktionen (anlegen, aktiv setzen), Discovery-Scan, Cache-Cleanup und
Schreib-UI in der Desktop-Seite.

## Datenquellen

1. **Hermes-Projektregister** `$HERMES_HOME/projects.db` (Tabelle `projects`,
   `project_folders`, `project_meta.active_id`) ueber `hermes_cli.projects_db`
   (`list_projects`, `get_project`, `project_for_path`, `get_active_id`,
   `create_project`, `set_active`). Pfad-Aufloesung: laengster passender Ordner
   gewinnt. Fehlt die DB, gilt die leere Liste — beim Lesen wird keine DB angelegt.
2. **Fallback-JSON** `$HERMES_HOME/plugin-data/agentiker-code-intel/projects/projects.json`
   (`{version: 1, projects: [...], active_id}`), wenn `hermes_cli.projects_db` nicht
   importierbar ist (Standalone, Tests). Gleicher Rueckgabe-Vertrag, atomarer Write
   (tmp + `os.replace`); Slug-Kollision -> Suffix `-2`/`-3`.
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

- `projects_bridge.py` — Projektregister lesen und schreiben (`create_project`,
  `use_project`, `BridgeError(code)`), stdlib-only, keine relativen Importe
  (per `_load_module` im Dashboard ladbar).
- `projects_status.py` — Aggregator je Projekt, TTL-Cache 60 s + Lock (`reset_cache()`),
  `build_projects_status(projects=None, ...)`.
- `projects_discover.py` — bounded Discovery-Scan (`discover_projects(roots=None, ...)`):
  Tiefe 4, max 4000 Dirs, max 200 Kandidaten, Skip-/Hidden-Ordner, Marker `.git`/
  Manifeste; Default-Roots `~/dev`, `~/projekte`; `already_registered` gegen
  registrierte Ordner; read-only, importiert nie automatisch.
- `projects_cleanup.py` — Cache-Cleanup (`cleanup_cache(dry_run=True, bridge=None)`):
  Klasse je Datei (`symidx_*`, `search_*`, `callgraph_*`, `graph_*`) mit Gruenden
  `junk-root` (JUNK_PREFIXES/JUNK_MARKERS), `root fehlt`, `symidx unlesbar`,
  `ohne symidx-root`; Dateien registrierter Projektordner sind immer geschuetzt;
  `dry_run=False` loescht per unlink und zaehlt Fehler, wirft nie.
- `tools/projects_tool.py` — Schemas/Handler der Ops (Registrierung in `__init__.py`,
  `namespaces.GROUPS["code_meta"]`, `tools/op_meta._ROWS`, `_profiles`).

## Ops (Dispatcher `code_meta`)

- `projects` — Liste (query filtert Slug/Name/Pfade, `max_results` Default 30, max 200):
  `{count, matched, total, active_slug, truncated, projects: [{slug, name, active, archived,
  path, version, branch, dirty, languages, index_mb, plans_open, findings_open}]}`.
- `project` — `query` = id/Slug/Name/Pfad, `action` = `show` (Default) | `create` | `use` |
  `discover` | `cleanup`:
  - `show` -> `{project: <voller Status>, backend}`; unbekannt -> Fehler mit Slugs.
  - `create` (query=Name, path=Ordner) -> legt Projekt an; Slug wird abgeleitet.
  - `use` -> setzt `active_id`; `not_found` -> toleranter Fehlertext.
  - `discover` (path=Roots, Komma) -> `{roots, count, candidates: [{name, path,
    kind, markers, already_registered, ...}], truncated, error}`.
  - `cleanup` (`dry_run` bool, Default true) -> `{dry_run, count, bytes, items:
    [{path, bytes, reason}], deleted, errors}`.

## HTTP (Dashboard-Backend, `/api/plugins/agentiker-code-intel`)

- `GET /projects` -> `{count, active_slug, version, generated_at, projects: [Summary]}`.
  Fehlerisolation: faellt der Aggregator aus, werden Projekte einzeln geholt und
  kaputte uebersprungen; Bridge-Fehler -> leere Liste, nie 500.
- `GET /projects/discover?roots=` (vor `/projects/{slug}` registriert!) ->
  Discovery-Ergebnis; Fehler als `error`-Feld (HTTP 200, keine 500).
- `GET /projects/{slug}` (Slug oder id) -> `{project: <voller Status>, backend, version}`;
  404 bei unbekanntem Projekt, 500 mit `detail` bei Bridge-/Statusfehler.
- `POST /projects` `{name, path?}` -> 200 Projekt; 400 invalid (Name/Pfad fehlt,
  Pfad kein Ordner), 409 conflict (Pfad bereits registriert, mit bestehendem Slug),
  503 unavailable (Schreibfunktion fehlt).
- `POST /projects/{slug}/use` -> `{ok, project, active_id}`; 404 unbekannt, 503.
- `POST /projects/cleanup` `{dry_run?: bool}` (Body optional, Default true) ->
  Cleanup-Ergebnis; 500 mit `detail` bei unerwartetem Fehler.

## Desktop

Route `/projects` + Sidebar-Nav „Projekte" (`desktop/plugin.js`, kein Build):
Kartenliste + Detailansicht, Karte „Projekt anlegen" (Name/Pfad, Button „Anlegen"),
je nicht-aktivem Projekt „Aktiv setzen", Karte „Discovery" (Starten + bis 20
Kandidaten mit „Registrieren"/Badge), Karte „Cache-Cleanup" (Vorschau, bei
Kandidaten „Wirklich löschen"); Fehler und Bestaetigungen sichtbar ueber der Liste.

## Settings (ab 0.6.175)

- `project_default_path` (bool, Default aus, env `CODE_INTEL_PROJECT_DEFAULT_PATH`):
  fehlt einem code_*-Aufruf `path` und hat das Op einen `path`-Parameter, setzt der
  Namespace-Dispatcher den Ordner des aktiven Hermes-Projekts
  (`projects_bridge.active_project_path()`, primary zuerst, sonst erster existierender
  Ordner) statt des Prozess-cwd. Expliziter `path` gewinnt; Ops ohne `path`-Parameter
  bleiben unberuehrt.
- `project_context_line` (bool, Default aus, env `CODE_INTEL_PROJECT_CONTEXT_LINE`):
  `pre_llm_call` haengt eine Kurzzeile an —
  `[code_intel] Projekt: <name> (<slug>) · Ordner: <pfad> · Index: <MB>, <n> Symbole`
  (bzw. `Index: fehlt`). Nie in Subagenten (`parent_session_id`), Fehler -> keine Zeile.

## Detaildaten (ab 0.6.175)

`project_status` liefert zusaetzlich `plans_detail` und `bughunt_detail`:
`{total, limit (20), truncated, items}`. Plaene: offene zuerst, dann `created`
absteigend (`plan_id, goal, finished, current_task, done, total_tasks, created`).
Sessions: `started_at` absteigend (`session_id, status, started_at, findings,
open_findings`). Zaehler `plans`/`bughunt` bleiben unveraendert. Die Desktop-Detailseite
zeigt beide Listen als Karten (max. 20, Empty-State).

## Grenzen / Ausblick

- 0.6.175 deckt die Wellen 1–3 ab (Bridge/Status/Ops/UI, create/use, Discovery,
  Cleanup, Detail-Listen, Default-Pfad, Prompt-Zeile).
- Schema-Budget: zwei Ops im code_meta-Enum; `project` traegt optional `action`,
  `path`, `dry_run`; Token-Gate `assert_audit --max-eager 7200 --max-total 7200
  --max-tool-tokens code_edit=1100`.
- Cleanup loescht nur Dateien, keine Ordner; Discovery importiert nie automatisch.
- Tests: `tests/test_projects_bridge.py`, `tests/test_projects_status.py`,
  `tests/test_projects_discover.py`, `tests/test_projects_cleanup.py`,
  `tests/test_projects_ops.py`, `tests/test_dashboard_projects_api.py`,
  `tests/test_desktop_plugin.py`.
