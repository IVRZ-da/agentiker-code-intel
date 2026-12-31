# Code-Intel Plugin — Releases, Vertraege, Betrieb (ab v0.4)

> Ausgelagert aus `skills/SKILL.md` (t6, 0.6.176). Release-Tabellen,
> Tool-Übersichten, Fehlerklassen, Release-Gates, ast-grep-/LSP-Vertraege,
> Grenzen des Plugins, bughunt-Dispatcher, Adoption 0.6.168.

## v0.4.0 — LSP 3.18, Git-Tools & Custom-Tools (2026-06-21)

**Version:** 0.4.0 | **Tools:** 57 (+14 seit v0.3.1) | **Tests:** 1307

**6 neue LSP 3.18 Methoden** in `lsp/bridge.py` (22 gesamt) + **6 Bridge-Methoden**:

| LSP 3.18 Tool | Bridge-Methode | Domain |
|---------------|----------------|--------|
| `code_completion` | `_text_document_completion()` | Autovervollständigung |
| `code_code_lens` | `_text_document_code_lens()` | Code Lenses (Run, Debug, etc.) |
| `code_folding_range` | `_text_document_folding_range()` | Code-Faltung |
| `code_selection_range` | `_text_document_selection_range()` | Selektionsbereiche |
| `code_linked_editing` | `_text_document_linked_editing()` | Gekoppeltes Editieren (CSS-Klassen, JSX-Tags) |
| `code_prepare_rename` | `_text_document_prepare_rename()` | Prepare-Rename mit Default-Verhalten |

**4 neue Git-Tools** in `tools/git.py`:

| Tool | Funktion |
|------|----------|
| `code_todo_finder` | Findet TODO/FIXME/HACK/TEMP-Kommentare im Codebase |
| `code_merge_conflict_finder` | Findet Merge-Konflikte (`<<<<<<<`, `=======`, `>>>>>>>`) |
| `code_git_log_symbol` | Git-Log für ein bestimmtes Symbol (Autor, Datum, Message) |
| `code_git_diff_file` | Git-Diff zwischen aktuellen Änderungen und HEAD für eine Datei |

**4 neue Custom-Tools** in `tools/custom.py`:

| Tool | Funktion |
|------|----------|
| `code_diagram_symbol` | Generiert ASCII/Mermaid-Diagramm für eine Funktion oder Klasse |
| `code_explain` | Erklärt Code-Abschnitt als natürlicher Text (Kontext-optimiert) |
| `code_docstring_generate` | Generiert/fügt Docstrings zu undokumentierten Funktionen |
| `code_dependency_risk` | Bewertet Abhängigkeitsrisiken (zirkuläre Imports, Breite, Tiefe) |

### Profile-Counts (v0.4.0)

| Profil | Tools | Enthaltene Tool-Typen |
|--------|-------|----------------------|
| **all** | 57 | Core + Search + LSP + Git + Custom + Analysis + Style |
| **core** | 16 | AST-Basis-Tools: symbols, search, definition, references, diagnostics, hover, signatures, type_definition, document_symbols, workspace_symbols, inline_hints, implementations, callers, callees, highlight, format |
| **search** | 10 | search, search_by_error, workspace_symbols, workspace_summary, unused_finder, duplicates, hot_paths, cycle_detector, metrics, todo_finder |
| **lsp** | 22 | 16 LSP-Standard + 6 LSP 3.18 (completion, code_lens, folding_range, selection_range, linked_editing, prepare_rename) |

### Tool-Übersicht nach Kategorie

| Kategorie | Tools | Dateien |
|-----------|-------|---------|
| **AST Core** | 16 | `code_tools.py`, `tools/analysis.py` |
| **LSP Standard** | 16 | `lsp/tools.py` |
| **LSP 3.18** | 6 | `lsp/tools_318.py` |
| **Search** | 10 | `tools/search.py` |
| **Git** | 4 | `tools/git.py` |
| **Custom** | 4 | `tools/custom.py` |
| **Style/Format** | 1 | `tools/style.py` |
| **Gesamt** | **57** | |

## Fehlerklassen, die ein Vertrags-Test finden muss

Drei Klassen sind zentral nicht abzufangen und deshalb Test-Sache:

1. **`status: ok` neben `error`-Feld.** `_ensure_status` laesst einen gesetzten `status`
   stehen (ein Handler darf sich selbst einordnen), also faengt nur ein Metatest die Klasse:
   jeden Op mit einer Eingabe rufen, die scheitern muss, und `ok` + `error` verbieten
   (`tests/test_r18_status_contract.py`). Quelle des Falls war `fmt_ok({"error": …})` im
   `overview`-Extraktor — dort gehoert `fmt_err` hin.
2. **Host-Metadaten als Nutzer-Argumente.** Der Host mischt `conversation_id`, `session_id`,
   `task_id`, `user_task` in jede Anfrage. Jede Stelle, die Argumente auflistet oder
   Beispiele baut, muss `_CONTEXT_FIELDS` filtern — sonst steht die Session-ID im Fehlertext
   und der eigentliche Fehler faellt weg.
3. **Treffer ohne Signal.** Der Auto-Scan (`bughunt`-Preset) wertet Test-Fixtures,
   `.hypothesis/constants/` und Doku als Befunde; auf diesem Repo waren es 112 Treffer ohne
   einen echten. Vor jeder Triage nach Pfad gruppieren und `tests/`, `.hypothesis/`,
   `.venv/` in einem Rutsch auf `false_positive` setzen, statt einzeln zu pruefen.

## Release-Gates: was den Commit wirklich blockt

Der Hook entscheidet am Ende ueber den Commit. Vier Stellen, die man erst nach 3–5 Minuten
Laufzeit sieht:

1. **Die Runtime-Suite braucht pytest IN DER ENV-VENV.** `scripts/run_runtime_suite.sh`
   startet pytest im aktiven Runtime-Interpreter (ermittelt aus der `/proc`-Kette der
   Elternprozesse). Fehlt dort pytest, endet der Hook mit
   `❌ Release-Suite fehlgeschlagen (exit 3)` samt Reparaturhinweis. Fix ist additiv, kein
   `hermes pm repair` noetig:
   ```bash
   uv pip install --python <env>/venv/bin/python3 pytest pytest-cov pytest-xdist
   <env>/venv/bin/python3 -c "import pytest, xdist"
   ```
   Gegenprobe ohne Hook: `bash scripts/run_runtime_suite.sh` (2–3 Min, 4200+ Tests). Merkmal:
   die Env-Python-Version (z.B. 3.14) darf von der Dev-venv (3.13) abweichen — beide Laeufe
   muessen gruen sein.

2. **`scripts/pre-commit-hook` hat keine `.py`-Endung.** Ruff ueberspringt sie still
   („No files found“), der Hook selbst war damit ungelintet. Nur ueber stdin linten:
   ```bash
   python3 -m ruff check --select F,E,W --ignore E501,F403,F405 --no-cache \
     --stdin-filename scripts/pre-commit-hook.py - < scripts/pre-commit-hook
   ```
   Dabei `--output-format concise` setzen: im Default-Format steht die Regel (`F821 …`) in
   einer eigenen Zeile und der Pfad nur in `--> datei:zeile`; ein Filter auf den Pfad druckt
   dann die nackte Fundstelle ohne Regel und ohne Meldung.

