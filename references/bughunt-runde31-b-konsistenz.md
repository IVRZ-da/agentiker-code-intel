# Bughunt Runde 31 — Probe B: Cross-Op-Konsistenz

Datum: 2026-12-05 · Messebene: Live-Dispatcher (Plugin 0.6.88, unveraendert) **plus**
Frischprozess (`env -u PYTHONPATH PYTHONPATH=/home/jo/.hermes/plugins`) fuer den Mechanismus.
Fixture: 2 Python-Dateien, 4 Symbole, **2 Aufrufstellen** von `target` (`core.py:12`, `user.py:5`)
und eine Import-Zeile (`user.py:1`). Erste Zeile jeder Probe: aufgeloeste Wurzel.

Fixtures (identischer Inhalt, drei Lagen):

| Lage | Pfad | Zweck |
|---|---|---|
| Git-Projekt | `/dev/shm/r31/proj` (mit `.git`) | Positivkontrolle |
| ohne Git | `/dev/shm/r31/nogit` | Gegenprobe „braucht es einen Marker?" |
| unter scratch | `/home/jo/.hermes/cache/scratch/r31/proj-home` | Betriebsfall: Agenten-Fixture |
| unter scratch | `/home/jo/.hermes/cache/scratch/r31/b-consistency` | Erstmessung |

## Messung

| Op | `/dev/shm/r31/nogit` | `…/scratch/r31/proj-home` |
|---|---|---|
| `code_lsp references` (core.py:1) | 4 Referenzen / 2 Dateien, `method: lsp` | **1109 Referenzen / 763 Dateien**, `method: fallback_text`, `status: partial` |
| `code_graph callers` (target) | `caller_count: 2` | **`callers: []`**, Hinweis „Use code_references" |
| `code_graph impact` (target) | `reference_count: 2`, 2 Dateien | **`reference_count: 0`**, `risk_level: low`, `confidence: low` |
| `code_search capsule` (target) | `reference_count: 2`, 2 Dateien | **`reference_count: 0`**, `top_references: []` |
| `code_search symbols` (core.py) | 5 Symbole, `target@1` | identisch (5, `target@1`) |
| `code_lsp definition` (user.py:5) | `core.py:1`, `method: lsp` | `core.py:1` (korrekt) |

`.git`-Gegenprobe: `/dev/shm/r31/proj` mit und `/dev/shm/r31/nogit` ohne `.git` liefern
**beide** die korrekten Werte — ein Projektmarker ist nicht die Ursache.

## Befunde

### R31-B1 (P1) — Die „Workspace-Wurzel" kapert jeden Scan; `callers`/`impact`/`capsule` melden dann 0

`lsp/heuristics.py:316` (`_ast_fallback_references`) nimmt
`root = _find_workspace_root(file_path)`. Fuer
`/home/jo/.hermes/cache/scratch/r31/proj-home/core.py` liefert das
**`/home/jo/.hermes/cache/scratch`** — der Marker ist eine `package.json` im Scratch-Root,
darunter liegen **5470 Eintraege**. Frischprozess-Beleg:

    {"path": "…/scratch/r31/proj-home/core.py", "workspace_root": "…/scratch",
     "rg_refs": 1123, "rg_files": 769, "walk_files_count": 5000}
    {"path": "/dev/shm/r31/nogit/core.py", "workspace_root": "/dev/shm/r31/nogit",
     "rg_refs": 4, "rg_files": 2, "walk_files_count": 2}

Zwei Folgen aus derselben Wurzel:

1. `code_lsp references` liefert **1109 Treffer aus 763 Fremddateien** (`status: partial`, aber
   ohne Feld, das den Scanbereich nennt). Ein Agent, der „wer nutzt `target`" fragt, bekommt
   fremde Scratches — inkl. `…/r30/staleness.py`.
2. `callers`/`impact`/`capsule` scannen denselben Baum und finden die Aufruferdatei nicht mehr
   (Budget `max_files`), Antwort `status: ok` mit **0**. `impact` setzt dabei `risk_level: low`.

Root-Cause: `R29-06` hat genau diese Klasse in `_ast_fallback_definition` gefixt
(`lsp/heuristics.py:241`: `root = str(Path(file_path).resolve().parent)`), aber die
Geschwisterfunktion nicht. Der Fix wurde als Einzelfall behandelt, nicht als Fehlerklasse —
die Regel „nach dem Fix alle Stellen mit derselben Signatur suchen" hat hier nicht gegriffen.

Fix-Skizze: Scan-Wurzel im Fallback **immer** `Path(file_path).parent` (bzw. der naechste
Projektmarker **oberhalb der Datei**, nicht der erste im Elternbaum), und `references` meldet
den benutzten `scan_root` im Payload. `callers`/`impact`/`capsule` brauchen denselben Root —
sie rufen `_find_workspace_root` ueber `_rg_search`/`call_hierarchy`.

### R31-B2 (P3) — `capsule.top_references[].lines` enthaelt `[null]`

`tools/capsule.py:88`:

    "lines": [loc.get("line") for loc in locations[:3]],

LSP-Locations tragen `range.start.line`, kein Top-Level `line` — das Feld ist deshalb immer
`[null]`. Belegt in beiden Fixtures: `{"file": ".../core.py", "lines": [null], "count": 1}`.
Der Agent weiss damit **dass** eine Datei referenziert, aber nicht **wo**. Der bestehende Test
(`tests/test_custom_tools.py:157/195`) mockt `_capsule_get_references` mit einer Liste von
Dateinamen und prueft die echte Form deshalb nie.

Fix-Skizze: `line` aus `range.start.line` ableiten (+1 in die 1-basierte Konvention),
Test mit einer echten LSP-Location.

### R31-B3 (P3) — 0- und 1-basierte Zeilen im selben Payload

`capsule` liefert `line: 1` (1-basiert) und daneben
`definition.range.start.line: 0` / `character: 4` (0-basiert, LSP-Rohform). `symbols` liefert
`line: 1`. Wer die Range eines Payloads weiterverwendet (z. B. an `code_lsp line=`), landet eine
Zeile zu frueh. Entweder Range auf 1-basiert normalisieren oder ein Feld `line_base` setzen.

## WIDERLEGT

| Verdacht | Gegenbeleg |
|---|---|
| Fehlendes `.git` macht `callers` blind | `/dev/shm/r31/nogit` (ohne `.git`) liefert 2 Aufrufer |
| `symbols`/`definition` sind ebenfalls kaputt | beide liefern auch unter scratch korrekt (`target@1`, `core.py:1`) |
| `references` zaehlt die Deklaration als Aufruf | `callers` filtert korrekt; die 4 Referenzen sind def+import+2 Aufrufe |
| `impact` findet Referenzen, nur `callers` nicht | beide 0 unter scratch, beide 2 unter `/dev/shm` — dieselbe Ursache |
| `/dev/shm` ist der Unterschied (anderes Dateisystem) | `/home/jo/.hermes/cache/scratch/r31/proj-home` ist der Gegenfall bei gleichem FS |
