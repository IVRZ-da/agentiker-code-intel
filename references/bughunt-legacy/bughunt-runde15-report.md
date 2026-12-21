# Bug-Hunt Runde 15 — Scout auf Scout (Stand 0.6.47)

Datum: 2026-12-08 · Session `2fb1be78-27f` · Projekt `/home/jo/dev/plugins/scout`
Basis: 0.6.47 (`a26afdd`), Suite 3739 passed / 8 skipped · Diff-Fenster `b1ea83e..HEAD`

## Vorgehen

1. **Scan als Vorsortierung** (preset=all): 6598 Roh-Treffer, 500 gespeichert,
   6098 abgeschnitten. Der Selbst-Scan traf fast ausschließlich die eigenen
   Test-Fixtures und CLI-Skripte. Wichtig: Die Live-Session lief noch mit
   **gecachten 0.6.46-Submodulen** — die 392 `tests/`-Findings standen als
   P0/P1/P2, obwohl `_capped_severity('P0', '.../tests/...')` im Frischprozess
   `P3` liefert. Betriebsfolge: neue Scan-Logik gilt erst im nächsten
   Gateway-Prozess. Alle 500 Treffer wurden als `false_positive` triagiert
   (Rausch-Scan, keine Befundquelle).
2. **Diff-Inventur** `b1ea83e..HEAD`: 58 Dateien, 3357 Zeilen. Prüfpriorität
   nach Schadenswirkung, nicht nach Dateireihenfolge.
3. **Drei Tiefenanalysen** (`delegate_task`, parallel): Pattern-Store,
   Scan-Kette, analysis/Dispatcher/research.
4. **Grenzargument-Proben** im Frischprozess (Handler direkt, eigenes
   `SCOUT_DATA_DIR`): 5 Befunde, die keine Analyse gefunden hatte.
5. **Gegenprobe**: Jeder P1/P2 wurde nachgestellt. Was sich nicht reproduzieren
   ließ, steht in der Verwurf-Liste.

## Befunde

### P1 — falsches Ergebnis bei normalem Aufruf / Werkzeug tot

| ID | Datei:Zeile | Befund | Beleg |
|---|---|---|---|
| R15-01 | `shared/grep_batch.py:906` | Budget-Zweig im Chunk-Loop nutzt `return` statt `return results` → `None`; `batch_grep_scans` ruft `.get()` → Scan endet mit AttributeError | `_TOTAL_BUDGET_FACTOR=0` + 2 Glob-Gruppen → `rueckgabe: None`, `status_keys: ['T1']`; natürlich mit `timeout=1` auf großem Baum |
| R15-02 | `analysis/tools/perf_sec.py:142` | `sections_completed` fehlt im except-Zweig → `None == 0` ist False → `fmt_ok` | Dispatch wirft → `{status: ok, ok: true, sections: {}, summary.error: 'executor kaputt'}` |
| R15-03 | `analysis/tools/review.py:50` | `*_error`-Keys sind von echten Null-Sektionen nicht unterscheidbar; kein `sections_completed`/`degraded` im Tool | ohne code_intel → `status=ok`, „0 Dateien | +0 -0", „Security: 0 Findings" |

### P2 — falsches Ergebnis in Randfällen / stiller Verlust

| ID | Datei:Zeile | Befund | Beleg |
|---|---|---|---|
| R15-04 | `bughunt/bughunt_hooks.py:362` | `_strip_code_comment` kennt keine String-Literale: `//` in URL, `#` in `--grep=#` schneidet das echte `shell=True` ab → P0 wird auf P3 gedeckelt | `subprocess.run([f"curl http://{host}/api"], shell=True)` → `verify=False` |
| R15-05 | `bughunt/tools/scan.py:526` | Severity doppelt berechnet: Gegenprobe wirkt nur im gespeicherten Finding, Antwort/Summary lesen die Kandidaten | Antwort `P0`, Session `P3`, Summary `[P0] P0: 1 Treffer` |
| R15-06 | `analysis/tools/perf_sec.py:235` | `analysis_security` ignoriert `pattern_store_error`/`incomplete` → „ok, 0 Vulnerabilities" bei kaputtem Store | Store kaputt → `status=ok`, `vulnerabilities_found=0`, `degraded: null` |
| R15-07 | `shared/grep_batch.py:906` | Abbruch lässt Patterns ohne Status; Runner meldet sie als „Keine Treffer", `incomplete` bleibt false | `status_keys: ['T1']` bei zwei Patterns; nach R15-01-Fix sichtbar |