3. **`MODULE_TEST_MAP` entscheidet, ob ueberhaupt Tests laufen.** Fehlt der Eintrag fuer ein
   geaendertes Modul, meldet der Hook `Keine Code-Änderungen — Tests übersprungen` (das
   Coverage-Gate faengt es nur ab, weil es danach die volle Suite faehrt). Beim Anlegen einer
   Testdatei den Eintrag mitpflegen und vorhandene Eintraege erweitern statt zu duplizieren —
   ein doppelter Dict-Key ist Ruff **F601** und der letzte gewinnt still.

4. **Secret-Scan blockt in JEDER Datei, auch in Tests.** Wer `sk-…`, `ghp_…`, `AKIA…`, JWT
   oder PEM als Literal in eine Testdatei schreibt, kann diese Datei nicht mehr committen.
   Die Ausnahme fuer Test-/Fixture-Pfade gilt nur fuer die *nicht* blockierenden Muster —
   nicht aufweichen (ein echter Key im Test ist ein echter Fund), sondern das Literal zur
   Laufzeit bauen: `key = "sk-" + "abcdefghijklmnopqrstuvwxyz012345"`. Gegenprobe ueber die
   Muster-Liste des Hooks (`SECRET_PATTERNS`) gegen den Dateitext, Trefferzahl muss 0 sein.

**Verschaerfte Parser brechen die Test-Fixtures, nicht den Code.** Wird ein Parser strenger
(z.B. `git log -L`-Header nur noch als 40-Zeichen-Hash akzeptieren, damit Patch-Zeilen nicht
als Commits zaehlen), im SELBEN Commit die handgebauten Fixtures suchen und auf realistische
Ausgabe umstellen: `search_files(pattern='<format-marker>', path='tests/')`. Kurz-Hashes wie
`abc123|…` in Mocks fallen sonst erst im 170-s-Hook auf, verteilt ueber mehrere Dateien.

**Shell-Guard:** `python3 <script>.py | tail` oder ein `python3 -c` mit Source-Pfad im
Kommando wird als „Source-Datei per Shell lesen“ geblockt — auch fuer eigene Probe-Skripte
aus `~/.hermes/cache/scratch/`. `CODE_INTEL_GREP_GUARD=0` im Shell-Aufruf hilft nicht (der
Guard prueft im Gateway-Prozess). Ausgabe umleiten (`... > /tmp/out.txt 2>&1`) und mit
`read_file` lesen; Probe-Skripte als Datei starten, nicht inline.

## Reference Files

| Referenz | Inhalt |
|----------|--------|
| `references/lsp-tool-pattern.md` | 5-Step-Guide für neue LSP-Tools |
| `references/terminal-output-architecture.md` | 10 Display Mechanismen |
| `references/code-intel-market-landscape-2026.md` | Competitive Landscape (14 Tools, Tier 1-4) |
| `references/codegraph-comparison-2026-06-18.md` | CodeGraph Feature-Vergleich (42+27+17 Tools) |
| `references/security-hardening.md` | Security für öffentliches Repo |
| `references/v0.3.0-restructure-patterns.md` | Subpackage Split + Central Registration + LSP Test Fix Patterns |
| `references/lsp-gap-analysis.md` | LSP 3.18 Gap (22/26 Methoden, +6 in v0.4.0) |
| `references/complexity-refactoring-history.md` | 11 Phasen Refactoring, 19→3 C>15 |
| `references/historical-feature-progress.md` | Feature-Plan Status, v0.28.02-v0.29.00 |
| `references/readme-generator-bugs.md` | 6 Generator-Bugs + 5 Verbesserungen |
| `references/e2e-testing-detailed.md` | E2E Test-Code-Beispiele + Pitfalls |
| `references/symbol-editing-tools-detailed.md` | Symbol Editing Code + Unused Import API |
| `references/regression-verification-pattern.md` | Regression-Check nach Threading-Fix |
| `references/bughunt-2026-06-18.md` | 14 Bug-Hunt Findings |
| `references/bughunt-2026-06-20.md` | 9 Bug-Hunt Findings (v0.1.13 Regressions) |
| `references/bughunt-2026-06-20-verification-2026-06-21.md` | ✅ 4/10 Findings aus 2026-06-20 in v0.3.1 gefixt bestätigt |
| `references/monkeypatch-rexport-pattern.md` | Monkeypatch + Re-Export Facade Fixes nach Subpackage-Split |
| `references/post-restructure-test-regression-2026-06-20.md` | 3 Typen von Test-Regression nach Subpackage-Split |
| `references/subpackage-split-mock-3-tier.md` | 3-Tier Mock-System: Facade/Submodul/Tools-Modul + Bulk-Replace-Fallstricke + Test-Isolation |
| `references/bughunt-2026-06-24-skill-triage.md` | Bug-Hunt 2026-06-24: performance, silent catch, typing fixes |
| `references/lsp-bridge-wire-contract.md` | Dispatch-Tabelle (Request vs. Response), Server-Request-Antworten, Write-Queue, Reap, Fake-LSP-Testgerüst |
| `references/runtime-env-and-self-checks.md` | Bootstrap vs. Env-venv, Env-Erkennung, falsch-grüne Reparaturhinweise, Op-Sweep-Rezept |
| `references/self-check-inventory.md` | Gate-Inventar: welche Checks nicht fehlschlagen können, samt Prüfbefehl |

## v0.6.5–0.6.10 — Complexity Refactoring + Coverage + Test-Split (2026-06-25)

| Version | Tools | Tests | Coverage | Änderung |
|---------|-------|-------|----------|----------|
| 0.6.5 | 70 | ~1356 | — | 5 Complexity-Hotspots refactored (C>30 auf ~15-20), hooks.py Auslagerung |
| 0.6.6 | 70 | ~1356 | — | lsp/bridge.py Monolith Split — discovery.py extrahiert (−248 Zeilen) |
| 0.6.7 | 70 | ~1356 | — | lsp/tools_core.py Split — call_hierarchy.py + heuristics.py extrahiert |
| 0.6.8 | 70 | ~1356 | — | Coverage-Measurement eingerichtet |
| 0.6.9 | 70 | ~1924 | — | 3 grosse Test-Dateien in 8 modulare Dateien gesplittet |
| 0.6.10 | 70 | **~2100** | **~73%** | Scripts aufgeräumt, xdist -n 4, Bug-Hunt (3 Silent Catches gefixt) |

### Highlights

