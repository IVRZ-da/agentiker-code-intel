# Bughunt Runde 31 — code_intel 0.6.88

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `a75fcdf` (VERSION 0.6.88),
Live-Kopie identisch · Hunt-Session `d27ae911-98f` (13 Findings) · Plan `bughunt-r31-code-intel`

## Ausgangslage

| Punkt | Wert |
|---|---|
| VERSION / Commit | 0.6.88 / `a75fcdf` |
| Arbeitsbaum vor dem Hunt | clean |
| Vorrunde | R30 (8 Befunde, Fixwelle in 0.6.88) |
| Baseline-Suite (Dev-venv, `TMPDIR=/dev/shm`, `env -u PYTHONPATH`) | **4456 passed, 41 skipped, 107 s** |
| Screening `scripts/debug_all_ops.py --mode both` | **68 ok, 2 error, 0 semantisch** |
| Rote Ops | `implementations`, `linked_editing` — bekannte legitime Leerantworten (seit R28) |

Das Screening lieferte in dieser Runde **keinen** Einstieg; alle Befunde stammen aus gezielten
Proben. Die R30-Fixwelle wurde vorher am Code geprueft (`git diff v0.6.87..HEAD`), alle acht
Fixes sitzen am deklarierten Ort — Details in `bughunt-runde31-preflight.md`.

## Methode

Drei neue Messachsen, jede mit eigenem Bericht, jede im Frischprozess und mit Positiv-/
Gegenfall; P1/P2 zusaetzlich im Hauptprozess nachgestellt.

| Achse | Umfang | Bericht |
|---|---|---|
| A Schreibpfade (`code_edit`) | 27 Faelle: Encoding, CRLF/BOM, Symlink, Kollision, Rechte, Teilfehler | `bughunt-runde31-a-schreibpfade.md` |
| B Cross-Op-Konsistenz | ein Symbol durch 6 Lese-Ops, 4 Fixture-Lagen | `bughunt-runde31-b-konsistenz.md` |
| C R30-Regression | 32 Messungen an den Rueckfallpfaden der letzten Fixwelle | `bughunt-runde31-c-regression.md` |

Ergebnis: **13 Befunde — 2× P1, 2× P2, 9× P3.** Vier R30-Fixes halten im Regelfall.

## Befunde

| ID | Sev | Befund | Ort |
|---|---|---|---|
| R31-01 | **P1** | Scan-Wurzel ueber Elternmarker: `references` liefert 1109 Fremdtreffer aus 763 Dateien, `callers`/`impact`/`capsule` fuer dasselbe Symbol still 0 | `lsp/heuristics.py:316` |
| R31-02 | **P1** | `rename` mit 1–2-Zeichen-Namen meldet `ok`, aendert nur die Definitionsdatei, Import bleibt kaputt | `lsp/tools_handler.py:602` |
| R31-03 | P2 | `replace_body` schreibt `new_body` als UTF-8 in eine latin-1-Datei → gemischt, unlesbar | `tools/ast_edit_tools/replace_body.py:133` |
| R31-04 | P2 | `callers`-Filter prueft Zeichen statt Aufrufe: `x = target`, Kommentar, f-string gelten als Aufrufstelle | `lsp/call_hierarchy.py:93` |
| R31-05 | P3 | `completion` tarnt explizite Spalte 0 als Default (`defaulted=false`), Schema verspricht Auto-Erkennung | `lsp/extra/completion.py:98` |
| R31-06 | P3 | `pr_impact` zaehlt Importeure je Funktion doppelt und listet unveraenderte Funktionen | `tools/impact.py:601` |
| R31-07 | P3 | `scan_truncated` aus Nachlaufzeit statt aus Abbruch (`reason: time_budget` bei vollstaendigem Walk) | `tools/search_extractor.py:426` |
| R31-08 | P3 | `walk_files` meldet `truncated`, wenn die Dateizahl `max_files` exakt erreicht ist | `tools/path_hints.py:66` |
| R31-09 | P3 | `capsule.top_references[].lines` ist immer `[null]` (`loc.get("line")` statt `range.start.line`) | `tools/capsule.py:88` |
| R31-10 | P3 | 0- und 1-basierte Zeilen im selben Payload (`line: 1` vs. `range.start.line: 0`) | `tools/capsule.py:222` |
| R31-11 | P3 | `rename`-Preview zaehlt Dateien statt Aenderungen und nennt immer Zeile 1 | `lsp/bridge/server.py:251` |
| R31-12 | P3 | `replace_body` haengt je Aufruf eine Leerzeile an (unbounded growth) | `tools/ast_edit_tools/replace_body.py:180` |
| R31-13 | P3 | `rename`/`refactor` ueberschreiben 0444-Dateien still, `replace_body` scheitert — gegensaetzlich | `tools/ast_edit_tools/_offsets.py:177` |

