# Runde 1-B — Schema↔Handler-Abgleich (agentiker-scout 0.6.13)

**Stand:** 2026-12-02 · Plugin: `/home/jo/.hermes/plugins/scout` · Version 0.6.13 (`VERSION`)
**Methode:** 50 Tool-Definitionen aus `shared.tool_registry.collect()` gegen die Handler-Quellen
geprüft; jeder Verdacht in einem **Frischprozess** mit `SCOUT_DATA_DIR` auf ein temporäres
Verzeichnis reproduziert (Interpreter: `env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python`).
Temporäre Sessions wurden am Ende jedes Probes per `core.delete_session()` entfernt.
**Keine Datei im Plugin geändert.**

Telemetrie des Abgleichs:

| Kennzahl | Wert |
|---|---|
| Tools im Katalog (`collect()`) | 50 (analysis 20, bughunt 13, research 17) |
| Tools mit mind. einem toten Parameter | 17 |
| `response_format`-Deklarationen | 18 — davon **17 tot** (nur `bug_hunt_pattern` liest es) |
| Handler-Parameter, die im Schema fehlen | 18 über 6 Handler (dazu 9 reine Flach-Aliasnamen, die nur im `pattern`-Objekt deklariert sind) |
| Ops, deren Schema-Beschreibung der Handler-Wirkung widerspricht | 4 (`verify`, `fix`, `stats`, `pattern`) |
| Registry-Drift (`scout_tool_registry.json` vs. live) | 0 |

---

## P1 — Der Agent glaubt zu handeln, es passiert nichts

### B01. `bug_hunt_verify` verifiziert nichts — reine Anleitung, Status bleibt `open`
**`bughunt/tools/scan.py:180-211`** · Schema-Text: `bughunt/data/tool_schemas.json:288` · **P1**

**Beleg** — Schema verspricht Statusänderung und Zählwerte:
```
"description": "Mark findings as verified after you reproduced or confirmed them. Returns the
verified findings and the remaining open count. Use it before closing a session ..."
```
Handler setzt keinen Status und gibt keine Zählwerte zurück:
```python
# scan.py:208
    return base._ok({
        "finding_id": finding_id, "finding": finding,
        "instruction": " | ".join(parts) if parts else "Manuelle Prüfung nötig.",
    })
```
Repro (Frischprozess):
```
verify keys: ['finding', 'finding_id', 'instruction', 'status']
status after verify: ['open']
```
`verified_findings`/`remaining_open` existieren nicht. Ein Agent, der `verify` vor `close`
aufruft, hält den Befund für bestätigt; der Report weist ihn weiter als offen aus.

**Fix-Skizze:** entweder Handler implementieren (`session.update_finding(fid, {"status": "verified"})`,
`core.save_session`, Rückgabe `verified_findings` + `remaining_open`) oder Beschreibung auf
"gibt Prüfanweisung, ändert nichts" zurückschneiden — die aktuelle Formulierung ist die
teurere Variante, weil sie einen falschen Zustand im Agenten erzeugt.

---

### B02. `bug_hunt_fix` fixiert und protokolliert nichts; `fix_instruction` wird verworfen
**`bughunt/tools/scan.py:218-278`** · Schema: `bughunt/data/tool_schemas.json:314` · **P1**

**Beleg** — Schema:
```
"Record that a finding was fixed, with the fix description and optional commit reference.
Returns the updated finding with status fixed."
```
Handler baut nur einen Prompt und speichert nie:
```python
# scan.py:232, 256-261
    fix_override = args.get("fix_instruction", "")
    ...
    if fix_override:
        finding["suggested_fix"] = fix_override      # nur im RAM-Dict der Session
    prompt = fix_mod.build_fix_prompt(finding, pattern)
```
Repro:
```
fix keys: ['file','finding_id','fix_prompt','instruction','line','pattern_id','session_id','severity','title']
status after fix: ['open']
suggested_fix persisted: ['']
```
Zwei Fehler in einem: (a) der Op heißt `fix`, ändert aber keinen Status — ein `commit`-Parameter
existiert gar nicht; (b) die Mutation von `finding["suggested_fix"]` wird nicht persistiert
(kein `core.save_session`), geht also mit dem Prozess verloren. Zusätzlich verweist die
Rückgabe-Anweisung auf `bug_hunt_finding(..., status='fixed')` — das ist selbst eine Attrappe
(siehe B05).

**Fix-Skizze:** `fix` als Prompt-Builder umbenennen (`bug_hunt_fix_prompt`) *und* einen
`bug_hunt_resolve(session_id, finding_id, resolution, commit)` ergänzen, der
`update_finding({"status": "fixed", "notes": resolution})` + `save_session` ausführt. Bis dahin:
Beschreibung ehrlich machen.

---

### B03. `preset` ist über den Dispatcher unerreichbar — Pflichtliste fordert `patterns`
**`bughunt/tools/scan.py:139`** + Schema `bughunt/data/tool_schemas.json:188` · **P1**

**Beleg:** Der Handler kennt Presets (`scan.py:139`, aufgelöst in `_resolve_scan_patterns`,
`scan.py:14-19`) und überschreibt damit `pattern_ids` vollständig:
```python
    pattern_ids = args.get("patterns", [])
    preset_name = args.get("preset", "")
```
Der Dispatcher prüft aber `required` **vor** dem Handler (`namespaces.py:226`), und
`bug_hunt_scan.required = ["session_id", "patterns"]`. Repro:
```
bughunt {"op":"scan","session_id":sid,"preset":"python-backend"}
  -> {"status":"error","namespace":"bughunt","error":"scan: Pflichtparameter fehlt: patterns"}
```
`patterns=[]` kommt durch die Prüfung, scheitert dann aber in `scan.py:152`:
```
scan patterns=[]  -> {"error":"Keine Patterns gefunden für: []"}
```
Damit ist die gesamte Preset-Fähigkeit (8 Presets: `all`, `go-backend`, `medusa-admin`,
`medusa-backend`, `medusa-full`, `nextjs-storefront`, `python-backend`, `typescript-generic`)
toter Code. Umgekehrt: gibt man beides an, gewinnt das Preset und `patterns` wird still ignoriert.

