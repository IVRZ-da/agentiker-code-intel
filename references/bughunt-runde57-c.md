# Bughunt Runde 57 — Achse C: Grenzargumente, Vertraege, Screening

Datum: 2027-01-01. Repo `/home/jo/dev/plugins/code_intel`, `VERSION` 0.6.177, HEAD `9ca2421`,
Tag `v0.6.177`. Hunt-only: kein Produktcode geaendert, keine Tests angefasst, nur diese Datei
geschrieben. Alle Proben mit Dev-venv (`/home/jo/.hermes/hermes-agent/venv/bin/python3`),
`env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins`, `HERMES_HOME=$(mktemp -d)`,
`BUGHUNT_DATA_DIR` unset, `TMPDIR` im Scratch. Erste Zeile jeder Probe:
`MODULE /home/jo/dev/plugins/code_intel/__init__.py`.

## Zusammenfassung

- **Rohzahl 316** (79 Screening-Datensaetze aus `/dev/shm/r57_ops.json` + 237 gezielte
  Grenz-/Vertragsproben in 6 Skripten), **unique 6 Befunde** (alle P3, 0 P1/P2),
  **0 Codebrueche/Crashes**.
- Screening 0.6.177: **79 Ops** (65 Code + 14 Bughunt), 77 ok, 1 soft_error
  (`code_search.overview`, bekannter Klassifizierer-FP), 1 error (`code_lsp.folding_range`,
  editor-only). Gegenueber R56 sind alle 6 damaligen Harness-Fehler weg, die 14 Bughunt-Ops
  laufen erstmals mit.
- Bekannte offene Punkte der Vorrunde: alle reproduziert bzw. per Diff bestaetigt (Abschnitt
  "Bestand"), keiner davon als neuer Befund gezaehlt.
- Laufzeit-Env ohne pytest ist **kein** Vertragsproblem: Pre-Commit-Hook baut/verwendet das
  Testtools-Overlay (`HERMES_RUNTIME_OVERLAY`), `run_runtime_suite.sh` meldet Exit 3 nur beim
  manuellen Aufruf ohne Overlay.

## Befunde

| ID | Severity | Titel | Ort | Status |
|----|----------|-------|-----|--------|
| R57-C-01 | P3 | `symbols`/`code_symbols`: `total_lines` zaehlt nur `\n` — CR-only-Datei meldet 1 statt 6 Zeilen | `tools/symbols_extractor.py:204-208` (`_count_lines`), `tools/symbols.py:328-332` | REPRODUCED |
| R57-C-02 | P3 | `code_search op=batch`: Envelope mit 10 Sub-Ops ueberschreitet `MAX_OUTPUT_BYTES` (9198 > 8192 B) | `namespaces.py:1579-1621` | REPRODUCED |
| R57-C-03 | P3 | Bughunt-Gruppenschema verspricht `format=markdown` fuer alle 14 Ops; nur `report`/`export` akzeptieren es (R56-23 nur teilweise) | `namespaces.py:386-394` (`_param_meta`) | REPRODUCED |
| R57-C-04 | P3 | Leerzeichen-`query` bei `code_search` liefert `status ok, match_count 0` statt Fehler (leerer String `""` fehlt korrekt) | `tools/search_extractor.py:1099-1129` (`_resolve_query`, Z. 1107) | REPRODUCED |
| R57-C-05 | P3 | Default-Flaeche (65 Legacy-Tools) verschluckt unbekannte Argumente still; kein `ignored_fields`/Hinweis wie im Dispatcher | `_legacy_facade.py:360-465` (kein `_add_ignored`/Read-Tracking) | REPRODUCED |
| R57-C-06 | P3 | `scripts/debug_all_ops.py` laesst nach dem Bughunt-Flow den Temp-Datenordner `debug-ops-bughunt-*` liegen | `scripts/debug_all_ops.py:446` + `bughunt_flow` (`:388-389`) | REPRODUCED |

