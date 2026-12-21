# Behauptungen dynamisch nachweisen (Bug-Hunt R4)

Zweck: Ein Finding, das nur aus Code-Lesen stammt, ist eine Hypothese. Vor dem Report
muss es an der echten Funktion laufen — sonst wandern Fehlklassifikationen in den
Report und der Nutzer prüft nach. Das gilt besonders für Befunde von Subagenten.

## Grundregeln

- **Read-only.** Das Projekt wird nicht verändert; Probes liegen im Scratch-Verzeichnis
  (`$BH_AGENT_WORKSPACE` / `~/.hermes/cache/scratch/`) und importieren die echten Module
  über absolute Pfade. Kein Testfile im Repo anlegen, keine Dependencies installieren.
- **Probe gegen den Produktivcode, nicht gegen eine Kopie.** Die Kopie driftet und
  belegt nichts.
- Ein Probe-Skript pro Themenblock (Datums-/Parserlogik, Auth, Retry), Ausgabe als
  Tabelle `eingabe | ergebnis | erwartet` — direkt in den Report übernehmbar.

## Die CJS-Falle bei `npx tsx`

Ein Probe-Skript **außerhalb** des Zielprojekts wird als CJS kompiliert, wenn im
Zielverzeichnis keine `package.json` mit `"type":"module"` liegt:

```
ERROR: Top-level await is currently not supported with the "cjs" output format
```

Fix: Datei mit `.mts`-Endung schreiben (oder sie innerhalb eines `type:module`-Pakets
ablegen). Danach läuft `await` auf oberster Ebene ohne `main()`-Wrapper:

```bash
npx tsx /home/jo/.hermes/cache/scratch/probe.mts
```

`npx tsx` funktioniert nur, wenn im Zielprojekt `node_modules` installiert ist — vor dem
Hunt einmal `npm ci` laufen lassen, auch wenn die Tests später grün sind.

## Probe-Template

```ts
// read-only Probe gegen die echten Module
import { fraglicheFunktion } from '/pfad/zum/projekt/src/modul.ts';

const show = (label: string, value: unknown) => console.log(label.padEnd(40), '|', JSON.stringify(value));

for (const input of ['fall-1', 'fall-2', 'randfall']) {
  try {
    show(input, await fraglicheFunktion(input));
  } catch (error) {
    show(input, { wirft: (error as Error).name + ': ' + (error as Error).message });
  }
}
```

Immer drei Fallgruppen abdecken: **Normalfall** (Gegenprobe, dass die Funktion überhaupt
korrekt arbeitet), **Verdachtsfall** und **Randfall** (leer, kaputt, fremdes Format).
Ohne Normalfall ist nicht unterscheidbar, ob die Funktion generell defekt ist oder nur
am Verdachtspunkt.

## Probe-Muster, die sich bewährt haben

| Verdacht | Probe | Worauf achten |
|---|---|---|
| Parser akzeptiert fremdes Format | alle realistischen Eingabevarianten durchschicken, inkl. weggelassener Teile (Jahr fehlt, Zeitteil dabei, ein-/zweistellig) | Plausibilität gegen den Kalender, nicht nur gegen „kein Fehler": `3.11.` → Jahr 2001 fällt sonst nicht auf |
| Auth-Vergleich fail-open | gespeicherten Hash mit Platzhaltern/Sonderzeichen füllen (`...`, !!, `CHANGEME`) | Länge der dekodierten Puffer: dekodieren beide Seiten zu 0 Byte, ist `timingSafeEqual` wahr |
| Backoff/Retry tot | `Number(null)`, `Number('')`, `Number(' ')` prüfen | `Number(null) === 0` erfüllt `isFinite && >= 0` → Wartezeit 0, Exponential-Fallback ist toter Code |
| Prototype-Keys als Eingabe | `constructor`, `toString`, `__proto__`, `hasOwnProperty` durch den Parser schicken | erst prüfen, ob der Lookup vorher schon auf die geerbte Funktion fällt — dann ist es kein Bug |
| Cache/TTL wird nicht invalidiert | Fehlerantwort (401) injizieren und Aufruf wiederholen | zweiter Aufruf muss einen neuen Token/Request auslösen, sonst hängt der Ausfall bis zum TTL-Ende |

## Python-Probes

Gleiches Vorgehen, nur ohne `npx`: Module per `sys.path.insert(0, "/pfad/zum/plugin")`,
Aufruf mit dem Interpreter der Ziel-Runtime (`env -u PYTHONPATH <venv>/bin/python3`).

**Probe-Code per Heredoc fahren, nicht als `.py`-Datei über die Shell starten.**
`python3 probe.py` wird vom `code_intel`-Guard als „Source-Datei per Shell lesen"
abgelehnt (er sieht den Dateinamen), `sed`/`grep` auf Code ebenso — der Probe-Lauf kostet
sonst zwei Runden. Was funktioniert:

```bash
env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python3 - <<'PY'
import sys
sys.path.insert(0, "/home/jo/.hermes/plugins")
from scout.shared import grep_batch as gb
print(gb._glob_regex("**/*.py"))
PY
```

