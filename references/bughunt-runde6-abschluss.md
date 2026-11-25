# Bug-Hunt Report: /home/jo/.hermes/plugins/code_intel

- **Session:** `a9d759a5-05c`
- **Scope:** comprehensive
- **Status:** closed
- **Started:** 2026-11-23T09:47:39.682362+00:00
- **Findings:** 19

## Summary

Runde 6 abgeschlossen: 19/19 Befunden (0 P0, 1 P1, 14 P2, 4 P3), davon 18 fixed und 1 verified. Sechs Releases: 0.6.43 (LSP didChange, format-Kollision, conftest-ContextVar), 0.6.44 (RLIMIT CPU/AS, LSP-Fehlerklassen strict, Generationen, Env-Allowlist mit Deny-Vorfilter, Pool-Lock), 0.6.45 (dependency_graph JSON/Panel, Coverage-Gate repariert - _fmt.py von 0% auf 92%, TOTAL 84%), 0.6.46 (Brace-Globs, YAML-Regel-Normalisierung), 0.6.47 (Erfolgs-Vertrag symmetrisch: fmt_ok setzt status ok; conftest-Mock spiegelt das Original), 0.6.48 (fmt_report: format=panel wirkt in 8 Berichts-Ops, fmt_json bleibt roh fuer die 5 Ketten), 0.6.49 (autouse-Reset gegen Modus-Leck). Testsuite 3407 -> 3532 passed, 125 neue Tests; jeder Fix per Rueckbau als rot nachgewiesen (7/4/16/9/8/2). Commits e555b4d, c3291ec, 7b1c4e7, 845478f, dcda7a3, 0ed8f9a, 1624b9d. Offen nur noch: Tag/Push (bewusst nicht gemacht).

## Severity Breakdown

- 🟠 **P1:** 1
- 🟡 **P2:** 14
- 🔵 **P3:** 4

## P1 Findings (1)

### 🟠 `[P1]` LSP-Server sieht nie didChange — nach jeder Bearbeitung falsche Zeilennummern/Treffer, ohne Warnung
- **Fundort:** `lsp/bridge/server.py:1140`
- **Beschreibung:** open_document sendet genau einmal textDocument/didOpen mit dem damaligen Dateiinhalt und trägt die URI in _open_documents ein; ein zweiter Aufruf returnt sofort (Early-Return). Es wird NIRGENDS textDocument/didChange gesendet (grep über alle Produktionspfade: kein Treffer), und close_document() hat null Aufrufer.

Folge: Der Server-Kopie ist für die gesamte Bridge-Lebensdauer eingefroren (bis Idle-Timeout 300s/Eviction). Nach jeder Bearbeitung liefern code_definition/code_references/code_highlight/code_diagnostics Ergebnisse auf dem ALTEN Dateistand: falsche Zeilennummern, Referenzen auf gelöschten Code, '0 locations' nach einem Rename, veraltete Diagnostics. Der Nutzer sieht plausible, aber falsche Ergebnisse — ohne jeden Hinweis. Das ist die gefährlichste Klasse: falsches Ergebnis, das wie ein korrektes aussieht.

Fix: Versionszähler pro URI; in open_document vor dem Early-Return mtime/size/sha1 prüfen und bei Abweichung didChange mit version+=1 und vollem Text senden. Alternativ close_document nach jedem Tool-Call (didClose→nächstes didOpen liest frisch). _open_documents-Einträge an die Prozess-Generation binden, damit ein Neustart sie zurücksetzt.
- **Evidenz:** `grep -rn 'didChange|close_document' lsp/ → nur Handler-Zweig in _dispatch (server.py:1027); kein Sender, kein Aufrufer. Early-Return server.py:1140-1142.`
## P2 Findings (14)

### 🟡 `[P2]` Env-Allowlist zu eng — GOPRIVATE/SSL_CERT_FILE/SSH_AUTH_SOCK fehlen, gopls und Corporate-CA scheitern
- **Fundort:** `lsp/bridge/server.py:24`
- **Beschreibung:** Die Env-Allowlist für den Language-Server-Kindprozess umfasst 23 Namen und enthält keine Toolchain-Credentials/CA-Pfade. Nachweislich fehlen: GOPRIVATE, SSL_CERT_FILE, SSH_AUTH_SOCK, GIT_SSL_CAINFO (TSS_LOG wird nur für TS gesetzt, nie durchgereicht).

