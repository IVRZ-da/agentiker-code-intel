# Bughunt Runde 12 — Regression der R11-Fixes (t1)

Datum: 2026-12-02
Methode: Frischprozess-Harness (`/home/jo/.hermes/cache/scratch/r12_regression.py`,
build_catalog + Registry-Mock + dispatch), plus zwei gezielte pytest-Läufe.
Kein Glauben an Commit-Botschaften — jede Behauptung einzeln nachgemessen.

## Ergebnis: 7 von 8 halten, ein Restbefund

| Pattern | Behauptung im Commit | Messung | Urteil |
|---|---|---|---|
| R11-01 comment_ratio | durch total_lines geteilt | `comment_ratio=0.7581`, 62166/82006 = 0.7581 | **hält** |
| R11-03 unused_finder noqa | 159 -> 0 Treffer | `total_unused=0` auf dem Re-Export-Hub code_tools.py | **hält** |
| R11-05 symbol_count | auch im Leerfall vorhanden | `symbol_count=0` vorhanden, keys vollständig | **hält** |
| R11-08 capsule | Fehlertext + Doku | `op 'capsule' requires line (got: path, symbol; unbekannt: symbol)` | **hält** |
| R11-11 batch_refactor latin-1 | status partial + skipped_files | `status=partial`, `files_scanned=0`, `skipped=[{reason: not utf-8 decodable — ast-grep ski…}]` | **hält** |
| R11-02/R11-04 health_check | DEGRADED -> ATTENTION | exit=0, keine Zeile mit DEGRADED/MISSING/FAILED | **hält** |
| R11-07 validate_gate | Allowlist, grün | exit=0, `✅ 14/15 Checks grün (Allowlist: security scan)` | **hält** |
| R11-09 LSP-Heartbeat | WARNING -> debug | Plugin-seitig 0 WARNING-Zeilen, **aber** pylsp schreibt weiter Tracebacks | **teilweise** |

Zusätzlich bestätigt: **R11-10 ist erledigt.** Tree-sitter ist in der aktiven
Runtime-venv vorhanden — `code_search op=overview` liefert 120 Symbole,
`code_lsp op=document_symbols` liefert 157 Symbole in 1387 ms.

## Die beiden Test-Fixes

| Pattern | Vorher | Jetzt |
|---|---|---|
| R11-12 xdist-roter Fallback-Test | `-k r10 -n1` = 1 failed, 98 passed | `-k r10 -n1` = **99 passed** in 28,75 s |
| R11-13 Concurrency-Timeout | voller Lauf mit cov rot, Test braucht 12,2 s bei join 10 s | einzelner Test mit cov **1 passed** in 32,82 s, join jetzt 30 s |

## Restbefund R12-A: Heartbeat pingt eine nicht angekündigte Methode

`lsp/bridge/server.py:677-709` nutzt `textDocument/documentLink` mit leerer URI
als Lebenszeichen. pylsp bietet die Methode nicht an und antwortet -32601;
R11-09 hat nur das Plugin-Log auf `debug` gestellt. Der Traceback entsteht
serverseitig und landet weiter im LSP-stderr:

```
pylsp_jsonrpc.exceptions.JsonRpcMethodNotFound: Method Not Found: textDocument/documentLink
(3x in code_intel_lsp_python_code_intel_fcac5f1b.stderr.log aus einem einzigen
 code_lsp-Aufruf um 14:40:58)
```

Eigene WARNING-Zeilen: 0 — der Fix greift also wie deklariert. Offen bleibt die
Ursache: ein Heartbeat sollte den Prozessstatus prüfen (`proc.poll()`) oder eine
Methode aus den angekündigten Capabilities wählen, statt den Server in einen
Fehlerpfad zu zwingen. Sev P3 (Log-Rauschen, kein Funktionsfehler).

## Fazit

Die R11-Fixes sind nicht nur behauptet, sondern messbar wirksam: sieben von acht
halten im Frischprozess, die beiden Test-Fixes sind unter xdist und Coverage grün.
R11-10 ist erledigt. Ein Restbefund aus R11-09 bleibt als P3 offen (Heartbeat-
Methode), weil dort nur das Symptom Log-Level behandelt wurde, nicht die Ursache.
Die vier Store-Einträge der Vorrunde sind damit Status-Drift und werden in t5
auf `verified` gezogen.