**Fix-Skizze:** `required` für `scan` auf `["session_id"]` senken und im Handler
`if not pattern_ids and not preset_name: return _err("patterns oder preset erforderlich")`.
Zusätzlich `preset` mit `enum` der 8 Preset-Namen ins Schema.

---

### B04. Gemergtes `action`-Enum im `research`-Dispatcher verschluckt 5 von 6 Update-Aktionen
**`namespaces.py:141`** (Enum des **ersten** Ops gewinnt) · **P1**

**Beleg:** `_merged_parameters` kopiert nur beim ersten Vorkommen das ganze Spec-Dict inkl.
`enum` und aktualisiert später nie:
```python
# namespaces.py:141
            props[name] = {k: v for k, v in spec.items() if k in ("type", "items", "enum")}
```
Konflikt-Behandlung gibt es nur für `type` (`namespaces.py:160-172`), nicht für `enum`.
Konkret im `research`-Namespace:
```
research_cleanup  action=['plans','all']
research_tag      action=['add','remove','set','clear']
research_update   action=['patch','delete','tag','verify','merge','compare']
=> gemergt:       action=['plans','all']        # aus research_cleanup
```
Das Modell sieht also für `research(op="update", action="delete")` nur `plans|all`. Wer dem
Enum folgt, kann `update/tag/verify/merge/compare` nie erreichen; Provider mit
serverseitiger Enum-Validierung weisen den Call sogar ab, bevor der Handler ihn sieht.

**Fix-Skizze:** Enums beim Merge vereinigen (`merged_enum = union`) statt first-wins, oder —
sauberer — pro Op ein `enum`-Set im Schema behalten und im Dispatcher gegen das **Ziel-Tool**
validieren (`if value not in target_enum: _error(...)`). Ein Union-Enum allein ist irreführend,
weil `plans` für `research_update` weiterhin falsch ist.

---

### B05. `bug_hunt_finding` akzeptiert `status` beliebig, speichert Müll und meldet `open`
**`bughunt/tools/session.py:73`** + Antwort `:84` vgl. `bughunt/core/model.py:133` · **P1**

**Beleg:**
```python
# session.py:73
        status=args.get("status", "open"),
...
# session.py:83-84
    payload = {"finding_id": finding_id, "title": title, "severity": severity,
               "status": "open", "created": created,
```
`status` ist nicht im Schema (`bug_hunt_finding` props = session_id,title,severity,file,line,
description,evidence,pattern_id), wird aber gelesen und **ungeprüft** gespeichert. Die Antwort
hardcodet dagegen `"open"`. Repro:
```
-- finding status=bogus -> {..., "status": "open", "created": true, ...}
stored status of Beta = ['banana']
```
Folge: der Befund liegt mit `status="banana"` in der Session. `get_findings(status=...)`
(`model.py:187`) und `bug_hunt_stats` (`session.py:259`) gruppieren danach — der Datensatz ist
für jede Status-Filterung unsichtbar und taucht im Report unter keiner Sektion auf (B06).

**Fix-Skizze:** `if not core.Finding.validate_status(status): return _err(...)` (wie in
`session.py:157` bereits vorhanden), `status` ins Schema mit `enum: FINDING_STATUSES`, und in
der Antwort den **gespeicherten** Status zurückgeben statt einer Konstanten.

---

### B06. `group_by="status"` ist deklariert, liefert aber einen Report ohne Findings
**`bughunt/tools/session.py:186-189`** → `bughunt/core/tracking.py:132-171` · **P1**

**Beleg:** Schema erlaubt vier Werte (`severity|category|file|status`,
`tool_schemas.json:372ff`). `generate_markdown_report` implementiert drei:
```python
# tracking.py:132
    if group_by == "severity": ...
    elif group_by == "category": ...
    elif group_by == "file": ...
```
Repro mit 3 Findings:
```
-- report group_by=status (markdown)
   => {"format":"markdown","report":"# Bug-Hunt Report: /tmp/probe-project\n\n- **Session:** ...\n## Severity Breakdown\n\n- 🟠 **P1:** 1\n- 🟡 **P2:** 2\n","status":"ok"}
```
Der Report endet nach der Severity-Übersicht — **keine** Finding-Sektion. Kein Fehler, kein
Hinweis. Dasselbe passiert bei jedem unbekannten Wert (`group_by="BOGUS"` → identischer
Rumpf). Ein Agent, der den Report als Abschlussdokument ausgibt, liefert eine leere Liste.

**Fix-Skizze:** vierten Zweig ergänzen (`elif group_by == "status": für FINDING_STATUSES`) und
am Ende `else: return _err(f"group_by muss ... sein")`. Zusätzlich im Handler
(`session.py:186`) gegen `{"severity","category","file","status"}` validieren.

---

## P2 — Attrappen, stille Nullen, Typfehler

### B07. `response_format` ist in 17 von 18 Schemas eine Attrappe
**`analysis/tools/schemas_data.json:29,105,170,293,349,427,495,599`** · `bughunt/data/tool_schemas.json:146,372,445,495,576` · `research/data/tool_schemas.json` · **P2**