Folge: gopls kann private Module (git.agentiker.de/... in agentic-shop) nicht laden, weil GOPRIVATE fehlt. Bei Corporate-CA/Proxy bricht jeder HTTPS-Import im Server ab, obwohl die Shell korrekt konfiguriert ist. Die Allowlist entstand als Fix für 'Voll-Env an Language-Server' (0.6.37) und ist jetzt zu eng statt zu weit.

Fix: GOPRIVATE, GONOSUMDB, GONOSUMCHECK, GOPROXY, GOSUMDB, SSL_CERT_FILE, SSL_CERT_DIR, GIT_SSL_CAINFO, SSH_AUTH_SOCK, HTTP(S)_PROXY, NO_PROXY bewusst aufnehmen — nicht pauschal die ganze Umgebung.
- **Evidenz:** `references/runde6-kandidaten.md K2, verifiziert 2026-11-23`
### 🟡 `[P2]` conftest-Mock für _fmt ersetzt jeden Panel durch JSON — 3409 Tests sehen die echte Ausgabe nie
- **Fundort:** `tests/conftest.py:29`
- **Beschreibung:** tests/conftest.py ersetzt sys.modules['code_intel._fmt'] durch ein Mock-Modul, dessen fmt_ok/fmt_err/fmt_info JSON-Strings liefern. Beleg (gleicher Aufruf fmt_ok({'a':1})): echt → '╭──── ✅ Success ────╮ …' (Rich-Panel), Mock → '{"status": "ok", "a": 1}'.

Folge: Kein Test sieht je die echte Tool-Ausgabe. Ob ein Tool JSON, ein Panel oder Prosa liefert — was der Vertrag nach außen ist — bleibt in 3409 Tests unsichtbar. Genau deshalb konnten F16/F18 (usage/pre_llm_call-Format) unbemerkt bleiben.

Fix: Mock nur in den Tests aktivieren, die ihn brauchen (Fixture statt sys.modules-Ersatz beim Import), plus eine kleine Gruppe von Vertragstests gegen die echte _fmt-Ausgabe.
- **Evidenz:** `references/runde6-kandidaten.md K3, verifiziert 2026-11-23`
### 🟡 `[P2]` _glob_to_extensions kennt keine Brace-Globs — '**/*.{ts,tsx}' findet 0 Dateien ohne Warnung
- **Fundort:** `tools/batch.py`
- **Beschreibung:** _glob_to_extensions('**/*.{ts,tsx}') ergibt {'.{ts,tsx}'} statt {'.ts', '.tsx'}. Gegenprobe im Verzeichnis mit a.ts und b.tsx: der resultierende Filter erfasst 0 von 2 Dateien.

Folge: Stiller Totalausfall. Wer globs='**/*.{ts,tsx}' übergibt (übliches Muster), bekommt 'keine Treffer' ohne Fehlermeldung — und hält es für ein korrektes Ergebnis.

Fix: Brace-Expansion in _glob_to_extensions (rekursiv auf {a,b}); wenn nach der Expansion keine Extension übrig bleibt: laute Warnung statt leerer Menge.
- **Evidenz:** `references/runde6-kandidaten.md K4, verifiziert 2026-11-23`
### 🟡 `[P2]` 0.6.42: Dispatcher poppt 'format' — dependency_graph verliert still seinen mermaid/tree-Schalter
- **Fundort:** `namespaces.py:298`
- **Beschreibung:** _make_handler (namespaces.py) poppt in 0.6.42 die Steuerfelder 'format' und '_raw' aus JEDEM Payload, bevor der Op-Handler läuft. Die Op 'dependency_graph' der Gruppe code_graph hat aber einen eigenen, dokumentierten Parameter 'format' mit enum [mermaid, tree] (tools/graph_analysis.py:188-250, args.get('format','mermaid')).

BEWIESEN (Probe /tmp/r6_fmtprobe2.py, venv-python, saubere Umgebung):
  _make_handler('code_graph', ['dependency_graph'], catalog)
  {'op':'dependency_graph','path':'/tmp','format':'tree'}    -> Handler sah {'path':'/tmp'}
  {'op':'dependency_graph','path':'/tmp','format':'mermaid'} -> Handler sah {'path':'/tmp'}
  {'op':'dependency_graph','path':'/tmp'}                    -> Handler sah {'path':'/tmp'}
Alle drei identisch: format erreicht den Handler nie, er fällt auf 'mermaid' zurück.

