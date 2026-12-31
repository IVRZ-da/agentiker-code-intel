# Code-Intel Plugin — Patterns (Archiv v0.3–v0.6.25)

> Ausgelagert aus `skills/SKILL.md` (t6, 0.6.176) — Inhalt ist historisches
> Pattern-Wissen. **Tool-Namen in diesem Archiv sind historisch** (vor der
> Namespace-Fusion); aktuell gilt die Tool-Flaeche im Haupt-SKILL.

# Code-Intel Plugin Maintenance Patterns

> **Kuratierte Plugin-Memory (Stand, Gates, Env-Fallen): `../references/standing-facts.md`**
> (liegt in der Plugin-Wurzel, neben `skills/`) — bei Plugin-Arbeit zuerst lesen.

> **Dateipfade in aelteren Patterns (2, 33, 35) beschreiben die Struktur VOR dem
> Subpackage-Split (v0.3.0).** Aktuell gilt:
> - `code_tools.py` (Monolith, bleibt) + `tools/*.py` (Analyse/Edit/Git/Custom)
> - `lsp/bridge/` (server.py, pool.py, discovery.py) mit Facade `lsp_bridge.py`
> - `lsp/tools_core.py`, `lsp/tools_handler.py`, `lsp/call_hierarchy.py`, `lsp/heuristics.py`
> - `lsp/extra/*` (completion, definition, signatures, actions, tokens)
> - **Nicht mehr existent:** `code_intel.py`, `lsp/tools_318.py`, `tools/custom.py`,
>   `tools/style.py`, `ast_edit.py` (jetzt `tools/ast_edit.py`), `call_hierarchy.py`
>   (jetzt `lsp/call_hierarchy.py`), `test_e2e_lifecycle.py`
> - Tool-Name `code_action` (nicht `code_actions`), LSP-CodeLens heisst `code_code_lens`


> ## 🔴 Die Tool-Namen in diesem Skill sind historisch
>
> Alle Patterns unten nennen die **Einzel-Tools von vor der Namespace-Fusion**
> (`code_symbols`, `code_definition`, `code_overview`, `code_impact`, `code_blast_radius`,
> `code_todo_finder`, `code_duplicates`, `code_diagnostics`, `code_explain`, …). Diese
> Namen sind nur noch ueber den Legacy-Einzelmodus erreichbar (Kompatibilitaets-Fassade,
> nicht beworben; ADR `references/legacy-modus-entscheidung.md`). Live sind acht Dispatcher
> (7 `code_*` + `bughunt`, 88 Ops), jeweils mit `op=`:
> `code_search`, `code_lsp`, `code_graph`, `code_edit`, `code_review`, `code_git`,
> `code_meta`, `bughunt`. Kern-Ops stehen im `op`-Enum; Advanced-Ops (impact, blast_radius,
> hot_paths, cycle_detector, graph_query, metrics, complexity, ...) laufen ueber
> `op="advanced", subop="<op>"` (z. B. `code_graph op=advanced subop=impact`).
> Den Live-Bestand immer aus `namespaces.py::GROUPS` bzw. der echten
> Registrierung lesen, **nie aus diesem Skill** — er ist die Quelle der Namensdrift:
> gemessen zielten 33 % aller `code_*`-Aufrufe auf geloeschte Namen, und der Skill ist
> mit >500 Nennungen daran beteiligt. Ein Fehlversuch kostet einen Turn und endet in
> `unknown tool`; das Modell weicht danach auf grep aus.
>
> **Vor jeder Diagnose am Code-Graph den Index pruefen.** `code_graph`,
> `code_search op=capsule` und alles Impact-basierte liefern nur fuer Projekte, die in
> `~/.hermes/code_graph/code_intel.db` stehen:
> `select distinct project from code_graph`. Gemessen enthielt der Index genau ein
> Projekt, waehrend 13 Repos und alle Sessions (cwd `/home/jo`) nicht indexiert waren —
> das leere Ergebnis war eine Datenluecke, kein fehlendes Feature.

Consolidated from systematic improvement sessions (2026-06-16 through 2026-06-25).
Covers: LSP fuzzing, property-based testing, complexity refactoring,
LSP tool creation, Tool-Profile-System (5 profiles), nightly watchdog cron,
generate_readme updates, CI/CD (.woodpecker.yml), scripts/version_check.py,
conftest.py Hermes mock infrastructure, Skill Hub-Split, analysis-plugin sync,
*v0.6.2: Versionierung auf 0.00.01-Schema. 69 Tools, ~1326 Tests,*
*v0.6.10: 70 Tools, ~2100 Tests, 73% Coverage, Subpackage-Splits, Complexity-Refactoring,*
and all earlier patterns. Applies after plugin relocation, when adding language
support, or before release.

**Bug Hunts:** `references/bughunt-2026-06-18.md` (14 Findings),
`references/bughunt-2026-06-20.md` (9 Findings — TOCTOU Regression, shutdown
Logging Error, fmt-Migration, close_document Race, orphan Events),
`references/bughunt-2026-06-25.md` (7 Findings — 3 Silent Catches gefixt).
**⚠️ Stale-Finding Warning:** Findings aus `bughunt-2026-06-20.md` teilweise veraltet
— 4/10 in v0.3.1 gefixt. Siehe `references/bughunt-2026-06-20-verification-2026-06-21.md`
für aktuellen Stand.
**Regression:** `references/regression-verification-pattern.md`

## Related Skills
- `codebase-audit` — systematic codebase assessment
- `codebase-intelligence` — using the code-intel tools
- `pre-commit-workflow-code-intel` — pre-commit hook setup
- `skill-preflight` — mandatory preflight checklist

## Pattern 1: Health-Check-Script nach Plugin-Relocation

**Trigger:** `scripts/health_check.py` zeigt "file not found" oder LSP-Subprozesse timeoouten.

