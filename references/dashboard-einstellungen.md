# Dashboard-Einstellungen (seit 0.6.158, Tab-Ausbau 0.6.172)

code_intel hat einen eigenen Tab **Code Intel** im Hermes-Dashboard
(`http://127.0.0.1:9119/code-intel`, extern `https://hermes.agentiker.de/code-intel`)
und deklariert seine Schalter zusaetzlich als `config_schema` in `plugin.yaml`
(sichtbar im Desktop/TUI-Plugins-Hub). Seit 0.6.172 zusaetzlich Desktop-SDK-Haelfte
`desktop/plugin.js` (Route `/code-intel`, Sidebar-Nav, Settings-Seite).

## Einstellungen

| Key | Typ | Default | Env-Variable | wirkt |
|---|---|---|---|---|
| `grep_guard` | bool | `true` | `CODE_INTEL_GREP_GUARD` | sofort (Master) |
| `read_file_guard` | bool | `true` | `CODE_INTEL_READ_FILE_GUARD` | sofort |
| `search_files_guard` | bool | `true` | `CODE_INTEL_SEARCH_FILES_GUARD` | sofort |
| `policy_enforce` | bool | `true` | `CODE_INTEL_POLICY` | sofort |
| `transform_enabled` | bool | `true` | `CODE_INTEL_TRANSFORM` | sofort |
| `eager_tools` | str (CSV der Dispatcher) | `code_search,code_lsp,code_graph,code_edit,code_review,code_git,code_meta,bughunt` | `CODE_INTEL_EAGER_TOOLS` | Neustart |
| `ticket_ttl_min` | str (Zahl) | `60` | `CODE_INTEL_TICKET_TTL_MIN` | sofort |
| `log_level` | str (DEBUG/INFO/WARNING/ERROR/CRITICAL) | `WARNING` | `CODE_INTEL_LOG_LEVEL` | Neustart |
| `backup_dir` | str | leer (= `~/.hermes/cache/scratch/code_intel_backups`) | `CODE_INTEL_BACKUP_DIR` | sofort |

