# Runde 8 — Analyse A: R7-Fixcode

**Gegenstand:** `git -C /home/jo/.hermes/plugins/code_intel diff 0ed8f9a..HEAD` (64 Dateien, +5428/-697, Release 0.6.50–0.6.53).
**Frage:** Haben die 28 R7-Fixes neue Fehler eingebaut, und reparieren sie nur einen von mehreren gleichartigen Codepfaden?
**Methode:** Nur Lesen. Diff je Datei, Schreib-/Lesestellen paarweise, Aufrufergraphen, Testdateien gegen den Fix gehalten.

**Ergebnis:** 16 Befunde (11× P2, 5× P3). Kein P0/P1 — nichts davon zerstoert Daten ungefragt, aber drei Fixes (R7-08, R7-21/27, R7-05/07) sind auf genau einem von zwei bis vier gleichartigen Pfaden gelandet, und zwei Regressionstests koennen nicht rot werden.

---

## Befunde

### R8-A1 — R7-08 (Dateigroessen-Limit) fehlt im zweiten Symbol-Extraktor und in `complexity.py`

**Datei:** `tools/symbols.py:205` (live fuer `code_export`/`code_capsule`), `tools/complexity.py:139`
**Diff-Bezug:** R7-08, `_limits.py` neu, `tools/symbols_extractor.py:270` gepatcht.

```
# tools/symbols.py:205  — KEIN is_too_large
def _symbols_extract_single(target, lang_key, pattern, kind, include_body, max_results=None):
    """Extract symbols from a single file with caching."""
    _st = target.stat()
    mtime = _st.st_mtime_ns
    cache_key = (f"{str(target)}|{mtime}|{_st.st_size}|{lang_key}|" ...
```

```
# tools/complexity.py:137-139  — Schleife wurde in R7 angefasst (Symlink-Skip), Limit fehlt
    for fpath in sorted(target.rglob(f"*{ext}")):
        if fpath.is_symlink():
            continue  # keine Doppelzaehlung ueber Symlinks (R7-19)
        ...
            source_bytes = fpath.read_bytes()
```

**Wirkung:** `tools/symbols.py` ist kein toter Zwilling: `tools/export.py:63`, `tools/export.py:76` und `tools/capsule.py:170` importieren `_symbols_extract_single` **aus diesem Modul**. Der Groessen-Guard sitzt aber nur in `tools/symbols_extractor.py:270`. `code_capsule`/`code_export` lesen eine 500-MB-Datei weiterhin komplett in den Speicher — genau der OOM aus R7-08. In `complexity.py` wurde im selben Hunk ein Guard ergaenzt (Symlink), der zweite nicht (Groesse).

**Severity:** P2

**Repro:** `code_capsule(path=<5-MB+-Datei>)` → kein `is_too_large`-Zweig erreichbar; `is_too_large` wird in `symbols.py` nirgends importiert (`grep` im Modul: 0 Treffer).
**Rueckbau:** `_symbols_extract_single` in `symbols_extractor.py` auf den Stand von `0ed8f9a` zuruecknehmen — `test_symbols_skip_oversized_file` wird rot, `code_capsule`/`code_export` bleiben gruen, weil sie den Fix nie gesehen haben.

---

### R8-A2 — R7-08 meldet „keine Symbole" statt „uebersprungen wegen Groesse" — und der Test zementiert das

**Datei:** `tools/symbols_extractor.py:270-276`, `tools/symbols_extractor.py:366-374`, `tools/symbols_extractor.py:239-246`
**Diff-Bezug:** R7-08.

```
if is_too_large(target):
    logger.warning("extract_symbols_from_file: %s ueberschreitet MAX_FILE_BYTES ...")
    return [], 0
```

```
if not symbols:
    return fmt_result({
        ...
        "total_lines": total_lines,
        "symbols": [],
        "message": "No symbols found. File may be empty or language not supported.",
    }, raw=_raw)
```

**Wirkung:** Der Guard greift (kein OOM), aber der oeffentliche Aufruf `code_symbols` liefert fuer eine zu grosse Datei `total_lines: 0` und den Satz „File may be empty or language not supported" — eine aktive Fehlinformation. Es gibt kein `skipped`/`truncated`-Feld. Im Verzeichnislauf ist es noch leiser (`logger.debug`, kein Zaehler). Vergleiche `code_overview`, das im selben Release einen sichtbaren Hinweis einfuehrt („[gekappt: N weitere Dateien …]") — dieselbe Frage, zwei Antworten.

Zusaetzlich: `test_bughunt_r7.py:210-219` schreibt genau dieses Verhalten fest:

```
symbols, total_lines = _symbols_extract_single(big, "python", None, None, False)
assert symbols == []
assert total_lines == 0
```

Der Test kann nicht bemerken, dass der Aufrufer eine falsche Auskunft bekommt.

**Severity:** P2