- **Complexity Refactoring (v0.6.5):** `code_metrics_tool` (C=37→18), `code_complexity_tool` (C=37→22), `code_duplicates_tool` (C=39→10), `code_pr_impact_tool` (C=39→25), `_ast_type_hierarchy_subtypes` (C=36→10)
- **lsp/discovery.py (v0.6.6):** Workspace Discovery aus bridge.py extrahiert (`_find_workspace_root`, `_find_tsconfig_root`, etc.)
- **Coverage Campaign (v0.6.8–0.6.10):** 148 neue Tests für security.py (17%→99%), symbols.py (36%→88%), impact.py (53%→84%), testgen.py (8%→61%), type_hierarchy.py (8%→34%)
- **3 Complexity-Hotspots** in dieser Session refactored: `hooks.py` (C=35→~10), `call_hierarchy.py` (C=33→~12), `ast_edit.py` (C=32→~10)
- **3 xpassed Tests** fixiert (xfail-Markierungen entfernt)

### Neue Patterns

| Pattern | Beschreibung |
|---------|-------------|
| **Pattern 37: Complexity Refactoring (Extract-Select-Format)** | 5-Step-Prozess: Complexity-Messung → Extract-Inline-Logik → Select-Sub-Expression → Format → Verify |
| **Pattern 38: Coverage Campaign** | Systematischer Workflow: Baseline messen → Subagenten für parallelle Test-Erstellung → Verify mit pytest --cov |
| **Pattern 39: Hermes-Update bricht Runtime-Deps** | Neue Runtime-venv → alle AST-Tools melden "dependencies not installed" |
| **Pattern 40: LSP-Start-Fehler blockiert (Selbst-Deadlock)** | `shutdown()` unter gehaltenem non-reentrant Lock → Tool-Call hängt für immer |

## Pattern 39: Nach einem Hermes-Update fehlen die Runtime-Dependencies

**Trigger:** Nach `hermes update` liefern AST-Tools nur noch
`Code intelligence dependencies are not installed. Please run: uv pip install 'hermes-agent'`.
Nur grep-basierte Tools (`code_todo_finder`) funktionieren weiter.

**Ursache:** Hermes startet mit einer NEUEN Runtime-venv (Python-Wechsel, z.B. 3.13 → 3.14)
unter `~/.hermes/installs/<hash>/environments/<uuid>/venv`. Die alte
`~/.hermes/hermes-agent/venv` bleibt liegen, wird aber nicht mehr benutzt. In der neuen
venv fehlen alle Plugin-Deps — `tree-sitter`, `ast-grep-py` und die Grammatik-Pakete.

**Diagnose (3 Befehle):**
```bash
hermes --version | grep Python                       # erwartete Runtime-Version
ls ~/.hermes/logs/errors.log | grep -c "declares Python dependencies that are not installed"
ENVPY=$(ls -d ~/.hermes/installs/*/environments/*/venv/bin/python | tail -1)
$ENVPY -c "import tree_sitter" || echo "DEP FEHLT in $ENVPY"
```

**Fix:**
```bash
hermes pm repair                                    # offizieller Weg (rebuild der env)
# oder gezielt:
uv pip install --python "$ENVPY" \
  tree-sitter==0.26.1 ast-grep-py==0.51.1 \
  tree-sitter-python tree-sitter-typescript tree-sitter-javascript \
  tree-sitter-go tree-sitter-rust tree-sitter-java
```
Danach ist **kein Neustart** noetig, solange der laufende Prozess die Imports noch nicht
versucht hat — die Tools importieren lazy im Handler. Verifizieren mit
`code_symbols(path=...)`.

**Wenn die Meldung im laufenden Prozess bleibt, obwohl ein frischer Subprozess die Deps
sieht:** das Plugin hat das Ergebnis des fehlgeschlagenen Imports im Modul gecacht
(`tools/language.py` loggt "Code intelligence deps not installed: <exc>" und setzt einen
Merker). Dann Hermes neu starten. Reihenfolge der Diagnose: erst im Subprozess mit
demselben Interpreter pruefen (`$ENVPY -c "import tree_sitter"`), dann neu starten —
nicht weiterinstallieren.

**Praeventiv (seit v0.6.24):** `pyproject.toml` pinnt alle 10 Dependencies exakt,
`plugin.yaml` spiegelt sie in `python_dependencies`, und `_ensure_deps()` prueft sie beim
Plugin-Load und loggt eine konkrete Reparaturanleitung (inkl. aktivem venv-Pfad).
Installiert wird nur mit `CODE_INTEL_AUTO_INSTALL=1` — ein Plugin-Load darf das
Runtime-venv nicht ungefragt veraendern.

**Zweiter Bruch im selben Update (v0.23.1):** `tools/delegate_tool.py` verlor
`_EXCLUDED_TOOLSET_NAMES`, `_SUBAGENT_TOOLSETS`, `_TOOLSET_LIST_STR` und das
`toolsets`-Property in `DELEGATE_TASK_SCHEMA`; die Toolset-Aufloesung liegt jetzt in
`tools/delegate_tool_toolsets`. Symptom: `WARNING ... Failed to refresh delegate_task
toolsets`, bei jedem Load. Erkennung vorab:
```bash
hermes plugins info agentiker-code-intel   # listet gepatchte Core-Attribute
```

**🔴 `hermes --print-runtime-command` liefert den Bootstrap-Python, nicht die Env.**
`argv[0]` ist `~/.hermes/tools/python-<v>/bin/python3`; die Pakete liegen im venv unter
`~/.hermes/installs/<id>/environments/<env>/venv` (dessen `bin/python` ist ein Symlink auf
diesen Bootstrap — `/proc/<pid>/exe` zeigt deshalb immer den Bootstrap und taugt nicht als
Beweis). Ein Reparaturhinweis `uv pip install --python <argv[0]>` installiert damit in den
falschen Interpreter: der Import-Test wird gruen, der laufende Gateway bleibt kaputt.
Immer auf die **Env-venv** zeigen; ist sie nicht bestimmbar, „nicht ermittelbar“ melden
statt „Plugin laedt nicht“. Erkennung, Fehlbilder und die Gate-Semantik:
[references/runtime-env-and-self-checks.md](references/runtime-env-and-self-checks.md)

## Pattern 40: LSP-Start-Fehler blockiert den Agenten (Selbst-Deadlock)

**Trigger:** Ein Tool-Call mit LSP (z.B. `code_tests_for_symbol`, `code_references`) hängt
minutenlos, wenn der LSP-Server nicht startet (Binary fehlt, sofortiger Exit, Init-Timeout).

**Ursache:** `ensure_initialized()` haelt `_init_lock` und ruft `_start_and_init()`. Die
Fehlerpfade dort riefen `shutdown()`, das denselben Lock erneut anfordert. Mit
`threading.Lock` (nicht reentrant) = Selbst-Deadlock, der Tool-Call blockiert fuero immer.

**Fix (v0.6.24):** `_init_lock` ist ein `threading.RLock`. Alternativ `_shutdown_locked()`
ohne Lock fuer die Fehlerpfade.

**Diagnose bei Haengern ohne Logausgabe:**
```python
import faulthandler, pytest
faulthandler.dump_traceback_later(20, exit=True, file=open("/tmp/hang.txt","w"))
pytest.main(["tests/xyz.py::test_name", "-q", "-o", "addopts="])
```
Der Traceback zeigt die blockierende Zeile (`server.py ... in shutdown`).

