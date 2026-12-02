# code_intel — Bughunt Runde 10: Roadmap

**Stand:** 2026-12-01 · Version 0.6.59 · 39 Befunde nach Dedupe (5 P1, 16 P2, 18 P3).
Quellen: `bughunt-runde10.md` (Sammel), `-a-regression.md`, `-b-schema.md`,
`-c-proben.md`, `-d-r9rest.md`.

Regel für jede Welle: **ein Regressionstest pro Befund, der ohne den Fix rot ist.**
Tests: `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest tests -q --no-cov`.
Kein Fix ohne `pytest tests -q` + `code_lsp op=diagnostics` auf den geänderten Dateien.

**Randbedingung, die jede Welle betrifft:** das Schema-Token-Budget steht bei
**4.900 von 4.900** eager Tokens. R10-3, R10-13, R10-14 und R10-16 ändern Schema-Text —
jede dieser Änderungen muss an anderer Stelle kürzen oder der Pre-Commit-Hook schlägt fehl.

---

## Welle 1 — P1: die fünf Datenverlust- und Lügen-Pfade (~1 Tag)

Reihenfolge nach Schaden pro Zeile Code.

| # | Befund | Ansatz | Test |
|---|---|---|---|
| 1 | **R10-1** latin-1/CRLF-Verlust in `code_refactor`, `code_batch_refactor`-Fallback, `code_migration` | alle drei auf `_offsets.read_source`/`write_source` umstellen (temp + fsync + `os.replace`, gleiche Kodierung); `read_text(errors="replace")` in diesen Pfaden verbieten | `test_refactor_keeps_latin1_and_crlf`, `test_batch_fallback_keeps_latin1`, `test_migration_keeps_latin1` (je: Bytes vor/nach vergleichen, `dry_run=False`) |
| 2 | **R10-5** `rename` verdoppelt BOM | Rename über denselben `write_source(text, encoding)`-Pfad; BOM nur einmal | `test_rename_preserves_single_bom` (`py_compile` auf dem Ergebnis) |
| 3 | **R10-4** >5 MB meldet „File is empty (0 bytes)" | eigener Zweig „zu groß": `status: error`/`partial` mit echtem Grund, `total_lines` echt oder weggelassen — nie `0` | `test_too_large_is_not_empty` (5 MB + 1 Byte) |
| 4 | **R10-2** `ignored_fields` blind für eigene tote Felder | `_READ_FIELDS: dict[str, frozenset[str]]` je Op (aus dem Handler generiert), `ignored` gegen die Lesemenge statt gegen `props` | `test_ignored_fields_covers_declared_but_unread` (am Beispiel `unused_finder.depth`), plus `test_read_fields_match_ast` |
| 5 | **R10-3** `workspace_symbols` `limit` tot / `max_results` falsch verwarnt | Schema-Property auf `max_results`, `op_meta.py:114` mitziehen; danach meldet R10-2 den Rest automatisch | `test_workspace_symbols_honours_max_results` (2 statt 50 Treffer) |

**Welle-1-Ziel:** kein `status: ok` mehr auf einem Pfad, der Daten verändert oder eine
Größe verschweigt.

---

## Welle 2 — P2 Schreibpfade, Formatierung, Ehrlichkeit (~1 Tag) ✅ 0.6.61

1. **R10-7/R10-8** `code_format`: Formatter-Fehler → `status: error`; CRLF-Erhalt
   (`write_source` mit erkannter Kodierung und `newline=""`). Tests: kaputte Datei,
   CRLF-Datei.
2. **R10-6** `overview` bekommt denselben Größen-Guard wie `symbols`/`complexity`,
   meldet `skipped_files` statt zu lesen.
3. **R10-9** `unused_finder`: `path` muss ein Verzeichnis sein (`not is_dir()` → `fmt_err`),
   sonst sieht ein Dateipfad aus wie „sauber".
4. **R10-15/R10-16** Kürzung ehrlich machen: `truncated` setzt `status: partial` in **allen**
   Ops; `max_items` kürzt „N Ergebnisse", nicht „N Elemente pro Liste".
5. **R10-19/R10-20** `duplicates`: `max_files`-Kappung ins Ergebnis, eine Deadline statt
   zwei; `refactor`: `file_glob` nicht doppelt anhängen (`**/*.py` ≠ `**/*.py.py`).
6. **R10-11/R10-12/R10-13** wirkungslose Felder: `safe_delete.language` filtert die
   Referenzsuche, `explain.character` wird benutzt (oder gestrichen), `code_graph.format`
   gilt für alle Ops oder wird aus dem Schema entfernt.
7. **R10-21** `refactor.language` im Verzeichnis-Modus anwenden oder aus dem Schema nehmen.

---

## Welle 3 — P2-Rest, Schema-Konsistenz, Doku (~0,5 Tag) ✅ 0.6.62