**Rueckbau:** `return [], 0` → `return [], -1` (oder ein Sentinel) und den Test laufen lassen: er bleibt gruen, weil er nur `[]`/`0` prueft. Der Fehlpfad ist damit unbelegt.

---

### R8-A3 — R7-21 (Symlink als Ziel) deckt 4 von 8 Schreibpfaden ab

**Dateien mit Fix:** `tools/ast_edit_tools/{insert,move,replace_body,safe_delete}.py` (je `reject_symlink_target` vor `guard_write`)
**Dateien ohne Fix:** `lsp/tools_handler.py:896`, `lsp/bridge/server.py:288`, `lsp/extra/actions.py:60`, `tools/pattern.py:105`

```
# lsp/tools_handler.py:896-899   (code_format, write-back)
    _denied = guard_write(target)
    if _denied:
        return fmt_err(_denied)
    target.write_text(formatted, encoding="utf-8")
```

```
# tools/pattern.py:105 + 117   (code_refactor, apply)
    denied = guard_write(target)
    ...
        target.write_text("\n".join(lines_out), encoding="utf-8")
```

**Wirkung:** `guard_write` kann diesen Fall nicht abfangen: es prueft `os.path.realpath()` (`_write_guard.py:60`), also den **Ziel**pfad — der Symlink selbst ist fuer `guard_write` unsichtbar. Genau deshalb wurde `reject_symlink_target` als eigener Check eingefuehrt. In den vier verbliebenen Pfaden fehlt er: ein Symlink `mod.py -> ~/installiertes-plugin/x.py` wird von `code_format`, `code_rename` (apply), `lsp.extra.actions` (workspace edit) und `code_refactor` befolgt, und die Antwort nennt den harmlos aussehenden Repo-Pfad.

**Severity:** P2

**Repro:** Datei `proj/mod.py` als Symlink auf `/tmp/ziel.py`; `code_format(path="proj/mod.py", dry_run=False)` → `/tmp/ziel.py` wird ueberschrieben, Rueckgabe nennt `proj/mod.py`. `code_insert_before` auf demselben Pfad wird korrekt abgelehnt (Gegenprobe).
**Rueckbau:** In `insert.py:48` die zwei Zeilen `reject_symlink_target` entfernen → `test_insert_before_via_symlink_does_not_touch_target` wird rot; die vier anderen Pfade haben keinen solchen Test.

---

### R8-A4 — R7-27 (TOCTOU im Backup) schuetzt nur die `.bak`; Haupt-Write und Rollback bleiben ungeschuetzt, und `batch.py` kopiert die `.bak` ungeprueft

**Datei:** `tools/ast_edit_tools/_backup.py:45-68`, `tools/ast_edit_tools/insert.py:93`/`:203`, `replace_body.py:131`, `safe_delete.py:147`, `tools/batch.py:645-648`
**Diff-Bezug:** R7-27, R7-04.

```
# _backup.py:45-46  — Fix sitzt hier
        fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
# insert.py:93  — der eigentliche Ziel-Write, unveraendert
        target.write_bytes(new_content)
# _backup.py:66-68  — Rollback, unveraendert
def restore_from_backup(target, source_bytes):
    try:
        target.write_bytes(source_bytes)
```

```
# batch.py:645-648  — gleiche Frage, andere Baustelle, kein Guard
                bak_path = filepath.with_suffix(filepath.suffix + ".bak")
                if not bak_path.exists():
                    shutil.copy2(str(filepath), str(bak_path))
                filepath.write_text(new_text, encoding="utf-8")
```

**Wirkung:** Zwei Luecken.
1. `reject_symlink_target` laeuft **am Funktionsanfang**, `target.write_bytes()` erst nach `_find_symbol_in_ast()` + `create_backup()` (Millisekunden spaeter). Das Fenster, das R7-27 fuer die Sicherung schliesst, bleibt fuer das eigentliche Ziel offen — und `write_bytes` ist zusaetzlich nicht atomar: ein Abbruch mitten im Schreiben hinterlaesst eine halbe Quelldatei (Wiederherstellung nur bei `OSError`, nicht bei `KeyboardInterrupt`/`MemoryError`).
2. In `batch.py` wird die Sicherung mit `shutil.copy2` angelegt. `bak_path.exists()` folgt Symlinks: ein **haengender** Symlink `x.ts.bak -> /home/jo/.ssh/authorized_keys` liefert `False`, und `copy2` legt das Ziel an bzw. ueberschreibt es — mit dem Dateiinhalt als Nutzlast. `guard_write`/`guard_write_in_root` gelten nur fuer `filepath`, nie fuer `bak_path`.

**Severity:** P2

**Repro (Punkt 2):** `ln -s /tmp/opfer.txt x.ts.bak` (Ziel existiert nicht), dann `code_batch_refactor(path=…, pattern=…, rewrite=…, file_glob="**/*.ts", dry_run=False)` ohne ast-grep → `/tmp/opfer.txt` existiert danach. Ohne den `-s`-Link wird nichts ausserhalb des Baums geschrieben (Gegenprobe).
**Rueckbau:** `O_NOFOLLOW` aus `_backup.py:46` entfernen → `test_backup_refuses_symlink_created_after_check` bleibt gruen (siehe R8-A15). Fuer Punkt 2 existiert kein Test.