**Regressionstests:** `tests/test_lsp_bridge_deadlock.py` (5 Tests: fehlendes Binary,
sofortiger Exit, Shutdown-Idempotenz, RLock-Struktur-Guard).

## Pattern 41: xdist-Flakiness — `--dist loadfile` statt `loadscope`

**Trigger:** Suite laeuft einzeln/dateiweise gruen, unter `-n 4` aber 5–15 sporadische
Failures (LSP-Tests mit `patch("...get_lsp_manager")`, Symbol-Cache, Bridge-Pool).

**Ursache:** `--dist loadscope` verteilt Klassen DERSELBEN Testdatei auf verschiedene
Worker. Die LSP-Tests teilen Modul-State (Bridge-Pool, gepatchte Module); nach einem
Re-Import zeigt ein `patch()`-Pfad ins Leere.

**Fix:** `addopts = "-n auto --dist loadfile ..."` in `pyproject.toml` — eine Datei laeuft
komplett in EINEM Worker. Ergebnis: 11 Failures → 0.

**Zusatzregel:** Mock-Pfade in Tool-Tests immer auf das Modul-Global der FUNKTION richten:
```python
with patch.dict(code_workspace_symbols_tool.__globals__, {"get_lsp_manager": fake}):
```
`patch("code_intel.lsp.tools_handler.get_lsp_manager")` greift nach einem Re-Import nicht
mehr zuverlaessig.

## Zaehler, die „gescannt" heissen, muessen aus der Aufzaehlung kommen

`code_batch_refactor` fuellte `files_scanned` aus den **ast-grep-Treffern**. Eine Datei,
die der Scanner nicht parsen kann (latin-1), erscheint dort nicht — der Lauf meldete
`status: ok`, `files_scanned: 0`, `changes_applied: 0` und hatte **nichts geschrieben**.
Der Text-Fallback zaehlte gleichzeitig korrekt aus dem Dateisystem, die beiden Pfade
liefen auseinander.

**Regel:** Ein Feld, dessen Name „gescannt/gelesen/geprueft" behauptet, wird aus der
Kandidatenaufzaehlung (Glob + Extension + Groessenfilter) gefuellt, **nie** aus dem
Ergebnis der Verarbeitung. Sonst verschwindet uebersprungene Arbeit spurlos — und bei
unlesbarer Kodierung ist das der Normalfall, nicht der Randfall.

**Fix-Muster (drei Teile, alle noetig):**
1. Kandidaten enumerieren und pro Datei die Lesbarkeit probieren
   (`read_text(encoding="utf-8")`); nicht dekodierbare und zu grosse getrennt sammeln.
2. `skipped_files: [{"file", "reason"}]` plus `skipped_count` ins Ergebnis.
3. `status: "partial"`, wenn die Liste nicht leer ist. `fmt_ok` laesst ein mitgebrachtes
   `status` gewinnen (`{"status": "ok", **data}`), ein `result["status"] = "partial"`
   vor dem Aufruf genuegt also.

Dasselbe Muster gilt fuer jeden `errors`/`skipped`-Pfad in Schreib-Ops: „konnte nicht
lesen" von „nichts gefunden" trennen. Ein `status: ok` bei `files_scanned: 0` ist die
gefaehrlichste Form von Antwort.

## Test-Ehrlichkeit: gruen nur in der VOLLEN Suite ist kein Regressionsschutz

**Diagnose in drei Laeufen** — jedes Ergebnispaar sagt etwas anderes:

```bash
pytest tests -q -k "<gruppe>" -n0     # ein Prozess, Dateireihenfolge
pytest tests -q -k "<gruppe>" -n1     # xdist, ein Worker
pytest tests -q -k "<gruppe>"         # xdist auto
```

- `-n0` gruen, `-n1`/auto rot → der Test haengt an Runner-Zustand, nicht am Verhalten.
  In der vollen Suite gruen zu sein beweist dann nichts; er misst je nach Aufruf etwas
  anderes.
- `-n1` gruen, auto rot → Verteilung (siehe Pattern 41, `--dist loadfile`).
- Alle rot, einzeln gruen → globaler Zustand aus einem anderen Test im selben Modul.

**Haeufigste Ursache: ein Monkeypatch, der unter xdist nicht greift.**
`monkeypatch.setattr(batch_mod, "_find_ast_grep", lambda: None)` wirkt isoliert, im
xdist-Worker aber nicht zuverlaessig — der Test laeuft dann in den ungewollten Pfad.
**Nicht am Test herumdoktern: einen Prozess-Schalter in den Produktivcode legen.**

```python
def _find_ast_grep() -> Optional[str]:
    if os.environ.get("CODE_INTEL_NO_AST_GREP"):
        return None
    ...
```

Test: `monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")`. Zwei Vorteile: es wirkt
prozessweit (also auch im Worker), und der Schalter ist gleichzeitig ein dokumentiertes
Nutzer-Feature — der Hinweistext eines `partial`-Ergebnisses darf ihn dann auch nennen,
statt auf eine nicht existierende Variable zu verweisen.

**Ein Test, dessen Aussage vom Runner abhaengt, ist formal gruen und inhaltlich leer.**
`_ok(out)` zu schreiben, das `status: ok`-und-`partial` akzeptiert, war der Grund, warum
der Fallback-Test den P1 nicht gefangen hat.

---

## Pattern 30: Namespace-Tool-Fusion (70 Tools → 7)

**Problem:** Jeder Request transportiert alle Tool-Schemata. 70 `code_*`-Tools kosteten
~13.700 Tok/Request — mehr Kontext als die meisten Aufgaben an Nutzen einbringen.

**Loesung:** `namespaces.py` publiziert 7 Dispatcher (`code_search`, `code_lsp`,
`code_graph`, `code_edit`, `code_review`, `code_git`, `code_meta`) mit `op`-Enum.
Der Katalog wird **durch Replay der echten Registrierung** aufgebaut
(`build_catalog(_register_ast_tools, register_lsp_tools)` mit einem `_Catalog`-Recorder),
damit es keine zweite Mapping-Tabelle gibt, die driften kann. Parameter eines
Namespaces = Union der echten Parameter seiner Ops (erste nicht-leere Beschreibung
gewinnt). Effekt: ~4.500 Tok, −67 %.

**Regeln:**
1. **Neues Tool ⇒ genau eine Op-Liste in `GROUPS`.** `tests/test_namespaces.py::TestCoverage`
   schlaegt fehl, wenn ein Tool in keinem Namespace liegt (`missing`) oder ein Op kein
   echtes Tool hat (`unknown`). Das ist der Schutz gegen stillen Capability-Verlust.
2. **Nie `schema["parameters"]` an `ctx.register_tool` geben** — `tools.registry.register()`
   liest `schema.get("parameters")` selbst. Genau dieser Fehler liess 27 LSP-Tools mit
   leerem `{"properties": {}}`-Schema auflaufen (Fix in `lsp/handlers.py`).
3. **Pflichtparameter** werden zur Dispatch-Zeit pro Op aus dem echten Schema geprueft und
   im Fehler benannt — deshalb ist im Namespace-Schema nur `op` required.
