# Bug-Hunt Runde 5 — scout

**Stand:** 2026-12-03 · Plugin `/home/jo/dev/plugins/scout` · Version `0.6.27` (Commit `4ccd775`) · Arbeitsbaum clean
**Gegenstand:** die neue Modulstruktur (drei Dispatcher, `tools/`-Layer je Domäne, `shared/`, `namespaces.py`) und die Fixwelle `0.6.21 → 0.6.27` (11 Commits, 38 Dateien, 1847+/198-)
**Auftrag:** finden und belegen, nicht fixen. Keine Änderung am Repo außer diesem Dokument.
**Session:** `50d3aa97-977`

## Methode

1. **Baseline zuerst.** Volle Suite, Gate-Skripte, Registrierung, Schema-Budget — damit jeder Fund gegen einen bekannten grünen Stand messbar ist.
2. **Vier parallele Tiefenpässe** (Subagenten, je eigener Frischprozess und eigenes `SCOUT_DATA_DIR`):
   A Dispatcher/Registry/namespaces/_fmt · B bughunt-Kern · C research+shared · D Diff-Audit der Fixwelle.
3. **Gegenprobe im Hauptprozess** für alle P1 und für jeden Fund, der eine ganze Domäne betrifft.
4. **Preset-Scan** (`patterns=['security']`) als Vorsortierung, danach Triage.
5. Runden 1–4 wurden vorher gelesen; was dort steht, ist nur dann erneut gemeldet, wenn der Beleg zeigt, dass der Fix nicht wirkt (Spalte **Reg.** = Regression).

## Baseline und Gates

| Messung | Ergebnis |
|---|---|
| Suite **mit** `data/` | 2990 passed, 41 skipped |
| Suite **ohne** `data/` (frischer Checkout) | 2838 passed, **47 failed, 105 errors** |
| Contract-Lint | 50 Tools, 0 Verstöße |
| Registry-Drift (`gen_tool_registry --check`) | 0 Drift, 50 Tools |
| Schema-Budget | 17.405 Zeichen ≈ 4.351 von 4.900 Tokens |
| Preset-Scan `security` | 37 Treffer, alle Test-Fixtures → 37× `false_positive` |

Die Gates sind grün. Das ist der Grund, warum die Befunde unten nicht vom Gate gefunden wurden: sie liegen sämtlich außerhalb dessen, was Lint, Registry und Schema prüfen (Verhalten, nicht Form).

## Ergebnis in Zahlen

**53 Befunde:** 4× P1, 27× P2, 22× P3. **15 davon sind Regressionen oder unvollständige Fixes aus der Runde-4-Welle.**

## P1 — falsches Ergebnis oder Ausfall im Normalfall

### R5-01 · Die Pattern- und Rule-Bibliothek ist nicht versioniert
`data/` steht in `.gitignore` (`/data/`, `/data/patterns/`) und fehlt im Repo: 26 Dateien, 804 KB (`patterns/`: top100, owasp, semgrep, nextjs, react, medusa; `rules/`: language, testing, package_manager, backend, frontend, database, ci, infra, ui_library).
**Beleg:** ohne `data/` fällt die Suite auf 47 failed + 105 errors (6 Testdateien, alle Pattern-Loader). Zur Laufzeit liest `FrameworkDetector` `data/rules` über `DEFAULT_YAML_RULES_DIR`; gemessen **734 Detektoren mit YAML gegen 39 ohne** — 95 % der Framework-Erkennung hängen an einem Verzeichnis, das kein Checkout mitbringt. Fehlt es, greift `logger.warning` und es laufen still nur die Python-Detektoren.
**Fix:** `data/rules` und `data/patterns` einchecken (oder als Paketdaten mitliefern) und im Pre-Commit prüfen, dass beide Verzeichnisse nicht leer sind.