- **R10-14** `batch` in die Ops-Enums aufnehmen und `ops` deklarieren (Token-Budget
  beachten: dafür eine der langen Beschreibungen kürzen).
- **R10-17** `position_to_offset` letzte leere Zeile; `code_format`-Whole-Document-Edit
  testen.
- **R10-18** Grep-Guard: `xargs`-Kette erkennen, Allowlist für `find`/`rg` außerhalb von
  `*.py`/`*.ts`.
- **R10-10** `unused_finder.depth` implementieren oder aus dem Schema entfernen (fällt mit
  R10-2 automatisch auf, wenn es tot bleibt).
- **P3-Sammelposten:** `call_hierarchy`-JSON-Prosa, `count` vs. `files` nach Kappung,
  4 `xfail`-Tests reparieren oder mit Begründung löschen, Thread-Fehler in `errors`,
  README-Testzahlen (real 4133 collected / 4028 gelaufen), Pattern-Scan ohne `tests/`
  (`SCOUT_SCAN_EXCLUDES`), Punkt-Muster nicht als Regex kompilieren, UTF-16/32-BOM,
  LSP-Fehlschlag-Journal, Coverage-Gate-Puffer (130 s von 180 s), `highlight.language`,
  `ignored_fields` im panel-Modus und auf Fehlerpfaden, Enum-Konflikt-Erkennung statt
  Handpflege, `code_meta.kind`-Enum, `callers.character` im Fallback, `line`-Pflicht bei
  `rename`/`call_hierarchy`/`diagram_symbol`, doppelte Originalzeile im `refactor`-Diff,
  CRLF-Mix nach `replace_body`.

---

## Doku-Schuld aus Track D (sofort, unabhängig von Fixes)

Drei Behauptungen aus CHANGELOG/Abschluss halten am Code nicht und müssen korrigiert
werden, damit die nächste Runde nicht wieder auf sie hereinfällt:

1. CHANGELOG 0.6.56 „stille Schreiber (Symlink/Emoji/Latin-1/CRLF) umgestellt" — gilt für
   2 von 5 Schreibpfaden (R10-1).
2. `bughunt-runde9-abschluss.md:44` „R9B-03-Rest — Fix in Welle 1" — falsch.
3. CHANGELOG 0.6.59 „README/SKILL-Zahlen jetzt echt" — `README.md:6` nennt 4113, real
   4133 collected.

---

## Stand nach Welle 1 (0.6.60, `ff5ee81`)

Die fünf P1 sind gefixt, 22 Regressionstests, Suite **4005 passed**, Pre-Commit 13/13.

Zwei Lehren für die nächsten Wellen:

1. **`write_source` ist atomar (temp + `os.replace`).** Tests, die einen Schreibfehler
   über `chmod 0444` oder `patch(Path.write_text)` erzeugen, greifen nicht mehr — der
   Fehler muss an `os.replace` erzeugt werden (`patch("code_intel._offsets.os.replace")`).
   Ebenso `patch(Path.read_text)` → `read_bytes`. Sechs bestehende Tests mussten umgestellt
   werden.
2. **Das Token-Budget ist auf 1 Token genau ausgereizt.** `limit` → `max_results` kostete
   sechs Zeichen und sprengte die 4.900-Token-Grenze (4.901). Erst nach Kürzen von
   „Max results (default 50)." auf „Max results (50)." stand die Summe bei 4.899.
   Jede Schema-Änderung in Welle 2/3 braucht vorher eine Gegenbuchung.

Neu aufgenommen: **R10-22** — `code_batch_refactor` defaultet auf `file_glob="**/*.ts"`
und `language="ts"`; in einem Python-Repo ergibt das `files_scanned: 0` bei `status: ok`.

## Aufwand und Reihenfolge

| Welle | Inhalt | Befunde | Aufwand |
|---|---|---|---|
| 1 | P1 | 5 | ~1 Tag |
| 2 | P2 Schreibpfade/Ehrlichkeit | 11 | ~1 Tag |
| 3 | P2-Rest + P3 + Doku | 23 | ~0,5 Tag |

Welle 1 zuerst und **als ein Commit**: R10-1 und R10-5 sitzen im selben Codepfad
(`write_source`), R10-2 ist die Grundlage für R10-3.

## Was diese Runde über die Methode sagt

Die drei Subagenten haben 35 der 39 Befunde geliefert; alle drei P1-Meldungen waren im
Nachbau reproduzierbar. Wertvoller als der Pattern-Scan (seit fünf Runden nur Fixtures aus
`tests/`) waren zwei Techniken: **Parameter-Lesemengen per AST gegen das Schema** (Track B,
2 P1) und **Live-Proben im Frischprozess auf Grenzfällen** (Track C, 2 P1).