4. **Werkzeuge ausserhalb** von `_register_ast_tools`/`register_lsp_tools` registriert?
   Dann fehlen sie im Katalog und damit in jedem Namespace.
5. **Legacy:** `CODE_INTEL_NAMESPACES=0` stellt die 1:1-Registrierung wieder her
   (identisches Verhalten zu vorher, inkl. `tool_search`-Auffindbarkeit).
6. **Messung:** `pytest tests/test_namespaces.py::TestTokenBudget -s` prueft, dass die
   Fusion mindestens 25 % spart (aktuell 67 %).
7. **`_raw` muss von den `_handle_*`-Wrappern durchgereicht werden.** Die Tool-Funktionen
   (`code_symbols_tool`, `code_diagnostics_tool`, `code_references_tool`,
   `code_tests_for_symbol_tool`) nehmen `_raw: bool = False` und liefern damit JSON statt
   Rich-Panel. Die registrierten Handler lasen ihre Felder einzeln aus `args` und liessen
   `_raw` weg — der Vertrag endete eine Ebene zu frueh. Folge: jeder programmatische
   Aufrufer (Scout, `hooks.py`, `test_coverage`, `impact`) bekam Panel-Text,
   `json.loads` scheiterte still und die Ergebnisse waren leer (`symbols: 0`,
   `tests: []`) — ohne Exception, ohne Logeintrag.
8. **Nur die Datei zaehlt, aus der `_register_ast_tools` importiert — nicht der Dateiname.**
   `_handle_code_symbols` existiert doppelt (`tools/symbols.py` und
   `tools/symbols_extractor.py`); registriert wird die Variante aus
   `symbols_extractor`. Ein Patch in der falschen Datei laeuft ohne Fehler und ohne
   Wirkung. Quellort vor und nach jedem Handler-Patch bestimmen (Snippet in der
   Referenz unten).
9. **Panel-Ausgabe ist der Default, kein Bug.** Fuer Menschen gedacht; wer Daten braucht,
   sendet `_raw=True` und wiederholt ohne den Parameter, wenn ein Tool ihn nicht kennt
   (`TypeError: unexpected keyword argument '_raw'`).
10. **Erfolgs-Vertrag: jedes JSON traegt `status`.** `_ensure_status` im Dispatcher setzt
    `ok` nach, wenn ein Handler sein JSON selbst baut und das Feld vergisst; `error` bei
    gesetztem `error`-Feld, `partial` bei `truncated`. Panel-Text bleibt unangetastet, ein
    bereits gesetztes `status` gewinnt. Der Vertrag haengt an JEDEM Rueckgabepfad — auch
    `op=batch` geht durch `cap_output` und `_ensure_status` (vorher baute der Batch-Zweig
    sein JSON am Deckel vorbei: 49 KB bei 8-KB-Budget).
11. **Fehlschlag nie als `fmt_ok({"error": …})`.** Ein `error`-Feld im Erfolgsdokument ist
    fuer einen Agenten, der auf `status` verzweigt, unsichtbar — er behandelt „keine
    LSP-Bridge“ wie „nichts gefunden“. Fehlerpfade nehmen `fmt_err`.
12. **Ein Parameter, eine Semantik.** `max_results=0` hiess in `op=search` „sofort 0
    Treffer“ und in `op=symbols` „alles“; `limit` war bei `workspace_symbols` deklariert,
    aber nicht gelesen. Bei solchen Befunden zuerst die Semantik vereinheitlichen
    (`0 = unbegrenzt`), dann Alias und `truncated`-Flag in der Antwort nachziehen.
13. **Ein Parameter lebt in vier Schichten — alle vier anfassen.** (a) Op-Schema in der
    Tool-Datei (`CODE_<OP>_SCHEMA`: `properties` **und** `required`), (b) die Zeile in
    `tools/op_meta.py` (required/optional + `help_text`), (c) der `_handle_<op>`-Wrapper
    in derselben Datei, (d) die Tool-Funktion. Der Dispatcher prueft `required` gegen das
    **echte Op-Schema** aus dem Katalog, nicht gegen `op_meta` — wer nur `op_meta`
    aendert, bekommt weiter „requires line“. Wer nur die Funktion aendert, sieht
    ueberhaupt keinen Effekt, weil der Parameter im Wrapper verloren geht.
14. **Der Wrapper darf nie auf einen Wert casten, der wie „vorhanden“ aussieht.**
    `line=int(args.get("line", 0))` macht aus „weggelassen“ eine gueltige Position 0; der
    Guard `if line is None` greift dann nie und `line - 1 = -1` laeuft durch bis in die
    Auto-Erkennung. Optional heisst: `line=args.get("line")` durchreichen und im Tool
    `if not line:` pruefen. Das gilt fuer jeden 1-basierten Index (Zeile, Spalte, depth).
15. **Position aus dem Namen aufloesen, statt sie zu verlangen.** Wo ein Op `symbol`
    bewirbt, aber `line` verlangt, ist der beworbene Aufruf kaputt. `
    resolve_symbol_position()` in `tools/symbols_extractor.py` liefert
    `(line, character, error)`: eindeutig → Zeile, mehrdeutig → Kandidatenliste mit
    Zeile/Kind, unbekannt → „not found — pass line=“. Nutzen statt einen blinden ersten
    Treffer zu nehmen; `character=None` heisst Auto-Erkennung.

→ Diagnose-Snippet, betroffene Handler und die Gegenstelle in Scout:
[references/handler-raw-contract.md](references/handler-raw-contract.md)

## ast-grep: API- und CLI-Vertrag (gepinnt 0.51.1)

Wer `migration.py`, `batch.py` oder `ast_edit_tools/*` anfasst, pruefe diese sechs Punkte
zuerst — jeder davon hat schon einmal stillen Erfolg gemeldet oder den Tool-Call gecrasht.

1. **`SgRoot(...).root().find_all(pattern=...)`** — das Muster MUSS Keyword sein.
   `find_all("$A")` wirft `TypeError: argument 'config': 'str' object is not an instance
   of 'dict'` (Signatur: `find_all(config=None, **rule)`). Deshalb vor jedem Fix gegen die
   installierte Version pruefen, nicht gegen die Doku im Netz.
2. **`match.replace(text)` aendert nichts.** Es liefert ein `Edit`-Objekt; erst
   `root.commit_edits(edits)` gibt den neuen Quelltext zurueck. Den Rueckgabewert zu
   verwerfen und `write_text(source)` zu schreiben ist ein No-op, der `applied: true` meldet.
   Immer `new_source` gegen `source` vergleichen und bei Gleichheit “keine Aenderung”
   berichten statt zu schreiben.
3. **`replace()` expandiert KEINE Metavariablen.** `$X` landet woertlich in der Datei.
   Expansion selbst bauen: `$X`/`$$X` → `m.get_match("X").text()`; `$$$X` (mehrere Knoten)
   ablehnen und die Regel als Fehler melden — nicht versuchen, es irgendwie einzusetzen.
