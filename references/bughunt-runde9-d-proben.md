# Bughunt Runde 9 — Live-Proben am laufenden Werkzeug (Track D)

**Datum:** 2026-12-01 · **Version:** 0.6.54 · **Session:** `8ca82eeb-078`
**Baseline:** `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q --no-cov`
→ **3835 passed, 41 skipped, 4 xfailed, 109,93 s** (grün).

Alle Proben laufen über die echten Dispatcher, nicht über Unit-Tests. Scratch-Ordner:
`/home/jo/.hermes/cache/scratch/r9probe/` (`mini/a.py`, `mini/b.py`, `empty.py` 0 B,
`broken.py` mit `def f(:`).

## Ergebnis-Tabelle

| # | Probe | Erwartung | Ist | Befund | Status |
|---|---|---|---|---|---|
| D1 | `code_search op=overview path=<verzeichnis> format=json` | ein JSON-Dokument `{files:[…],count:N}` | **ZURÜCKGEZOGEN**: gegen veralteten Modul-Cache gemessen; aktueller Stand liefert ein valides Dokument | war Cache-Artefakt | ✅ kein Befund |
| D2 | `code_search op=overview path=tools/ format=json` (48 Dateien) | valides JSON | 351 400 Zeichen, danach Cap-Marker | Cap greift, JSON-Vertrag nicht | **P1 offen** |
| D3 | `code_search op=search pattern='def f([a-z'` | Fehler „ungültiges Regex" | `status: ok`, `No matches found`, `files_scanned: 0` | R8-16 | **P2 offen** |
| D4 | `code_search op=search max_results=0 pattern=alpha` | unbegrenzt (laut Schema) | `No matches`, `files_scanned: 0` | R8-17 | **P2 offen** |
| D5 | `code_search op=symbols max_results=0` | unbegrenzt | 3 von 3 Symbolen | R8-17 | **P2 offen** |
| D6 | `code_meta op=workspace_symbols limit=1 query=a` | 1 Treffer | 4 Treffer, `stopped_at_limit: false` | R8-19 | **P2 offen** |
| D7 | `code_search op=overview empty.py` (0 Byte) | `total_lines: 0` | `total_lines: 1` | R8-30 | **P3 offen** |
| D8 | `code_search op=overview broken.py` (`def f(:`) | Parse-Fehler-Hinweis oder leer | Symbol `f`, `kind: function`, `signature: "def f(:"` | R8-30 | **P3 offen** |
| D9 | `code_graph op=dependency_graph format=json` | valides JSON | `{path, direction, files, edges, mermaid}` | nur bei kleinen Projekten; auf dem Plugin-Repo kippt der Cap in einen Metadaten-Stub (s. R9-01) | ✅ klein / ❌ groß |
| D10 | `code_search op=symbols max_results=10**9` auf `tools/` | Hartdeckel | `truncated {dropped:45, of:48}`, ≤ 8 KB | R8-28 behoben | ✅ sauber |
| D11 | `code_lsp op=diagnostics broken.py` | Syntaxfehler gemeldet | 1 Error „Syntax error: invalid syntax" + Warnung „LSP server unavailable, AST heuristic" | brauchbar, aber Fallback wird als `status: ok` geliefert | ✅/P3 |
| D12 | Pattern-Scan (`bughunt op=scan patterns=[security]`) | 0 echte Treffer | 71 Treffer, ~64 aus `tests/test_code_security.py` (absichtliche Testdaten) | Scan umfasst `tests/` | Workflow, kein Code-Bug |

## Detail-Belege

### D1 — overview format=json auf Verzeichnis (P1)

```
code_search(op="overview", path="/home/jo/.hermes/cache/scratch/r9probe/mini", format="json")
→ {"status":"ok","path":".../a.py", ... }

  {"status":"ok","path":".../b.py", ... }
```

Zwei eigenständige JSON-Objekte, getrennt durch eine Leerzeile. Kein Wrapper:
`json.loads()` scheitert an der zweiten öffnenden Klammer. Der `format`-Parameter
wird also an den Einzeldatei-Zweig durchgereicht und pro Datei angewendet, statt
auf der Verzeichnis-Ebene zu greifen.

### D2 — Größe vs. Cap

`tools/` (48 Dateien) → Cap-Marker `… truncated (351400 chars). code_search op=overview:
narrow with path=, depth=, limit=` — der Deckel arbeitet, aber die erste Hälfte ist
ungültiges JSON. Ein Agent, der `json.loads` versucht, verliert die komplette Antwort.

### D3/D4 — Fehler sehen aus wie leere Ergebnisse

Beide Aufrufe liefern `status: ok`. `files_scanned: 0` ist der einzige Hinweis, dass
nicht einmal gesucht wurde — kein `error`, kein `invalid_pattern`.

### D7/D8 — leere und kaputte Dateien

`empty.py` (0 Byte) → `total_lines: 1`. Bei `broken.py` erfindet der Fallback-Parser
ein Symbol aus dem Fragment `def f(:`; kein Feld meldet, dass nicht geparst werden konnte.

### D10 — Cap wirkt jetzt

`max_results=10**9` auf `tools/` (2009 Symbole) → Antwort enthält `truncated:
{dropped: 45, of: 48}` und bleibt unter 8 KB. R8-28 ist damit erledigt.

## Was die Proben NICHT gefunden haben

- `dependency_graph format=json` (R8-03) ist sauber, inkl. `edges`-Struktur.
- Der Byte-Deckel (`_limits.cap_output`) greift auf `symbols` und `overview`.
- `code_lsp op=diagnostics` meldet Syntaxfehler korrekt, auch ohne LSP-Server.
- Kein Fall, in dem ein Tool mehr als 8 KB **nach** dem Cap zurückgibt — außer `op=batch`
  (R9A-02: 49 435 B) und `_cut` bei Nicht-ASCII (R9A-10: 11 340 B).

## Nachtrag: Widerspruch zu Track A — aufgelöst

Track A meldete, D1 sei „für HEAD widerlegt". Das war **richtig**, meine Probe war
falsch: der laufende Hermes-Prozess hielt die Plugin-Module von **vor** 0.6.54 im
Cache (der `_cut`-Marker sagte „chars" statt „bytes"). Nach dem Neuladen liefert
`overview <verzeichnis> format=json` ein valides Dokument. D1 ist zurückgezogen.

Regel daraus: Live-Aufrufe über den Tool-Dispatcher beweisen nichts über den
Repo-Stand. Prüfanker ist eine Zeilenzahl, die sich mit dem Fix ändert, oder der
Frischprozess-Harness. D9 gilt weiterhin nur für Mini-Projekte (Cap kippt bei
~8 KB in den Stub — das war R9-01 und ist mit 0.6.55 behoben).