Folge: code_graph op=dependency_graph format='tree' liefert still ein Mermaid-Diagramm statt des ASCII-Baums — ohne Fehlermeldung. Zusätzlich interpretiert normalize_mode('tree') den Wert als Ausgabemodus und liefert 'json' (nicht in _JSON_VALUES/_PANEL_VALUES, Fallback json).

Live-Gegenprobe: der laufende Hermes-Prozess fährt noch HEAD (0.6.41) — dort kommt format beim Handler an und format='panel' erzeugt '❌ Error: Unknown format: panel. Use mermaid or tree.' Das zeigt die Kollision von der anderen Seite.

Fix: Steuerfelder nicht namensgleich mit Op-Parametern. Entweder eigenes Präfix (_output_mode) oder vor dem Poppen prüfen, ob das Op-Schema den Namen als Parameter führt und ihn dann durchreichen.
- **Evidenz:** `/tmp/r6_fmtprobe2.py gegen namespaces._make_handler; tools/graph_analysis.py:237-250`
### 🟡 `[P2]` conftest-Mock: reset_output_mode ist ein No-Op — JSON-Modus leakt in alle Folgetests (2 rote Tests der Baseline)
- **Fundort:** `tests/conftest.py`
- **Beschreibung:** Der _fmt-Mock in tests/conftest.py implementiert den neuen Ausgabe-Modus als GLOBALES Modul-Attribut _MODE, während reset_output_mode dort ein No-Op ist (lambda token=None: None). Sobald ein Test den Dispatcher mit format='json' oder _raw=True aufruft, bleibt _MODE='json' für den Rest des Prozesses stehen.

BEWIESEN (venv-python, saubere Umgebung):
  pytest tests/test_code_overview.py                      -> 9 passed
  pytest tests/test_output_mode.py tests/test_code_overview.py -> 2 failed
  (TestOverviewPython::test_depth_0_shows_only_top_level, ::test_empty_file)
Damit ist auch der Gesamtlauf rot: 2 failed, 3407 passed — die einzigen zwei roten Tests der echten Baseline.

Folge: Testdateien sind reihenfolgeabhängig. Der Fehler zeigt sich nie isoliert, nur im Gesamtlauf, und wandert unentdeckt in jeden Release. Der echte ContextVar-Pfad ist korrekt (Token + finally in _make_handler) — nur der Mock hebelt ihn aus.

Fix: Den Mock wie das Original implementieren (echter ContextVar + Token-Reset) oder set_output_mode/reset_output_mode im Mock durch echte Implementierung ersetzen; zusätzlich eine autouse-Fixture, die den Modus nach jedem Test zurücksetzt.
- **Evidenz:** `pytest tests/test_output_mode.py tests/test_code_overview.py -q -> 2 failed; isoliert 9 passed`
### 🟡 `[P2]` Heartbeat kann nie fehlschlagen — der 'mark as dead'-Zweig ist toter Code, hängende Server bleiben 'alive'
- **Fundort:** `lsp/bridge/server.py:512`
- **Beschreibung:** _send_heartbeat ruft _send_request(...), das bei Timeout und bei jeder Exception None zurückgibt statt zu werfen. Der except-Zweig, der _alive=False setzen würde, ist damit unerreichbar (toter Code); die Funktion setzt nach dem Aufruf immer _last_activity und gibt True zurück.

Beleg (Subagent, reproduziert): Bridge mit _alive=True und _process=None (jeder Write schlägt fehl) → _send_heartbeat() == True (erwartet: False).

Folge: Ein hängender oder halbtoter Language-Server wird nie als tot erkannt. Jeder Request läuft weiter in den 15s-Timeout, die Bridge bleibt im Pool und meldet 'alive: true'. Dauerhafte 15s-Latenz pro Tool-Call statt Neustart.

Fix: Rückgabewert auswerten: if resp is None: _alive=False; _initialized=False; _reap_process(); return False. Zusätzlich proc.poll() prüfen.
- **Evidenz:** `/home/jo/.hermes/cache/scratch/repro_lsp.py: '[HEARTBEAT] _send_heartbeat()=True (erwartet: False)'`
### 🟡 `[P2]` JSON-RPC-Fehlerantworten werden zu None — Serverfehler sind von 'nichts gefunden' nicht unterscheidbar
- **Fundort:** `lsp/bridge/server.py:1011`
- **Beschreibung:** _dispatch legt bei einer Response ausschließlich msg.get('result') in _responses ab; das Feld 'error' wird verworfen. Eine Fehlerantwort des Servers ('document not open', 'method not found', 'content modified', 'server is indexing') ist damit identisch mit einem leeren Ergebnis. _send_request gibt in allen Fehlerfällen None zurück statt zu unterscheiden.

