# Runde 2-B — Dispatcher und Tool-Vertrag (scout 0.6.16)

**Stand:** 2026-12-02 · Plugin `/home/jo/.hermes/plugins/scout` · Version `0.6.16` (Commit `e57021c`)
**Gegenstand:** die vier Vertrags-Fixes dieser Runde im **echten** Namespace-Dispatcher —
`build_dispatcher(domain, tools, resolve)` mit `collect()`-Tools, aufgelöst über
`from scout import _resolve_handler`, plus `_wrap_response_format` aus `__init__.py`.

**Methode:** Frischprozess je Probe
(`env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python`, `SCOUT_DATA_DIR` auf ein
temporäres Verzeichnis), Dispatcher exakt wie in `__init__._register_tools` gebaut
(`namespaces.build_catalog` → `build_dispatcher` → `resolve` liefert den gewrappten Handler).
Zusätzlich der Hermes-Aufrufpfad geprüft: `model_tools._execute_tool` reicht **immer**
`session_id`, `task_id`, `conversation_id`, `user_task` als kwargs
(`model_tools.py:850-863`), `registry.dispatch` filtert sie über
`_kwargs_accepted_by` — bei `**kwargs`-Signatur bleibt alles erhalten
(`tools/registry.py`, `_kwargs_accepted_by`). Das ist die Grundlage von **B6**.
**Keine Datei im Plugin geändert**; alle Artefakte liegen unter
`~/.hermes/cache/scratch/probe_b/`.

## Kurzurteil zu den vier Fixes

| Fix | Behauptung | Befund |
|---|---|---|
| (a) `bug_hunt_verify` setzt `verified` + Zählwerte | wirkt | **wirkt**, aber überschreibt Triage-Zustände (**B1**) und die Zählwerte gehen nicht auf (**B2**) |
| (b) `bug_hunt_scan` `required=[session_id]`, Preset-Enum, `frameworks` | wirkt | **wirkt**; Randfälle: Preset verdrängt `patterns` still (bekannt), Framework-Filter meldet „keine Patterns" für existierende (**B10**) |
| (c) `bug_hunt_report` `group_by=status` + Fallback-Bucket | wirkt | **wirkt**, aber nur im Markdown-Zweig; im Default `format=json` ist `group_by` wirkungslos (**B3**) |
| (d) `response_format` zentral über `_wrap_response_format` | wirkt | **wirkt für alle 18** (Guard `__init__.py:126`), zerstört aber die Hauptnutzlast (**B4**, **B5**) |

Zählprobe aus dem echten Dispatcher (13 bughunt-Ops, Session mit 4 Findings in den Zuständen
`open`, `fixed`, `false_positive`, `kaputt`):

```
verify(open-1) -> verified_findings=1 remaining_open=0 total_findings=4
                  (tatsächlich ungeprüft: fixed-1, fp-1, bogus-1)
```

---

## P1

### B1 — `verify` überschreibt `fixed`/`false_positive` und arbeitet auf geschlossenen Sessions

**Schwere:** P1 · **`bughunt/tools/scan.py:217-221`**

**Root Cause.** Der Fix setzt den Status bedingungslos:

```python
# scan.py:219-221
if session.update_finding(finding_id, {"status": "verified"}):
    core.save_session(session)
```

Es gibt keine Vorzustandsprüfung. `update_finding` kennt keine Übergangsregeln, also wird jede
Triage-Entscheidung überschrieben: `fixed` (bereits behoben), `false_positive` (bewusst verworfen),
`wont_fix`. Der Status ist der einzige Träger dieser Entscheidung — nach dem Aufruf ist sie weg,
und der Report weist den Befund als „bestätigter Defekt" aus. Verstärkend: derselbe Aufruf
funktioniert auf einer **geschlossenen** Session (`session.close()` prüft nichts, und
`load_session` liefert die Session unverändert), d. h. ein abgeschlossener Hunt lässt sich
nachträglich umschreiben.

**Repro** (`probe2.py`, frisches `SCOUT_DATA_DIR`):

```
finding(... status="fixed")            -> Store: fixed
finding(... status="false_positive")   -> Store: false_positive
verify(finding_ids der beiden)         -> Store: verified, verified
list                                   -> [('fixed-1','verified'), ('fp-1','verified')]
close(...)  ;  verify(...)             -> status ok, Finding weiterhin mutierbar
```

