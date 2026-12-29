---
name: bughunt
description: "Bug-Hunt in agentiker-code-intel: Scan-Presets, Triage, Fix-Pipeline (Dispatcher bughunt)."
version: 0.6.167
author: agentiker
license: MIT
metadata:
  hermes:
    tags: [bughunt, patterns, security, code-analysis]
    related_skills: [plan-follow, code-intel-plugin-maintenance, hermes-plugin-development]
---

# Bug-Hunt (Dispatcher ``bughunt`` in agentiker-code-intel)

Seit code_intel 0.6.154 lebt die fruehere Scout-Bughunt-Domain in
``agentiker-code-intel`` als 8. Namespace-Dispatcher ``bughunt`` (14 Ops,
67 Patterns). Aufrufe bleiben ``bughunt(op="start"|"scan"|...)``; die
Legacy-Einzelnamen ``bug_hunt_*`` gibt es nur mit
``CODE_INTEL_NAMESPACES=0``. Entscheidungen und Mapping:
``code_intel/references/bughunt-merge-plan.md``.

Historische Rundenberichte und Scout-Doku liegen unter
``code_intel/references/bughunt-legacy/``.

Seit dem Merge (0.6.154) ist Scout archiviert; die frueheren Domaenen analysis
(→ code_intel) und research (→ Firecrawl + fts5_memory) sind anderweitig
aufgegangen. Dieser Abschnitt beschreibt den Bug-Hunt-Dispatcher `bughunt`
(Shared Pattern Pipeline, 67 Built-in-Patterns, 14 Ops).

## Aktueller Aufbau (code_intel 0.6.154)

```
code_intel/
├── __init__.py                 # registriert 8 Dispatcher (inkl. bughunt) + Hooks
├── hooks.py                    # Intent-Hinweis (bughunt) im pre_llm_call
├── namespaces.py               # GROUPS['bughunt'] (14 Ops), Legacy bug_hunt_*
└── bughunt/
    ├── bughunt_core.py / bughunt_tools.py / bughunt_hooks.py
    ├── bughunt_scanrunner.py / bughunt_patterns.py / bughunt_fix.py
    ├── core/                   # model, persistence, tracking, baseline, patterns, diffscope
    ├── tools/                  # 14 op-Handler (start, finding, scan, triage, …)
    ├── data/                   # patterns_data.json (67 Patterns), tool_schemas.json
    └── _compat/                # aus Scout geerbte Helfer: paths, patterns, grep_batch,
                                #   memory, registry, tool_call, usage, intent, regex_scan …
```

Datenwurzel: `~/.hermes/plugin-data/agentiker-code-intel/bughunt/` mit
`sessions/`, `patterns/`, `exports/` (`BUGHUNT_DATA_DIR`; Altname
`SCOUT_DATA_DIR` und Altbestand `agentiker-scout/bughunt/*` werden weiter
gelesen bzw. einmalig kopiert). Schema-/Op-Details:
`bughunt/data/tool_schemas.json`, Entscheidungen:
`code_intel/references/bughunt-merge-plan.md`.

## Pattern Pipeline

```
bughunt(op="close") → _auto_deduce_patterns() → shared/patterns.save_pattern()
                                                      │
                             naechster bughunt(op="scan") nutzt das neue Pattern
```

Code-Scan-Strecken (analysis) gibt es nicht mehr;
`code_review(op="security_scan")` ist die Quelle. Web-Recherche
laeuft ueber Firecrawl MCP (`firecrawl_search`, `firecrawl_scrape`,
`firecrawl_extract`) plus fts5_memory (scope `research`).

## Tools (1 Dispatcher, 14 Ops)

Seit der Konsolidierung (0.6.71) gibt es **einen Namespace-Dispatcher**
(`bughunt` 14 Ops); er ging 0.6.5 aus den Einzel-Tools hervor (Analogie zu
code_intel v0.6.25). Der Dispatcher nimmt `op` plus die Parameter des gewaehlten
Ops. **Ob du ihn direkt aufrufst oder ueber `tool_call`, entscheidet nicht das
Plugin, sondern `tools.tool_search.enabled` in der config:** `off` = alle
Plugin-Tools liegen eager im Set und werden direkt aufgerufen (`tool_call`
existiert dann gar nicht), `auto`/`on` = deferred über die Bridge. Nie aus dem
Plugin-Zustand auf die Aufrufart schliessen — erst den Schalter nachsehen, sonst
stehen `tool_call`-Beispiele in einer Session, in der es das Tool nicht gibt
(und umgekehrt).

| Dispatcher | Ops | Aufgabe |
|---|---:|---|
| `bughunt` | 14 | Vulnerability-Scanning, Findings, Fixes |

```python
bughunt(op="start", project="/srv/app")
bughunt(op="scan", preset="medusa-full")   # genau eines: preset ODER patterns
```

Seit 0.6.167 heisst der Session-Parameter aller bughunt-Ops `hunt_id` (der alte Name
`session_id` kollidierte mit dem Host-Kontext; Legacy `session_id` wird als Agent-Argument
noch akzeptiert, steht aber nicht mehr im Schema).

Die alten Namen (`bug_hunt_scan`, `bug_hunt_start`, …) funktionieren weiter als
`op`-Wert — nicht mehr als eigener Tool-Name. `CODE_INTEL_NAMESPACES=0` stellt die
1:1-Registrierung aller 14 Tools wieder her (deferred, ohne Core-Rebind).

**Scan-Typen (op=`scan`):** grep, code_security_scan, code_search_by_error, code_todo_finder, code_duplicates, code_merge_conflict, code_search, code_diagnostics

**Patterns:** 67 Built-in (43→67: +5 Security, +6 Code-Quality, +5 Java, +5 C/C++, +3 Ruby;
zwei Severity-Buckets ohne eigene Regel entfallen)

### 🔴 Bug-Hunt-Session: Nutzungsregeln (sonst unbrauchbarer Report)

- **`op=fix` markiert nichts.** Es liefert nur einen fertig formulierten
  Fix-Prompt zurück ("Führe delegate_task(goal=fix_prompt) aus") und ändert
  keinen Status. Danach stehen die Findings unverändert im Report. Der
  Statuswechsel läuft ausschließlich über
  `bughunt(op="triage", hunt_id=…, finding_ids=[…], status="fixed", notes="…")`
  — mehrere IDs in einem Call.
  **Auch die Parameter sind unterschiedlich:** `op=fix` nimmt `finding_id`
  (Singular) und antwortet auf `finding_ids=[…]` mit `Pflichtparameter fehlt:
  finding_id`; `op=triage` nimmt die Liste. Fünf `op=fix`-Calls hintereinander
  sind fünf Runden für null Statusänderung — nach dem Fixen EINEN
  `op=triage(status="fixed")` mit allen IDs setzen und danach
  `op=stats` prüfen (`by_status`), statt der Einzelantwort zu glauben.
- **`op=report`/`op=export`/`op=close` zeigen seit 0.6.26 nur offene Findings.**
  `counts_by_severity` und die Markdown-Ueberschrift filtern `false_positive`,
  `fixed`, `verified` und `wont_fix` aus der Zaehlung (`session.findings_count(
  only_open=True)`); der Report nennt zusaetzlich `closed_count`/„(n
  abgeschlossen)". Bis 0.6.21 zaehlten geschlossene Findings weiter — wer
  aeltere Runden-Dokumente liest, sieht dort noch die alten Zahlen. Fuer den
  Endstand reicht `op=stats` (`by_status`); die Session-JSON nur lesen, wenn du
  wirklich alle Felder brauchst.
- **`group_by` kennt vier Werte: `severity`, `category`, `file`, `status`.** Ein
  unbekannter Wert ist ein Fehler (`group_by=… ungueltig`), kein leerer Report —
  vorher endete der Markdown-Report nach der Severity-Uebersicht und lieferte
  keine einzige Fundstelle. `status` ist der einzige Blick, der offene von
  verifizierten/gefixten trennt; `severity` zeigt sie gemischt. Er wirkt in **beiden**
  Formaten: `format=json` liefert `group_by` + `groups` (vorher wirkte er nur im
  Markdown-Zweig und wurde im Default still verworfen), und `group_by=file` fasst Findings
  ohne Datei unter `unknown` statt unter einer leeren Ueberschrift `##  (1)`.

- **`op=scan` braucht `patterns` ODER `preset`.** Kategorien (`["security"]`) und
  Einzel-IDs (`["S024"]`) gehen beide; den Katalog selbst zeigt
  `bughunt(op="pattern")`. Fehlt beides, antwortet der Handler
  `patterns oder preset erforderlich`. Das Schema verlangt nur `hunt_id` — ein
  `required: ["patterns"]` macht den Preset-Pfad unerreichbar, weil der Handler
  Presets nur bei leerer Liste aufloest (das war der Fehler; nicht wieder
  einbauen). Bei gleichzeitig gesetztem `patterns` UND `preset` gewinnt das Preset,
  also genau eines von beiden setzen.
- **Ein unbekanntes Preset nennt die Alternativen.** `Unbekanntes Preset: …
  Verfuegbar: <Liste>` ist die schnellste Quelle fuer die richtige Schreibweise —
  nicht raten, die Antwort lesen.
- **Die „aktive Session" im Prompt-Block ist seit 0.6.36 die Wahrheit von der Platte.**
  Der Block liest die offenen Session-Dateien: bei genau einer offenen Session nennt er
  sie als „Aktive Session" (plus Werkzeugzähler), bei mehreren listet er alle mit ID,
  Projekt und offenen Findings und verlangt eine explizite `hunt_id`. Vorher stand
  dort die zuletzt gestartete Session des Prozesses — im Gateway mit parallelen
  Hermes-Sessions also oft eine fremde, und Befunde landeten im Hunt eines anderen
  Projekts. Deshalb weiterhin: `hunt_id` in JEDEN Folgeaufruf, nie weglassen.
