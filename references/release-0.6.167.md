# Release 0.6.167 — bughunt hunt_id (Host-session_id-Kollision)

Datum: 2026-12-29
Commit: 0f0f841 (main), Tag v0.6.167 (origin + github), GitHub-Release veroeffentlicht.

## Anlass
fts5_memory-Bughunt Runde 30 (29.12.): `bughunt(op=list|finding|triage)` aus dem
Agent-Tool nicht benutzbar. Der Host reicht `session_id="local-<sha256>"`
(70 Zeichen) als kwarg in jeden Call; `namespaces._handler` ueberschrieb
`payload = dict(args); payload.update(kwargs)` das Agent-Argument, und
`persistence._SESSION_ID` (max 64 Zeichen) lehnte die ID ab. Zusaetzlich
meldeten `_load_session`/`list` die ungueltige ID als „Session unlesbar …
Die Datei bleibt erhalten". 38 Findings der Hunt-Session `6038c12b-159`
entstanden nur ueber direkte Handler-Aufrufe.

## Aenderungen
- Dispatcher: `payload = dict(kwargs); payload.update(args)`; Agent-Args
  gewinnen; Host-ID nur fuer Pfadaufloesung (`host_session_id` an `_run`
  durchgereicht, auch Batch). Legacy-Alias `session_id` -> `hunt_id` fuer
  Ops mit `hunt_id`-Property (Batch inkl. Top-Level/Sub-Op; `hunt_id` hat
  Vorrang, reihenfolgeunabhaengig).
- bughunt-Input umbenannt: `hunt_id` in `bughunt/data/tool_schemas.json`
  (13 Properties, 12 required), Handler (`base.hunt_session_id`, Host-Werte
  `local-…`/ >64 Zeichen ignoriert), Help-/Guidance-Texte
  (`bughunt_hooks`, `scan`, `history`, `session`, `_compat/intent`, `README`,
  `skills/references/bughunt.md`). Antwortfeld `session_id` bleibt.
- `persistence.session_id_validation_error`: trennt formal ungueltige IDs von
  kaputten Dateien — `local-…` -> Host-Session-Hinweis, >64 -> Laengenmeldung,
  sonst `ungueltige hunt_id`; `session_load_error` unveraendert. Guards in
  `_load_session`, `bug_hunt_list`, `bug_hunt_delete`, `history`.
- Tests: neu `tests/test_bughunt/test_session_id_validation.py`,
  `TestHostContext` (test_namespaces.py), `TestHuntIdInput` (test_tools_basic.py).

## Verifikation
- Pre-Commit (16 Checks): 7259 passed, 43 skipped, Coverage 91 %,
  Laufzeit-Env (Python 3.14.9) Release-Suite gruen, Dauer 902.7 s.
- Deploy: `plugin-deploy code_intel` -> live 0.6.167 (vorher 0.6.166),
  8 Tools / 9 Hooks registriert; Backup `~/.hermes/plugin-backups/code_intel.prev`.
- Frischprozess-Gegenprobe gegen den deployten Baum:
  `bug_hunt_list({'hunt_id': '6038c12b-159'})` -> status ok, total 38;
  `hunt_id=local-<64hex>` -> `ungueltige hunt_id … Hermes-Host-Session-ID`.
- Zombie-Session `94846986-79b` (0 Findings, Fehlstart) geloescht.
- **Gateway-Neustart ausstehend** (Restart aus der Gateway-Session heraus
  geblockt): der laufende Prozess haelt Schema/Module der 0.6.166; der
  Prompt-Block bewirbt bis dahin noch `session_id`. Nach
  `hermes gateway restart` in neuer Session gegenpruefen:
  `bughunt(op="list", hunt_id="6038c12b-159")` -> 38 Findings.

## Rollback
`git revert 0f0f841` oder das Vor-Backup
`~/.hermes/plugin-backups/code_intel.prev` zurueckdeployen + Neustart.