**Fix-Vorschlag.** In `bug_hunt_verify` vor dem Schreiben filtern:

```python
BLOCKED = {"fixed", "verified", "false_positive", "wont_fix"}
if finding.get("status") in BLOCKED:
    return base._err(
        f"Finding {finding_id} ist bereits '{finding['status']}' — verify ueberschreibt "
        "keine Triage-Entscheidung. Fuer eine Neubewertung: bug_hunt_triage(status='open')."
    )
if session.status == "closed":
    return base._err("Session ist geschlossen (bug_hunt_close) — verify nicht moeglich.")
```
Zusätzlich `BugHuntSession.close()` idempotent machen und `add_finding_unique`/`update_finding`
auf geschlossenen Sessions sperren (siehe **B7**).

---

## P2

### B2 — `verified + remaining_open + total_findings` gehen nicht auf; `remaining_open` zählt nur `open`

**Schwere:** P2 · **`bughunt/tools/scan.py:223-232`**

**Root Cause.** `remaining_open` ist als `status == "open"` implementiert — nicht als
„noch nicht verifiziert/erledigt":

```python
# scan.py:223-224
verified_count = sum(1 for f in session.findings if f.get("status") == "verified")
remaining_open = sum(1 for f in session.findings if f.get("status") == "open")
```

`FINDING_STATUSES` (`bughunt/core/model.py:44-47`) enthält sieben Werte; `triaged`, `in_progress`,
`fixed`, `false_positive`, `wont_fix` fallen aus beiden Zählern heraus. Ergebnis: die drei Zahlen
sind weder untereinander konsistent (`1+0 ≠ 4`) noch semantisch richtig (3 Befunde sind offen,
gemeldet wird 0).

**Repro** (siehe Kurzurteil): nach `verify` auf genau einem der vier Findings meldet die Antwort
`verified_findings=1, remaining_open=0, total_findings=4`. Ein Agent, der `verify` als
„Aufräumschritt vor `close`" benutzt (so steht es in der Schema-Beschreibung), liest „0 offen" und
schließt — der Report enthält dann ungeprüfte Befunde ohne Kennzeichnung.

**Fix-Vorschlag.** Zähler aus den Zuständen ableiten und die Restmenge benennen:

```python
verified   = sum(1 for f in session.findings if f.get("status") == "verified")
settled    = {"verified", "fixed", "false_positive", "wont_fix"}
remaining  = [f["id"] for f in session.findings if f.get("status") not in settled]
payload = dict(base_payload)                      # bestehende Felder
payload.update(verified_findings=verified, remaining_findings=len(remaining),
               remaining_ids=remaining[:10])
```
Dann ist `verified + len(remaining) == total_findings` per Konstruktion wahr. `remaining_ids`
macht die Zahl überprüfbar statt glaubbar.

### B3 — `group_by` wirkt nur bei `format=markdown`; im Default-`json` wird es still ignoriert