- **`scan_notes` und `manual_scan_instructions` sind seit 0.6.36 getrennt.** Die
  Lauf-Notizen („✅ 3 Treffer automatisch erfasst", „ℹ️ keine Treffer (grep)",
  „⚠️ Timeout — KEINE Aussage") stehen in `scan_notes`; `manual_scan_instructions`
  enthält nur noch echte Handlungsaufträge (🔧/❓). Bis 0.6.35 lagen beide in einer
  Liste und `manual_count` zählte beides — eine Antwort konnte „3 manuelle Scans
  nötig" melden, obwohl drei Läufe automatisch gelaufen waren.
- **`op=history` mit `project` antwortet `0` auch dann korrekt, wenn Sessions
  existieren, die zu anderen Projekten gehoeren.** Bevor daraus ein History-Bug
  wird: `list_sessions()` im Frischprozess zaehlen und nach Projekt filtern. Eine
  Null ist erst dann ein Befund, wenn der Store sie widerlegt. `limit` wird seit
  0.6.36 geprüft: `< 1` und Nicht-Zahlen sind ein Fehler (vorher `count: -5` und
  ein Slice von hinten).
- **Seit 0.6.13 gehoert der Titel zum Duplikat-Schluessel** (Datei + Zeile +
  Pattern + Titel, normalisiert). Ein identischer Titel an derselben Stelle
  speichert nichts und antwortet `created: false, duplicate: true` — Titel pro
  Befund unterscheidbar formulieren, sonst fehlt der zweite still.
- **`op` gehört in JEDEN Dispatcher-Call — und `op=triage`/`op=finding` sind NICHT bündelbar.**
  Zwei Fehlklassen aus einer Runde: (a) `op` steht nicht im gemeinsamen Schema, sondern je
  Call — wer es in fünf Calls weglaesst, bekommt fünfmal `Pflichtparameter 'op' fehlt`.
  (b) `tool_call` nimmt für **lokale** Plugins-Tools genau EINEN Eintrag; ein Array mit 18
  Calls wird komplett abgelehnt (`tool_call takes exactly one entry for local tools`), nur
  `connectors__`-Namen dürfen gebündelt werden. Massen-Erfassung also als viele einzelne
  `tool_call`-Invokationen im selben Turn (parallel möglich), nicht als ein Array.
  (c) `op=finding` verlangt `title` pro Call — fehlt es, kommt `Pflichtparameter fehlt:
  title`, das Finding wird nicht angelegt und `total_findings` bleibt stehen. Nach jeder
  Erfassungswelle `total_findings` gegen die erwartete Zahl prüfen, sonst fehlt ein Befund
  still.
  Auch `category` ist Pflicht-Denkarbeit: `data-integrity` gibt es nicht, der Handler
  antwortet mit der erlaubten Liste — Logik-/Datenverlust-Befunde laufen als `code-quality`.
- **Vor dem Scan die Sprach-Deckung des Katalogs prüfen, statt die Trefferzahl zu lesen.**
  Der Katalog ist TypeScript/Node-lastig: `scan_file_glob` ist bei den meisten Patterns
  `**/*.ts`, die Suchfragen lauten `execSync`, `res.redirect`, `execFile`. Gegen ein
  **Python- oder Go-Ziel** liefert ein Security-Lauf deshalb fast nur Fixture-Rauschen
  (Grössenordnung: 68 Treffer, 64 davon in `tests/`) plus ein paar
  Hash-Falschtreffer — das ist eine Aussage über den Katalog, nicht über das Ziel, und
  gehört so in den Report. Die eigentliche Fläche für Nicht-TS-Ziele
  (subprocess-Argumentlisten, ast-grep-Flags, Pfad-Traversal beim *Schreiben*,
  ReDoS, Cache-Persistenz, verschluckte Exceptions) deckt der Katalog nicht ab; sie
  kommt aus paralleler Tiefenanalyse und ist dort hinzusteuern.
- **`bughunt(op="scan", path=…)` zeigt auf das Projekt, wie es ist.** Fremdcode und
  Build-Ausgaben sind seit 0.6.1 ausgeschlossen (`shared/scan_paths.py`:
  `node_modules`, `dist`, `.venv`, `.git`, Lockfiles, `*.min.js`); der Scan über
  die Projektwurzel ist damit in Ordnung. Eigene Ausschlüsse ergänzen:
  `SCOUT_SCAN_EXCLUDES=generated,fixtures`. Wenn ein Projekt bewusst in `build/`
  sucht, dort eine zweite Session mit eigenem `path` starten.
- **Die Security-Patterns (S020–S024, J00x, CPP00x, RB00x) laufen in code_intel
  selbst** (`scan_type=regex`, Regelsatz wie code_intel `code_security_scan`).
  S025/S026 („CRITICAL/HIGH Vulnerability") gibt es nicht mehr — das waren nur
  Severity-Buckets ohne eigene Regel. Ein Lauf mit „0 kritisch" ist trotzdem kein
  Beweis: Semgrep (`p/typescript p/nodejs p/secrets p/owasp-top-ten`) und eigene
  Tiefenanalyse parallel fahren.
- **Auto-Treffer vor dem Report gegen den Fremdcode prüfen** und Falschtreffer
  per `bughunt(op="triage", status="false_positive", notes=<Stelle im Fremdcode, die
  den Treffer entkräftet>)` schließen. Ein P0, den das SDK selbst abfängt
  (z. B. validierte `redirect_uri`), kostet sonst das Vertrauen in den ganzen
  Report.
- **Wiederkehrende Falschtreffer-Klasse: S024 (SHA1/MD5) feuert auf jeden
  Dedupe-/Content-Hash.** Ein SHA1 als `UNIQUE(hash, origin)`-Schlüssel oder als
  „hat sich der Text geändert"-Vergleich ist keine Kryptographie, sondern eine
  Mengenoperation: kein Secret, keine Signatur, kein MAC, kein Angreifer, der aus
  einer Kollision etwas gewinnt (er würde nur seinen eigenen Chunk deduplizieren).
  Also `false_positive` mit dieser Begründung — **nicht** „auf SHA-256 migrieren"
  empfehlen, das kostet einen Vollreindex und Hash-Grösse ohne Sicherheitsgewinn.
  Prüfen, wer den Hash liest: geht er in einen Vergleich/Store, ist er Dedupe; geht
  er in ein Token, einen Cookie oder eine Signaturprüfung, ist der Treffer echt.
- **S020/S005 feuern systematisch auf Fixtures, nicht auf Code.** `test/`, `scripts/demo*`,
  `mock-*` enthalten absichtlich Testtokens, `test-graph-token`-Seeds und openssl-Aufrufe des
  Harness. Nicht einzeln begründen: alle in EINEM `op=triage(finding_ids=[…],
  status="false_positive")` mit dem Pfadmuster als Begründung schliessen („ausschliesslich in
  test/ und scripts/demo, kein Treffer in src/ oder .env-Pfaden"). Ein Repo, dessen Scan nur
  Testdateien meldet, ist kein Befund — aber die Abwesenheit von Treffern in `src/` gehört in
  den Report, sonst liest sich „14 Treffer" wie ein verseuchtes Projekt.
- **C004 (Timer-Leak) ist auf Server-Code ein Falschtreffer.** Ein `setInterval(...).unref()`
  mit `sweep()` über ablaufende Sets ist gewollt: die Instanz lebt prozesslang, es gibt keinen
  React-Unmount. Prüfen, ob `.unref()` gesetzt ist und der Callback nur aufräumt — dann
  `false_positive`, nicht `clearInterval` empfehlen (das würde die Aufräumfunktion abschalten).
- **Ein SDK-abgefangener Treffer wird durch den Fremdcode belegt, nicht durch Bauchgefühl.**
  `search_files` im `node_modules`-Paket nach der Validierung suchen und die Datei:Zeile
  zitieren (z. B. `authorize.js: showLimitForPID`, `redirectUriMatches`) — der Triage-Text
  trägt nur mit Fundstelle.
- **`bug_hunt_list` ist hart auf 5 Einträge gekürzt** — `limit=20` hebt den Deckel
  NICHT (`count: 10, findings_truncated: 5`). Bei vielen Treffern zuerst filtern
  (`severity`, `file`, `status`, auch kombiniert) oder die Noise-Quelle per
  eigenem `path` ausschließen, statt sich auf die angezeigte Liste zu verlassen.
  Für einen vollständigen ID-Satz nicht iterativ filteren, sondern die Session-JSON
  lesen (siehe nächster Punkt).
- **`op=triage` mit einer unbekannten ID ist seit 0.6.36 sichtbar.** Sind ALLE IDs
  unbekannt, kommt ein Fehler („keine der IDs existiert in Session …"); bei
  Teiltreffern steht `unknown_ids` plus `warning` in der Antwort. Bis 0.6.35 meldete
  derselbe Fall `status: ok` mit `"updated": 0` — geratene IDs liefen still ins Leere.
  Nach JEDEM `triage` `updated` gegen die übergebene Anzahl prüfen.
- **Für Massen-Triage die Session-JSON direkt lesen, nicht die Listen-Ausgabe.**
  `~/.hermes/data/code_intel/bughunt/sessions/<session_id>.json`, Feld `findings`, je
  Eintrag `id`, `severity`, `file`, `line`, `pattern_id`. Mit Python nach Pfad
  filtern (`'/tests/' not in f['file']`) und die IDs sammeln — dann alle in EINEM
  `op=triage` schliessen. Vollständig, ohne Truncation und billiger als jede
  Tool-Ausgabe; die Session-ID steht in der Antwort von `op=start`.
- **In eine geschlossene Session gehört kein Finding (seit 0.6.36).** `op=finding`
  antwortet „Session … ist geschlossen (seit …). Neue Findings brauchen eine offene
  Session" — vorher nahm das Tool den Befund an, der Report zählte ihn nie und
  niemand sah ihn. Also erst `op=start` (der Aufräumer prüft beim Start zusätzlich
  TTL/Anzahl), dann erfassen; `op=close` erst wenn die Runde wirklich fertig ist.
- **Findings sofort mit `bug_hunt_finding` festhalten** (Severity, `file`,
  `line`, `description` — dort hinein gehoert der echte Code/Befehl; `evidence`
  ist seit 0.6.26 ein eigener Parameter und faellt nur ohne Angabe auf
  `description` zurueck, also den Beleg dort ablegen und die Beschreibung kurz
  halten. Den Fix-Vorschlag setzt `bug_hunt_fix`). Sammeln und am
  Ende schreiben verliert die Belege bei Kontextkompression. **Schreibvorgaenge
  auf derselben Session serialisieren:** bis 0.6.13 machte jeder Call load →
  mutieren → save auf alles, ohne Locking; zwei parallele `op=finding`/`op=triage`
  verloren den ersten Befund still (belegt mit zwei Threads: ein Finding auf
  Platte, zwei Erfolgsmeldungen). Seit dem Store-Umbau sind die Writes atomar, je
  Session gelockt und die Findings werden gemergt — praktisch trotzdem seriell
  arbeiten, weil der Merge nur Findings per id zusammenfuehrt und Session-Felder
  (`status`, `summary`, `scan_count`) nur grob behandelt.
- **`category` und `severity` sind geschlossene Enums, keine Freitextfelder.** Ein
  Finding mit `category="data-integrity"` oder `severity="P4"` wird abgelehnt
  („Ungültige category") und kostet eine Runde pro Versuch — bei vier Findings im
  Block sind das vier Fehlschläge. Gültige **Finding**-Kategorien: `admin-ui`,
  `code-quality`, `database`, `dependency`, `other`, `performance`, `react-next`,
  `security`, `testing`, `typescript` (= `core.FINDING_CATEGORIES`, auch das
  Schema-Enum). Severity `P0`, `P1`, `P2`, `P3`, `INFO` — und seit 0.6.36 auch `P4`,
  das der Handler auf `INFO` abbildet (`normalize_severity`); die Ablehnung davor war
  ein Vertragsbruch, weil Schema und Reports P4 längst als Altbestand führen. Für die
  Zählung bleibt `INFO` der Eimer, P4 steht als `[P4]` im Titel. `pattern action=list_categories`
  liefert dagegen die **Pattern**-Kategorien (`cpp`, `go`, `java`, `rust`, …) —
  die sind fuer Findings ungueltig. Die Kategorie des *Patterns*
  (S0xx → `security`) ist nicht die Kategorie des *Findings*: ein Logik- oder
  Datenverlust-Befund bleibt `code-quality`, auch wenn der Scan ihn unter
  `security` gefunden hat.
- **Ein Bug-Hunt beginnt immer mit `bug_hunt_start`.** Auch wenn die Aufgabe
  „nur" ein fremdes Repo betrifft und du sofort lesen könntest: erst Session
  öffnen, `bug_hunt_scan` laufen lassen, dann Tiefenanalyse. Ein manueller Hunt
  ohne Session produziert keinen exportierbaren Report und keine
  Pattern-Lernschleife — der Nutzer erwartet das Plugin im Einsatz, nicht
  daneben.
- **Subagent-/Delegations-Findings sind Behauptungen, keine Belege.** Vor dem
  Eintrag in den Report die zitierte Zeile selbst lesen. Zwei typische
  Fehlklassen: (a) Severity inflationär, weil die Vorbedingung fehlt (ein
  „P0 beliebiger lokaler Dateizugriff" ist P2, wenn der Codepfad nur im
  stdio-Modus existiert); (b) schlichtweg falsch, weil der Prüfcode eine Ebene
  tiefer liegt („confirm ist nicht an die Vorschau gebunden" — obwohl die
  Service-Methode die `confirmedIds` exakt gegen die Filterauswahl prüft).
  Verworfene Kandidaten mit Begründung in den Report aufnehmen, sonst jagt die
  nächste Session denselben Geist.
- **Severity kalibrieren, nicht erben:** P0 = Sicherheitslücke/Datenverlust
  ohne Vorbedingung, P1 = falsches Verhalten mit realer
  Eintrittswahrscheinlichkeit, P2 = Randfall/umgebungsabhängig, P3 = Härtung.
  „Nur im stdio-Modus erreichbar", „setzt fehlerhafte Konfiguration voraus"
  und „durch SDK abgefangen" sind Severity-Senker, die im Finding-Text stehen
  müssen.
- **Behauptungen dynamisch nachweisen, statt sie zu behaupten.** Für
  TS/JS-Repos: kleines Probe-Skript gegen die echten Module (`npx tsx`), siehe
  [code_intel/references/bughunt-legacy/bughunt-dynamic-probes.md](code_intel/references/bughunt-legacy/bughunt-dynamic-probes.md).
  Ein per Probe belegtes Finding („falsches Passwort → `verifyPassword` gibt
  `true`") trägt den Report; ein nur gelesenes nicht.
- **`op=verify` setzt den Status selbst** (auf `verified`, nur aus open/triaged/in_progress; `fixed`/`false_positive`/`wont_fix` bleiben unangetastet, die Antwort nennt `verify_applied`) und
  liefert `finding_status`, `verified_findings`, `remaining_open`. Fuer
  Massenpruefungen trotzdem EIN `bughunt(op="triage", finding_ids=[…], status="verified",
  notes="…")` statt 17 Einzelaufrufe. **Der Finding-Status heisst `finding_status`,
  nicht `status`:** `status` ist im Antwort-Envelope bereits `ok`, und ein Handler,
  der ihn mit dem Finding-Status ueberschreibt, bricht jeden Aufrufer, der auf
  `status == "ok"` prueft (zwei Tests fielen genau darauf).

### Runde N+1 auf einem bereits gejagten Projekt

Wenn ein Projekt schon mehrere Runden hinter sich hat (`BUGHUNT-R*.md`, alle Findings
angeblich behoben), ist der fruchtbarste Code **der eigene Fix-Code**: der Diff der letzten
Runde ist der jüngste, am wenigsten geprüfte Code — im Referenzfall waren 2 von 4 P1 einer
Runde Regressionen der Fixes der Runde davor.

1. **Basislinie belegen, bevor du einen Befund meldest.** Typecheck und Suite als reine
   `&&`-Kette ohne Pipe: `npx tsc -p tsconfig.json --noEmit && npx tsx test/smoke-test.ts`.
   Ein `npx tsc … | tail -5 && echo RC=$?` zeigt den Exit-Code von `tail`; „tsc sauber" ist
   damit unbelegt, und ein Hunt auf falscher Basislinie ist wertlos. Die Testzahl notieren
   (sie wächst pro Runde) und in den Report schreiben.
2. **Diff-first:** `git diff <tag-der-letzten-runde>..HEAD -- src/` vollständig lesen und
   jede Änderung als Regressionskandidat behandeln — Reihenfolge von Prüfungen, neue
   Grenzwerte in Schemas, geänderte Fehlertexte, neue Buckets/Keys, erhöhte Timeouts.
3. **Die Tiefenanalysen auf genau diesen Diff steuern.** Drei Subagenten nach Schicht
   (Graph / Tools / Auth+HTTP) parallel starten und jedem per
   `delegate_task(action="steer", subagent_id=…, message=…)` die Fix-Stellen seiner Schicht
   als Pflicht-Prüfpunkte mitgeben. Ohne Steering lesen sie den aktuellen Code als „so
   gewollt" und übersehen die Regression, weil die Regression wie eine Absicht aussieht.
4. **Der Session-Scan ist nur Vorsortierung.** Bei dieser Reife liefert `op=scan` überwiegend
   Falschtreffer; die echten Befunde kommen aus Schritt 2–3 und aus dynamischen Probes
   ([code_intel/references/bughunt-legacy/bughunt-dynamic-probes.md](code_intel/references/bughunt-legacy/bughunt-dynamic-probes.md)).
5. **Ist das Ziel selbst ein Werkzeug (MCP-Server, CLI, Plugin), ist seine Aufruf-Fläche der
   beste Test.** Nicht Code lesen, sondern jede Operation mit Grenzargumenten aufrufen und
   Antwortgröße wie Inhalt prüfen: leere Datei (0 Byte), syntaktisch kaputte Datei,
   Verzeichnis statt Datei, `format=json` (muss `json.loads` überstehen), ungültiges Regex,
   `max_results=0`, `max_results=10**9`, nicht existierender Pfad. Der Großteil der
   Altbefunde lässt sich so in Minuten bestätigen oder als erledigt streichen — und die
   Unit-Suite bleibt dabei grün, weil sie genau diese Fehlerpfade nicht anfasst.
6. **Ein Parameter-Fix gilt erst als fertig, wenn JEDER Einstiegspfad ihn zeigt.** Ein
   `format`-Schalter, der pro Datei statt pro Verzeichnis wirkt, sieht im Test der Autoren
   korrekt aus und liefert im echten Aufruf mehrere JSON-Objekte hintereinander — für den
   Agenten unlesbar. Verzeichnis-Ops deshalb auf beiden Ebenen probieren (Einzeldatei und
   Verzeichnis) und `json.loads` wirklich ausführen, statt die Ausgabe anzusehen.

### Belege, die halten

- **Ein Live-Aufruf gegen das laufende Gateway beweist nur das Live-Verhalten.**
  Der Prozess haelt die Module vom Start; `0 Treffer` oder `Session nicht gefunden`
  kann Code von gestern sein. Jeden Verdacht im Frischprozess gegenpruefen
  (`env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python`, vorher
  `sys.path.insert(0, '/home/jo/.hermes/plugins')`, dann `import code_intel…`). Zwei
  Verdachte dieser Bauart waren korrektes Verhalten, kein Bug.
- **Repro gegen die Produktionsfunktion, nicht gegen einen Nachbau.** Wer die
  Logik (Glob-Umbau, Escaping, Pfadbau) im Testskript nachtippt, belegt seinen
  Nachbau: beim Nachbau des `--include`-Umbaus fehlte die `{}`-Verzweigung, das
  Ergebnis war 0 Treffer und der Befund waere falsch gewesen. `runner.run_grep_scan(...)`
  selbst importieren und aufrufen. Seit 0.6.20 ist der Runner ein Duennblech ueber
  `shared.grep_batch` (eine Engine, ERE, `-H`, `--` vor dem Pfad) und reicht den
  Glob unveraendert durch — die rekursive Semantik lebt in der Engine.
- **Glob-Semantik wie gitignore.** Ein Muster **ohne** `/` matcht den Basisnamen
  auf jeder Ebene (`*.py` trifft `a.py` und `src/deep/a.py`), eines **mit** `/`
  ist relativ zur Wurzel verankert (`src/*.py` nur direkt in `src/`), ein
  fuehrender `/` verankert ebenfalls. Vor 0.6.20 traf `*.py` nur die oberste
  Ebene, waehrend `grep --include` (Basename) rekursiv lieferte: der Lauf fand
  die Dateien und der Nachfilter warf sie weg — gemeldet wurde "keine Treffer".
  Bei gespeicherten Patterns deshalb `**/` nur noch setzen, wenn es wirklich
  gemeint ist; die Engine braucht es nicht mehr.
- **Zwei Filter hintereinander sind eine Fehlerquelle, keine Absicherung.** Vorfilter
  (`grep --include`, matcht den Basisnamen) und Nachfilter (`_glob_match`, matcht den
  relativen Pfad) liefen mit verschiedener Semantik: der Vorfilter lieferte rekursiv,
  der Nachfilter akzeptierte nur die oberste Ebene und verwarf den Rest nach dem Lauf —
  gemeldet wurde „keine Treffer", obwohl grep die Dateien gelesen hatte. Bei jeder
  Filterkette pruefen, ob der Vorfilter eine **Obermenge** der akzeptierten Menge
  liefert (dieselben Muster, derselbe Baum), und die Semantik an EINER Stelle
  definieren. Eine Sondernormalisierung an einer Aufrufstelle (hier `*.py` → `**/*.py`
  im Legacy-Runner) ist das Symptom dafuer, dass zwei Stellen dieselbe Regel pflegen.
- **Ein Netz gegen stille Nullbefunde braucht die Gegenseite als Beweis.**
  `glob_rejected_all:<n>` ist belegbar, weil `--include` zeigt, was grep geliefert hat
  (n Zeilen da, 0 akzeptiert = Verdacht). In der Regex-Engine gibt es diesen Vorfilter
  nicht: dort zaehlt „keine Datei passt" nur Dateien, und ein monolinguales Repo meldete
  12 Dauerwarnungen (java/cpp/ruby), die der Runner als „KEINE Aussage moeglich" ausgab.
  Ein Status, der bei einem normalen Lauf feuert, entwertet den Warnkanal — lieber kein
  Netz als ein dauerhaftes. Dasselbe gilt fuer das Durchreichen: ein Duennblech-Wrapper,
  der sein `status`-Dict nicht weiterreicht, macht das Netz im Legacy-Pfad unsichtbar.
- **Eine Pattern-Bibliothek, zwei Engines.** `grep` sieht eine Zeile, `regex`
  den ganzen Text. Ein Muster wie `except:` + `pass` in der Folgezeile kann
  strukturell nie per grep treffen — es gehoert auf `scan_type: regex` mit
  `(?s)`. Und ein Anker auf Spalte 0 (`^print\(`) trifft keinen eingerueckten
  Code: `\bprint\(`. Jedes Pattern braucht einen Fixture-Test, der es findet.
- **Im persistenten `execute_code`-Kernel gepatchte Modulglobals zuruecksetzen.**
  `persistence.SESSIONS_DIR = tmp` gilt fuer alle spaeteren Calls desselben Kernels;
  danach antwortet jeder Handler „Session nicht gefunden", was wie Datenverlust
  aussieht. Immer `try/finally`, am Ende gegen den echten Pfad verifizieren.
- **Wer eine Funktion durch die echte API ersetzt, bricht jedes Fake-Modul, das nur
  die alte kannte.** Vor dem Umbau im Testbaum nach `ModuleType|sys.modules` suchen:
  diese Tests ersetzen `code_intel.bughunt._compat.registry` durch ein Modul mit genau den
  Attributen, die der Code damals las. Ein neuer Import (`hermes_has_tool`) scheitert
  dort mit `cannot import name`, und der Fix sieht wie eine Regression aus. Die Fakes
  um die neue Funktion **und** `dispatch` erweitern — nie den Code zurueckbauen.
- **Ein Gate-Skript braucht `--selftest` gegen einen Fixture-Baum.** `--check` allein
  kann nicht zwischen „sauber" und „prueft nichts" unterscheiden. Der Selftest legt je
  einen Verstoss pro Pruefklasse plus einen erlaubten Fall an und behauptet die genaue
  Trefferliste; er entlarvt auch die eigene kaputte Fixture (eine Datei, die den
  verbotenen Begriff nur im Namen trug, wurde als Nicht-Treffer erkannt).
- **Eine Null ohne Zahl ist kein Befund.** „S007 scannt 0 Dateien" traegt nur mit
  Messwerten (0 gegen 2 Treffer auf demselben Baum) und der Liste aller
  betroffenen Pattern-IDs.
- **Ablauf-Vorlage fuer einen Hunt auf das eigene Plugin:**
  [code_intel/references/bughunt-legacy/bughunt-runde1-report.md](code_intel/references/bughunt-legacy/bughunt-runde1-report.md), die dritte
  Runde als aktuellste Form mit Befundtabelle, Fix-Reihenfolge und Verwurf-Liste in
  [code_intel/references/bughunt-legacy/bughunt-runde3-report.md](code_intel/references/bughunt-legacy/bughunt-runde3-report.md) —
  Uebersicht, P1-Tabelle mit Messwerten, Fix-Wellen, Artefakt-Index. Die
  Beleg-Dateien derselben Runde (`bughunt-runde1-diff|scan|proben|repro.md`,
  `runde1-a|b|c-*.md`) zeigen die Trennung von Diff, Scan, Live-Proben und drei
  Tiefenanalysen.

### 🔴 Nach dem Hunt: Fix-Runde (Report → Plan → gruene Suite)

Der Hunt ist die halbe Arbeit; die Fix-Runde hat eigene Fallen:

- **Nach dem Fix-Durchgang eine zweite Review-Runde auf genau die Deltas.** Ein Fix,
  der eine neue Invariante einführt (Guard, Whitelist, Cache-Update, Status-Spiegel),
  deckt erfahrungsgemäß nur den Hauptpfad. Vier Klassen, die die eigene Suite nicht
  sieht, weil sie nur prüft, was der Autor für möglich hielt:
  (a) **andere Zweige** — der Gesamt-Abbruch spiegelte den neuen Status, der
  Task-Abbruch nicht;
  (b) **Fallback-Pfade** — der Cache wurde nach dem Store-Write gezogen, aber nicht
  nach dem Registry-Fallback;
  (c) **Bestandsdaten** — eine Zeichen-Whitelist für IDs lehnte 36 von 138 echten
  (Legacy-)IDs ab, während alle neu erzeugten passten; prüfen, was der Bestand
  tatsächlich enthält, nicht was der Generator produziert;
  (d) **Locale** — eine stderr-Heuristik traf nur englische Shell-Meldungen
  („command not found"), auf einem deutschen Host heißt es „Kommando nicht gefunden".
  Ein Subagent mit dem Diff als Auftrag findet diese vier in Minuten; ohne ihn bleibt
  ein P1-Fix mit drei P3-Löchern stehen und wirkt fertig.
- **Ein Task pro Datei, nicht pro Finding.** Fünf P1/P2 im selben Modul gehören in
  EINEN Task (ein Verify-Lauf statt fünf), Reihenfolge P1 → P2 → P3, linear
  `depends_on` — ein Agent, keine Parallelität auf derselben Datei.
- **Verify = Typecheck && volle Suite**, als reine `&&`-Kette, nie mit Pipe auf
  `tail` und nie mit `exit $?`-Mask. Monolithische Test-Skripte haben keinen
  Filter — die volle Suite pro Task ist billiger als ein falsch-grüner Task.
- **Performance-Tests unter Coverage skippen, nicht die Schwelle weiten.** Ein Test, der
  „500 Patterns in < 1000 ms" behauptet, kippt unter `pytest --cov` allein durch die
  Instrumentierung. Die Grenze so lange zu heben, bis der Coverage-Lauf gruen ist, entfernt
  die Aussage; richtig ist
  `@pytest.mark.skipif("coverage" in sys.modules, reason="Timing unter Coverage-Instrumentierung nicht vergleichbar")`.
  Dann bleibt die im CHANGELOG genannte Zahl (ohne Coverage gemessen) reproduzierbar und
  `--cov` ist kein Sonderfall, den man beim Release wegdiskutieren muss.
- **Retrybare Status im Mock belegen nichts.** Ein `failNext` mit 503/429 wird
  vom Wiederhol-Loop des Clients verbraucht, der zweite Versuch gelingt, der Test
  ist grün ohne den Pfad zu prüfen. „Dauerhaft kaputt" = nicht-wiederholbarer
  Status (403); „Änderung kam an, meldete aber Fehler" = eigener Hook, der erst
  schreibt und dann 503 antwortet.
- **Fault-Injection braucht einen kalten Cache.** Ein injizierter Fehler wird nie
  verbraucht, wenn ein Produktions-Cache (Label-, Namens-, ETag-, Plan-Cache) die
  Antwort schon hält — der Test belegt dann den Cache, nicht den Fehlerpfad. Zwei
  Auswege: frische Entität (neue ID/neuer Plan, damit der Cache-Key kalt ist) oder
  die Service-Klasse direkt mit eigenem Client instanziieren
  (`new UserDirectory(new GraphClient(...))`) — deren Cache ist leer und der Test
  ist billiger als der MCP-Roundtrip. Und: der Fault-Key muss der Key-Bauart des
  Test-Doubles entsprechen (oft `METHOD + pathname`, ohne Query und ohne
  API-Präfix) — vorher die Key-Zeile im Mock lesen, sonst greift der Fault still
  nicht.
- **Paritäts-Checks mitpflegen.** Projekte prüfen automatisch README-Tabellen
  gegen registrierte Schemas und `.env.example` gegen die Env-Schema-Keys. Ein
  neues Feld oder eine neue Variable macht diese Prüfungen rot, obwohl der Fix
  stimmt — Schema + `.env.example` + README-Tabelle gehören in denselben Task.
- **Verhaltensändernde Sicherheitsfixes ankündigen.** `confirm`-Gates und
  Datei-Allowlists brechen bestehende Tests und Erwartungen: Default sicher
  wählen, Fehlermeldung nennt die Variable zum Freischalten, betroffenen Test
  auf das neue Verhalten umschreiben, dem Nutzer die Änderung am Ende nennen.
- **Ein grüner Test, der die alte Semantik festhält, ist kein Beweis — er ist die
  Fehlermeldung.** Wenn ein Fix das Verhalten bewusst dreht (Vorschau bricht ab statt zu
  warnen, Cache liest am Eintrag vorbei, Warnung nur bei vorhandenen Einträgen), zuerst
  prüfen, ob ein Test genau das alte Verhalten behauptet. Dann den Test umdrehen und die
  Begründung in den Testkopf schreiben — nicht den Fix verbiegen, damit der alte Test grün
  bleibt. Folge: eine Suite kann vollständig grün sein und den Fehler trotzdem zementieren.
- **Hook-Verdrahtung testet man durch Aufrufen, nicht durch Nachsehen.** Ein E2E-Skript,
  das `FakeCtx.register_hook`-Aufrufe introspiziert („memory haengt an Hook X"), bleibt
  gruen, waehrend der registrierte Hook bei jedem Turn den Plan loescht und den Tracker
  nullt — die Registrierung stimmt, die Semantik nicht. Den **registrierten Callable** aus
  dem Fake-Context nehmen und die Zustandsfolge fahren (Recherche offen → Hook → Plan muss
  noch da sein → zweiter Turn → `save` muss gehen). Dasselbe fuer Feldformen: ein Fake, der
  `sources` liefert, waehrend die echte Funktion `sources_count` zurueckgibt, zertifiziert
  die Annahme des Testautors und laesst den Bug jahrelang gruen durch.
- **„Behoben" im Report einer Vorrunde ist eine Behauptung.** Vor dem Fortschreiben gegen
  Code plus laufenden Test prüfen. Widerspricht der Report dem Code, gilt der Code; den
  Report korrigieren, statt den Befund stillschweigend als erledigt zu führen.
- **Die Testliste muss sich selbst kontrollieren.** Ein fest verdrahtetes `run-all.ts`
  lässt eine neue Suite still nie laufen. Liste in ein eigenes Modul ziehen, gegen
  `readdir` vergleichen (`missing` = läuft nie, `unknown` = Tippfehler, Abbruch vor dem
  ersten Suite-Start) und jeder Suite ein Timeout geben. Die Wächter-Datei gehört selbst
  in die Liste, nicht in die Helfer-Ausnahme — sonst prüft der Wächter sich nicht mehr.

- **Eine Welle = eine Version = ein Commit = ein Tag.** Fix-Runden über 10+ Befunde
  zerlegt man nach **Codepfad** in Wellen (alle Schreiber, alle Ehrlichkeits-Pfade,
  alle Schema-Pfade) und released jede einzeln: Version bumpen, CHANGELOG-Abschnitt,
  Hook, Commit, Tag, Push, dann erst die nächste Welle. Zwei Gründe: ein
  fehlgeschlagener Hook blockt sonst 40 Fixes statt 12, und jeder Wellen-Commit ist
  ein Rücksetzpunkt, an dem die Suite nachweislich grün war. Der Hook (~150 s) läuft
  **vor** dem Commit von Hand (`git add -A` zuerst, er prüft den Staging-Stand) —
  nicht "wird schon durchgehen".
- **Ein dritter Status im Fix ist kein Erfolg.** Wandert ein Feld von `ok` auf
  `partial`, weil die Antwort gekürzt ist, gehört die Erwartung im Report angepasst:
  `partial` ist die ehrliche Antwort, `ok` war der Bug.
- **Ein Fix hinter `except Exception: pass` wird durch die Wirkung belegt, nicht durch den
  Aufruf.** `core.Finding(...)` nimmt **kein** `notes` (nur title/severity/category/file/
  line/description/evidence/pattern_id/suggested_fix/status/column); ein `notes=`-Kwarg
  stirbt im stillen `except` des Auto-Finding-Hooks und der Befund entsteht nie. Neue
  Finding-Felder per Attribut setzen (`f.notes = …`) und im Test den Zustand prüfen
  (Finding liegt in der Session, Feld gesetzt) — nie nur, dass der Code-Pfad lief.
- **Nach Test-Umbauten zuerst Ruff aus dem Plugin-Root.** `env -u PYTHONPATH
  ~/.hermes/hermes-agent/venv/bin/python -m ruff check .` (im code_intel-Root; `ruff check code_intel`
  scheitert mit E902, weil das Paket nur über PYTHONPATH existiert). Entfernte Pfade
  hinterlassen sonst F401-Imports und der Pre-Commit-Hook bricht nach drei Minuten Lauf ab.

→ Ablauf, Test-Rezepte (Timeout, Body-Limit 413, Apply-then-Fail) und
Abschlussbericht: [code_intel/references/bughunt-legacy/hunt-to-fix-round.md](code_intel/references/bughunt-legacy/hunt-to-fix-round.md)

### Web-Recherche (nicht in code_intel)
Die 17 `research_*`-Ops sind 2026-12-21 entfallen. Recherche laeuft ueber Firecrawl MCP
(`firecrawl_search`, `firecrawl_scrape`, `firecrawl_extract`) und der Altbestand liegt in
fts5_memory (`scope=research`, Origin `scout-research/<id>`).

## Entscheidungsmatrix: Welches Tool für welche Aufgabe?

| Situation | Tool | Statt | Grund |
|-----------|------|-------|-------|
| Source-Code nach Symbolen durchsuchen | `code_search` / `code_symbols` | `grep` / `search_files` | AST-sicher, keine False-Positives |
| Datei-Struktur verstehen | `code_overview` / `code_capsule` | `read_file` | Token-Ersparnis 10-50x |
| Go-to-Definition | `code_definition` | `grep -rn "def foo"` | LSP-praezise |
| Referenzen finden | `code_references` | `grep -rn "foo("` | Cross-File, LSP |
| Impact vor Refactoring | `code_impact` / `code_blast_radius` | Manuelle Analyse | Automatisch, transitiv |
| Complexity messen | `code_complexity` | `radon cc` | Integriert, mit Breakdown |
| Error-Handling finden | `code_search_by_error` | `grep "except\\|throw"` | Error-Typ-bewusst |
| Unused Code finden | `code_unused_finder` | Manuelles Grep | AST-basiert |
| Duplikate finden | `code_duplicates` | `grep` + manuell | AST-Vergleich |
| TODO/FIXME finden | `code_todo_finder` | `grep -rn "TODO"` | Git-basiert, strukturiert |
| Grosse Refactorings | `code_refactor` / `code_batch_refactor` | `sed` / `patch` | AST-bewusst, Dry-Run |
| Plugin/Projekt analysieren | `code_search(op="search", path=…)` (code_intel) | `search_files` + `read_file` | All-in-one: Symbole + Struktur + Diagnostics |
| Architektur-Checks | `code_graph(op="dependency_graph")` (code_intel) | `grep` + `tree` | Abhängigkeitsgraph + Zyklen |
| Dead Code erkennen | `code_review(op="unused_finder")` (code_intel) | `grep` nach Imports | AST-gestützt, Cross-File |
| Performance-Hotspots | `code_graph(op="hot_paths")` (code_intel) | Manuelle Analyse | Complexity + Hot Paths |
| Security-Scan | `code_review(op="security_scan")` (code_intel) | `grep` nach Secrets | Pattern-basiert, 30+ Rules |
| Bug-Hunt automatisieren | `bughunt(op="scan", patterns=[…])` | `grep`+`regex` + manuelle Findings | 67 Built-in Patterns, auto-categorize |
| Bug-Hunt Session verwalten | `bughunt(op="start|finding|list|triage")` | Todo-Liste | Strukturiert, persistiert, exportierbar |
| Web-Recherche | `mcp__firecrawl__firecrawl_search` (Firecrawl MCP) + fts5_memory scope `research` | `web_search` | Firecrawl ist FIRST laut SOUL.md |

### Eine Registrierungs-Wahrheit (seit 0.6.0)

Die Tool-Definitionen liegen bei der Domaene, nicht in einer zentralen Datei:

```
bughunt     bughunt/data/tool_schemas.json              (Name, Handler, Schema)
```

`shared/tool_registry.py::collect()` vereinigt sie zu **einer** Liste.
`code_intel_tool_registry.json` ist nur noch ein erzeugtes Artefakt (Konsolidat fuer
Lint, README, Evals) — kein Input mehr. Nach jeder Tool-Aenderung:

```
python3 scripts/gen_tool_registry.py --manifest   # Konsolidat + plugin.yaml
python3 scripts/generate_readme.py                # README
```

`tests/test_registry_drift.py` scheitert, sobald Registrierung, Konsolidat,
Manifest oder README auseinanderlaufen — nachgewiesen per Mutation (ein
entferntes Tool macht 5 Tests rot).

**Zwei Fehlerklassen, die diese Struktur still macht:**

- **`data/` im `.gitignore` löscht eine ganze Domäne.** Das Muster ohne Anker
  ignoriert `bughunt/data/` mit — die Schemas kommen nie ins Repo, `collect()`
  liefert dann eine leere Liste, und für Katalog-Nutzer registriert die Domäne gar
  nicht (kein Fehler, nur ein fehlendes Tool). Auf `/data/` ankern,
  ebenso `/data/sessions/` und `/data/patterns/`. `bughunt/data/patterns_data.json`
  ist dagegen Code (die Built-in-Patterns) und bleibt versioniert.
- **Eine unvollständige JSON schrumpft das `op`-Enum still.** Die Datei ist die
  einzige Op-Quelle: stehen 9 Einträge drin, während `bughunt/tools/__init__.py`
  14 Handler exportiert, sind 5 Ops unerreichbar — ohne Fehler, ohne Warnung.
  Nach jeder Tool-Änderung `len(exportierte Handler)` gegen `len(JSON-Einträge)`
  stellen, dann `scripts/gen_tool_registry.py` und `scripts/generate_readme.py`
  nachziehen (sonst ist der Drift-Test rot). Beim Nachziehen Zähl-Pins in Tests
  und Lint (`== 14`, Domain-Map `{bughunt}`) mittziehen.

**Die Domain speichert ihre Schemas in diesem Format** (Liste von Einträgen):

```
bughunt    bughunt/data/tool_schemas.json     [{name, handler_module, handler_name, schema: {parameters: {properties}}}]
```

Rekursiv ueber alle `properties`-Dicts laufen (Walker) statt einen Pfad zu raten;
ein `json.dumps(..., indent=2)` ist bei allen drei idempotent, ein Reformat erzeugt
also keinen Riesendiff. Vor dem Loeschen einzelner Properties die Originalfassung
aus git holen (`git show HEAD:<pfad>`) und die Pfade der Properties vergleichen —
das stellt genau die entfernten Bloecke wieder her, ohne die anderen Aenderungen an
der Datei zu verwerfen.

### Ein deklarierter Parameter gilt erst als tot, wenn ihn auch der Wrapper nicht liest

`response_format` sah in 17 von 18 Schemas wie eine Attrappe aus: kein Handler las
ihn. Er wirkt aber zentral — `code_intel/__init__.py::_wrap_response_format` filtert die
Antwort, sobald das Schema den Parameter deklariert (und nur dann). Wer die
Deklarationen „aufraeumt", schaltet die Funktion ab; drei Tests
(`tests/test_response_format.py`) fallen erst danach, darunter der Beweis
`concise < detailed`.

Regel fuer jeden Attrappen-Verdacht: im GANZEN Repo nach dem Namen suchen, nicht
nur im Handler — Wrapper, Decorators, `register()`, `__init__.py` mitpruefen. Erst
wenn kein Pfad ihn liest, ist er tot. Und den Wirkungstest VOR dem Entfernen lesen,
nicht danach: eine Suite, die den Parameter nicht prueft, laesst sich sonst nicht von
einer pruefenden unterscheiden.

`concise` kuerzt jeden String auf 240 Zeichen — **Nutzlastfelder ausnehmen** (`report`,
`content`, `diagram`, `markdown`, `fix_prompt`, `prompt`): sonst kommt ein Markdown-Report
bei 240 Zeichen an, `research_export.content` laedt zum Speichern ein und schreibt ein
Rumpfartefakt. Die Kuerzung braucht den Feldnamen als Kontext (`_key` durch Dict und Liste
weiterreichen), ein pauschales `len(value) <= limit` reicht nicht. Ein toter
`_KEEP_ALWAYS`-Konstantensatz daneben ist das Signal, dass die Absicht schon einmal da war,
aber nie verdrahtet wurde.

Pruefprozedur, Falltabelle und die Revert-Technik:
[code_intel/references/bughunt-legacy/tool-vertrag-pruefen.md](code_intel/references/bughunt-legacy/tool-vertrag-pruefen.md)

**Ein Dispatcher-Fehler ist im Handler-Test gruen.** `preset` war ueber den Dispatcher
unerreichbar (`required: ["patterns"]`), waehrend der Handler Presets längst aufloeste —
ein Test, der `bughunt(op="scan", …)` (Handler direkt) ruft, ist vor und nach dem Fix gruen und
beweist nichts. Solche Vertragsfehler auf der Ebene testen, auf der sie sitzen:
`build_dispatcher("bughunt", tools, resolve)` bauen und dessen Handler aufrufen
(`from code_intel import _resolve_handler`; `collect()` liefert `.handler = None`, aufgeloest
wird ueber `handler_module`/`handler_name`). Dasselbe fuer `group_by`, `response_format`
und alles, was der Dispatcher vor dem Handler prueft.

**Pflichtparameter nie aus Host-kwargs fuellen.** Der Host reicht `session_id` (Hermes-Session,
`local-…`) als kwarg in jeden Call. Seit 0.6.167 heisst der bughunt-Input `hunt_id`; im
Dispatcher gewinnen Agent-Argumente, die Host-ID geht nur an die Pfadaufloesung (und
`base.hunt_session_id` verwirft `local-…`/laenger als 64 Zeichen im `session_id`-Fallback).
Wer kwargs vor der Pflichtpruefung per `setdefault` einsetzt, erfuellt damit
`required: ["hunt_id"]` und der Handler meldet „Session local-… nicht gefunden"
statt „Pflichtparameter fehlt" — ein Datenverlust-Eindruck statt einer Eingabehilfe. Reihenfolge:
`required` zuerst lesen, injizieren nur fuer nicht-required Keys. `null` heisst „nicht gesetzt"
(aus `args` entfernen), ein falscher Typ wird als `Typfehler: <key> (string erwartet, int
erhalten)` zurueckgewiesen — sonst laeuft `None` in `.strip()` des Handlers und wird zum
AttributeError, den der Dispatcher als Tool-Fehler ausgibt.

**Ein Schema-Parameter kostet Budget — oft ist der Handler-Parameter der Fehler, nicht die
Deklaration.** `scripts/lint_tool_contracts.py` erzwingt hoechstens 8 Parameter pro Tool (R5).
Schema-Drift laesst sich deshalb nicht immer durch Nachdeklarieren schliessen: `bug_hunt_finding`
landete mit `status`/`suggested_fix`/`evidence` bei 11. Dann den Lese-Pfad entfernen (Status setzt
`triage`, den Fix-Vorschlag `fix`, der Codeauszug faellt auf `description` zurueck) und nur
deklarieren, was keinen zweiten Weg hat (`path`/`symbol` in `history`, `filter_pattern_id` in
`pattern`). Vor dem Entfernen die Aufrufer zaehlen (`search_files` nach dem Parameter): ein Filter,
den ein Test ausuebt, bleibt im Code und im Schema — sonst wird aus Schema-Drift ein
Funktionsverlust.

**Ein Enum im Schema wird aus der Handler-Konstante abgeleitet, nie getippt.** Ein geratenes
`category`-Enum erlaubte `backend`/`frontend`/`data`/`config`/`docs` (die der Handler mit
`Ungueltige category: backend — erlaubt: …` ablehnt) und verschwieg `code-quality`, die
Kategorie der meisten Built-in-Patterns. Ein schemakonformer Aufrufer landet damit im Fehler,
waehrend die fachlich richtige Kategorie nicht angeboten wird — der „ehrliches Schema"-Fix
erzeugt die naechste Luege. Immer `sorted(core.FINDING_CATEGORIES)` gegen das Enum stellen
(Frischprozess, nicht aus dem Kopf) und die Doku-Liste im Skill gegen dieselbe Konstante
pruefen. Der Contract-Lint prueft das inzwischen selbst als Regel **R8**
(`scripts/lint_tool_contracts.py::check_enums`): er vergleicht
`bug_hunt_finding.category` gegen `core.FINDING_CATEGORIES` und nennt bei Abweichung beide
Differenzmengen — der Hook ruft ihn ohnehin auf, ein geratenes Enum blockt den Commit.
Ein neues Enum-Feld gehoert in `ENUM_SOURCES`, sonst ist es weiter handgepflegt. Zwei Kataloge nebeneinander sind die zweite Falle: `pattern action=list_categories`
liefert **Pattern**-Kategorien (`cpp`, `go`, `java`, `rust`), die als **Finding**-Kategorie
ungueltig sind — wer den Agenten dorthin verweist, schickt ihn in einen Fehlversuch.

### Store-Umbau: persistence.py (Atomaritaet, Locking, Merge)

Der Session-Store ist eine JSON-Datei pro Session. Vier Regeln beim Arbeiten daran:

- **`_atomic_write_json` benutzen, nie `path.write_text`.** Ein Abbruch mitten im
  Write (ENOSPC, Kill) hinterlaesst sonst eine halbe JSON-Datei, und alle Findings
  der Session sind weg. Der Helfer muss in derselben Datei liegen; vor der
  Benutzung seinen Tempnamen auf `tempfile.mkstemp` umstellen — ein gemeinsamer
  `.tmp`-Pfad laesst parallele Schreiber kollidieren (7 von 8 Exceptions).
- **Lock und Merge gehoeren zusammen.** `flock` auf `<session>.lock` serialisiert
  nur die Writes; Last-Write-Wins entsteht beim load→mutate→save der *Aufrufer*.
  `save_session` liest deshalb unter dem Lock den Plattenstand und fuehrt die
  Findings per id zusammen (neueres `updated_at` gewinnt). Ohne Merge bleiben zwei
  Threads bei „1 Finding auf Platte, 2 Erfolgsmeldungen".
- **`session_id` validieren, bevor sie in den Pfad geht.** `^[A-Za-z0-9_-]{1,64}$`
  plus `path.resolve().parent == SESSIONS_DIR.resolve()`; sonst liest
  `load_session("../evil")` fremde JSON und `delete_session` loescht sie.
- **Bestehende Zaehl-Tests mitziehen.** `tests/test_bughunt/test_persistence.py::
  test_calls_ensure_dirs` besteht auf genau EINEM `_ensure_dirs`-Aufruf. Wer ihn
  zusaetzlich in den Lock-Helfer legt, macht den Test rot — den zweiten Aufruf im
  Code entfernen, nicht den Test aufweichen.
- **Ein Lock auf einem geloeschten Inode ist kein Lock.** Die `.lock`-Datei nur im
  gehaltenen `flock` entfernen und nach dem `flock` pruefen, ob der Pfad noch auf
  denselben Inode zeigt (`os.fstat(fd)` gegen `os.stat(path)`, sonst neu oeffnen):
  sonst gibt es ein Fenster, in dem Prozess A einen namenlosen Inode sperrt,
  waehrend B eine neue Datei anlegt — zwei „exklusive" Halter auf demselben Namen.
  `cleanup_old_sessions` entfernt eine Session nur unter ihrem Session-Lock und
  ueberspringt belegte Kandidaten; sonst arbeitet ein aktiver Halter nach dem
  Loeschen unter einem Lock, der seine Datei nicht mehr schuetzt.
- **Der Cleanup-Lock darf `session_start` nicht ausbremsen.** `cleanup_old_sessions`
  laeuft in `session_start`. Nimmt `_remove_session_file` den normalen Session-Lock
  mit `_LOCK_TIMEOUT` (10 s), kostet jeder Start 10 s pro gleichzeitig gehaltener
  Alt-Session — seriell (gemessen 10,03 s bei 1, 30,09 s bei 3 Haltern, R20-A1).
  Cleanup braucht `LOCK_NB` oder einen eigenen kurzen Timeout. Zweitens: die
  Kandidatur nach dem Lock erneut pruefen (mtime/Existenz). Wer vor dem Lock
  auswaehlt, loescht die Datei, die ein paralleler Writer in der Wartezeit frisch
  geschrieben hat (R20-A7, Datenverlust).
- **Dedupe ueber einen Bucket, nicht linear.** `_dedupe_incoming` verglich je Eintrag
  gegen den ganzen Bestand (quadratisch bis kubisch, 1.000 Annahmen ~77 s). Schluessel
  ist die exakte Partition des Vergleichs — `(file, line, pattern_id)` — und der
  eigentliche Vergleich bleibt `is_same_finding` (er behandelt `column` als Wildcard,
  deshalb gehoert `column` NICHT in den Bucket). Nach dem Umbau die Semantik gegen
  beide Faelle pruefen: Spalten-Wildcard verschmilzt, abgeschlossene Findings nicht.
  **Der Bucket-Schluessel muss aus hashbaren Skalaren bestehen:** ein `file`/`line`
  als Liste wirft `TypeError: unhashable type`, und zwar mitten in `save_session` —
  die lineare Fassung merged dieselben Eingaben fehlerfrei (R20-A2).
- **`_atomic_write_json` schreibt kein NaN.** `json.dump(..., allow_nan=False)` plus
  Validierung am Handler (`line` als bool/float/NaN/Infinity ablehnen, `scope` als
  Nicht-String als Envelope-Fehler) — sonst entsteht JSON, das `json.loads` mit
  strengem Parser nicht mehr liest und der naechste Ladeversuch meldet „korrupt"
  statt „ungueltiger Wert". **Die Gegenrichtung fehlt damit noch:** eine Datei, die
  NaN schon enthaelt (Altbestand), laedt fehlerfrei und ist danach bei jedem Save
  mit `ValueError` blockiert, waehrend `session_load_error` `None` meldet (R20-A4).
  Numerische Felder beim Laden sanieren oder als Defekt melden.

- **Session erst schliessen, wenn die Fixwelle durch ist.** `op=triage` und
  `op=verify` brauchen eine OFFENE Session; nach `op=close` lassen sich die Befunde
  nicht mehr auf `fixed` setzen und der Store weiss nicht, welche Version sie
  geschlossen hat. In Runde 20 war die Session vor der Fixwelle zu, der Fix-Stand
  steht nur im CHANGELOG. Hunt-Runden enden mit Report + offener Session, das
  `op=close` kommt nach dem Fix-Commit.

### Persistenz: fts5-memory (ersetzt das abgeschaltete Host-Memory)

> **Hinweis (0.6.71):** analysis und research sind entfernt. Beispiele mit
> `_analysis_session`/`persist_analysis`/`_get_research_session` in diesem
> Abschnitt sind historische Lehren; der aktive Getter ist
> `_get_bughunt_session_obj`.

Session-Zusammenfassungen gehen beim Session-Ende ins lokale `agentiker-fts5-memory`.
Das frueher genutzte Host-Memory ist im Betrieb abgeschaltet (`{}`-Block in der
Config, keine Unit, keine zugehoerigen Tools) — jeder Code, der dorthin persistiert,
ist still tot. `shared/memory.py` exportiert `on_session_end`,
`persist_bughunt`, `search_memory`, `memory_available`.

- **Direkt importieren, nicht `get_entry`.** `from fts5_memory.store import Store`.
  Der frueher genutzte Weg ueber `registry.get_entry(...)` auf ein Host-Tool hat die
  Persistenz monatelang still abgeschaltet (Host-Tools sind in der lokalen Registry
  nicht zu finden). Faellt Import oder Oeffnen aus, `_warn_once` auf warning und die
  Persistenz entfaellt — nicht wieder auf debug, sonst ist der Ausfall unsichtbar.
  **Ein toter Backend ist trotzdem diagnostizierbar, aber nur über zwei Stellen:** die
  `op=close`-Antwort (`persisted: false`, „Memory-Write fehlgeschlagen") und das
  Gateway-Log (`journalctl --user -u hermes-gateway | grep code_intel.memory`) — die
  `_warn_once`-Zeile steht dort genau EINMAL, danach ist der Ausfall stumm. `memory_available()`
  in einem Fremdprozess beweist nichts für den Gateway: dort laufen ein anderer Interpreter
  und ein anderer `sys.path` (`readlink /proc/<pid>/exe`). Ein im Loader `enabled`
  gemeldetes Plugin heißt nicht, dass sein Verzeichnis importierbar ist — die Gegenprobe ist
  `import fts5_memory` mit dem Gateway-eigenen Python. Vor jeder Bewertung „Persistenz
  schreibt nichts" also erst `persisted` aus dem Close und die Logzeile lesen, dann die
  Importierbarkeit im richtigen Interpreter prüfen.
- **API:** `Store(db_path=None, read_only=False)`; `add(content, source, origin,
  scope, skill)` ist idempotent per Inhalts-Hash und liefert `None` bei Duplikat;
  `search(query, limit, scope, skill)`; `close()`. DB: `~/.hermes/fts5_memory/memory.db`.
- **Scope = Domain** (`bughunt`), **Origin =
  `code_intel/<domain>/<session-id>`** bzw. der Aufrufzeitpunkt, wenn es keine Session-ID
  gibt. Ohne eigene Kennung landen alle Laeufe einer Domain in EINEM Origin, und
  `forget_origin` loescht die ganze Historie auf einmal.
- **Kein Zeitstempel in den Content.** Erst ohne Timestamp greift die Idempotenz; das
  Schreibdatum steht in `created_at`. `memory_available()` muss die DB **wirklich lesen**
  (`store.stats()` / `SELECT 1` in try/except) und den Store danach schliessen: `Store.__init__`
  verbindet lazy, ein blosses Konstrukt+`close()` kann nicht fehlschlagen und meldet `True`
  auch bei unlesbarer DB (Pfad ist ein Verzeichnis, Datei kaputt) — die Aufrufer zeigen dann
  „Memory verfuegbar", waehrend jeder Write ausfaellt. Reine Lesepfade (`search_memory`) mit
  `read_only=True` oeffnen, sonst checkpointet `close()` die WAL des laufenden Gateways.
- **Die LLM-Synthese hat kein Gegenstueck.** Das lokale Memory ist BM25-Volltext; die
  Antworttexte sagen das (Belege per `fts5_memory_search`, Synthese beim Agenten).
  Ein Intent-Fallback per LLM entfaellt ebenfalls.
- **Gate:** `scripts/gate_memory_migration.py --check` verbietet den alten Namen im
  Produktivcode, `--selftest` prueft den Pruefer gegen einen Fixture-Baum. Dateien, die
  den Begriff als Migrationsnotiz brauchen (Modul-Docstring, Inventur), tragen
  `gate-allow-honcho` im Text — ohne Marker ist die Datei ein Verstoss.
  **Marker nur im Dateikopf akzeptieren** (erste ~5 Zeilen): als Substring ueber die
  ganze Datei stellte ein beilaeufig erwaehnter Markername die Datei frei — real
  wurde dadurch der Agenten-Skill selbst geprueft-frei und behielt einen toten
  Tool-Verweis. Das Gate-Skript selbst per **Pfad** ausnehmen (es enthaelt die
  Marker-Konstante und die Fixture-Strings), Artefakte pfadgenau
  (`coverage.json` nur in der Wurzel), suffixlose Konfigdateien (`.gitignore`,
  Hook-Skripte) mitscannen, und eine **Positivpruefung** einbauen (z. B.
  `on_session_end` ist in `__init__.py` verdrahtet) — Abwesenheit allein bleibt gruen,
  wenn niemand den Hook aufruft. Das Gate als blockierenden Check in den
  Pre-Commit-Hook haengen (`.githooks/pre-commit` ist ein Symlink auf
  `scripts/pre-commit-hook`), sonst haengt „gruen" daran, dass es jemand von Hand
  startet.
  **Historien-Freistellung abschnittsweise, nicht dateiweise.** Die README zitiert
  die letzten CHANGELOG-Eintraege und nennt dabei zwangslaeufig den alten Namen —
  eine Datei-Freistellung macht daraus einen Dauerpass fuer den ganzen Text, ein
  hartes Verbot macht „aktuelle README" und „gruenes Gate" unvereinbar (der
  naechste README-Commit blockt). Richtig: nur den Bereich ab der
  Changelog-Ueberschrift bis zum AUTO-Endmarker ueberspringen und den Rest der
  Datei weiter pruefen; der `--selftest` deckt beide Seiten ab (Treffer davor wird
  gemeldet, Zitat im Block nicht).
- **Die Migration endet nicht im Plugin.** Die Texte, die der Agent als Preamble
  liest, koennen aus einem archivierten Legacy-Plugin stammen: `archived/legacy/…/
  analysis_profiles.py` sagte weiter „persist in Honcho", waehrend code_intel schon
  sauber war. Nach einem solchen Umbau `search_files` ueber `~/.hermes/plugins/`
  **und** die Profil-Ordner laufen lassen, nicht nur ueber den eigenen Baum — sonst
  ist das Gate gruen und der Prompt nennt weiter das alte Backend.
- **Beim Umbau der Aufrufstellen die Test-Fakes mitziehen.** Sie ersetzen
  `code_intel.bughunt._compat.registry` per `sys.modules` und kennen nur die damals gelesenen
  Attribute; jede neue Funktion aus dem Modul bricht sie mit `cannot import name`
  (siehe `bug-hunt` Punkt 49).
- **Ein Getter, der ein Symbol importiert, das es im Zielmodul nicht gibt, ist ein
  stiller No-Op.** `_get_analysis_session` las `_active_session`, das Modul exportiert
  `_analysis_session`; `_get_bughunt_session` las `get_active_session`, `bughunt_core`
  hat nur `get_tracker()`/`load_session()`. Beide `ImportError` verschwanden im
  `except Exception: logger.debug`, und die Session-Ende-Persistenz schrieb fuer zwei
  von drei Domains nie etwas — die Suite blieb dabei gruen, weil die Tests genau diese
  Getter mockten. Vor dem Umbau die echten Attribute pruefen (`dir(module)`,
  `inspect.signature`), danach im Test mindestens EINEN Pfad gegen das echte Objekt
  fahren (`_analysis_session.start(...)`, `BugHuntSession.from_dict(...)`) statt nur
  gegen ein Fake-Modul: ein Fake mit den erwarteten Attributen zertifiziert die
  Annahme des Testautors, nicht die API. Das gilt auch fuer den EIGENEN Fix: wer
  `_get_analysis_session` im Test monkeypatcht und dort `analysis_id`/`started_at`
  erfindet, pinnt die Attrappe — im echten Pfad fiel der Origin auf den Intent
  zurueck und die zweite Session wurde still verschluckt. Die Funktion, die gerade
  repariert wird, im Test nicht ersetzen; den echten Start (`_analysis_session.start(...)`)
  fahren und die ID von dort lesen. Dasselbe gilt fuer Werte: `to_dict()` liefert
  je nach Modell kein `findings_count`, also aus `len(findings)` rechnen.
- **Zwei Handler mit unterschiedlichem Payload im selben Scope erzeugen divergierende
  Eintraege.** Deshalb gibt es genau einen: `memory.persist_analysis` schreibt nach
  `scope="analysis"`. Der alte `persist_analysis_session` in `analysis_core` (nie
  registriert, haette beim Nachregistrieren doppelt geschrieben) und `memory_hint`
  (nie aufgerufen) sind entfernt. Eine Domain, ein Handler, ein Payload.
- **Ein neuer Turn-Stand ist kein neuer Fakt.** `persist()` schreibt fuer jede Domain ueber
  `store.replace_origins` statt `add`: der alte Stand wird `valid_until`, der neue
  gueltig. Ohne das liefert `search(scope=…)` Zwischenstaende als
  konkurrierende Wahrheiten. `DOMAINS` ist die einzige Quelle fuer den Loop im
  Session-Ende — die Aufrufe standen vorher hart kodiert daneben.
  **Identischer Inhalt ist Erfolg, nicht Fehlschlag:** `replace_origins` meldet dann
  `{added:0, removed:0, superseded:0, reactivated:0}` und schreibt nichts. Wer daraus
  `False` macht, laesst `on_session_end` „Write fehlgeschlagen — Session bleibt fuer Retry"
  loggen und die Session offen halten, obwohl der Stand bereits gespeichert ist. Die
  Zaehler summieren: `written = sum(...) or True`.
- **Beim Entfernen einer Funktion die Tests mitnehmen, nicht schlucken lassen.** Ein Test, der
die geloeschte Funktion in `try: … except Exception: pass` aufruft, bleibt gruen und prueft
nichts — die Assertion danach laeuft ohnehin, weil ein `finally` die Session zuruecksetzt.
Nach jedem API-Abbau `search_files` nach dem Namen ueber `tests/` laufen lassen und die
Aufrufe loeschen oder auf den neuen Pfad umschreiben; ein hangender Docstring-Satz ("wird
verworfen statt persistiert") ist derselbe Befund in Prosa.
- **Beim Persistieren die Session zuruecksetzen — aber nur nach bestaetigtem Write.**
  Ohne Reset bleibt sie `active`, und der naechste Lauf schreibt sie mit neuem Origin erneut
  (E2E: zwei Laeufe = zwei Eintraege). Ein Reset im `finally` verwirft die Analyse aber auch
  dann, wenn `persist_analysis()` `False` zurueckgab (Store-Lock, disk I/O) — transienter
  Fehler = Datenverlust ohne Retry. Reset nur bei `True`; im `off`-Zweig dagegen immer, sonst
  waechst `tools_used` ueber alle Turns unbegrenzt.
- **`bug_hunt_close` persistiert selbst, bevor es den Tracker resettet.** Der Hook-Pfad findet
  danach keine aktive Session mehr; ohne eigenen Write bleibt der Memory-Eintrag der Stand des
  letzten Turns — `status=closed` und `summary` landen nie, obwohl die Antwort „liegt im Memory"
  behauptet. Payload um `status`/`summary`/`closed_at` erweitern (sonst ist der Endstand nicht vom
  Zwischenstand einer offenen Session zu unterscheiden),  in der Antwort `persisted: false` melden,
  wenn der Write scheiterte, und bei offenen Findings eine Warnung mitschicken statt „freeze" zu
  versprechen (Close blockiert keine weiteren Aenderungen). Der Tracker wird nur
  zurueckgesetzt, wenn der Write bestaetigt ist (oder `memory.backend() == "off"`);
  nach einem Fehlschlag bleibt er aktiv und die Antwort traegt `retry` — sonst ist
  der Endstand fuer immer weg, weil der naechste Hook-Lauf keine Session mehr findet.
- **Json-Antworten duplizieren keine Nutzlast.** `groups` beim Report traegt nur die Finding-IDs;
  die Finding-Dicts stehen bereits unter `findings` — eine zweite Kopie verdoppelt die
  Antwortgroesse einer grossen Session und laesst im `concise`-Modus die Summe der Gruppen von
  `total_findings` abweichen.
- **Registrierung: `on_session_finalize`, nicht `on_session_end`.** Der Host feuert
  `on_session_end` nach JEDEM Turn — Persistenz dort schreibt einen Snapshot pro Turn (der
  fruehere `research_hooks` loeschte zusaetzlich Plan und Tracker, offene Recherche nach dem
  ersten Turn tot). `on_session_end`
  bleibt fuer zustandslose Beobachtung; danach `scripts/gen_manifest_capabilities.py` laufen
  lassen, weil `provides_hooks` daraus erzeugt wird. Details im Skill
  `hermes-plugin-development`, Abschnitt Hook-Vertrag.
- **Beim Entfernen einer Faehigkeit keine `*_available: True`-Keys stehen lassen.**
  `local_synthesis_available: True` behauptete nach dem Umbau eine Synthese, die es
  nicht gibt (die Funktion liefert Belege plus Anleitung). Key umbenennen oder
  entfernen — der Agent liest solche Felder als Zusage und erfindet die fehlende
  Synthese nicht, sondern meldet sie als vorhanden.

### Nutzdaten und Grenzen (seit 0.6.10)

- Wurzel: `get_hermes_home()/plugin-data/agentiker-code-intel` (`shared/paths.py`),
  Override `BUGHUNT_DATA_DIR`. `ensure_dirs()` → `migrate_legacy_root()` übernimmt den
  Altstand aus `~/.hermes/data/code_intel` (nur ohne Env-Variable): fehlt das Ziel, wird das
  ganze Verzeichnis verschoben; existiert es schon, werden fehlende Dateien einzeln
  nachgezogen, nichts überschrieben, Konflikt-Dateien bleiben mit Warnung liegen.
  **Bis 0.6.11 brach die Migration ab, sobald das Ziel existierte** — das ist der
  Normalfall (das Zielverzeichnis entsteht beim ersten Start mit neuem Code), also blieb
  der gesamte Altbestand unsichtbar. Diagnose bei „Session nicht gefunden": `SESSIONS_DIR`
  ausdrucken und beide Pfade vergleichen
  (`~/.hermes/plugin-data/agentiker-code-intel/bughunt/sessions` gegen
  `~/.hermes/data/code_intel/bughunt/sessions`), erst danach Datenverlust annehmen. Nach dem
  Fix lässt sich der Altbestand per `migrate_legacy_root()` im Python-Einzeiler
  nachziehen (`sys.path.insert(0, '~/.hermes/plugins')`, dann `code_intel.bughunt._compat.paths`) —
  vorher eine Kopie in den Scratch-Ordner legen.
- **`session_id` mit Präfix `local-` ist Hermes' eigene Session, keine Bug-Hunt-Session.**
  Der Host reicht sie als Argument in jedes Tool durch, auch wenn keines übergeben wurde;
  `bug_hunt_history` antwortete deshalb immer mit „Session … nicht gefunden". Seit 0.6.167
  heisst der Input `hunt_id` (der Dispatcher mappt Legacy-`session_id` nur aus Agent-Args,
  nie aus dem Host-kwarg; `base.hunt_session_id` verwirft `local-…`), die Tool-Seite
  ignoriert die Host-ID — jedes eigene Tool, das `session_id` auswertet, muss das
  ebenfalls tun (nur `local-` schlucken, echte Tippfehler weiter melden).
- **Plugin-Fixes wirken erst nach einem Hermes-Neustart.** Der laufende Prozess hält die
  alten Module im Speicher; eine grüne Suite belegt den Code, nicht das Live-Verhalten.
  Dem Nutzer sagen, statt denselben Fehler erneut zu jagen. **Erkennungsmerkmal:**
  `plugin-deploy` meldet `live now: handlers, hooks, commands`, aber ein NEUES Antwortfeld
  fehlt (z.B. `auto_findings_omitted`) oder ein neuer Fehlertext kommt nicht — dann ist
  das Submodul gecacht (`bughunt.tools.scan`, `shared.grep_batch`, `shared.tool_call`),
  nicht der Handler. Der Fix ist im Frischprozess belegt, live erst nach Neustart.
- **Argumente in Fehlertexten und Antworten an EINER Stelle kuerzen.**
  `base.short_arg(value, limit=64)` liefert `…(len=N)` fuer lange Eingaben,
  `session._short` ist nur ein Alias darauf. Jeder Handler, der eine `session_id` in
  `_err(...)`, in ein Echo-Feld oder in eine `instruction` setzt, ruft ihn auf —
  `_err` schreibt denselben Text in `error` und `message`, eine 100k-Zeichen-ID ergab
  sonst Kilobyte-Antworten. Echo-Felder, die der Client braucht, mit `limit=200`
  kuerzen, damit normale IDs unveraendert zurueckkommen. Gegenprobe parametrisiert
  ueber ALLE Handler-Ops statt nur ueber die gemeldete Stelle: derselbe Pfad lag in
  `scan`, `verify` und `fix`, waehrend `list`/`close` schon sauber waren. **Auch die
  Ops abseits der Hauptachse mitnehmen:** `history` und `pattern`
  (`save_from_session`/`import_from_session`) schrieben die Roh-ID weiter und
  lieferten 4101 B, weil die A5-Testliste sie nicht enthielt (R20-B2). Wer eine
  Ops-Liste fuer die Gegenprobe schreibt, aus dem Schema generieren, nicht abschreiben.
- `bug_hunt_export` schreibt **ausschliesslich** unter `EXPORTS_DIR`
  (`plugin-data/agentiker-code-intel/bughunt/exports`): relative Pfade werden dorthin
  aufgelöst, `../` und Ziele wie `~/.bashrc` sind gesperrt, und ein absoluter Pfad
  AUSSERHALB dieses Verzeichnisses wird mit
  `output muss unter …/exports liegen` abgelehnt (auch `/tmp/…`). Wer den Report
  neben den Code legen will, exportiert in `exports/` und kopiert ihn dann selbst.
  Der Export enthält **keine Finding-IDs** — er taugt für den Bericht, nicht für
  den Triage-Lauf.
- **`format` bestimmt den Inhalt, nicht die Dateiendung** — der Default ist `json`.
  `export(output="…/REPORT.md")` ohne `format="markdown"` schreibt JSON in eine
  `.md`-Datei. Nach dem Schliessen der Session (`op="close"` mit `summary`) erneut
  exportieren, damit Status und Zusammenfassung im Report stehen.
- grep-Scans übergeben das Muster als `-e <pattern>` mit `--` vor dem Pfad, sonst
  liest grep ein gespeichertes Pattern, das mit `-` beginnt, als Option.
- Schema-Budget: 18.000 Zeichen eager im Pre-Commit; der Op-Kurzindex der
  Dispatcher-Beschreibung ist auf `_OP_DESC_LIMIT = 45` Zeichen gekürzt. Jeder neue
  Op kostet dort sofort Budget — vor dem Commit `scripts/tool_schema_audit.py`
  laufen lassen, es gilt die Zahl, die der Hook druckt.

### Scan-Performance (seit 0.6.0)

- Alle grep-Patterns laufen in **einem** Subprozess pro `--include`-Gruppe
  (`shared/grep_batch.py`) statt einem Prozess pro Pattern. Ergebnisse sind
  identisch, der Dateibaum wird nur einmal durchlaufen.
- Patterns laufen als **ERE** (`grep -E`), nicht BRE: sie werden zur Zuordnung
  ohnehin als Python-Regex kompiliert, und unter BRE waren `(`, `|`, `?`, `{n,}`
  literal — 19 der 43 Patterns waren dort sogar Syntaxfehler (rc=2) und rissen
  den ganzen Chunk mit. Muster, die ERE nicht kompiliert (`eval(`), laufen
  einzeln und dann als `-F`-Literal; PCRE-Konstrukte (`(?…`) gehen an
  `regex_batch`, weil grep -E sie nicht als Fehler meldet und lautlos 0 Treffer
  liefert.
- **Gematcht wird gegen den vollen, ungestrippten Zeileninhalt.** `_parse_grep_line`
  kuerzt die Evidence auf 300 Zeichen und strippt sie; wer die Zuordnung
  (`matcher.search`) auf dieser Kopie macht, verliert Treffer hinter Spalte 300
  (Minified/Generated Code) und jeden Whitespace-Anker (`^    assert `). Gegen
  `_raw` matchen, gekuerzt nur ausliefern.
- **Drei Stellen, an denen ein Pattern still 0 Treffer liefert — vor jedem
  "Keine Treffer" im Report pruefen:** (1) Escaping-Ebene: `\\.` im JSON-Wert
  sucht einen literalen Backslash, 13 Patterns der Regex→grep-Migration trugen
  eine Ebene zu viel (S002 Secrets, S004 SQLi, S006 JWT darunter); (2) Dialekt:
  `grep` ohne `-E` liest `(`, `|`, `?` literal, C009 fand 0 statt 2 Treffer;
  (3) `--include` matcht den Basisnamen, ein Glob mit Verzeichnisanteil
  (`**/admin/**/*.tsx` → `admin/*.tsx`) trifft nie — sieben Patterns inklusive
  des P0-Auth-Bypass scannen dann null Dateien. Der Positiv-Fixture-Test unten
  ist die einzige Gegenmassnahme, die alle drei abdeckt.
- **`grep` rc=2 heisst nicht "Pattern kaputt".** Ein unlesbares File (chmod 000) oder ein
  Verzeichnis im Baum laesst grep mit rc=2 enden, **hat aber gueltige Treffer im stdout**.
  Wird stdout bei rc=2 verworfen und in den `-F`-Fallback geschickt, findet der das
  Regex-Literal nie („`eval\(`" als Fixed-String) — ein einziges unlesbares File loescht
  damit alle Treffer des Laufs. **Nicht nach stderr-Schluesselwoertern entscheiden:** die
  Meldungen sind lokalisiert (`grep: »(« oder »\(« ohne schließende Klammer`) und ein
  Dateiname mit `invalid` im Pfad macht jede Textheuristik falsch — dann ist der
  Datenverlust zurueck. GNU grep kompiliert alle Muster **vor** dem Scannen, also gilt
  deterministisch: nicht-leeres stdout = Datei-Fehler (Treffer zurueckgeben), leeres
  stdout = echter Syntaxfehler (`None` → Einzel-Fallback → `-F`). Gegenprobe mit
  `chmod 000` auf einer Datei **namens `invalid_creds.py`** neben einer Treffer-Datei: der
  Treffer muss bleiben (als root nicht reproduzierbar — dann skip).
- `scan_type="code_search"` mit Regex in `scan_query` wird als grep ausgefuehrt —
  vorher liefen diese 13 Patterns nie, weil `code_search` ein AST-Tool ist.
- **Argumentlisten nie sortieren, um einen Gruppenschluessel zu bauen — und `tuple(flags)` ist
  auch nicht kanonisch.** Zwei Fehler derselben Stelle: `sorted(flags)` zerlegt die
  (Option, Wert)-Tupel zu `('*.js','--include',…)`, grep liest den Glob dann als Datei
  (`grep: *.js: Datei oder Verzeichnis nicht gefunden`, rc=2, 0 Treffer). `tuple(flags)`
  bleibt zwar paarweise intakt, ist aber nur *deterministisch*: `**/*.{ts,tsx}` und
  `**/*.{tsx,ts}` ergeben verschiedene Tupel und damit zwei Laeufe ueber denselben Baum.
  Richtig ist ein Key aus **sortierten Paaren** und die flache Reihenfolge erst beim
  Kommando-Bau:
  ```python
  pairs = tuple(sorted(zip(flags[::2], flags[1::2])))      # Gruppenkey
  flat = tuple(item for pair in pairs for item in pair)     # an grep
  ```
  Gegenprobe: zwei Patterns mit gleichwertigen Glob-Schreibweisen muessen in EINEM Lauf
  landen **und** Treffer liefern — ein Test, der die Gruppierung nicht ausfuehrt, sieht
  beide Fehler nicht.
- **Ein einzelnes File ist ein gueltiges Scan-Ziel.** `os.path.isdir` allein lehnt es ab; `-H`
  gehoert in jeden grep-Aufruf, sonst verliert der Einzeldatei-Lauf den Pfad in der Trefferzeile.
  Ein unlesbares Verzeichnis ist ein eigener Status (`unreadable` ueber `os.access(R_OK|X_OK)`) —
  ohne die Rechtepruefung faellt chmod 000 als „Syntaxfehler" durch und der Scan meldet
  „Keine Treffer".
- **Nur dict-Antworten fremder Tools sind verwertbar.** `_interpret_code_intel_result` behandelte
  `"null"`, `[]` und Zahlen als `ok`; danach meldet der Scan Sauberkeit ohne Datengrundlage.
  Alles, was kein dict ist, ist ein Fehler mit dem Typnamen im Text.
- **Die Antwortform fremder Tools live abrufen, nicht aus dem Handler erraten.** Drei
  code_intel-Patterns waren strukturell tot, weil der Extractor die falsche Form las:
  `code_search op=todo_finder` liefert `findings[].text` (nicht `matches[].match`),
  `search_by_error` verlangt den Pflichtparameter `error` (ohne ihn: „Scan übersprungen"),
  und `code_lsp op=diagnostics` erwartet eine **Datei** — mit dem Projektordner antwortet
  es `{"status":"ok","warning":"Is a directory"}`, also „sauber" fuer ein P0-Pattern.
  Solche Ops gehoeren in den Instruction-Zweig („bitte ausführen"), nicht in die
  Auto-Scan-Map. **Eine Instruction muss aber selbst ausfuehrbar sein:** Pflichtparameter
  nennen (`code_search op=search_by_error error=<Fehlertext>`) und das richtige Ziel
  (`code_lsp op=diagnostics path=<Datei>` je Datei, nicht der Projektordner). Ein
  handlungsunfaehiger Hinweis ersetzt ein falsches „sauber" nur durch ein Achselzucken —
  der Reviewer zaehlt das zu Recht als offenen Befund, nicht als Fix. Vor dem Einbau eines
  Extractors die echte Antwort einmal abrufen und die
  Feldnamen aus der Ausgabe ablesen.
- **Ein explizit gewaehltes Preset darf der Framework-Filter nicht halbieren.** Der Filter
  lief auch bei `preset=`/`patterns=`: `all` lieferte 37 von 67, `go-backend` verlor seine
  Go-Patterns, `medusa-admin` endete mit „Keine Patterns gefunden für: []". Regel: `all` ist
  ein Vollscan und filtert nie, bei expliziter Auswahl wird nicht gefiltert — der Filter
  gehoert nur auf die automatische Vorauswahl. Bei 0 aufgeloesten Patterns die Differenz
  nennen, nicht `[]` melden (die Meldung zeigt sonst die schon aufgeloeste, leere Liste).
- **Timeout und fehlender Pfad sind Status, keine leere Trefferliste.** `grep_batch` und
  `regex_batch` nehmen ein `status`-Dict (`pattern_id → timeout|missing_path|error`); eine
  leere Liste heisst dann nachweislich „nichts gefunden". Ohne diesen Kanal meldet der
  Runner „ℹ️ Keine Treffer" fuer einen Scan, der nie lief — bei abgelaufenem Budget, bei
  `project_root` ohne Verzeichnis (jeder grep rc=2) und bei unlesbarem Baum. Den Status
  IMMER durchreichen (auch bei Regex-Patterns) und im Report als „KEINE Aussage moeglich"
  ausweisen;  `regex_batch` braucht dafuer ein echtes Zeitbudget, sonst haengt ein
  backtracking-intensives Muster bis zum Host-Timeout. Das Budget hat drei Teile:
  Zeilen ueber `MAX_LINE_CHARS` (20 000) werden gekappt (Status `line_truncated` —
  auf einer 1-MB-Zeile bekommt `[^;]{0,400}?` an jeder Position 400 Anlaeufe), jedes
  Muster laeuft einmal gegen eine 1-KB-Kanarie (`slow_pattern` bei >0,2 s) und die
  Deadline wird zusaetzlich **pro Muster** geprueft, nicht nur pro Datei. Ehrliche
  Grenze: echtes ReDoS (`(a+)+b`) haengt auch die Kanarie — dagegen hilft nur
  Prozess-Isolation. Das gehoert in die Limitations des Releases, nicht als
  „geloest" in den CHANGELOG.
- `_timeout_executor` hat 4 Worker statt 1.
- `scripts/lint_patterns.py` erzwingt `false_positive_notes` (>= 20 Zeichen),
  eindeutige IDs und gueltige Severities. Alle 67 Patterns haben Notes.
- **Jede Regel braucht einen Positiv-Test, sonst ist "kein Treffer" nicht von
  "Regel kaputt" zu unterscheiden.** Fuer `scan_type=regex` je eine Fixture-Datei
  mit gepflanzter Luecke (`~/.hermes/cache/scratch/vuln-fixture/`) und im Test
  behaupten, dass die Regel dort trifft — plus ein Negativ-Fall, damit die Regel
  nicht einfach alles matcht. Grund: eine Regel mit kaputtem Quoting liefert still
  0 Treffer und sieht im Report wie ein sauberes Projekt aus.
- **Regeln nicht auf nackte Property-/Methodennamen stuetzen.** `params.`,
  `query.`, `body.`, `exec(`, `open(`, `join(` treffen auch `regexp.exec(...)`,
  `Signer.open(...)` und `path.join(...)` — im TypeScript-Alltag zwei Falschtreffer
  pro Datei. Input-Belege qualifizieren (`req.params`, `request.args`, `ctx.body`),
  Shell-/Dateifunktionen mit Zusatzbedingung (`+ var`, `${`, `shell=True`).
  Reichweite lieber eine Ebene enger als Severity-Buckets ohne eigene Regel
  (S025/S026).

### Recherche (nicht in code_intel)

Die research-Domain wurde 2026-12-21 entfernt. Recherche laeuft ueber Firecrawl MCP
(`firecrawl_search`, `firecrawl_scrape`, `firecrawl_extract`, Firecrawl auf
localhost:3002); gespeicherte Alt-Ergebnisse (25 results, 12 plans) liegen in
fts5_memory unter `scope=research` mit Origin `scout-research/<id>`.

| Schnelle Web-Suche | `mcp_firecrawl_firecrawl_search` | `web_search` | Firecrawl ist FIRST laut SOUL.md |
| DB Health-Check | `mcp_postgres_mcp_analyze_db_health` | Manuelle Queries | Indizes, Connections, Vacuums in einem |
| UI Gap Analysis | `code_review(op="ui_gap")` (code_intel) | Manuelles Form-Vergleichen | Backend vs Frontend automatisch |
| Code Review zwischen Branches | `code_review(op="review_assistant")` (code_intel) | Manuelles Diff-Checken | Security + Complexity + Dead Code |
| Framework erkennen | `code_meta(op="framework")` (code_intel) | `package.json` + `go.mod` lesen | Automatischer Tech-Stack |
| Nach Session-Details suchen | `session_search(query=...)` | `grep` über die Session-Dateien | FTS5, schnell, strukturiert |

### 🔴 Wann NIEMALS grep im Terminal

| Vermeiden | Weil | Stattdessen |
|-----------|------|-------------|
| `grep -rn "pattern" *.ts` | False Positives aus Kommentaren | `code_search` (AST) |
| `grep -rn "class Foo"` | Findet auch Kommentare/Strings | `code_symbols(kind="class")` |
| `grep -rn "import.*from"` | Kein Struktur-Bewusstsein | `code_search(preset="imports")` |
| `grep -rn "function"` | Matcht auch Aufrufe | `code_symbols(kind="function")` |
| `find . -name "*.ts"` | `search_files(target="files")` ist schneller | `search_files(target="files")` |
| `grep nach Fehlern in Logs` | ✅ **AUSNAHME** — Build/Git/Pre-Commit | `terminal("grep ...")` ist OK |

## Intent Detection (Single Hook)

Ein `pre_llm_call` Hook ersetzt 3 separate Hooks. Bei Keyword-Overlap gewinnt die spezifischere Domain:

| Eingabe | Erkannt | Grund |
|---------|---------|-------|
| "analysiere den bug" | bug | bughunt gewinnt (analysis existiert nicht mehr) |
| "recherchiere den markt" | research | Hint nennt Firecrawl MCP + fts5_memory (scope research) |
| "scan auf security" | bug | bug priorisiert |
| "sql query langsam" | db | db > code |

## Bug-Hunt-Runden: erfassen und verifizieren

* **Severity-Vokabular ist enger als der Report — aber P4 wird seit 0.6.36 angenommen.**
  `bug_hunt_finding` akzeptiert `P0..P3`/`INFO` und bildet `P4` auf `INFO` ab; bis
  0.6.35 kam „Wertfehler: severity: 'P4' nicht erlaubt", obwohl Reports P4 als
  Altbestand zählen (`severity_buckets`). P4-Befunde deshalb weiterhin mit `[P4]` im
  Titel erfassen — der Titel ist die einzige Spur, die die Stufe erhält.
* **Proben-Env explizit setzen.** Die Shell exportiert `HERMES_HOME` und `BUGHUNT_DATA_DIR`
  (Altlast). Jede Probe mit `env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=… BUGHUNT_DATA_DIR=$(mktemp -d)
  HERMES_HOME=$(mktemp -d)` starten, sonst schreibt sie in den Live-Store und in die echte
  fts5-Memory.
* **Subagent-Befunde sind Selbstauskunft.** Vor dem Report jeden Reproducer erneut fahren
  (Ausgabe muss identisch sein) und strukturelle Aussagen am Quelltext nachlesen; erst dann
  Severity kalibrieren. In Runde 9 waren sechs gemeldete Kandidaten nach der Gegenprüfung
  kein Befund.

## Deployment

```yaml
# ~/.hermes/config.yaml
plugins:
  enabled:
    - code_intel  # statt bughunt, deep-research; analysis -> code_intel

skills:
  external_dirs:
    - ~/.hermes/plugins/code_intel/skills/
```

Nach config-Änderung: `pkill hermes && hermes`

## Hook-Vertrag (Hermes 0.23.1)

Es gibt genau EINEN `pre_llm_call`-Hook: `shared/intent.py::on_pre_llm_call`.

Hermes uebergibt seit 0.23.1:

```text
session_id, task_id, turn_id, user_message, conversation_history,
is_first_turn, model, platform, parent_session_id, sender_id
```

`messages` gibt es NICHT mehr. `shared/intent._last_user_message(kwargs)` liest deshalb in
dieser Reihenfolge: `user_message` -> letzte User-Nachricht aus `conversation_history` ->
`messages` (Altverhalten). Content darf `str` oder eine Block-Liste sein.

Der Bug-Hunt-Sessionblock kommt nicht mehr aus einem eigenen (nie registrierten) Hook,
sondern aus `bughunt_hooks.session_context()`, das der Intent-Hook bei Domain `bug` anhaengt.

Regel: Ein Hook, der einen Kwarg liest, den Hermes nicht mehr sendet, faellt STILL aus
(kein Log, kein Fehler). Deshalb haelt `tests/test_shared/test_hook_contract.py` den
Kwarg-Satz fest.

## Tool-Dispatch

Domain-Module rufen Hermes-Tools ueber `code_intel.bughunt._compat.registry.registry.dispatch(name, args)`.
In `register(ctx)` wird die echte Hermes-Registry via `ctx.dispatch_tool` angebunden.
KEIN `tools.registry`-Shim mehr: der zeigte frueher auf eine lokale Dummy-Registry,
wodurch die damaligen Memory-Tools, `code_search_by_error` usw. wirkungslos waren.

Drei Fallen beim Aufruf fremder Plugins:

- **Legacy-Namen gehoeren zentral in `Registry.dispatch()`, nicht an die Aufrufstellen.**
  code_intel (ab 0.6.25) registriert nur noch 7 Namespace-Dispatcher; `code_symbols`
  usw. laufen in `Unknown tool`. Ein Alias-Layer, den nur einzelne Aufrufer benutzen,
  ist wirkungslos: er existierte, hing aber an 2 von ~50 Stellen — der Rest lieferte
  `Unknown tool: code_symbols` und code-intel-Tools gaben still leere Listen zurueck
  („✅ success" mit `symbols: 0`). `dispatch()` muss deshalb selbst aufloesen:
  Namen direkt probieren, bei aktivierten Namespaces auf `<dispatcher>` + `op`
  umschreiben und nach einer `Unknown tool`-Antwort in die Gegenrichtung wiederholen.
- **Das Verfuegbarkeits-Praedikat muss die Host-Registry fragen.**
  `registry.get_entry()` kennt nur plugin-interne Handler; fuer ein Host-Tool wie
  `code_search` liefert es immer `False` — dann schreibt `resolve_tool_call()` nie um.
  Richtig ist `tools.registry.registry.get_entry(name)` (ohne expliziten Scope sucht sie
  im aktuellen) **oder** die lokale Registry (`hermes_has_tool()`), nie nur letztere.
  **Konkreter Schaden:** das damalige Memory-Modul holte seinen Handler
  genau so — die drei Persistenz-Hooks liefen dadurch ins Leere, ohne Fehler und ohne
  Log auf info. Das externe Memory-Backend ist im Host zusaetzlich gar nicht mehr
  installiert (leere Config-Sektion, keine Unit, keine passenden Tools). Ein Hook, der ein
  fremdes Tool per `get_entry` holt, ist ein stiller Ausfall: bei jedem solchen
  Zugriff `hermes_has_tool()` gegenpruefen und im Zweifel direkt importieren
  (Migrationsweg: [code_intel/references/bughunt-legacy/honcho-migration.md](code_intel/references/bughunt-legacy/honcho-migration.md)).
- **`Unknown tool` kommt als String zurueck, nicht als Exception.** Jede
  `except Exception: logger.debug(...)`-Kette schluckt ihn, und der Aufrufer sieht ein
  leeres Ergebnis statt eines Fehlers. Nach einem Dispatch fremder Tools das Ergebnis
  auf das Muster pruefen, bevor es als Daten weiterverarbeitet wird.
- **Eine leere oder fehlerhafte Dispatch-Antwort ist kein "Keine Treffer".**
  `dispatch` liefert `None` (Exception im Host-Tool), `{"error": …}` oder `{}`;
  wer das durch den Finding-Extractor laufen laesst, meldet `tool_status: ok`
  mit 0 Befunden — der Report behauptet dann einen sauberen Scan, der nie lief.
  Antwort bewerten (None / `error` / `status=error` / leer), den Legacy-Namen
  als Rueckfall versuchen, erst dann Fehlerstatus melden. `hermes_has_tool`
  gehoert dafuer in ein eigenes try/except, sonst kippt eine Host-Exception den
  gesamten Scan-Batch statt nur eines Patterns.

### code_intel-Ergebnisse maschinell lesen

- **`_raw=True` gibt JSON statt Rich-Panel.** Implementiert in `code_symbols_tool`,
  `code_diagnostics_tool`, `code_references_tool`, `code_tests_for_symbol_tool` — die
  `_handle_*`-Wrapper muessen den Parameter durchreichen. Taten sie nicht: der
  `_raw`-Vertrag endete eine Ebene zu frueh, `json.loads` scheiterte am Panel-Text und
  die Daten gingen verloren, nicht die Formatierung. `_call_tool` setzt `_raw` deshalb
  selbst und wiederholt ohne den Parameter, wenn ein Tool ihn nicht kennt.
- **Ein Ergebnis in 0–1 ms mit `status: ok` und leeren Feldern ist ein Fehler, kein
  schneller Lauf.** Echte Analyse kostet Millisekunden bis Sekunden; die Laufzeit ist
  das billigste Signal fuer „Backend nicht erreichbar / Dispatch ins Leere".
- Weitere code_intel-Fallen (Panel-Format, fehlende Grammatiken, doppelte
  Handler-Definitionen): Skill `agentiker-code-intel`.

## Live-Debug aller Ops (nach jeder Aenderung an Dispatch oder Tool-Daten)

`pytest` bleibt gruen, weil die Suite gegen Mocks laeuft. Die Fehler sitzen im
Dispatch-Pfad und in der Datenform — die findet nur ein Aufruf ueber die echte
Registrierung:

1. `scripts/debug_all_tools.py` ruft jeden der 14 Ops mit Fixture-Argumenten ueber
   `shared.tool_registry.collect()` auf und schreibt Status, Laufzeit, Ausgabegroesse
   und Vorschau nach `/tmp/code_intel_debug_report.json`. `SCOUT_TIMEOUT` begrenzt einzelne
   Ops, `bughunt` als Argument filtert auf die Domain.
2. `scripts/e2e_code_intel_probe.py` stellt den Hermes-Host nach
   (`HostAdapter.dispatch_tool` + `HostRegistryView.get_entry`, dann
   `registry.bind_context(host)`) und laesst die Tool-Handler gegen echten
   code_intel-Code laufen. Erwartung: Symbole > 0, Security-Findings > 0,
   Architecture-/Performance-Sections gefuellt. Laeuft mit dem Hermes-Python, nicht
   mit `/usr/bin/python3` (dort fehlen die Host-Module).
3. Sequenz-Ops in Kette testen (`start → finding → list → triage → verify → report →
   export → close`). Einzelaufrufe mit erfundener `session_id` belegen
   nur die Validierung, nicht den Pfad.
4. Jeder Fund bekommt einen Regressionstest in `tests/test_live_debug_regressions.py`.
   Die Bug-Klasse ist „✅ success mit leeren Feldern" — genau die faengt kein
   bestehender Test. Schema-Drift separat: `tests/test_registry_drift.py`
   (nach Schema-Aenderungen `scripts/gen_tool_registry.py` laufen lassen, sonst rot).
5. Fremde Plugin-Aenderungen (z. B. `_raw`-Durchreichung in code_intel) in der
   eigenen Suite nicht mitpruefen — dort laufen lassen und pre-existing Failures mit
   `git stash push -- <dateien>` → Test → `git stash pop` belegen, statt sie dem
   eigenen Fix anzulasten.

- **`collect()` liefert `ToolDef`s, deren `.handler` bei der JSON-Domaene
  (bughunt) `None` ist** — dort steht die Registrierung in `handler_module` /
  `handler_name`. Ein Harness, der nur `tool.handler` nimmt, meldet fuer jeden dieser Ops
  "Handler nicht gefunden" und sieht wie ein Tool-Bug aus. Aufloesen mit
  `tool.handler or getattr(importlib.import_module(tool.handler_module), tool.handler_name)`.

Fixture-Argumente pro Op, die Bug-Klassen und das Host-Adapter-Muster:
[code_intel/references/bughunt-legacy/live-debug-ops.md](code_intel/references/bughunt-legacy/live-debug-ops.md)
