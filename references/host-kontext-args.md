# Host-Kontext-Argumente vs. Tool-Argumente (t7, 0.6.176)

Hermes haengt an jeden Tool-Call vier Kontextfelder als **kwargs**:
`session_id` (`local-<sha256>`, 70 Zeichen), `conversation_id`, `task_id`,
`user_task`. Fuer code_intel sind das **keine** Nutzer-Argumente.

## Regeln

1. **Dispatcher** (`namespaces._make_handler`): Host-kwargs sind Basis,
   Agent-Args gewinnen (`payload = dict(kwargs); payload.update(args)`);
   die Host-Session-ID bleibt nur als `host_session_id` fuer die
   Pfadaufloesung erhalten. `_CONTEXT_FIELDS = {session_id, conversation_id,
   task_id, user_task, _raw}` werden nie in Fehlertexten/Beispielen/
   `ignored_fields` genannt (`_ensure_required`, `_example_call`,
   `_validate_params`, `_add_ignored`).
2. **Bughunt**: Hunt-Session heisst ueberall `hunt_id` (`bughunt.tools.base.
   hunt_session_id`); Legacy `session_id` zaehlt nur, wenn es **nicht** wie
   eine Host-ID aussieht (`local-…` oder >64 Zeichen werden verworfen).
   `persistence.session_id_validation_error` erklaert eine explizit gesetzte
   Host-ID („Host-Session-ID … hunt_id aus bughunt(op=start) verwenden") und
   kuerzt lange Eingaben (`_brief`, max 64 Zeichen + Laenge).
3. **Deferred Einzeltools** (`bug_hunt_*`, `code_*`): bekommen `handler(args,
   **host_kwargs)`; Host-Felder bleiben aus `args`. `bug_hunt_*`-Wrapper reicht
   `kwargs` weiter, die Handler lesen dort nichts als Argument.

## Nachweis (tests/test_host_context_args.py)

- Dispatcher `bughunt(op=list)` ohne Hunt-Arg + Host-Kontext → „requires
  hunt_id", kein Host-Wert im Text.
- Dispatcher `bughunt(op=list, session_id="deadbeef-001")` + Host-Kontext →
  Legacy-Alias gewinnt (kein Konflikt, keine Host-ID).
- Explizit `hunt_id="local-<64>"` → „Host-Session-ID … hunt_id verwenden".
- `code_search(op=search)` ohne path → `(got: nothing)`, keine Kontextfelder.
- `ignored_fields` enthaelt nur echte Fremdfelder, nie `session_id` & Co.
- Einzeltools (`bug_hunt_list`, `bug_hunt_history`, `bug_hunt_report`,
  `code_symbols`) mit Host-Kontext verhalten sich identisch.
- `persistence`: Host-ID-Meldung, 100k-Eingabe bleibt < 300 Zeichen.

## Historisch

Vor 0.6.167 stand die 70-Zeichen-Host-ID nach `payload.update(kwargs)` als
Hunt-Session im Payload → `ungueltige session_id: 'local-…'`; die
Pflichtfeld-Meldung listete die Kontextfelder als „unbekannt" und baute sie in
den Beispielaufruf ein. Beides ist behoben; die Tests halten es fest.