**Beleg:** Deklariert in 18 Tools, im Code nur an **einer** Stelle gelesen:
```
$ search_files "response_format" scout/
bughunt/tools/patterns.py:18:  if not (args.get("full") or args.get("response_format") == "detailed"):
```
Alle 17 anderen Treffer liegen in Schema-JSONs. `analysis` (8 Tools: architecture, deadcode,
diff_analysis, inspect, performance, review, security, ui_gap), `bughunt` (list, report, history,
stats) und `research` (compare, export, search, stats, status) ignorieren den Parameter
vollständig. Repro:
```
list response_format=concise  -> identische Ausgabe wie detailed (alle Felder, gleiche Länge)
stats response_format=concise -> identische Ausgabe
```
Die Beschreibung verspricht "concise returns core fields only (~1/3 of the tokens)" — der Agent
glaubt, Token zu sparen, und bekommt die Vollantwort.

**Fix-Skizze:** entweder in `_fmt.fmt_ok` einen zentralen Concise-Filter implementieren
(Whitelist der Kernfelder pro Tool) oder den Parameter aus allen 17 Schemas entfernen.
Der Zustand "deklariert, dokumentiert, ignoriert" ist der schlechteste der drei.

---

### B08. `bug_hunt_history`: `limit` als String crasht, negative Werte liefern `count: -5`
**`bughunt/tools/history.py:24`** · **P2**

**Beleg:**
```python
    limit = min(args.get("limit", 10), 50)      # kein int(), kein max()
```
Repro:
```
history limit='10' -> TypeError: '<' not supported between instances of 'int' and 'str'
history limit=-5   -> {"sessions": [], "count": -5, ...}
history limit=0    -> {"sessions": [], "count": 0, ...}
```
Über den Dispatcher wird der TypeError gefangen, aber als Implementation-Detail ausgeliefert:
`{"error": "bug_hunt_history fehlgeschlagen: TypeError: '<' not supported between instances of 'int' and 'str'"}`.
`count: -5` ist zusätzlich ein falscher Zähler (sollte 0 sein).

**Fix-Skizze:** `limit = max(1, min(int(args.get("limit") or 10), 50))` mit try/except →
`_err("limit muss eine Ganzzahl sein")`. `count` aus `len(sessions[:limit])` ableiten.

---

### B09. `bug_hunt_history` liest `path`, `symbol`, `max_commits` — nichts davon im Schema
**`bughunt/tools/history.py:38-51`** · **P2**

**Beleg:**
```python
    path = args.get("path", "").strip()
    symbol = args.get("symbol", "").strip()
    if path:
        timeline_kwargs = {"path": path}
        if symbol:
            timeline_kwargs["symbol"] = symbol
            timeline_kwargs["max_commits"] = 5
```
`history` ist damit gleichzeitig Session-Suche **und** Timeline/Blame-Einstieg
(`analysis_timeline` + `code_git_blame`, `history.py:46-55`). Das Schema (`required: []`,
props: session_id, project, limit, response_format) erwähnt nichts davon; die Beschreibung
("List past bug-hunt sessions with project, date, status and finding counts") verkauft eine
reine Liste. Repro: `history path=<datei>` liefert zusätzlich `git_blame` im Ergebnis.

**Fix-Skizze:** `path`/`symbol` ins Schema aufnehmen (oder den Block in ein eigenes Op
`history_timeline` ziehen). Versteckte Fähigkeiten sind für den Agenten nicht existent —
hier liegt Feature-Wert brach.

---

### B10. `bug_hunt_scan` liest `preset` und `frameworks`, das Schema kennt beide nicht
**`bughunt/tools/scan.py:139,142`** · **P2**

**Beleg:**
```python
    preset_name = args.get("preset", "")
    fw_list = args.get("frameworks", [])
```
`frameworks` funktioniert nachweislich (Filter greift in `_pattern_matches_frameworks`,
`scan.py:55-63`): `scan frameworks=['Django']` wird akzeptiert. `preset` ist zusätzlich durch
B03 blockiert. Da der Dispatcher bei **kwargs**-Aufrufen gegen die Ziel-Properties filtert
(`namespaces.py:218-224`), fallen beide Parameter dort still weg; nur der Dict-Aufruf kommt durch.

**Fix-Skizze:** beide ins Schema (`preset` mit enum, `frameworks` als `array[string]`) und die
kwargs-Filterung auf das gemergte Dispatcher-Schema umstellen, sonst divergieren Dict- und
kwargs-Pfad weiter.

---

### B11. `bug_hunt_finding` liest `category`, `suggested_fix`, `status` — alle undeklariert, `category` ohne enum
**`bughunt/tools/session.py:62-73`** · **P2**

**Beleg:**
```python
    category = args.get("category", "other")
    if category not in core.FINDING_CATEGORIES:
        return base._err(f"Ungültige category: {category}")
```
Die gültigen Werte (`security, code-quality, typescript, react-next, admin-ui, performance,
testing, dependency, database, other`, `model.py`) stehen nirgends im Schema. Der Agent kann
sie nur durch Fehlversuche entdecken — und ein Tippfehler ist ein harter Fehler, während
`status` daneben stillschweigend Müll speichert (B05). `suggested_fix` wird gespeichert, ist
aber nicht deklariert, obwohl genau dieser Wert später `bug_hunt_fix` in den Prompt zieht.

**Fix-Skizze:** `category` (enum = FINDING_CATEGORIES), `status` (enum = FINDING_STATUSES) und
`suggested_fix` ins Schema; die Enum-Listen aus `core.model` generieren, damit Schema und
Validierung nicht auseinanderlaufen.

---

### B12. `bug_hunt_pattern`: 6 Speicherfelder fehlen im `pattern`-Objekt, 2 Filter sind flach und undokumentiert
**`bughunt/tools/patterns.py:49-63,80,177`** vs. Schema `tool_schemas.json:459ff` · **P2**

