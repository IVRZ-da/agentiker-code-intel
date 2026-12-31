# Bughunt Runde 56 — Achse A (Schreibpfade) — code_intel 0.6.176

Hunt-only-Runde: kein Produktcode angefasst, kein Commit. Basis: HEAD `ecf974b`, Tag `v0.6.176`, letzte Fixwelle 0.6.165 (`3538c35`, Runde 55).
Harness je Probe: `env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 <skript>`; erste Zeile jeder Probe `code_intel.__file__` = `/home/jo/dev/plugins/code_intel/__init__.py`; `code_intel._fmt.set_output_mode("json")`.
Fixtures/Probes: `~/.hermes/cache/scratch/r56/a/` (`probe1` … `probe10`, `probe_evidence`); Logs: `.../logs/evidence.log`, `.../logs/a01_concurrency.log`.

## Befunde

| ID | Sev-Vorschlag | Titel | Datei:Zeile |
|---|---|---|---|
| A-01 | P2 | `projects_bridge._write_fallback`: fester Temp-Pfad ohne Lock — parallele `create_project`/`use_project` verlieren Projekte still (`ok` ohne Eintrag) oder scheitern roh mit `FileNotFoundError` | `projects_bridge.py:367-378` |
| A-02 | P2 | `projects_bridge._write_fallback`: `projects.json.tmp` wird nicht gegen Symlinks geprueft — gepflanzter Symlink lenkt den Write in eine beliebige Datei um, `projects.json` wird selbst Symlink (`status ok`) | `projects_bridge.py:371-378` |
| A-03 | P3 | `projects_bridge._write_fallback`: ersetzt eine bestehende `projects.json` ohne Modus-Erhalt (`0600 -> 0664`) | `projects_bridge.py:371-378` |
| A-04 | P2 | `code_batch_refactor`-Text-Fallback: `_fallback_scan` normalisiert CRLF/CR-only nicht — Dry-Run meldet 0 Treffer (`status ok`), Apply schreibt dieselben Dateien | `tools/batch.py:400-468` |
| A-05 | P3 | `_atomic.atomic_write_json` (Symbol-Cache) setzt bestehende Datei still auf `0600` (mkstemp-Modus, kein fchmod) | `_atomic.py:27-36`, `tools/base.py:150` |
| A-06 | P3 | `projects_cleanup.cleanup_cache` loescht `.db`, laesst `-wal`/`-shm` liegen und zaehlt deren Bytes nicht | `projects_cleanup.py:150-190` |
| A-07 | P3 | `bug_hunt_export`: `write_text` folgt einem Symlink innerhalb `EXPORTS_DIR` (ueberschreibt anderen Report) und ist nicht atomar | `bughunt/tools/session.py:846-871` |

### A-01 | P2 | `_write_fallback`: fester Temp-Pfad ohne Lock (verlorene Projekte / FileNotFoundError)

- **Datei:Zeile:** `projects_bridge.py:367-378` (`tmp = path.with_name(path.name + ".tmp")` `:371`, `tmp.write_text` `:377`, `os.replace` `:378`); Read-Modify-Write in `create_project` `:441-465` und `use_project` `:492-494`. Kein `fcntl`-Lock, kein eindeutiger Tempname.
- **Repro:** `cd ~/.hermes/cache/scratch/r56/a && env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$PWD/fix/p8home2 FIXROOT=$PWD/fix/p8b ~/.hermes/hermes-agent/venv/bin/python3 probe8 > logs/a01_concurrency.log 2>&1` (8 Prozesse, Barrier, je 1 `create_project` in 20 Runden, `hermes_cli.projects_db` blockiert -> Fallback-JSON). Log: `logs/a01_concurrency.log`.
- **Messwerte:** **20 von 20 Runden** mit Fehlern: `FileNotFoundError: .../projects.json.tmp -> .../projects.json` (pro Runde 3-6 von 8 Prozessen), weil ein zweiter Prozess das gemeinsame Tempfile zuerst wegraennt. Zusaetzlich **verlorene Updates**: `round 3: ok=2 stored=1 lost=1`, `round 15: ok=4 stored=2 lost=2`, `round 19: ok=3 stored=1 lost=2` (jeweils `status ok`/`return` fuer den Aufrufer, Projekt fehlt anschliessend in `projects.json`); im zweiten Lauf (`logs/a01_concurrency.log`) `SUMMARY lost_rounds 2 error_rounds 20 of 20`.
- **Root Cause:** Zwei Fehler in einem 12-Zeilen-Writer: (a) der Tempname ist fix (`projects.json.tmp`), also kollidieren parallele Schreiber beim `os.replace`; (b) `_read_fallback` -> mutate -> `_write_fallback` ist ein ungeschuetzter Read-Modify-Write, zwei Schreiber lesen denselben Stand und der letzte Schreibstand gewinnt still. Der Hermes-SQLite-Backend-Pfad ist davon nicht betroffen; der Fallback ist der dokumentierte zweite Backend-Pfad (`$HERMES_HOME/plugin-data/.../projects.json`) fuer Standalone/Tests. Kein P1 nur wegen dieser Fallback-Reichweite.
- **Fixidee:** `tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")` + `os.fsync` + `os.replace` (wie `_atomic.atomic_write_json`); zusaetzlich Store-Lock (`fcntl.flock` auf `projects.json.lock`) um Read-Modify-Write in `create_project`/`use_project`.
- **Test-Vorschlag:** 8 parallele Prozesse/Threads mit Barrier starten `create_project`; assert: jede erfolgreiche Antwort hat einen Eintrag in `projects.json` (`stored == ok`), keine `FileNotFoundError`, JSON parsebar.

