# code_intel — Standing Facts (kuratierte Plugin-Memory)

Gilt beim Bauen, Testen und Releasen dieses Plugins. Stand 2026-12-22, v0.6.157.
Ergaenzt skills/SKILL.md (Patterns) und references/*.md (Bug-Hunt-Berichte).

## Pfade
- Werkstatt: `/home/jo/dev/plugins/code_intel` (git, main-only, direkte Pushes)
- Live: `/home/jo/.hermes/plugins/code_intel` — Deploy-Ziel, keine Arbeitskopie
- Deploy: `~/.hermes/bin/plugin-deploy code_intel` (Workshop -> Lab -> Live + Control-Socket-Reload)
- Daten: `~/.hermes/plugin-data/agentiker-code-intel/{cache,code_graph}`; Nutzungslog `~/.hermes/logs/plugin-usage.jsonl`; Graph-Index `~/.hermes/code_graph/code_intel.db`
- Agenten-Doku: `skills/SKILL.md` + `skills/references/`; tiefe Referenzen: `references/*.md` (Bug-Hunt-Berichte)

## Gates vor Commit/Release
- Pre-Commit: 15 Checks ueber `.githooks` (`git config core.hooksPath .githooks`), blocking 7-14
- Tests: `cd repo && env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests/<modul>.py -q --no-cov`
- Coverage hart >= 90 % (pre-commit-hook COVERAGE_THRESHOLD)
- Schema-Budget: Tool-Schemata gesamt < 6.600 Tokens (`scripts/assert_audit.py --max-eager 6600 --max-tool-tokens code_edit=1000`); seit 0.6.154 sind es 8 Dispatcher (bughunt integriert, 25.826 Zeichen ≈ 6.456 Tokens, 144 Tokens Luft). Seit 0.6.152 exportiert das Plugin `EAGER_TOOLS=("code_search",)` und traegt den Namen in `toolsets._HERMES_CORE_TOOLS` ein (Methodenaufruf `extend`, kein Attribut-Rebind — Validate-Gate: no core override). Eager-Kosten dadurch 831 Tok/Turn, die sieben uebrigen Dispatcher bleiben deferred. Neuer Schema-Text muss anderswo kuerzen.
- Version konsistent: `scripts/version_check.py` prueft VERSION / plugin.yaml / pyproject.toml / CHANGELOG
- Versionierung in 0.00.01-Schritten (0.6.146 -> 0.6.147), CHANGELOG-Eintrag `## [x.y.z] — Datum`
- Commit nur eigener Pfade (parallele Sessions im selben Repo), kein `git add -A`
- Vollsuite laeuft im Pre-Commit nur bei Code-Aenderungen (~3 min, 5600+ Tests); nur Doku/VERSION = uebersprungen

## Env-Fallen
- Shell erbt den PYTHONPATH der Hermes-Runtime (Py 3.14): Tests/Proben immer mit `env -u PYTHONPATH` + `~/.hermes/hermes-agent/venv/bin/python3`, sonst laden Extensions der falschen Version
- `tree_sitter_rattle==0.1.6` ist ein lokales Wheel (`~/dev/plugins/tree-sitter-rattle/dist`), nicht auf PyPI. NICHT in `plugin.yaml`-`python_dependencies` pinnen (Hermes deaktiviert das Plugin bei Registry-Fehler). Fehlt es in der Runtime-venv, scheitert `tests/test_rattle_lsp_integration.py`; `~/.hermes/scripts/code_intel_deps_sync.py` zieht es nach
- Pre-Commit-Release-Suite laeuft in der in `facts.json` registrierten Runtime-Env: fehlt dort pytest, bricht der Commit mit "Release-Suite fehlgeschlagen (exit 3)" ab — kein Testfehler
- Gateway cacht geladene Plugin-Module: ein Live-Aufruf beweist nichts ueber den Repo-Stand. Nach Edits Frischprozess-Probe oder Anker (Zeilenzahl/neue Signatur) pruefen
- `plugin-deploy` meldet im Frischprozess haeufig "0/8 Tools erreichbar" — Artefakt; live mit `code_search op=overview` pruefen (8 Dispatcher: 7 code_* + bughunt)
- code_intel-Guard blockt `terminal | grep` auf Quellpfade: Probe unter `~/.hermes/cache/scratch/`, Logdatei greppen; Probenamen ohne `.py`-Endung
- Persistenter execute_code-Kernel behaelt importierte Module ueber Calls hinweg: Frischprozess-Messung per `terminal`-Python, nicht im Kernel
- `cap_output` deckelt Antworten auf 8 KB und kann sie durch `{truncated,bytes,hint,keys}` ersetzen (nicht als leeres Ergebnis werten)

## Prompt-Flaechen (Budgets)
- Steering-Sektion `code-intel` via `ctx.register_system_prompt_section("code-intel", text)`: max 4.000 Zeichen pro Sektion, alle Plugin-Sektionen 8.000 / 32; aktuell 2.549 Zeichen
- Skill `skills/SKILL.md`: per `ctx.register_skill()` als `agentiker-code-intel:agentiker-code-intel` registriert (seit 0.6.147) und damit in skills_list + `<available_skills>`; braucht eine Hermes-Runtime mit `register_skill` (fehlt die API, wird gewarnt und der Skill bleibt unsichtbar)
- Der frühere `config.yaml`-Eintrag `skills.external_dirs` für code_intel ist entfernt — sonst stünde der Skill doppelt im Index (`general:agentiker-code-intel` UND `agentiker-code-intel:agentiker-code-intel`)

## Offene Punkte / Risiken
- Schema-Budget ist am Limit; deutsche Tool-Suchbegriffe stehen deshalb in der Prompt-Sektion, nicht in den Schemas
- Rattle: ast-grep braucht `-c sgconfig` plus `--custom-languages allow`; ohne `extensions [rt]` und `expando_char "_"` parst `$$$ARGS` als ERROR
- plugin-dev/plugin-tester sind die Dev-Profile (Plugins per Symlink); sie haben kein eigenes FTS5-Memory — Fakten hier oder im Default-Profil