**Beleg:** Der Handler liest beim `save` 13 Felder:
```python
# patterns.py:49-63
        pid = core.save_custom_pattern({
            "name": ..., "category": ..., "severity": ..., "description": ...,
            "scan_type": ..., "scan_query": ..., "scan_file_glob": ..., "scan_language": ...,
            "fix_description": ...,
            "false_positive_notes": args.get("false_positive_notes", ""),
            "source_session": args.get("source_session", ""),
            "source_project": args.get("source_project", ""),
            "tags": args.get("tags", []),
        })
```
Das Schema-Objekt `pattern` listet genau 9 (`name, category, severity, description, scan_type,
scan_query, scan_file_glob, scan_language, fix_description`). `false_positive_notes`, `tags`,
`source_session`, `source_project` sind nicht deklariert — obwohl `false_positive_notes` laut
Docstring der Grund für `full=True` ist. Zusätzlich undeklariert: `category` als Filter für
`action=list` (`patterns.py:15`) und `filter_pattern_id` für `import_from_session`
(`patterns.py:177`), `auto_deduce` für `save_from_session` (`patterns.py:80`).
Positiv verifiziert: das verschachtelte `pattern`-Objekt **funktioniert** (Merge in
`patterns.py:215-219`), nested save liefert `CUSTOM_001`.

**Fix-Skizze:** die 4 fehlenden Felder in `pattern.properties` ergänzen und
`category`/`filter_pattern_id`/`auto_deduce` als flache Top-Level-Properties deklarieren.

---

### B13. `bug_hunt_list`: Filterwerte werden unvalidiert durchgereicht → stille Null
**`bughunt/tools/session.py:109-112`** → `bughunt/core/model.py:181-193` · **P2**

**Beleg:**
```python
# session.py:109
    findings = session.get_findings(
        severity=args.get("severity"), status=args.get("status"),
        category=args.get("category"), file=args.get("file"),
    )
```
`get_findings` filtert per Listenkomprehension, ohne je zu prüfen, ob der Wert existiert
(`model.py:185-192`). Repro mit 3 Findings:
```
list severity=BOGUS      -> {"findings": [], "count": 0, "total": 3, "status": "ok"}
list severity=['P1']     -> {"findings": [], "count": 0, "total": 3, "status": "ok"}   # Liste statt String
```
Beides sieht wie "keine Treffer" aus, obwohl `total: 3` daneben steht. Der Triage-Op validiert
dasselbe Feld korrekt (`session.py:152`) — die beiden Ops verhalten sich inkonsistent.

**Fix-Skizze:** in `bug_hunt_list` dieselbe Prüfung wie in `triage`
(`validate_severity`/`validate_status`), `category` gegen `FINDING_CATEGORIES`, und
`isinstance(x, str)` erzwingen; bei Treffer auf unbekanntem Wert `_err` statt leerer Liste.

---

### B14. `bug_hunt_scan`: `patterns` als String wird zeichenweise zerlegt und meldet dann "keine Patterns"
**`bughunt/tools/scan.py:138`** + `:152-153` · **P2**

**Beleg:**
```python
    pattern_ids = args.get("patterns", [])          # kein isinstance-Check
    ...
    if not resolved:
        return base._err(f"Keine Patterns gefunden für: {pattern_ids}")
```
Repro:
```
scan patterns='S001'      -> {"error": "Keine Patterns gefunden für: S001", "status": "error"}
scan patterns=['S001']    -> {"patterns_resolved": ["S001"], ..., "status": "ok"}
scan patterns='security'  -> {"error": "Keine Patterns gefunden für: security"}
```
Der Fehlertext ist irreführend: `S001` **existiert** (Pattern-Liste zeigt es), nur wurde
`"S001"` als Iterable über `'S','0','0','1'` verarbeitet. Ein Agent korrigiert daraufhin die
Pattern-ID statt den Typ — falscher Fix-Pfad.

**Fix-Skizze:** `if isinstance(pattern_ids, str): pattern_ids = [pattern_ids]` (oder harter
`_err("patterns muss eine Liste sein")`) und die Fehlermeldung auf die tatsächlich
unbekannten IDs reduzieren.

---

### B15. `bug_hunt_triage`: `finding_ids` als String → `updated: 0` bei gültiger ID, kein Fehler
**`bughunt/tools/session.py:147,171`** · **P2**

**Beleg:**
```python
    finding_ids = args.get("finding_ids", [])
    if not finding_ids:
        return base._err("finding_ids ist erforderlich")
    ...
    updated = sum(1 for fid in finding_ids if session.update_finding(fid, updates))
```
`"abc"` ist truthy, also keine Pflichtfeld-Meldung; die Schleife iteriert Zeichen. Repro:
```
triage finding_ids='abcdefgh'                -> {"updated": 0, "updates": {"severity": "P3"}, "status": "ok"}
triage finding_ids='3d843735'  (echte ID!)   -> {"updated": 0, "updates": {"status": "triaged"}, "status": "ok"}
```
Der zweite Fall ist der gefährliche: korrekte ID, `status: ok`, **nichts passiert**. Der Agent
schließt die Triage als erledigt ab.

**Fix-Skizze:** `if isinstance(finding_ids, str): finding_ids = [finding_ids]`; wenn
`updated == 0`, `_err("keine der IDs gefunden: ...")` statt `_ok`.

---

### B16. `bug_hunt_export`: unbekanntes `format` wird gespiegelt, der Inhalt bleibt JSON
**`bughunt/tools/session.py:209-215`** · **P2**

