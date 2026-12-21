# Runde 1 · Tiefenanalyse A — Finding-Store & Session-Persistenz

**Projekt:** `/home/jo/.hermes/plugins/scout` (v0.6.13)
**Scope:** `bughunt/core/model.py`, `bughunt/core/persistence.py`, `bughunt/core/patterns.py`,
`shared/paths.py`, `bughunt/tools/session.py`, `bughunt/tools/history.py`
**Store:** `~/.hermes/plugin-data/agentiker-scout/bughunt/sessions` — 12 Dateien, 412 KiB
**Methode:** Quellcode-Lesen + Frischprozess-Repros (`env -u PYTHONPATH …/venv/bin/python`,
`sys.path.insert(0, '/home/jo/.hermes/plugins')`, eigener `SCOUT_DATA_DIR` unter `~/.hermes/cache/scratch/`)
**Regel:** keine Datei im Plugin geändert. Alle Repros liefen gegen Wegwerf-Datenverzeichnisse.

## Kurzbilanz

| ID | Titel | Ort | Severity |
|----|-------|-----|----------|
| A1 | `save_session` schreibt nicht atomar — Helfer existiert, wird nicht benutzt | persistence.py:42 | P1 |
| A2 | Kein Locking: Last-Write-Wins, parallele Findings gehen verloren | persistence.py:38 / session.py:76,172 | P1 |
| A3 | Session-ID ungeprüft im Pfad (Traversal bei load/delete) | persistence.py:41,48,61 | P2 |
| A4 | `session_id` aus Dateiinhalt statt Dateiname → fremde Session wird überschrieben | model.py:127 / persistence.py:41 | P2 |
| A5 | `list_sessions` sortiert nach Dateiname, nicht nach Zeit | persistence.py:72 | P2 |
| A6 | Kaputte JSON-Datei → Session verschwindet stillschweigend aus der History | persistence.py:84 | P2 |
| A7 | `load_session` bei Korruption: „nicht gefunden" statt „beschädigt", kein Backup | persistence.py:51 | P2 |
| A8 | `SESSION_TTL_DAYS`/`MAX_SESSIONS` werden nie durchgesetzt (kein Aufrufer) | persistence.py:132 | P2 |
| A9 | `update_finding`: keine Status-Übergangsprüfung, keine Wertevalidierung | model.py:169 | P2 |
| A10 | `from_dict` übernimmt beliebige Keys → Struktur-Crash bei `findings` falschen Typs | model.py:88,127 | P2 |
| A11 | `bug_hunt_finding` validiert `status` nicht | session.py:73 | P2 |
| A12 | Gemeinsamer `.tmp`-Pfad: parallele Pattern-Writes scheitern (7/8) | persistence.py:28 / patterns.py:61 | P2 |
| A13 | `migrate_legacy_root`: Namenskollision behält Ziel ohne mtime-Vergleich | paths.py:174 | P2 |
| A14 | Unbekannte Felder in `update_finding` werden still verworfen | model.py:173 | P3 |
| A15 | Antwort von `bug_hunt_finding` meldet immer `status: open` | session.py:84 | P3 |
| A16 | `wont_fix` blockiert Dedupe → Re-Report verschwindet still | model.py:158 | P3 |
| A17 | `LEGACY_ROOT == DATA_ROOT` vergleicht unaufgelöst gegen aufgelöst | paths.py:148 | P3 |
| A18 | `findings_count` verschweigt unbekannte Severities, `total` zählt sie | model.py:195 | P3 |
| A19 | `.tmp`-Leichen werden nie aufgeräumt | persistence.py:30 | P3 |
| A20 | `OSError` aus `save_session` wird in keinem Tool abgefangen | session.py:23,76,128,172 | P3 |
| A21 | `close()` ist nicht idempotent, überschreibt `closed_at` | model.py:204 | P3 |
| A22 | `delete_session` hat keinen Produktionsaufrufer, ist aber ungeschützt | persistence.py:59 | P3 |

---

## A1 · persistence.py:42 — `save_session` schreibt nicht atomar, obwohl `_atomic_write_json` daneben liegt · P1

**Beleg**

```python
# persistence.py:28-35
def _atomic_write_json(path: Path, data: list) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

# persistence.py:38-43
def save_session(session: BugHuntSession) -> str:
    _ensure_dirs()
    path = SESSIONS_DIR / f"{session.session_id}.json"
    path.write_text(json.dumps(session.to_dict(), ensure_ascii=False, indent=2))   # <- direkt ins Ziel
    return session.session_id
```

`grep -rn "_atomic_write_json" --include=*.py` zeigt: der Helfer wird ausschließlich in
`patterns.py:157,194,286` und in Tests benutzt — **nie** für Sessions. `grep fcntl|filelock|os.replace`
liefert 0 Treffer im ganzen Plugin.

