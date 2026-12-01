# code_intel — Bughunt Runde 10: Sammelreport

**Datum:** 2026-12-01 · **Version:** 0.6.59 · **Commit:** `3dc5354`
**Session:** `cfd7296e-913` · **Scope:** comprehensive
**Methode:** 3 Subagenten (Fixcode-Regression, Schema↔Handler, Runde-9-Rest) parallel,
Track C (Live-Proben auf Grenzfälle) selbst im Frischprozess-Dispatcher.

## Zahlen

| Track | Rohbefunde | P1 | P2 | P3 |
|---|---|---|---|---|
| A — Regression des Runde-9-Fixcodes | 12 | 1 | 6 | 5 |
| B — Schema gegen gelesene Parameter | 13 | 2 | 5 | 6 |
| C — Live-Proben Grenzfälle | 9 | 2 | 4 | 3 |
| D — Runde-9-Rest gegen Code | 10 | 1 | 2 | 7 |
| **Summe roh** | **44** | **6** | **17** | **21** |
| **nach Dedupe** | **39** | **5** | **16** | **18** |

Dedupe: C3 ⊂ D1 (derselbe Schreibpfad), A8 = C1, A9 = C6, A5 = C4, A1 ⊂ D1,
B3 ist Symptom von B1.

**Drei der fünf P1 sind Regressionen des Runde-9-Fixcodes** (R10-1, R10-4, R10-5).

---

## P1 — alle fünf selbst verifiziert

Jeder P1 wurde nach dem Subagenten-Report vom Auftraggeber im Frischprozess nachgebaut
(`/home/jo/.hermes/cache/scratch/r10probe/verify_p1.py`, `probe5.py`). Kein P1 beruht
auf einem Subagenten-Urteil allein.

### R10-1 Latin-1 und CRLF gehen in drei Schreibpfaden verloren — 🔴 P1
- **Pfade:** `tools/pattern.py:117` (`_apply_refactor_changes`, `code_refactor`),
  `tools/batch.py:506`/`:755` (`_fallback_apply`, `code_batch_refactor`),
  `tools/migration.py:248`/`:301` (`code_migration`).
- **Verifiziert:** latin-1-Datei `# grüße\r\ndef foo():\r\n    return 1\r\n`,
  `code_edit op=refactor` → `b'# gr\xef\xbf\xbd\xef\xbf\xbde\ndef foo():\n    return 7\n'`.
  `ü`/`ß` → zwei U+FFFD, 0 CRLF, **`status: ok`**. Gleiches Ergebnis im Verzeichnis-Modus
  und für `code_migration`.
- **Ursache:** `read_text(errors="replace")` + `write_text(encoding="utf-8")`; der zentrale
  `_offsets.read_source`/`write_source` (temp + fsync + `os.replace`, gleiche Kodierung)
  wird von diesen drei Pfaden nicht benutzt.
- **Fix:** alle drei auf `read_source`/`write_source` umstellen; Regressionstest je Pfad
  (latin-1-Bytes + CRLF + `dry_run=False`), Test muss ohne Fix rot sein.

### R10-2 `ignored_fields` prüft gegen das Op-Schema, nicht gegen das Gelesene — 🔴 P1
- **Datei:** `namespaces.py:512-515` (`props` aus `code_<op>`-Schema), `:514` (`ignored = …`).
- **Verifiziert:** `code_review op=unused_finder path=X depth=3 bogus=1` →
  `ignored_fields: ["bogus"]`; `depth` (deklariert, wirkungslos) fehlt. Ohne `bogus`
  kommt gar keine Meldung.
- **Wirkung:** R8-40 verspricht Ehrlichkeit über wirkungslose Parameter und hält es nur für
  **Fremdfelder**. Jeder „deklariert, aber folgenlos"-Fall bleibt stumm — genau die Klasse,
  die die Runde-9-Analyse als ergiebigste bezeichnet hat.