### R57-C-01 | P3 | `symbols`: `total_lines` CR-only falsch

- **Severity-Begruendung:** sichtbare, stille Metadaten-Falschzahl; Symbol-Zeilen selbst korrekt,
  kein Codebruch → P3.
- **Datei:Zeile:** `tools/symbols_extractor.py:204-208` (`return source.count(b"\n") + 1`),
  Legacy-Zwilling `tools/symbols.py:328-332` (gleiche Formel).
- **Root-Cause:** `_count_lines` zaehlt nur LF. Fuer CR-only-Quellen (tree-sitter Semikolon/
  Altdateien) bleibt die Zeilenzahl 1, obwohl Symbol-Offsets (R55-06) und `overview`
  (`total_lines=6`, R56-11) CR beruecksichtigen.
- **Repro:** `probe4.py` (Scratch, s. u.):
  `ns code_search op=symbols path=cr.py` (Bytes `b"def a():\r    return b()\r\rdef b():\r    return 1\r"`)
- **Beleg:**
  - `ns code_search op=symbols`: `"total_lines": 1, "symbol_count": 2, symbols: a@1-2, b@4-5`
  - LF-Kontrolle derselben Datei: `"total_lines": 6`
  - `ns code_search op=overview` auf CR: `"total_lines": 6`
  - Legacy `code_symbols` Panel auf CR: `total_lines │ 1`
- **Fix-Vorschlag:** `_count_lines` CR-bewusst (z. B. `max(source.count(b"\n"), source.count(b"\r")) + 1`
  oder `len(source.splitlines())`) und im Legacy-Zwilling `tools/symbols.py` dieselbe Funktion nutzen.

### R57-C-02 | P3 | `op=batch` sprengt das 8-KB-Budget bei 10 Sub-Ops

- **Severity-Begruendung:** Vertragsbruch `MAX_OUTPUT_BYTES = 8192` um ~1 KB; Antwort bleibt
  gueltiges JSON und `partial` markiert → P3.
- **Datei:Zeile:** `namespaces.py:1579-1621` (`per_op_budget = max(800, MAX_OUTPUT_BYTES //
  max(1, len(results)) - 80)` und Envelope-Bau ohne Nach-Cap).
- **Root-Cause:** Der Floor `800` gilt pro Eintrag, der Envelope-Overhead (`index/op/ok/status/
  result_truncated`, ~60 B je Eintrag) und der Deckel-Eintrag bei >10 Sub-Ops werden nicht
  eingerechnet. Bei 10 Sub-Ops mit vollem 800-B-Budget: 10×~793 B + Metadaten ≈ 9,2 KB.
  `tests/test_batch_cap.py` prueft nur 8 Sub-Ops (dort 4195–5231 B).
- **Repro:** `probe2.py` Abschnitt L:
  `NS("code_search", op="batch", ops=[{"op":"search","path":REPO,"query":"def ","pattern":"def"}]*12)`
- **Beleg:**
  - `batch 12 search bytes= 9198 status= partial n= 11`
  - `entry_lens= [793, 793, 793, 793, 793, 793, 793, 793, 793, 793, 4]` (4 B = Deckel-Eintrag)
  - Gegenprobe klein: `batch n=8/9/10` (symbols, kleine Ergebnisse) = 4195/4713/5231 B.
- **Fix-Vorschlag:** Budget je Eintrag um den Envelope-Anteil reduzieren (z. B.
  `(MAX_OUTPUT_BYTES - 200) // len(results) - 120`) und nach dem Envelope-Bau einmal
  `_ensure_status(cap_output(...))` bzw. eine Gesamtlaengenpruefung mit Nachkappung der
  groessten Eintraege.

### R57-C-03 | P3 | Bughunt-Schema verspricht `format=markdown` fuer Ops, die es ablehnen