### R5-02 · Gemergtes `items.enum` stammt von einem fremden Op — `analysis(op='security')` liefert nie Vulnerabilities
`namespaces.py:148` kopiert `items` des ersten Ops; der Enum-Merge (143–145, 167–179) betrachtet nur Property-`enum`, nie `items.enum`.
**Beleg:** beworben wird `kinds: {items.enum: [imports, functions, errors, all], description: "Dead code types: ..."}` — das ist `analysis_deadcode`. `analysis_security` braucht `[errors, vulnerabilities, all]`. Aufruf auf ein Verzeichnis mit `eval(user)` und einem API-Key:
`kinds=['functions'] → vulnerabilities_found=0` · `['imports'] → 0` · `['all'] → 2` · `['vulnerabilities'] → 1`.
Der einzige Wert, der den Vulnerability-Scan auslöst, fehlt im beworbenen Enum; die beworbenen Werte erzeugen ein sauberes Null-Ergebnis.
**Fix:** `items`/`items.enum` mit derselben Konfliktlogik wie `enum` behandeln.

### R5-03 · Fix-Prompt setzt `finding.file` ungequotet in eine Shell-Zeile
`bughunt/bughunt_fix.py:50`: `verify_cmd = f"python3 -c \"compile(open('{file_path}')...)\""`. Der Prompt fordert den Agenten auf, genau diese Zeile auszuführen; `file` kommt ungeprüft aus dem Finding (Scan-Treffer in einem Fremd-Repo). Ein Dateiname mit `'` bricht aus dem Quoting aus, `$()` wird in einer Shell ausgewertet. Zusätzlich fehlt jede Pfadprüfung gegen das Session-Projekt (`file=/etc/passwd` wird übernommen).
**Beleg:** Kind-Probe führte die Prompt-Zeile mit einem `$(touch …)`-Dateinamen aus und erhielt die Marker-Datei; im Hauptprozess die Konstruktion gelesen und bestätigt.
**Fix:** Kommando als argv-Liste ohne Shell, `file` gegen das Projekt validieren.

### R5-04 · Teilfragen-Lücken werden immer erfunden — Auto-Recherche endet grundlos „partial“
`research/orchestrator.py:227` übergibt `extract_findings(page, plan.query)`; jedes Finding trägt damit die Hauptfrage in `f.query` (`orchestrator.py:139`). Die Lückenprüfung `sub_query.lower() in f.query.lower()` (Zeile 237) ist damit für jede echte Teilfrage falsch.
**Beleg:** Kind-Probe mit drei echten Fundstellen → `gaps=['keine Fundstelle fuer Teilfrage: …']`, `status='partial'`; Code im Hauptprozess bestätigt. `depth=4` startet eine zweite Runde gegen diese erfundenen Lücken.
**Fix:** Finding mit seiner erzeugenden Teilfrage markieren und Lücken nach Runde 2 neu bewerten.

## P2 — falsches Ergebnis im Randfall oder gebrochener Vertrag