4. **CLI heisst `run`, nicht `scan`.** `ast-grep run --pattern P --globs G --lang L
   --json=compact` fuer den Scan, `--rewrite R --update-all` fuer den Apply. `--globs` ist
   Plural. `--json` und `--update-all` im selben Aufruf liefern keine brauchbare Trefferliste
   — zwei Laeufe, ein Scan und ein Apply.
5. **Exit-Codes:** `0` = Treffer/Aenderung, `1` = keine Treffer (kein Fehler), `>=2` = Fehler.
   `1` als Fehler zu behandeln blockiert jedes legitime “nichts zu tun”; `>=2` als Erfolg zu
   behandeln schreibt nichts und meldet Glueck.
6. **`shutil.which("sg")` findet auf Debian das util-linux-`sg`** (setgid-Wrapper), und das
   antwortet auf `--version` mit rc=0. Nur auf `which` zu vertrauen waehlt ein Binary, das
   kein ast-grep ist. Kandidaten `ast-grep` dann `sg` durchprobieren und den `--version`-Banner
   auf `ast-grep` pruefen.
7. **Custom Languages (rattle) kommen als Language Pack** (`tools/ast_grep_languages.py` +
   `tools/ast_grep_dynamic.py`): Packs (z. B. Repo `rattle-ast-grep`) werden ueber Manifeste
   entdeckt (`CODE_INTEL_AST_GREP_LANGUAGE_DIRS` oder
   `~/.local/share/code-intel/ast-grep-languages/<name>/manifest.json`). `ensure_dynamic_languages(sg)`
   vor dem ersten `SgRoot(src, "<name>")` aufrufen; es registriert jede Spec mit
   `library_path`, `extensions` und `expando_char` aus dem Manifest (`extensions` ist Pflicht).
   Fuer Rattle ist `expando_char` `"µ"` (nicht `"_"` — sonst werden literale Identifier wie
   `_N`/`_T` als Metavariablen gelesen). Die CLI braucht `-c <sgconfig.yml aus dem Manifest>`
   und ab CLI 0.50 zusaetzlich `--custom-languages allow` (Versionsgate mit `run --help`-Fallback
   in `custom_language_cli_args`). Fehlt das Pack oder ist es defekt (Datei fehlt, sha256 falsch),
   ist das ein ehrlicher Fehler (`dynamic_language_unavailable_reason`) — kein stiller
   0-Treffer-Lauf. Details: `references/language-packs.md`.

## LSP-Bridge: Wire-Vertrag (ab 0.6.40) — vor jedem Eingriff in `lsp/bridge/server.py`

Vier Fehler, die alle still waren: keine Exception, kein Logeintrag, nur ein
haengender oder stummer Tool-Call. Details und Test-Geruest:
[references/lsp-bridge-wire-contract.md](references/lsp-bridge-wire-contract.md).

1. **Dispatch nach `method`, nicht nach `id`.** `"id" in msg` heisst nicht
   „Antwort": pyright fragt `workspace/configuration` mit id=1, waehrend unser
   `initialize` id=1 belegt. Wer per id unterscheidet, konsumiert die Server-Anfrage
   als Antwort (`result=None`) und laesst den Server warten.
2. **Server-Anfragen muessen beantwortet werden** (`workspace/configuration` →
   `[None] * len(items)`, `applyEdit` → `{"applied": False}`, unbekannt → `null`).
3. **Nie `stdin.write` unter `_lock`.** Write-Queue (maxsize 64) + daemon-Thread;
   `put(timeout)` → `RuntimeError` statt Blockade. Vor dem Einreihen
   `_process`/`stdin` pruefen, sonst wird ein toter Prozess zum 15-s-Timeout.
4. **Reader-Ende ⇒ Prozess beenden** (`_reap_process`: terminate, 3 s, kill).
   Und im Stop-Pfad `_alive` erst **nach** dem `exit`-Handshake loeschen — sonst
   kostet jeder Stopp den vollen Handshake-Timeout.

Fuer Tests einen echten Fake-Server starten (`tests/fixtures/fake_lsp.py` mit
`quiet`/`badheader`/`wellbehaved`), nicht `_write_message` mocken: nur so sind
Blockade, Reader-Tod und id-Kollision nachweisbar.

## Grenzen des Plugins (ab 0.6.37) — vor neuem Schreib-, Git- oder Pfad-Code lesen

Diese sechs Regeln sind Review-Auflagen. Wer sie verletzt, bekommt sie im naechsten
Katalog-Review zurueck, unabhaengig davon, ob die Tests gruen sind.

- **Kein Core-Rebind.** `_inject_toolsets()` und `_inject_steering_hints()` sind entfernt:
  kein Append in `toolsets.TOOLSETS`, kein Patch der `description` von `search_files`,
  `read_file` oder `patch`. Steering laeuft ueber
  `ctx.register_system_prompt_section("code-intel", …)` — `hermes plugins validate`
  meldet sonst „private core imports". Ein ACP-/API-Server-Profil, das die Tools will,
  listet das Toolset explizit in seiner Config.
- **Jeder Schreibpfad geht durch `_write_guard.py`** (`guard_write`,
  `guard_write_in_root` → `agent.file_safety.is_write_denied`). Neuer Handler mit
  `write_text`/`open(...,"w")`/`shutil`: Import plus Guard vor dem Schreiben.
  `code_batch_refactor` prueft zusaetzlich, dass jeder Treffer im uebergebenen Baum liegt
  (`_ast_grep_scan` vor dem Apply) — ein Apply ohne Vorschau schreibt sonst ueberallhin.
  **Zusaetzlich `reject_symlink_target` (prueft die ganze Elternkette) und
  `_offsets.read_source`/`write_source` benutzen** — sonst entstehen die fuenf stillen
  Schreibfehler (falsche Zeile bei Emoji, CRLF→LF, latin-1→UTF-8, halb geschriebene
  Datei, Symlink im Elternverzeichnis). `write_source` schreibt atomar
  (temp-Datei + `fsync` + `os.replace`, Datei-Modus bleibt, identischer Inhalt wird nicht
  neu geschrieben); fuer Ganzdatei-Rewrites (`code_format`) zusaetzlich `backup=True` —
  die Kopie landet unter `~/.hermes/cache/scratch/code_intel_backups`
  (`CODE_INTEL_BACKUP_DIR` lenkt um), bewusst nicht als `.bak` neben der Datei, das
  landet sonst im Commit. Regeln und Testmuster:
  [references/write-paths.md](references/write-paths.md).
- **Jede git-Referenz durch `_refs.py`** (`validate_git_ref`, `check_git_refs`) und
  `--end-of-options` vor dem `{base}..{head}`-Argument; ein Ref, der mit `-` beginnt,
  ist sonst eine Option.
- **Pfade nur ueber `_paths.py`** (`plugin_data_dir`, `cache_dir` →
  `<hermes-home>/plugin-data/agentiker-code-intel`). Kein `~/.hermes/...` mehr im Code;
  das Usage-Log bleibt bewusst global (gemeinsame Auswertung).