- **Severity-Begruendung:** Schema-/Verhaltens-Widerspruch, sichtbarer Fehler erst beim Aufruf
  → P3. Rest von R56 C-03 / R56-23 (die Enum-Entfernung greift nur bei >=2 verschiedenen Enums).
- **Datei:Zeile:** `namespaces.py:386-394` (`_param_meta`: `len(fmt_enums) > 1` entfernt das Enum
  nur bei uneinheitlichen Op-Enums; Ops **ohne** `format` tragen keinen Fall bei).
- **Root-Cause:** In der Bughunt-Gruppe deklarieren nur `report`/`export` ein `format`-Enum
  (`["json","markdown"]`); alle anderen 12 Ops haben kein `format`-Property. `fmt_enums` hat
  deshalb genau ein Tupel, das Enum bleibt stehen und gilt fuer die ganze Gruppe.
- **Repro:** `probe6.py`:
  `handlers["bughunt"]({"op": "history", "format": "markdown", "project": BASE})` u. a.
- **Beleg:**
  - Schema `bughunt.format`: `{"type": "string", "enum": ["json", "markdown"], "description": "Report format.", "default": "json"}`
  - `history markdown -> error bughunt: op 'history': unsupported format='markdown'; expected an output mode ... or a format this op declares`
  - `pattern markdown -> error`, `stats markdown -> error`, `list markdown -> error`
  - `report markdown -> ok`, `report json -> ok`
  - Code-Gruppe als Kontrolle: `code_graph.format` hat kein Enum mehr (`{"type":"string",
    "description":"op-eigenes format; Werte je Op: op=help query=<op>"}`) — R56-23 wirkt dort.
- **Fix-Vorschlag:** Enum nur behalten, wenn **jede** Op der Gruppe dasselbe nicht-leere
  `format`-Enum traegt (`len(fmt_enums) == 1 and all ops declare format`), sonst entfernen;
  oder fuers Bughunt-Schema dieselbe Logik in `build_tool_specs` anwenden.

### R57-C-04 | P3 | Leerzeichen-`query` bei `code_search` liefert still `ok`/0 Treffer

- **Severity-Begruendung:** stille Null-Trefferliste statt Eingabefehler, aber nur bei
  versehentlich reiner Whitespace-Eingabe und `query` ist laut Schema kein Pflichtfeld → P3.
- **Datei:Zeile:** `tools/search_extractor.py:1099-1129` (`_resolve_query`, Z. 1107 `if query:
  return query` ohne `strip()`; gilt fuer Namespace- und Legacy-Pfad).
- **Root-Cause:** `query="   "` ist truthy, wird als tree-sitter-Query weitergereicht
  (leere Query ist syntaktisch gueltig und matcht nichts). `query=""`/fehlend faellt dagegen in
  den `else`-Zweig mit `"Provide 'query', 'preset', or 'pattern'"`. Kein `note`/`hint` im
  Ergebnis.
- **Repro:** `probe_edges.py` (H), `probe2.py` (H), `probe3.py`:
  `ns code_search op=search path=lf.py query="   "` bzw. `lg code_search path=lf.py query="   "`
- **Beleg:**
  - ns: `{"status": "ok", "path": ".../lf.py", "language": "python", "query": "   ", "match_count": 0, "truncated": false, "results": []}`
  - legacy: `✅ Success`-Panel (kein Fehler, keine Notiz)
  - `query=""`: `"status": "error", "error": "Provide 'query', 'preset', or 'pattern'. ..."`
  - `probe2.out:127/137`: derselbe Unterschied (`ns.search query spaces` ok vs `ns.search.qempty` error)
- **Fix-Vorschlag:** In `_resolve_query` `q = (query or "").strip()` verwenden (`if q: return q`),
  damit reine Whitespace-Eingabe wie fehlend behandelt wird; `pattern` analog.

### R57-C-05 | P3 | Default-Flaeche ignoriert unbekannte Argumente ohne Hinweis

