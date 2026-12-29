# Plan-Doku: Laufzeit-Testtools ueberleben PM-Rotationen + Member-Stamp beruhigen

Stand: 2026-12-24 · Status: ENTWURF (noch kein Code geaendert) · Bezug: Vorfall Fixwelle 54 / Release 0.6.164

## 1. Vorfall (gemessen)

- Pre-Commit `check_runtime_suite` brach mit `Release-Suite fehlgeschlagen (exit 3)`:
  `pytest fehlt in der Laufzeit-Env: ~/.hermes/installs/33896eb758177f1b/environments/df4c96e4…/venv/bin/python3`
- Laufzeit-Venv = `pm/packages.py::Venv(StatePackage)`, gebaut per `uv sync --frozen` aus
  Core + 21 Extras + Plugin-Membern. `[dependency-groups] dev` (pytest==9.1.1, pytest-asyncio,
  ruff, …) traegt den Kommentar „Build and test tooling never ships in runtime payloads" und
  ist nie Teil der Union -> KEINE Generation enthaelt pytest.
- Einziges Member ist `fts5_memory` (5 Pfade, davon 2 Symlinks aus `profiles/plugin-dev` und
  `profiles/plugin-tester` auf `/home/jo/dev/plugins/fts5_memory`). `code_intel` hat keine Deps.
- `pm/workspace.py::members_stamp()` hasht bei Plugins mit `pyproject.toml` den GESAMTEN Baum;
  `_MEMBER_EXCLUDE = {.git, .venv, venv, node_modules, __pycache__}` (+ `*.egg-info`).
  Damit zaehlen Testartefakte: in 263 gehashten Dateien stecken `.pytest_cache` (5),
  `.ruff_cache` (8), `.coverage` (4). Stamp mit/ohne Cache-Dirs: `97b9…` vs `4e66…`.
- Eine parallele Session arbeitet in `/home/jo/dev/plugins/fts5_memory` (Welle A/T1). Jede
  Dateiaenderung (sogar `.pytest_cache/v/cache/nodeids` 15:10:25) kippt den Stamp ->
  `_runtime_state_matches` false -> naechste Hermes-Invocation `ensure("venv")` ->
  `sync_venv(explicit=False)` -> neue Generation (~198 MB, ~30 s; eine 958 MB).
- Generations heute: 10:06, 10:14, 11:04, 12:31, 13:07, 15:06, 15:08 (insgesamt 11 auf Disk,
  3,2 GB). pytest=1 nur in df4c (11:04) — genau die, in die ich um 13:00 manuell nachinstalliert
  hatte. Aktuell selektiert: 564f36c1 (15:08) -> pytest=0.
- `run_runtime_suite.sh` loest den Interpreter per `hermes --print-runtime-command` (facts.json)
  auf; der Gateway-Prozess haelt dagegen noch `PYTHONPATH` der 11:04-Generation. `check_collect_floor`
  laeuft ebenfalls ueber die Laufzeit-Env und braucht pytest.

## 2. Ziel

1. Release-Gates brauchen Testtools, die eine PM-Generation-Rotation ueberleben und die
   managed Venv nicht mutieren.
2. Der Member-Stamp reagiert nicht mehr auf Test-Caches/Artefakte (keine Rotationen im
   Minutentakt durch Testlaeufe).
3. Alte Generationen aufraeumen (Platz), aktueller Stand bleibt funktionsfaehig.
4. Kein Verhalten aendern, das nicht dem Ziel dient (kein dev-Extra in Runtime, keine
   Stamp-Reduktion auf pyproject-only — das waere eine eigene Designaenderung).

Nicht Teil dieses Umbaus:
- Hermes-Feature „dev-Deps in Runtime-Venv" (Option E, upstream).
- Dev-Symlinks aus Sekundaerprofilen aus dem globalen Member-Set nehmen (Quellcode-Aenderung
  an fts5_memory soll weiter einen Rebuild ausloesen koennen, wenn Deps sich aendern).

## 3. Umbau A — code_intel: Testtools-Overlay fuer die Laufzeit-Env

Dateien: `.githooks/pre-commit`, `scripts/run_runtime_suite.sh`, `tests/test_runtime_testtools.py`

