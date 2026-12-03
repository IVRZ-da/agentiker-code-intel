# Laufzeit-Env bestimmen — und warum Selbst-Checks daran scheitern

Gilt fuer jedes Diagnose-Script, jeden Gate und jede Probe, die behauptet, etwas ueber die
**laufende** Installation zu sagen (health_check, Pre-Commit-Smoke, Release-Suite).

## Drei Interpreter, die man verwechselt

| Rolle | Pfad | Merkmal |
|---|---|---|
| Bootstrap | `~/.hermes/tools/python-<version>/bin/python3` | nackter Interpreter, **ohne** Env-Pakete |
| Env-venv (laufend) | `~/.hermes/installs/<id>/environments/<env>/venv/bin/python3` | `pyvenv.cfg` mit `home = <Bootstrap>`; hier liegen tree-sitter & Co. |
| Dev-venv | `~/.hermes/hermes-agent/venv/bin/python3` | andere Minor-Version (3.13 vs 3.14), fuer pytest/Ruff |

`hermes --print-runtime-command` liefert **`argv[0]` = Bootstrap**, nicht die Env. Auch
`/proc/<pid>/exe` beweist nichts: `venv/bin/python` ist ein Symlink auf den Bootstrap, also
zeigt `exe` den Bootstrap, waehrend der Prozess die Env-Pakete laedt (Python findet
`pyvenv.cfg` nur, wenn es ueber den venv-Pfad gestartet wurde).

## Die aktive Env erkennen

Ein Kindprozess hat nur einen Hinweis: den `PYTHONPATH`, den Hermes Tool-Shells mitgibt.

```bash
echo "$PYTHONPATH" | tr ':' '\n' | grep -E '/venv/lib/python3\.[0-9]+/site-packages$'
```

Der Treffer nennt die Env; `.../venv/bin/python3` daneben ist der Interpreter, in den
Reparaturen gehoeren. Gegenprobe statt Annahme:

```bash
"$ENVPY" -c "import tree_sitter, ast_grep_py; print('ok')"   # Env
env -u PYTHONPATH "<Bootstrap>" -c "import tree_sitter"      # muss scheitern
```

Nicht als Env-Quelle taugen: `hermes pm env` (gibt nur `PATH`/`PLAYWRIGHT_BROWSERS_PATH`),
`hermes pm environment <name>` (baut Side-Envs), `facts.json:packages.venv` (kann eine
**andere** Env nennen als die aktive — zwei Envs duerfen gleichzeitig alle Pakete haben,
nur der `PYTHONPATH` entscheidet, welche laeuft).

## Drei Fehlbilder, die aus geratener Env-Identitaet entstehen

1. **Falsch-rot:** ohne `PYTHONPATH` (Normalfall im Git-Hook, per `env -u PYTHONPATH`
   reproduzierbar) importiert der Smoke gegen den nackten Bootstrap und meldet
   „Plugin laedt NICHT in der Laufzeit-Env“, obwohl die Env vollstaendig ist.
2. **Falsch-gruen, die teurere Variante:** der ausgegebene Reparaturbefehl
   `uv pip install --python <Bootstrap>` installiert in den Bootstrap. Danach findet der
   Probe das Paket in dessen eigener site-packages und wird gruen, waehrend der Gateway
   (Env-venv) weiter ohne das Paket laeuft. Der Check hat den Ausfall dann **zugedeckt**.
3. **Falscher Block:** ein Release-Gate, das die Env aus `PYTHONPATH` ableitet und ohne ihn
   auf den Bootstrap zurueckfaellt, endet mit „pytest fehlt in der Laufzeit-Env“ und
   blockiert den Commit — mit einer Anleitung, die den Zustand verschlimmert.

**Regeln:**

- Fehlt die Env-Information, lautet die Meldung „nicht ermittelbar“ — **nie** „kaputt“ und
  **nie** ein Reparaturbefehl auf einen geratenen Interpreter.
- Ein blockierendes Gate darf nur blocken, wenn es die richtige Env gemessen hat.
  Warnungen duerfen raten, Gates nicht.
- Reparaturbefehle immer gegen `.../environments/<env>/venv/bin/python3` richten.

## Op-Sweep: alle Dispatcher-Ops in einem Lauf auf den JSON-Vertrag pruefen

Billigster Einstieg in jede Runde, deckt Vertragsbrueche ab, die Einzelproben verpassen
(im Beispiel 77 Ops, 0 Brueche — der Nachweis, dass ein frueherer Fix haelt).

Ablauf: Registry-Eintraege sammeln, pro Tool das `op`-Enum aus dem Schema lesen, jeden Op
mit einem gemeinsamen Default-Argumentesatz dispatchen, Antwort `json.loads` und `status`
in `{ok, partial, error}` pruefen. Nicht-JSON oder fehlender `status` ist der Befund.

**Schema-Form:** Eintraege sind OpenAI-Style — `entry.schema = {name, description,
parameters}`, die Properties liegen unter `entry.schema["parameters"]["properties"]`, nicht
unter `schema["properties"]`. Wer die falsche Ebene liest, bekommt **0 Ops pro Tool** und
haelt das faelschlich fuer ein leeres Plugin.

**Probe-Skripte mit `write_file` schreiben, nicht als Heredoc.** Der `code_intel`-Grep-Guard
blockt den **komplettten** Terminal-Aufruf, sobald irgendwo ein `grep` auf Source-Code
vorkommt — inklusive des Heredocs, das die Datei anlegen sollte. Danach fehlt die Datei und
der naechste Aufruf scheitert mit `can't open file`, was wie ein Harness-Fehler aussieht.

Immer mit `env -u PYTHONPATH` und einem bewusst gewaehlten Interpreter starten; die Shell
erbt sonst site-packages der Runtime (3.14) in einen 3.13-Interpreter.