Folge: Echte Serverfehler erscheinen als '0 Treffer' und lösen den stillen AST-Fallback aus. Der Nutzer bekommt ein anderes (heuristisches) Ergebnis als angefordert, ohne Hinweis; Debugging ist unmöglich, weil nur eine DEBUG-Zeile bleibt.

Fix: In _dispatch bei 'error' in msg ein Fehlerobjekt an den Waiter geben (_errors[req_id]); _send_request unterscheidet Timeout / Prozess-Tod / JSON-RPC-Fehler und loggt error.code+message auf WARNING. Tools geben 'method': 'lsp_error' mit Fehlertext zurück statt kommentarlos zu fallen.
- **Evidenz:** `server.py:1011 self._responses[msg_id] = msg.get("result") — kein Zweig für msg['error']; _send_request:815/818 return None`
### 🟡 `[P2]` Pool-Lock wird über 60-120s dauernde Auto-Install-Subprozesse gehalten — blockiert alle LSP-Calls
- **Fundort:** `lsp/bridge/pool.py:102`
- **Beschreibung:** get_bridge hält self._lock während (a) _auto_install_lsp() einen pip/npm/go/rustup-Subprozess mit Timeout 60-120s startet und (b) bridge.is_alive aufgerufen wird, dessen Property bei Idle-Timeout shutdown() ausführt und darin _send_request('shutdown', timeout=5) wartet. Beides ist Fremd-IO unter einem globalen Lock.

Folge: Ein einziger Auto-Install blockiert JEDEN LSP-Tool-Call im gesamten Hermes-Prozess bis zu 120s; ein idle gewordener Server blockiert bis zu 5s. Parallele Subagenten/Tool-Calls serialisieren sich hinter dem Install und laufen in ihre eigenen Timeouts.

Fix: Lock nur für die Dict-Operationen (Nachschlagen/Einfügen/Eviction) halten; Installation und is_alive/shutdown außerhalb. Muster: unter Lock prüfen+Platzhalter eintragen, Lock freigeben, installieren/starten, Lock erneut nehmen und Ergebnis eintragen (oder pro Key ein eigenes Lock).
- **Evidenz:** `pool.py:102 'with self._lock' bis :160 'return bridge'; subprocess.run in auto_install.py:162 liegt darin`
### 🟡 `[P2]` format='panel' ist für ~14 Ops wirkungslos — sie rufen fmt_json() ohne Modusabfrage
- **Fundort:** `tools/export.py:162`
- **Beschreibung:** Rund 14 Op-Handler rufen fmt_json() ohne Modusabfrage; fmt_json ist nicht modusabhängig (immer json.dumps). set_output_mode('panel') hat dort keine Wirkung.

Betroffen (Subagent 2): tools/export.py:162, tools/metrics.py:220, tools/impact.py:59/138/295/579, tools/capsule.py:206, tools/complexity.py:230/398/425, tools/search_by_error.py:268, tools/unused.py:652, tools/duplicates_extractor.py:348/372/380, tools/graph_analysis.py:61/155.

Beleg: set_output_mode('panel'); code_export_tool(...) → Ausgabe beginnt mit '{' und '"project":' (JSON), kein ANSI/Panel.

Folge: Der dokumentierte Panel-Pfad (format='panel' im Schema, Steering-Text 'format=panel gives the human view') liefert für ~14 Ops weiter JSON — stille Nichterfüllung einer zugesagten Schnittstelle.

Fix: fmt_json modusabhängig machen (json_mode() ? json.dumps : fmt_ok/fmt_table) oder an den Aufrufstellen den Panel-Zweig wählen.
- **Evidenz:** `Subagent 2, Probe: set_output_mode('panel') + code_export_tool -> JSON`
### 🟡 `[P2]` format='json' garantiert kein JSON: dependency_graph liefert rohen Mermaid-/Tree-Text
- **Fundort:** `tools/graph_analysis.py:220`
- **Beschreibung:** Der Handler von dependency_graph gibt g.to_mermaid(...) bzw. g.to_tree() direkt als String zurück, unabhängig von json_mode(). _compact_result parst nur '{'/'[' und lässt Text unverändert.