| Nr | Befund | Ort | Reg. |
|---|---|---|---|
| R5-05 | Hooks erkennen die Dispatcher `analysis`/`research` nicht (nur `bughunt`): Tracker leer, F3-Auto-Findings tot | `bughunt/bughunt_hooks.py:215`, `research/research_hooks.py:152` | ✔ |
| R5-06 | Usage-Log schreibt `op: null` in jede Scout-Zeile (liest `arguments`, der Host sendet `args`) — 1158/1158 Zeilen betroffen | `shared/usage.py:41-52` | ✔ |
| R5-07 | Firecrawl-Zähler bleibt 0: Host-Name ist `mcp__firecrawl__…`, Hook kennt nur `mcp_firecrawl_…` | `research/research_hooks.py:166` | |
| R5-08 | grep-Timeout verwirft alle Teiltreffer; der R4-19-Zweig „UNVOLLSTÄNDIG, Teiltreffer" ist unerreichbar (0.05 s Timeout: 185.196 Zeilen → 0 Treffer) | `shared/grep_batch.py:373,411` | ✔ |
| R5-09 | `\s`/`\S` als „ERE-only" fehlklassifiziert (GNU grep liest sie wie Python) → 27 von 67 Patterns laufen einzeln über den ganzen Baum, je mit eigenem Timeout | `shared/grep_batch.py:189` | ✔ |
| R5-10 | Ungültiger Glob verwirft den Dateifilter still (scannt den ganzen Baum) und wird als „UNVOLLSTÄNDIG" bzw. „KEINE Aussage" beschriftet | `shared/grep_batch.py:299` | ✔ |
| R5-11 | Dispatcher prüft keine Enum-Werte: `severity='P9'` → `status: ok`, leere Liste | `namespaces.py:256-279` | |
| R5-12 | Parameter, die der gewählte Op nicht kennt, werden geschluckt: `severty='P0'` hebt den Filter unbemerkt auf | `namespaces.py:244-279` | |
| R5-13 | JSON-Report zählt geschlossene Findings mit, Markdown nicht — derselbe Report, zwei Zahlen (JSON ist Default) | `bughunt/tools/session.py:273` | ✔ |
| R5-14 | Auto-Findings landen in der aktiven Session eines **fremden** Projekts (Projektvergleich wird übersprungen, sobald irgendeine Session aktiv ist) | `bughunt/bughunt_hooks.py:160` | |
| R5-15 | `load_session` akzeptiert Nicht-Dicts in `findings` → list/report/stats werfen `AttributeError` | `bughunt/core/persistence.py:198` | ✔ |
| R5-16 | `scan_count` als String (Altbestand) macht die Session dauerhaft unscannbar (`TypeError`) | `bughunt/tools/scan.py:237` | |
| R5-17 | Parallele Scans derselben Session erzeugen doppelte Findings (Merge gruppiert nur über `id`) | `bughunt/core/persistence.py:147` | |
| R5-18 | Cap zählt Kandidaten statt neu angelegter Findings — 500 Alt-Dubletten verdrängen jeden neuen Fund, dauerhaft | `bughunt/tools/scan.py:117` | |
| R5-19 | Session-Ende überschreibt ein gespeichertes Result mit leerem Partial (12 Findings → 0), weil nur `plan_path.exists()` geprüft wird | `research/research_hooks.py:222` | |
| R5-20 | Migration nutzt `/home/jo/.hermes/data/scout` auch bei fremdem `HERMES_HOME` und löscht die Quelle | `shared/paths.py:41` | |
| R5-21 | `_write_json` nicht atomar: paralleler Leser sieht 344× leer/kaputt bei einer 1,1-MB-Datei; `research_export` rät dann zum Löschen | `research/tools/base.py:51` | |
| R5-22 | Store-Ausfall beim Session-Ende lässt die Analysis-Session aktiv (kein Reset) — nächste Turns landen in der alten Session | `shared/memory.py:463` | |
| R5-23 | Fetcher stürzt bei `metadata=null` ab (`AttributeError`), der Fehler erscheint als „keine Fundstelle" | `research/fetcher.py:136` | |
| R5-24 | `research_search` findet einen laufenden Plan nicht, solange keine Results existieren (BM25 mit avgdl=0) | `research/tools/search.py:216` | |
| R5-25 | Datumsfilter ohne Offset (`2026-12-04`) wird still ignoriert (naive vs. aware, TypeError verschluckt) | `research/tools/search.py:176` | |
| R5-26 | 56 Verweise auf Legacy-Toolnamen in 42 von 50 Beschreibungen; im Default-Surface existieren nur 3 Tools | `bughunt/data/tool_schemas.json:346` u. a. | |
| R5-27 | Start-Check warnt auf jedem frischen Profil falsch „Persistenz inaktiv" (Read-only-Open statt RW) | `__init__.py:197-202` | ✔ |
| R5-28 | `SKILL.md` dokumentiert den in R4 gefixten Report-Bug weiter und rät, den Report zu umgehen | `skills/SKILL.md:148` | ✔ |
| R5-29 | `SKILL.md` sagt, `evidence` gebe es nicht mehr — der R4-01-Fix bleibt für den Agenten wirkungslos | `skills/SKILL.md:271` | ✔ |
| R5-30 | Regressionstest für R4-09 ist vakuum: Fix entfernt → Test bleibt grün (monkeypatcht PRESETS und Zähler) | `tests/test_r4_fix_stufe4.py:111` | ✔ |
| R5-31 | `shared/pattern_loader.py` (419 Zeilen) hat keinen Produktionsnutzer; Default `"data/patterns"` ist relativ → im Gateway-CWD 0 Patterns, ohne Fehler | `shared/pattern_loader.py:128` | |

## P3 — Kosmetik, Doku, Testschuld