**Beleg:**
```python
    export_format = args.get("format", "json")
    ...
    if export_format == "markdown":
        content = core.generate_markdown_report(session, "severity")
    else:
        content = json.dumps(session.to_dict(), ...)
    result = {"session_id": session_id, "format": export_format, "content": content}
```
Repro:
```
export format=xml -> {"format": "xml", "content": "{\n  \"session_id\": ..."}   # JSON-Inhalt, Format "xml"
```
Die Antwort behauptet `xml`, liefert JSON. Beim Aufrufer entsteht eine Datei mit falscher
Endung/Formatangabe. (Positiv: der Pfad-Traversal-Schutz für `output` greift, `session.py:230`.)

**Fix-Skizze:** `format` gegen `{"json","markdown"}` validieren und bei Unbekanntem `_err`;
im Erfolgsfall `result["format"]` aus dem tatsächlich gewählten Zweig setzen.

---

### B17. `bug_hunt_pattern`: unbekannte `action` fällt still auf `list` zurück
**`bughunt/tools/patterns.py:232-235`** · **P2**

**Beleg:**
```python
    handler = action_map.get(action)
    if handler:
        return handler(args, core)
    return _pattern_list(args, core)
```
Repro: `pattern action=bogus` → vollständige Pattern-Liste, `status: ok`. Der Agent erhält eine
plausible, aber falsche Antwort auf seine eigentliche Absicht. Der Schwester-Op
`research_update` macht es richtig (`crud.py:664`: "Unbekannte action 'bogus'. Erlaubt: ...").

**Fix-Skizze:** `if action not in action_map and action != "list": return _err(...)` mit
Aufzählung der 8 erlaubten Aktionen.

---

### B18. `bug_hunt_finding`: `line` als String umgeht die Duplikaterkennung
**`bughunt/tools/session.py:70`** → `bughunt/core/model.py:149-152` · **P2**

**Beleg:**
```python
        file=args.get("file", ""), line=args.get("line", 0),
```
Der Duplikat-Schlüssel vergleicht strikt:
```python
                if (existing.get("file") == finding.file
                        and existing.get("line") == finding.line
```
Repro:
```
finding line='12' -> {"finding_id": "14cecb49", "created": true, "total_findings": 1}
finding line=12   -> {"finding_id": "e79097f4", "created": true, "total_findings": 2}
```
Zwei Einträge für dieselbe Codezeile; `"12" != 12`. Der Report zählt denselben Fund doppelt,
`top_files`/`stats` verzerren.

**Fix-Skizze:** `_coerce_int(args.get("line"))` im Handler (0 bei Unparsbarem) — die
Duplikaterkennung bleibt dann int-zu-int.

---

### B19. `research_status` und `research_export`: Schema sagt "nichts nötig", Handler verlangt `research_id`
**`research/data/tool_schemas.json:466`** (`required: []`) · `research/tools/search.py:303-310` · `research/tools/export.py:27-40` · **P2**

**Beleg:** Beide Schemas haben `required: []`. Repro über den Dispatcher:
```
research {"op":"status"}  -> {"status":"error","message":"research_id ist erforderlich (oder show_orphans=true)"}
research {"op":"export"}  -> {"status":"error","message":"research_id ist erforderlich"}
```
Der Dispatcher meldet keinen fehlenden Pflichtparameter (er kennt keinen), der Handler schon.
Unterschiedliche Fehlerform (`namespace`-Fehler vs. `message`) je nach Pfad — der Agent kann
nicht unterscheiden, ob er das Tool falsch aufruft oder ob das Tool kaputt ist.

**Fix-Skizze:** `required: ["research_id"]` für `research_export`; für `research_status`
`anyOf: [research_id, show_orphans]` dokumentieren (oder `required` leer lassen und im
Schema-Text "research_id oder show_orphans" schreiben).

---

### B20. `research_schedule`: Schema-Default `24h` ist ein Wert, den der Handler ablehnt
**`research/tools/schedule.py:20-23`** vs. `research/data/tool_schemas.json:314-317` · **P2**

**Beleg:** Schema:
```
"interval": {"type": "string", "default": "24h"}     # kein enum
```
Handler:
```python
    interval = args.get("interval", "daily")
    if interval not in ("daily", "weekly", "monthly"):
        return _err("interval muss 'daily', 'weekly' oder 'monthly' sein")
```
Der dokumentierte Default `24h` läuft in einen harten Fehler; der echte Default ist `daily`.
Repro: `research_schedule(query="valide frage hier")` → `interval: "daily"`.

**Fix-Skizze:** Schema auf `enum: [daily, weekly, monthly]`, `default: "daily"`. Wenn `24h`-Stil
gewünscht ist, im Handler parsen (`24h → daily`, `7d → weekly`).

---

### B21. `analysis_report`: Pflichtfelder werden nur auf *Vorhandensein* geprüft — `scope=""` liefert einen "gültigen" Report
**`namespaces.py:226`** + `analysis/tools/report.py:21-22` · **P2**

**Beleg:**
```python
# namespaces.py:226
        missing = [p for p in required if p not in args]
```
Presence, nicht Inhalt. Repro:
```
analysis report scope="" findings={"a":1}  -> {"status":"ok","scope":"","recommendations":[],...}
analysis report scope="x" findings=[]      -> {"status":"ok",...}
```
Ein leerer Report gilt als Erfolg; `findings` darf sogar eine Liste statt eines Objekts sein.
Im Legacy-Modus (1:1-Registrierung, `SCOUT_NAMESPACES=0`) gibt es gar keine Prüfung — dort
ist der Handler allein zuständig und prüft nichts.

**Fix-Skizze:** im Handler `if not str(args.get("scope") or "").strip(): return _err(...)` und
`if not isinstance(findings, dict) or not findings: return _err(...)`. Optional im Dispatcher
leere Strings als "fehlend" werten.