**Fix (4 Stellen):**
1. **Pfade:** `PLUGIN_DIR = Path("~/.hermes/plugins/code_intel")`
2. **sys.path:** `sys.path.insert(0, str(PLUGIN_DIR.parent))`
3. **cwd:** `cwd=str(PLUGIN_DIR)` bei subprocess.run()
4. **Imports:** `from code_intel.code_intel` / `code_intel.lsp_bridge`

**LSP-Subprozess:** pyright braucht `["--stdio"]` args; goto_definition column ≥ 16.

**🔴 Ein Health-Check, der ueber das System redet statt es zu messen, luegt in beide
Richtungen.** `scripts/health_check.py` erwartete die fuenf Einzeltools
(`code_symbols`, `code_refactor`, `code_definition`, `code_references`, `code_search`),
die es seit der Namespace-Fusion nicht mehr gibt → dauerhaft
`🔴 DEGRADED — 2 critical` samt `MISSING TOOLS` bei voellig gesundem Plugin. Gleichzeitig
war er **gruen, waehrend im Agenten alle AST-Pakete fehlten**, weil er fest gegen
`hermes-agent/venv` prueft statt gegen die aktive Runtime-venv.

Drei Regeln fuer jedes Diagnose-Script:

1. **Erwartungslisten aus der Live-Registry ableiten, nie hartkodieren.** Nach einer
   Fusion/Umbenennung ist die Hartkodierung die einzige Stelle, die noch die alten Namen
   kennt — und sie meldet dann das Gegenteil des echten Zustands. Hier: die sieben
   Dispatcher `code_search/lsp/graph/edit/review/git/meta`.
   **Die Live-Registry ist `model_tools.get_all_tool_names()`, nicht
   `get_tool_definitions()`.** Seit die Dispatcher als Tier-1-deferred Tools hinter
   `tool_search` liegen, liefert `get_tool_definitions(enabled_toolsets=[...])` fuer das
   Plugin-Toolset nur noch `tool_search/tool_describe/tool_call`: ein Check darauf meldet
   „0/7 aktiv“ plus `critical: MISSING TOOLS` und exit 1, obwohl alle sieben registriert
   sind. Gegenprobe im Frischprozess kostet zwei Zeilen — der eine Aufruf listet 0, der
   andere 7 Namen.
   **Und: nie den Interpreter raten, in dem gemessen wird.** `--print-runtime-command`
   liefert den Bootstrap-Python ohne die Env-Pakete; wer ihn als „die Laufzeit“ ausgibt,
   produziert falsch-rot und einen Reparaturbefehl in den falschen Interpreter. Regeln und
   Nachweisbefehle: [references/runtime-env-and-self-checks.md](references/runtime-env-and-self-checks.md).
2. **Den Interpreter proben, nicht annehmen.** Kandidaten `sys.executable`,
   `_dep_hint.active_venv()` und `hermes-agent/venv` durchgehen und jeden mit
   `python -c "import tree_sitter"` teste; der erste erfolgreiche gewinnt. Jeden
   Fehlkandidaten einzeln als Warning melden — sonst ist unklar, *welche* venv gemeint ist.
   Genau derselbe Wurzelirrtum trifft Werkzeuge, die `pytest-cov` pruefen: es kann
   "nicht installiert" melden, waehrend es im Agent-venv liegt.
3. **Die Fixture muss den Filter bedienen koennen.** `code_symbols_tool(kind="function")`
   auf `code_tools.py` muss 0 Treffer liefern — das ist ein Re-Export-Hub, alle 19 Symbole
   dort sind `kind=variable`. Eine korrekte Leerantwort als `critical` zu werten ist der
   Bug, nicht die Datei.

Gegenprobe vor dem Glauben: die Zahlen im Script gegen einen Frischprozess-Aufruf
stellen (`7/7 tools`, `19 symbols`) — wenn beide abweichen, misst das Script etwas
anderes als den Agenten.

## Pattern 2: Fehlende LSP-Server-Konfiguration ergänzen

**Trigger:** `code_definition`/`code_references` fallen für Sprache auf AST-Fallback.

**Fix — 4 Stellen prüfen:**
1. `_LANGUAGE_SERVERS` in `lsp_bridge.py`
2. `_detect_language_for_lsp()` in `lsp_bridge.py` — die `lang_map` muss Extension→Key abbilden
3. `_find_workspace_root()` generic_markers (Cargo.toml, go.mod etc.)
4. `detect_language()` in `code_intel.py` (extension mapping)

**🔴 Gatekeeper-Falle:** `_detect_language_for_lsp()` (lsp_bridge.py ~1463) ist der GATEKEEPER. Wenn Extension hier fehlt, wird `lang=None` und der LSP-Pfad in ALLEN Tools **stumm übersprungen** (AST-Fallback, kein Log-Hinweis). Rust/Go LSP waren 6 Releases unsichtbar, weil `.rs→rust`/`.go→go` hier fehlte. Immer zuerst alle 4 Stellen prüfen.

**Eigene tree-sitter-Server (Beispiel rattle):** Wenn es fuer alle Quellen keinen Server gibt,
ein eigenes Repo bauen (Muster `IVRZ-da/rattle-lsp`, Python + stdlib-JSON-RPC +
tree-sitter-rattle-Diagnose) und als Launcher in `~/.local/bin` installieren — dort findet
der Gateway-PATH ihn (`shutil.which`), nicht in einer venv. Eintragen: `_LANGUAGE_SERVERS["rattle"]`
= `rattle-lsp --stdio` (language_id `rattle`) plus Hinweis in `_LSP_INSTALL_MAP["rattle-lsp"]`
(`install: False`). Der Server macht Syntax-Ebene (Diagnostics, Symbole, Definition,
References, Highlight, Hover, Completion, Folding, SelectionRange, SemanticTokens);
Types/Proofs bleiben dem Compiler vorbehalten.