- **Token-Gate vor dem Commit:**
  `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 scripts/assert_audit.py
  --max-eager 4900 --max-tool-tokens code_edit=1000`. Jeder Zusatz in den
  `namespaces.py`-Beschreibungen zaehlt voll mit; die Steering gehoert in die
  System-Prompt-Sektion, nicht in Tool-Texte.

  **Symptom, wenn es reisst:** der Commit bricht ab mit `code_edit: 1,007 > 1,000`
  und `eager-Summe: 4,971 > 4,900`. Ein einzelner Satz in einer
  Dispatcher-Beschreibung kostet ~45 Tokens — drei freundliche Zusaetze sprengen
  das Gate sofort. **Nicht das Budget erhoehen**, sondern die Zusaetze
  zuruecknehmen: die Steering-Sektion traegt den Hinweis bereits. Vor dem Commit
  isoliert messen (`scripts/assert_audit.py … | tail -6`), damit nicht der ganze
  Hook (15 s) fuer eine Zahl laufen muss.
- **LSP-Fremdprozesse sehen nur eine Allowlist** (`_LSP_ENV_ALLOWLIST` in
  `lsp/bridge/server.py`, kein `PYTHONPATH`), Auto-Install ist opt-in
  (`CODE_INTEL_LSP_AUTO_INSTALL=1`) mit gepinnten Versionen und **ohne** Root-Kommando
  (kein Paket-Install-Pfad, keine Root-Kommandos — das Plugin soll `security scan: safe` melden, nicht `caution`).

**Testlauf:** `/home/jo/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q
-p no:cacheprovider --no-cov` mit `PYTHONPATH=/home/jo/.hermes/plugins`, volle Suite
~90 s, Pre-Commit-Hook ~15 s. **Das `PYTHONPATH` ist Pflicht, nicht Deko:** ohne es erbt
pytest das der Shell, und wenn das auf das venv einer anderen Python-Version zeigt,
melden die AST-Tests `ModuleNotFoundError: No module named 'ast_grep_py.ast_grep_py'` /
`tree_sitter._binding` — das sieht wie der Dep-Bruch aus Pattern 39 aus, ist aber reine
Env-Vererbung. Fuer Einzelproben `env -u PYTHONPATH` benutzen. Nach jeder Schema-Aenderung in `namespaces.py` auch
`tests/test_regression_panel_json.py` mitlaufen lassen — es sucht seine Fixture-Zeile
dynamisch, ein Zeilenpin dort bricht bei jeder Verschiebung.

**🔴 Testkoerper existieren mehrfach — Vertragsaenderungen brauchen die VOLLE Suite.**
Der Test-Split hat Kopien hinterlassen: `TestCodeWorkspaceSymbolsTool::test_bridge_not_available`
steht in `test_lsp_bridge_tools.py`, `test_lsp_bridge_readloop.py` UND `test_lsp_bridge_ops.py`,
`test_directory_handles_bad_query` in `test_code_intel_gaps.py` und `test_edit_edge_cases.py`.
Wer einen Fehlervertrag aendert (`fmt_ok({"error": …})` → `fmt_err`, `status: ok` → `error`),
laesst damit 3–5 Tests in verschiedenen Dateien fallen. Vor dem Vollauf:
```bash
search_files(pattern='<testname oder Assertion-Text>', path='tests/', output_mode='files_only')
```
und alle Kopien in EINEM Durchgang umstellen. Shard-Laeufe (`pytest tests/test_xyz.py`) zeigen
hoechstens eine der Kopien — der Rest faellt erst im Hook nach ~170 s auf.

**🔴 Live-Aufrufe ueber den laufenden Hermes-Prozess beweisen nichts ueber den
Repo-Stand.** Der Gateway haelt importierte Plugin-Module im Speicher; ein `code_*`-Call
kann Code von vor dem letzten Fix messen. Folge: ein „Reproduzierbar!“-Befund gegen den
alten Stand und ein staunender Agent, dem der Fix nichts aendert. Pruefanker ist einer
von zwei Wegen:
1. **Anker** — eine Zahl, die sich mit dem Fix zwangslaeufig aendert (Zeilenzahl,
   neue Signatur, neues Feld), und die im Tool-Ergebnis sichtbar ist.
2. **Frischprozess-Harness** — Katalog bauen und Handler direkt aufrufen:
   `build_catalog(code_intel._register_ast_tools, code_intel.lsp_bridge.register_lsp_tools)`
   plus `namespaces.build_tool_specs(cat)`, dann `specs[name]["handler"]({...})`; mit
   `env -u PYTHONPATH … python3 harness.py` starten. Nur so ist der Repo-Stand gemeint.

   Wenn der Harness ueber `__init__.register(ctx)` geht statt ueber `build_tool_specs`,
   braucht er drei Dinge, sonst scheitert er an Stellen, die wie Plugin-Fehler aussehen:

   - **`sys.path` mit ZWEI Eintraegen:** `str(PLUGIN.parent)` (fuer `code_intel`) **und**
     `~/.hermes/hermes-agent` (der lazy Import in `register()` zieht `hermes_cli.plugins`
     → `utils` → `hermes_yaml`; ohne den zweiten Pfad: `ModuleNotFoundError: hermes_yaml`).
   - **Der `ctx` braucht `register_command` und `register_hook`** als Attrappen —
     `__init__._register_command_and_hooks()` ruft sie unbedingt auf.
   - **Mock-Eintraege als Instanzattribute setzen, nicht als Klassenattribute.**
     `type("E", (), {"name": …, "handler": handler})()` macht `handler` zur
     **gebundenen Methode**: `entry.handler(args)` uebergibt `self` als erstes Argument
     → `TypeError: _handler() takes from 0 to 1 positional arguments but 2 were given`.
     Richtig ist `e = _Entry(); e.handler = handler`, also `setattr` auf der Instanz.

   Reihenfolge der Fehlerbilder ist ein brauchbarer Indikator: `hermes_yaml` → sys.path;
   `'Ctx' object has no attribute 'register_command'` → ctx-Attrappen;
   `… but 2 were given` → Klassen- statt Instanzattribut; `0/7 registered` →
   `register_tool` gibt `None` zurueck (siehe die `assert_audit`-Notiz unten).

**Verschluckt der Hook die Ursache eines Gate-Fehlers,** liegt es an seiner
Ausgabekappung: die ersten Zeilen von `assert_audit.py` sind „not registered“-Warnungen,
die Budget-Zahl stand dahinter. Seit 0.6.56 filtert `check_token_gate` diese Zeilen; wer
trotzdem nur Prosa sieht, ruft `assert_audit.py` direkt mit `| tail -6` auf.

**🔴 Schema-Gates sind hart, knapp und siebenfach gewichtet.** Der Pre-Commit-Hook
ruft `scripts/tool_schema_audit.py` (Zeichen: `code_edit` 4200, `code_search` 3600)
und `scripts/assert_audit.py` (eager 4900 Tokens). Jede neue Property im
Dispatcher-Schema kostet siebenmal (einmal pro Tool), also vorher rechnen. Genau daran
scheiterte der Ausgabe-Modus: `format`/`_raw` als Schema-Properties waren 363 Tokens zu
viel. Beide sind deshalb **nicht** im Schema, werden aber vom Handler weiter akzeptiert
(`format="json"|"panel"`, `_raw=true`). Wer sie zurück ins Schema holt, muss zuerst
363 Tokens einsparen.