| Nr | Befund | Ort |
|---|---|---|
| R5-32 | `wont_fix` fehlt in der Dubletten-Ausnahmeliste — Re-Fund wird still verschluckt (Docstring sagt das Gegenteil) | `bughunt/core/model.py:168` |
| R5-33 | `session_context` zählt abgeschlossene Findings als offen | `bughunt/bughunt_hooks.py:82` |
| R5-34 | Nur `resolve_preset` lädt die Pattern-Daten; `list_presets`/`list_categories`/`get_pattern` bleiben auf frischer Instanz leer | `bughunt/bughunt_patterns.py:49` |
| R5-35 | Hook verwirft jedes Ergebnis, in dessen ersten 200 Zeichen „error" steht (trifft Feldnamen) | `bughunt/bughunt_hooks.py:245` |
| R5-36 | `stats.top_files` zählt weiter geschlossene Findings, `by_severity` nicht | `bughunt/tools/session.py:344` |
| R5-37 | `close.closed_findings` und `counts_by_severity` nutzen verschiedene Statusmengen | `bughunt/tools/session.py:166` |
| R5-38 | `findings_truncated` bedeutet bei `auto_add_findings=false` „nicht gespeichert", nicht „abgeschnitten" | `bughunt/tools/scan.py:158` |
| R5-39 | Zwei Tests hängen an absoluten Pfaden außerhalb des Repos (`/home/jo/.hermes/plugins/...`) | `tests/test_r4_fix_stufe2.py:63`, `stufe4.py:91` |
| R5-40 | `packages=[]` baut ein Wheel ohne Code: `pip install .` liefert ein importloses Dist (Build ist repariert, der Standardweg nicht) | `pyproject.toml:12-21` |
| R5-41 | `_run_single` meldet einen gescheiterten `grep -F`-Lauf als „Keine Treffer" (Status bleibt leer) | `shared/grep_batch.py:377` |
| R5-42 | 4xx/5xx-Scrapes gelten als erfolgreich gelesene Quellen (`Page.ok` ignoriert `status`) | `research/fetcher.py:55,136` |
| R5-43 | CSV-Batch-Export quotet nicht — Semikolon/Zeilenumbruch zerlegt die Zeilen (9 statt 7 Felder) | `research/tools/export.py:482` |
| R5-44 | `grep_batch` überspringt symlinkte Dateien (`-r`), `regex_batch` findet sie — 12 vs. 19 Zeilen im Plugin-Repo | `shared/grep_batch.py:370` |
| R5-45 | Ungültiges Regex-Muster liefert weiter still „Keine Treffer" (R4-06 als behoben markiert) | `shared/regex_scan.py:112` |
| R5-46 | `\A`/`\Z` fehlen in der ERE-Markerliste — R4-18 erfindet dort weiter Treffer | `shared/grep_batch.py:189` |
| R5-47 | `op`-Enum listet nur Kurznamen, die Beschreibung erlaubt ausdrücklich den vollen Toolnamen | `namespaces.py:196` |
| R5-48 | Beschreibungs-Konflikte im Merge bleiben ohne Marker (`status`, `path` bewerben die Semantik eines fremden Ops) | `namespaces.py:146` |
| R5-49 | `legacy_coverage` ist toter Code und würde fehlende Ops wegen gleicher Kurznamen nicht finden | `namespaces.py:327` |
| R5-50 | `memory.on_post_tool_call` ist als Hook registriert, macht nur ein Debug-Log und kennt den Dispatcher nicht | `shared/memory.py:420` |
| R5-51 | Docstring zählt 42 Legacy-Namen, registriert sind 50 | `shared/usage.py:37` |
| R5-52 | `scripts/gen_manifest_capabilities.py --help` schreibt sofort `plugin.yaml` (kein argparse) | `scripts/gen_manifest_capabilities.py` |
| R5-53 | 41 Tests dauerhaft geskippt, überwiegend „Mock-Konflikt mit Root-Conftest" — darunter Error-Path- und Timeout-Tests | `tests/test_analysis/test_analysis_tools.py` u. a. |

## Regressionen aus der Fixwelle (R5-05/06/08/09/10/13/15/27/28/29/30, R5-45/46)

