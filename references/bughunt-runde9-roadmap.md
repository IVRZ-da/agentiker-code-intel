# code_intel — Bughunt Runde 9: Roadmap

**Stand:** 2026-12-01 · Version 0.6.54 · 43 neue Befunde (7 P1, 17 P2, 19 P3) + 35 offene R8.

Regel für jede Welle: **ein Regressionstest pro Befund**, der ohne den Fix rot ist.
Tests immer mit `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest -q --no-cov`.
Kein Fix ohne `npx`-Äquivalent: hier `python -m pytest tests -q` + `code_lsp op=diagnostics`
auf den geänderten Dateien.

---

## Welle 1 — P1 (8 Befunde, ~1 Tag)

Reihenfolge nach Schaden pro Zeile Code:

| # | Befund | Ansatz | Test |
|---|---|---|---|
| 1 | **R9-01 `cap_output` zerstört Nutzlast** (`_limits.py`) | Shrink-Strategie neu: (a) große Skalar-Strings (`mermaid`) bei `format=json` weglassen, (b) verschachtelte Listen rekursiv kürzen, (c) binäre Suche statt `keep//=2`, (d) **nie** durch einen Metadaten-Stub ersetzen, solange irgendeine Liste kürzbar ist; Stub nur als letzte Instanz und dann mit `"status": "error"` | `test_output_cap_shrinks_nested`, `test_dependency_graph_json_has_edges` (Plugin-Repo), `test_export_delivers_symbols` |
| 2 | **R9-02 `overview <dir> format=json`** | JSON-Zweig auf Verzeichnis-Ebene: **ein** Dokument `{status, path, count, files:[…]}`; `format` nicht an den Einzeldatei-Zweig durchreichen | `test_overview_dir_json_is_single_document` (2 und 48 Dateien) |
| 3 | **R9-03 Direction-Enum** | `code_graph`-Schema in zwei Unions trennen: Graph-Ops `LR\|TD`, Call-Hierarchy `incoming\|outgoing\|both`; bei falschem Wert `fmt_err`, nie leere Antwort | `test_call_hierarchy_direction_contract` |
| 4 | **R9-08a Symlink im Elternverzeichnis** (`R8-07`) | `reject_symlink_target` durch `realpath`-Vergleich aller Komponenten ersetzen (`Path.resolve().is_relative_to(root)`), zentral im Write-Helper statt 14 Einzelstellen | `test_write_refuses_parent_symlink` (Scratch-Link) |
| 5 | **R9-08b Emoji/Formfeed-Offset** (`R8-06`) | `_line_starts` + `_utf16_col_to_index` aus `server.py:245` in einen gemeinsamen Helper ziehen und in `actions.py`/`tools_handler.py` benutzen | `test_edit_after_emoji_hits_right_line` |
| 6 | **R9-08c Latin-1-Transkodierung** (`R9B-03`) | Datei-Encoding erkennen (`tokenize.detect_encoding` / BOM), gleiche Kodierung zurückschreiben; `errors="replace"` im Schreibpfad verbieten | `test_latin1_file_stays_latin1` |
| 7 | **R9-05/06 Health- und Version-Check stumm** | `health_check.py`: `fmt_json` erzwingen statt Panel; `version_check.py`: Drift-Strings tatsächlich drucken, Exitcode 1 bei Drift | `test_version_check_prints_drift`, `test_health_check_parses_panel` |
| 8 | **R9-07 Coverage-Gate** | `pre-commit-hook:984` Rückgabewert auswerten, Fail-open-Zweige fail-closed; Coverage je **geänderter** Datei messen, nicht projektweit (sonst strukturell unerreichbar) | `test_coverage_gate_blocks_low_coverage` (Wegwerf-Repo) |

**Welle-1-Ziel:** kein P1 mehr, der ein falsches „ok" liefert.

---

## Welle 2 — Verträge und Parameter (P2, ~1 Tag)

1. **Erfolgs-Vertrag zentral definieren** (`fmt_ok`/`fmt_err`): jede Antwort trägt `status`
   (`ok|error|partial`), `error`-Feld bei Fehlschlag, `truncated` struct mit `dropped/of`.
   Durchsetzen in `namespaces`-Dispatch für **alle** Ops (heute fehlt `status` bei
   `duplicates`, `unused_finder`, `call_hierarchy`).
2. **`max_results`-Semantik vereinheitlichen** (R8-17, vier Varianten): `0` = unbegrenzt,
   Default dokumentiert, `limit` als Alias überall dort, wo es deklariert ist (R8-19) —
   oder das Feld streichen. `code_search` bekommt `limit` im Schema oder der Cap-Hinweis
   wird korrigiert (R9C-12).