### R31-01 (P1) — Scan-Wurzel ueber Elternmarker

`_find_workspace_root` (`lsp/discovery.py:78`) sucht Projektmarker im Elternbaum. Eine
`package.json` im Hermes-Scratch-Root macht `~/.hermes/cache/scratch` (5470 Eintraege) zur
„Projektwurzel" jeder Datei darunter. Gemessen an einem 2-Datei-Fixture mit **2 Aufrufen**:

| Op | `/dev/shm/r31/nogit` | `~/.hermes/cache/scratch/r31/proj-home` |
|---|---|---|
| `code_lsp references` | 4 Referenzen / 2 Dateien | **1109 / 763**, `method: fallback_text` |
| `code_graph callers` | 2 | **[]** mit „Use code_references" |
| `code_graph impact` | 2, `risk low` | **0**, `risk low`, `confidence low` |
| `code_search capsule` | 2 | **0** |

`.git` ist nicht die Ursache (Probe mit und ohne). Frischprozess: `workspace_root` =
`…/cache/scratch`, `rg_refs=1123` aus 769 Dateien, `walk_files` bei 5000 abgeschnitten.
Root-Cause: `R29-06` hat dieselbe Klasse in `_ast_fallback_definition` gefixt
(`heuristics.py:241`: `Path(file_path).parent`), die Geschwisterfunktion `:316` aber nicht.
**Die gefaehrlichste Variante ist die stille Null**: ein Agent liest „keine Aufrufer" und
aendert Code, den zwei Stellen benutzen.

### R31-02 (P1) — `rename` bei 1–2-Zeichen-Namen

```
a.py  def f(x): return x          b.py  from a import f
                                        def go(): return f(1) + f(2)
```

`code_edit op=rename path=a.py symbol=f new_name=zz` →

    {"status":"ok","files_affected":1,"total_edits":1}

`b.py` bleibt `from a import f`, `import b` wirft `ImportError: cannot import name 'f' from 'a'`.
`py_compile a.py b.py` → rc 0/0: der Bruch ist syntaktisch unsichtbar. Kontrolle mit `foo`→`bar`
(R30-Fixture-Form): 2 Dateien, 2 Aufrufe. Belegt im Hauptprozess (12:26) und im Frischprozess
(27-Faelle-Bericht, A4/A4b/A4d/A4e/A4f). Die Schwelle ist die Namenslaenge, nicht der Server:
`code_lsp references` zaehlt fuer dasselbe Symbol 4 Referenzen in 2 Dateien, `rename` nutzt nur 1.

## Nachstellung im Hauptprozess

| Befund | Live-Reproduktion | Ergebnis |
|---|---|---|
| R31-01 | eigenes Fixture unter scratch `/dev/shm` gegenuebergestellt | 1109/763 bzw. 0 gegen 4/2 — bestaetigt |
| R31-02 | eigenes Fixture `/dev/shm/r31/f1` | `files_affected: 1`, `ImportError` — bestaetigt |
| R31-03 | eigenes Fixture `/dev/shm/r31/f3` (latin-1) | `utf8_decodable: False`, `GrÃ¶ÃŸe in Âµm` — bestaetigt |
| R31-04 | eigenes Fixture `/dev/shm/r31/c02` | `x = target` in der Caller-Liste — bestaetigt |