- Neue Funktion `runtime_testtools_overlay(py)` im Hook:
  - Overlay-Pfad: `~/.cache/code_intel-runtime-testtools/py<MAJOR.MINOR>-pytest<pin>/site`
    (Signaturdatei `.ready` mit Paket-Pins; Cache-Key = Python-Minor + Pin-Set).
  - Fehlt `.ready`: `uv pip install --python <py> --target <overlay> pytest==9.1.1
    pytest-cov==7.1.0 pytest-xdist==3.9.0 hypothesis==6.177.5` plus die lokal gebaute
    Test-Grammatik `~/dev/plugins/tree-sitter-rattle/dist/tree_sitter_rattle-*.whl`
    (nicht auf PyPI; `tests/test_rattle_queries.py` braucht Grammar 017; Signatur
    enthaelt den Wheel-Namen). Pins in einer Konstante, pytest-Pin deckt sich mit
    `hermes-agent/pyproject.toml` `[dependency-groups] dev`.
  - Fehler (uv fehlt, Install scheitert) -> blockierend mit klarer Meldung, kein stiller Skip.
  - Schreiben ausschliesslich in `~/.cache/...`; die PM-Venv wird nicht angefasst.
- `check_runtime_suite()`: Overlay ermitteln, `HERMES_RUNTIME_OVERLAY=<overlay>` in env setzen,
  zusaetzlich `HERMES_RUNTIME_TESTTOOLS_PINS` fuer die Meldung.
- `scripts/run_runtime_suite.sh`:
  - `export PYTHONPATH="${HERMES_RUNTIME_OVERLAY:+$HERMES_RUNTIME_OVERLAY:}$SITE"`.
  - pytest-Version-Check bleibt; Fehlermeldung nennt kuenftig den Overlay-Weg statt eines
    manuellen `uv pip install` in die managed Venv.
  - Zeile 20 (`hermes --print-runtime-command`) nur noch ausfuehren, wenn PY/SITE nicht
    uebergeben wurden — der Hook uebergibt sie immer (R17-03); vermeidet unnoetige
    Hermes-CLI-Aufrufe, die selbst einen Sync ausloesen koennen.
- `check_collect_floor()`: nutzt dasselbe Overlay (PYTHONPATH voranstellen), weil collect nur mit
  pytest laeuft.
- Tests (`tests/test_runtime_testtools.py`):
  - Overlay-Key/Pin-Signatur (tmp_path, monkeypatch auf HOME);
  - fehlendes uv -> False + Meldung;
  - `run_runtime_suite.sh`-PYTHONPATH: `HERMES_RUNTIME_OVERLAY` vorangestellt, `SITE` bleibt
    enthalten (bash-Subprozess mit Stubs fuer `hermes`/`python`), Skript ohne Argument;
  - statische Pruefung: Hook schreibt nie in `~/.hermes/installs` (kein `--python <rt>` ohne
    `--target`, kein `uv pip install --python` auf die Env in der Overlay-Funktion).

## 3b. Umbau D (beim E2E-Lauf gefunden) — PM findet Plugins per Manifest-Namen