Die Welle hat mehr repariert als gebrochen, aber ein Muster ist erkennbar und für Runde 6 wichtig:

1. **Der Fix wurde auf der falschen Ebene getestet.** R5-30 ist der Musterfall: der Test monkeypatcht die Funktion, die er prüfen soll. R5-13/R5-26 zeigen dasselbe — geprüft wurde die Methode (`findings_count(only_open=True)`), nicht ihr Aufruf im Report.
2. **Ein Statuskanal wurde eingeführt, aber nicht angeschlossen.** R5-08: `_run_grep` bewahrt Teiltreffer, beide Aufrufer werfen sie vor der Zuordnung weg. Die neue Meldung ist unerreichbar.
3. **Die Meldung wurde angepasst, die Ursache nicht.** R5-09/R5-10: `invalid_glob` und `\s` sind jetzt *beschriftet*, aber die Einordnung (UNVOLLSTÄNDIG / ERE-only) bleibt falsch.
4. **Doku zieht nicht mit.** R5-28/R5-29: `SKILL.md` beschreibt zwei gerade behobene Zustände und rät zu einem Workaround, der jetzt schadet.

## Was Runde 5 nicht gefunden hat (bewusst geprüft, ohne Befund)

Direkt-Aufruf und Dispatcher liefern für `bug_hunt_list`, `bug_hunt_report`, `analysis_trend` byte-identische Ergebnisse; Fehlbedienung (unbekannter/leerer `op`, falscher Typ, `depth='3'`) liefert JSON-Fehler ohne Traceback. `resolve_preset('all')=67` im Frischprozess. Statuskanal unterscheidet `timeout`/`missing_path`/`unreadable` korrekt. `replace_origins` ist idempotent, `read_only`-Close sauber. SSRF-Policy in `research_verify` greift. `paths.resolve_data_root` bevorzugt Env korrekt. Alias-Tabelle (69 Einträge) löst ausnahmslos gegen die echten code_intel-Gruppen auf. Atomare Writes und Session-Lock verhindern halb geschriebene Dateien. `shared/cache.py` behauptet Thread-Sicherheit ohne Lock; mit 8 Threads/160k Operationen nicht reproduzierbar → kein Befund.

## Empfohlene Reihenfolge für Runde 6

1. **R5-01, R5-03, R5-04, R5-02** — die vier P1, in dieser Reihenfolge (Datenbasis, Sicherheit, falsches Ergebnis, Vertrag).
2. **R5-13, R5-05, R5-06, R5-08** — Zählungen und Hooks, weil sie jede weitere Messung verfälschen.
3. **R5-28/R5-29/R5-30** — Doku und Testgüte, bevor neue Fixes darauf aufbauen.
4. Rest nach Aufwand; R5-40 vor der nächsten Veröffentlichung entscheiden (Wheel ohne Code ist Absicht, muss aber im README stehen).

---

## Runde 6 — Fix-Status (0.6.28, Commit `b910605`)

**Alle 4 P1 und alle 27 P2 sind behoben.** Jeder Fix hat einen Test, der ohne
ihn rot ist — geprüft durch Rücknahme des Fixes und erneuten Lauf (R5-30-Praxis:
Test auf der Ebene des Fehlers, nicht auf der gemockten Funktion).

Von den 22 P3 sind 21 mitbehoben (R5-32…R5-52); jede Zeile steht im CHANGELOG
unter 0.6.28. **Offen bleibt nur R5-53** (41 dauerhaft geskippte Tests,
überwiegend „Mock-Konflikt mit Root-Conftest") — reine Testschuld, kein
Verhaltensfehler, gehört in eine eigene Aufräumrunde.

Zusatzbefund beim Release: `.coveragerc` zeigte mit `source =
/home/jo/.hermes/plugins/scout` auf das Live-Verzeichnis. Im Repo gemessen war
die ausgeführte Datei eine andere als die Quelle — das Coverage-Gate stand auf
0 % und blockierte jeden Code-Commit (dieselbe Klasse wie R5-39). Jetzt
`source = .`, Ist-Stand 95,25 %.

Suite nach der Runde: **3086 passed, 41 skipped** (vorher 2990), Schema-Budget
4.442 von 4.900 Tokens.