---

### B22. `analysis_inspect`/`analysis_trend`: numerische Parameter als String → TypeError; negative Werte erlaubt
**`analysis/tools/inspect.py:37`**, **`analysis/tools/diff_trend_watch.py:153`** · **P2**

**Beleg:**
```python
# inspect.py:37
    depth = min(args.get("depth", 2), 5)
# diff_trend_watch.py:153
    days = min(args.get("days", 30), 365)
```
Repro:
```
analysis inspect depth='2' -> TypeError: '<' not supported between instances of 'int' and 'str'
analysis trend   days='x'  -> TypeError: ...
analysis trend   days=-7   -> {"days": -7, "trends": {}, ..., "status": "ok"}
```
`depth=99` wird korrekt auf 5 geklemmt (positiv), aber es gibt kein `max(1, ...)`: `depth=0`
und `depth=-3` gehen ungeprüft in die Layer-Schleife. Über den Dispatcher erscheint der
TypeError als `"analysis_inspect fehlgeschlagen: TypeError: ..."`.

**Fix-Skizze:** zentraler Helper `_int_arg(args, key, default, lo, hi)` in `analysis/tools/base.py`,
der `int()` mit try/except und Clamping macht; in allen numerischen Ops verwenden
(`depth`, `days`, `limit`, `max_files`, `max_sources`, `older_than_days`).

---

### B23. `analysis_graph`: unbekanntes `type` liefert ein leeres Diagramm statt eines Fehlers
**`analysis/tools/graph_patterns.py:79-95`** · **P2**

**Beleg:**
```python
        "report_tool": report.get("tool", "unknown"),
        "graph": "",
```
Repro (über Dispatcher):
```
analysis {"op":"graph","report":{"nodes":[]},"type":"bogus"}
  -> {"status":"ok","tool":"analysis_graph","type":"bogus","report_tool":"unknown","graph":""}
```
`type` ist im Schema auf `dependency|cycles|summary` begrenzt, der Handler verzweigt aber über
den Report-Inhalt und gibt bei Unbekanntem `ok` mit leerem String zurück.

**Fix-Skizze:** `if typ not in ("dependency","cycles","summary"): return _err(...)` und im
`else`-Zweig der Verzweigung `_err("Report enthält kein bekanntes Format")` statt `graph: ""`.

---

### B24. `analysis_deadcode`: unbekannter `kinds`-Wert ergibt eine leere Trefferliste
**`analysis/tools/arch_deadcode.py:116`** · **P2**

**Beleg:**
```python
    kinds = args.get("kinds", ["all"])
```
Repro:
```
analysis deadcode kinds=['bogus'] -> {"kinds":["bogus"],"findings":{},"summary":{"total_unused":0,...},"status":"ok"}
```
`kinds` ist im Schema ein `array` ohne `items.enum` (`all|imports|functions|errors` nur im
Text). Ein Tippfehler sieht wie "sauberer Code" aus — genau die Sorte False Negative, die einen
Deadcode-Audit wertlos macht.

**Fix-Skizze:** `enum` je Item ins Schema und im Handler unbekannte Werte ablehnen; besser noch:
unbekannte Werte auf `all` mappen **und** das im Ergebnis vermerken (`"unknown_kinds": [...]`).

---

### B25. `research_search`/`research_start`/`research_cleanup`: Typfehler leaken als rohe Python-Exceptions
**`research/tools/search.py:143`**, `research/tools/crud.py:467`, `research/tools/crud.py` (start, depth) · **P2**

**Beleg:**
```python
# search.py:143
    limit = max(1, min(50, int(args.get("limit", 5))))
# crud.py:467
    older_than_days = max(1, int(args.get("older_than_days", 30)))
```
Repro:
```
research search limit='abc'          -> ValueError: invalid literal for int() with base 10: 'abc'
research search query=123            -> AttributeError: 'int' object has no attribute 'strip'
research start  depth='x'            -> ValueError: invalid literal ...
research cleanup older_than_days='x' -> ValueError: invalid literal ...
```
Über den Dispatcher: `{"error": "research_search fehlgeschlagen: ValueError: ..."}`. Der Agent
bekommt einen Stacktrace-Text statt einer Korrekturhinweise; `query=123` ist besonders
irreführend, weil die Zahl plausibel als Treffer-Limit gemeint sein könnte.

**Fix-Skizze:** dieselbe `_int_arg`/`_str_arg`-Normalisierung wie B22, plus `str(x)` für
Text-Parameter. Fehlertexte ohne Exception-Namen.

---

### B26. `analysis_pattern_discover` liest `frameworks` — im Schema nicht vorhanden
**`analysis/tools/graph_patterns.py:142`** vs. `ANALYSIS_PATTERN_DISCOVER_SCHEMA` (props: path, scan_language, min_frequency) · **P2**

**Beleg:**
```python
    frameworks_opt = args.get("frameworks", [])
    ...
    else:
        fw_names = list(frameworks_opt)
        report["frameworks"] = {"specified": fw_names}
```
Die manuelle Framework-Vorgabe (statt Auto-Detection) ist eine echte Fähigkeit, die nur der
Code kennt. Über den kwargs-Pfad wird sie zusätzlich vom Dispatcher weggefiltert
(`namespaces.py:218-224`), weil sie in keiner Property-Liste des `analysis`-Schemas steht.

**Fix-Skizze:** `frameworks: {type: array, items: {type: string}}` in
`ANALYSIS_PATTERN_DISCOVER_SCHEMA` ergänzen.

---

### B27. `schemas.py` deklariert 6 Schema-Konstanten, die in `schemas_data.json` fehlen → stilles `{}`
**`analysis/tools/schemas.py:41-51`** · **P2**

