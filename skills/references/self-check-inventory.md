# Gate-Inventar (ab 0.6.69)

Vor jedem Hunt in diesem Repo zuerst diese Liste abarbeiten: jede Zeile war schon einmal ein
Befund, und jede betrifft ein Skript, das Erfolg melden kann, ohne etwas zu pruefen. Ein
Gate, das nie fehlschlagen kann, ist P2 — unabhaengig davon, ob es heute stoert.

## Pre-Commit-Hook (`scripts/pre-commit-hook`)

| Check | Mechanismus der Falschmeldung | Pruefung |
|---|---|---|
| `check_coverage` | Ruft pytest **ohne** `--cov-fail-under`; `rc=1` heisst dort „Tests fehlgeschlagen“, wird aber als „messbar“ akzeptiert und danach nur die TOTAL-Zeile geparst | Mit rc=1 stubben: Gate muss rot werden |
| `run_tests` | `['all']` wird durch `CORE_TEST_FILES` (7 von 188 Dateien) ersetzt; Label und `!= ["all"]`-Zweig werden **nach** der Ersetzung geprueft ⇒ Label immer „alle Tests“, Voll-Zweig tot | bei `['all']` muss `pytest tests/` laufen |
| `check_secrets` | `blocking=True` nur fuer Private-Key und Certificate; `sk-`, `ghp_`, `AKIA`, DB-URL, JWT sind Warnungen | Token in eine Source-Datei stagen, Commit muss brechen |
| `only_docs` | Formel `not has_any(staged, '.py')`; der Hook selbst hat keine `.py`-Endung ⇒ Aenderungen an der Gate-Datei laufen als „nur Dokumentation“ ohne Ruff/Tests/Coverage | `determine_test_files(['scripts/pre-commit-hook'])` |
| `check_runtime_smoke` / `check_runtime_suite` | Env nur aus geerbtem `PYTHONPATH`; fehlt er, wird der Bootstrap-Python gemessen und als Laufzeit ausgegeben | aus einer Shell ohne `PYTHONPATH` starten |

## Diagnose-Skripte (`scripts/`)

| Skript | Mechanismus | Pruefung |
|---|---|---|
| `health_check.py::check_registry` | Fragt `get_tool_definitions(enabled_toolsets=...)`; deferrte Tools fehlen dort ⇒ „MISSING TOOLS“, exit 1 bei gesundem Plugin | `get_all_tool_names()` als Quelle |
| `health_check.py::check_lsp` | Fixture-Zeile hartkodiert (889) in einer kuerzeren Datei ⇒ immer 0 Treffer, verbucht als info | Position per AST/Symbol, 0 Treffer = Fehler |
| `version_check.py` | `None`-Quellen werden gefiltert; bleibt eine uebrig, ist das Ergebnis „konsistent“ mit rc=0 — auch mit `--quiet` | eine Quelle entfernen, rc muss != 0 sein |
| `validate_gate.py` | Allowlist wird nur ueber den Check-**Namen** geprueft ⇒ `security scan` ist dauerhaft freigestellt, auch fuer neue Funde | Allowlist an Detail/Fingerprint binden |
| `assert_audit.py` | 0 registrierte Tools ⇒ eager 0, keine Verletzung ⇒ „OK“, rc=0 | 0 Tools = Messung fehlgeschlagen = Exit != 0 |

## Regel fuer Fixes an diesen Stellen

1. **Rueckgabecodes auf Bedeutung pruefen**, nicht auf „0 oder 1“: Bei pytest ohne
   `--cov-fail-under` ist 1 ein Testfehler, bei `diff` ist 1 „Unterschiede“, bei
   ast-grep ist 1 „keine Treffer“.
2. **„nicht messbar“ ist != 0.** Fail-closed gilt auch fuer fehlende Quellen, leere
   Registrierungen und nicht bestimmbare Interpreter.
3. **Jeden Fix mit einem Test, der ohne ihn rot ist.** Fuer Gates heisst das: den
   Fehlerzustand herstellen (rc stubben, Quelle entfernen, Registry leeren) und pruefen,
   dass das Gate ihn meldet — nicht nur, dass der Gruen-Fall gruen bleibt.
