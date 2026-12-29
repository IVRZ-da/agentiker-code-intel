# Policy-Middleware: Source-Code nur ueber code_intel (2026-12)

Status: eingefuehrt in 0.6.166 (Plan `codeintel-policy-middleware`).
Grundlage: Messungen in `adoption-nachmessung-2026-12-23.md` + `state.db`
(14 Tage, 15.-29.12.2026).

## Warum (Ausgangslage 2026-12-29)
- 14 Tage: 888 code_*-Calls gegen 27.111 Datei-/Terminal-Calls (1:30).
  30 d Adoption: code_intel 2.9 % aller Calls, 9.7 % der code-nahen Calls
  (Ziel 25 %), 42 % der Code-Sessions ohne einen code_*-Call.
- 82 % aller read_file-Calls gehen auf Source-Dateien (6.551/7.943); nur ~9 %
  muenden in den naechsten 10 Calls in einen Edit -> der Grossteil ist Recherche,
  die code_search abdecken kann.
- 934 Guard-Blocks in 14 Tagen, danach nur ~7 % code_* ; 151/179 read_file-
  Vollblocks endeten in gechunktem read_file(offset/limit), weil die Blockmeldung
  den Zeilenbereich ausdruecklich erlaubt.
- execute_code-Loch: hermes_tools.terminal laeuft ueber handle_function_call
  (Guard feuert), subprocess/os.system/open()/Path.read_text nicht (14 d:
  122 subprocess-grep, 220 open(src), 367 read_text).

Konsequenz: Regeln in Prosa konvertieren nicht. Der Aufruf muss ERSETZT statt
blockiert werden — Hermes-Middleware (`tool_execution`) liefert das Ergebnis
des `next_call`-Ersatzes als Erfolg, ohne Fehlerturn und Werkzeugwechsel.

## Regeln (R1-R5)
| # | Aufruf | Verhalten | Ort |
|---|---|---|---|
| R1 | `read_file(source)` ohne offset/limit | Ergebnis = code_search overview (inkl. Symbole/Zeilennummern) als **Erfolg**; kein Dateitext | `policy.on_tool_execution` -> `_read_file_replacement` |
| R2 | `read_file(source, offset/limit)` | nur mit **Ticket** (code_search/code_lsp der Session auf dieselbe Datei) durch; sonst R1 | `policy.decide_read` + `TicketStore` |
| R3 | `search_files(pattern=<nackter Bezeichner>, target=content) auf Source` | Ergebnis = code_search-Treffer (query=pattern) als Erfolg | `policy._search_files_replacement` |
| R4 | `terminal` grep auf Source (bestehender Guard) | Block + Treffer-Payload (code_search op="search") zusaetzlich zur Uebersicht | `hooks._grep_hit_payload` |
| R5 | `execute_code` liest Source (subprocess/os.system/os.popen mit grep/sed/cat/..., `open()`/`Path.read_text`) | Block mit Hinweis + Treffer-/Overview-Payload | `policy.on_pre_tool_call_execute_code` |