`grep_guard` ist der Master: aus schaltet `read_file_guard` und `search_files_guard` mit ab.
Im Tab zeigt ein Badge „durch Master aus" den effektiven Wert; der Schalter toggelt den
gespeicherten Wert. Bei `source: env` ist der Schalter disabled (Badge „env gewinnt —
Aenderung wirkt nicht"). `grep_guard` AN->AUS verlangt eine Inline-Bestaetigung.

Nicht als Einstellung gedacht (nur Anzeige im Status): `CODE_INTEL_NAMESPACES`
(Dispatcher vs. Einzeltools) und `CODE_INTEL_TOOL_PROFILE` — beide brauchen einen
Plugin-Reload, den es im Dashboard nicht gibt.

## Precedence

1. **Umgebungsvariable** (`CODE_INTEL_*`) — gewinnt immer, damit Tests, CLI-Overrides und
   `.env`-Startwerte stabil bleiben.
2. `plugins.entries.agentiker-code-intel.settings.<key>` in `$HERMES_HOME/config.yaml`.
3. Default aus `_settings.SETTINGS` (identisch mit `config_schema` in `plugin.yaml`).

`log_level` wirkt erst nach Neustart von Gateway/Dashboard, weil der Logger beim Import
entsteht; im Tab mit Badge "Neustart noetig" markiert.

Schreibregeln (seit 0.6.159): `validate` ist strenger als das Lesen — bool nur
`true/false/1/0/on/off/yes/no`, `log_level` lehnt `null`/leer ab, `backup_dir` muss absolut
sein (wird expandiert/normalisiert, keine Steuerzeichen). `log_level: null` in config.yaml
faellt auf den Default `WARNING` zurueck. Lesen aus env/config bleibt tolerant (nur
`0/false/off/no` ist aus).

## Wo der Code liegt

- `_settings.py` — Registry (`SETTINGS`), `get_setting`, `setting_source`, `describe`,
  `validate`, `schema`. Liest config.yaml direkt per `yaml.safe_load` mit Cache auf
  (Pfad, mtime_ns, size); kein `hermes_cli`-Import (waere ausserhalb des Gateways nicht
  importierbar). Wirft nie: kaputtes YAML / falscher Typ -> Default.
- `hooks.py` (`_guard_enabled`, `_read_file_guard_enabled`, `_search_files_guard_enabled`),
  `_logging.py` (`setup_logger`), `_offsets.py` (`backup_file`) rufen `get_setting`.
- `dashboard/plugin_api.py` — FastAPI-Router, gemountet unter
  `/api/plugins/agentiker-code-intel/`.
- `dashboard/manifest.json` + `dashboard/app.js` — Tab (IIFE ueber
  `window.__HERMES_PLUGIN_SDK__`).

## API

- `GET /api/plugins/agentiker-code-intel/status` -> `plugin`, `version`, `settings`
  (value, source, type, default, live, label, description, env, choices), `readonly`
  (namespaces, tool_profile), `usage` (7 Tage aus `~/.hermes/logs/plugin-usage.jsonl`,
  `origin=guard` getrennt als `guard_served`, Cache auf mtime/size, max. 5 MB vom Ende).
  Gezaehlt wird nur `plugin == "code_intel"` (Firecrawl nicht mehr, seit 0.6.172).
- `GET /api/plugins/agentiker-code-intel/usage?days=1..90` (Default 7) -> `available`, `days`,
  `now`, `calls`, `errors`, `error_rate`, `guard_served`, `sessions`, `by_tool`, `by_op`,
  `guard_by_tool`, `errors_by_tool_op[]` (tool, op, count), `per_day[]` (date, calls, errors,
  guard), `top_tools`. Aggregat inkrementell ueber Offset/Groesse/mtime (`RLock`, 5-MB-Tail,
  Reset bei Rotation/Fehler). `days` ausserhalb 1..90 -> 400.
- `GET /api/plugins/agentiker-code-intel/events` -> `available`, `guards[]` und `errors[]`
  (je die letzten 20, inkl. `ts`, `tool`, `op`).
- `GET /api/plugins/agentiker-code-intel/health` -> wirft nie; jeder Block einzeln in
  `_health_safe` (`available: false` + `reason` bei Fehler):
  - `index`: `available`, `root`, `dirs{callgraph|search|code_graph|cache: {exists, files,
    bytes, newest_mtime}}`, `total_files`, `total_bytes` (Root `~/.hermes/plugin-data/agentiker-code-intel`).
  - `lsp`: `available`, `servers[{command, installed, running}]` (Kommandos aus
    `lsp/bridge/server.py`), `active` (laufende Bridges).
  - `tickets`: `available`, `sessions`, `open_sessions`, `findings`, `open_findings`
    (bughunt-Sessions, TTL-Cache 60 s + Lock).
  - `restart`: `available`, `restart_pending`, `gateway_started` (systemd
    `ActiveEnterTimestamp`, `@`-Praefix gestrippt), `plugin_newest`, `newest_file`
    (neueste mtime von `hooks.py`/`__init__.py`).
  - `logs`: `path`, `exists`, `hint`.
- `PUT /api/plugins/agentiker-code-intel/settings` mit `{"values": {"<key>": <wert>}}`:
  Whitelist + Typpruefung (Validierungsfehler = nichts geschrieben), schreibt ueber
  `hermes_cli.plugins_state.save_plugin_setting("agentiker-code-intel", (key,), wert)`.
  Schreibfehler koennen teilweise sein — die Fehlerantwort nennt die bereits geschriebenen
  Keys (`geschrieben: [...]`). Fehler: 400 (unbekannt/Typ), 403 (managed install),
  503 (`plugins_state` fehlt), 500 (sonst).

Alle Routen liegen hinter der Dashboard-Auth (Cookie).

## Frontend

- `dashboard/app.js` (Web-Tab, CJS-IIFE ueber `window.__HERMES_PLUGIN_SDK__`, kein Build):
  Tabs „Uebersicht" | „Nutzung" | „Erweitert" ueber die Render-Prop-API des SDK
  (`Tabs(defaultValue, (active, setActive) => …)`, `TabsTrigger {value, active, onClick}`,
  kein `TabsContent`); Karten in `pane(name, active, children)` (`hidden`).
  Uebersicht: Guards, Policy & Auto-Begleiter (`policy_enforce`, `transform_enabled`,
  `ticket_ttl_min`, `eager_tools` mit 8 Dispatcher-Buttons), Protokoll & Backups
  (`log_level`, `backup_dir`), Status. Nutzung: Kennzahlen, Sparkline-Bars, 7/30-Tage,
  Fehler-/Guard-Tabellen, „Stand: vor X", Auto-Refresh 30 s (nur sichtbares Dokument,
  `visibilitychange` + Cleanup). Erweitert: Protokoll/Backups + Betriebskarte (Index & Cache,
  LSP, Tickets, Neustart, Log-Pfad) + Badge „Neustart ausstehend" (tone warning).
  Error-Boundary (`makeBoundary`), Hinweis-Div ohne SDK, Auto-Clear (4 s), Inline-Bestaetigung.