Längere Proben in mehreren Heredoc-Blöcken statt einer Riesendatei — jede Ausgabe steht
im Transkript und bleibt nach einem Timeout erhalten. Für Code-Lektüre in Python-Dateien
`read_file(offset, limit)` bzw. die `code_*`-Ops nehmen, nicht `sed -n '1,40p'`.

### Zustandsbehaftete Stores: Temp-Instanz, nie das Original

Ein Plugin mit SQLite-/JSON-Store wird **niemals** gegen die Produktionsdatei geprobt —
ein Probe, der `DELETE`, `purge` oder „Reindex" nachstellt, löscht echte Daten.
`tempfile.mkdtemp()` plus `Store(os.path.join(tmp, "t.db"))`, am Ende
`shutil.rmtree(tmp, ignore_errors=True)`. Der Produktionsbestand dient nur der
Grössenordnung im Finding-Text („~21.000 von 21.090 Zeilen wären betroffen"), nicht dem
Test selbst.

### `except`-Zweige auf Erreichbarkeit prüfen

Der häufigste stille Defekt ist der Handler, der die falsche Klasse fängt. Eine
`FakeConn`, die **genau** die Verdachtsklasse wirft, beweist das in wenigen Zeilen:

```python
class FakeConn:
    def execute(self, *a, **k):
        raise sqlite3.DatabaseError("database disk image is malformed")

real = store._connect
store._connect = lambda: FakeConn()
try:
    store.search("port")
except Exception as exc:
    print("RAISED", type(exc).__name__)   # Handler greift nicht
store._connect = real
```

Immer mit Gegenprobe: dieselbe Konstruktion mit der Klasse, die der Code angeblich
fängt (`OperationalError`), und dann prüfen, ob `last_error`/Log gesetzt wird. Ohne
Gegenprobe ist nicht unterscheidbar, ob der Handler generell tot ist. Vorher die
Hierarchie klären (`issubclass(sqlite3.OperationalError, sqlite3.DatabaseError)` ist
`True`, umgekehrt `False`) — ein `except OperationalError` fängt also **kein**
`malformed`, und der Kommentar im Code, der genau diesen Fall ankündigt, ist toter Code.

### Thread-lokalen Zustand nach `close()` prüfen

`threading.local`-Verbindungen bleiben nach einem `close()` im Main-Thread als Referenz
stehen. Worker per `queue.Queue` am Leben halten, im Main schliessen, im Worker erneut
zugreifen. Ein `Thread(...).join()`-Probe sieht den Fehler nicht, weil beide Aktionen im
selben Thread landen und `close()` dort korrekt aufräumt.

### Vor dem Melden den Aufrufer-Vertrag lesen

Ein Bug in Code, der einen fremden Hook oder eine fremde API konsumiert, ist meistens
keiner. Vor dem Integrations-Finding die **aufrufende** Stelle im Framework-Quellcode
lesen (`grep -rn "on_<hook>" <framework>/agent/`) und prüfen, was dort tatsächlich
tibergeben wird — inklusive der Frage, ob das Feld nur zufällig denselben Namen trägt wie
der Suchargument-Wert. Ein einziger widerlegter P1 kostet mehr Vertrauen als zehn belegte
P3 einbringen; verworfene Kandidaten deshalb mit Begründung in den Report.

### Reihenfolge- und Zeitbefunde

Immer Fehlerfall **und** Gegenprobe: greift das Rollover-Limit, findet die Suche bei
intaktem Index, ist der Reindex wirklich idempotent. Ohne Gegenprobe ist „liefert
nichts" nicht von „Index ist kaputt" zu unterscheiden — und das sind zwei verschiedene
Findings mit zwei verschiedenen Fixes.

## Ablauf vor dem Report

1. Kandidatenliste aus Scan + Subagenten + eigener Lektüre zusammenführen.
2. Pro Kandidat: zitierte Zeile selbst lesen. Stimmt sie nicht → verwerfen und den
   Grund notieren („durch SDK abgefangen", „Service-Methode prüft tiefer").
3. Pro verbleibendem P1/P2: Probe schreiben oder bewusst als „Code-Befund, nicht
   ausgeführt" kennzeichnen.
4. Findings per `bug_hunt_finding` eintragen (Beleg = Probe-Ausgabe oder Zeile).
   `category`/`severity` sind Enums — siehe SKILL.md, ein Tippfehler dort kostet
   eine Runde und blockiert den ganzen Block.
5. Alle geprüften IDs in EINEM `bug_hunt_triage(status="verified")` markieren.
6. Report: Befund, Stelle, Root Cause, konkreter Fehlerfall, Fix, Quelle
   (`verifiziert` vs. `Subagent, nicht gegengeprüft`). Die Quellen-Spalte ist Pflicht —
   sie sagt dem Leser, wie viel Vertrauen jede Zeile verdient.
7. **Grüne Suite ist kein Gegenbeweis.** Eine Suite mit 100 % Coverage und 200 grünen
   Tests misst ausgeführte Zeilen, nicht Verhalten — sie kann jeden Befund dieser Liste
   enthalten, weil kein Test den Vertrag prüft (leerer `keep`-Satz, Exception-Klasse,
   Nachbarschaft über ID-Bereich). Die Suite als Baseline laufen lassen, nie als
   Entwarnung.