### P3 — unsauber, latent, irreführend

| ID | Datei:Zeile | Kurz |
|---|---|---|
| R15-08 | `bughunt/tools/scan.py:490` | `timeout=1e9` → OverflowError; Handler deckelt nicht (Schema-Maximum nur im Dispatcher) |
| R15-09 | `analysis/tools/review.py:64` | `include_security=false` erfindet „Security: 0 Findings" |
| R15-10 | `analysis/tools/report.py:40` | `recommendations` nicht normalisiert → `"kein Array"` zählt 10 Zeichen |
| R15-11 | `analysis/tools/report.py:45` | `finding_count` zählt bei Objekt-Payload Schlüssel statt Funde |
| R15-12 | `analysis/tools/report.py:53` | Persistenz schreibt leere `summary`/`path` → `analysis_trend` blind |
| R15-13 | `analysis/tools/perf_sec.py:122` | `findings`-Key nur bei Hot-Path-Treffern; Vertrag nur im Fehlerfall stabil |
| R15-14 | `analysis/tools/perf_sec.py:133` | Fehllauf wird als erfolgreiche Analyse persistiert (`path=/tmp | findings=0`) |
| R15-15 | `namespaces.py:210` | `depth` max=5 beworben, `architecture` weist 5 ab (Grenzen kein Union) |
| R15-16 | `research/tools/search.py:445` | `record_status='not_found'` wird von `fmt_research_status` zu `error` überschrieben |
| R15-17 | `bughunt/tools/scan.py:361` | `fixture_findings_count=0` bei `auto_add_findings=false` |
| R15-18 | `bughunt/tools/scan.py:267` | Fixture-Zusatz erscheint auch bei Gegenprobe-Degradierung |
| R15-19 | `bughunt/bughunt_hooks.py:308` | `added+dropped+capped != candidates` (Gegenprobe/Dubletten ungezählt) |
| R15-20 | `bughunt/tools/scan.py:505` | `allow_file` in der Fehlermeldung angeboten, im Schema nicht deklariert |
| R15-21 | `bughunt/tools/scan.py:184` | `_tree_too_large` zählt node_modules/.git mit (Excludes ignoriert) |
| R15-22 | `bughunt/tools/scan.py:175` | `max_files=-1` → „>-1 Dateien" statt Wertfehler |
| R15-23 | `shared/patterns.py:484` | Migrationsmarker außerhalb des Locks → paralleler Doppel-Lauf (latent, 2 Threads belegt) |
| R15-24 | `shared/patterns.py:522` | `dropped`-Pfad setzt Marker nie → pro Aufruf eine Kopie (latent) |
| R15-25 | `shared/patterns.py:472` | `migrate_bughunt_custom_patterns` hat keinen Produktionsaufrufer (Docstring behauptet Aktivierung) |
| R15-26 | `shared/patterns.py:280` | Content-Dedupe verwirft neue Severity/`fix_description` |
| R15-27 | `shared/patterns.py:103` | Neuanlage ignoriert umask (immer 0644; bestehende Dateien unberührt) |
| R15-28 | `shared/patterns.py:59` | OSError (Permission/FileNotFound/IsADirectory) läuft am Statuskanal vorbei |
| R15-29 | `shared/patterns.py:61` | Store-Liste mit Nicht-Dict-Elementen → `AttributeError` statt `PatternStoreCorrupt` |
| R15-30 | `bughunt/bughunt_hooks.py:750` | Deduktion fängt nur `ValueError`; `PatternStoreCorrupt`/`TimeoutError` brechen ab, Signal fehlt |
| R15-31 | `bughunt/core/patterns.py:106` | bughunt-Lock ohne Timeout/Reentranz (Shared-Store seit R14-11 gehärtet) |
| R15-32 | `bughunt/core/patterns.py:78` | fd-Leck bei `fdopen`-Fehler, kein Verzeichnis-fsync |
| R15-33 | `bughunt/core/patterns.py:365` | zweiter Korruptionsfall überschreibt `.bak` des ersten; Politik gegenläufig zum Shared-Store |

### INFO

| ID | Datei:Zeile | Kurz |
|---|---|---|
| R15-34 | `namespaces.py:55` | `_OP_DESC_LIMIT=34` mit dem 18k-Budget nicht begründet. **Korrektur nach Gegenprobe (0.6.49):** die Messung der Analyse (45→15.288) war unvollständig — mit `allow_file` und voller Dispatcher-Serialisierung sind es 45→18.367; 34→17.196. Gelöst mit 38→17.710. |
| R15-35 | `analysis/tools/graph_patterns.py:329` | `# pragma: no cover — dead code` auf regulär erreichbarem Zweig |
| R15-36 | `bughunt/tools/scan.py:56` | toter Zweig in `_is_fixture_file` (immer False) |