- `desktop/plugin.js` (Desktop-SDK-Paket, seit 0.6.172): default export
  `{ id: 'agentiker-code-intel', name: 'Code Intel', register(ctx) }`; Route `/code-intel`
  (`ROUTES_AREA`), Sidebar-Nav (`SIDEBAR_NAV_AREA`, `codicon: 'pulse'`), Settings-Seite
  `ctx.registerSettingsPage({id:'settings', …})` (Guard `typeof … === 'function'`);
  `onDispose` raeumt die Disposer auf. Daten ueber `ctx.rest('/status' | '/usage?days=N' |
  '/events' | '/health' | PUT '/settings')`. Importe nur `@hermes/plugin-sdk`, `react`,
  `react/jsx-runtime`; UI als `jsx()/jsxs()`, kein JSX-Syntax, kein `dist/`.

## Deploy-Fallen

- **Manifest-Name muss `agentiker-code-intel` sein** (nicht `code-intel`): der API-Mount-Gate
  prueft den Manifest-Namen gegen `plugins.enabled`. Tab-Pfad ist `/code-intel`.
- **Kein `dashboard/dist/`**: `~/.hermes/bin/plugin-deploy` schliesst `dist` beim Staging
  aus (rsync `--exclude=dist`) — das Frontend-Bundle waere live nicht vorhanden. Deshalb
  `dashboard/app.js` mit `entry: app.js`.
- Nach dem Deploy: `GET /api/dashboard/plugins/rescan` (mit Cookie) oder Dashboard-Neustart,
  sonst bleibt der Tab im Discovery-Cache unsichtbar. Die API-Route wird beim ersten
  Request hot-gemountet.
- **Dashboard-Prozess neu starten, nicht nur das Plugin reloaden**: `plugin_api.py` wird
  beim Mount einmal in den Dashboard-Prozess importiert und bleibt bis zum Neustart
  geladen (alte Validierungsregeln/Version). `hermes-dashboard` neu starten, wenn sich
  das Backend geaendert hat.
- **`plugin-deploy` parkt den Vorgaenger-Tree seit 2026-12-22 unter
  `~/.hermes/plugin-backups/<name>.prev`**, nicht mehr als `.<name>.prev` im plugins-root:
  die Dashboard-Discovery (`_discover_dashboard_plugins`, `os.scandir` ohne Filter) liest
  Dot-Dirs mit, ein `.<name>.prev/dashboard/manifest.json` sortiert vor `<name>` und
  ueberschattet den Live-Tab (Alter Stand, alte Version). Staging liegt aus demselben
  Grund in `plugin-backups/`.

## Verifikation

```bash
# Login (Provider "basic", Passwort aus der systemd-Unit hermes-dashboard)
curl -s -c /tmp/ci_cookies.txt -H 'Content-Type: application/json' \
  -X POST http://127.0.0.1:9119/auth/password-login \
  -d "{\"provider\":\"basic\",\"username\":\"admin\",\"password\":\"$PW\"}"

curl -s -b /tmp/ci_cookies.txt http://127.0.0.1:9119/api/dashboard/plugins/rescan
curl -s -b /tmp/ci_cookies.txt http://127.0.0.1:9119/api/dashboard/plugins   # agentiker-code-intel, has_api true
curl -s -b /tmp/ci_cookies.txt http://127.0.0.1:9119/api/plugins/agentiker-code-intel/status
```

Ohne Cookie liefert auch ein unbekannter Plugin-Pfad 401 (Auth-Middleware vor dem Routing) —
401 beweist **nicht**, dass die Route gemountet ist. Der Vergleich mit Cookie
(`200` vs. `404` fuer einen erfundenen Namen) ist der belastbare Test.

Tests: `tests/test_settings_resolver.py`, `tests/test_settings_wiring.py`,
`tests/test_dashboard_api.py`, `tests/test_dashboard_ui.py` (node-Stub-SDK),
`tests/test_desktop_plugin.py` (Desktop-SDK-Haelfte, `node --check` auf `.mjs`-Kopie).
