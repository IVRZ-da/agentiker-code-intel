# Bughunt Runde 9 — Welle 2 (Abschluss)

**Release:** 0.6.57 · **Projekt:** `/home/jo/.hermes/plugins/code_intel`
**Leitfrage:** Sieht der Agent den Unterschied zwischen „nichts gefunden“ und „kaputt“?

## Bilanz

| Punkt | Befund | Fix | Beleg |
|---|---|---|---|
| R8-16 | Ungültige Query → „No matches“, `files_scanned: 0` | `_search_single_file` gibt den Parser-Fehler zurück; der Verzeichnis-Scan meldet `status: error` | `test_error_contracts.py::TestInvalidQuery` (3) |
| R8-16 (Korrektur) | Befund war falsch diagnostiziert: `pattern` ist **kein** Regex, sondern Substring-Filter | Leer-Antwort bleibt korrekt, trägt aber `mode: text-filter` + Hinweis | dito |
| R9C-03 | Handler mit eigenem `json.dumps` lieferten kein `status` | `_ensure_status` im Dispatcher; `truncated` → `partial` | `test_result_contract.py` (11) |
| R8-17 | `max_results=0` = „sofort 0“ vs. „unbegrenzt“ | überall `0 = unbegrenzt`; `truncated` im Ergebnis | `test_max_results_semantics.py` (5) |
| R8-19 | `workspace_symbols` deklarierte `limit`, las `max_results` | beide Namen, `limit` gewinnt | dito |
| R9A-02 | `op=batch` baute am 8-KB-Deckel vorbei (49 KB) | Batch läuft durch `cap_output` | `test_batch_cap.py` (1) |
| R9A-05 | Dry-Run und Apply kompilierten das Muster unterschiedlich | gemeinsame `_compile_fallback_pattern` | `test_fallback_dryrun.py` (6) |
| R9B-05 | `write_source` schrieb direkt in die Datei | temp + `fsync` + `os.replace`, Modus erhalten, Backup für `code_format` | `test_atomic_write.py` (6) |
| R8-09/10 | `is_alive` setzte nur `_alive=False` → Zombie + zweiter Server | Reap + Referenz räumen; `_reap_process` wartet auch auf tote Kinder | `test_lsp_lifecycle.py` (+4) |
| R9C-07/08 | Hook meldete `✅ Version ? konsistent` bei kaputter Version | fail-closed, `x.y.z`-Pflicht | `test_scripts_gates.py::TestHookVersionGate` (4) |
| R9A-06/12 | `python3 -c "…hooks.py…" | grep` wurde geblockt | Quoted-Inhalt wird vor der Auswertung entfernt; rekursive Läufe bleiben geblockt | `test_grep_guard.py` (15) |

## Testsuite

`pytest tests -q --no-cov` → **3944 passed, 41 skipped, 4 xfailed**
(vorher 3890; +54). 5 bestehende Tests hielten den alten Vertrag fest und wurden
auf den neuen umgestellt (`test_bridge_not_available` ×3,
`test_directory_handles_bad_query` ×2).

## Bewusst offen (Welle 3)

- **R8-10:** `_send_request(strict=False)` gibt bei Timeout `None` zurück;
  Aufrufer machen daraus `[]`. Eine Zeitüberschreitung sieht damit aus wie
  „nichts gefunden“. Braucht einen Audit aller Bridge-Aufrufer statt eines
  Schnellschusses.
- **R8-35:** `is_alive` wird im Pool unter dem Lock aufgerufen und kann dort
  `shutdown()` mit `wait(timeout=5)` auslösen. Umbau auf „Prüfung ohne Lock,
  Cleanup danach“ ist ein eigener Durchgang.

## Methodik-Notiz

Zwei der elf Punkte waren falsch diagnostiziert (R8-16) bzw. nur halb
beschrieben (R9-08). Beide Male hat erst das Nachbauen des Repros gezeigt, was
wirklich passiert. Subagenten- und Report-Befunde sind Hypothesen, bis ein Test
sie festnagelt.