- **Severity-Begruendung:** irrefuehrende Stille (Agent glaubt, das Argument habe gewirkt),
  aber kein falsches Ergebnis und keine Ausnahme → P3. Betrifft die **Default-Flaeche** seit
  0.6.176 (65 Einzeltools); der Dispatcher meldet `ignored_fields` (R8-40).
- **Datei:Zeile:** `_legacy_facade.py:360-465` (`legacy_facade`/`_wrapped` fuehrt kein
  `_ReadTrackingDict` und ruft `namespaces._add_ignored` nie auf; `_arg_problem` prueft nur
  Typ/Enum/required).
- **Root-Cause:** R8-40 (`ignored_fields` fuer ungelesene Felder) und der Read-Tracker leben nur
  im Namespace-Dispatcher (`namespaces._run` Z. 1878-1917). Die Legacy-Fassade reicht das
  Payload-Dict unveraendert an den Handler; unbekannte Schluessel werden von keinem Op gelesen
  und nie gemeldet. Kommentar `_legacy_facade.py:390-392` nennt den Read-Tracker, der hier
  nicht existiert.
- **Repro:** `probe2.py` (I), `probe3.py` / Inline-Probe:
  `catalog["code_symbols"]["handler"]({"path": fx, "bogus_arg": 1})`,
  `catalog["code_search"]["handler"]({"path": fx, "query": "alpha", "depth": 3})`
- **Beleg:**
  - Legacy `code_symbols` mit `bogus_arg=1`: `✅ Success`-Panel, `text` enthaelt weder
    `"bogus"` noch `"ignored"` (1500-Zeichen-Panel unveraendert).
  - Legacy `code_search` mit `depth=3`: keine Erwaehnung von `depth`/`ignored` (Panel ok).
  - Namespace-Kontrolle: `code_search op=search ... bogus_arg=1` →
    `{"status":"ok", ..., "ignored_fields": ["bogus_arg"], ...}`;
    `depth=2` → `"ignored_fields": ["depth"]`.
- **Fix-Vorschlag:** In `legacy_facade` den Payload (wie im Dispatcher) in
  `_ReadTrackingDict`/Kopie an den Handler geben und `ignored_fields` + `hint` nachtragen
  (oder mindestens unbekannte Schluessel gegen `props` melden).

### R57-C-06 | P3 | Screening-Harness laesst Temp-Datenordner liegen

- **Severity-Begruendung:** Hygiene im Testskript, kein Produktverhalten; jeder Lauf
  hinterlaesst ein 700er-Verzeichnis mit Lock + Baseline-Index in `$TMPDIR` → P3.
- **Datei:Zeile:** `scripts/debug_all_ops.py:446` (`tempfile.mkdtemp(prefix="debug-ops-bughunt-")`,
  kein `shutil.rmtree`, kein `atexit`) + `bughunt_flow` (`:388-389`, `delete` entfernt nur die
  Session-JSON).
- **Root-Cause:** Das Skript raeumt die Wegwerf-Session per `delete` weg (Docstring `:328-329`),
  aber nicht das Verzeichnis; `bughunt.delete` laesst `.lock` und `baseline/index.json` stehen.
- **Repro:** Nach dem R57-Screening vorhanden:
  `/dev/shm/debug-ops-bughunt-hs83t2pv/` mit `bughunt/baseline/index.json`,
  `bughunt/baseline/.index.json.lock`, `bughunt/sessions/4cd5adc9-f23.lock` (Session-JSON weg).
- **Beleg:** `find /dev/shm/debug-ops-bughunt-hs83t2pv` (4 Eintraege, Ordner 23:29);
  Live-Datenordner `~/.hermes/plugin-data/agentiker-code-intel/bughunt/sessions` enthaelt
  **keine** `4cd5adc9-f23.json` (kein Produktdaten-Leak; die neue `4da82123-ed9.json` um 23:30
  stammt aus einem anderen Prozess/Achse, nicht aus dem Screening).