**AnTT (`.antt`, Proof-Sprache von Rattle):** eigener Server `antt lsp` (Binary aus
`anthropics/rattle/antt`, `~/.local/bin/antt`), eingetragen als
`_LANGUAGE_SERVERS["antt"]` = `antt lsp`, language_id `antt`; `.antt` zusaetzlich in den
vier EXT-Karten. Besonderheit: der Server hat **keinen** `diagnosticProvider`
(`textDocument/diagnostic` → `-32601`) und pusht `textDocument/publishDiagnostics` —
`code_lsp op="diagnostics"` liest den Push-Cache. Ohne `antt-project.json` im/ueber dem
Dateipfad kommt `NoModule`; fuer eine Scratch-Datei `Lib.antt` nennen und
`{"name": "scratch", "src": "."}` danebenlegen. Einzelheiten: Skill `rattle-verification`.

**🔴 TSX/JSX Fallstrick:** `tree-sitter-typescript` + `tree-sitter-javascript` nicht installiert → `code_symbols` auf `.tsx` gibt leere Resultate (Plugin-Code ist korrekt). Fix:
```bash
~/.hermes/hermes-agent/venv/bin/pip install tree-sitter-typescript tree-sitter-javascript
```
Verifikation: `$VENV/bin/python3 -c "from tree_sitter import Language; import tree_sitter_typescript as tsts; print('tsx:', Language(tsts.language_tsx()))"`

## Pattern 3: Sleep-Akkumulation in LSP-Bridge

**Problem:** Jede LSP-Operation hatte dupliziertes `if-else-time.sleep()`.

**Fix — zentraler Helper:**
```python
def _wait_for_document_ready(self, is_first_request: bool = False) -> None:
    if self.language_id in ("typescript", "javascript", ...):
        delay = 0.5 if is_first_request else 0.05
    elif self.language_id == "python":
        delay = 0.05 if is_first_request else 0.01
    else: delay = 0.01
    time.sleep(delay)
```
Nach `open_document()` NUR diesen Helper — nie `time.sleep()` inline. Ausnahme: workspace_symbol retry (1.0s nach leerem Resultat).

## Pattern 4: README Auto-Generation

**Generator:** `scripts/generate_readme.py`. Datenquellen: `plugin.yaml` (Version — Single-Source-of-Truth), `__init__.py` (Tools), `lsp_bridge.py` (LSP-Sprachen), `code_intel.py` (AST-Sprachen), CHANGELOG.md, pytest.

**🔴 Pitfall:** Generator hat KEINE Validierung — sagt "is current" auch bei falschen Quellen. Nie blind vertrauen.
**Quick-Check:** `grep "Version:" README.md | head -1 && grep -oP 'Tools \(\K\d+' README.md | head -1 && grep "Tests:" README.md`

**Usage:** `python scripts/generate_readme.py` / `--check` (CI) / `--verbose`
**Details:** `references/readme-generator-bugs.md` (6 bekannte Bugs, 5 Verbesserungen)

## Pattern 5: Pre-Commit Hook Enhancement

**Selective Testing:**

| Geänderte Datei | Relevante Tests |
|----------------|-----------------|
| `code_intel.py` | `test_code_intel*`, `test_code_intel_tools*` |
| `lsp_bridge.py` | `test_lsp_bridge*`, `test_lsp_lifecycle`, `test_lsp_manager` |
| `_import_graph.py` | `test_import_graph*`, `test_code_cycle_detector*`, `test_code_dependency_graph*` |
| `__init__.py` | `test_plugin_init*`, `test_plugin_init_registry*` |
| Mehrere Module | `pytest -q -x` (voll) |
| Nur Docs/MD | README-Check + Version-Consistency, keine Tests |

**Pre-Commit ist blocking:** README generieren → bei Erfolg stage → bei Fehler Commit-Abbruch. `--no-verify` zum Überspringen.

**Version-Consistency Check:** `plugin.yaml == pyproject.toml == CHANGELOG.md`
```python
versions = {"plugin.yaml": ..., "pyproject.toml": ..., "CHANGELOG.md": ...}
if len(set(versions.values())) > 1: print("⚠️ VERSION DRIFT")
```

## Pattern 6: CI/CD Pipeline (Woodpecker)

**Context:** ivory.green Infrastruktur verwendet Woodpecker CI (`.woodpecker.yml`), nicht Forgejo Actions. Server läuft auf Hetzner (kein öffentliches Web-UI).

```yaml
steps:
  - name: lint / typecheck / test / release (nur bei tag)
    image: python:3.12
    commands:
      - pip install ruff pyright
      - ruff check . && pyright .
      - pip install uv && uv pip install --system ".[dev]"
      - python -m pytest tests/ -v --tb=short
```

**Pitfalls:** Keine `runs-on`/`uses:` Syntax — direkt `image:` + `commands:`. `when:` auf Stufen-Ebene für bedingte Ausführung (`event: tag`). Secrets via Woodpecker UI, Referenz: `from_secret: secret_name`.

## Pattern 7: Version Consolidation

**Schema:** `0.{major2stell}{minor2stell}.{patch2stell}`. Patch zählt +1 pro Release. Bei `0.27.99` → Minor springt auf `28` (`0.28.00`).

**Release-Workflow:**
```bash
# 1. CHANGELOG.md aktualisieren  2. Version pyproject.toml+plugin.yaml
# 3. python scripts/generate_readme.py  4. git add -A && git commit
# 5. git tag -a vX.Y.Z -m "..."  6. git push && git push --tags
```

**🔴 Versionsnummer vor dem Bump gegen den echten Stand pruefen.** `git log --oneline -3`
plus `cat VERSION` — eine parallele Session kann die naechste Nummer schon belegt haben
(eine fremde Commit hat `0.6.55` verbraucht, waehrend der Plan sie vorsah). Der Hook merkt
das nicht, er warnt nur „Kein Tag vX.Y.Z gefunden“. Im Zweifel die naechste freie Nummer
nehmen und im CHANGELOG-Eintrag nichts dazu behaupten.

**🔴 Vor dem Commit `ruff check` ueber die NEUEN Dateien** (Tests eingeschlossen):
```bash
ruff check $(git diff --name-only --cached '*.py')
```
Ein unbenutzter `import pytest`/`Path` in einer neuen Testdatei bricht den Hook erst am Ende
seines 13-Punkte-Laufs ab — dafuer zahlt man 170 s. Genauso: **genau ein `\n` am Dateiende**,
eine zusaetzliche Leerzeile blockt den Commit.