**Beleg:**
```python
ANALYSIS_CODE_QUERY_SCHEMA: dict = _SCHEMAS.get("ANALYSIS_CODE_QUERY_SCHEMA", {})
ANALYSIS_CODE_MOVE_SCHEMA: dict = _SCHEMAS.get("ANALYSIS_CODE_MOVE_SCHEMA", {})
ANALYSIS_TIMELINE_SCHEMA: dict = _SCHEMAS.get("ANALYSIS_TIMELINE_SCHEMA", {})
ANALYSIS_DUPLICATES_SCHEMA: dict = _SCHEMAS.get("ANALYSIS_DUPLICATES_SCHEMA", {})
ANALYSIS_GRAPH_QUERY_SCHEMA: dict = _SCHEMAS.get("ANALYSIS_GRAPH_QUERY_SCHEMA", {})
ANALYSIS_MIGRATION_SCHEMA: dict = _SCHEMAS.get("ANALYSIS_MIGRATION_SCHEMA", {})
```
`schemas_data.json` enthält 20 Keys; diese 6 sind nicht darunter (Referenz-Zählung: nur
`schemas.py` selbst enthält die Namen). `.get(..., {})` verschluckt das: ein Tool, das eines
dieser Schemas registriert, bekommt ein leeres Schema und damit **keinerlei** Parameter-Doku.
Betroffen ist u. a. `analysis_timeline`, das `bughunt/tools/history.py:47` per Registry auflöst.

**Fix-Skizze:** fehlende Schemas nachziehen oder die 6 Konstanten löschen; beim Laden
`logger.warning` für jeden erwarteten Key, der fehlt (fail loud statt `{}`).

---

### B28. `analysis_watch`: `path` ist Pflicht, auch für `action=list` und `action=remove`
**`analysis/tools/schemas_data.json` (ANALYSIS_WATCH_SCHEMA, `required: ["path"]`)** + `namespaces.py:226` · **P2**

**Beleg:** `remove` braucht nur `name`, `list` braucht gar nichts — beide scheitern an der
Pflichtliste. Repro über den Dispatcher:
```
analysis {"op":"watch","action":"remove","name":"x"} -> {"error":"watch: Pflichtparameter fehlt: path"}
analysis {"op":"watch","action":"list"}              -> {"error":"watch: Pflichtparameter fehlt: path"}
```
Der Handler selbst prüft korrekt (`"name is required for remove action"`, gesehen in
`analysis/tools/diff_trend_watch.py`), kommt aber nie zum Zug. Watch-Einträge lassen sich
über den Dispatcher damit weder auflisten noch entfernen.

**Fix-Skizze:** `required: []` und die Pflicht je Aktion im Handler
(`create` → path, `remove` → name, `list` → nichts). Alternativ `anyOf` im Schema.

---

## P3 — Dokumentation, Defaults, Kleinigkeiten

### B29. `plugin.yaml` verspricht "42 ops", real sind es 50
**`plugin.yaml:3`** · **P3**

**Beleg:** `description: "Unified analysis, bug-hunt, and web-research plugin. 71 bug patterns, 42 ops in 3 namespace dispatchers"`.
Zählung aus `collect()`: analysis 20 + bughunt 13 + research 17 = **50**. Auch `README.md`
wiederholt die Zahl. Ein Agent, der die Dispatcher-Beschreibung als Katalog liest, unterschätzt
das Angebot um 8 Ops.

**Fix-Skizze:** Zahl aus `collect()` generieren (`scripts/gen_tool_registry.py` erweitern) statt
handpflegen; idealerweise im CI gegen die Live-Zählung prüfen.

---

### B30. `bug_hunt_stats` verspricht "highest-risk files", liefert die häufigsten
**`bughunt/tools/session.py:256-268`** · Schema-Beschreibung `tool_schemas.json:567ff` · **P3**

**Beleg:**
```python
        fp = f.get("file", "unknown")
        file_counts[fp] = file_counts.get(fp, 0) + 1
    top_files = sorted(file_counts.items(), key=lambda x: -x[1])[:10]
```
Sortiert nach **Anzahl**, nicht nach Severity-Gewicht. Zehn P3-Findings in einer Datei schlagen
zwei P0-Findings. `risk_score` kommt separat aus `analysis_risk` (`session.py:276`), bezieht
sich aber auf das ganze Projekt, nicht auf die Dateiliste.

**Fix-Skizze:** Gewichtung `sum(SEVERITY_WEIGHT[f["severity"]])` pro Datei und Feld
`top_files_by_risk` nennen; oder die Beschreibung auf "most affected files" ändern.

---

### B31. `bug_hunt_pattern`-Beschreibung verspricht `scan_type` in der Listenantwort — die Kompaktform liefert es nicht
**`bughunt/tools/patterns.py:19-28`** · Schema `tool_schemas.json:463` · **P3**

**Beleg:**
```python
        patterns = [
            {"pattern_id": ..., "name": ..., "category": ..., "severity": ...,
             "description": (p.get("description") or "")[:120]}
            for p in patterns
        ]
```
Fünf Felder, kein `scan_type` — die Beschreibung nennt aber genau
"(id, name, category, severity, scan_type)". Ein Agent, der nach `scan_type` filtern will,
findet das Feld nicht und schließt auf ein defektes Pattern statt auf die Kompaktform.

**Fix-Skizze:** `scan_type` in die Kompaktform aufnehmen (ein kurzer String) oder die
Beschreibung korrigieren.

---

### B32. `bug_hunt_scan`: `auto_add_findings="false"` (String) ist truthy
**`bughunt/tools/scan.py:141,166`** · **P3**