- **Fix:** Lesemenge je Op (`_READ_FIELDS: dict[str, frozenset[str]]`, per AST generiert und
  per Test gegen den Handler geprüft), dann `ignored = [k for k in payload if k not in
  read_fields[op]]`. Deckt B3/B5 automatisch mit ab.

### R10-3 `workspace_symbols`: dokumentiertes `limit` ist tot, `max_results` wird falsch verwarnt — 🔴 P1
- **Schema:** `lsp/tools_handler.py:441`, beworben in `tools/op_meta.py:114`
  („optional: kind, language, limit, path"). **Handler:** liest `max_results`
  (`lsp/tools_handler.py:454`).
- **Verifiziert:** `limit=2` → `ignored_fields: None` (kein Hinweis), Limit wirkungslos
  (Default 50). `max_results=3` → `ignored_fields: ["max_results"]`, obwohl es wirkt.
- **Wirkung:** doppelte Lüge in beide Richtungen; der Agent schließt aus `limit: 2` auf
  2 Treffer und bekommt bis 50.
- **Fix:** Schema-Property auf `max_results` (wie `code_search`/`code_lsp`), `op_meta`
  mitziehen; Test „Schema-Property-Menge == gelesene Menge" für alle 70 Ops.

### R10-4 Datei > 5 MB wird als „File is empty (0 bytes)" gemeldet — 🔴 P1
- **Datei:** `tools/symbols.py` (Größen-Guard aus 0.6.59).
- **Verifiziert:** 5,54-MB-Datei mit 360 001 Zeilen →
  `{"total_lines": 0, "symbols": [], "message": "File is empty (0 bytes).", "status": "ok"}`.
  `overview` auf derselben Datei liefert 63 Symbole, `complexity` `status: error`.
- **Fix:** eigener Zweig „zu groß" mit `status: error`/`partial` und echtem Grund;
  `total_lines` nie auf 0 setzen. `overview` denselben Guard geben (R10-6).

### R10-5 `code_edit op=rename` verdoppelt das UTF-8-BOM — Datei danach nicht kompilierbar — 🔴 P1
- **Verifiziert:** `b"\xef\xbb\xbfdef alt():\r\n…"` + `rename` →
  `b"\xef\xbb\xbf\xef\xbb\xbfdef neu():…"`, alle CRLF → LF, `py_compile` bricht mit
  `SyntaxError: invalid non-printable character U+FEFF` ab.
- **Ursache:** Lesen mit `utf-8-sig` (BOM entfernt) und Schreiben eines Textes, der das BOM
  als Zeichen wieder enthält.
- **Fix:** Rename über `_offsets.write_source(text, encoding)`; Test
  `test_rename_preserves_single_bom`.

---

## P2 (16 nach Dedupe) — Kurzliste, Details in den Track-Reports

| ID | Befund | Quelle |
|---|---|---|
| R10-6 | `overview` umgeht `MAX_FILE_BYTES` (liest 5,5 MB), `symbols` überspringt | C6/A9 |
| R10-7 | `code_format` auf syntaktisch kaputter Datei: `status: ok` neben Fehlertext | C4/A5/D |
| R10-8 | `code_format` normalisiert CRLF→LF (ruff-Ausgabe unverändert zurückgeschrieben) | D2 |
| R10-9 | `code_review op=unused_finder` auf einer Datei (statt Verzeichnis): `total_unused: 0`, kein Hinweis | C5 |
| R10-10 | `unused_finder`: `depth` bis in beide Scanner durchgereicht und dort verworfen (Symptom von R10-2) | B3 |
| R10-11 | `safe_delete`: `language` filtert die Referenzsuche nicht (JS-Referenz blockiert Python-Löschung) | B4 |
| R10-12 | `explain`: `character` ist tot (char=14 zeigt auf `beta`, liefert `alpha`) | B5 |
| R10-13 | `code_graph`: `format` wird bei 11/12 Ops als Ausgabe-Modus geschluckt, ohne Meldung | B6 |
| R10-14 | `op=batch` ist implementiert, steht in keinem der 7 Ops-Enums; `ops` nirgends deklariert | B7 |
| R10-15 | `status` bleibt `ok`, obwohl die Antwort gekürzt ist (`search` vs. `symbols` im selben Cap) | A2 |
| R10-16 | `max_items` kürzt jede Liste auf N Elemente statt „N Ergebnisse" (capsule/explain 1 Referenz, workspace_summary 1 von 4 Apps) | A3 |
| R10-17 | `position_to_offset` verwirft die letzte leere Zeile → `code_format` scheitert an Whole-Document-Edits | A4 |
| R10-18 | Grep-Guard: Bypass via `find … | xargs grep`, Fehlblocks für rekursive Suchen außerhalb von Code | A6 |
| R10-19 | `code_duplicates`: `max_files`-Kappung unsichtbar, Timeout gilt pro Phase (timeout=1 → 2,0 s wall) | D3 |
| R10-20 | `code_refactor` mit `file_glob='**/*.py'` scannt 0 Dateien (`**/*.py.py`) → stiller No-Op, `status: ok` | D10 |
| R10-21 | `refactor`: `language` wirkt im Verzeichnis-Modus nicht (im Schema dokumentiert) | B13 |

## P3 (18 nach Dedupe) — Kurzliste

`result-format`-Prosa bei `call_hierarchy`, `count` vs. `files` nach Kappung (`R9A-11`),
4 `xfail`-Tests (`R8-31`), Thread-Fehler erreichen `errors` nie (`R8-32`), README nennt
4113/4133 Tests statt real 4133 collected / 4028 gelaufen (`R8-38`), Pattern-Scan über
`tests/` (64 von 71 Treffern Fixtures), Fallback kompiliert Punkt-Muster als Regex,
UTF-16/32-BOM wandert bei Edits in Zeile 0 in die Dateimitte, LSP-Fehlschlag-Journal
zeitlich falsch zugeordnet, Coverage-Gate am Limit (90 % Ist = 90 % Schwelle, 130 s/180 s),
`highlight` liest `language` ohne Schema-Eintrag, `ignored_fields` fehlt im panel-Modus
und auf Fehlerpfaden, Enum-Whitelist ohne Konflikt-Erkennung, `code_meta.kind` verliert
sein Enum beim Merge, `callers.character` fällt im Fallback weg, `rename`/`call_hierarchy`/
`diagram_symbol` verlangen `line` obwohl `symbol` eindeutig, doppelte Originalzeile im
`refactor`-Diff, CRLF-Mix nach `replace_body`.

---

## Was diese Runde über die Methode sagt

1. **Runde N+1 muss zuerst den Fixcode von Runde N prüfen.** 3 von 5 P1 sind Regressionen
   des Runde-9-Fixcodes: ein Guard meldet den falschen Grund (R10-4), ein Fix deckt 2 von
   5 Schreibpfaden ab (R10-1), ein Fix verdoppelt ein BOM (R10-5).
2. **Die Subagenten-Urteile hielten diesmal stand** — alle drei P1-Meldungen (A1, B1/B2, D1)
   waren im Nachbau reproduzierbar. Das ist der Unterschied zu Runde 9, wo ein P1 fälschlich
   als „widerlegt" galt: hier hat jeder Track sein Repro im Report mitgeliefert.
3. **Der wertvollste Track war B** (Schema↔Handler, 2 P1), nicht der Pattern-Scan. Der Scan
   produziert seit fünf Runden nur Fixtures aus `tests/`.
4. **Der Frischprozess ist Pflicht.** Der Gateway hält alte Module; jede Aussage über
   „gefixt" wurde hier gegen `build_catalog`+`build_tool_specs` im eigenen Interpreter
   gemessen.