Beleg: set_output_mode('json'); code_dependency_graph_tool(path=..., format='mermaid') → Ausgabe beginnt mit 'graph LR', is JSON: False.

Folge: Schema und Steering versprechen 'machine-readable data'. Scout/Agent macht json.loads → Fehler bzw. leeres Ergebnis — genau die Fehlerklasse, die 0.6.42 beheben sollte. Zusätzlich greift die 6000-Zeichen-Kompaktierung nicht.

Fix: Im JSON-Modus fmt_json({'format': fmt, 'graph': ...}) liefern; Tree/Mermaid als Feld, nicht als Gesamtresultat.
- **Evidenz:** `Subagent 2, Probe: set_output_mode('json') + code_dependency_graph_tool -> 'graph LR', is JSON: False`
### 🟡 `[P2]` Coverage-Gate läuft nie (--timeout ohne pytest-timeout, exit 4), Schwelle ist 60 statt 90 und non-blocking
- **Fundort:** `scripts/pre-commit-hook:753`
- **Beschreibung:** scripts/pre-commit-hook übergibt `--timeout=60`, aber pytest-timeout ist im venv NICHT installiert (pip list: nur cov 7.1.0, xdist 3.8.0). pytest bricht mit Exit 4 'unrecognized arguments: --timeout=60' ab, bevor Tests laufen.

Beleg: env -u PYTHONPATH .../python -m pytest tests/ -q --cov=code_intel --cov-report=term:skip-covered --cov-config=.coveragerc --timeout=60 → 'error: unrecognized arguments: --timeout=60', exit=4.

Dazu zwei weitere Fehler im Gate: (a) kein TOTAL-Treffer im Output → Zweig 'Coverage-Report nicht gefunden' → return True (stiller Durchlauf); (b) COVERAGE_THRESHOLD ist 60, nicht 90 (Zeile 736), und der Rückgabewert wird an der Aufrufstelle verworfen (Zeile 970, 'non-blocking — nur Warnung').

Folge: Das Coverage-Gate hat noch nie gemessen und kann nicht blockieren. Die Annahme '90%-Gate blockiert den Commit' ist falsch; blockierend sind nur die Tests (run_tests mit -x).

Fix: `--timeout=60` entfernen (oder pytest-timeout in die Dev-Abhängigkeiten), returncode != 0 und != 124 als Fehler melden statt schweigen, Schwelle auf den gewollten Wert setzen, `if not check_coverage(staged): return 1`.
- **Evidenz:** `Subagent 3: exit=4 'unrecognized arguments: --timeout=60'; scripts/pre-commit-hook:736 (60), :753-760, :763-772, :970`
### 🟡 `[P2]` Mock erfindet status:'ok' — 119 Assertions prüfen den Mock, nicht den Vertrag (Erfolg ohne Status, Fehler mit)
- **Fundort:** `tests/conftest.py:35`
- **Beschreibung:** Das echte fmt_ok gibt im JSON-Modus fmt_json(data) zurück — OHNE Statusfeld (Beleg: fmt_ok({'path':'x.py'}) → '{\\n  \"path\": \"x.py\"\\n}'). Nur fmt_err/fmt_warn/fmt_info setzen 'status'. Der conftest-Mock mischt dagegen IMMER {'status':'ok'} unter.

Folge: Erfolgs-Antworten haben in Produktion KEIN Statusfeld, Fehler-Antworten schon — ein Agent, der auf data['status'] verzweigt, funktioniert bei Fehlern und bricht bei Erfolg. Die Tests können das nicht zeigen, weil der Mock den fehlenden Vertragsteil liefert. Rund 119 Assertions prüfen damit den Mock statt den Vertrag (u.a. tests/test_batch.py:357 gegen tools/batch.py:490-509, tests/test_symbols.py:452).