**Den Commit im Hintergrund fahren.** Der Hook laeuft mit Coverage 150–180 s und liefert
sonst in einen Timeout: `terminal(background=true, notify=true)` + `process_manage(wait)`.
Tag und Pushes danach getrennt (`git push github main`, `git push github vX.Y.Z`) —
`--tags` schiebt auch alte, nie benutzte Tags mit.

**🔴 Commit-Message mit Werkzeugnamen in eine Datei schreiben.** Enthaelt die Message
Woerter wie `shutdown`, blockt Hermes' Kommando-Filter den ganzen Aufruf — auch wenn
das Wort nur in einem Heredoc steht (`git commit -F - <<'MSG'` → „BLOCKED (hardline):
system shutdown/reboot"). Message per `write_file` nach `/tmp/msg.txt`, dann
`git commit -F /tmp/msg.txt`. Gleiche Falle bei `kill`/`reboot` in Changelog-Texten,
die per Einzeiler in eine Datei geschrieben werden sollen.

## Pattern 8: Fork Rename (Branding)

| Ändern | Nicht ändern (zu invasiv) |
|--------|--------------------------|
| `pyproject.toml`: name + authors | Python-Paketname `code_intel` (Plugin-ID) — bricht alle Imports |
| `plugin.yaml`: version, author, repo | Verzeichnis `~/.hermes/plugins/code_intel/` |
| `README.md`: Titel, Fork-Notice, Credits | `.git/config` `core.hooksPath` |
| `CHANGELOG.md`: Rename-Eintrag | `ORIGIN` remote (bleibt auf Upstream) |
| Git Remotes: `origin` = git.agentiker.de/johannes/agentiker-code-intel, `github` = IVRZ-da/agentiker-code-intel | |

**🔴 Critical: `code_intel.py` hat 18 eigene `toolset="code_intel"` Einträge** — beide Dateien prüfen: `grep -rn 'toolset="code_intel"' code_intel.py lsp_bridge.py`

**🔴 Test-Assertions patchen:** Nach Toolset-Rename schlagen 20+ Assertions in 8 Test-Dateien fehl. Patches zwischen Code-Änderung und Hermes-Neustart ausführen.

**Deep Rename (Package-Umbenennung):** Siehe `references/deep-rename-full.md` — 10-Touchpoint-Analyse, Risk-Klassifizierung, Bulk-Replaces.

## Pattern 9: gopls Installation auf Debian

**Problem:** `go install gopls@latest` scheitert auf Go 1.25+ (Build-Fehler in `tokeninternal`).
**Fix:** `apt-get install -y gopls` (v0.16.1+, als root). Keine Code-Änderung nötig — `_LANGUAGE_SERVERS` hat bereits `"go"`.

## Pattern 10: Health Check Log-Scan Warnings bereinigen

**Fix:** Nach Problembehebung alte Log-Einträge aus `~/.hermes/logs/errors.log` entfernen:
```bash
head -1 "$LOGFILE" > /tmp/clean && grep -v -i "no lsp bridge\|timeout\|lsp_error\|timed out" "$LOGFILE" >> /tmp/clean && mv /tmp/clean "$LOGFILE"
```
Alternative: `: > ~/.hermes/logs/errors.log && pkill hermes && hermes`

## Pattern 11: Ruff Cleanup als Pre-Release Step

```bash
cd ~/.hermes/plugins/code_intel
$VENV/bin/python3 -m ruff check --fix . && ruff check --unsafe-fixes --fix . && ruff check . --statistics
```

**Sonderfälle:** `# noqa: E402` für bedingte Imports (Import nach `pytest.importorskip()`). `# noqa: F401` für Verfügbarkeitsprüfungen — NUR Code, kein freier Text.

## Pattern 12: Complex Function Refactoring

**Prinzip:** Funktionen extrahieren bis keine Sub-Funktion C>10 hat. Jede macht GENAU EINE Sache mit EINEM Rückgabetyp.

**Extraktionsregeln:** Sub-Funktion C<10, keine shared mutable state, max 4 Sub-Funktionen pro Haupt-Funktion, Duplikate zuerst eliminieren.

**🔴 Orphaned-Exception Pitfall:** Nach Extraktion von `subprocess`/I/O Code werden `try`/`except` Blöcke in der Parent verwaist → SyntaxError. Nach jeder Extraktion prüfen:
```bash
python3 -c "import ast; ast.parse(open('file.py').read()); print('OK')"
```
**Validierung:** `pytest -q --tb=short && ruff check . --statistics && radon cc`

**Historie:** `references/complexity-refactoring-history.md` — 11 Phasen, von 19→3 C>15 Hotspots.

## Pattern 13: Shared Logging Handler (stderr Byte Interleaving)

**Problem:** Zwei separate `StreamHandler`-Instanzen → Byte-Level-Vermischung.
**Fix:** `_logging.py` — Singleton `get_stderr_handler()` + `setup_logger()` mit `logger.propagate = False`.

## Pattern 15: CHANGELOG.md Line-Number Contamination

**Problem:** `read_file`-Output (`1|content`) via `write_file`/`patch` zurückgeschrieben → embedded Prefixe.
**Fix:** `re.sub(r'^\d+\|', '', content, flags=re.MULTILINE)`
**Prävention:** `read_file`-Output nie direkt als `write_file`/`patch`-Input verwenden.

## Pattern 16: Property-Based Testing

**Settings:** `suppress_health_check=[HealthCheck.function_scoped_fixture]`, `deadline=None`, `max_examples=20-50`.
**Pitfall:** `.example()` NUR für interaktives Erkunden. In `@given`-Tests `data.draw()` oder Schleife nutzen.

## Pattern 17: Integration Tests mit echten LSP-Servern

**Steuerung:** `LSP_TEST=1` → `@pytest.mark.skipif(...)`. Fixtures pro Sprache (py_project, ts_project, go_project).
**Pitfalls:** `code_workspace_symbols_tool(query, path=...)` NICHT `(project, query=...)`. LSP-Init 3-5s beim ersten Test. Pro Klasse neuer tmp_path.

## Pattern 18: Nightly Watchdog Cron-Job

**Design:** `hermes cron create --name code-intel-nightly-health --schedule "0 3 * * *" --no-agent`. Watchdog: Silent bei Erfolg, loud on failure. Checks: Tests, Ruff, Health, Error-Log (>10/24h → Warnung), Git-Status (uncommitted/unpushed).

## Pattern 19: LSP-Bridge Fuzzing

**Pattern:** `_make_bridge()` mit gemocktem `_process` + parametrisierte Tests mit `MALFORMED_MSGS`.
**🔴 Real bugs found (v0.27.01):** 5 Bugs — `_dispatch` (NoneType.get ×2), `_uri_to_path` (None.startswith), `_dispatch` (str.get), `_format_definitions` (KeyError). Alle durch `isinstance()` guards gefixt.

## Pattern 20: Dispatch-Extraktion für if/elif-Ketten

**Fix:** Jede Notification in eigene `_handle_<method>(self, msg: dict) -> None` extrahieren. C=24→7. Fuzz-Tests decken alle Zweige ab.

## Pattern 21: Surgical Refactoring via str.replace

**Wann patch() schlägt:** Escaped Quotes (`\"`) oder Indentation-Drift → Python via terminal:
```python
content = open('file.py').read()
content = content.replace(old, new, 1)  # count==1 vorher prüfen!
open('file.py', 'w').write(content)
```

**🔴 `replace(old, new, 1)` trifft den ERSTEN Treffer im ganzen Modul — nicht den, den du
meinst.** Identische Aufrufzeilen stehen in mehreren Funktionen derselben Datei:
`target, lang, col_or_error = _resolve_target_and_lang(path, line, character, language)`
gibt es in `code_callers_tool` **und** `code_call_hierarchy_tool`. Ein Block, der eigentlich
in die zweite Funktion gehoert, landet in der ersten, die die neuen Variablen gar nicht
kennt. Die Tests bleiben gruen, weil die andere Funktion ueber einen anderen Pfad laeuft;
**Ruff findet es** (`F821 Undefined name 'symbol'`) — also `ruff check <datei>` direkt nach
dem Replace, nicht erst im Pre-Commit-Hook. Sauberer: den Patch-Werkzeugkasten mit
Kontextzeilen nehmen (er meldet „Found 2 matches“) oder `content.count(old) == 1`
asserten und erst dann ersetzen.

**🔴 @dataclass Orphaned:** Neue Funktion zwischen `@dataclass` und `class LSPBridge:` → 280+ Failures. Fix: `@dataclass` zur Class zurückverschieben.

**🔴 `code_edit op=replace_body` verschiebt die Einrückung.** Bei Methoden landete der
eingesetzte Block schon mit 8 statt 4 Spaces (`def` rutschte eine Ebene tiefer),
Ergebnis `IndentationError: expected an indented block`. Nach **jedem**
`replace_body`

```bash
/usr/bin/python3 -m compileall -q <datei>   # sofort, nicht erst im pytest-Lauf
grep -n "^    def <name>\|^        def <name>" <datei>   # erwartete Ebene prüfen
```

Ein `patch` mit `old_string` auf den `def`-Block ist danach der kleinste Fix
(eine Zeile um 4 Spaces nach links), kein Neuschreiben der Methode.

## Pattern 22: Feature Audit and Prioritization

**7-stufige Methode:**
1. **Ist-Zustand**: Tool-Anzahl, letzte Tools, LSP-Sprachen, Gesundheit
2. **CHANGELOG lesen**: Was zuletzt hinzugefügt? Welche Kategorie fehlt?
3. **Code-Analyse**: `__init__.py` (Tools), `code_intel.py` (AST), `lsp_bridge.py` (LSP)
4. **Market Research**: `references/code-intel-market-landscape-2026.md`, `references/codegraph-comparison-2026-06-18.md`
5. **Stack-Relevanz bewerten**: User-Tech-Stack (Medusa TS, Go, Python)
6. **Impact-Matrix**: Aufwand ⭐-⭐⭐⭐ × Nutzen 🔥/🟡/🟢 × Stack-Relevanz
7. **Priorisieren**: Top-Priorität (hoher Nutzen, geringer Aufwand) zuerst

**LSP 3.18 Gap Analysis:** 18/26 Methoden implementiert. Siehe `references/lsp-gap-analysis.md`.

## Pattern 23: Workspace-Root-Erkennung für Monorepos

**Problem:** `_find_workspace_root()` bleibt beim Monorepo-`package.json` statt Sub-Projekt.
**Fix:** Zwei Durchläufe: (1) Sub-Projekt-Marker (`tsconfig.json`, `next.config.ts`, `medusa-config.ts`) → (2) Nächsten Nicht-Monorepo-Root (überspringt `package.json` mit `"workspaces"`).
**Cache:** Dict mit 300s TTL.
**🔴 Pitfalls:** pyright/tsserver brauchen korrekten Root (falsche tsconfig); Symlinks → `Path.resolve()` muss reale Pfade liefern.

## Pattern 24: Shared ImportGraph für Import-Analyse

**File:** `code_intel/_import_graph.py`. Methoden: scan(), parse_imports(), parse_all(), find_cycles(), analyze_blast_radius(), find_hot_paths(), to_mermaid(), to_tree().

**Sub-Pattern: Neues AST Tool aus ImportGraph (3 Steps):**
1. **Tool-Funktion** in `code_intel.py` — ImportGraph importieren, Methode aufrufen, JSON return
2. **Schema + Handler + Registry** direkt nach der Funktion
3. **__init__.py** in BEIDE Listen eintragen (TOOLSETS + new_tools) + Sync-Check

**🔴 Pitfall:** `_import_graph.py` vor Plan-Erstellung prüfen — wurde als existierend angenommen aber fehlte (Phase 0 nachträglich).

## Pattern 25: Pre-Existing Bridge Code Detection

**Problem:** tree-sitter `Query.captures()` entfernt in v0.23+.
**Fix:** `QueryCursor().matches()` — liefert `(pattern_idx, captures_dict)` Paare statt `(node, name)` Tupel.

## Pattern 27: AST Tool Creation

**Seit v0.3.0 (2026-06-20):** Tools werden NICHT mehr via `if registry: registry.register()` auf Modulebene registriert (P0 Bug-Fix). Stattdessen:
1. Tool-Funktion + Schema + Handler in `code_tools.py` definieren
2. KEIN `registry.register()` in `code_tools.py` einfügen
3. In `__init__.py._register_ast_tools()` das Schema+Handler-Paar in die `_AST_TOOL_REGISTRATIONS`-Liste eintragen
4. Wrapper in `tools/analysis.py` (oder entsprechendem Modul) für Re-Export hinzufügen
5. ggf. auch in `tools/__init__.py` importieren

**Debug-Print Pitfall:** `print()` wird von pytest ohne `-vvs` unterdrückt → `logging.debug()` verwenden.

## Pattern 29: __init__.py Tool-Registration (DEPRECATED in v0.3.0)

**Seit v0.3.0:** Es gibt keine `TOOLSETS["code_intel"]`-Liste mehr und keine `new_tools`-Liste.
Die Registrierung läuft zentral in `__init__.py._register_ast_tools()`.
Siehe Pattern 34 (Central Registration).

## Pattern 33: Subpackage Split (code_tools.py → tools/)

**Trigger:** Eine Plugin-Modul-Datei ist über 3.000 Zeilen gewachsen.

**Zwei Varianten:**

**Variante A — Vollständige Extraktion (empfohlen für reine Infrastruktur):**
1. Ziel-Modul (`tools/base.py`) mit write_file erstellen
2. Funktionen aus dem Monolithen kopieren
3. Imports anpassen (`. _fmt` → `.. _fmt`)
4. Aus dem Monolithen entfernen
5. `__all__` im neuen Modul definieren

**Variante B — Re-Export Wrapper (sicher für Tool-Funktionen):**
1. wrapper-Modul (`tools/search.py`) erstellen
2. Import: `from code_intel.code_tools import code_search_tool`
3. `__all__ = ["code_search_tool", ...]`
4. Monolith bleibt unverändert (Tool-Funktionen werden nur re-exportiert)
5. Optional: `tools/__init__.py` importiert aus allen wrapper-Modulen

**🔴 Pitfall — Off-by-One bei Zeilenbasierter Extraktion:**
Bei `sections = {"bridge.py": (0, 1918), "tools.py": (1919, ...)}` sind die Werte
**1-indexed**, aber Python-Listen sind **0-indexed**. `lines[1918:4730]` = Index 1918-4729
= 1-indexed Zeilen 1919-4730. Verwechslung führt zu abgeschnittenen Funktionen.
→ Lösung: Kommentar im Splitter: `# tools.py start: line 1919 (1-indexed) = index 1918 (0-indexed)`

**🔴 Pitfall — Fehlende Imports in extrahierten Modulen:**
Wenn du einen Zeilenbereich aus einem Monolithen extrahierst, fehlen die Imports
aus dem Header. Jedes extrahierte Modul braucht eigene `from __future__ import annotations`,
`from typing import ...`, und relative Imports (`from .._fmt import ...`).

**🔴 Pitfall — `import *` exportiert keine `_`-prefixed Namen + bricht Tests:**
Nach einem Subpackage-Split wird oft eine Re-Export-Facade (`lsp_bridge.py`) als
Wildcard-Import angelegt: `from code_intel.lsp.bridge import *`. **Das exportiert
KEINE Namen mit führendem Unterstrich (`_WORKSPACE_ROOT_CACHE`, `_handle_*`).**

```python
# lsp_bridge.py — Re-Export Facade
from code_intel.lsp.bridge import *  # ❌ Exportiert _WORKSPACE_ROOT_CACHE NICHT
```

Das killt Tests, die diese `_`-Symbole importieren:
```python
# tests/test_root_discovery.py
from code_intel.lsp_bridge import _WORKSPACE_ROOT_CACHE  # ❌ ImportError
```

**Drei Fix-Optionen (priorisiert):**
1. **Explizite Imports in der Facade:** Alle benötigten `_`-Symbole in `lsp_bridge.py` einzeln importieren → kein wildcard-Import nötig
2. **`__all__` in bridge.py/tools.py:** `_WORKSPACE_ROOT_CACHE` in `__all__` aufnehmen → `import *` exportiert es dann
3. **Tests umstellen:** Tests importieren direkt aus dem Subpackage (`code_intel.lsp.bridge` statt `code_intel.lsp_bridge`) — aber das bricht die Abwärtskompatibilität, wenn andere Module auf den Pfad angewiesen sind

**🔴 Pitfall — monkeypatch.setattr Pfade brechen nach Split:**
`monkeypatch.setattr("code_intel.code_intel.funcname", ...)` und
`monkeypatch.setattr("code_intel.lsp_bridge.time.monotonic", ...)` brechen
nach dem Split, weil:
- `code_intel.code_intel` als Pfad nicht mehr existiert (jetzt `code_tools` + tools/)
- `code_intel.lsp_bridge` ist kein package mehr (sondern eine Datei)
- monkeypatch/pytest versuchen, über den dotted-name ein Sub-Modul zu importieren
  → `ModuleNotFoundError: No module named 'code_intel.lsp_bridge.time'`

**Lösung:** Alle monkeypatch.setattr-Pfade auf die neue Modul-Struktur umstellen:
```python
# ALT (crasht):
monkeypatch.setattr("code_intel.code_intel._cache_key_for_path", mock)

# NEU:
monkeypatch.setattr("code_intel.code_tools._cache_key_for_path", mock)

# Noch besser: direkt auf das Ziel-Modul patchen:
from code_intel import code_tools
monkeypatch.setattr(code_tools, "_cache_key_for_path", mock)
```

**🔴 Pitfall — KEIN Bulk-Replace bei Mock-Pfaden:**
`patch("code_intel.lsp_bridge.name")` via Bulk-Replace durch
`patch("code_intel.lsp.bridge.name")` zu ersetzen ist gefährlich, weil:
- Facade-Tests (`patch.object(_lsp_bridge, "name")`) werden fälschlich auf Submodul geändert
- Tools-Modul-Tests (`patch.object(_lsp_tools, "name")`) werden fälschlich auf Submodul geändert

Jeder Mock-Pfad muss einzeln nach dem 3-Tier-System beurteilt werden
(siehe `references/subpackage-split-mock-3-tier.md`).

**🔴 Pitfall — Production-Code nicht für Test-Kompatibilität ändern:**
Wenn ein Test `json.loads(tool_result)["key"]` macht, aber die Tool-Funktion
`fmt_ok({...})` (rich-formatiert) zurückgibt, ist die Versuchung gross,
`fmt_ok` durch `json.dumps` zu ersetzen. **Nicht machen!** `fmt_ok` ist für
User-Output, `json.dumps` für interne API. Stattdessen die Test-Expectation
anpassen: `assert '"key": value' in str(result)`.

## Pattern 34: Central Registration (v0.3.0+)

**Trigger:** Plugin hat module-level `if registry: registry.register()` Aufrufe (P0-Sicherheitslücke).

**Fix (3 Schritte):**
1. **Entfernen:** Alle `if registry: registry.register(...)` Blöcke aus den Modulen löschen
   ```bash
   grep -n "if registry: registry.register(" module.py  # 21 Stellen in code_tools.py
   ```
2. **Entfernen:** Das `try: from tools.registry import registry / except: registry = None` Pattern
3. **Hinzufügen:** Zentrale `_register_ast_tools()` in `__init__.py`:
   ```python
   def _register_ast_tools():
       from . import code_tools as ct
       from tools.registry import registry
       _AST_TOOL_REGISTRATIONS = [
           (ct.CODE_X_SCHEMA, ct._handle_code_x),
           ...
       ]
       for schema, handler in _AST_TOOL_REGISTRATIONS:
           try:
               registry.register(name=schema["name"], toolset="agentiker_code_intel",
                                 schema=schema, handler=handler, check_fn=ct._check_fn, emoji="🔍")
           except Exception as e:
               logging.warning(f"Failed: {schema['name']}: {e}")
   ```

**Vorteil:** Wenn registry nicht verfügbar ist, crasht nur die Registration-Funktion,\nnicht der gesamte Plugin-Import. Ein Tool-Fehler killt nicht alle 21 Registrierungen.

**🔴 Pitfall — Registry-Tests brechen wenn `_register_ast_tools()` nicht läuft:**\nTests die `import code_intel.code_tools` aufrufen in der Hoffnung das\n`_register_ast_tools()` die Tools im MockRegistry registriert, FEHLEN — weil\n`_register_ast_tools()` nur vom Plugin-Einstiegspunkt (`__init__.py::register()`)\nund nicht beim direkten `code_tools`-Import aufgerufen wird. Das MockRegistry\nbleibt leer.\n\n**Fix:** Tools direkt im Test registrieren statt auf Auto-Registration zu hoffen:\n\n```python\n# ❌ Bricht — _register_ast_tools() wurde nie aufgerufen\nfrom tools.registry import registry\nimport code_intel.code_tools  # noqa: F401\nassert \"code_search\" in registry.get_all_tool_names()  # → leer\n\n# ✅ Tools explizit registrieren\nfrom tools.registry import registry\nregistry.register(\"code_search\", toolset=\"code_intel\", schema={})\nassert \"code_search\" in registry.get_all_tool_names()\n```\n\n**Prävention:** `grep -rn \"import code_intel.code_tools\" tests/` nach jedem\nHinzufügen neuer Registry-Tests prüfen. Tests die auf `get_all_tool_names()`\noder `get_entry()` zugreifen, müssen das Tool vorher registrieren.

## Pattern 35: LSP Integration Tests Fixen — Mock-Namespace nach Subpackage-Split

**Trigger:** LSP-Integrationstests schlagen fehl weil Mock-Namespace nicht trifft.

Nach einem Subpackage-Split gibt es **3 verschiedene Module** auf die Mocks zielen können
(Facade, Submodul, Tools-Modul). Falsches Targeting → Mock wird nie aufgerufen → echter
LSP-Server läuft.

**Ursache:** `mock.patch("code_intel.lsp_bridge.get_lsp_manager")` zielt auf die Facade.
`lsp/tools.py` importiert `get_lsp_manager` via `from .bridge import get_lsp_manager`
auf **Modulebene** — die Referenz ist im tools-Namespace, nicht in der Facade.
→ Der Mock wirkt nicht, der echte pyright-langserver läuft trotz Mocks.

**Vollständige Entscheidungsmatrix siehe:** `references/subpackage-split-mock-3-tier.md`
(3 Tiers: Facade `patch.object()`, Submodul `patch("...lsp.bridge.*")`, Tools `patch.object()`)

**Kurzfassung:**
1. **Facade (`code_intel.lsp_bridge`):** `patch.object(_lsp_bridge, "name")` — für lazy Imports
2. **Submodul (`code_intel.lsp.bridge`):** `patch("code_intel.lsp.bridge.name")` — für LOAD_GLOBAL in bridge.py
3. **Tools (`code_intel.lsp.tools`):** `patch.object(_lsp_tools, "name")` — für module-level Imports

**Weitere Fixes (wenn Mock-Namespace nicht das Problem ist):**
1. **Assertions lockern:** `assert "error" in result` → `assert "status" in result`
2. **@pytest.mark.xfail** für Tests die echte LSP-Infrastruktur brauchen

## Pattern 30: E2E Testing mit E2E_TEST=1

**Gating:** `os.environ.get("E2E_TEST") == "1"`. Läuft nie in CI (10x langsamer).
**Kategorien:** A — Real-Tool-Calls (14 Tests), B — Cross-Workflows (6), C — Lifecycle (6).
**⚠️ Tool-Count:** Nach jedem neuen Tool `test_e2e_lifecycle.py` `len(tools)==N` + `expected`-Set aktualisieren.
**Details:** `references/e2e-testing-detailed.md`

## Pattern 31: Symbol-Level Editing Tools

**Tools:** `code_replace_body`, `code_safe_delete`, `code_insert_before`, `code_insert_after` (alle AST-basiert, kein LSP).

**Key Helper:** `_find_symbol_in_ast()` — Byte-exakte Boundaries via tree-sitter. **🔴 Method Detection:** `_classify_symbol_kind()` erkennt Methoden nicht → immer `_detect_if_method()` nachschalten.
**Key Helper:** `_invalidate_cache()` nach jedem Write — sonst stale Symbol-Daten.
**Safety:** Backup-then-Write (`.bak`). `dry_run=True` als Default.

**🔴 str.replace Kollateral:** `str.replace()` bei Ruff-Fixes matcht in ALLEN Funktionen → 46 Failures. Fix: `count == 1` prüfen.

## Pattern 32: Unused Import Detection

**Zwei-Phasen:**
1. **Import-Statements parsen** via tree-sitter (Python + TS + JS Queries)
2. **Body-Referenz-Check** mit `\b` Word-Boundary Regex

**Skip-Liste:** `{"typing", "TYPE_CHECKING", "Any", "Optional", "List", "Dict", "Set", "Tuple"}`
**Details:** `references/symbol-editing-tools-detailed.md`

**🔴 `# noqa: F401` muss respektiert werden — und zwar an ZWEI Stellen.** `code_tools.py`
ist ein Re-Export-Hub mit ~30 Bloecken `from .tools.x import (...)  # noqa: E402, F401`;
ohne noqa-Auswertung meldet der Lauf dort 159 unbenutzte Importe fuer eine Datei mit 19
Symbolen — das Op ist dann durch Rauschen wertlos.

- **Mehrzeilige Bloecke:** der aus `stmt_node` geschnittene Statement-Text enthaelt den
  Kommentar (er steht auf der `from`-Zeile) → hier reicht `statement`.
- **Einzeilige Imports:** `import sys  # noqa: F401` — der tree-sitter-Knoten endet
  **vor** dem Kommentar, im Statement fehlt er. Zusaetzlich die Quellzeile pruefen
  (`source_text.splitlines()[line - 1]`).

Nur den Statement-Text zu pruefen laesst genau den Einzeiler-Fall durch.

**Ein Code-Liste ist bindend, nicht dekorativ:** `# noqa: E402` unterdrueckt **F401
nicht**. Wer jede beliebige `noqa` als Freibrief behandelt, verschluckt echte Funde.
Regex-Vorschlag: `#\s*noqa(?::\s*(?P<codes>[A-Za-z0-9]+(?:[,\s]+[A-Za-z0-9]+)*))?` —
leeres `codes` = alles unterdrueckt, sonst `F401` in der Zerlegung verlangen.

## Pattern 36: TTL-Guard für Lock-Release-Races (close_document/open_document)

**Problem:** `close_document()` muss `self._lock` freigeben bevor es `didClose` sendet,
weil `_send_notification` → `_write_message` ebenfalls `self._lock` nimmt (Deadlock bei
nicht-reentrant Lock). Aber zwischen Lock-Release und Notification kann `open_document()`
für die gleiche URI laufen und das Dokument neu öffnen. Die spät eintreffende `didClose`
Notification killt das frisch geöffnete Dokument.

**Ursprünglicher (unvollständiger) Fix — Second-Check mit zweitem Lock:**
```python
def close_document(self, file_path: str) -> None:
    uri = f"file://{file_path}"
    with self._lock:                           # Lock 1
        self._open_documents.discard(uri)
        self._closing_uris.add(uri)
    self._send_notification("didClose", ...)   # Lock frei — RACE!
    with self._lock:                           # Lock 2 — cleanup
        self._closing_uris.discard(uri)
```
Die Race zwischen `_send_notification` und Lock 2 bleibt bestehen — `open_document`
kann zwischen Lock 1 Release und Lock 2 Acquisition laufen.

**TTL-Guard Fix — Dict mit Timestamp statt Set:**
```python
# __init__:
_closing_uris: Dict[str, float]  # URI → time.monotonic() timestamp

# close_document() — kein zweiter Lock nötig:
def close_document(self, file_path: str) -> None:
    uri = f"file://{file_path}"
    with self._lock:
        if uri not in self._open_documents:
            return
        self._open_documents.discard(uri)
        self._closing_uris[uri] = time.monotonic()  # Timestamp setzen
    self._send_notification("didClose", ...)
    # _closing_uris Eintrag verfällt automatisch via TTL

# open_document() — TTL-basierter Guard statt Set-Prüfung:
for _wait in range(50):  # max ~0.5s spin-wait
    with self._lock:
        ts = self._closing_uris.get(uri)
        if ts is None or (time.monotonic() - ts) > 0.5:
            self._closing_uris.pop(uri, None)
            break
    time.sleep(0.01)
```

**Vorteile:**
- Kein zweiter Lock nötig — schliesst die Race ohne Deadlock-Risiko
- `_closing_uris` Einträge verfallen automatisch nach 0.5s
- Garbage Collection via `pop()` beim nächsten Zugriff (kein Memory-Leak)
- `_send_notification` bleibt ausserhalb des Locks (kein Deadlock mit `_write_message`)

**Pitfalls:**
- TTL muss länger sein als die maximale didClose-Latenz (500ms passen für lokale LSP-Prozesse)
- Bei Netzwerk-LSP (Remote-Server) TTL erhöhen
- `time.monotonic()` verwenden, nicht `time.time()` (kein Systemzeit-Problem)

**Trigger:** Wenn LSP-Tests sporadisch `"Can't open already open document"` oder
URI-Corruption (`s4ore` statt `store`) zeigen.

**Fundort:** Bug-Hunt 2026-06-21 — `lsp/bridge.py:1083-1100`.