- **Fix-Vorschlag:** `try/finally: shutil.rmtree(bh_data_dir, ignore_errors=True)` um Katalog/Flow
  in `main()`.

## Bestand (bekannte offene Punkte, nicht neu gezaehlt)

| Punkt | Status R57 | Beleg |
|-------|-----------|-------|
| R56-32 Commit-Gate Session-Ops (Legacy-Namen) | Testebene gruen; echter Gate-Pfad Achse B | `tests/test_r56_guards_legacy_syntax.py:152-172` (`_session_code_review_seen("s-legacy") is True`) |
| R56-11-Reste CR-Normalisierung (7 Tools) | unchanged/offen | `git diff --name-only v0.6.176..HEAD` enthaelt weder `tools/type_hierarchy.py`, `complexity.py`, `unused.py`, `duplicates_extractor.py`, `search_by_error.py`, `impact.py` noch `metrics.py` |
| `capsule`/`explain` auf Verzeichnis -> `not_regular` | reproduziert | `probe_edges.out:64,85`: `{"status":"error","error":"Cannot read .../sub: not_regular"}` (ns `op=capsule`/`op=explain`; LSP-Datei-Ops melden dagegen korrekt "is a directory, not a file") |
| `scripts/version_check.py` prueft `dashboard/manifest.json` nicht | reproduziert | `SOURCES` (Z. 26-31) hat 4 Quellen ohne manifest; `pre-commit-hook` enthaelt keinen `manifest`-Bezug; manifest-Version ist aktuell 0.6.177 == VERSION (Drift waere also derzeit nicht sichtbar) |
| `CODE_INTEL_POLICY=0` als Kommando-Praefix wirkt nicht | reproduziert | `probe3.py`: `on_grep_guard(command="CODE_INTEL_POLICY=0 grep -n alpha edge.py")` -> `action=block` |
| Commit-Gate sieht Session-Ops aus fremdem Prozess nicht | nicht hier reproduziert (`usage._SESSION_OPS` prozesslokal) | Achse B |
| R55-15 `symbols`-Pattern meldet falsches `truncated`/`partial` | reproduziert (Altbefund) | `probe4.py`/`probe3.py`: `symbol_count 0, total_symbols 2, truncated {"dropped": 2, "of": 2, "hint": "Raise max_results to see the rest."}, status partial, reason_code truncated`; Legacy liefert dagegen `ok` |

## Screening-Auswertung (`/dev/shm/r57_ops.json`)

Meta: `plugin_version 0.6.177`, `catalog_size 79`, `op_count 65`, `mode both`, `fixture_line 245`.
Summary: `ok 77, soft_error 1, error 1, semantisch_auffaellig 3`.

- **Einzige Fehler/semantischen Treffer (bekannt):**
  - `error`: `code_lsp.folding_range` — `unknown op 'folding_range'` (editor-only, Schema-fremd).
  - `soft_error`: `code_search.overview` — Panel-Text enthaelt `error:` im Symbolnamen
    (Klassifizierer-FP).
  - `code_graph.blast_radius`: `None-Felder: depth_note` (bekannt, nullable).
  - `bughunt.report`: `None-Felder: closed_at` — Session war offen; nullable per Design.
  - `code_meta.repo_map`: `None-Felder: focus` — `focus` ist optionales Argument und wird ohne
    Angabe `null`; mit `focus="alpha"` liefert `repo_map` `focus="alpha", personalized=true`
    (`probe6.py`), kein Befund.
