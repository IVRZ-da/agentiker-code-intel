# Tiefenanalyse: Hermes-Env-Verwaltung (Runde 15)

Datum: 2026-12-02

## Die Kette in einem Satz

Ein Plugin-Build scheitert, weil in der Ziel-Env **kein setuptools** liegt; Hermes
wiederholt den Bau, jede Wiederholung ist eine neue Env à 959 MB; die Env bleibt
unvollständig, und weil `python_dependencies` nie automatisch installiert werden,
fehlt dort dauerhaft tree-sitter — bis ein Tool aufgerufen wird und
„Tree-sitter not available" meldet.

## Messwerte

### Env-Bestand

```
/home/jo/.hermes/installs/33896eb758177f1b/environments
  50 Envs, alle mit .lease-managed, alle mit venv
  11 GB belegt (959 MB pro Env)
  heute gebaut: 39      vor heute: 11
  Neubauten im Minutentakt: 16:39, 16:42, 16:43, 16:43, 16:44, 16:44
  .leases/ je Env: meist 0
```

Der Schwung entstand beim `hermes status --full` (16:41): Der Update-Lauf baut pro
Versuch eine Env, der Versuch scheitert, der nächste startet mit neuer ID.

### Prozess ↔ Env

```
Gateway:  python3 -I -  "gateway run"   <- PID 3960970
          Eltern: systemd --user (PID 1071), darüber systemd --system
          exe: ~/.hermes/tools/python-3.14.9+…/bin/python3
Meine Shell (Kind des Gateway):  PYTHONPATH=…/environments/f7021eda…/venv/lib/python3.14/site-packages
Eine weitere Hermes-Shell (dash): PYTHONPATH=…/hermes-agent:…/environments/b493e49d…/venv/lib/python3.14/site-packages
```

Zwei verschiedene Envs in zwei Shells, beide mit tree_sitter. Die „aktive" Env ist
also **nicht pro Host eindeutig**, sondern pro Prozess/Session.

`hermes-gateway.service` existiert nicht — der Gateway läuft als
**systemd-User-Unit**. Ein `systemctl status hermes-gateway` (System-Ebene) findet
deshalb nichts.

### Der Build-Fehler

```
Building agentiker-bughunt-plugin @ …/plugin-sources/bughunt-0582eaf8191cb9bb
error: Failed to build … cause: ModuleNotFoundError: No module named 'setuptools.backends'
hint:  … depends on setuptools.backends, but doesn't declare it as a build dependency
```

Gegenprobe in der Gateway-Env:

```
…/environments/f7021eda…/venv/bin/python3 -c "import setuptools"
→ ModuleNotFoundError: No module named 'setuptools'
```

**Damit ist die Ursache eindeutig:** Der Plugin-Build läuft ohne
Build-Isolation gegen eine Env, in der setuptools **komplett fehlt**. Moderne venvs
bringen es nicht mehr mit, weil weder `pip` noch `uv` es zwingend installieren.

`code_intel` deklariert korrekt `requires = ["setuptools>=68.0"]` mit
`build_meta:__legacy__` — es ist **nicht** betroffen. Der Fehler trifft
`agentiker-bughunt-plugin@0.3.0`, das den neuen Backend-Pfad
(`setuptools.backends._legacy:_Backend`) nutzt und eine setuptools-Version im
Ziel-Env voraussetzt, die dort nicht existiert.

## Warum „Hook auf 3.14 umstellen" die falsche Antwort ist

1. Die „aktive" Env ist prozessabhängig (zwei Shells, zwei Envs). Ein fester
   Default wäre in der jeweils anderen Session falsch.
2. Envs sind flüchtig: 39 Bauten heute. Ein blockierender Check gegen eine
   flüchtige Umgebung blockiert zufällig.
3. Es behandelt das Symptom. R12-10 entstand, weil der Build scheitert — nicht,
   weil der Hook die falsche Version testet.

## Die offizielle Quelle, die ich gesucht habe

```
hermes --print-runtime-command
→ ["/home/jo/.hermes/tools/python-3.14.9+20261021-linux-x64/bin/python3", "-I", "-c",
   "import os, sys, runpy; … sys.path.insert(0, '/home/jo/.hermes/hermes-agent'); …"]
```

Das ist der Bootstrap, mit dem Hermes startet: Interpreter + argv, maschinenlesbar.
Kein `/proc`-Hack, kein Raten. Was er **nicht** liefert: die site-packages der Env —
die stehen im `PYTHONPATH`, den Hermes an Tool-Shells gibt.

## Empfehlung

**Für den Pre-Commit-Hook: zwei Quellen kombinieren, keine fest verdrahten.**

```python
def runtime_interpreter() -> str | None:
    """Laufzeit-Interpreter aus der offiziellen Quelle (hermes --print-runtime-command)."""
    r = run_cmd(["hermes", "--print-runtime-command"], timeout=30)
    if r.returncode == 0:
        try:
            argv = json.loads(r.stdout)
            if isinstance(argv, list) and argv:
                return argv[0]
        except ValueError:
            pass
    return None

def runtime_site_packages() -> str | None:
    """site-packages, die Hermes Tool-Shells mitgibt (PYTHONPATH der Shell)."""
    for entry in (os.environ.get("PYTHONPATH") or "").split(os.pathsep):
        if "/venv/lib/python3." in entry and entry.rstrip("/").endswith("site-packages"):
            return entry.rstrip("/")
    return None
```

**Stufe 1 — Smoke (jeder Commit, ~2 s, nur Warnung).** Im Runtime-Interpreter mit
der Runtime-site-packages: `import code_intel`, `import tree_sitter, ast_grep_py`,
die sechs Grammatiken, ein `code_symbols` auf einer Fixture. Fehlt etwas → gelbe
Warnung mit Reparaturbefehl. **Kein Block**: ein kaputter Env-Build ist kein
Codefehler.

**Stufe 2 — volle Suite (nur bei Release, blockierend).** Neues Skript
`scripts/run_runtime_suite.sh` (108 s gemessen), aufgerufen nur wenn `VERSION` in
den staged Files ist. Fehlt pytest dort, blockiert der Release mit klarer Meldung
und Reparaturbefehl — genau die Erinnerung, die R12-10 verhindert hätte.

Aufwand: Stufe 1 ~30 Min inkl. Tests, Stufe 2 ~20 Min.

**Für die Wurzel (außerhalb dieses Plugins):**

1. `setuptools` in die Runtime-Env — oder den Plugin-Build mit
   Build-Isolation laufen lassen. Ohne das scheitert **jeder** künftige Env-Bau
   an `agentiker-bughunt`.
2. `hermes pm gc` prüfen: 11 GB, 50 Envs, 39 davon heute. Die Retention für
   Environments ist offenbar unbegrenzt.
3. `python_dependencies` nach jedem Env-Bau nachziehen — das Feld wird
   dokumentiert nie automatisch installiert.

## Was ich bewusst nicht getan habe

- Kein `hermes pm gc` ausgeführt (löscht Store-Einträge, 11 GB — gehört
  freigegeben).
- Keinen der fünf Env-Neubauten untersucht, ob sie inhaltsgleich sind (nur Größe
  und mtime verglichen).
- Die Retention-Logik im Hermes-Code nicht gelesen.