Repro (ENOSPC mitten im Write, Statement identisch zu Zeile 42):

```
B1 interrupted: [Errno 28] No space left on device
B1 target now VALID JSON? NO -> Unterminated string starting at: line 7 column 3 (char 113)
    | bytes= 120 | head= '{\n  "session_id": "48c2998b-0d0",\n  "project": "x",\n  "scope'
```

Gegenprobe mit dem vorhandenen Helfer: Ziel bleibt unverändert lesbar (`'{"session_id": "OLD"}'`),
nur `atomic2.tmp` bleibt liegen.

**Wirkung:** Ein Abbruch (ENOSPC, Kill, Stromausfall) hinterlässt eine halbe JSON-Datei. Da
`load_session` und `list_sessions` Korruption nur loggen (A6/A7), ist die Session danach
unwiederbringlich weg — ohne dass irgendwo ein Fehler sichtbar wird.

**Fix-Skizze:** `save_session` auf `_atomic_write_json(path, session.to_dict())` umstellen; Helfer
auf `data: dict | list` typisieren. Zusätzlich `os.fsync` auf dem tmp-File vor `replace`, sonst
überlebt der Rename einen Stromausfall, der Inhalt nicht.

---

## A2 · persistence.py:38 + tools/session.py:76,172 — kein Locking, Last-Write-Wins · P1

**Beleg** — jeder Tool-Aufruf ist load → mutate → save, ohne jede Sperre:

```python
# session.py:70-76 (bug_hunt_finding)
session = core.load_session(session_id)
...
finding_id, created = session.add_finding_unique(finding)
core.save_session(session)          # schreibt die GANZE Datei neu

# session.py:171-172 (bug_hunt_triage)
updated = sum(1 for fid in finding_ids if session.update_finding(fid, updates))
core.save_session(session)
```

Repro mit zwei Threads, Barrier zwischen `load` und `save` (exakt das Muster zweier paralleler
Tool-Aufrufe `finding` + `triage` auf derselben Session):

```
B: in-memory findings = 1
A: in-memory findings = 1
RESULT on disk: findings = 1 ['finding-from-B']
```

Beide Threads haben je ein Finding hinzugefügt, auf der Platte liegt **eines**. Das zweite ist
verloren, beide Aufrufer bekamen `success` + je eine eigene `finding_id` zurück.

**Wirkung:** Genau der in der Aufgabe vermutete Fall. Bei parallelen Scans (mehrere Subagenten,
`bug_hunt_scan` mit Auto-Add parallel zu manuellem `bug_hunt_finding`) verschwinden Befunde
still — der Report ist danach unvollständig, ohne jeden Hinweis. Die verlorene `finding_id` ist
für den Aufrufer toter Verweis (späteres `triage`/`verify` trifft nichts, `updated=0`).

**Fix-Skizze:** Zwei Stufen. (1) Prozesslokal: `threading.Lock` pro `session_id` um den
load-modify-save-Block, z. B. `@contextmanager def session_lock(sid)` mit
`dict[str, Lock]` + `defaultdict`. (2) Prozessübergreifend (Hermes startet Subagenten als eigene
Prozesse): `fcntl.flock` auf `<sid>.lock` mit Timeout, plus Konflikterkennung über `mtime`/`etag`
— hat sich die Datei zwischen load und save geändert, neu laden und Änderung erneut anwenden
(Retry-Loop) statt zu überschreiben. Der sauberste Schnitt wäre ein
`mutate_session(sid, fn)`-Helper, den alle Tools statt load/save benutzen; dann kann kein Tool
das Locking mehr vergessen.

---

## A3 · persistence.py:41,48,61 — `session_id` ungeprüft im Dateipfad · P2

**Beleg**

```python
path = SESSIONS_DIR / f"{session.session_id}.json"   # :41
path = SESSIONS_DIR / f"{session_id}.json"           # :48 load
path = SESSIONS_DIR / f"{session_id}.json"           # :61 delete
```

`validate_path()` steht in derselben Datei (persistence.py:98) und wird für `bug_hunt_export`
(session.py:216-227) benutzt — hier nicht. Repro:

```
C load_session(traversal) = outside-store        # /…/scratch/store_probe/victim.json gelesen
C delete_session(traversal) -> True | file exists: False
```

**Wirkung:** `bug_hunt_history(session_id="../../…/x")` liefert den Inhalt beliebiger
`.json`-Dateien als „Session" zurück (`history.py:22` → `session.to_dict()`), inklusive Feldern,
die gar keine Session sind. `delete_session` löscht beliebige `.json`-Dateien außerhalb des
Stores. Aktuell ist `delete_session` nicht als Tool exponiert (nur Fassade + Tests), die Leseseite
dagegen schon. Impact begrenzt, weil das Modell ohnehin `read_file` hat — aber die Härtung, die
für `export` ausdrücklich eingebaut wurde, fehlt auf der Kern-Persistenz.

