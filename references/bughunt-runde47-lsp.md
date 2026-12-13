# Bughunt Runde 47 — LSP-Gruppe (R45-B-05, R45-B-06)

Messbasis: Worktree auf `eb60b57` (= 0.6.129, ohne diese Fixes) gegen den
Arbeitsbaum, beide im Frischprozess mit
`PYTHONPATH=/dev/shm/r47alt-parent` bzw. `/home/jo/dev/plugins`,
`env -u PYTHONPATH -u SCOUT_DATA_DIR`, JSON-Ausgabemodus.

## R45-B-05 — `last_failure()` ohne Methodenfilter

`lsp/bridge/server.py:1103` gab den **jüngsten** Fehlschlag zurück, egal zu
welcher Methode. pylsp beantwortet `textDocument/documentLink` (Heartbeat) mit
`-32601`. `completion` und `folding_range` lasen diesen fremden Fehler als
eigenen Timeout und rieten „retry once before trusting this; the request timed
out", obwohl der Server geantwortet hatte.

Fix:
- `_note_failure(kind, message, method=None)` schreibt die Methode mit; alle
  Aufrufer in `_send_request` (rpc_error, unsupported_method, timeout, died)
  übergeben sie.
- `last_failure(max_age, method=None, include_unsupported=False)`:
  - mit `method` → nur Einträge dieser Methode,
  - ohne `method` → `unsupported_method` zählt nicht (sie stammt fast immer vom
    Heartbeat),
  - `include_unsupported=True` für Aufrufer, die den -32601 selbst sehen wollen.
- `completion.py` fragt jetzt `method="textDocument/completion"` bzw.
  `"textDocument/foldingRange"` und formuliert den Hinweis nach `kind`:
  „retry … timed out" nur bei `timeout`/`died`, sonst
  „the language server reported <kind>; asking again will not change it".

## R45-B-06 — unlesbar/FIFO/Symlink-Verzeichnis → `ok` mit falscher Ursache

Ist/Soll, echte Handler (`lsp.handlers`) mit laufendem pylsp:

```
IST (eb60b57)
document_symbols/chmod000: {"status": "ok",
  "note": "No document symbols returned (LSP server may not support textDocument/documentSymbol)"}
definition/symlink-dir:    {"status": "ok", "warning": "Unsupported language for …/realdir"}
[stderr] code_intel.lsp.bridge.server: open_document: failed to read …/locked.py

SOLL
document_symbols/chmod000: {"status": "error",
  "error": "code_document_symbols: cannot read …/locked.py — unreadable or permission denied.
            This is NOT an empty/unanalysable file."}
definition/symlink-dir:    {"status": "error",
  "error": "code_definition: …/linkdir is a symlink to a directory, not a file."}
```

Fix: `_legacy_facade` hängt jetzt auch an `lsp/handlers._register_lsp_tool` —
dieselbe Pfadprüfung wie bei den AST-Tools (leer, FIFO/Socket, unlesbar,
Symlink auf Verzeichnis). Ein echtes Verzeichnis bleibt erlaubt, weil
`code_workspace_symbols` es als Anchor nimmt.

## Nicht in dieser Runde

`lsp_error`/`hint` in `heuristics.empty_lsp_answer` und `tools_core._with_lsp_note`
profitieren automatisch vom Methodenfilter, formulieren aber weiterhin
„LSP request failed (<kind>)" — geprüft, kein Widerspruch zum Befund.