Befund aus dem Overlay-Lauf: die Release-Suite scheiterte mit 700 Fehlern
`ModuleNotFoundError: tree_sitter` — die Laufzeit-Venv enthaelt code_intel-Laufzeitdeps
gar nicht. Ursache: `plugins.enabled` nennt `agentiker-code-intel` und
`agentiker-plan-follow`, die Verzeichnisse heissen aber `code_intel` / `plan_follow`.
`pm/workspace.py::selected_plugin_dir` prueft nur `<plugins_dir>/<name>` (und
`<repo>/plugins/<name>`), daher fallen beide Plugins still aus `enabled_plugin_dirs`;
der Hermes-Loader findet sie ueber die Manifest-Keys (`plugin.yaml name:`).
Bis heute wurden tree-sitter/ast-grep je Generation manuell nachinstalliert
(vgl. Smoke-Meldung „Reparatur: uv pip install tree-sitter …") — dieselbe
Falle wie pytest, nur fuer Laufzeitdeps.

Fix: `selected_plugin_dir` sucht nach fehlgeschlagenem Direktpfad die Kinder
von `plugins_dir` und matcht den Namen ueber `plugin_spellings(child)`
(Manifest `name:`, Verzeichnisname); Test
`tests/pm/test_selected_plugin_dir_name.py`. Danach `hermes pm install`
(neue Generation mit tree-sitter & Co.).

## 4. Umbau C — hermes-agent: Member-Stamp ignoriert Testartefakte

Dateien: `~/.hermes/hermes-agent/pm/workspace.py`, `~/.hermes/hermes-agent/tests/pm/test_member_stamp_cache.py`

- `_MEMBER_EXCLUDE` erweitern um `.pytest_cache`, `.hypothesis`, `.ruff_cache`, `.mypy_cache`,
  `.tox`, `.nox`; `_member_ignored()` ignoriert zusaetzlich `.coverage` und `.coverage.*`.
- Beide Hashes (`members_stamp`, `expected_stamp`) nutzen `_member_ignored`, keine Signatur-
  aenderung. Neuer Stamp-Wert ist erwartet (jedes Fenster baut einmal neu), danach stabil.
- Tests: `members_stamp` zweier Kopien eines Mini-Plugin-Baums (pyproject + 1 Modul) ist gleich,
  wenn nur `.pytest_cache`/`.coverage`/`.ruff_cache` hinzukommen; verschieden bei
  Quellcode-Aenderung; `.coverage` und `.coverage.xyz` ignoriert; normale Datei `.coverage`-
  aehnlich (z. B. `coverage.py`) zaehlt weiterhin.
- Lauf: `cd ~/.hermes/hermes-agent && env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests/pm/test_member_stamp_cache.py -q`
  (falls dort kein pytest: `python3 -m pytest` mit Runtime-Overlay aus Umbau A benutzen und
  im Plan-Task-verify entsprechend setzen).
- Kein Benutzer-Doku-Aufwand; optional Changelog-Eintrag in hermes-agent nicht noetig
  (Source-Checkout).

## 5. Cleanup — alte Generationen

- Nach A+C: `pm/environments`-Pruning ueber den Weg aus Skill `hermes-env-maintenance`
  (Lease/Retention pruefen), behalten: selektierte Generation + eine Vorgaenger-Generation.
- Erwartung: 3,2 GB -> ~0,4 GB unter `~/.hermes/installs/33896eb758177f1b`.
- Smoke danach: `hermes --print-runtime-command` liefert existierenden Interpreter,
  `hermes --version`, `python -c "import code_intel"` in der Laufzeit-Env.

## 6. Verifikation (Ende-zu-Ende)

1. `env -u PYTHONPATH PYTHONPATH= bash -n .githooks/pre-commit scripts/run_runtime_suite.sh`
2. `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest
   tests/test_runtime_testtools.py tests/test_scripts_gates.py -q` (code_intel)
3. hermes-agent: pm-Testlauf (Task 4)
4. Nach C + Cleanup: `members_stamp` stabil gegen `.pytest_cache`-Schreiben im
   fts5_memory-dev-Repo (Stamp vorher/nachher gleich, `facts.json`-Stamp = `expected_stamp`)
5. Release-Suite-Pfad mit Overlay manuell: `HERMES_RUNTIME_OVERLAY=<overlay> bash scripts/run_runtime_suite.sh`
   -> 7053 passed/43 skipped; Beweis keine Mutation: pytest-Zaehlung in der selektierten Venv
   bleibt 0, Overlay enthaelt pytest.
6. Kein Code-Release/Deploy in diesem Umbau (kein VERSION-Bump) — reine Tooling-/Hook-Aenderung.

## 7. Risiken / Rollback

- Hook-Overlay: Risiko nur im Gate-Pfad (Release-Commit). Rollback = Revert der zwei Dateien;
  kein Zustand in der Venv betroffen.
- `pm/workspace.py`: aendert nur die Stamp-Eingabe; das schlimmste Fehlverhalten waere eine
  versaeumte Rotation bei Aenderungen an Cache-Dateien (genau gewollt). Rollback = Revert.
- Cleanup: nur nicht-selektierte Generationen loeschen; wenn `pm` eine Vorgaenger-Generation
  fuer Replay (`repair`) braucht, eine behalten und vorher Lease-Status pruefen.
- Neuer Stamp nach C fuehrt zu genau einem Rebuild (~30 s, 198 MB) beim naechsten Hermes-Aufruf.

## 8. Offene Punkte

- Ob `--print-runtime-command` selbst einen Sync ausloest, wurde nicht abschliessend geprueft;
  Umbau A umgeht den Aufruf im Suite-Skript ohnehin, wenn PY/SITE gesetzt sind.
- Pin-Wahl fuer `pytest-cov`/`pytest-xdist`/`hypothesis`: Vorschlag nennt die am 24.12.
  installierten Versionen; im Task kurz gegen `uv`-Aufloesung bestaetigen.
- Beobachten, ob andere Plugins ebenfalls Dev-Symlinks in enabled Profilen haben, die den
  Stamp treiben (nach C: `.pytest_cache` zaehlt nicht mehr, Quellcode weiter schon).