### A-02 | P2 | `_write_fallback`: Symlink am Temp-Pfad ueberschreibt beliebige Datei

- **Datei:Zeile:** `projects_bridge.py:371-378` (`tmp = path.with_name(path.name + ".tmp")`, `tmp.write_text(...)`, `os.replace(tmp, path)`); kein `reject_symlink_target`, kein `O_NOFOLLOW`/`O_EXCL` fuer `tmp`.
- **Repro:** `probe_evidence` (Abschnitt A02) bzw. `probe4`; Fixture: `projects/projects.json.tmp -> victim.txt`, dann `use_project(slug)`. Log: `logs/evidence.log`.
- **Messwerte:** `victim.txt` (`sha 9660b3303631`, Inhalt `ORIGINAL\n`) -> `sha a225660b4556`, beginnt mit `b'{\n  "version": 1,\n  "pro'` (Projekt-JSON); `projects.json` danach `is_symlink=True`, `tmp_is_symlink=False`; Aufruf liefert `status ok`. Der Symlink wird per `write_text` befolgt (Inhalt landet in `victim.txt`), danach benennt `os.replace` den Symlink auf `projects.json` um.
- **Root Cause:** Der Temp-Pfad ist vorhersagbar und wird mit `Path.write_text` geoeffnet, das Symlinks folgt; erst das abschliessende `os.replace` verschiebt den Link selbst. Fuer alle anderen Schreibpfade des Plugins ist der Symlink-Guard zentral (`_write_guard.reject_symlink_target`/`write_source`), hier fehlt er komplett.
- **Fixidee:** `mkstemp` (unique, `O_EXCL`, kein Symlink-Follow) + `os.fdopen(..., "wb")` + `fsync` + `os.replace`; zusaetzlich `reject_symlink_target(path)`/`guard_write(path)` wie `write_source`.
- **Test-Vorschlag:** `projects.json.tmp` als Symlink auf `victim` anlegen, `create_project`/`use_project` aufrufen; assert `victim` unveraendert, `projects.json` kein Symlink, `status ok` (oder sauberer Fehler ohne Opfer-Aenderung).

### A-03 | P3 | `_write_fallback`: Modus einer bestehenden `projects.json` geht verloren

- **Datei:Zeile:** `projects_bridge.py:371-378`; `write_text` legt die Tempdatei mit `0666 & ~umask` an, `os.replace` uebernimmt diesen Modus (keine Ermittlung/Fortschreibung des Altmodus).
- **Repro:** `probe_evidence` A03 / `probe4`: `create_project` -> `chmod(fpath, 0o600)` -> `use_project`. Log: `logs/evidence.log`.
- **Messwerte:** bestehende `projects.json` `0o600` -> nach `use_project` `0o664` (umask `0002`; in `probe4` ebenfalls `0o600 -> 0o664`), JSON bleibt gueltig, `lf=22`, `crlf=0`.
- **Root Cause:** Anders als `_offsets.write_source`, `bughunt._atomic_write_json` und `bughunt.shared` (R14-20/R18-C1 dort bereits behoben) uebernimmt `_write_fallback` den Modus vorhandener Dateien nicht.
- **Fixidee:** `os.stat(path).st_mode & 0o777` vor dem Write lesen und per `os.fchmod(fd, mode)` auf die Tempdatei anwenden (Neuanlage: `0o666 & ~umask`).
- **Test-Vorschlag:** Store auf `0o600`/`0o640` setzen, `create_project` und `use_project`; assert Modus unveraendert.

