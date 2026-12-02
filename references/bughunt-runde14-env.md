# Bughunt Runde 14 — Env-Rebuild und der flaky Concurrency-Test

Datum: 2026-12-02

## R12-10 (P1) — Root Cause geklärt: Versionswechsel, kein Plugin-Bug

Die Frage aus Runde 13 war: *wer* hat die Runtime-Env ohne tree-sitter gebaut?
Antwort: **niemand hat etwas kaputt gemacht — Hermes läuft seit einem Wechsel
unter Python 3.14, und die optionalen Plugin-Pakete wurden dort nie installiert.**

### Beweise

```
f7021eda…  (die Env aus dem Fehlertext)   Python 3.14.9   <- Runtime
  workspace/ enthält: acp_adapter, agent, batch_runner.py, cli.py, cron, gateway
  .lease-managed, .leases/ (mtime 15:32/15:36)
6fb9a396…  (packages-Env aus facts.json)  Python 3.14.9   Extras: acp, all, web, …
hermes-agent/venv (Dev + Pre-Commit)      Python 3.13.5
```

Die `workspace/` von `f7021eda…` enthält den **Hermes-Quellcode** (`gateway`, `cron`,
`agent`, `cli.py`) — das ist die Laufzeitumgebung von Hermes selbst, keine
Plugin-Env. Zwei laufende Prozesse verweisen auf sie. `facts.json` (zuletzt 15:40)
notiert als Paket-Env die `6fb9a396…` mit den Extras.

`tree_sitter` fehlte in `f7021eda…`, vorhanden war es nur in der 3.13-Dev-venv.
Genau das erzeugte „Tree-sitter not available" — bei laufendem Gateway, weil der
Import lazy beim Tool-Aufruf passiert.

### Warum fehlten die Pakete

`plugin.yaml` sagt es selbst über `python_dependencies`:

> „dieses Feld wird von Hermes validiert und angezeigt, **nie automatisch
> installiert**"

Nach einem Python-Versionswechsel (3.13 → 3.14) baut Hermes eine neue Runtime-Env;
sie enthält die Hermes-Extras, aber nicht die Plugin-Pakete. Die `dependencies` in
`pyproject.toml` sind korrekt und würden bei `uv pip install -e .` greifen — nur
macht das niemand automatisch.

**Kein Bug im Plugin, kein Bug im Manifest.** Eine Migrationslücke, die bei jedem
Versionswechsel wieder auftritt.

### Vorbeugend

Der Fehlertext ist bereits gut (er nennt den exakten `uv pip install`-Befehl mit
allen acht Paketen). Was fehlt, ist die Warnung **beim Start**: ein einmaliger
`import tree_sitter, ast_grep_py` im `register()` und eine Log-Zeile, wenn es
fehlt. Nicht selbst nachinstallieren — ein Tool-Aufruf darf keine Pakete
installieren.

### Befund R14-01 (P2) — Test- und Laufzeitversion driften

Der Pre-Commit-Hook testet unter **3.13** (`VENV_PYTHON` →
`~/.hermes/hermes-agent/venv`), das Plugin läuft unter **3.14**. Ein grüner
Testlauf beweist damit nicht, dass das Plugin in seiner Laufzeitumgebung läuft.

Gegentest (neu): Suite unter 3.14 gestartet, nachdem `pytest`, `pytest-cov`,
`pytest-xdist` und `hypothesis` in die Runtime-Env installiert wurden.

```
3.14: 4118 passed, 41 skipped, 1 failed  (Metatest, Regex zu eng — s. u.)
3.13: 4119 passed, 41 skipped            (Coverage 90.62 %)
```

Ergebnis: **Das Plugin ist 3.14-kompatibel.** Der eine Fehler war
`test_r10_p3_hygiene.py::test_coverage_gate_has_reserve`, ein Metatest auf den
Hook-Quelltext: sein Regex suchte `r = run_cmd\(args, timeout=(\d+)\)` und traf
nach dem R12-11-Fix nicht mehr. Beim Reparieren fiel auf, dass ein lockerer Regex
(`[,)]`) stattdessen den `run_tests`-Aufruf mit `timeout=120` gefunden hätte —
der Test wäre grün geworden, ohne das zu prüfen, was er prüfen soll. Jetzt bindet
`env=cov_env` den Treffer eindeutig und prüft beide Zusagen (Reserve ≥ 300 s und
env-Weitergabe).

**Option, nicht geändert:** `VENV_PYTHON` respektiert `HERMES_PYTHON`. Mit
`HERMES_PYTHON=<runtime-venv>/bin/python3` testet der Hook in der Laufzeitversion.
Das habe ich **nicht** zum Default gemacht — die Runtime-Env ist lease-verwaltet
und kann jederzeit neu gebaut werden (dann fehlt pytest wieder). Wer es will, setzt
die Variable.

## R12-12 (P3) — Der 30-Sekunden-Test war nie ein Timeout-Problem

`test_symbol_cache_survives_concurrent_clear_and_invalidate` brauchte isoliert
**30,24 s** und riss unter xdist-Last das Limit.

Ursache, im Test selbst:

```python
threads = [churn, wipe, invalidate]
for t in threads: t.start()
for t in threads[:2]:        # churn, wipe
    t.join(timeout=30)       # churn laeuft bis `stop` — das kommt erst DANACH
stop.set()
```

`churn` läuft, bis `stop` gesetzt wird. Der Join wartete also **immer** das volle
Timeout, per Konstruktion. R11-13 hatte den Wert von 10 auf 30 s erhöht und damit
das Symptom verlängert, nicht die Ursache behoben.

Fix: erst `wipe` joinen (terminiert), dann `stop.set()`, dann `churn` und
`invalidate`. Gemessen: **0,05 s statt 30,24 s** (600×), Datei unter xdist
16 passed in 3,65 s, keine Abschwächung (kein skip, kein xfail, dieselben
Assertions).

## Lehren

1. **Bei „Paket fehlt" zuerst die Python-Version prüfen.** Ein Modul, das in der
   Dev-venv importierbar ist und in der Runtime-Env nicht, ist meist ein
   Versions-, kein Installationsproblem.
2. **Ein Test, der ein Timeout „braucht", hat einen Bug.** 30 s Laufzeit für
   Threads, die in Millisekunden fertig sind, ist ein Hinweis auf einen Join in
   der falschen Reihenfolge — nicht auf einen zu kleinen Timeout.
3. **Metatests mit Regex auf Quelltext sind zerbrechlich.** Sie brechen bei jeder
   Signaturänderung und können — bei zu lockerem Muster — grün werden, ohne zu
   prüfen, was sie prüfen sollen. Beim Anpassen beide Richtungen bedenken.
4. **Testversion ≠ Laufzeitversion ist ein blinder Fleck.** Einmal pro Release
   die Suite in der Runtime-Env laufen lassen.