Fix: Mock an den echten Vertrag angleichen (kein Status-Inject) und die Assertions auf echte Felder umstellen. Falls 'status' im Produkt gewünscht ist: in fmt_ok (JSON-Zweig) ergänzen und im Mock nur spiegeln — nicht erfinden.
- **Evidenz:** `Subagent 3: echtes fmt_ok -> kein status; Mock -> {"status":"ok",...}; 119 betroffene Assertions`
### 🟡 `[P2]` RLIMIT_AS 4GB verhindert JVM-Server (jdtls) und widerspricht maxTsServerMemory=8192
- **Fundort:** `lsp/bridge/server.py:601`
- **Beschreibung:** Der Adressraum des Kindprozesses wird auf 4GB begrenzt (RLIMIT_AS), während der TS-Server über initializationOptions angewiesen wird, bis zu 8GB Heap zu nutzen (maxTsServerMemory: 8192). Die JVM reserviert Heap + Metaspace + Code-Cache + Thread-Stacks als virtuellen Adressraum; mit Default -Xmx (1/4 RAM) liegt die Reservierung über 4GB und die VM startet nicht.

Beleg (Subagent): subprocess.run(['java','-version'], preexec_fn=lambda: setrlimit(RLIMIT_AS, 4GB)) → rc=1, leerer stderr; mit ['java','-Xmx512m','-version'] → rc=0 (OpenJDK 21.0.13). Die Bridge übergibt kein -Xmx.

Folge: java-language-server/jdtls startet auf Maschinen mit >=16GB RAM grundsätzlich nicht; tsserver läuft auf großen Monorepos in einen OOM-Kill, obwohl er mehr Heap will. In beiden Fällen bleibt nur 'LSP server unavailable' plus AST-Fallback, ohne erkennbare Ursache (die JVM-Meldung landet in der stderr-Datei).

Fix: RLIMIT_AS auf 8-12GB anheben oder entfernen und stattdessen RLIMIT_DATA/RSS-Überwachung nutzen; pro Sprache konfigurierbar. maxTsServerMemory an das AS-Limit koppeln, damit sich beide Werte nicht widersprechen.
- **Evidenz:** `Subagent 1: java -version unter RLIMIT_AS=4GB -> rc=1; mit -Xmx512m -> rc=0`
### 🟡 `[P2]` Coverage-Attribution falsch: _fmt.py zeigt 0% obwohl 45 echte Tests laufen (source=code_intel nicht auflösbar)
- **Fundort:** `.coveragerc:2`
- **Beschreibung:** --cov=code_intel / source = code_intel wird als MODULNAME aufgelöst. Aus dem Paketverzeichnis heraus ist code_intel nicht importierbar (cwd IST das Paket, kein Unterordner; der Editable-Finder in site-packages hat ein leeres MAPPING: __editable___agentiker_code_intel_plugin_0_1_12_finder.py:9 'MAPPING = {}'). coverage kann die Quelle nicht auflösen, berichtet die Datei trotzdem (133 Stmts, alle 'missing') und ordnet die tatsächlich ausgeführten Zeilen nicht zu.

Beleg: 45 Tests in tests/test_fmt.py laufen gegen das echte _fmt.py, im Report steht _fmt.py aber bei 0% (133/133 missing). Mit absolutem Pfad als source: _fmt.py 77% (Einzeldatei), 92% (Suite); Package-Quote dann ~83% statt der gemeldeten 82%.

Folge: Die Coverage-Zahl ist zu niedrig und die Attribution falsch — Module, die gut getestet sind, erscheinen als ungetestet. tests/test_fmt.py:24-32 behauptet im Docstring sogar, die Attribution funktioniere (verhindert, dass der Messfehler bemerkt wird). tests/test_formatters.py testet daneben ausschließlich den conftest-Mock.

Fix: .coveragerc: source = . (bzw. absoluten Pfad) oder [paths]-Mapping + --cov=/home/jo/.hermes/plugins/code_intel. Danach test_fmt.py-Docstring korrigieren und einen Regressionscheck auf executed_lines für _fmt.py ergänzen.
- **Evidenz:** `Subagent 3: --source=code_intel -> _fmt.py 0%; --source=<absoluter Pfad> -> 77%/92%`
## P3 Findings (4)

### 🟢 `[P3]` RLIMIT_CPU=60 ist ein Lebenszeitbudget — Language-Server stirbt mit SIGXCPU, Aufrufer sieht nur Timeout
- **Fundort:** `lsp/bridge/server.py:606`
- **Beschreibung:** lsp/bridge/server.py setzt im Kindprozess RLIMIT_CPU=(60,60). Ein Language-Server, der mehr als 60 s CPU-Zeit braucht (pyright-Index bei großen TS-Projekten, gopls bei Monorepos), stirbt mitten im Betrieb mit SIGXCPU. _reap_process() räumt auf und loggt nur in die stderr-Datei; der Aufrufer sieht ausschließlich einen Request-Timeout und kann SIGXCPU nicht von 'Server hängt' unterscheiden.

