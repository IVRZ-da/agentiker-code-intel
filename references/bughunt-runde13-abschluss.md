# Bughunt Runde 13 — Abschluss

Datum: 2026-12-02
Version: 0.6.66 → **0.6.67**

## Ergebnis

Zwei offene INFO-Befunde aus Runde 12 gefixt. Dazu ein **P1, der während der Arbeit
auftrat und den Live-Betrieb lahmlegte** — der wichtigste Fund der Runde, weil er
nicht im Code stand, sondern in der Laufzeitumgebung.

| ID | Sev | Titel | Status |
|---|---|---|---|
| R12-08 | INFO | negative `line`/`limit` galten als „ganze Datei" | **gefixt** |
| R12-09 | INFO | Cache-Datei wurde pro Turn neu geschrieben (mtime-Bump) | **gefixt** |
| R12-10 | **P1** | aktive Plugin-Env ohne tree-sitter → alle AST-Ops tot | **Symptom behoben, Root Cause offen** |

## R12-08 — negative Werte

`code_git op=git_blame` mit `line=-3` fiel in den `else`-Zweig und lieferte
stillschweigend das ganze File (33 Einträge, 5686 B). `limit=-1` schnitt nur das
letzte Element ab (33 Einträge), `limit=0` lieferte 0. Kein Fehler, kein Hinweis.

Fix in `tools/blame.py`: `line < 0` und `limit < 0` liefern `fmt_err` mit dem
gültigen Bereich. Die Prüfung sitzt **vor** `_find_git_root()` — fail-fast, damit
ungültige Eingaben kein Repo brauchen (und ohne Repo testbar sind).

## R12-09 — mtime-Bump pro Turn

`persist_symbol_cache()` rief `atomic_write_json()` **immer** auf. Der Hook
`on_session_end` feuert laut Host pro Turn — die Cache-Datei bekam also pro Turn
eine neue mtime bei identischem Inhalt. Folgen: Watcher und Backup-Tools sehen
dauernd Änderungen, und `_evict_old_cache_files()` (LRU über mtime) hält eine
unveränderte Datei für frisch.

Fix in `tools/base.py`: `_has_same_payload()` lädt die bestehende Datei und
vergleicht sie als dict (reihenfolgeunabhängig) gegen die neue Nutzlast. Bei
Gleichheit kein Schreiben; `total` zählt die Einträge weiter als gespeichert.
Kaputte oder fehlende Dateien gelten als „anders" und werden überschrieben.

## R12-10 (P1) — „Tree-sitter not available" im Live-Betrieb

**Befund:** Mitten in der Runde antwortete `code_search op=overview` mit
`Tree-sitter not available`. Das trifft alle AST-Ops (`code_search`, `code_symbols`,
`code_review`, Teile von `code_edit`) — das Kernversprechen des Plugins.

**Messung:**

```
/home/jo/.hermes/installs/<env>/venv/bin/python3  ->  ModuleNotFoundError: tree_sitter
/home/jo/.hermes/hermes-agent/venv/bin/python3     ->  ok beide
venv/bin/python3 Symlink-mtime: 2026-12-02 15:15
```

Die **aktive** Runtime-Env des Plugins hatte die AST-Pakete nicht, die
Entwicklungs-venv schon. Das Deploy-Modell (Repository vs. Laufzeit-Env) ist
auseinandergelaufen — genau der Fall, den der Hinweistext im Fehler selbst nennt.

**Sofortmaßnahme:** `uv pip install --python <aktive venv>` mit tree-sitter,
ast-grep-py und den sechs Grammatiken. Import verifiziert, `code_search` liefert
wieder Symbole (kein Gateway-Neustart nötig, der Import ist lazy).

**Was NICHT die Ursache ist:** Die Pins in `pyproject.toml`
(`tree-sitter==0.26.1`, `ast-grep-py==0.51.1`) existieren und sind installierbar
(`uv pip install --dry-run` löst beide auf). Die Deklaration ist also korrekt —
gebaut wurde die Env trotzdem ohne sie.

**Root Cause offen:** Unbekannt ist, wer um 15:15 die Env neu angelegt hat
(Kandidaten: `hermes plugins validate` im Validate-Gate, ein Plugin-Reload des
Gateways, `hermes pm repair`) und warum `dependencies` dabei nicht installiert
wurden. Belegbar ist nur das Ergebnis, nicht der Weg. **Deshalb bleibt das ein
P1 mit offener Ursache** — solange sie nicht geklärt ist, kann derselbe Ausfall
beim nächsten Rebuild wieder auftreten.

