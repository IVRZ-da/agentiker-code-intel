# Bughunt Runde 12 — Grenzfall-Proben (t3)

Datum: 2026-12-02
Skript: `/home/jo/.hermes/cache/scratch/r12_grenz.py` (42 Proben) plus
Nachproben `r12_probe5.py` bis `r12_probe9.py`. Alle im Frischprozess
(hermes-agent/venv, build_catalog + Registry-Mock + dispatch).

## Bilanz

**42 Proben, 0 Exceptions nach außen.** Kein Traceback erreicht den Aufrufer,
jede Antwort ist ein Fehler- oder Erfolgs-Envelope. Die Härtung der letzten
Runden wirkt.

Daraus fünf echte Befunde. Was ausdrücklich **kein** Befund ist, steht unten
unter „abgehakt", damit es in Runde 13 nicht erneut geprüft wird.

## Befunde

### PROBE 8-10: `max_results=0/-1` – kein Befund

`max_results=0` und `-1` liefern alle Symbole. Das ist dokumentiert
(„use 0 for unlimited") und in `symbols_extractor.py:394` explizit als
`max_results > 0` implementiert. 999999 wird vom Output-Cap auf 35 gekürzt und
mit `truncated` markiert. Korrekt.

### PROBE 26/27 + `kind`: Enum wird nicht durchgesetzt (P3)

Das Namespace-Schema deklariert für `code_search` `kind` mit 12 Enum-Werten.
Ein unbekannter Wert wird nicht abgewiesen:

```
kind=quatsch    -> status=ok, symbol_count=0,
                   message="No symbols found. File may be empty or language not supported."
kind="Funktion" -> status=ok, symbol_count=0  (gleiche Meldung)
kind="function "-> status=ok, symbol_count=0  (Leerzeichen am Ende)
```

Die Datei hat 117 Symbole. Der Aufrufer bekommt also nicht „kind ist falsch",
sondern die **falsche Diagnose**, die Datei sei leer. Genau die Klasse, die
Runden 8-11 abräumen sollte: still ok plus inhaltlich falsche Aussage.
Betroffen sind alle 16 Enum-Felder der sieben Schemas — keines wird beim
Dispatch geprüft, nur `op` (per `if op not in ops`).

### PROBE 28/29: Python-Interna im Fehlertext (P3)

```
max_results="viele" -> "op 'symbols' failed: '>' not supported between
                        instances of 'str' and 'int'"
path={"a": 1}       -> "op 'overview' failed: argument should be a str or an
                        os.PathLike object where __fspath__ returns a str, not 'dict'"
depth="tief"        -> status=partial, kein Fehler, depth still ignoriert
```

Die Meldungen stammen aus `except Exception as exc` im Dispatcher
(`namespaces.py:652`) und werden unverändert nach außen gereicht. Ein Agent kann
damit nichts anfangen; erwartbar wäre „max_results muss eine ganze Zahl sein".

### PROBE 14-17: negative Zahlen (P4)

`git_blame limit=-1` und `line=-3` liefern das **ganze** File (33 Einträge,
status=partial), `line=0` ebenso. `line=0` ist dokumentiert („returns blame for
the entire file"), negative Werte sind undefiniert und werden still zu „alles".
Kein Schaden, aber auch keine Rückmeldung.

### PROBE 20: widersprüchliche Pflichtfeld-Meldung (P4)

`path=""` ->
`code_search: op 'overview' requires path (got: path)`

Der Parameter ist als fehlend gemeldet und gleichzeitig als übergeben gelistet.
Ursache: `required`-Prüfung gegen `(None, "")`, `got` listet die Schlüssel des
Payloads. Textlich verwirrend, funktional korrekt.

## Zwei Befunde aus gezielten Nachproben

### R12-01 (P2): `dependency_graph` bricht den JSON-Vertrag im Default-Pfad

`tools/graph_analysis.py:188` setzt `format: str = "mermaid"`. Der Dispatcher
lässt `format` bei diesem Op absichtlich stehen (R10-13: eine Op, die `format`
selbst deklariert, gewinnt gegen den Ausgabe-Modus). Folge im Default:

```
code_graph op=dependency_graph path=<dir>
-> 'graph LR\n    __init__.py --> query.py\n    __init__.py --> migration.py\n…'
   (2133 Bytes, kein JSON, kein status-Feld)
```

Mit `format="json"` kommt ein vollständiger Envelope (status=partial, keys
`direction, edges, files, mermaid, module_level, path, status, truncated`).
`format="tree"` liefert wieder Rohtext.

Jeder andere Op der sieben Tools liefert JSON mit `status`. Der Agent, der
`status` prüft, sieht hier `None` und kann die Antwort nicht parsen — obwohl er
den Ausgabe-Modus nie abgeschaltet hat. `_ensure_status()` greift nicht, weil es
nur JSON anfasst.

### R12-02 (P2): `symbol` funktioniert bei den wichtigsten Graph-Ops nicht

Die Tool-Beschreibung von `code_graph` sagt: *„symbol: File path or symbol name
for callers/callees queries."* Die Praxis:

| Op | `symbol` + Projektpfad | `path` + `line` |
|---|---|---|
| callers | **error** `requires line (got: path, symbol; unbekannt: symbol)` | ok, n=1 |
| callees | **error** dito | ok, n=5 |
| blast_radius | **error** dito | ok |
| call_hierarchy | **error** `Not a file: <verzeichnis>` | ok |
| diagram_symbol | **error** `Could not detect language for: <verzeichnis>` | ok |
| impact | **ok** | ok |

Zwei verschiedene Ursachen:

1. `callers`, `callees`, `blast_radius` haben in `tools/op_meta.py` weiterhin
   `required: (path, line)` und kein `symbol` — der Dispatcher bricht ab, bevor
   irgendein Handler läuft.
2. `call_hierarchy` und `diagram_symbol` nehmen `symbol` an und rufen
   `resolve_symbol_position()` (`symbols_extractor.py:309`), das aber als erstes
   `if not target.is_file(): return "Not a file"` prüft. Mit einem
   Projektverzeichnis — dem normalen `path` dieser Ops — scheitert die Auflösung
   zwangsläufig.

R10-C7 hat `line` bei diesen drei Ops optional gemacht und `resolve_symbol_position`
eingeführt, aber nur den Datei-Pfad getestet. `impact` ist der einzige Op, der
symbolbasiert mit Projektpfad arbeitet — genau der Weg, den die Beschreibung
für alle verspricht.

## Abgehakt (kein Befund, nicht erneut prüfen)

| Probe | Ergebnis | Warum ok |
|---|---|---|
| leere Datei (overview/symbols/diagnostics) | ok | kein Fehler, kein Raten |
| binäre Datei | ok + „Unsupported language" | klare Meldung |
| latin-1-Datei | ok, 312 B | Lesepfad robust |
| Datei ohne Endung | error + Liste der Endungen | klare Meldung |
| Symlink auf Verzeichnis | error „Not inside a git repository" | korrekt |
| `path` nicht vorhanden / relativ | error „Path not found" | korrekt |
| `path="~"` | partial, 7.5 KB | Home wird expandiert |
| 2000 Funktionen (grosse Datei) | partial + truncated | Cap greift |
| `depth=0/-5/99` | partial, unterschiedliche Bytes | wirkt, keine Validierung nötig |
| `batch` ohne ops / verschachtelt / ohne op-key | error bzw. Fehler je Eintrag | korrekt |
| `batch` mit 12 Einträgen | partial + „only first 10 ops executed" | Grenze greift und wird gemeldet |
| `format=panel` | Nicht-JSON-Text | ausdrücklich angefordert |
| `format=quatsch` | partial, JSON | unbekannter Modus fällt auf Default zurück |
| `op` unbekannt/fehlt | error + Liste der Ops | korrekt |
| unbekanntes Feld | partial + `ignored_fields` | korrekt gemeldet |

## Fazit

Die Robustheit gegen kaputte Eingaben ist hoch: 42 Grenzfälle ohne einen einzigen
durchgereichten Traceback. Die zwei P2 liegen nicht in der Fehlerbehandlung,
sondern im **Vertrag**: ein Op liefert kein JSON, und die symbolbasierte
Graph-Abfrage — der Kernnutzen von `code_graph` — funktioniert bei fünf von
sechs Ops nicht wie beworben.