- **Diff gegen R56 (`/dev/shm/r56_ops.json`):**
  - 14 neue Eintraege: alle Bughunt-Ops `bughunt.start/scan/finding/list/triage/verify/fix/
    report/export/stats/history/pattern/close/delete`, alle `ok` (Flow gegen Wegwerf-Session in
    `BUGHUNT_DATA_DIR`; `scan preset=all` erzeugte 253 Auto-Findings — erwartet).
  - Sechs R56-Fehler sind weg: `code_graph.call_hierarchy` (Format nicht mehr erzwungen),
    `code_graph.dependency_graph` (`direction` per OP_OVERRIDES gesetzt), `code_meta.framework`,
    `code_meta.repo_map`, `code_review.ui_gap` (`DIR_OPS` erweitert, Pfad jetzt Repo-Ordner),
    `code_lsp.completion` (`None-Felder: character` weg, R56-25).
  - `code_search.overview` soft_error unveraendert (FP).
  - R56-22-Fix bestaetigt: Bughunt-Ops im Katalog + Flow, `DIR_OPS` wirksam.

## Vertraege / Grenzmatrix — geprueft, ohne Befund

- **Deckel (`max_results`/`limit`/`max_files`/`depth`):** `0` = unbegrenzt (overview
  `max_files=0` liefert alle 3 Dateien, `skipped_by_limit: 0`; `max_files=1` liefert 1 Datei
  plus `skipped_by_limit: 2`), `-1` → `error … expects max_results >= 0 — got -1; 0 means
  unlimited`, `1_000_000_000` wird angenommen und normal gekappt, `True` → Typfehler
  (`expects … integer — got bool`), `"5"` → Typfehler. `max_items=0|-1` → leere Liste,
  `dropped == of` (nie `dropped > of`).
- **LSP `line`/`character`:** `line 0/-1/1e9` → `line must be >= 1` bzw. `line … is outside
  … (1..5)`; `character <= 0` → `expects character >= 1`; bool/str → Typfehler; Completion mit
  `character=0` abgelehnt (R56-31).
- **`path`:** `""`/`"   "` → `path='' ist kein Ziel`; nicht existent → `Path not found`;
  Verzeichnis fuer Datei-Op → `not_regular` (Altbefund capsule/explain) bzw. `is a directory,
  not a file` (LSP/Heuristik, Symlink auf Verzeichnis); Verzeichnis-Ops duerfen Symlink-Dir;
  FIFO → `is not a regular file (FIFO, socket or device). Nothing was read` (kein Haenger,
  Frischprozess); Binaerdatei → `Unsupported language …`; `chmod 000` → `unreadable or
  permission denied`; leere Datei → `File is empty (0 bytes).`, `status ok`, 0 Symbole.
- **Formate/Enums:** `format=bogus` in beiden Flaechen `error unsupported format`; `TREE`
  gross geschrieben abgelehnt (Enum case-sensitiv), `fmt=MARKDOWN` akzeptiert (dokumentiert
  R53-12); `call_hierarchy` akzeptiert `json|tree`, lehnt `mermaid` ab; `dependency_graph`
  (`dir`-Pfad im Screening) akzeptiert `json|tree|mermaid`; `fmt=markdown|summary|json` bei
  `code_export` ok, `bogus` Fehler.
- **Unbekannte Ops/Argumente:** unbekannter Op → Fehler mit Op-Liste; fehlender Op: `code_lsp`
  Fehler, `code_search` default `search`; Namespace-`ignored_fields` meldet `bogus_arg`/`depth`;
  Legacy-Flaeche siehe R57-C-05. `op=advanced subop=<fremd>` → Fehler mit `Advanced: -`.
- **Typ-Kollisionen:** bool nie als int/number, str nie als int, int nie als string/path,
  `kinds="function"` (str statt array) → Fehler. `direction=True` → string-Typfehler.
- **`_reconcile_count`:** `count` aus `overview` wird an gelieferte `files` angepasst
  (`count_before_truncation`), `ok_count/failed_count`, `symbol_count`, `match_count` bei
  refactor; Such-`match_count=50` mit 31 gelieferten Treffern + `truncated {dropped: 19, of: 50}`
  ist konsistent (31+19=50).