**Empfehlung für den nächsten Schritt:** Beim Plugin-Start einmalig prüfen, ob
`tree_sitter` und `ast_grep_py` importierbar sind, und das Ergebnis als Warnung
ins Log schreiben (nicht selbst nachinstallieren — das gehört nicht in einen
Tool-Aufruf). Der Fehlertext nennt bereits den Reparaturbefehl.

## R12-11 (P2) — Coverage-Gate meldet reproduzierbar falsche 73 %

Der Commit brach zweimal ab: `❌ Coverage (≥90%)... 73 %`. Die Suite liefert
90,62 %. Nachgemessen mit exakt den Hook-Argumenten: **91 %**. Also reproduzierbar
und umgebungsabhängig, nicht Last.

**Ursache:** `check_coverage()` rief `run_cmd(args, timeout=300)` **ohne `env`**
auf. `run_cmd` reicht `env` an `subprocess.run` durch; ohne das Argument erbt
pytest das `PYTHONPATH` der aufrufenden Shell. Hier zeigt es auf ein
Python-**3.14**-venv:

```
PYTHONPATH=/home/jo/.hermes/installs/<env>/venv/lib/python3.14/site-packages
```

Das Plugin läuft unter 3.13. Die tree-sitter-Extensions aus dem 3.14-venv sind
nicht ladbar, die AST-Tests fallen weg — 73 % statt 91 %. Der Docstring von
`run_cmd` beschreibt genau diesen Fehler; Runde 5 hatte ihn in `run_tests`
gefixt, `check_coverage` blieb außen vor.

**Fix:** dasselbe `env` wie in `run_tests` (`PYTHONPATH=~/.hermes/plugins`).

**Was zuerst vermutet und verworfen wurde:** (a) `--timeout=60` schieße den
30-s-Concurrency-Test ab — `pytest-timeout` ist in dieser Env gar nicht
installiert, die Zeile kam nie zur Anwendung; (b) Parallellast durch eigene
Suite-Läufe — die Prozessliste zeigt keine fremden Läufe während des Commits;
(c) unterschiedlicher Interpreter — `VENV_PYTHON` ist derselbe wie in der
Handmessung. Erst der `echo $PYTHONPATH` hat es geklärt.

**Lehre:** Wenn ein Gate und eine Handmessung bei identischem Kommando
verschiedene Zahlen liefern, liegt es fast immer an der **Umgebung**, die der
Wrapper setzt oder eben nicht weiterreicht — nicht an Flakiness.

Nebenbefund: Der Docstring von `check_coverage()` sagt „Non-blocking", die
Funktion gibt aber `False` zurück und blockiert den Commit. Kommentar veraltet,
Verhalten richtig — fail-closed ist gewollt.

## Verifikation

```
pytest tests -q --cov --cov-fail-under=90
→ 4119 passed, 41 skipped, 4 warnings, Coverage 90.62 %, exit 0 (129 s)
ruff check namespaces.py tools/ lsp/ tests/ scripts/ → All checks passed
tests/test_r13_fixes.py → 7 passed
```

Sieben neue Tests, **keine** bestehende Erwartung musste angepasst werden —
anders als in Runde 12, wo sieben Tests bewusst geändertes Verhalten
beschrieben. Ein Fix in der Parametervalidierung bricht nichts; ein Fix im
Vertrag zwischen Dispatcher und Handler bricht die Erwartungen der Aufrufer.

## Lehren

1. **Der Live-Zustand ist ein eigener Prüfpunkt.** Ein grüner Testlauf in der
   Entwicklungs-venv beweist nichts über die Env, in der das Plugin tatsächlich
   läuft. Nach jedem Rebuild gegen die *aktive* Runtime-venv prüfen.
2. **Nach `uv pip install` ohne Pin die Version notieren.** Die reparierte Env
   hat jetzt tree-sitter 0.27.0 statt der gepinnten 0.26.1 — funktioniert, weicht
   aber vom Manifest ab. Beim nächsten sauberen Install zieht der Pin wieder.
3. **„INFO" heißt nicht harmlos.** Beide Runde-13-Befunde waren INFO und beide
   hatten echte Folgen (stille Fehlbedienung, Schreiblast pro Turn).