---

### R8-A5 — `code_unused_finder`: `timed_out` wird nie gesetzt, die Warnung ist unerreichbar

**Datei:** `tools/unused.py:647`, `tools/unused.py:698-699`; Erzeuger: `tools/unused.py:563-571`
**Diff-Bezug:** R7-06 (Thread → kooperative Deadline).

```
# unused.py:647
    results = []
    timed_out = False
    ...
    results = _run_scan()          # synchron, setzt timed_out nie
```
```
# unused.py:698-699
    warnings = []
    if timed_out:
        warnings.append(f"Scan timed out after {timeout}s. Results may be incomplete.")
```

```
# unused.py:563-571  — hier entsteht der Zustand, aber lokal
            if deadline and _time.monotonic() > deadline:
                timed_out = True
                break
    if timed_out:
        logger.warning("_check_functions_for_unused: Zeitbudget %.0fs ueberschritten ...")
```

**Wirkung:** `timed_out` in `code_unused_finder_tool` ist konstant `False`; der Zweig ist toter Code. Die tatsaechliche Ueberschreitung wird nur ins Log geschrieben (`_check_functions_for_unused` gibt `unused` zurueck, nicht das Flag). Der Aufrufer bekommt eine Liste, die nach einem vollstaendigen Lauf aussieht — dieselbe Klasse wie R7-05 („lebender Code als tot"), nur ohne Marker. `limit_reached` faengt das nicht auf: es liest nur `references_complete`, das ausschliesslich bei `max_files` gesetzt wird.

**Severity:** P2

**Repro:** `code_unused_finder(path=<Projekt mit >60 s Funktionsscan>, kinds=["functions"], timeout=1)` → Antwort enthaelt kein `warning`, kein `timed_out`; im Log steht die Abbruchzeile. `grep -n "timed_out" tools/unused.py` zeigt fuer den Bereich 640-700 nur `= False` und die Lesestelle.
**Rueckbau:** `_check_functions_for_unused(..., timeout)` durch `_check_functions_for_unused(...)` ersetzen (Deadline weg) → kein Test wird rot; es gibt keinen Test fuer den Timeout-Pfad des Funktionsscans.

---

### R8-A6 — `code_duplicates`: Sammelphase bricht still ab, ihre Rueckgabewerte sind ungenutzt, und beide Phasen bekommen das volle Zeitbudget

**Datei:** `tools/duplicates_extractor.py:198-199`, `:277`, `:422`, `:431`
**Diff-Bezug:** R7-07 (nur die Vergleichsphase wurde beschaedigt … bekam ein Flag).

```
# duplicates_extractor.py:198-199
    for f in source_files:
        if time.time() - start_time > timeout:
            break                     # kein Flag, kein Log
```
```
# duplicates_extractor.py:277
    return functions, start_time, source_files
# duplicates_extractor.py:422
    functions, start_time, source_files = _collect_function_definitions(...)
# :431
    all_groups, _timed_out = _detect_duplicate_groups(functions, similarity_threshold, timeout)
```

**Wirkung:** Drei Punkte:
1. Der Abbruch der Sammelphase hat kein Signal. `start_time` und `source_files` werden vom Aufrufer gebunden und **nie gelesen** — der Zustand „Sammelphase gekappt" existiert nur als lokale Variable.
2. Beide Phasen erhalten `timeout` **einzeln** (`:423` und `:431`), jede startet ihre eigene Uhr (`:171`, `:307`). Ein `timeout=60` kann 120 s laufen.
3. Zusaetzlich ueberspringt `:220-221` jede Datei mit >5000 Zeilen voellig stumm — kein Zaehler, kein Hinweis.

**Severity:** P2

**Repro:** Projekt mit vielen grossen Dateien, `code_duplicates(timeout=1)` → Rueckgabe enthaelt nur `timed_out` der Vergleichsphase; `total_functions` ist still gekappt. Bei `timeout=0` bricht `if time.time() - start_time > timeout` sofort ab → `functions` leer → `"total_duplicate_groups": 0` ohne Warnung.
**Rueckbau:** `_detect_duplicate_groups(..., timeout)` in `:431` auf den 2-Argument-Aufruf zuruecknehmen → `test_duplicate_detection_reports_timeout` bleibt gruen (ruft den Helfer direkt, siehe R8-A16). Der stille Sammel-Abbruch ist durch keinen Test abgedeckt.

---

### R8-A7 — R7-04 (`changes_applied`) gilt weiterhin nicht fuer den ast-grep-Pfad

**Datei:** `tools/batch.py:663-668`
**Diff-Bezug:** R7-04.

```
    if not dry_run and sg_path and not used_fallback:
        files_actually_changed = len(files_changed)
    ...
        result["changes_applied"] = changes_applied if used_fallback else total_matches
```

**Wirkung:** Im Fallback-Zweig zaehlt der Fix echte Writes. Im ast-grep-Zweig ist `changes_applied` weiterhin die **Trefferzahl** aus dem Vorscan, und `files_actually_changed` ist `len(files_changed)` — ebenfalls aus dem Vorscan, nicht aus dem, was ast-grep geschrieben hat. `_ast_grep_apply` (`:279`) liefert nur `True`/`None`; bei `rc == 1` („keine Treffer") gilt der Lauf als erfolgreich, und der Report meldet trotzdem `total_matches` angewandt. Der Befund, den R7-04 beschreibt („meldete Treffer als Writes"), ist damit auf dem zweiten Pfad unveraendert.

**Severity:** P2

**Repro:** ast-grep installiert, Datei schreibgeschuetzt (`chmod 444`) → `changes_applied == total_matches > 0`, Datei unveraendert. Der R7-Test kann das nicht zeigen: `test_changes_applied_does_not_count_matches_when_write_fails` (`tests/test_bughunt_r7.py:113-139`) laeuft nur dann durch, wenn **kein** ast-grep vorhanden ist — mit ast-grep wuerde er rot. Der Test ist damit umgebungsabhaengig und deckt den ast-grep-Zweig nie ab.

---

### R8-A8 — R7-09 laesst `_check_stale` bei jedem Cache-Hit das ganze Projekt neu globben

**Datei:** `_import_graph.py:491-497`, Aufrufer `tools/knowledge_graph.py:208`
**Diff-Bezug:** R7-09.

```
        # Neue Dateien kann die DB allein nicht kennen — die Zeilenliste war die
        # einzige Quelle, dadurch blieben neue Dateien unsichtbar (R7-09).
        probe = ImportGraph(str(self.project_root))
        probe.scan(depth=depth)
        for fpath in probe.files:
            if str(fpath) not in indexed:
                return True
```

**Wirkung:** Vorher war die Frischepruefung ein `SELECT node, mtime` plus `stat` je Datei. Jetzt kommt im **unveraenderten** Fall — also bei jedem Cache-Hit — ein vollstaendiger `ImportGraph.scan()` hinzu: `scan()` iteriert `_EXT_TO_LANG` (13 Endungen, `_import_graph.py:738-752`) und fuehrt je Endung ein `sorted(root.glob("**/*<ext>"))` aus. `code_graph_query` ruft `for_project(..., force_rescan=False)` bei jedem Aufruf (`knowledge_graph.py:208`). Der Trefferfall, der billig sein soll, ist jetzt der teuerste. Frueh-Ausstieg gibt es nur bei *Aenderung*.

**Severity:** P2

**Repro:** 5.000-Dateien-Projekt, `code_graph(project=…)` mit `op=query` zweimal hintereinander; beim zweiten Aufruf wird nichts geschrieben, aber 13 Verzeichnisdurchlaeufe finden statt. `strace -c -f -e trace=openat,getdents64` zeigt sie.
**Rueckbau:** die vier Zeilen `probe = …` bis `return True` entfernen → `test_graph_sees_new_file_and_drops_deleted_rows` wird rot (der Test ist gut), aber kein Test misst die Kosten.

---

### R8-A9 — Nicht-UTF-8: `code_unused_finder` erklaert jede Funktion mit Nicht-ASCII-Namen fuer unbenutzt

**Datei:** `tools/unused.py:423` (Definition), `tools/unused.py:484-487` (Referenzzaehlung)
**Diff-Bezug:** R7-20 (nur `symbols_extractor._ensure_utf8`).

```
# unused.py:423  — Definition, verlustbehaftet dekodiert
                    name = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
# unused.py:484-487  — Referenz, im Fehlerfall leer
                try:
                    text = source_bytes[node.start_byte : node.end_byte].decode("utf-8")
                except Exception:
                    text = ""
                if text == func_name:
```

**Wirkung:** In einer latin-1-Datei wird `grüße` als Definition zu `gr��e` (`errors="replace"`), an der Aufrufstelle wirft `decode("utf-8")` und der Identifier wird zu `""`. Beide Namen matchen nie → `total_refs == 0` → die Funktion erscheint als **unbenutzt**, obwohl sie aufgerufen wird. R7-20 hat fuer denselben Fehler in `symbols_extractor` eine Loesung eingefuehrt (`_ensure_utf8`), `unused.py` aber nicht nachgezogen. Folge ist eine Loesch-Empfehlung fuer lebenden Code — die Klasse, die R7-05 als P1 gefuehrt hat.

**Severity:** P2

**Repro:** `legacy.py` latin-1-kodiert: `def grüße(): ...` plus `grüße()` im selben Verzeichnis; `code_unused_finder(path=…, kinds=["functions"])` listet `gr��e` als unbenutzt. `_ensure_utf8` auf `source_bytes` anzuwenden (wie in `symbols_extractor`) behebt beide Stellen.

---

### R8-A10 — Fallback-Worker haengt am Verzeichnisnamen (einziger absoluter Paket-Import im Baum)

**Datei:** `tools/_fallback_worker.py:20`, `tools/batch.py:310-312`
**Diff-Bezug:** R7-02.

```
# _fallback_worker.py:20
    from code_intel.tools.batch import _fallback_apply, _fallback_scan
```
```
# batch.py:310-312
    plugin_root = str(Path(__file__).resolve().parents[2])
    worker = Path(__file__).with_name("_fallback_worker.py")
    env["PYTHONPATH"] = plugin_root + ...
```

**Wirkung:** `import code_intel.tools.batch` ist der einzige absolute Import des eigenen Pakets ausserhalb der Tests; der Rest des Baums importiert relativ. Er funktioniert nur, weil das Verzeichnis zufaellig `code_intel` heisst (`plugin.yaml:1` sagt `name: agentiker-code-intel`). Wird das Plugin unter seinem Registrierungsnamen installiert, scheitert der Kindprozess mit `ModuleNotFoundError` → `rc != 0` → „Text-Fallback im Kindprozess fehlgeschlagen". Der Fallback ist der **einzige** Pfad, wenn ast-grep fehlt — also genau der Fall, fuer den er existiert.

**Severity:** P3 (im aktuellen Checkout verifiziert funktionsfaehig: `cd /home/jo/.hermes/plugins && python3 -c "import code_intel.tools.batch"` → OK)
**Rueckbau/Haertung:** Worker ueber `sys.path.insert(0, <plugin_parent>)` + `importlib.import_module(f"{Path(plugin_dir).name}.tools.batch")`, oder `from tools.batch import ...` mit `PYTHONPATH=<plugin_dir>`.

---

### R8-A11 — Graph-Eviction laeuft vor dem Laden und matcht die alten Dateinamen nie

**Datei:** `tools/knowledge_graph.py:110` (Aufruf), `:117-130` (Glob)
**Diff-Bezug:** R7-12.

```
# knowledge_graph.py:108-112
    base = _paths.plugin_data_dir("code_graph")
    _evict_old_graphs(base)
    return str(base / f"graph_{digest}.db")
```
```
# :117-119
        files = sorted(base.glob("graph_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
```

**Wirkung:** Zwei Punkte:
1. `_evict_old_graphs` laeuft **bevor** `for_project` laedt. Sind mehr als 32 Graphdateien vorhanden und ist die angefragte Datei die aelteste, wird sie geloescht — der Cache-Hit wird zur Volltextung (Scan + `parse_all` + `persist`). Die Eviction kennt das angefragte Projekt nicht.
2. Der Glob `graph_*.db` matcht nur das **neue** Namensschema. Die Dateien aus der Zeit vor R7-12 heissen `<basename>.db` (`tools/knowledge_graph.py:99` alt: `f"{name}.db"`) und werden nie verdraengt; dasselbe gilt fuer `symidx_*.json.corrupt` (Glob `symidx_*.json`, `tools/base.py:145`), obwohl `quarantine_corrupt` genau diese Dateien erzeugt.

**Severity:** P3

**Repro:** 33 Verzeichnisse mit `graph_<hash>.db` anlegen, das aelteste Projekt anfragen → seine Datei verschwindet, `files_indexed` kommt aus einem Neuscan. Fuer Punkt 2: `ls <plugin_data>/code_graph/*.db | grep -v '^graph_'` zeigt Altlasten, die keine Eviction erreicht.

---

### R8-A12 — `reject_symlink_target` prueft nur die letzte Pfadkomponente

**Datei:** `_write_guard.py:104-116`

```
    candidate = as_path(path)
    if candidate.is_symlink():
        return (f"{verb} denied: '{path}' is a symlink to ...")
    return None
```

**Wirkung:** `as_path()` = `Path(expanduser(str(path)))` ohne `resolve()`. Ein Symlink in einer **Elternkomponente** (`linkdir/mod.py`, `linkdir -> /tmp/ziel`) wird nicht gesehen; anschliessend loest `Path(path).expanduser().resolve()` (`insert.py:48`) auf den Ort ausserhalb auf, und `guard_write` prueft nur die Host-Denylist auf dem realpath. Damit ist die R7-21-Ablehnung mit einem Symlink auf Verzeichnisebene umgehbar — genau die Konstruktion, gegen die sie gedacht ist.

**Severity:** P3

**Repro:** `ln -s /tmp/aussen proj/linkdir`; `code_replace_body(path="proj/linkdir/mod.py", …)` → kein „denied", geschrieben wird `/tmp/aussen/mod.py`.
**Rueckbau:** Fix = zusaetzlich `Path(path).parent.resolve() != Path(path).parent.absolute()` pruefen bzw. jede Komponente gegen `is_symlink()` testen.

---

### R8-A13 — Drei Pre-Commit-Hooks, einer laeuft, einer ist eine Falle

**Dateien:** `.githooks/pre-commit` (Symlink → `../scripts/pre-commit-hook`), `scripts/pre-commit`, `.git/hooks/pre-commit` (Symlink → `../../scripts/pre-commit`)

```
$ git config core.hooksPath
.githooks
$ ls -la .githooks/
pre-commit -> ../scripts/pre-commit-hook
$ ls -la .git/hooks/pre-commit
.git/hooks/pre-commit -> ../../scripts/pre-commit
```
```
# scripts/pre-commit:96-104  (der Verwaiste)
# 4. Coverage threshold (30% — pre-existing coverage level)
echo -n "4. Coverage check (>=30%)..."
if [ "$COV_PCT" -ge 30 ] 2>/dev/null; then
    echo -e " ${GREEN}${COV_PCT}%${NC}"
else
    echo -e " ${RED}${COV_PCT}% (below 50%)${NC}"      # 30 vs 50 im selben Block
```

**Wirkung:** Aktiv ist allein `.githooks/pre-commit` → `scripts/pre-commit-hook` (Python, `COVERAGE_THRESHOLD = 90`, `:738`). `scripts/pre-commit` (Bash, 125 Zeilen, Schwelle 30) wird **nie** ausgefuehrt, solange `core.hooksPath` gesetzt ist — und ist zusaetzlich in sich inkonsistent (Schwelle 30, Fehlertext „below 50%"). `.git/hooks/pre-commit` ist die eigentliche Falle: es zeigt auf den schwachen Hook und wird schlagartig aktiv, sobald `core.hooksPath` nicht mehr gesetzt ist (`git config --unset`, neues Klonen mit uebernommener `.git`), dann faellt das Gate von 90 auf 30 — ohne Fehlermeldung.

**Zur CHANGELOG-Frage:** Die Aussage ist **korrekt**. `CHANGELOG.md:51` sagt „`COVERAGE_THRESHOLD` in `scripts/pre-commit-hook`: **60 → 90**", und genau diese Datei traegt den Wert (`scripts/pre-commit-hook:738`). Der Fehler liegt nicht in der Dokumentation, sondern darin, dass zwei weitere Hook-Dateien im Baum liegen, von denen eine (30 %) ueber den `.git/hooks`-Symlink jederzeit wieder scharf werden kann.

**Severity:** P3
**Empfehlung:** `scripts/pre-commit` und den `.git/hooks/pre-commit`-Symlink entfernen; `core.hooksPath` in einer bootstrap-Anweisung dokumentieren (es ist lokale Config und wird nicht geklont).

---

### R8-A14 — Die beiden R7-10-Lock-Tests koennen nicht rot werden

**Datei:** `tests/test_bughunt_r7.py:256-259` und `:262-297`

```
# :256-259
def test_symbol_lock_exists_and_is_reentrant():
    from code_intel.tools.base import _SYMBOL_LOCK
    assert isinstance(_SYMBOL_LOCK, type(threading.RLock()))
```
```
# :267, :273, :296
    errors = []
    def churn():
        ...
            _SYMBOL_CACHE[f"/tmp/x{i}.py|1|python|||False"] = [i]   # ohne Lock
    ...
    assert not errors, errors
```

**Wirkung:**
1. Der erste Test prueft die **Existenz und den Typ** eines Objekts, nicht die Verwendung. Nimmt man `with _SYMBOL_LOCK:` aus `_set_cache`, `clear_symbol_cache`, `get_symbol_cache_stats` und `_invalidate_cache` (`tools/cache.py:148-165`, `tools/base.py:208-231`) zurueck, bleibt er gruen. Der Name „is_reentrant" wird nicht geprueft — `isinstance` gegen `type(RLock())` unterscheidet nur RLock von Lock.
2. Im zweiten Test wird `errors` **nie** befuellt; `assert not errors` ist eine Tautologie. Zusaetzlich schreibt `churn()` (`:273`) direkt in `_SYMBOL_CACHE` **ohne** den Lock — der Test baut also genau die ungeschuetzte Mutation nach, gegen die der Fix gerichtet ist. Ein `RuntimeError: OrderedDict mutated during iteration` in einem Nicht-Main-Thread laesst pytest nicht fehlschlagen (nur `threading.excepthook` schreibt nach stderr).

**Severity:** P2 (Test-Qualitaet, nicht Laufzeitverhalten)

**Rueckbau:** Beide `with _SYMBOL_LOCK:`-Bloecke aus `tools/cache.py` entfernen → beide Tests bleiben gruen. Beweis fuer „Test baut die alte Form nach".

---

### R8-A15 — `test_backup_refuses_symlink_created_after_check` laeuft ohne den Fix gruen

**Datei:** `tests/test_bughunt_r7_welle3.py:183-196` gegen `tools/ast_edit_tools/_backup.py:37-38` und `:51-53`

```
# Test: Link existiert VOR dem Aufruf
    backup = target.with_suffix(target.suffix + ".bak")
    backup.symlink_to(victim)
    error = create_backup(target, ...)
    assert error and "symlink" in error.lower()
```
```
# _backup.py:37-38  — der alte, bereits vorhandene Check
    if backup.is_symlink():
        return f"Backup denied: '{backup}' is a symlink."
# _backup.py:51-53  — der neue ELOOP-Zweig liefert denselben Text
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            return f"Backup denied: '{backup}' is a symlink."
```

**Wirkung:** Der Test legt den Link **vor** dem Aufruf an, also greift der seit Runde 6 vorhandene `is_symlink()`-Check und liefert exakt den Text, den der Test sucht. Der neue `O_NOFOLLOW`-Zweig wird nie erreicht. Damit ist keine der beiden Haelften einzeln belegt: entfernt man `O_NOFOLLOW`, bleibt der Test gruen; entfernt man `is_symlink()`, bleibt er ebenfalls gruen (dann faengt ELOOP). Der Testname behauptet „created after check", der Test kodiert „created before call".

**Severity:** P2
**Rueckbau:** `getattr(os, "O_NOFOLLOW", 0)` aus `_backup.py:46` entfernen → Test bleibt gruen. Ein echter TOCTOU-Test muesste den Link zwischen Check und `os.open` einschieben (z. B. `is_symlink` per `monkeypatch` zum Anlegen des Links nutzen).

---

### R8-A16 — R7-05/R7-07-Tests rufen die privaten Helfer statt der oeffentlichen Einstiegspunkte

**Datei:** `tests/test_bughunt_r7.py:152`, `:168`, `:180`

```
    capped = _find_unused_functions(str(tmp_path), max_files=1)
    ...
    _groups, timed_out = _detect_duplicate_groups(normalized, 0.99, timeout=0.0001)
```

**Wirkung:** Beide Fixes bestehen aus **zwei** Teilen — dem Helfer und der Verdrahtung im Tool. Getestet ist nur der Helfer:
- `code_unused_finder_tool` (`tools/unused.py:669` `limit_reached = any(...)`, `:699` `if timed_out`) ist ungetestet. Genau dort sitzt R8-A5.
- `code_duplicates_tool` (`tools/duplicates_extractor.py:431`) ist ungetestet; die Weitergabe von `timeout` an den Helfer koennte entfernt werden, ohne dass ein Test rot wird.

**Severity:** P3
**Rueckbau:** `_detect_duplicate_groups(functions, similarity_threshold, timeout)` → `_detect_duplicate_groups(functions, similarity_threshold)` in `:431`; `_find_unused_functions(..., timeout=timeout)` → ohne `timeout`; beide Testsuiten bleiben gruen.

---

## Verworfen

- **`guard_write` fail-open ohne Host (R7-24) als Regressionskandidat** — geprueft und in Ordnung. `_fallback_denied` deckt Pfad-, Namens- und Verzeichnislisten ab, und der Test (`test_bughunt_r7_welle3.py:107-113`) monkeypatcht `_host_guard` korrekt auf Modulebene, sodass `guard_write` den echten Fallback-Zweig nimmt. Der Test wuerde bei Ruecknahme rot.
- **`__init__.py:_on_session_end` ohne `clear_symbol_cache()` (R7-15) als Speicherleck** — nicht belegt. Die Obergrenze ist das LRU in `_set_cache` (2000, `tools/base.py:208-210`), nicht der Turn-Hook.
- **`hooks.py`-Cache (R7-26): Stempel vor dem Fetch** — bewusst korrekt: der Stempel wird vor `_fetch_symbol_context` genommen (`hooks.py:163`), der Eintrag danach geschrieben (`:177`). Aendert sich die Datei dazwischen, traegt der Eintrag den alten Stempel und der naechste Aufruf ist ein Miss. Sichere Richtung.
- **`_cache_invalidate_file` (`lsp/bridge/server.py:578`) als tote Verdrahtung** — hat 0 Aufrufer, aber der R7-Diff hat die Methode nicht angefasst; der Befund ist aelter als Runde 7. Nicht aufgenommen (ausserhalb des Auftrags).
- **`quarantine_corrupt` als toter Zustand (R7-14)** — verworfen: `tools/base.py:195` ruft es im `except json.JSONDecodeError` von `_load_one_cache_file` auf, also am echten Einstiegspunkt.
- **`_ensure_utf8` als Zeilenverschieber (R7-20/R7-17)** — nicht belegt. `_ensure_utf8` laeuft nur fuer den Parser; `total_lines` und alle Zeilennummern kommen aus `start_point[0]` bzw. `count(b"\n")` auf den Originalbytes.
- **`_evict_old_graphs` loescht `-wal`/`-shm` einer offenen DB** — theoretisch, aber `code_graph` haelt keine Langzeitverbindung (`persist` schliesst in `finally`). Keine Repro.
- **Nicht-atomares `persist_symbol_cache` trotz `_atomic`** — verworfen: `tools/base.py:129` ruft `atomic_write_json`, und `tools/cache.py:134` delegiert vollstaendig an `tools.base`. Die Doppel-Implementierung ist weg.
- **`max_files` in `_handle_code_overview` nicht getestet** (`tools/overview.py:332`) — kein eigenstaendiger Befund, nur eine Testluecke ohne Fehlerbild; in R8-A2 mitgemeint.

## Geprueft-ohne-Befund

- **R7-02 Subprozess-Zeitbudget (`tools/batch.py:293-333`)** — geprueft, kein Befund: `subprocess.run(timeout=20)` mit `start_new_session=True` beendet den Kindprozess hart, `TemporaryDirectory` raeumt auf, `rc != 0` und fehlendes `out.json` werden beide zu `fmt_err`. Der Docstring („beendet die Prozessgruppe") ist ungenau — `subprocess.run` killt nur das direkte Kind — aber der Worker startet keine Enkel, also ohne Folge. Kein Schreibvorgang im Kind (`_fallback_apply` liefert nur `new_text`, `:430`), die Schreibungen bleiben im Elternprozess hinter `guard_write_in_root` (`:640`). Damit auch keine Guard-Umgehung durch den neuen Kindprozess.
- **R7-22 stderr-Log (`lsp/bridge/server.py:375-392`)** — geprueft, kein Befund: `O_NOFOLLOW` schuetzt die letzte Komponente, was hier ausreicht (Name ist deterministisch, Verzeichnis wird vom Plugin angelegt). Fallback auf `None` bei `OSError` ist korrekt (`:760`).
- **R7-11 Workspace-Ordner (`lsp/discovery.py:193-215`)** — geprueft, kein Befund: alle drei Rueckgabepfade von `_find_workspace_folders` gehen durch `_only_within_root`. Der vierte in der Docstring genannte Pfad (`package.json workspaces`) existiert im Code nicht — das ist ein aelterer Doku-Drift, nicht R7.
- **R7-13/25/26 Cache-Keys** — geprueft, kein Befund auf den gepatchten Pfaden: `st_mtime_ns` + `st_size` in `symbols_extractor.py:100/317/371`, im LSP-Key (`server.py:539-547`) und im Hook (`hooks.py:15-26`). Alle drei Invarianten (Groesse aendert sich bei gleicher mtime) sind durch Tests abgedeckt, die tatsaechlich rot werden. Die Luecke liegt nur in `tools/symbols.py` (R8-A1) und darin, dass der LSP-Key die *gefragte* Datei stempelt, nicht das Projekt — ein Rename in A laesst den `references`-Eintrag fuer B bis zu 5 s stehen. Das ist schwaecher als R7-25 beschreibt (dort ging es um den Edit an derselben Datei) und ohne Repro gegen einen echten Sprachserver nicht belegbar → nicht aufgenommen.
- **R7-15 Persist pro Projekt (`tools/base.py:90-136`)** — geprueft, kein Befund: Gruppierung ueber `_find_project_root`, `atomic_write_json` je Gruppe, `_evict_old_cache_files` danach. Der Test baut die Schluessel zwar von Hand nach (`test_bughunt_r7_welle2.py:78-79`), prueft aber ueber `persist_symbol_cache`/`load_symbol_cache` das Verhalten und wuerde bei Ruecknahme rot.
- **R7-17 Umlaut-Zeilennummern** — geprueft, kein weiterer Befund: `def_node.start_point[0] + 1` in `duplicates_extractor.py:266`; die verbliebenen `source_text[:idx].count("\n")`-Stellen (`unused.py:133/262`, `batch.py:222/418`, `security.py:401`) arbeiten mit `re.Match.start()` auf `str`, also Zeichen- nicht Byte-Offsets — dort ist die Rechnung korrekt.
- **R7-19 Symlink-Dedupe** — geprueft, kein Befund *fuer* die reparierten Pfade (`duplicates_extractor.py:181`, `unused.py:292`, `overview.py:276`, `complexity.py:133`). Andere Verzeichnislaeufe (`search_extractor.py:298`, `metrics.py:199`) filtern weiterhin nicht — das ist aber Doppelzaehlung, kein Datenfehler, und war nicht R7-19s Adressat.
- **R7-23 `file_glob`/`include_patterns`-Typen** — geprueft, kein Befund: `migration.py:198-211` prueft Typ, Absolutheit und `..` vor `rglob`, `git.py:121-134` prueft `list/tuple` + `str` vor dem Git-Root-Check. Beide Tests werden bei Ruecknahme rot (`NotImplementedError`/`TypeError` schlagen durch).
- **R7-12 Graph-Pfad je Projekt** — geprueft, kein Befund: SHA-256 des absoluten Roots, `graph_<hash12>.db`; zwei Projekte mit gleichem Basename kollidieren nicht mehr. Die Evictionschwaechen stehen in R8-A11.