3. **Cap-Lücke `op=batch`** (`namespaces.py:364`): Rückgabe durch `cap_output`.
4. **`_cut` byteweise** schneiden (R9A-10), `count = len(files)` nach Kappung (R9A-11).
5. **Fallback-Dry-Run = Apply** (R9A-05): `_fallback_scan` nutzt dieselben Regeln.
6. **CRLF erhalten** (R9B-02): `newline=""` beim Lesen/Schreiben in `actions.py`, `tools_handler.py`.
7. **Atomar + Backup** für `code_format`/`code_rename`/`code_refactor` (R9B-05) — `create_backup` existiert bereits.
8. **LSP-Lebenszyklus** (R8-09/10/35, R9B-01): jeder Pfad, der `_alive=False` setzt, ruft
   `shutdown()`; Timeout ≠ „nichts gefunden"; `is_alive` nicht unter dem Pool-Lock.
9. **Grep-Guard** (R9A-06/12): Endung nur im Grep-Argument werten, `python3`/`node`/`bash` erlauben.
10. **Hook fail-closed** (R9C-07/08/13): unparsebare Version = Fehler, nicht „✅ konsistent".

---

## Welle 3 — R8-Rest und Testschuld (P3 + offene P2, ~1 Tag)

- `unused_finder`-Parameter (`depth`, pfad-Prüfung, Import-Cap, `timed_out`) — R8-20
- `code_duplicates` zwei Verträge + Zeitbudget — R8-21, R9C-10
- `_check_stale`-Glob pro Cache-Hit — R8-25; Graph-Eviction — R8-26; Fallback-Worker absoluter Import — R8-27
- 4 `xfail`-Tests reparieren, Concurrency-Tautologie ersetzen (R8-31/32), Testzahlen vereinheitlichen (R8-38)
- `health_check.py` `if _ok: pass`, `version_check.py` `if not quiet: pass` aufräumen
- `call_hierarchy` JSON-Envelope (R9C-15), `explain` `character` benutzen (R9C-11)
- Pattern-Scan: `tests/` ausschließen (`SCOUT_SCAN_EXCLUDES`), damit die Statistik echte Treffer zeigt

---

## Welle 4 — Aufräumen (P3, ~0,5 Tag)

`_cut`-Zeichen/Bytes-Rest, `keep//=2`-Feinheit, Formatierungsverlust bei kleinen Dicts
(R9A-13), `apply_index`-Range, `Path not found`-Meldung, `code_format` `UnicodeDecodeError`,
`seen_spans` pro Match, Hook-Checkzahl 13 vs. 12, `count_before_truncation`.

---

## Was diese Runde über die Methode sagt

Die drei Subagenten haben zusammen **40 Befunde** geliefert, davon 6 P1 — aber einer
(Track A) hat einen **falsch als widerlegt** gemeldet. Live-Repro durch den Auftraggeber
bleibt Pflicht; Subagenten-Urteile sind Hypothesen.

Zweitens: der Pattern-Scan liefert seit vier Runden 0 echte Treffer, weil `tests/`
mitgescannt wird. Die wertvolleren Befunde kamen aus **Parameter-Wirkungs-Analyse**
(766 op×Feld-Kombinationen, 4 wirkungslose Felder) und aus **Live-Proben auf
Grenzfällen** (leer, kaputt, Symlink, Emoji, 500 Funktionen).

---

## Nachtrag nach Welle 1 (0.6.56)

Drei Dinge, die Welle 2 beachten muss:

1. **Token-Budget ist exakt am Limit.** Die Enum-Union für `direction` kostet
   Schema-Tokens; nach dem Kürzen der Beschreibung steht die eager-Summe bei
   **4.900 von 4.900**. Jede neue Schema-Beschreibung in einem Dispatcher lässt
   den Pre-Commit-Hook fehlschlagen. Wer ein Feld hinzufügt, muss an anderer
   Stelle kürzen.
2. **`_ENUM_CONFLICT_FIELDS` ist eine Whitelist.** Nur dort werden Enums beim
   Schema-Merge vereinigt. Ein weiteres Feld mit derselben Semantik-Kollision
   (Kandidaten: `max_results`, `max_files` aus R8-17) muss dort eingetragen
   werden — sonst beschreibt das Schema wieder nur einen der Ops.
3. **`assert_audit.py` registriert die Namespaces nicht**, wenn das
   Plugin-Verzeichnis `code_intel` heißt („name claimed by another toolset").
   Das ist ein Harness-Artefakt und tritt bei HEAD genauso auf: das Skript
   importiert das installierte Plugin und die Arbeitskopie unter demselben
   Modulnamen. Der Token-Zähler rechnet trotzdem, die Registrierungsprüfung ist
   dort aber wertlos (P3, an den Hook weitergereicht).