- **`cap_output`:** `limit >= 35` wird eingehalten (Stub-Minimum 35 B:
  `{"status": "ok", "truncated": true}`); fuer `limit < 35` (0/1/10/34) wird das Limit
  zwangslaeufig ueberschritten (35 B) — `tests/test_r56_limits_edges.py:56` prueft die
  Einhaltung bewusst erst ab `limit >= 256`; kein neuer Befund, aber die Aussage in R56-27
  ("limit=0|10 lieferte mehr als das Limit") gilt nur relativ. JSON bleibt in allen Faellen
  parsebar, `dropped <= of`.
- **`_param_meta`:** `code_graph.format` ohne Enum (R56-23 wirkt fuer unterschiedliche Enums);
  Bughunt-Gruppe siehe R57-C-03.
- **`_hints` (R56-03):** Direktprobe beider Modi: Legacy `code_overview(path=...)` /
  `code_search(query=..., path=...)`, Dispatcher `code_search op="overview" ...` /
  `code_search op="search" ...` in `_guard_message`, `policy._execute_code_message` und
  `on_grep_guard`; `test_r56_guards_legacy_syntax.py` deckt zusaetzlich Nudge und Commit-Gate
  ab (Baseline gruen).
- **`_legacy_facade` (R56-29):** LSP-Datei-Ops melden Verzeichnis als `is a directory, not a
  file` (`test_r56_misc_edges.py:92-105`), Verzeichnis-Scan-Ops bleiben erlaubt; `_arg_problem`
  prueft required/Whitespace/Typ/Enum (R55-08), `fmt` normalisiert.
- **`plugin.yaml`:** `provides_tools` 79 (65 `code_*` + 14 `bug_hunt_*`), Version 0.6.177 ==
  `VERSION` == `pyproject.toml` == `dashboard/manifest.json` == `CHANGELOG.md`.
- **`scripts/health_check.py`:** Moduslogik korrekt (`:463-473`: Default 4 eager
  Einzeltools, `CODE_INTEL_NAMESPACES=1` 7 Dispatcher). Lauf gegen die Repo-Kopie mit
  `CODE_INTEL_PLUGIN_DIR` meldete im isolierten Ad-hoc-Prozess `0/4` (Toolset dort nicht
  geladen), AST-/LSP-Checks gruen — Umgebungsartefakt, kein Produktbefund.
- **Laufzeit-Env / Release-Suite:** Laufzeit-Python 3.14.9 hat kein `pytest` (Dev-Gruppe nicht
  in der Runtime-Env, so dokumentiert in `pre-commit-hook:1080-1085`). `check_runtime_suite()`
  (`pre-commit-hook:1166-1205`) uebergibt `HERMES_RUNTIME_PY/SITE` und setzt
  `HERMES_RUNTIME_OVERLAY` auf `~/.cache/code_intel-runtime-testtools/py3.14-pytest9_1_1`
  (existiert, `.ready`-Signatur == Pins inkl. Rattle-Wheel; `PYTHONPATH=overlay <runtime-python>
  -m pytest --version` → `pytest 9.1.1`). `scripts/run_runtime_suite.sh` bricht nur ohne
  Overlay mit Exit 3 und klarer Anleitung ab. `/dev/shm/r57_baseline_runtime.log` (`No module
  named pytest`, rc=1) ist ein direkter Aufruf des Runtime-Python ohne Overlay, kein Vertrags-
  problem des Hooks.

## Repro-Artefakte (Scratch)

`/home/jo/.hermes/cache/scratch/r57/c/`:
`inspect_catalog.py`, `probe_edges.py`/`.out`/`.err`, `probe2.py`/`.out`, `probe3.py`/`.out`,
`probe4.py`, `probe5.py`, `probe6.py`, `health_default.out`.
Befehlsmuster: `cd <scratch> && H=$(mktemp -d) && env -u PYTHONPATH -u BUGHUNT_DATA_DIR
PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$H TMPDIR=<scratch>
/home/jo/.hermes/hermes-agent/venv/bin/python3 probe_*.py`.
