# Dashboard-Einstellungen (seit 0.6.158)

code_intel hat einen eigenen Tab **Code Intel** im Hermes-Dashboard
(`http://127.0.0.1:9119/code-intel`, extern `https://hermes.agentiker.de/code-intel`)
und deklariert seine Schalter zusaetzlich als `config_schema` in `plugin.yaml`
(sichtbar im Desktop/TUI-Plugins-Hub).

## Einstellungen

| Key | Typ | Default | Env-Variable | wirkt |
|---|---|---|---|---|
| `grep_guard` | bool | `true` | `CODE_INTEL_GREP_GUARD` | sofort |
| `read_file_guard` | bool | `true` | `CODE_INTEL_READ_FILE_GUARD` | sofort |
| `search_files_guard` | bool | `true` | `CODE_INTEL_SEARCH_FILES_GUARD` | sofort |
| `log_level` | str (DEBUG/INFO/WARNING/ERROR/CRITICAL) | `WARNING` | `CODE_INTEL_LOG_LEVEL` | Neustart |
| `backup_dir` | str | leer (= `~/.hermes/cache/scratch/code_intel_backups`) | `CODE_INTEL_BACKUP_DIR` | sofort |

`grep_guard` ist der Master: aus schaltet `read_file_guard` und `search_files_guard` mit ab.

Nicht als Einstellung gedacht (nur Anzeige im Status): `CODE_INTEL_NAMESPACES`
(7 Dispatcher vs. Einzeltools) und `CODE_INTEL_TOOL_PROFILE` — beide brauchen einen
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
- `PUT /api/plugins/agentiker-code-intel/settings` mit `{"values": {"<key>": <wert>}}`:
  Whitelist + Typpruefung (Validierungsfehler = nichts geschrieben), schreibt ueber
  `hermes_cli.plugins_state.save_plugin_setting("agentiker-code-intel", (key,), wert)`.
  Schreibfehler koennen teilweise sein — die Fehlerantwort nennt die bereits geschriebenen
  Keys (`geschrieben: [...]`). Fehler: 400 (unbekannt/Typ), 403 (managed install),
  503 (`plugins_state` fehlt), 500 (sonst).

Beide Routen liegen hinter der Dashboard-Auth (Cookie).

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
`tests/test_dashboard_api.py`, `tests/test_dashboard_ui.py` (node-Stub-SDK).