Die uebrigen neun Befunde sind Einzelmessungen der Probeberichte (jeweils mit Falltabelle und
Kontrollfall); sie wurden nicht doppelt nachgestellt.

## WIDERLEGT (nicht erneut pruefen)

- Drei Zeichen-Namen: `rename` aendert alle referenzierenden Dateien korrekt (A4c).
- CRLF, BOM, Umlaute/Emoji und latin-1 ueberleben `rename` byte-exakt (A5, A5b, A6).
- `dry_run` schreibt nicht; nicht existierendes Symbol aendert nichts; Symlink-Ziel wird
  abgelehnt; Namenskollision wird erkannt (A2, A3, A8, A9).
- `walk_files`-Finalizer bei `break` ist gefuellt (CPython-Refcount) — H4 war unbegruendet.
- Cache-Stamp `(mtime_ns, size)` ist bei normalen Schreibvorgaengen frisch; stale nur bei
  Gleichstand innerhalb ~3 ms oder zurueckgesetzter mtime (Grenze, kein P2).
- `/dev/shm` vs. Home ist kein Dateisystem-Effekt (Gegenfall unter gleichem FS gemessen).

## Prozess-Lehre

Zwei Runden in Folge sitzt ein Fix an einer Stelle, waehrend die Geschwisterstelle offen bleibt
(R29-06 `_ast_fallback_definition` → R31-01 `_ast_fallback_references`; R30-08 `character` →
R31-05 `character=0`). Die Fixwelle muss nach jedem Fix die Fehlerklasse suchen
(`code_search op=search` auf das gefixte Praedikat, `code_graph op=callers` auf den Helfer),
nicht nur den gemeldeten Ort.

## Naechster Schritt

1. **Fixwelle in 0.6.89** (nach Freigabe), Reihenfolge: R31-01 und R31-02 zuerst (P1), dann
   R31-03/R31-04, dann die neun P3 in einer Sammelwelle.
2. R31-01: Fallback-Wurzel auf `Path(file_path).parent` (bzw. naechsten Marker **oberhalb der
   Datei**) begrenzen; `scan_root` im Payload melden; `callers`/`impact`/`capsule` denselben
   Root geben. Regressionstest: Fixture unter einem Elternverzeichnis mit `package.json`,
   Erwartung 2 statt 0.
3. R31-02: vor dem Schreiben `edits_by_file` gegen die Referenzliste abgleichen; fehlt eine
   Datei oder deckt die Edit-Zahl die Referenzen nicht → `status: partial` + `missing_files`,
   kein stilles `ok`. Alternativ Kurznamen (`len < 3`) hart ablehnen und auf `op=refactor`
   verweisen.
4. R31-03: `detect_encoding(source_bytes)` vor dem Schreiben, `new_body` damit kodieren;
   nicht darstellbar → `fmt_err` statt mischen.
5. R31-04: Zeile per tree-sitter/`ast` pruefen, nur `call`-Knoten mit passendem `function`-Kind
   akzeptieren; ohne Parser das `warning`-Feld setzen, das `code_references` schon hat.
6. Gates: volle Suite (>= 4456), `debug_all_ops` (68 ok / 2 bekannt), VERSION 0.6.89,
   CHANGELOG, Tag `v0.6.89`, Deploy, Live-Anker (`catalog_size 70`).

Offen fuer R32: R31-02 gegen pyright statt pylsp; gilt die Schwelle auch fuer Methoden/TS/Go;
`insert_before`/`insert_after`/`move`/`safe_delete`/`format`/`migration` sind ungepruefte
Schreibpfade (27 Faelle deckten nur `rename`/`refactor`/`replace_body` ab).