### A-04 | P2 | `_fallback_scan` (batch Dry-Run) ignoriert CRLF/CR-only, `_fallback_apply` normalisiert

- **Datei:Zeile:** `tools/batch.py:400-468` (`_fallback_scan`); Zeile `:434` `read_source(filepath)` liefert Text mit Original-Zeilenenden, `:448` `compiled.finditer(text)` ohne Normalisierung. Gegenstueck `_fallback_apply` `:763-774` normalisiert CRLF/CR-only (R48-A-06/R54-01) vor `compiled.subn`.
- **Repro:** `probe_evidence` Abschnitt A04 (fixt `def f():\n    return old()\n` in LF/CRLF/CR-only, Pattern `old\(\)$`, `rewrite="new()"`, `file_glob="*.py"`, `CODE_INTEL_NO_AST_GREP=1`, erst `dry_run=True`, dann `dry_run=False`). Log: `logs/evidence.log`; erster Lauf in `probe6` (`dash`-Zeilen).
- **Messwerte:** LF-Kontrolle: dry `total_matches=1, files_changed=1, status=ok`; apply `1/1, status=ok`. **CRLF:** dry `0 matches, 0 changed, status ok` -> apply `1 match, 1 changed, status ok`, Datei geaendert (`def f():\r\n    return new()\r\n`, `crlf=2`). **CR-only:** dry `0/0, status ok` -> apply `1/1, status ok`, Datei geaendert (`cr=2`). Beide Dry-Runs melden also „keine Treffer", obwohl derselbe Aufruf mit `dry_run=False` schreibt.
- **Root Cause:** R48-A-06/R54-01 normalisierten nur `_fallback_apply`; `_fallback_scan` (Dry-Run/Scan-Modus) vergleicht weiter gegen rohe CRLF/CR-Zeilen. Anker wie `$`/`^` (auch `(?m)`) treffen dort nie, waehrend der Apply den LF-normalisierten Kandidaten verwendet. Derselbe Widerspruch wie R9A-05, nur fuer die Zeilenenden-Klasse.
- **Fixidee:** In `_fallback_scan` dieselbe `mixed_endings`/`uniform_nl`-Logik wie in `_fallback_apply` (`:763-774`) vor `finditer` anwenden (fuer Matching normalisieren, Datei unveraendert lassen); optional gemeinsamen Helfer `_normalise_for_match(text)`.
- **Test-Vorschlag:** CRLF- und CR-only-Datei mit `pattern=r"old\(\)$"`/`rewrite="new()"`, `CODE_INTEL_NO_AST_GREP=1`: `dry_run=True` muss dieselben `total_matches/files_changed` wie `dry_run=False` melden; Datei bei dry unveraendert.

### A-05 | P3 | `_atomic.atomic_write_json`: Symbol-Cache verliert den Dateimodus (`0640 -> 0600`)

- **Datei:Zeile:** `_atomic.py:27-36` (`tempfile.mkstemp` -> `os.fdopen` -> `os.replace`, kein `fchmod`, kein Altmodus-Ermitteln); Aufrufer `tools/base.py:150` (`persist_symbol_cache` -> `symidx_<h>.json`).
- **Repro:** `probe9` / `probe_evidence` A05: Datei mit Modus `0o640` anlegen, `atomic_write_json(path, {...})`. Log: `logs/evidence.log`.
- **Messwerte:** `mode 0o640` (`sha f9d86028c6e0`, `b'{"a": 1}'`) -> `mode 0o600` (`sha e5a9d5b0300e`, `b'{"a": 2}'`), UTF-8/JSON gueltig, keine `.tmp`-Reste. `persist_symbol_cache` (`tools/base.py`) nutzt denselben Helfer fuer `symidx_*.json`.
- **Root Cause:** `mkstemp` legt hart `0600` an; `atomic_write_json` uebernimmt diese Rechte per `os.replace`. Dieselbe Klasse wie R14-20 (`shared/patterns.py`) und R18-C1 (`bughunt/persistence.py`), die dort bereits per `fchmod`/`_create_temp_file` behoben ist; der allgemeine Cache-Helfer `_atomic.py` blieb zurueck.
- **Fixidee:** Altmodus (`path.stat().st_mode & 0o777`) vor `mkstemp` ermitteln, `os.fchmod(fd, existing_mode)`; bei Neuanlage `0600` beibehalten oder umask-basiert (Cache enthaelt Symbolnamen, kein Secret – 0600 ist defensiv vertretbar, aber Modus-Drift bei bestehender Datei sollte nicht still passieren).
- **Test-Vorschlag:** `symidx`-Datei `0o640` anlegen, `persist_symbol_cache()` ausloesen; Modus unveraendert; Neuanlage-Modus dokumentiert.

