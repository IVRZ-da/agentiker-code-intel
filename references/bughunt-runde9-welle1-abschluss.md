# Bughunt Runde 9 — Welle 1 (Abschluss)

**Release:** 0.6.56 · **Session:** `8ca82eeb-078` · **Projekt:** `/home/jo/.hermes/plugins/code_intel`
**Ausgangslage:** 6 P1 aus Runde 9 (R9-02 wurde zurückgezogen, siehe unten).

## Bilanz

| ID | Befund | Fix | Beleg |
|---|---|---|---|
| R9-01 | `cap_output` ersetzte die ganze Antwort durch einen Metadaten-Stub | dreistufig: `max_items` → rekursives Schrumpfen (binäre Suche) → Stub nur bei Skalar-Dicts; Strings > 80 Zeichen werden gekürzt, `_cut` schneidet byteweise | `tests/test_output_cap_nested.py` (9), `test_output_cap.py` (10) |
| R9-03 | schema-konformer `direction`-Wert ergab leere Antwort | Enums beim Schema-Merge vereinigt; Handler lehnt fremde Werte mit Klartext-Fehler ab | `tests/test_call_hierarchy_contract.py` (4) |
| R9-04 | `unused_finder` auf falschem Pfad = „Projekt sauber“ | Existenz-Check vor dem Scan → `status: error`; Erfolgsfall mit `status: ok` | `tests/test_error_contracts.py` (3), `test_code_unused_finder.py` angepasst |
| R9-05 | `health_check.py` crashte an der Panel-Ausgabe, Report wurde nie gedruckt | `set_output_mode("json")` + `render_report()` druckt jetzt wirklich, Exit 1 bei critical | `tests/test_scripts_gates.py` (10) |
| R9-06 | `version_check.py` gab nie etwas aus, prüfte `VERSION` nicht | Ausgabe in allen Zweigen, `VERSION` in den Quellen, Exit 2 wenn nichts parsebar | `tests/test_scripts_gates.py` |
| R9-07 | Coverage-Gate konnte keinen Commit verhindern | `main` wertet `check_coverage` aus; fail-closed bei Timeout/fremdem Exit/fehlendem Report | `tests/test_coverage_gate.py` (8) |
| R9-08 | stille Schreiber (Symlink, Emoji-Offset, CRLF, latin-1, halbe Renames) | `_offsets.py` (Splitter, UTF-16-Spalten, Kodierung) + Symlink-Kette in `_write_guard`; `_apply_workspace_edit`, `_apply_edits_by_file`, `code_format`, CLI-Fallback umgestellt | `tests/test_edit_offsets.py` (17), `test_write_guard.py` (+4) |
| R9C-12 | Cap-Hinweis nannte `limit=`, das es in `code_search` nicht gibt | Hinweis kommt aus dem Schema des Ops (`_narrow_fields`) | `test_call_hierarchy_contract.py::TestCapHint` |

## Messwerte (frischer Prozess, `scratch/r9probe/dispatch_probe.py`)

| Op | vorher | nachher |
|---|---|---|
| `code_graph op=dependency_graph format=json` | 188 B Stub, 0 Kanten | 7.681 B, 246 Dateien, Kanten vorhanden |
| `code_meta op=export format=json` | 175 B Stub, 0 Symbole | 7.140 B, `total_symbols` 16 078 |
| `code_search op=overview <dir> format=json` | 171 B Stub, 0 Dateien | 7.477 B, `count` 50, Dateien enthalten |
| `code_search op=symbols max_results=10**9` | 8 KB, Cap | 5.321 B, `truncated` sichtbar |

## Testsuite

`env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q --no-cov`
→ **3890 passed, 41 skipped, 4 xfailed** (vorher 3835 passed; +55 Tests).

## Korrektur: R9-02 zurückgezogen

Meine Live-Probe „`overview <verzeichnis> format=json` liefert mehrere
JSON-Objekte“ traf den **veralteten Modul-Cache** des laufenden Gateways (der
`_cut`-Marker sagte noch „chars“ statt „bytes“). Gegen den aktuellen Stand
liefert der Op ein valides Dokument — im laufenden Prozess und im
Frischprozess-Dispatch. Track A hatte recht. Konsequenz: Live-Aufrufe über den
Tool-Dispatcher beweisen nichts über den Repo-Stand; Prüfanker ist eine
Zeilenzahl, die sich mit dem Fix ändert, oder der Harness.

## Umgebungsbefund (neu, außerhalb des Plugins)

Die aktive Runtime-venv (`installs/33896eb7…/environments/a3a815b7…/venv`) hatte
**keine** AST-Pakete — 16 Environments liegen dort, nur zwei waren vollständig.
Nach `uv pip install` in die aktive venv liefen alle Ops sofort. Das ist die
R8-01-Klasse: `hermes pm repair` schreibt in die *recorded*, nicht in die
*aktive* Umgebung.

## Offen (Welle 2–4)

Aus Runde 9 bleiben 36 Befunde: P2 (Ausgabe-Verträge, `max_results`-Semantiken,
`op=batch` am Deckel vorbei, LSP-Lebenszyklus, Hook-Fail-open) und P3. Aus
Runde 8 sind weiterhin 35 offen (R8-06…R8-27, R8-30…R8-43), davon sind R8-06/07/08
mit Welle 1 teilweise erledigt (Symlink-Kette, Offsets, Encoding) — die
vollständige Verifikation steht in der Welle-2-Vorbereitung an.