**Fix-Skizze:** In `load_session`/`delete_session`/`save_session` zuerst
`if not re.fullmatch(r"[0-9a-f]{6,32}", session_id): raise/return None`. UUID-Format prüfen ist
strenger und billiger als `validate_path`. Zusätzlich `validate_path(path, SESSIONS_DIR)` als
zweite Schranke.

---

## A4 · model.py:127 + persistence.py:41 — Identität kommt aus dem Dateiinhalt, nicht aus dem Dateinamen · P2

**Beleg**

```python
# model.py:127-131
@classmethod
def from_dict(cls, d: dict) -> "BugHuntSession":
    s = cls()
    for k, v in d.items():
        setattr(s, k, v)      # u. a. session_id aus dem JSON
    return s
```

Repro: `aaa.json` enthält `{"session_id":"bbb","project":"AAA-file"}` (z. B. nach Copy/Rename oder
Legacy-Merge), `bbb.json` ist die echte Session B mit einem Finding:

```
L load_session('aaa').session_id = bbb | project = AAA-file
L after save: bbb.json project = AAA-file | aaa.json still exists: True | bbb findings = 0
```

**Wirkung:** Ein Lesevorgang auf A und anschließendes Speichern überschreibt die Datei von B,
deren Finding ist weg; `aaa.json` bleibt als Karteileiche liegen (und würde bei `list_sessions`
als zweite Session auftauchen). Kein Fehler, keine Warnung.

**Fix-Skizze:** `load_session` soll die Identität aus dem Pfad setzen:
`s.session_id = path.stem` nach `from_dict` — der Dateiname ist die Wahrheit. Zusätzlich beim
Laden warnen, wenn `data.get("session_id") != path.stem` (Indiz für manuell verschobene Dateien).

---

## A5 · persistence.py:72 — „neueste zuerst" ist nach Dateiname sortiert · P2

**Beleg**

```python
for f in sorted(SESSIONS_DIR.glob("*.json"), reverse=True):   # :72 — Name, nicht mtime
```

Repro (`zzz-old` zuerst gespeichert, `aaa-new` danach):

```
E list order (reverse=True by name): ['zzz-old', 'aaa-new']
```

**Wirkung:** Session-IDs sind `uuid4()[:12]` (model.py:118) — zufällig. Die History-Reihenfolge
ist damit faktisch Zufall, nicht Chronologie; `bug_hunt_history(limit=10)` (history.py:24-30)
schneidet also willkürlich ab und kann die **ältesten** Sessions zeigen, während die aktuelle
fehlt. `cleanup_old_sessions` sortiert dagegen korrekt nach `st_mtime` (persistence.py:148) —
zwei widersprüchliche Ordnungsbegriffe auf demselben Store.

**Fix-Skizze:** `sorted(..., key=lambda f: f.stat().st_mtime, reverse=True)`; besser noch nach
`started_at` aus dem geladenen Dict sortieren (mtime wird durch jeden Save aktualisiert und
misst „letzte Änderung", nicht „Start").

---

## A6 · persistence.py:84-86 — kaputte Datei lässt die Session lautlos verschwinden · P2

**Beleg**

```python
try:
    data = json.loads(f.read_text(encoding="utf-8"))
    sessions.append({...})
except Exception as e:
    logger.warning("Failed to load session %s: %s", f.name, e)
    continue          # <- Aufrufer erfährt nichts
```

Repro: eine Datei mit `{ this is not json` im Store:

```
D load_session(corrupt) = None
D list_sessions() = []
```