**Beleg:**
```python
    auto_add = args.get("auto_add_findings", True)
    ...
    if auto_add:
```
Repro: `scan auto_add_findings='false'` → `auto_findings_count: 0` (Scan fand nichts), aber der
Zweig wurde betreten — der String ist truthy. Bei einem Treffer würde also trotz `"false"`
geschrieben.

**Fix-Skizze:** `auto_add = _bool_arg(args.get("auto_add_findings"), True)` mit
`{"false","0","no","off"} → False`.

---

### B33. `analysis_architecture`: `format` ist nur ein Pass-Through an `code_dependency_graph`
**`analysis/tools/arch_deadcode.py:42,66`** · **P3**

**Beleg:**
```python
    fmt = args.get("format", "text")
    ...
        {"key": "dependency_graph", "name": "code_dependency_graph",
         "kwargs": {"path": path, "format": fmt}},
```
Ohne geladenes code-intel-Plugin ist der Parameter wirkungslos. Repro: die Nutzlast ist für
`text`, `json`, `mermaid` und `bogus` **identisch** (nur das Echo-Feld `format` unterscheidet
sich); `bogus` wird nicht abgewiesen.

**Fix-Skizze:** Format gegen `{"text","json","mermaid"}` validieren und, falls
`code_dependency_graph` nicht verfügbar ist, im Ergebnis vermerken
(`"format_effective": false`), damit der Agent nicht auf eine Formatierung wartet, die nie kommt.

---

## Nicht bestätigt (geprüft, kein Befund)

1. **Registry-Drift:** `scout_tool_registry.json` ist byte-identisch mit `collect()` —
   50/50 Tools, 0 Schema-Diffs (`json.dumps(..., sort_keys=True)`-Vergleich). Die Altnamen
   `bug_hunt_*` und die Dispatcher-Ops driften **nicht** auseinander.
2. **Unbekannter `op`:** wird korrekt abgewiesen (`namespaces.py:196-201`):
   `{"error":"Unbekannter op 'bogus' fuer bughunt. Verfuegbar: close, export, ..."}`. Auch der
   volle Altname funktioniert (`op="bug_hunt_list"` → dispatcht korrekt).
3. **"list und stats haben keine Pflichtprüfung":** trifft für 0.6.13 **nicht** zu.
   `session.py:104` und `session.py:247` prüfen `session_id`; zusätzlich erzwingt der
   Dispatcher `required` (`namespaces.py:226`). Die Behauptung stammt aus einer älteren Runde.
4. **`bug_hunt_pattern` mit `pattern`-Objekt:** funktioniert. Der Merge in
   `patterns.py:215-219` hebt verschachtelte Felder auf die flache Ebene; nested save liefert
   `CUSTOM_001`. Nur die *Vollständigkeit* des Objekts ist mangelhaft (B12).
5. **`research_update` mit `append`-Objekt:** funktioniert (`crud.py:676-682`), flache
   `append_findings`/`append_sources` ebenfalls — beide Formen sind als undokumentierte
   Zweitform toleriert, kein Bruch.
6. **`bug_hunt_triage` severity/status:** beide werden korrekt validiert
   (`session.py:152-161`) und liefern klare Fehler — im Gegensatz zu `list` (B13).
7. **Pfad-Traversal beim Export:** blockiert (`session.py:230`, Repro: `output=../../x` →
   `"output muss unter .../bughunt/exports liegen"`).
8. **`bug_hunt_scan`-Preset-Auflösung selbst:** korrekt — `preset="zzz"` liefert
   `"Unbekanntes Preset: zzz. Verfügbar: all, go-backend, medusa-admin, medusa-backend,
   medusa-full, nextjs-storefront, python-backend, typescript-generic"`. Nur der Weg dorthin
   ist blockiert (B03).
9. **`depth`-Clamping nach oben:** `analysis_inspect depth=99` → `depth: 5`, kein Fehler. Nur
   die untere Grenze und der String-Fall fehlen (B22).

---

## Anhang — Vollständige Parameter-Matrix (deklariert / gelesen)

| Tool | tote Parameter | undeklariert gelesen |
|---|---|---|
| `analysis_architecture` | `response_format` | — |
| `analysis_deadcode` | `response_format` | — |
| `analysis_diff_analysis` | `response_format` | — |
| `analysis_inspect` | `response_format` | — |
| `analysis_performance` | `response_format` | — |
| `analysis_review` | `response_format` | — |
| `analysis_security` | `response_format` | — |
| `analysis_ui_gap` | `response_format` | — |
| `analysis_pattern_discover` | — | `frameworks` |
| `bug_hunt_list` | `response_format` | — |
| `bug_hunt_report` | `response_format` | — |
| `bug_hunt_stats` | `response_format` | — |
| `bug_hunt_history` | `response_format` | `path`, `symbol`, `max_commits` |
| `bug_hunt_scan` | — | `preset`, `frameworks` |
| `bug_hunt_finding` | — | `category`, `status`, `suggested_fix` |
| `bug_hunt_pattern` | — | `category`, `name`…`tags` (flach), `auto_deduce`, `filter_pattern_id` |
| `research_compare` | `response_format` | — |
| `research_export` | `response_format` | — |
| `research_search` | `response_format` | — |
| `research_stats` | `response_format` | — |
| `research_status` | `response_format` | — |
| `research_update` | — | `append_findings`, `append_sources` (flach) |

*Erhoben mit `inspect.getsource` + `args.get("…")`-Extraktion über den aufgelösten Handler,
gegengeprüft an den Action-Sub-Handlern (`bug_hunt_pattern`) — dort sind `pattern_id`,
`finding_id`, `session_id`, `full` tatsächlich gelesen und daher **nicht** tot.*
