# Runde 7 — Cache/Persistenz/Races

Stand: 2026-11-25, Version 0.6.49. Alle Belege wurden mit
`PYTHONPATH=/home/jo/.hermes/plugins /home/jo/.hermes/hermes-agent/venv/bin/python3`
und eigenem `HERMES_HOME` unter `/tmp` erzeugt; Probes liegen in `/tmp/r7probe/`.
Runde-6-Themen (Output-Mode-Leck, ContextVar-Reset, Pool-Lock, LSP-Generationen,
`cleanup_stale_bridges`, didChange) sind hier nicht erneut aufgeführt.

## K1 — SQLite-Wissensgraph wird nie ungültig: neue Dateien unsichtbar, gelöschte Dateien bleiben — VERIFIZIERT (P1)
Datei: `_import_graph.py:433` (`for_project`), `_import_graph.py:464` (`_check_stale`),
`tools/knowledge_graph.py:173` (`code_graph_query` lädt ohne Frischeprüfung)
Beleg: `probe_a3.py` gegen ein Projekt mit `a.py,b.py` → neues `new.py` angelegt:
```
1) files indexed: 2
2) after adding new.py, for_project(force=False) files: 2 | on disk: ['a.py','b.py','new.py']
3) load() (what code_graph_query uses) files: 2  new.py present: False
4) after deleting a.py: stale? True   db still holds a.py row: True   next call stale again? True
```
Folge: `_check_stale` iteriert **nur die Zeilen der DB** (`SELECT node, mtime … WHERE project=?`),
fragt nie das Dateisystem nach neuen Dateien. Ein neuer Importeur (oder ein neuer Zyklus)
erscheint deshalb nie im Graphen — `code_index` meldet weiter `files_indexed=2`, `rescan: false`.
`code_graph_query` ruft `ImportGraph.load()` **ohne** `_check_stale` auf, liefert also auch nach
Änderungen/`git checkout` den Stand vom letzten Persist. Umgekehrt löscht `persist()`
(`_import_graph.py:327`) keine verschwundenen Knoten (`INSERT OR REPLACE`, kein `DELETE`):
die Zeile der gelöschten `a.py` bleibt, `_check_stale` findet sie bei **jedem** Aufruf erneut
(`fpath.exists()` false) → jeder `code_index` scannt das ganze Projekt neu, und `code_graph_query`
listet die gelöschte Datei als „caller" weiter. Zusatz: `_check_stale` vergleicht mit `>`
(`_import_graph.py:485`) — eine Datei, deren mtime zurückgesetzt wurde (`tar -x`, `rsync -a`,
`cp -a`), gilt nie als geändert.
Fix: `_check_stale` über eine Signatur der **kompletten** Kandidatenliste (Pfad, mtime, Größe)
prüfen, wie es `_dir_signature()` in `tools/symbols_extractor.py:275` bereits macht; in `persist()`
Zeilen des Projekts löschen, die nicht mehr in `_graph` stehen (`DELETE … WHERE project=? AND node
NOT IN (…)`, eine Transaktion); `code_graph_query` auf `for_project()` umstellen statt `load()`.