**Wirkung:** `list_sessions` verhält sich robust (kein Raise — der Verdacht „Exception" ist
widerlegt, siehe „Nicht bestätigt"), aber der Preis ist Unsichtbarkeit: die Session fehlt in der
History, `count` ist stillschweigend zu klein, und niemand kann unterscheiden „gelöscht" von
„kaputt". In Kombination mit A1 ist das der stille Datenverlust-Pfad.

**Fix-Skizze:** Fehlerhafte Dateien sammeln und im Ergebnis mitliefern
(`{"sessions": [...], "skipped": [{"file": …, "error": …}]}`), damit `history` es dem Nutzer
zeigen kann. Zusätzlich korrupte Datei nach `<name>.json.corrupt` sichern statt liegen zu lassen.

---

## A7 · persistence.py:51-56 — Korruption wird als „nicht gefunden" gemeldet · P2

**Beleg**

```python
try:
    data = json.loads(path.read_text(encoding="utf-8"))
    return BugHuntSession.from_dict(data)
except (json.JSONDecodeError, KeyError) as e:
    logger.warning("Failed to load session %s: %s", session_id, e)
    return None
```

Alle sieben Tools übersetzen `None` in `f"Session {session_id} nicht gefunden"`
(session.py:55-56, 104-106, 121-123, 142-144, 180-182, 204-206, 248-250; history.py:20-21).
Repro: `D load_session(corrupt) = None` — die Datei existiert, ist 22 Byte groß, und der Nutzer
bekommt „nicht gefunden".

**Wirkung:** Falsche Diagnose. Der naheliegende Reflex ist „neue Session starten", wodurch die
beschädigte Datei als Leiche liegen bleibt und die echten Findings endgültig unauffindbar werden.
`patterns.py:247-254` macht es richtig vor (Backup + Warnung), die Session-Persistenz nicht.

**Fix-Skizze:** Drei Zustände statt zwei: `load_session` gibt `Optional[BugHuntSession]` zurück,
ergänzt um `load_session_checked(sid) -> tuple[session|None, error|None]`; Tools antworten bei
`error` mit „Session-Datei beschädigt (…)". Beim ersten Korruptionskontakt `.json.corrupt`-Backup
anlegen, analog zu patterns.

---

## A8 · persistence.py:132 / bughunt_core.py:43 — TTL und Session-Limit werden nie durchgesetzt · P2

**Beleg**

```python
MAX_SESSIONS = 100        # model.py:29
SESSION_TTL_DAYS = 30     # model.py:30

def cleanup_old_sessions(max_sessions: int = MAX_SESSIONS,
                         max_age_days: int = SESSION_TTL_DAYS) -> int:   # :132
```

`grep -rn "cleanup_old_sessions" --include=*.py` → Treffer ausschließlich in
`tests/test_bughunt/test_persistence.py` und in der Re-Export-Fassade `bughunt_core.py:43`.
Kein Produktionsaufrufer, weder in `bug_hunt_start` (session.py:11-23) noch beim Modul-Import
(`scout/__init__.py`).

**Wirkung:** Der Store wächst unbegrenzt. Aktuell 12 Dateien / 412 KiB — harmlos, aber
`sessions/8853ba1f-a1d.json` hat schon 103 KiB; bei ~100 Sessions und `list_sessions` in jedem
History-Aufruf (A5) wird jeder Aufruf linear teurer. Die TTL ist reine Dokumentation.

**Fix-Skizze:** `cleanup_old_sessions()` in `bug_hunt_start` nach `save_session` aufrufen (einmal
pro Session-Erzeugung reicht, kein Hintergrundjob nötig) und das Ergebnis loggen. Wenn es
billiard-kritisch ist: zusätzlich opportunistisch in `list_sessions` mit Zeitdrossel
(`_last_cleanup`-Modulvariable, max. 1×/h).

---

## A9 · model.py:169-179 — `update_finding` prüft weder Werte noch Übergänge · P2

**Beleg**

```python
def update_finding(self, finding_id: str, updates: dict) -> bool:
    for existing in self.findings:
        if existing["id"] == finding_id:
            allowed = {"severity", "status", "notes", "suggested_fix", "title", "description"}
            for k, v in updates.items():
                if k in allowed:
                    existing[k] = v            # keine Validierung von v
            existing["updated_at"] = ...
            return True
    return False
```

Repro (direkt auf dem Modell, ohne Tool-Validierung):

```
F fixed->open allowed: True True -> status: open
F invalid status stored: True banana
F invalid severity stored: True P99
F unknown id -> False
```

**Wirkung:** `fixed → open` ist erlaubt (Reverse-Übergang ohne Begründung, kein Audit-Trail außer
`updated_at`); `status="banana"` und `severity="P99"` werden gespeichert. Über die Tools ist das
nur teilweise erreichbar (`triage` validiert, session.py:152-163 — `bug_hunt_finding` nicht, siehe
A11), aber `update_finding` ist die öffentliche Modell-API und wird von `bug_hunt_fix`/`verify`
genutzt. Ein `P99`-Finding fällt danach aus `findings_count` heraus (A18) und sortiert ans Ende
(`SEVERITY_ORDER.get(..., 5)`, model.py:189).

**Fix-Skizze:** Validierung ins Modell ziehen, nicht in die Tools:
`status` gegen `FINDING_STATUSES`, `severity` gegen `SEVERITY_ORDER`; unbekannte Werte →
`ValueError` (die Tools können daraus `_err` bauen). Übergangsmatrix als Modulkonstante
`ALLOWED_TRANSITIONS = {"open": {"triaged","in_progress","wont_fix","false_positive"}, ...}`;
`fixed → open` nur mit explizitem `reopen=True`, damit „versehentlich wieder offen" nicht
passiert.

---

## A10 · model.py:88-92 / 127-131 — `from_dict` übernimmt jeden Key, auch den falschen Typ · P2

**Beleg**

```python
@classmethod
def from_dict(cls, d: dict) -> "Finding":
    f = cls()
    for k, v in d.items():
        setattr(f, k, v)      # kein Schema, kein Typcheck
    return f
```

Repro mit `{"session_id":"weird","findings":{"a":1}}` (Dict statt Liste):

```
K loaded findings type: dict
K findings_count CRASH: AttributeError 'str' object has no attribute 'get'
K get_findings CRASH: AttributeError 'str' object has no attribute 'get'
```

**Wirkung:** `bug_hunt_report`/`stats`/`list` rufen `findings_count()` bzw. `get_findings()`
unbedingt auf — ein einziger strukturell fehlerhafter Eintrag lässt die Tools mit
`AttributeError` abstürzen statt mit einer brauchbaren Meldung. `AttributeError` steht nicht in
der `except`-Liste von `load_session` (:54 fängt nur `JSONDecodeError`/`KeyError`), die Korruption
wird also erst später und weit weg von der Ursache sichtbar.

**Fix-Skizze:** Beim Laden normalisieren: `findings` muss `list[dict]` sein, jeder Eintrag braucht
`id`/`title`/`severity`/`status` — sonst Eintrag verwerfen und zählen (`skipped_findings`).
`from_dict` sollte eine Whitelist der bekannten Felder kennen und Unbekanntes in
`extra`/Log ablegen, statt blind `setattr`.

---

## A11 · tools/session.py:73 — `bug_hunt_finding` validiert `status` nicht · P2

**Beleg**

```python
finding = core.Finding(
    ...
    status=args.get("status", "open"),     # :73 — ungeprüft
)
```

`Finding.validate_status` existiert (model.py:99) und wird in `bug_hunt_triage` benutzt
(session.py:159) — hier nicht. Repro: `G finding tool validates status? False` (Source-Inspektion),
plus A9-Repro (`banana` wird gespeichert).

**Wirkung:** `bug_hunt_finding(status="closed")` oder ein Tippfehler wie `"fixd"` landet
unwidersprochen im Store. Solche Findings sind für `triage(status=…)`-Filter und für die
Dedupe-Ausnahmeliste (A16) unsichtbar: sie gelten weder als offen noch als abgeschlossen.

**Fix-Skizze:** Drei Zeilen vor dem `Finding(...)`:
`status = args.get("status","open"); if not core.Finding.validate_status(status): return base._err(...)`.
Danach ist A15 (Antwort meldet „open") ebenfalls zu korrigieren.

---

## A12 · persistence.py:28-35 + patterns.py:61-68 — gemeinsamer `.tmp`-Pfad bricht parallele Writes · P2

**Beleg**

```python
tmp = path.with_suffix(".tmp")    # IMMER <name>.tmp, kein Prozess-/Thread-Anteil
tmp.write_text(...)
tmp.replace(path)
```

Repro: 8 Threads rufen gleichzeitig `save_custom_pattern` (gleiche Zieldatei
`custom_patterns.json`, also gleicher `.tmp`):

```
J tmp path is shared: …/patterns/custom_patterns.tmp
J results: ['ERR:FileNotFoundError:… custom_patterns.tmp -> custom_patterns.json',
            'CUSTOM_001',
            'ERR:FileNotFoundError:…', 'ERR:…', 'ERR:…', 'ERR:…', 'ERR:…', 'ERR:…']
J patterns on disk: 1 ['CUSTOM_001']
```

**Wirkung:** Thread 1 schreibt tmp, Thread 2 überschreibt tmp, Thread 1 benennt um — Thread 2
findet sein tmp nicht mehr und wirft `FileNotFoundError`. Ergebnis: 7 von 8 Patterns verloren,
7 Exceptions. Der „atomare" Write ist nur gegenüber einem einzelnen Schreiber atomar. Derselbe
Helfer ist die Vorlage für den Sessions-Fix aus A1 — wird er 1:1 übernommen, importiert man den
Bug in den Session-Store.

**Fix-Skizze:** `tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid4().hex[:8]}.tmp")`
(eindeutig pro Writer) und `os.replace` statt `Path.replace`; zusätzlich `try/finally` mit
`tmp.unlink(missing_ok=True)` im Fehlerfall. Für echte Nebenläufigkeit auf derselben Datei
zusätzlich ein Lock (A2).

---

## A13 · shared/paths.py:174-178 — Kollision behält das Ziel, egal welches neuer ist · P2

**Beleg**

```python
dst = dst_root / src.relative_to(src_root)
if dst.exists():
    logger.warning("scout: %s existiert bereits im neuen Store — Legacy-Datei bleibt liegen: %s", dst, src)
    continue
```

Repro: Legacy-Datei **neuer** als die Zieldatei (Zeitstempel bewusst so gesetzt):

```
I moved -> /…/newroot2
I same.json in target: {"v":"NEW-OLDER","findings":[1]}      # ältere Zielversion gewinnt
I legacy same.json retained: True                            # neuere Legacyversion bleibt liegen
I only-legacy moved: True                                    # unkollidierte Dateien kommen an
I legacy tree left: ['bughunt', 'bughunt/sessions/same.json']
I 2nd run -> None
I 3rd run -> None
```

**Wirkung:** Der Docstring („die Datei im Ziel gilt als die neuere Quelle", paths.py:140-142)
behauptet eine Prüfung, die nicht stattfindet. Ist die Legacy-Datei tatsächlich neuer — der
Normalfall, wenn der alte Store bis zuletzt beschrieben wurde und der neue nur einmal angelegt
wurde — bleiben Findings dauerhaft unsichtbar. Gleichzeitig läuft der Merge bei **jedem** Start
erneut über die Kollision und protokolliert dieselbe Warnung endlos (Repro: 2. und 3. Lauf
jeweils `WARNING … existiert bereits`).

**Fix-Skizze:** `if dst.exists(): if src.stat().st_mtime > dst.stat().st_mtime: sichere dst nach
dst.with_suffix(".json.bak") und move src; sonst: nach `<src>.json.conflict` verschieben`
(aus dem Suchpfad raus, damit die Warnung nicht bei jedem Start wiederholt wird). Die
Kollisionsentscheidung gehört geloggt mit beiden Zeitstempeln.

---

## A14 · model.py:173-176 — unbekannte Felder werden still verworfen · P3

**Beleg**

```python
allowed = {"severity", "status", "notes", "suggested_fix", "title", "description"}
for k, v in updates.items():
    if k in allowed:
        existing[k] = v
```

Repro: `s.update_finding(fid, {"line": 999})` → `True`, `line` bleibt `1`. Ebenso `file`,
`category`, `evidence`, `pattern_id`.

**Wirkung:** `True` bedeutet „erfolgreich aktualisiert", obwohl nichts geändert wurde. Ein
Aufrufer, der die Zeile korrigieren will (`triage` kennt nur severity/status/notes), bekommt
Erfolg gemeldet und arbeitet mit einer falschen Zeilennummer weiter. Das Feld ist nirgends
dokumentiert.

**Fix-Skizze:** Rückgabe differenzieren: `(updated: bool, applied: set, ignored: set)` — oder
mindestens `logger.warning` pro ignoriertem Key. Wenn Zeile/Datei-Korrektur gewollt ist, `line`
/`file` in `allowed` aufnehmen (Dedupe läuft dann beim nächsten `add_finding_unique` erneut).

---

## A15 · tools/session.py:82-84 — Antwort meldet immer `status: open` · P3

**Beleg**

```python
payload = {"finding_id": finding_id, "title": title, "severity": severity,
           "status": "open", "created": created,          # :84 hartkodiert
           "total_findings": len(session.findings), ...}
```

Der gespeicherte Status kommt aus `args.get("status","open")` (:73), die Antwort ignoriert ihn.

**Wirkung:** `bug_hunt_finding(status="triaged")` speichert `triaged`, antwortet aber `open`. Der
Aufrufer (und jeder Folgeagent, der die Antwort liest) triagiert ein zweites Mal oder hält den
Eintrag für unerledigt. Nur der Duplikat-Zweig (:92) liest den echten Status.

**Fix-Skizze:** `payload["status"] = existing_status_after_add` — also den Status des gerade
gespeicherten Findings aus `session.findings` ziehen, nicht hartkodieren.

---

## A16 · model.py:157-160 — `wont_fix` blockiert die Dedupe-Ausnahme · P3

**Beleg**

```python
and existing.get("status") not in
("fixed", "verified", "false_positive")):      # wont_fix fehlt
    return existing["id"], False
```

Repro:

```
H re-add after wont_fix -> ('3a3a56c9', False)          # nichts gespeichert
H re-add after false_positive -> ('fed6c94b', True)     # gespeichert
```

**Wirkung:** Ein bewusst abgelehnter Befund (`wont_fix`) verschluckt jeden erneuten Report
desselben Fundes. Der Aufrufer bekommt `duplicate: true` mit dem Hinweis „Vary the title" — das
ist bei einem *abgelehnten* Befund die falsche Anweisung, denn er soll ja nicht erneut gemeldet
werden. Umgekehrt: wer den Fund später doch als relevant einstuft, muss den Titel ändern, um ihn
sichtbar zu machen — dann existieren zwei Einträge mit unterschiedlichem Titel zum selben
Sachverhalt.

**Fix-Skizze:** `wont_fix` in die Ausnahmeliste aufnehmen (semantisch ist es ein *terminaler*
Status wie `fixed`/`false_positive`) — oder die Liste als Modulkonstante
`TERMINAL_STATUSES = {"fixed","verified","false_positive","wont_fix"}` einführen und an beiden
Stellen (Dedupe, ggf. Report-Filter) verwenden.

---

## A17 · shared/paths.py:148 — `LEGACY_ROOT == DATA_ROOT` vergleicht unaufgelöste mit aufgelöster Form · P3

**Beleg**

```python
LEGACY_ROOT = Path.home() / ".hermes" / "data" / "scout"     # unaufgelöst
DATA_ROOT   = resolve_data_root()                            # endet auf .resolve()  (:77/:78)
...
if not LEGACY_ROOT.is_dir() or LEGACY_ROOT == DATA_ROOT:     # :148
    return None
```

**Wirkung:** Ist `$HOME` ein Symlink (LDAP-/Autofs-Homes, Snap, Container) oder zeigt der Pfad
über einen Symlink, sind die beiden Pfade textuell verschieden, obwohl sie dasselbe Verzeichnis
bezeichnen. Dann läuft die Migration auf ihr eigenes Ziel: `_merge_legacy_files` findet alle
Dateien als „existiert bereits", warnt für jede einzeln, und der `rmdir`-Durchlauf versucht das
Ziel zu löschen. Kein Datenverlust (die Dateien bleiben), aber ein Start mit N Warnungen und
einem `shutil.move`-Versuch am aufgelösten Ziel, falls `DATA_ROOT.exists()` zufällig False ist.

**Fix-Skizze:** `if LEGACY_ROOT.resolve() == DATA_ROOT: return None` — und `LEGACY_ROOT` schon bei
der Definition auflösen, dann ist der Vergleich an jeder Stelle korrekt.

---

## A18 · model.py:195-201 — `findings_count` verschweigt unbekannte Severities · P3

**Beleg**

```python
counts = {s: 0 for s in SEVERITY_VALUES}
for f in self.findings:
    sev = f.get("severity", "P3")
    if sev in counts:
        counts[sev] += 1        # P99 wird stillschweigend nicht gezählt
return counts
```

**Wirkung:** Nach einem `update_finding({"severity": "P99"})` (A9) ist `total_findings = 3`, die
Summe der `counts_by_severity` aber `2`. Report und Close (session.py:130-134) zeigen dann eine
Zahl, die nicht aufgeht — ohne Hinweis. Der Leser sucht den Fehler im Report-Generator.

**Fix-Skizze:** Unbekannte Severity unter `"unknown"` zählen (oder auf `P3` normalisieren und
loggen) und im Rückgabedict immer eine `sum`-Konsistenz garantieren.

---

## A19 · persistence.py:30 — `.tmp`-Leichen werden nie entfernt · P3

**Beleg** `tmp = path.with_suffix(".tmp")` — bei Abbruch bleibt `<sid>.tmp` liegen.
`cleanup_old_sessions` (:143-167) betrachtet nur `glob("*.json")`, `list_sessions` ebenso (:72).

Repro: `N stale .tmp left behind, list_sessions sees: 12 (stale.tmp ignored, never cleaned)`.

**Wirkung:** Nach jedem Crash sammelt sich eine Datei pro betroffenem Schreiber an, die nie
gelesen und nie gelöscht wird. Bei 103-KiB-Sessions ist das ein stiller Speicherfresser, und beim
Debuggen führt die Datei in die Irre (sie sieht wie die Session aus, `load_session` findet sie
nicht).

**Fix-Skizze:** In `cleanup_old_sessions` zusätzlich `for f in SESSIONS_DIR.glob("*.tmp"): f.unlink(missing_ok=True)`
mit Altersgrenze (z. B. > 1 h, damit laufende Writes nicht getroffen werden).

---

## A20 · tools/session.py:23,76,128,172 — `save_session`-Fehler erreichen den Nutzer als Absturz · P3

**Beleg** Kein `try/except` um einen der vier Aufrufe:

```python
core.save_session(session)      # :23 start
core.save_session(session)      # :76 finding
core.save_session(session)      # :128 close
core.save_session(session)      # :172 triage
```

**Wirkung:** Ein `OSError` (ENOSPC, read-only FS, Rechte) verlässt den Tool-Handler als Exception.
Der Aufrufer bekommt keinen `_err(...)`-Text, sondern einen Tool-Fehler — und die im Speicher
bereits vorgenommene Änderung (`add_finding_unique`) ist verloren, während die Erfolgsmeldung
danach nie abgeschickt wird. Der Nutzer weiß nicht, ob das Finding existiert.

**Fix-Skizze:** `try: core.save_session(session) except OSError as e: return base._err(f"Session
{session_id} konnte nicht gespeichert werden: {e}")` — in allen vier Tools, oder besser einmal
zentral in `save_session` in ein eigenes `PersistenceError` übersetzen und in `base._ok/_err`
behandeln.

---

## A21 · model.py:204-208 — `close()` ist nicht idempotent · P3

**Beleg**

```python
def close(self, summary: str = "") -> None:
    self.status = "closed"
    self.closed_at = datetime.now(timezone.utc).isoformat()
    self.summary = summary
```

**Wirkung:** Zweiter Close überschreibt `closed_at` und — schlimmer — `summary` mit `""`, wenn
ohne Summary geschlossen wird. `bug_hunt_close` (session.py:124-135) prüft keinen Vorzustand, ein
Doppelaufruf durch einen Retry oder zwei Agenten löscht also die Abschlussnotiz.

**Fix-Skizze:** `if self.status == "closed": return False` (und `summary` nur setzen, wenn nicht
leer), Rückgabewert im Tool auswerten und „bereits geschlossen" melden.

---

## A22 · persistence.py:59-65 — `delete_session` ohne Aufrufer, aber ungeschützt · P3

**Beleg** `grep -rn "delete_session" --include=*.py` → nur `bughunt_core.py:44` (Re-Export),
`tests/…`. Kein Tool nutzt sie. Sie löscht aber `SESSIONS_DIR / f"{session_id}.json"` ohne jede
Prüfung (siehe A3: Repro hat eine Datei außerhalb des Stores gelöscht).

**Wirkung:** Heute kein Angriffsweg, morgen einer — sobald jemand ein `bug_hunt_delete`-Tool
nachrüstet (naheliegend, die Funktion ist da und exportiert), ist die Traversal-Lücke sofort
produktiv. Toter, aber scharfer Code.

**Fix-Skizze:** Entweder ID-Validierung wie in A3 ergänzen oder die Funktion entfernen, bis ein
Tool sie braucht. Zusätzlich `path.resolve().parent == SESSIONS_DIR.resolve()` prüfen.

---

## Nicht bestätigt

- **„`list_sessions` wirft bei kaputter JSON-Datei eine Exception"** — widerlegt. Der `except
  Exception` in persistence.py:84 fängt alles und macht `continue`. Reproduziert: 12 saubere +
  1 kaputte Datei → 12 Einträge, keine Exception. Der eigentliche Fehler ist das stille
  Überspringen (A6), nicht ein Crash.
- **„`save_session` hinterlässt eine halbe Datei"** — bestätigt, aber nicht als Vermutung,
  sondern als Repro (A1). Steht deshalb oben, nicht hier.
- **„Dedupe-Schlüssel ist zu schwach, verschiedene Findings verschwinden"** — widerlegt. Der Key
  enthält `file`, `line`, `pattern_id` **und** den normalisierten Titel (`_title_key`,
  model.py:51-53/146-155); der Docstring nennt den behobenen Vorfall 66223f0b. Ohne `file` und
  `pattern_id` (`has_id_fields` False) wird gar nicht dedupliziert — bewusst.
- **„uuid4()[:8] kollidiert und überschreibt ein fremdes Finding"** — widerlegt. model.py:160-163
  prüft `taken` und zieht eine neue ID, bis sie frei ist.
- **„`get_findings` stürzt bei unbekannter Severity ab"** — widerlegt.
  `SEVERITY_ORDER.get(x.get("severity","P3"), 5)` (model.py:189) sortiert Unbekanntes ans Ende,
  kein `KeyError`. Die Folge ist nur die falsche Zählung (A18).
- **„`_atomic_write_json` schützt den Session-Store"** — widerlegt. Der Helfer existiert und ist
  getestet (tests/test_bughunt/test_persistence.py:70-96), wird von `save_session` aber nicht
  aufgerufen (A1). Die Testabdeckung erzeugt hier ein falsches Sicherheitsgefühl: 2859 Tests,
  aber kein einziger prüft Atomarität oder Nebenläufigkeit von `save_session`.

## Repro-Anhang

Alle Skripte lagen unter `~/.hermes/cache/scratch/store_probe/probe{1,2,3,4,5}.py`, aufgerufen mit:

```bash
env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python probeN.py
```

Jedes Skript setzt `SCOUT_DATA_DIR` auf ein Wegwerf-Verzeichnis und importiert über
`sys.path.insert(0, "/home/jo/.hermes/plugins")` → `scout.bughunt.core.{model,persistence,patterns}`.
Der echte Store (12 Dateien) wurde nur lesend für die `list_sessions`-Messung benutzt
(412 KiB in 5,0 ms — Performance ist bei dieser Größe kein Problem, siehe A8 für das Wachstum).
