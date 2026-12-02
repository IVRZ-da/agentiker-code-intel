# Bughunt Runde 17 — Befundlage

Datum: 2026-12-02
Version: 0.6.69 (unverändert; diese Runde hat noch nichts gefixt)
Hunt-Session: `d822d57a-de7` (23 Findings)
Scope: Diff seit v0.6.66, Dispatcher-Vertrag, Gate-/Diagnose-Skripte, Laufzeitpfade

**Arbeitsbaum-Hinweis:** Während der Runde arbeitete eine parallele Session im selben Repo
(Änderungen an `hooks.py`, `namespaces.py`, `tools/capsule.py`, `tools/op_meta.py`,
neu `tools/path_hints.py`, `tests/test_intent_hint.py`, `tools/search_extractor.py`).
Alle Zeilenangaben hier beziehen sich auf **HEAD (v0.6.69)**; in `namespaces.py` verschieben
sich die Nummern im Arbeitsbaum um +52 ab Zeile 532. Kein Befund liegt in den von der
anderen Session geänderten Hunks — einzige Berührung: die `capsule`-Zeile in `op_meta.py`
hat dort bereits `line`/`symbol` optional bekommen (ein Teil von R17-19).

## Baseline vor der Runde

```
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q --cov --cov-fail-under=90
→ 4132 passed, 41 skipped, 1 failed, Coverage 90,56 %, exit 1
ruff check namespaces.py tools/ lsp/ tests/ scripts/ → All checks passed
version_check: 0.6.69 konsistent
```

Der eine rote Test (`test_r11_health_check.py::test_registry_alarmiert_nicht_mehr`) ist
kein Umgebungsrauschen, sondern R17-01.

## Die zwei wichtigsten Aussagen dieser Runde

1. **Die Gates sind der schwächste Teil des Plugins, nicht der Code.** Neun der 23
   Befunde betreffen Skripte, die Erfolg melden, ohne das Versprochene zu prüfen —
   zwei davon (R17-04, R17-05) so, dass ein roter Test den Hook passiert.
2. **Der Code selbst ist robust gegen kaputte Eingaben, aber mehrere Ops liefern
   strukturell falsche Ergebnisse** (R17-07, R17-08, R17-09, R17-17): kein Fehler,
   `status: ok`, inhaltlich falsch. Genau die Klasse, die teurer ist als ein Crash.

## Befunde

### P1 — Gate meldet grün, obwohl die Suite rot ist

| ID | Titel | Datei |
|---|---|---|
| R17-04 | Coverage-Gate akzeptiert `rc=1` (= Tests fehlgeschlagen) und parst nur die TOTAL-Zeile | `scripts/pre-commit-hook:828` |
| R17-05 | `['all']` wird durch 7 von 188 Testdateien ersetzt; Label „alle Tests" ist danach immer wahr, der else-Zweig tot | `scripts/pre-commit-hook:743` |

Beide zusammen heißen: Ein roter Test außerhalb der sieben Kerndateien kommt durch den
Hook, und die Ausgabe behauptet dabei „alle Tests bestanden". Heute real eingetreten —
die Suite war rot, das Coverage-Gate meldete ✅ 90 %+.

### P2 — falsche Ergebnisse oder gebrochene Ops