## K2 — `graph.db` wird nach dem Projekt-BASENAME benannt, wächst unbegrenzt, mischt Projekte — VERIFIZIERT (P2)
Datei: `tools/knowledge_graph.py:95` (`_default_cache_path` → `Path(project_root).name`)
Beleg: Produktionsverzeichnis nach 5 Tagen:
```
$ ls /home/jo/.hermes/plugin-data/agentiker-code-intel/code_graph | wc -l   → 68
$ du -sh …/code_graph                                                       → 2,0M
$ ls tmp*.db | wc -l                                                        → 67   (kein einziger Prune)
```
und `src.db` (Projektname „src") enthält Zeilen aus **hunderten** verschiedenen
pytest-Temp-Pfaden (Auszug):
```
project=/home/jo/.hermes/cache/scratch/pytest-of-jo/pytest-0/popen-gw3/test_callers_query0/src  2
project=/home/jo/.hermes/cache/scratch/pytest-of-jo/pytest-10/popen-gw1/test_summary_query0/src  2
… 612 distinct nodes, 434 KB
```
Folge: Jeder episodische Pfad (tmpdir, Worktree, CI-Checkout, jeder zweite Klon namens `src`)
erzeugt eine eigene, nie gelöschte DB; Projekte mit gleichem Basename teilen sich eine Datei.
Es gibt keinen Eviction-/Prune-Pfad — weder LRU noch Altersgrenze. Zweit-Effekt: `node` ist
`UNIQUE` über alle Projekte einer Datei, `INSERT OR REPLACE` schreibt bei einem gemeinsam
genutzten absoluten Pfad (Symlink-ins-andere-Projekt, verschobenes Repo) die `project`-Spalte um
→ der erste Projekt-Key verliert die Zeile, `load()` liefert einen still unvollständigen Graphen
(VERDACHT, nicht provoziert — dazu bräuchte es zwei Projekt-Wurzeln mit gleichem Basename und
einem geteilten absoluten Knoten).
Fix: Dateiname aus `sha256(str(project.resolve()))[:12]` (wie `_project_cache_path`) plus
`<basename>` nur als Präfix für Lesbarkeit; beim Öffnen Zeilen mit `project != key` ignorieren
ist schon so — zusätzlich einen Prune beim Start (älter als N Tage) oder `VACUUM`+`DELETE`
verwaister Projekt-Keys.

## K3 — `_SYMBOL_CACHE` ist ein ungelocktes Modul-Global; `_invalidate_cache` wirft nach erfolgreichem Schreiben — VERIFIZIERT (P1)
Datei: `tools/cache.py:204` (`_invalidate_cache`, iteriert `_SYMBOL_CACHE`), `tools/cache.py:187`
(`_set_cache`, `popitem`), Aufrufstelle `tools/ast_edit_tools/replace_body.py:135-138`
Beleg: 6 Writer-Threads + 1 Invalidate-Thread (`probe_c.py`):
```
errors: [('invalidate', 'RuntimeError', 'OrderedDict mutated during iteration')]
```
und der Fehler schlägt nach dem Write durch (`probe_i.py`, `_invalidate_cache` durch werfende
Variante ersetzt):
```
Tool wirft: RuntimeError OrderedDict mutated during iteration
Datei geändert trotz Fehler: True | .bak noch da: False | Zeile 2 im File:     return 99
```
Folge: Im Gateway laufen mehrere Sessions im **selben** Prozess; endet eine Session, ruft
`_on_session_end` (`__init__.py:134`) `clear_symbol_cache()` — das ist kein exotischer Race,
sondern der Normalfall. Trifft er `_invalidate_cache` (nach `code_replace_body`/`insert_*`/
`move`/`safe_delete`), fliegt der Tool-Aufruf mit einem Traceback aus dem Handler, **obwohl die
Datei schon geschrieben und das `.bak` schon gelöscht ist**. Der Agent sieht „Fehler" und
wiederholt den Edit → bei `insert_before`/`insert_after` steht der Block danach doppelt in der
Datei (`replace_body` ist idempotent, `insert` nicht). Zweite Manifestation derselben Ursache:
`if cache_key in _SYMBOL_CACHE: symbols = _SYMBOL_CACHE[cache_key]`
(`tools/symbols.py:214`, `tools/symbols_extractor.py:256`) — zwischen Test und Index-Zugriff kann
`popitem(last=False)` den Schlüssel entfernen → `KeyError` (VERDACHT: in 200k Runden nicht
provoziert, Fenster ist wenige Bytecode-Schritte).
Fix: ein `threading.RLock` um **alle** Zugriffe auf `_SYMBOL_CACHE` (Get, Set, Popitem, Clear,
Iteration) oder `_invalidate_cache` über `list(_SYMBOL_CACHE.items())` unter demselben Lock
abarbeiten; `_invalidate_cache` im Edit-Pfad in `try/except Exception` kapseln, damit ein
Cache-Fehler nie einen bereits angewendeten Schreibvorgang als Fehlschlag meldet.

## K4 — Symbol-Cache-Key ist Pfad + mtime, ohne Größe/Inhalt: gleiche mtime ⇒ alte Symbole — VERIFIZIERT (P2)
Datei: `tools/symbols_extractor.py:254` (`cache_key = f"{str(target)}|{mtime}|…"`), analog
`tools/symbols.py:212`; Verzeichnis-Variante `_dir_signature()` (`tools/symbols_extractor.py:275`)
Beleg: Inhalt geändert, Größe und mtime identisch (`probe_b.py`):
```
1st: ['alpha']
content now: def bravo(): | size same: True | mtime same: True
2nd (cache key path|mtime|...): ['alpha'] <-- stale
```
Folge: Der Cache trifft ausschließlich über `st_mtime` — Inhalt und Größe werden nicht geprüft.
Realistische Auslöser: Dateisysteme mit 1-s-mtime-Granularität (NFS/CIFS, ext3, einige
FUSE-/9p-/Container-Mounts) — zwei Writes in derselben Sekunde kollidieren; Werkzeuge, die
Zeitstempel bewahren (`rsync -t`, `cp -p`, `tar -x`, `docker cp`): der neue Inhalt erbt die alte
mtime. Dann liefert `code_search op=symbols|overview|capsule` und `_dir_signature` weiter die
alten Symbole — der Agent editiert gegen ein Symbol, das nicht mehr existiert. Dieselbe
Schwäche trifft den persistenten Cache (K6), weil dort derselbe Key-String gespeichert wird.
Fix: Key um `st_size` **und** einen Inhalts-Hash ergänzen (`blake2b(source, digest_size=8)`);
für die Verzeichnis-Signatur reicht `(path, mtime_ns, size)`, weil dort ohnehin alle Dateien
stat't werden.

## K5 — `persist_symbol_cache` schreibt nicht atomar; ein Abbruch hinterlässt eine kaputte Datei, `load` verwirft sie still — VERIFIZIERT (P2)
Datei: `tools/cache.py:153` (`with open(path, "w") as f: json.dump(data, f)`), `tools/cache.py:162`
(`load_symbol_cache`, `except Exception → return 0`)
Beleg: Writer mit 2000 Einträgen (1,9 MB) per `SIGKILL` mitten im `json.dump` (`probe_d.py`):
```
a) kill -9 mitten im json.dump: 734666 bytes, gültiges JSON: False JSONDecodeError
   load_symbol_cache() -> 0   (0 = kompletter Cache still verworfen)
   Datei bleibt korrupt liegen: True 734666 bytes, kein Repair/Backup
   vollständiger Lauf: entries=2000, Dateigröße=1945838 bytes
```
Folge: Kein `tmp`+`os.replace`, kein `fsync`, kein Backup. Bricht der Prozess während des
Schreibens ab (Gateway-Neustart, OOM, Timeout), liegt eine halbe Datei; der nächste Start lädt
0 Einträge, loggt eine WARNING und arbeitet ohne Cache weiter — der Verlust ist unsichtbar, weil
`load_symbol_cache()` jeden Fehler als „nichts da" behandelt. Bei 1,9 MB pro Schreibvorgang
(viele Einträge mit `include_body`) und einem per-Turn-Hook (siehe K6) ist das Fenster nicht
selten. Echte Nebenläufigkeit habe ich **nicht** reproduziert: 2 Prozesse bzw. 2 Threads
gleichzeitig, je 1500 Einträge, 10 Läufe → 0/10 korrupt (`probe_e.py`), weil `json.dump` die
Schreibphase in wenigen Millisekunden abschließt.
Fix: `tempfile.NamedTemporaryFile(dir=_PERSIST_DIR, delete=False)` + `json.dump` + `flush` +
`os.fsync` + `os.replace(tmp, path)`; beim Laden eine kaputte Datei nach `<name>.corrupt`
umbenennen statt sie liegen zu lassen.

## K6 — Persistenter Symbol-Cache hängt am CWD-Projekt, enthält aber Einträge aller Projekte — und existiert in Produktion nie — VERIFIZIERT (P2)
Datei: `tools/cache.py:122` (`_project_cache_path` → `_find_project_root()` ohne Argument),
`tools/cache.py:129` (`persist_symbol_cache` schreibt den **globalen** `_SYMBOL_CACHE`),
`tools/cache.py:162` (load prüft `project_root` bewusst nicht), `__init__.py:134`
Beleg (`probe_h.py`, CWD `/tmp/r7work`, Einträge für `/tmp/r7projA/app.py` und `/tmp/r7projB/other.py`):
```
cache keys (relativ, kein Projekt-Prefix): ['app.py|1.0|python|||False', 'other.py|1.0|python|||False']
persist schrieb 2 Einträge in EINE Datei für CWD-Root '/tmp/r7work'  (symidx_e53e4dc9fb4f.json)
load in CWD=/tmp/r7projA -> 0 Einträge (Datei für dieses Projekt existiert nicht)
```
Folge: Der Dateiname kommt aus dem **CWD** (bzw. `HERMES_PROJECT_ROOT`), der Inhalt aus dem
prozessweiten Cache aller Projekte; die Keys sind nackte relative Pfade ohne Projekt-Präfix.
Zwei Folgen: (a) Eine Session, die im Projekt startet, findet ihre eigene Datei nicht — die
Persistenz ist für genau den Fall wirkungslos, für den sie gebaut wurde; (b) eine Session, deren
CWD zufällig dem Datei-Root entspricht, erbt Einträge fremder Projekte, und weil der Key nur
`relativer Pfad|mtime|…` ist, liefert ein gleichnamiger Pfad in einem anderen Projekt mit
gleicher mtime (siehe K4) fremde Symbole. Zusätzlich: `_on_session_end` ist laut Host ein
**per-Turn**-Hook (`hermes_cli/hooks.py:124`, Payload enthält `turn_id`), d. h. bei wirkendem
Hook würde pro Turn die komplette 1,9-MB-Datei neu geschrieben **und** `clear_symbol_cache()`
den Cache aller anderen Sessions im Prozess leeren. Seit dem Umzug auf `plugin-data`
(`_paths.py`) ist jedoch gar keine Datei mehr entstanden:
```
$ ls /home/jo/.hermes/plugin-data/agentiker-code-intel/cache   → No such file or directory
$ find /home/jo/.hermes -name 'symidx_*.json'                  → nur <plugin>/.cache/*.json, letzte 18. Nov 18:24
$ grep "Restored .* symbol cache" agent.log agent.log.1        → nichts   (letzter Treffer: agent.log.2, 18.11.)
```
Das Verzeichnis wird von `persist_symbol_cache` als Erstes angelegt (`os.makedirs`), und
`load_symbol_cache` loggt bei Treffern INFO. Beides fehlt nach dem Umzug, obwohl das Gateway
alle paar Minuten neu startet — d. h. entweder feuert der per-Turn-Hook in der Gateway-Rolle
nicht, oder der Cache ist zum Turn-Ende leer (dann räumt `clear_symbol_cache()` ihn). Beides
macht die in `CODE_INDEX_SCHEMA`/Docstring versprochene Persistenz zu totem Gewicht
(VERDACHT für die Ursache, VERIFIZIERT für den Zustand: seit 18.11. keine Datei, keine
Restore-Zeile).
Fix: Dateiname aus dem Projekt-Root **der Einträge** bilden (Keys mit Root-Präfix oder pro Projekt
eine Datei schreiben), `project_root` beim Laden gegen den aktuellen Root validieren, und
`clear_symbol_cache()` aus dem per-Turn-Hook entfernen (nur persistieren, Speicher dem LRU
überlassen) — sonst ist der Prozess-Cache nach jedem Turn kalt.

## K7 — LSP-Response-Cache (5 s) hat keinen Invalidierungs-Hook; `_cache_invalidate_file` ist toter Code — VERIFIZIERT (P3)
Datei: `lsp/bridge/server.py:495-553` (`_response_cache`, `_CACHE_TTL=5.0`), `:545`
(`_cache_invalidate_file` — kein einziger Aufrufer), `:1438/:1514/:1560` (`_cache_get` vor dem Request)
Beleg: `grep -rn "_cache_invalidate_file" --include=*.py .` → nur die Definition; der Cache-Key
ist `method:file:line:character`, ohne mtime/Version, und wird vor dem `didChange`-Sync geprüft.
Folge: Nach `code_edit` (AST-Pfad, kein LSP-Notify) oder einem externen Write liefert
`code_lsp op=references|definition` bis zu 5 s lang das **Vorher**-Ergebnis. Genau die
Reihenfolge „umbenennen → sofort Referenzen prüfen" ist der Normalfall; der Agent editiert dann
Stellen, die es nicht mehr gibt (oder übersieht neue). Der didChange-Stempel aus Runde 6 schützt
nur den Dokument-Sync, nicht diesen Cache.
Fix: `_cache_invalidate_file(path)` in `apply_workspace_edit`, `code_rename` und im
`didChange`-Zweig aufrufen — oder den Cache-Key um `(mtime_ns, size)` erweitern, dann ist die
Invalidierung inhärent.

## K8 — `pre_llm_call`-Cache (120 s TTL, abs-Pfad-Key) wird bei Edits nicht invalidiert — VERIFIZIERT (P3)
Datei: `hooks.py:14-15` (TTL 120 s), `hooks.py:147-159` (Get/Set, `del` bei Ablauf)
Beleg: Code-Pfad: `_pre_llm_call_cache[abs_path] = (context, ts)`; es gibt keinen Aufruf, der
den Eintrag bei einer Dateiänderung entfernt (`grep -n "_pre_llm_call_cache" hooks.py` → nur
Get/Set/del-im-TTL-Zweig), und `_fetch_symbol_context` liefert genau den Text, der in den Prompt
geht.
Folge: Bis zu zwei Minuten nach einem Edit injiziert der Hook dem Modell die **alten** Symbole
und Diagnose-Zähler der Datei — der Agent sieht im Prompt eine Signatur, die nicht mehr existiert.
Der `del` bei TTL-Ablauf (`hooks.py:152`) ist zudem ungeschützt: zwei Threads, die denselben
abgelaufenen Eintrag sehen, löschen doppelt → `KeyError`; landet im `except` von
`_pre_llm_call_inject_context` (nur debug-Log), also folgenlos außer einem verlorenen Kontext.
Fix: Key um `(mtime_ns, size)` erweitern oder den Eintrag verwerfen, sobald `st_mtime` vom
gespeicherten Wert abweicht; `del` durch `pop(abs_path, None)` ersetzen.

## K9 — TOCTOU im Backup-Pfad: `is_symlink()` → `guard_write()` → `write_bytes()` auf denselben Pfad — VERDACHT (P3)
Datei: `tools/ast_edit_tools/_backup.py:36-42`
Beleg: Der Ablauf ist Prüfung-dann-Schreiben ohne `O_NOFOLLOW`/`O_EXCL`:
```
36: if backup.is_symlink(): return …
38: denied = guard_write(backup, verb="Backup")   # prüft realpath(JETZT)
42: backup.write_bytes(source_bytes)              # schreibt auf den PFAD, nicht auf den geprüften realpath
```
Ein Symlink, der zwischen 38 und 42 an `<target>.bak` angelegt wird, wird beim Schreiben befolgt;
der Write-Guard hat dann einen anderen Pfad geprüft als den, der geschrieben wird. Ich konnte das
Rennen in 30 s nicht gewinnen (Fenster liegt im Mikrosekundenbereich, `create_backup` läuft nur
bei echten Edits) — deshalb VERDACHT, nicht VERIFIZIERT. Ein lokaler Angreifer/konkurrierender
Prozess im Projektverzeichnis könnte damit die Denylist umgehen (Runde-5-F13 hat nur den
*vorhandenen* Symlink abgedeckt).
Fix: `os.open(backup, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)` und in den
geöffneten fd schreiben; bei `EEXIST`/`ELOOP` abbrechen. Damit entfällt die Prüfung vor dem Write.

## Geprüft und unauffällig
- **SQLite-Nebenläufigkeit**: 3 Prozesse indizieren dasselbe Projekt gleichzeitig (6000 Dateien,
  je ~31 s) → alle `OK`, keine `database is locked`. Während einer Transaktion liest ein zweiter
  Prozess `load()` → `None` (leere Tabelle vor Commit), `code_graph_query` antwortet dann korrekt
  „No cached graph…" statt zu crashen. Kein Locking-Befund.
- **`_get_parser` / `_PARSER_CACHE`** (`tools/language.py:126`): Parser-Objekt ist modul-global und
  wird ohne Lock erzeugt (zwei Threads können zwei Parser bauen, harmlos). tree-sitter-Parser sind
  offiziell nicht thread-safe; 8 Threads × 118 210 Parses auf derselben Instanz lieferten aber
  identische Symbolzahlen (1800) und keinen Absturz → kein Befund, nur Risiko-Notiz.
- **Key-Form von `_invalidate_cache`** (`tools/cache.py:209`, `Path(...).resolve()` vs.
  `str(target)` im Key): Mit relativem Pfad greift die Invalidierung nicht (probe: Key
  `rel.py|123.0|…` bleibt stehen). Über die Tools nicht erreichbar — alle Einstiegspunkte
  (`replace_body.py:52`, `symbols.py:186`, `symbols_extractor.py:229`) rufen
  `.expanduser().resolve()` → **WIDERLEGT** für den Tool-Pfad.
- **Doppelte Implementierung** von `persist_symbol_cache`/`load_symbol_cache` in `tools/base.py:84`
  und `tools/cache.py:129`: identischer Code, gleiche `_PERSIST_DIR`, gleiches Dict — derzeit
  toter Zwilling, kein Zustandsleck.
- **`_ast_file_cache` / `_cached_read_lines`** (`lsp/bridge/server.py:180-215`): 30-s-TTL ohne
  mtime-Prüfung wäre derselbe Fehler wie K4 — die Funktion hat aber **null** Produktionsaufrufer
  (nur Tests) → keine Wirkung.
- **Wachstum `~/.hermes/logs/plugin-usage.jsonl`** (`usage.py:102`): append-only, eine Zeile je
  Tool-Aufruf, `O_APPEND` atomar (Zeilen ≪ 4 KiB), keine Rotation im Plugin — die Datei wächst
  unbegrenzt, liegt aber im globalen Log-Verzeichnis, das andere Plugins mit derselben Datei
  nutzen; kein plugin-spezifischer Eviction-Pfad nötig.
- **Backup-/Rollback-Schreibpfade** (`_safe_write_with_backup`, `_write_pair_atomic`,
  `lsp/extra/actions.py:85`, `lsp/bridge/server.py:322`): nicht atomar (`write_bytes` /
  `open("w")`), aber jeweils mit `.bak` bzw. Rollback-Zweig; ein `SIGKILL` mitten im Schreiben
  hinterlässt eine abgeschnittene Datei, die aus dem `.bak` rekonstruierbar ist. Kein Befund
  ohne Crash-Szenario.
- **`_WORKSPACE_ROOT_CACHE`** (`lsp/discovery.py:58`, TTL 300 s, max 100): nur Verzeichnis-Wurzeln,
  LRU-Eviction vorhanden, `min()`+`del` ohne Lock ist bei 100 Einträgen und idempotentem Ergebnis
  unkritisch.
- **`load_symbol_cache`** fügt ohne 2000er-Grenze ein (`tools/cache.py:177`): die Datei enthält
  höchstens 2000 Einträge, kein Überschreiten möglich.