**Seit 0.6.64 erkennt `_param_meta` Enum-Konflikte selbst** — beide Seiten haben ein
`enum` und die Listen unterscheiden sich ⇒ Union plus `a|b|c`-Beschreibung.
`_ENUM_CONFLICT_FIELDS` ist damit **keine Whitelist mehr**, sondern nur noch
Dokumentation und Testanker; ein neuer Konflikt faellt auf, statt still als falsches Enum
anzukommen (exakt der R9-03-Fehler, nur unbemerkt).

**Grenze, nicht wegoptimieren:** hat nur EINE Seite ein Enum, gewinnt die laengere
Beschreibung. Ein Enum von Op A auf Op B zu uebertragen wuerde gueltige Werte von B
ablehnen — die Loesung ist beidseitige Deklaration (so bei `kind` in `export` +
`workspace_symbols` geschehen), nicht Raten im Merge.

**Budget:** eager-Summe 4.899 von 4.900. Wer ein Schema-Feld ergaenzt, muss im selben
Commit kuerzen. Eine Konflikt-Union kostet nichts, solange es nur einen echten Konflikt
gibt; eine generelle Union ueber alle Felder kostet ~130 Tokens, ohne einen Fehler zu
beheben. Die zusammengefuehrte Beschreibung dann als `a|b|c` schreiben, nicht als Prosa —
die lange Fassung eines Einzel-Ops ist fuer den anderen Op ohnehin falsch.

**`assert_audit.py`/`tool_schema_audit.py` melden „0/7 namespace tools registered (name
claimed by another toolset)" — zwei verschiedene Ursachen, nicht verwechseln.**

1. **Eigenes Harness: der Stub-Host gibt `None` zurueck.** `namespaces.py` wertet ein
   `None` aus `ctx.register_tool()` als „Host hat den Namen abgelehnt" und zaehlt nicht
   hoch. Ein `StubContext.register_tool()`, das nur `self.tools.append(...)` macht und
   nichts zurueckgibt, erzeugt genau diese Meldung fuer alle sieben Dispatcher — im
   selben Lauf, in dem der Token-Zaehler danach korrekt `7 Tools, 4.899 Tokens` ausgibt.
   Fix: `return entry`. Ein `__getattr__`, der `_noop` liefert, ist NICHT die Ursache —
   er greift nur fuer Attribute, die es nicht gibt.
2. **Arbeitsverzeichnis `code_intel`:** Import von installiertem Plugin und Arbeitskopie
   unter demselben Modulnamen. Ebenfalls Harness-Artefakt, bei HEAD genauso.

Unterscheidung: Tritt es auch auf, wenn das Script mit `cwd=/tmp` und frischem
`sys.path` laeuft, ist es (1). Der Token-Zaehler rechnet in beiden Faellen richtig; nur
die Registrierungspruefung ist wertlos. Nicht in `namespaces.py` nach einer
Namenskollision suchen.

## bughunt-Dispatcher (Phase 2, 0.6.154)

Die fruehere Scout-Domain lebt als 8. Dispatcher `bughunt` in code_intel (14 Ops,
67 Patterns, Hooks post_tool_call/pre_llm_call/on_session_finalize, Store unter
`plugin-data/agentiker-code-intel/bughunt/`, Tests `tests/test_bughunt/`).

- Vollstaendiger Betriebsleitfaden (Scans, Triage, Verify, Fix-Pipeline,
  Fallstricke): `references/bughunt.md` (via `skill_view`
  `file_path="references/bughunt.md"`).
- Merge-Entscheidungen/Schema: `../references/bughunt-merge-plan.md`.
- Historische Rundenberichte und alte Scout-Doku (Archiv, nicht aktives
  Skill-Bundle): `../references/bughunt-legacy/`.

## Adoption 0.6.168 — Schema voll, eager, Auto-Begleiter (Plan codeintel-auto-begleiter)

- **Schema voll:** namespaces.build_tool_specs setzt `core_set = set(all_ops)` —
  alle 81 Ops (8 Gruppen, ohne die 7 Editor-Ops) stehen im Enum UND im
  Param-Merge; `_advanced_ops(group)` liefert `[]` (op=advanced/subop existiert
  nicht mehr; die Route in `_run` antwortet mit "requires subop"/"is not an
  advanced op"). Neue Ops in GROUPS sind ohne weiteres sichtbar.
- **Prompt:** `__init__._ops_uebersicht()` filtert Editor-Ops; Sektion nennt
  bughunt-Workflow (start -> scan -> triage -> verify -> fix -> report).
- **Eager:** `__init__._EAGER_DEFAULT` = alle 8 Dispatcher; `_eager_tools()`
  liest Setting `eager_tools` (Env `CODE_INTEL_EAGER_TOOLS`, CSV, Default alle 8);
  `hooks._tool_search_eager_dispatchers()` nutzt die wirksame Liste. Ruecknahme
  ohne Codeaenderung: env setzen (wirkt nach Gateway-Neustart).
- **Hooks neu in 0.6.168:** `transform_tool_result` (Diagnostics + unused nach
  patch/write_file auf Source; Nudge-Anhang), `transform_terminal_output`
  (Merge-Konflikt-Hinweis), `on_commit_gate` (pre_tool_call: git commit mit
  Source-Aenderungen braucht code_review in der Session; `CODE_INTEL_POLICY=0`
  oder Docs-only frei), `on_nudge_post_tool_call` (3 code-lose Calls in Folge ->
  eine Nudge-Zeile am naechsten Ergebnis, Drossel 5, max 6/Session).
- **Auto-Index:** `hooks.auto_index_hint()` baut/aktualisiert die Callgraph-DB
  beim ersten Repo-Kontakt je Session (fehlt oder HEAD neuer als DB-mtime),
  Timeout 5 s, Zeile `code_intel auto-index: …`; 1x je (Session, Repo).
- **Session-Ops:** `usage.session_ops(session_id)` + `on_session_finalize`
  schreibt `event=session_ops` (`ops_distinct`, `ops`) in plugin-usage.jsonl.
- **Ticket-Pflicht fuer Zeilenbereiche:** `head`/`tail`/`sed -n` auf Source
  brauchen wie `read_file(offset, limit)` ein Ticket
  (`hooks._range_source_read_unlicensed`).
- **Budgets (scripts/pre-commit-hook):** chars code_edit<4.500, code_search<3.900;
  Tokens eager/total<7.200, code_edit<1.100 (Ist 6.704 Tok; Beschluss 29.12.:
  Vollnutzung vor Token-Sparen).
- **Test-Falle:** conftest loescht `code_intel.*` zwischen Tests — neue Tests
  laden Module per `importlib.import_module` im Test/Helfer, nicht auf Modul-Ebene.
- **Doku:** `../references/adoption-auto-begleiter-2027-01.md` (Schalter, Grenzen,
  Messplan, Wiedervorlage 2027-01-06).