Beleg (Runde 6, /tmp/r6_probe.py): Prozess mit RLIMIT_CPU=(1,1) ohne Signal-Handler → tödliches Signal 24 (SIGXCPU), Laufzeit 1,0 s. Mit eigenem SIGXCPU-Handler greift der Handler (rc=99).

Fix: Hard-Limit höher als Soft-Limit ((120,180)) oder konfigurierbar; im Timeout-Fehler exitcode/_stderr_tail() mitgeben.
- **Evidenz:** `references/runde6-kandidaten.md K1, verifiziert 2026-11-23 mit /tmp/r6_probe.py`
### 🟢 `[P3]` YAML-Typ-Coercion in Migrationsregeln — unquotiertes 'pattern: 1' bricht den Lauf mit TypeError ohne Regelindex
- **Fundort:** `tools/migration.py`
- **Beschreibung:** _load_rules_from_yaml gibt data['rules'] unverändert zurück; yaml.safe_load('pattern: 1') liefert int.

Beleg: Regeldatei mit pattern: 1 / rewrite: 2 → TypeError: 'int' object is not subscriptable. Dieselbe Regel als String (pattern: '1') läuft sauber durch.

Folge: Ein unquotierter YAML-Wert (Zahl, true, null) bricht den ganzen Lauf mit einem TypeError ab, der keine Zeile und keine Regel nennt.

Fix: Beim Laden str() auf pattern/rewrite/file_glob-Werte anwenden, None ablehnen, Fehler mit Regelindex melden.
- **Evidenz:** `references/runde6-kandidaten.md K5, verifiziert 2026-11-23`
### 🟢 `[P3]` Reader-Thread-Race: finally der alten Generation kann frisch gestarteten Server als tot markieren (unbelegt)
- **Fundort:** `lsp/bridge/server.py:648`
- **Beschreibung:** _reader_thread's finally setzt unbedingt self._alive = False; ein Generationszähler fehlt. Theorie: Stirbt der alte Prozess, während bereits ein neuer start() läuft, markiert das finally des alten Threads den frischen Server als tot → jeder weitere Request scheitert mit 'LSP not running', obwohl der Prozess lebt.

Status: VERDACHT — nicht provoziert (Timing). Beleg wäre ein Test mit künstlich verzögertem finally (z. B. threading.Event im Reader).

Fix: Generationszähler pro start(); das finally darf nur den Zustand seiner eigenen Generation zurücksetzen.
- **Evidenz:** `references/runde6-kandidaten.md K6 — Verdacht, nicht reproduziert`
### 🟢 `[P3]` cleanup_stale_bridges ist ein garantierter No-op — _last_used wird nie geschrieben, liefert immer 0
- **Fundort:** `lsp/bridge/pool.py:186`
- **Beschreibung:** cleanup_stale_bridges liest bridge._last_used (Default 0.0) bzw. bridge._start_time (Feld existiert nicht) und überspringt jeden Eintrag mit age==0. _last_used wird NIRGENDS im Code geschrieben (nur deklariert), also ist age immer 0 und die Bedingung 'if age and ...' nie wahr. Zusätzlich mischt die Funktion time.time() mit den monotonic()-Zeitstempeln der Bridge.

Beleg (Subagent, reproduziert): Manager mit einem Bridge-Eintrag (_alive=False, _last_used=0.0), cleanup_stale_bridges(max_age=1) → entfernt=0 (erwartet: 1), Eintrag bleibt im Pool.

Folge: Idle-Bridges werden nie über diesen Pfad aufgeräumt; nur die Nebenwirkung von is_alive (Idle-Timeout) räumt auf, und die greift ausschließlich beim nächsten get_bridge. Der Aufruf liefert immer 0 und suggeriert Erfolg — stiller Ausfall der Aufräumfunktion.

Fix: _last_used in jedem erfolgreichen Request/Notification setzen (oder auf _last_activity umstellen, das bereits gepflegt wird) und durchgehend time.monotonic() vergleichen. Test ergänzen, der einen alten Eintrag einfügt und Entfernung erwartet.
- **Evidenz:** `Subagent 1, repro_lsp.py: '[CLEANUP] entfernt=0 (erwartet: 1), noch im Pool=True'`