| ID | Titel | Datei | Status |
|---|---|---|---|
| R17-01 | Health-Check meldet dauerhaft `MISSING TOOLS`, weil deferred Tools in `get_tool_definitions()` fehlen | `scripts/health_check.py:349` | verifiziert |
| R17-02 | Laufzeit-Smoke misst den Bootstrap-Python; Reparaturhinweis zeigt auf den falschen Interpreter | `scripts/pre-commit-hook:906` | verifiziert |
| R17-03 | Release-Gate blockiert ohne `PYTHONPATH` (exit 3) mit falschem Reparaturbefehl | `scripts/run_runtime_suite.sh:24` | verifiziert |
| R17-06 | `callers` + `group_by_file=true` → `NameError: _group_by_file` (nie importiert, `# noqa: F821`) | `lsp/call_hierarchy.py:149` | verifiziert |
| R17-07 | `git_diff_file` meldet immer „No uncommitted changes": `git diff -U 3` ist rc 128 | `tools/git.py:479` | verifiziert |
| R17-08 | `git_log_symbol` liefert immer 0 Commits: `-L` + Pathspec wird von git abgelehnt | `tools/git.py:367` | verifiziert |
| R17-09 | `blast_radius` findet keine direkten Caller → `impact: LOW`, „appears unused", Symbolname = Dateiname | `tools/impact.py:283` | verifiziert |
| R17-11 | `callees` (TS/JS) fragt die Spalte der Folgezeile ab → Regex-Fallback liefert fremde Callees | `lsp/call_hierarchy.py:205` | Repro des Subagenten |
| R17-12 | Hängender LSP-Server wird nie erkannt; 15 s pro Request, kein Circuit, Heartbeat liest `_LSP_HEARTBEAT_TIMEOUT` nie | `lsp/bridge/server.py:677` | Code + Repro des Subagenten |
| R17-13 | `version_check` ist grün, wenn eine Quelle fehlt/nicht parst — CI ruft mit `--quiet` | `scripts/version_check.py:53` | Code verifiziert |
| R17-14 | Allowlist gilt pro Check-Name → `security scan` ist dauerhaft freigestellt | `scripts/validate_gate.py:78` | Code verifiziert |
| R17-15 | Secret-Scan blockt nur Private-Key/Zertifikat; `sk-`, `ghp_`, `AKIA`, JWT, DB-URL sind Warnungen | `scripts/pre-commit-hook:281` | Code verifiziert |
| R17-16 | LSP-Checks zielen auf Zeile 889 einer 548-Zeilen-Datei → können nie fehlschlagen | `scripts/health_check.py:269` | verifiziert |

### P3 — Vertrag, Robustheit, Ressourcen

| ID | Titel | Datei |
|---|---|---|
| R17-10 | Array-Enums werden nicht validiert (`unused_finder kinds=['banana']` → ok, leer) | `namespaces.py:561` |
| R17-17 | `timeline` hängt am Prozess-Cwd und diagnostiziert dann falsch „untracked" | `tools/timeline.py:49` |
| R17-18 | `format=panel` bei `dependency_graph` abgewiesen, obwohl der Handler es kann | `namespaces.py:561` |
| R17-19 | `required` sagt nur `path`; echte Minima (line|symbol, query|preset|pattern) fehlen → help und Beispiele nicht lauffähig | `tools/op_meta.py:76` |
| R17-20 | `shutdown()` beendet den `lsp-writer`-Thread nicht (3 Bridges → 3 lebende Threads) | `lsp/bridge/server.py:873` |
| R17-21 | `highlight` meldet 0-basierte Zeilen und Text aus der Vorzeile | `lsp/tools_core.py:185` |
| R17-22 | Änderungen an `scripts/pre-commit-hook` gelten als „nur Dokumentation" | `scripts/pre-commit-hook:1122` |
| R17-23 | `assert_audit` meldet bei 0 Tools „OK" mit Exit 0 | `scripts/assert_audit.py:80` |

## Die gemeinsame Wurzel bei R17-01/02/03

Die Env, in der das Plugin läuft, wird an drei Stellen aus einem **geerbten `PYTHONPATH`**
geraten. Ein Git-Hook erbt ihn nur, wenn der Entwickler aus einer Hermes-Shell committet.
Daraus folgen drei Symptome derselben Ursache:

- Check 14 meldet „Plugin lädt NICHT", obwohl es lädt (R17-02),
- derselbe Check zeigt einen Reparaturbefehl auf den Bootstrap-Python, der die Env nicht
  repariert, sie aber grün aussehen lässt (R17-02),
- das Release-Skript endet ohne `PYTHONPATH` mit exit 3 (R17-03).

Dazu passt R17-01: Auch der Health-Check fragt die Registry über einen Kanal ab, der die
Wahrheit seit der Deferral-Umstellung nicht mehr enthält.

**Empfohlene Richtung:** Die laufende Env einmalig vom Prozess aufzeichnen, der das Plugin
fährt (`sys.executable`, `sys.prefix`, Site-Packages) → eine kleine JSON im Plugin-Data.
Alle Prüfskripte lesen diese Aufzeichnung, fallen auf `PYTHONPATH` zurück und sagen
„nicht ermittelbar", statt zu raten. Kein Nachinstallieren aus einem Tool-Aufruf.

## Geprüft und sauber (nicht erneut prüfen)