Passthrough (nicht ersetzt): Nicht-Source (`.md/.json/.yaml/.log/.css/.vue/
`.svelte/.sql/.rb/.php`, unbekannte Endungen), Build-Artefakte (`node_modules`,
`dist/`, `build/`, `target/`, `.venv/`, `__pycache__/`, `.min.`, `.next/`,
`vendor/`), Regex/Glob/`file_glob`/`target=files` bei search_files, schreibendes
`open(..., "w"/"a"/"x"/"+")`, hermes_tools.terminal (geht ueber den grep-Guard).
Sprachliste fuer "Source": `tools/language.py` `_EXT_TO_LANG` (py pyi js jsx
mjs cjs ts tsx mts cts rs rt antt go java c cpp cc cxx h hpp).

## Tickets (R2)
- Ein Ticket entsteht durch einen **erfolgreichen** `code_search`/`code_lsp`-Call
  mit `path` auf eine Datei (direkt oder ueber die `tool_call`-Bridge); Fehler-
  results (`"status": "error"`, `❌ Error`, Tree-sitter) und Verzeichnisse
  stellen keins aus.
- Speicher: prozessweites `TicketStore`-Singleton, Schluessel
  `(session_id, realpath)`, monotone TTL aus `ticket_ttl_min` (Default 60 min).
  Neustart des Gateways = Tickets leer (ok, folgenlos).
- TODO-Klasse: `policy.ticket_store()`, `policy.reset_ticket_store()`.

## Schalter / Revert
- `policy_enforce` (bool, Default **true**), Env `CODE_INTEL_POLICY`,
  config `plugins.entries.agentiker-code-intel.settings.policy_enforce`.
  Aus = R1/R2/R3/R5 aus; R4 bleibt (gehoert zum grep-Guard).
- `ticket_ttl_min` (str, Default `"60"`), Env `CODE_INTEL_TICKET_TTL_MIN`.
- Bestehende Guards bleiben als Backstop (`grep_guard`, `read_file_guard`,
  `search_files_guard`).
- Revert bei Messverfehlung (siehe unten): `policy_enforce: false` setzen —
  keine Code-Aenderung noetig.

## Host-Vertrag / Fail-open
- `hermes_cli/middleware.py`: `run_tool_execution_middleware` — `next_call(args)`
  genau einmal ODER weglassen und Ergebnis liefern (= Ersatz). Exception im
  Callback -> Host nimmt Original-Pfad (fail-open). Exception NACH `next_call`
  wird re-raised; `next_call` steht deshalb in keinem try.
- `pre_tool_call`-Hooks (R5) liefern `{"action": "block", "message": ...}`;
  Message enthaelt die Payload (Uebersicht/Treffer) und `CODE_INTEL_POLICY=0`.
- Manifest: `provides_middleware: [tool_execution]` (Validator-Vertrag; Test
  `test_declares_every_registered_middleware`). `hermes plugins validate`-Gate:
  14/15 gruen (Allowlist security scan).

## Bekannte Grenzen
- Heuristik R5: dynamische Pfade (f-Strings) und mehrzeilige Konstruktionen
  werden nicht erkannt; das Gate ist Best-Effort (terminal-grep deckt weiter).
- `decide_search` ersetzt nur den nackten Bezeichner; Stichworte mit Regex-
  Zeichen, `file_glob`, `target=files` bleiben beim nativen Tool.
- `search_files` wird nur fuer Source-Pfade ersetzt (Verzeichnis mit Source
  oder Source-Datei); Doku-Verzeichnisse bleiben unberuehrt.
- Non-Source lesen bleibt frei (read_file unveraendert).

## Aktivierung (live 2026-12-29) — p7

- Gateway-Neustart durch Johannes: `hermes gateway restart` 22:49:50/51 CET,
  MainPID 3847367. Release-Commit `cae502f` 21:39:08 CET.
- Verify: `ActiveEnterTimestamp` (22:49:51) >= Commit-Zeit (21:39:08),
  `systemctl --user is-active hermes-gateway` = active -> OK.
- Installierte Version `~/.hermes/plugins/code_intel/VERSION` = 0.6.166,
  `policy.py` 21:18, `plugin.yaml` `provides_middleware` vorhanden.
- Smoke im live-Prozess (PID 3847367, journalctl zeigt die Guard-Logs aus genau
  dieser PID): `read_file` auf `_atomic.py` ohne offset/limit liefert die
  code_search-Uebersicht statt Dateitext; `terminal | grep` auf Source und
  Shell-Lesen einer Source-Datei werden geblockt (Payload mit Ersatzaufrufen).
- Keine Plugin-Ladefehler fuer code_intel im Gateway-Log seit Neustart.

## Messplan (Abnahme, Wiedervorlage 2027-01-05)
1. `python3 ~/.hermes/scripts/code_intel_adoption.py --last 7` plus
   read_file-auf-Source-Quote aus `~/.hermes/state.db` (Fenster 7 d).
2. Kriterien:
   - code_near_share_pct >= 25 % (Ziel) und read_file-Vollreads auf Source = 0
     -> **KEEP**
   - sonst nach 7 d: `policy_enforce: false` (REVERT) und Befund in
     `references/adoption-nachmessung-2027-01-05.md` dokumentieren.
3. Baseline 2026-12-29 (vor 0.6.166): code_near_share 9.6 %, 42 % Code-Sessions
   ohne code_*, 82 % read_file auf Source, Guard-Konversion 7 %, guard_blocks
   30 d 2.172 / 7 d 129.
4. Nebenwerte: guard_served origin=guard (7 d 75), code_*-Calls absolut
   (30 d 2.763).

## Dateien
- `policy.py` — Klassifikation, TicketStore, decide_read/decide_search,
  on_tool_execution (R1-R3), on_pre_tool_call_execute_code (R5).
- `hooks.py` — bestehende Guards; neu `_grep_dir_arg`, `_grep_hit_payload` (R4),
  Pattern-Parsing quoted-Muster in `_guard_concrete_call` gefixt.
- `__init__.py` — Registrierung (pre_tool_call-Hook + tool_execution-Middleware,
  hinter `hasattr(ctx, "register_middleware")`).
- `plugin.yaml` — `provides_middleware`, config_schema `policy_enforce`/`ticket_ttl_min`.
- Tests: `tests/test_policy_core.py`, `tests/test_policy_middleware.py`,
  `tests/test_policy_search.py`, `tests/test_guard_terminal_payload.py`,
  `tests/test_policy_execute_code.py`, `tests/test_manifest_capabilities.py`.
