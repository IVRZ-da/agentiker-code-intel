# Runde 16: Laufzeit-Check im Hook + pm gc-Befund

Datum: 2026-12-02
Version: 0.6.69

## 1. `hermes pm gc` räumt Environments NICHT auf

Freigegeben und ausgeführt. Ergebnis:

```
hermes pm gc
→ removing npm-12.2.2-linux-x64
→ gc: removed 1, kept 10; removed 0 dependency generations,
  0 PM runtime generations, 2 install state dir(s) of deleted checkouts
```

**Die Environments blieben unberührt.** Vorher 54 Envs / 12 GB, nachher **56 Envs
/ 12 GB** — gewachsen, während die Analyse lief. `pm gc` kennt nur den Store
(`remove store entries nothing references`), nicht `environments/`.

Zustand nach gc:

```
56 Envs, 12 GB, alle .lease-managed
  mit Lease:                       10   (geschuetzt)
  ohne Lease, tree_sitter laedt:   46
  ohne Lease, kaputt:               0
```

Es gibt derzeit **keine Retention für Environments**. Die 46 unleasten Envs
belegen den Großteil der 12 GB. Löschen wäre möglich (Leases markieren die
aktiven), aber die Referenzen von Hermes auf einzelne Env-IDs sind nicht
dokumentiert — das bleibt eine Entscheidung mit Risiko, keine Aufräumaktion.

## 2. Pre-Commit-Hook: zwei neue Checks

### Check 14 — Laufzeit-Smoke (Warnung, nicht blockierend)

Fragt die **offizielle Quelle** nach dem Interpreter:

```
hermes --print-runtime-command
→ ["…/tools/python-3.14.9+…/bin/python3", "-I", "-c", "…"]
```

Der Bootstrap-Python kennt die Env-Pakete nicht; die site-packages kommen aus dem
`PYTHONPATH`, den Hermes an Tool-Shells gibt (genau der Wert, der R12-11
verursacht hat — hier ist er die Quelle). Dann:

```
import code_intel, tree_sitter, ast_grep_py
+ tree_sitter_{python,typescript,javascript,go,rust,java}
```

Fehlt etwas, kommt eine gelbe Warnung **mit Reparaturbefehl**. Kein Block: ein
kaputter Env-Build ist kein Codefehler und darf einen Fix nicht aufhalten — aber
er muss sichtbar sein, bevor ein Tool live ausfällt.

Bewusst **kein** fest verdrahteter Pfad: Die aktive Env ist prozessabhängig (meine
Shell trug `f7021eda`, eine andere Hermes-Shell `b493e49d`). Ein Default wäre in
der jeweils anderen Session falsch.

### Check 15 — Release-Suite in der Laufzeit-Env (blockierend)

Nur wenn `VERSION` gestaged ist. Ruft `scripts/run_runtime_suite.sh`, das den
Interpreter über dieselbe Quelle holt und die **volle Suite unter der
Laufzeit-Version** fährt — der Beweis, der bei R12-10 fehlte.

## 3. Befund R14-02 (P2) — kaputtes pylsp, nicht Flakiness

Der erste Lauf der Release-Suite (3.14) meldete **2 failed**, mit gesetztem
`PYTHONPATH` 28, seriell 30. Jede dieser Zahlen war ein Messartefakt derselben
Ursache:

```
Starting LSP server: /home/jo/.local/bin/pylsp
File "~/.local/lib/python3.14/site-packages/pylsp/__init__.py", line 6
import pluggy -> ModuleNotFoundError: No module named 'pluggy'
LSP server exited during startup (rc=1)
```

Der User-Install von pylsp ist unvollstaendig: sein `site-packages` enthaelt
pylsp, aber nicht `pluggy`. Jeder LSP-Test, der einen Server braucht, fiel damit
aus — je nach Worker-Verteilung 2 bis 30 Stueck. Die Fehlermeldung stand die
ganze Zeit im Log; ich habe zuerst an xdist, `-n0` und `PYTHONPATH` geglaubt.

Fix: `uv pip install --python <tools-python> --target ~/.local/lib/python3.14/site-packages pluggy`.
Danach steht pylsp auch mit `env -i`, und die Release-Suite ist gruen:

```
4133 passed, 41 skipped, 5 warnings in 109.41s
```

`test_apply_child_limits_sets_both_limits` bleibt unabhaengig davon gefixt: sein
Subprozess erbte die vom pytest-Prozess gesenkten rlimits, dann kann `setrlimit`
nicht mehr erhoehen. Das ist echte Test-Kopplung.

`test_idempotent_no_second_install` ist mit dem pylsp-Fix ebenfalls gruen; der
Modul-State-Verdacht bleibt unbelegt und wird nicht weiter verfolgt.

**Was ich falsch gemacht habe:** Ich habe drei Hypothesen nacheinander „geprueft"
(PYTHONPATH, `-n0`, Interpreter), ohne die Fehlermeldung selbst zu lesen — sie
stand in jedem Lauf im Klartext. Erst `--tb=line` auf einen einzelnen Test hat
sie sichtbar gemacht.

**Was trotzdem gilt:** `-n0` ist kein Ersatz fuer fehlende Isolation. Der
serielle Lauf war nur *zufaellig* schlechter, weil er alle 30 pylsp-Fehler in
einem Prozess sammelt. Unabhaengig davon ist die Suite auf `--dist loadfile`
ausgelegt.

**Nebenbefund:** Bei `-n0` meldet pytest zusaetzlich `105 deselected` — der
`-m 'not integration'`-Filter aus den Addopts greift dort anders als im
xdist-Lauf.

## 4. Was jetzt anders ist

| Situation | Vorher | Jetzt |
|---|---|---|
| Env ohne tree-sitter | fällt erst auf, wenn `code_search` live stirbt | gelbe Warnung bei jedem Commit |
| Plugin läuft nicht unter der Runtime-Version | nie geprüft | blockierend beim Release |
| Interpreter-Ermittlung | fester Pfad (3.13) | `hermes --print-runtime-command` |

## 5. Offen

- Environments aufräumen: 46 unleaste Envs, ~10 GB. Kein offizielles Werkzeug.
- `setuptools` in der Runtime-Env fehlt weiterhin → Plugin-Builds scheitern,
  `agentiker-bughunt@0.3.0` betroffen. Das ist die Wurzel von R12-10.
- `test_lsp_limits` / `test_auto_install` prozessisolieren (R14-02).
