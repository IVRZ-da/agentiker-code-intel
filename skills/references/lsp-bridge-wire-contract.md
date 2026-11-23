# LSP-Bridge: Wire-Vertrag, Threading und Test-Gerüst

Gilt fuer `lsp/bridge/server.py` (Klasse `LSPBridge`). Die vier Regeln unten waren
der Grund, warum die Bridge in Runde 5 als „LSP server unavailable" auffiel,
ohne dass eine Exception oder ein Logeintrag existierte.

## 1. Dispatch: drei Faelle, strikt getrennt

JSON-RPC ueber eine duplex-Leitung hat drei Nachrichtenformen, die sich nur an
zwei Feldern unterscheiden. `"id" in msg` ist **kein** Merkmal fuer „das ist eine
Antwort" — ein Server darf jederzeit selbst eine Anfrage mit derselben id senden
(pyright tut das bei `initialize` mit id=1).

| `method` | `id` | Form | Reaktion |
|---|---|---|---|
| fehlt | vorhanden | Response auf eigenen Request | Waiter wecken, `_responses[id]` setzen |
| vorhanden | vorhanden | **Request des Servers** | sofort beantworten |
| vorhanden | fehlt | Notification | Handler bzw. ignorieren |

Folgen der Verwechslung: der Waiter bekommt `result=None` (Aufrufer denkt „Server
hat nichts geliefert") **und** der Server wartet auf eine Antwort, die nie kommt.

## 2. Server-Anfragen beantworten

`workspace/configuration` kommt direkt nach `initialize`; ohne Antwort blockiert
der Server seinen eigenen Init. Antworten je Methode:

| Methode | result |
|---|---|
| `workspace/configuration` | `[None] * len(params.items)` |
| `workspace/workspaceFolders` | `[]` |
| `workspace/applyEdit` | `{"applied": False}` (wir editieren selbst) |
| `client/registerCapability`, `client/unregisterCapability` | `None` |
| `window/workDoneProgress/create`, `window/showMessageRequest` | `None` |
| unbekannt | `None` + `logger.debug` |

Handler-Ausnahmen mit `except Exception` abfangen: ein Fehler im Handler darf den
Reader-Thread nicht beenden.

## 3. Writes laufen ueber Queue + eigenen Thread

`stdin.write` + `flush` koennen beliebig blockieren (Pipe voll bei grossem
`didOpen`, Server liest nicht). Unter `_lock` ist das ein Dauerhaengen: `shutdown()`
und jeder Request-Timeout warten auf dasselbe Lock.

- `_write_queue = queue.Queue(maxsize=64)`, `_writer_loop` als daemon-Thread,
  `_write_message` legt nur den fertigen Frame ab (`put(timeout=10)` → bei voller
  Queue `RuntimeError`, nie blockieren).
- `_lock` schuetzt ausschliesslich Zustand (`_pending`, `_responses`, `_process`).
- Vor dem Einreihen pruefen: `proc is None or proc.stdin is None` →
  `RuntimeError("LSP process not running")`. Ohne diesen Vorab-Check wandert ein
  toter Prozess in einen 15-s-Request-Timeout statt sofort zu scheitern.

Testbare Zusicherung: waehrend der Writer blockiert, muss
`bridge._lock.acquire(timeout=2)` **gelingen**.

## 4. Reader-Tod muss den Prozess beenden

Das `finally` des Readers setzt `_alive = False` und weckt Waiter — das reicht
nicht. Ohne `_reap_process()` (terminate, `wait(3)`, dann kill, `_process = None`)
ueberschreibt der naechste Start `_process`, der alte Server laeuft als Waise und
ist selbst fuer den Stop-Pfad unerreichbar.

**Reihenfolge im Stop-Pfad:** `_alive` erst **nach** dem
`shutdown`/`exit`-Handshake loeschen. Wird es vorher geloescht, beendet der Reader
seine Schleife sofort, die Antwort kommt nie an und jeder Stopp kostet den vollen
Handshake-Timeout (5 s) — ein Fehler, der wie „langsamer Server" aussieht.

## Test-Gerüst: Fake-Server statt Mocks

`tests/fixtures/fake_lsp.py` mit Modus-Argument deckt alle drei Faelle ab:

| Modus | Verhalten | Wofuer |
|---|---|---|
| `quiet` | liest stdin nicht, antwortet nie | Write-Queue, Lock-Freiheit |
| `badheader` | schreibt `Content-Length: kaputt` | Reader-Tod, Reap |
| `wellbehaved` | fragt `workspace/configuration` mit id=1, wartet auf Antwort, dann `initialize`-Result | Dispatch-Trennung end-to-end |

Bridge ohne `_start_and_init` aufsetzen (kein Handshake, kein Auto-Install):

```python
bridge = LSPBridge(command=sys.executable, args=[str(FIXTURE), "badheader"],
                   root_uri=str(tmp_path), language_id="python")
bridge._process = subprocess.Popen([...], stdin=PIPE, stdout=PIPE, stderr=DEVNULL)
bridge._alive = True
threading.Thread(target=bridge._read_loop, daemon=True).start()
```

## Gegenprobe ist Pflicht

Ein Regressionstest gegen asynchronen/blockierenden Code ist nur dann ein Beweis,
wenn er gegen den alten Code **rot** ist. Zwei billige Gegenproben:

1. **Alten Pfad nachbauen** statt auschecken — der alte Schreibpfad in 12 Zeilen
   (`with lock: stdin.write(frame)`) gegen den `quiet`-Server, dann
   `lock.acquire(timeout=1.5)`; `False` = Deadlock reproduziert, `True` = Test
   prueft nichts.
2. **Alte Zusicherung invertieren** — der neue Test verlangt `acquire() == True`,
   der alte Code liefert `False`. Genau diese eine Zeile unterscheidet Fix von
   Schein-Fix.