## Verwurf-Liste (geprüft, kein Befund)

- **Reentranz des Shared-Store-Locks**: `threading.local`-Zähler greift; verschachtelter
  `save_pattern` liefert sofort, zweiter Thread bekommt kontrolliert `TimeoutError`.
- **Lock-Freigabe auf Fehlerpfaden**: `depth == 0` nach Exception/Timeout.
- **`_save_patterns` außerhalb des Locks**: keine Aufrufer außerhalb von `_store_lock`.
- **`created_at`-Verlust nach `delete_pattern` + expliziter ID**: nicht reproduzierbar.
- **Lost Update bei parallelen `increment_match_counts`**: 4×25 → exakt 100.
- **Datei wird während des Schreibens von außen ersetzt**: attraktiv atomar; nur
  nicht-kooperierende Schreiber (ohne Lock) verlieren — außerhalb des Vertrags.
- **Dedupe-Index vs. `is_same_finding`**: 4 Kandidaten, 3 Dubletten + 1 neu — identisch
  zur alten O(n²)-Semantik, inkl. `column==0`-Wildcard.
- **Cap-Zählung bei Dubletten**: `auto_total - duplicates - created` bleibt konsistent.
- **`_remaining_timeout` selbst**: liefert 0 nur bei abgelaufener Deadline; beide
  `_run_single`-Stellen behandeln das korrekt (der Fehler ist das nackte `return`).
- **`_verify_command_injection` bei relativen/CRLF/Nicht-Python-Dateien**: fail-open (True).
- **`require_exists=True` auf selbst erzeugten Pfaden**: keines der sechs Tools schreibt
  in den Pfad; `watch` behält eigenes `os.path.exists`.
- **Schema-Union `[object,array]`**: überlebt das Merging, Typfehler greift korrekt.
- **`_range_errors` mit bool/float/None**: bool wird übersprungen, float fällt vorher in
  den Typfehler; `minLength` deklariert derzeit kein Schema.
- **uuid5-Kollision der 8 Zeichen**: 20.000 synthetische Namen → 0 Kollisionen.
- **`_OP_DESC_LIMIT=34` schneidet Ops auf identische Präfixe**: geprüft, keine
  Doppelung, keine leere Beschreibung.
- **`record_status=error` bricht Konsumenten**: einziger Konsument liest `ok`.
- **`get_scan_summary` vs. gespeicherte Severity**: nach dem zentralen Deckel konsistent
  (R14-03 hält) — die neue Divergenz kommt allein aus der Gegenprobe (R15-05).

## Severity-Kalibrierung

- **P1**: falsches Ergebnis bei normalem Aufruf oder Werkzeug tot (falsches „ok" bei
  Ausfall, Scan-Absturz).
- **P2**: falsches Ergebnis in erreichbarem Randfall oder stiller Verlust von
  Befundqualität (P0→P3, Statusverlust, „0 Vulnerabilities" bei kaputtem Store).
- **P3**: unsauber, latent oder irreführend; kein Verlust im heutigen Betrieb.
- **INFO**: Mess-/Doku-Korrektur.

Die beiden Migrations-Befunde (R15-23/24) sind inhaltlich P2-Kandidaten, aber heute
latent, weil `migrate_bughunt_custom_patterns` keinen Produktionsaufrufer hat (R15-25).
Mit dem ersten echten Aufruf sofort hochziehen.

## Nächste Schritte (Reihenfolge)

1. R15-01 + R15-07 zusammen: `return results`, offene Patterns auf `timeout`, try/except
   um den Runner mit `incomplete: true`.
2. R15-04: `_strip_code_comment` mit Quote-Zustand; Regressionstest für URL/`#`-String.
3. R15-05 + R15-18: Gegenprobe in den zentralen Deckel ziehen, `cap_reason` führen.
4. R15-02/03: Ausfall-Erkennung vereinheitlichen (perf_sec, review, security) — eine
   gemeinsame `_dispatch_failed()`-Hilfe statt drei Kopien.
5. R15-23/24/25: Migration idempotent machen und entscheiden, ob der Pfad aufgerufen wird.
6. Restliche P3 in einer Welle; R15-31/32/33 als BuGHunt-Shared-Parität (eine
   Implementierung für beide Stores).