### A-06 | P3 | `projects_cleanup`: loescht nur `*.db`, laesst `-wal`/`-shm` liegen und zaehlt Bytes falsch

- **Datei:Zeile:** `projects_cleanup.py:150-169` (`glob("search_*.db")`, `callgraph_*.db`, `graph_*.db`; kein `-wal`/`-shm`), `:175` `bytes` summiert nur die gelisteten Items, `:183-190` `unlink()` nur dieser Pfade.
- **Repro:** `probe_evidence` A06 (bzw. `probe4` Abschnitt 5): `symidx_deadbeef0001.json` mit `project_root="/tmp/weg"`, dazu `search_deadbeef0001.db`, `.db-wal` (4096 B), `.db-shm` (100 B), dann `cleanup_cache(dry_run=False, bridge=None)`. Log: `logs/evidence.log`.
- **Messwerte:** `deleted=2`, `reported_bytes=59`; uebrig bleiben `['search_deadbeef0001.db-shm', 'search_deadbeef0001.db-wal']`. Die WAL-Datei kann in echten SQLite-WAL-Caches groesser als das `.db` selbst sein; der Cleanup meldet Erfolg, laesst sie aber dauerhaft als Waisen liegen (der Glob matcht sie nie wieder, weil die `.db` weg ist).
- **Root Cause:** Cleanup kennt nur die Hauptdateien; SQLite legt im WAL-Modus (`_connect` setzt `journal_mode=WAL`) aber `search_<h>.db-wal`/`-shm` an. Bytes/`deleted` und das Loeschen sind auf `*.db` beschraenkt.
- **Fixidee:** Fuer jeden `.db`-Kandidaten auch `path.with_name(path.name + "-wal")` und `...-shm` in die Items/`bytes` aufnehmen und mit-`unlink`en (nur wenn der `.db`-Kandidat zum Loeschen freigegeben ist); optional vorher Dry-Run-Liste um Seitendateien ergaenzen.
- **Test-Vorschlag:** Junk-Root mit `.db` + `-wal` + `-shm`; nach `dry_run=False` sind alle drei weg, `reported_bytes` = Summe aller drei, `deleted` zaehlt sie konsistent.

### A-07 | P3 | `bug_hunt_export`: `write_text` folgt Symlink in `EXPORTS_DIR` und ist nicht atomar

- **Datei:Zeile:** `bughunt/tools/session.py:846-871` (`resolved_out = candidate.resolve()` `:854`, `resolved_out.write_text(content, encoding="utf-8")` `:871`); keine Symlink-Ablehnung, kein Temp+Replace.
- **Repro:** `probe_evidence` A07 (bzw. `probe7`): `EXPORTS_DIR/link_export.md -> victim.md`, `bug_hunt_export(format="markdown", output="link_export.md")`. Log: `logs/evidence.log`.
- **Messwerte:** `export status ok`; `victim.md` (`"VICTIM"`) wird ueberschrieben (`victim_changed=True`), `link_export.md` bleibt Symlink (`link_still=True`), Zielmodus bleibt (Overwrite in-place). Pfad ausserhalb `EXPORTS_DIR` wird korrekt abgelehnt (`probe7`: `error output muss unter ...`).
- **Root Cause:** `resolve()` ist bewusst fuer die Confinement-Pruefung, damit ist der Zielpfad aber ein evtl. Symlink-Ziel innerhalb des Exports-Ordners; `write_text` schreibt direkt in dieses Ziel und ersetzt/trunkiert es ohne Atomaritaet. Ein Abbruch/Disk-full hinterlaesst einen halben Report; `write_source`/`_atomic_write_json` waeren die vorhandenen Muster.
- **Fixidee:** `reject_symlink_target(resolved_out)` vor dem Schreiben (oder Schreibziel als `mkstemp`+`os.replace` im Zielverzeichnis; Symlink-Pruefung auf den finalen Pfad), `fsync`; Export bleibt inline unveraendert.
- **Test-Vorschlag:** Symlink innerhalb `EXPORTS_DIR` auf `victim`; Export muss ablehnen (oder Ziel nicht veraendern) und `victim` intakt lassen; Existenz-Modus/Atomaritaet ueber Temp-Rest-Pruefung.

## WIDERLEGT (geprueft und verworfen)