| Prüfung | Ergebnis |
|---|---|
| 77 Ops × Default-Args (alle 7 Dispatcher) | alle liefern JSON mit `status`, 0 Vertragsbrüche |
| Typ-Validierung (`line="3"`, `limit=3.7`, `dry_run="true"`) | klare Fehlermeldungen, R12-04 hält — auch im neuen blame-Code |
| `_has_same_payload` (R12-09) | identische Nutzlast → keine neue mtime; Änderung → Write; kaputte Datei → repariert; umgeordnete Datei → kein Write |
| negative `line`/`limit` (R12-08) | sauberer Fehler mit gültigem Bereich |
| `format`-Handling über alle Ops (R12-01) | kein Nicht-JSON im Default-Pfad |
| `_raw` als String (`"false"`) | wird als truthy behandelt → Rohtext statt JSON (INFO, Alias ist nicht im Schema) |
| `max_results=0/-1`, `depth` außerhalb, Batch-Grenzen | wie in Runde 12 dokumentiert |

## Verifikation dieser Runde

```
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 sweep_ops.py        # 77 Ops, 0 Brüche
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 verify_findings.py  # R17-06/07/08/09/10/17/19/21
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 verify_panel_writer.py  # R17-18/20
env -u PYTHONPATH bash scripts/run_runtime_suite.sh                            # R17-03: exit 3
```

Skripte liegen unter `~/.hermes/cache/scratch/bughunt-r17/`; die Subagenten-Berichte als
`A-schema.md`, `B-gates.md`, `C-runtime.md` daneben.

## Fix-Stand (0.6.71)

| Befund | Status |
|---|---|
| R17-01 | **erledigt in 0.6.70** (parallele Session: `get_all_tool_names`) — hier nur der Deferral-Hinweis ergänzt |
| R17-02, R17-03 | gefixt: `/proc`-Quelle vor `PYTHONPATH`, Smoke nur bei bekannter Env, Release-Skript nimmt `HERMES_RUNTIME_*` |
| R17-04, R17-05 | gefixt: `rc=1` bricht ab, `['all']` läuft `tests/` |
| R17-06, R17-07, R17-08, R17-09, R17-17 | gefixt, je mit Test |
| R17-13, R17-14, R17-15, R17-16, R17-22, R17-23 | gefixt, je mit Test |
| R17-10, R17-18, R17-19 | gefixt in 0.6.72: Listen-Enum geprüft, `panel` auch bei op-eigenem `format`, `required+`/Beispiele lauffähig |
| R17-11, R17-21 | gefixt in 0.6.72: Callees-Spalte 0-basiert, Highlight-Text aus der Trefferzeile |
| R17-12, R17-20 | gefixt in 0.6.72: Timeout-Eskalation (`_mark_unresponsive`) beendet hängende Server, Writer-Thread bekommt das Sentinel |

**Alle 23 Befunde der Runde sind damit geschlossen** (0.6.71: P1/P2-Block + Gates,
0.6.72: die sieben P3).

Tests: `tests/test_r17_fixes.py` (48), `tests/test_r14_runtime_env.py` auf den
korrigierten Vertrag gezogen, `tests/test_output_mode.py` auf den R17-18-Vertrag
(panel wird konsumiert, unbekannte Werte bleiben Fehler).

## Vorschlag für die Fix-Reihenfolge (Historie)

1. **R17-04 + R17-05** — das Gate muss zuerst ehrlich sein, sonst ist jeder folgende Fix
   unbewiesen. `--cov-fail-under` + rc-Prüfung; `['all']` wirklich als `tests/` laufen.
2. **R17-01 + R17-02 + R17-03** — eine Env-Aufzeichnung, drei Skripte darauf umstellen.
3. **R17-07, R17-08, R17-09** — `git diff -U3`, `git log -L` ohne Pathspec, blast_radius
   mit Fallback und echtem Symbolnamen.
4. **R17-06, R17-14, R17-15, R17-13, R17-16** — kleine, klar umrissene Fixes.
5. **R17-11, R17-12, R17-20** — LSP-Pfad, braucht eigene Tests.
6. P3-Sammelrunde.

Jeder Fix mit Test, der ohne ihn rot ist; Runde 17 gilt erst als geschlossen, wenn die
Suite bei 0 failed und ≥90 % steht und der Hook aus einer Shell ohne `PYTHONPATH` grün ist.