**Schwere:** P2 · **`bughunt/tools/session.py:185-202`** · Schema `bughunt/data/tool_schemas.json` (`bug_hunt_report.group_by`, Beschreibung „Group the report table by this key.")

**Root Cause.** Der Fix lebt ausschließlich im Markdown-Zweig:

```python
# session.py:192-202
if report_format == "markdown":
    return base._ok({..., "report": core.generate_markdown_report(session, group_by)})
return base._ok({..., "findings": session.findings, "format": "json"})   # group_by: nicht verwendet
```

`group_by` wird davor validiert (`:187-191`, gut) und dann im häufigsten Fall weggeworfen.
Repro: `report(group_by="status")` liefert dieselben Schlüssel wie ohne (`session_id, project,
scope, status, started_at, closed_at, summary, total_findings, counts_by_severity, findings,
format`) — keine Gruppierung, kein Hinweis. Der Validierungsfehler für `BOGUS` ist dagegen
handlungsfähig („group_by='BOGUS' ungueltig — erlaubt: category, file, severity, status").

**Zweiter Fehler im selben Zweig:** die Gruppierung nach `file` benutzt
`f.get("file", "unknown")` (`bughunt/core/tracking.py:171`). Ein Finding ohne Datei hat aber
`file == ""` (Default in `Finding.__init__`), nicht „fehlend" — der Fallback greift nie, und der
Report enthält eine Überschrift ohne Namen:

```
##  (1)
```
(gemessen mit zwei Findings ohne `file`; `bug_hunt_stats` zeigt dieselbe Lücke als
`{"file": "", "count": 2}` in `top_files`.)

**Fix-Vorschlag.** `group_by` auch für JSON anwenden (`{"groups": {key: [findings]}}`) oder im
JSON-Zweig explizit `"group_by_applies_to": "markdown"` zurückgeben — Hauptsache, der Parameter
ist nicht stumm. Und `f.get("file") or "unknown"` in `tracking.py:171` (analog `:265` in
`session.py`, `by_file`).

### B4 — `concise` schneidet die Hauptnutzlast ab (`report`, `content`, `diagram`)

**Schwere:** P2 · **`_fmt.py:88-123`** (`CONCISE_STRING_LIMIT = 240`, `condense`)

**Root Cause.** `condense` behandelt alle Strings gleich: alles über 240 Zeichen wird auf
`value[:239] + "…"` gekürzt. Es gibt keine Liste von Feldern, die die Antwort *sind*. Damit
zerstört `response_format="concise"` genau die Werkzeuge, deren Nutzlast ein langer String in
einem JSON-Feld ist:

```
report(format=markdown)  detailed: 309 Zeichen (1 Finding) · concise: 240 Zeichen
   -> "... - 🔵 **P3:** 1\n…"   (Report endet nach der Severity-Übersicht)
report(format=markdown)  mit 4 Findings: ebenso, endet bei "- 🟡 **P2:** …"
```
Dasselbe Muster: `analysis_ui_gap` (`format=text` → Feld `report`, `analysis/tools/ui_gap.py`,
`fmt_ok({... "report": report + "\n" + summary})`), `analysis_ui_gap` `format=mermaid` (Feld
`diagram`) und `research_export` (Feld `content`, `research/tools/export.py:144`, deklariert
`response_format`). Bei `research_export` ist die Folge nicht nur Kosmetik: der Vertrag lädt den
Agenten ein, `content` per `write_file` zu speichern — mit `concise` schreibt er 240 Zeichen
eines vorher vollständigen Artefakts.

Der tote Constant daneben zeigt die Absicht: `_KEEP_ALWAYS` (`_fmt.py:92-95`) wird nirgends
referenziert (toter Code; `condense` behält Skalare ohnehin komplett).

**Repro.**
```python
json.loads(D({"op":"report","session_id":sid,"format":"markdown"}))["report"]        # 309
json.loads(D({"op":"report","session_id":sid,"format":"markdown",
              "response_format":"concise"}))["report"]                               # 240, endet "…"
```

**Fix-Vorschlag.** Nutzlast-Felder von der Kürzung ausnehmen, statt sie zu kürzen:

```python
_PAYLOAD_KEYS = frozenset({"report", "content", "diagram", "markdown", "fix_prompt", "prompt"})
def condense(value, *, list_limit=5, string_limit=240, _key=None):
    if isinstance(value, str):
        if _key in _PAYLOAD_KEYS or len(value) <= string_limit:
            return value
        return value[: string_limit - 1] + "\u2026"
    if isinstance(value, dict):
        return {k: condense(v, list_limit=list_limit, string_limit=string_limit, _key=k)
                for k, v in value.items()}
    # Listen: _key muss an die Elemente weitergereicht werden
```
Alternativ in `_fmt.condense_json(payload, keep=...)` eine Keep-Liste durchreichen und
`bug_hunt_report`/`analysis_ui_gap`/`research_export` dort eintragen. `_KEEP_ALWAYS` dabei
entweder benutzen oder löschen.

### B5 — `required` ist durch die Hermes-`session_id`-Injektion ausgehebelt

**Schwere:** P2 · **`namespaces.py:218-231`**

**Root Cause.** Die Injektion läuft **vor** der Pflichtprüfung, und `setdefault` füllt
`session_id` mit der Hermes-Session (`local-<sha256>`), sobald das Ziel-Tool den Parameter kennt:

```python
# namespaces.py:218-223
if kwargs:
    allowed = ((tool.schema or {}).get("parameters") or {}).get("properties") or {}
    for key, value in kwargs.items():
        if key in allowed:
            args.setdefault(key, value)          # <- session_id = "local-…"
# :225-231
required = ...["required"] or []
missing = [p for p in required if p not in args]  # <- nie erfüllt für session_id
```

Damit greift die required-Prüfung für `session_id` nie, und der Handler landet in
`load_session("local-…")`. Ergebnis ist die irreführende Meldung aus Runde 1 (R1-D1) — jetzt
allerdings hinter einer Prüfung versteckt, die den Fall abdecken sollte. Nur `bug_hunt_history`
maskiert `local-` (`bughunt/tools/history.py:16-17`); das ist die einzige Stelle im Plugin
(`startswith("local-")` kommt genau einmal vor).

**Repro** (Hermes-Pfad nachgestellt, `session_id` als kwarg wie in `model_tools.py:851`):
```
{"op":"list"}   + kwarg session_id="local-57b5ba85deadbeef"
  -> {"error": "Session local-57b5ba85deadbeef nicht gefunden", "status": "error"}
{"op":"stats"}  -> dito   {"op":"report"} -> dito   {"op":"verify", finding_id:"abc"} -> dito
{"op":"list"}   ohne kwarg
  -> {"error": "list: Pflichtparameter fehlt: session_id", ...}   # korrekt, aber im Betrieb nie erreicht
```
Fachlich schlimmer als ein fehlender Parameter: „Session … nicht gefunden" liest sich wie
Datenverlust.

**Fix-Vorschlag.** Zentral vor `load_session` normalisieren, statt in jedem Handler:

```python
# bughunt/tools/base.py
def resolve_session_id(args: dict) -> str:
    sid = str(args.get("session_id") or "").strip()
    return "" if sid.startswith("local-") else sid
```
und in allen Session-Handlern `session_id = base.resolve_session_id(args)` verwenden (dann greift
auch die required-Prüfung wieder, weil der Handler den leeren Wert als „fehlt" meldet). Alternativ
die Injektion in `namespaces.py:218-223` auf Keys beschränken, die nicht `session_id` heißen —
die Hermes-Session ist kein Bug-Hunt-Handle.

### B6 — Gemergtes `action`/`status`-Enum verdrängt die op-spezifischen Werte

**Schwere:** P2 · **`namespaces.py:120-159`** (`_merged_parameters`: `enum` der **ersten**
Fundstelle gewinnt) · Beleg `research/data/tool_schemas.json`

**Root Cause.** Der Dispatcher vereinigt alle Properties zu einem Schema, behält aber pro
Parametername nur `type`, `items`, `enum`, `description` der ersten Deklaration. Bei Parametern,
die in mehreren Ops unterschiedliche Bedeutungen haben, bewirbt der Dispatcher damit genau eine
Wahrheit — und liegt für die anderen Ops falsch:

| Dispatcher zeigt | Tatsächlich deklariert |
|---|---|
| `research.action: ["plans","all"]` | `cleanup` so, `tag: [add, remove, set, clear]`, `update: [patch, delete, tag, verify, merge, compare]` |
| `research.status: [completed, partial, failed]` | so bei `save`/`update`, `search` erlaubt zusätzlich `planned` |
| `analysis.format: [text, mermaid, json]` | so bei `architecture`/`ui_gap`, `diff` nur `[json, text]` |

**Repro** — der einzige für `update` beworbene Wert endet im Fehler:
```
{"op":"update","action":"plans","research_id":"x"}
  -> {"status":"error","message":"Unbekannte action 'plans'. Erlaubt: patch, delete, tag, verify, merge, compare"}
```
Ebenso `{"op":"search","status":"planned"}` — läuft (der Handler prüft nicht), widerspricht aber
dem beworbenen Enum; `{"op":"diff","format":"mermaid"}` wird vom Schema angeboten und von `diff`
nicht verstanden.

**Fix-Vorschlag.** Entweder op-spezifisch dokumentieren (`description` mit „je nach op: …", kein
`enum` im gemergten Schema, wenn die Varianten auseinandergehen) oder — besser — den Parameter
umbenennen, wo er kollidiert (`cleanup.mode`, `tag.operation`, `update.action`). Ein
Sammel-`enum` über unterschiedliche Semantiken ist per Definition falsch.

### B7 — `bug_hunt_close` „friert" nichts ein; Close mit offenen Findings ist still

**Schwere:** P2 · **`bughunt/tools/session.py:118-135`** · Schema `bug_hunt_close.description`

**Root Cause.** Die Schema-Beschreibung verspricht: *„Close a bug-hunt session and freeze it with a
summary … so the session stops accepting findings"*. Der Handler setzt `status="closed"` und
speichert; danach prüft **kein** Tool den Session-Zustand. Gemessen nach `close`:

```
finding(...)  -> {"created": true, "total_findings": 2}      # akzeptiert weiter
scan(...)     -> läuft durch (status ok, patterns_resolved gefüllt)
verify(...)   -> setzt weiter Status
triage(...)   -> setzt weiter Status
```
Zusätzlich warnt `close` nicht über offene Findings: die Antwort nennt nur `total_findings` und
`counts_by_severity`, obwohl im Repro 3 von 4 Findings ungeprüft waren.

**Repro** (`probe5.py`; `close` dann `finding` auf derselben Session, s. o.).

**Fix-Vorschlag.** Entweder Beschreibung ehrlich machen („markiert als abgeschlossen, blockiert
nichts") oder die Schreibpfade prüfen:
```python
if session.status == "closed":
    return base._err("Session ist geschlossen — neue Findings erst nach bug_hunt_start.")
```
und in `bug_hunt_close` die offenen Befunde benennen:
```python
open_ids = [f["id"] for f in session.findings if f["status"] in {"open","triaged","in_progress"}]
payload["warning"] = f"{len(open_ids)} Findings sind noch nicht abgeschlossen" if open_ids else None
```

---

## P3

### B8 — Kein Typcheck im Dispatcher: `null`/Zahl in String-Parametern leakt `AttributeError`

**Schwere:** P3 · **`namespaces.py:226, 232-236`** · Muster `bughunt/tools/session.py:103`

**Root Cause.** `missing = [p for p in required if p not in args]` prüft nur **Vorhandensein**,
nicht Typ oder Leerheit. Ein `session_id: null` aus dem Modell (übliche Verlegenheitsantwort)
kommt bis in den Handler, der `.strip()` aufruft:

```
{"op":"list","session_id":null}
  -> {"error": "bug_hunt_list fehlgeschlagen: AttributeError: 'NoneType' object has no attribute 'strip'", ...}
{"op":"verify","finding_id":123}      -> AttributeError: 'int' object has no attribute 'strip'
{"op":"verify","finding_id":true}  -> AttributeError: 'bool' object has no attribute 'strip'
```
Die Meldung nennt weder den Parameter noch den erwarteten Typ; dass sie aus dem Dispatcher-Fallback
(`namespaces.py:234-236`) stammt, sieht man nur am Wort „fehlgeschlagen".

**Fix-Vorschlag.** Im Dispatcher generisch prüfen, bevor der Handler läuft:
```python
_JSON_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}
for key, spec in allowed.items():
    if key not in args or args[key] is None:
        continue
    want = _JSON_TYPES.get((spec or {}).get("type"))
    if want and not isinstance(args[key], want):
        return _error(f"{_local_short(tool.name, domain)}: '{key}' muss {spec['type']} sein "
                      f"(erhalten: {type(args[key]).__name__})", domain)
```
Damit erschlägt man auch die bekannten Typfehler aus Runde 1 (R1-B08, B14, B15, B22, B25) an einer Stelle.

### B9 — Preset verdrängt `patterns`; Framework-Filter meldet „keine Patterns" für existierende IDs

**Schwere:** P3 · **`bughunt/tools/scan.py:18-23` und `:44-54`**

**Root Cause.** `if preset_name: pattern_ids = resolve_preset(preset_name)` **ersetzt** die
übergebene Liste, statt zu vereinigen oder zu widersprechen. `patterns_requested` spiegelt die
ignorierten IDs weiter (bekannt aus Runde 1, unverändert):

```
{"op":"scan","preset":"go-backend","patterns":["J001","T001"]}
  -> patterns_requested: ["J001","T001"] · resolved: 39 IDs, J001/T001 nicht darunter
```

Neu ist der zweite Teil: der Framework-Filter wirft ein **explizit** angefragtes Pattern lautlos
weg und der Fehler behauptet, es gäbe es nicht:

```
J001.frameworks == ["java"]
{"op":"scan","patterns":["J001"],"frameworks":["Medusa"]}
  -> {"error": "Keine Patterns gefunden für: ['J001']", "status": "error"}
```
Für den Aufrufer ist nicht unterscheidbar: Tippfehler, unbekanntes Pattern oder
Framework-Ausschluss. Dritte Variante derselben Stille: unbekannte IDs werden verschluckt, sobald
mindestens eine ID auflöst —

```
{"op":"scan","patterns":["NOPE","S001"]}
  -> status "ok", patterns_requested ["NOPE","S001"], patterns_resolved ["S001"]   # kein Hinweis auf NOPE
```

**Fix-Vorschlag.** Bei beiden Quellen einen Fehler statt Stille:
```python
if preset_name and pattern_ids:
    return base._err("Bitte entweder 'preset' oder 'patterns' angeben — beide werden nicht gemischt.")
...
dropped = [p.get("pattern_id") for p in requested if not _pattern_matches_frameworks(p, fw_list)]
if dropped:
    return base._err(f"Patterns {dropped} gelten nicht fuer {fw_list}. Ohne frameworks-Filter "
                     "oder mit passendem frameworks-Wert erneut aufrufen.")
```

### B10 — Fehlermeldungen ohne Handlungswert: `category` ohne Werteliste, `format` ohne Validierung

**Schwere:** P3 · **`bughunt/tools/session.py:63-64`, `:185`, `:214`**

**Root Cause.** Die Fehlerqualität ist innerhalb desselben Handlers uneinheitlich. Vorbildlich:
`triage` nennt für `severity`/`status` die erlaubten Werte (`session.py:152-161`), `report`
nennt sie für `group_by` (`:188-191`), `scan` für das Preset, der Dispatcher für unbekannte Ops.
Daneben:

```python
# session.py:62-64
if category not in core.FINDING_CATEGORIES:
    return base._err(f"Ungültige category: {category}")      # 10 erlaubte Werte, keine genannt
```
und `format` wird in `report`/`export` gar nicht geprüft: `report(format="xml")` liefert still
JSON (`:195`), `export(format="xml")` schreibt JSON und etikettiert es als `"format": "xml"`
(bekannt als R1-B16).

**Fix-Vorschlag.** `f"Ungueltige category: {category}. Erlaubt: {', '.join(core.FINDING_CATEGORIES)}"`
und in beiden Tools ein `if fmt not in {"json","markdown"}: return base._err(...)`.

### B11 — Schema-Drift über alle 13 bughunt-Ops (Stand 0.6.16)

**Schwere:** P3 (Einzelfälle; `bug_hunt_fix` ist als R1-B02 unverändert **P1**) · Quellen:
`bughunt/data/tool_schemas.json`, `bughunt/tools/{session,scan,history,patterns}.py`

| Op | Schema deklariert, Handler liest nicht | Handler liest, Schema kennt nicht |
|---|---|---|
| `start` | — | — |
| `finding` | — | `status`, `suggested_fix` (bekannt R1-B05/B11) |
| `list` | `response_format` (zentral, ok) | — |
| `close` | — | — |
| `scan` | — | — |
| `triage` | — | — (aber `severity`/`status`-Beschreibung ist der **Filtertext** aus `list`: „Only findings with this severity" — die Op *setzt*) |
| `verify` | — | — |
| `fix` | — | — (`fix_instruction` nur im Prompt, nie persistiert → R1-B02) |
| `report` | `group_by` im JSON-Zweig (**B3**) | — |
| `export` | — | — |
| `history` | — | `path`, `symbol` (`history.py:38-39`, Timeline/Blame-Zweig ist so unerreichbar → bekannt R1-B09) |
| `pattern` | — | `filter_pattern_id`, `auto_deduce` (`patterns.py:177, 80`) |
| `stats` | — | — |

Zwei Ausreißer mit direkter Wirkung:

* **`bug_hunt_fix`** behauptet weiter „*Record that a finding was fixed … Returns the updated
  finding with status fixed*", setzt aber nichts (gemessen: `status=open`,
  `suggested_fix=""` nach `fix(fix_instruction="Ersetze exec durch execFile")` — der Override
  landet nur im `fix_prompt`). Unverändert seit Runde 1 (R1-B02), jetzt in einer Runde, die den
  Vertrag reparieren sollte.
* **`bug_hunt_triage`**: die Beschreibungen von `severity`/`status` sind aus `list` kopiert und
  beschreiben einen Filter, obwohl die Op schreibt. Ein Agent, der die Beschreibung liest, erwartet
  eine Auswahl.

**Fix-Vorschlag.** Tabelle als Checkliste abarbeiten: undeklarierte Lese-Parameter ins Schema
aufnehmen (oder den Code entfernen), `fix` entweder implementieren (`update_finding({"status":
"fixed"})` + `save_session`, inkl. persistiertem `suggested_fix`) oder die Beschreibung auf
„liefert Fix-Prompt, ändert nichts" kürzen, `triage`-Beschreibungen neu formulieren („Neuer Wert
für …").

---

## response_format — was funktioniert und was nicht

Gemessen über alle 18 deklarierenden Tools (`analysis_*` 8, `bug_hunt_*` 5, `research_*` 5):

| Frage | Antwort |
|---|---|
| Greift der Wrapper für alle 18? | ja — `__init__.py:86` wrappt jedes aufgelöste Tool, `:126` lässt nur die 18 durch (`"response_format" not in props → return handler`) |
| Tools ohne Deklaration (32)? | unberührt; ein mitgeschicktes `response_format` wird still ignoriert (kein Fehler, keine Wirkung) |
| Nicht-JSON-Antworten (Mermaid, Text)? | `condense_json` gibt sie unverändert zurück (`_fmt.py:134-136`) → `concise` ist dort ein stiller No-Op |
| Leere Antwort? | `""` bleibt `""`, kein Fehler |
| Fehlerobjekte? | werden **mitgekürzt**: `{"error": "Keine Patterns gefunden für: ['NOPE0', … 'NOPE29']"}` verliert bei `concise` ab 240 Zeichen den Rest der Liste (inkl. schließender Klammer im Text) |
| Lange Listen? | korrekt: `findings` wird auf 5 gekürzt, `findings_truncated: n` gesetzt, `count`/`total` bleiben wahr |
| Falsch abgeschnitten? | **ja**, die Nutzlast selbst (**B4**) |

Kleinigkeit am Wrapper: `wrapped(args=None, **kwargs)` (`__init__.py:131`) hat kein
`functools.wraps` → `__name__` ist überall `"wrapped"`, Signaturen/Logs verlieren den
Handler-Namen. Für `registry.dispatch` unkritisch (`**kwargs` wird weitergereicht), für Debugging
und Introspektion lästig. Fix: `@functools.wraps(handler)`.

---

## Geprüft, kein Befund

* `verify` auf fremder `finding_id`: handlungsfähig („Finding deadbeef nicht in Session …"),
  `verify` zweimal ist idempotent (kein doppelter Zähler, nur `updated_at`).
* `scan` ohne `patterns` und ohne `preset`: „patterns oder preset erforderlich".
* `scan` mit unbekanntem Preset: nennt alle 8 erlaubten Presets.
* `report` mit `group_by="BOGUS"`: nennt die 4 erlaubten Werte.
* `group_by=status` mit nicht-kanonischem Status: landet korrekt im Bucket `sonstige`
  (`tracking.py:186-192`) — erreichbar, weil `bug_hunt_finding` Status unvalidiert speichert
  (bekannt R1-B05).
* Kein Stacktrace, kein interner Quellpfad in den Fehlertexten; der einzige Pfad im Klartext ist
  das Export-Zielverzeichnis, und der ist als Handlungsanweisung beabsichtigt
  (`session.py:236-239`).
* Der Dispatcher selbst leakt bei kaputtem Handler nur `Typname: Message`
  (`namespaces.py:236`) — unschön (B8), aber ohne Traceback.

## Reproduktion

Alle Proben liegen unter `~/.hermes/cache/scratch/probe_b/` (nicht im Repo):

| Skript | Inhalt |
|---|---|
| `probe1.py` | Fix-Matrix (a)–(d), Preset/Patterns-Kombinationen, `group_by`-Werte, Close/Verify-Reihenfolge |
| `probe2.py` | Zählsemantik, `verify` auf `fixed`/`false_positive`, `sonstige`, `report` json vs. markdown |
| `probe3.py` | Wrapper-Abdeckung der 18, Enum-Konflikte je Dispatcher, Preset-Verwerfung, `condense`-Grenzen |
| `probe5.py` | `fix`-Persistenz, `close`-Freeze, `local-`-Injektion, Typfehler |
| `drift.py` | AST-Abgleich Schema ↔ Handler für alle 13 bughunt-Ops |

Aufruf jeweils:
```
SCOUT_DATA_DIR=<tmp> env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python probeN.py
```