- **AST-Schreibmatrix (Default-Oberflaeche, Legacy-Fassade):** `code_replace_body`, `code_insert_before`, `code_insert_after`, `code_safe_delete`, `code_move`, `code_refactor`, `code_batch_refactor` (CLI + Text-Fallback), `code_migration`, `code_format` (CLI-Fallback), `code_rename` je LF/CRLF/CR-only, UTF-8-BOM, `# -*- coding: latin-1 -*-` mit Umlauten, `0444`, Datei-Symlink, `dry_run=True|False`: Status ok nur bei tatsaechlicher Aenderung, `py_compile`/`compile` True, Zeilenenden-/BOM-/Modus-Erhalt, Symlink-Ziel unveraendert; Dekorator-Matrix (`rbdec`) inkl. BOM/CR-only korrekt (R55-Fixes halten). Belege `probe2`, `probe3`, `probe6`, `probe5`.
- **Tool-Surface 0.6.176:** Alle 10 `code_edit`-Ops laufen durch die registrierte Legacy-Fassade (`ctx.register_tool`-Handler) und im Namespace-Katalog (`catalog["code_edit"]["handler"]`) mit `dry_run=False` und schreiben korrekt (`probe5`, `probe10`); `code_projects`/`code_project` sind erwartungsgemaess `DEPRECATED_TOOLS` und nicht mehr auf der Flaeche.
- **`projects_bridge` Hermes-Backend:** `create_project`/`use_project` gegen `projects.db` (Temp-Home) legt SQLite an, `PRAGMA integrity_check=ok`, aktive ID/Liste korrekt, Duplikat-Pfad -> `conflict` (`probe7`). Kein Schreibfehler im primaeren Backend.
- **`projects_bridge` Fallback Grundfunktion:** Einzel-`create_project`/`use_project` schreibt gueltiges UTF-8-JSON, `lf`-Zeilenenden, keine `.tmp`-Reste, `dry`/Konfliktlogik korrekt (`probe4`, `probe7`); Symlink auf `projects.json` selbst wird per `os.replace` ersetzt (Ziel unberuehrt), nur der Temp-Pfad ist A-02.
- **`dashboard/plugin_api.py` Settings-Schreibpfad:** echter `save_plugin_setting`-Aufruf gegen Temp-`HERMES_HOME/config.yaml`: Modus `0o600` bleibt, Fremdschluessel (`model`) bleiben erhalten, Wert `45` steht in YAML, UTF-8 gueltig (`probe7`); Validierung schreibt bei ungueltigem Key/Value nichts (Tests vorhanden, Code `:340-352`).
- **Bughunt-Session-/Pattern-Store:** `save_session`/`_atomic_write_json` erhalten `0640`, schreiben UTF-8/gueltiges JSON, keine Reste; Export in `dry_run`-freiem Pfad schreibt Datei mit `0o664`/UTF-8, lehnt Pfad ausserhalb `EXPORTS_DIR` ab (`probe7`; A-07 nur der interne Symlink).
- **`hooks.auto_index_hint`:** legt `callgraph_<hash>.db` an (`0o644`, 45056 B, `PRAGMA integrity_check=ok`), zweiter Aufruf derselben Session schreibt nicht erneut (mtime identisch) (`probe9`).
- **`projects_cleanup` Schutzlogik:** registrierte Ordner werden per Hash/`_owns` vor Loeschung geschuetzt (auch bei Trailing-Slash/symlink-aufgeloestem Root), Datei-Symlinks werden per `unlink` nur als Link entfernt; Schutz-Tests in `tests/test_projects_cleanup.py` decken die Standardfaelle (A-06 nur Seitendateien).
- **`tools/_backup.create_backup`/`write_source`/`_write_guard`:** unveraendert seit 0.6.165, Symlink-/Modus-/Rollback-Pfade in der Matrix ohne Abweichung; `0444` bleibt erhalten (alle Ast-Ops), `batch`-CLI scheitert bei `0444` sichtbar mit rc=6 (wie R55).

## Zahlen

- 11 Probeskripte/Frischprozess-Laeufe (`probe1` … `probe10`, `probe_evidence`), davon ~260 gemessene Einzeloperationen (SHA, Groesse, Modus, Zeilenendzaehler, BOM, UTF-8/latin-1-Dekodierbarkeit, `compile()`/`py_compile`, `is_symlink`, SQLite-`integrity_check`), ausschliesslich unter `~/.hermes/cache/scratch/r56/a/`.
- 7 Befunde: **0 P1, 3 P2, 4 P3**. Kein Produktcode geaendert; einzige neue Datei im Repo ist dieser Bericht.
