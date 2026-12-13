# Bug-Hunt Runde 45 — code_intel 0.6.122

Datum: 2026-12-12 · HEAD `2d2b6ac` · VERSION 0.6.122 · Hunt-Session siehe Store
Interpreter: `~/.hermes/hermes-agent/venv/bin/python3` 3.13.5 · Fixtures `/dev/shm/r45-verify`
Detailberichte: `bughunt-runde45-diff.md` (Fixwellen-Audit), `bughunt-runde45-laneA/B/C.md`,
Nachstellung `~/.hermes/cache/scratch/r45-code-intel/verifiziert.md`

## Messbasis

| Messung | Ergebnis |
|---|---|
| Baseline `pytest tests/ -q --no-cov` | **5152 passed, 40 skipped, 0 failed** (163 s, R44: 5055) |
| Op-Screening `debug_all_ops --mode both` | 70 Ops, 66 ok, 4 error (alle vier Legit-Liste) |
| Query-Smoke | 5 rote Literale, alle klassifiziert, kein Produktiv-Query defekt |
| Diff-Basis | `v0.6.118..HEAD`, 15 Quelldateien, 729 Diff-Zeilen, 14 Fixes geprüft |
| Teilnehmer | Hauptprozess + 3 Lanes parallel (je Frischprozess gegen den Arbeitsbaum) |

## Bilanz

**5 × P1 · 21 × P2 · 20 × P3** (46 Befunde) + 7 Widerlegungen.

| Lane | Achse | P1 | P2 | P3 |
|---|---|---|---|---|
| A | Fallback ohne ast-grep (Env, PATH, Use-Case) | 1 | 5 | 6 |
| B | Regression Welle 1-4 + offene R44-Punkte | 2 | 8 | 7 |
| C | Ehrlichkeits- und Grenzverträge aller Ops | 2 | 8 | 7 |

## Die fünf P1 (im Hauptprozess nachgestellt)

### R45-A-01 — `code_refactor` löscht Folgezeilen bei verschachtelten mehrzeiligen Treffern
`tools/pattern.py:205-214`. Fixture `foo(foo(1))` mit `x = 9` danach → nach
`pattern="foo($A)" rewrite="bar($A)" dry_run=false`: Datei 38 → 25 Bytes, **`x = 9` weg**,
`compile` OK, Payload `status ok / applied true / match_count 2`. Der innere Treffer kollabiert
Zeilen, der äußere `er`-Index zeigt danach auf eine fremde Zeile, `lines_out[sr:er+1]` schluckt sie.
Eskalation von R44-05 (einzeilig: „2 gemeldet, 1 wirksam", Datei intakt) — hier Datenverlust bei
Erfolgsmeldung. Fix: Teilmengen-Auswahl (nur äußerste oder nur innerste Treffer) oder Ersetzung
über Byte-Offsets auf den Original-String statt über Zeilenindizes.

### R45-B-01 — `code_impact` blockiert unbegrenzt an einer FIFO
`tools/impact.py:135` (`_impact_ast_fallback`): `f.read_text()` über alle per glob gefundenen
`*.py`, ohne `file_problem`. Kindprozess mit 25-s-Timeout: **TimeoutExpired**; ohne FIFO **rc=0**.
Damit die **sechste** Lesestelle derselben Klasse, die R44-03 (fünf Stellen) nicht erfasst hat.

### R45-B-02 — R44-10: kaputte Datei ist eine Freifahrt für jeden Rewrite
`_write_gate.py:99-102`. In einer Datei mit einem Fehler in Zeile 4 zerstörte
`pattern="return $X" rewrite="return ($X"` **zwei vorher gültige Funktionen**; Payload
`status ok / applied true`, kein `warning`, kein `gate_skipped`. `compile()` zeigt weiter nur den
vorbestehenden Fehler. Der Reparaturpfad darf offen bleiben — aber ohne Hinweis und ohne Delta
(`line`/Fehlertext-Vergleich Original ↔ Kandidat) ist die Zerstörung unsichtbar.

### R45-C-01 — Deckel `0` ist eine stille Leerliste, der Zähler sagt etwas anderes
`graph_query callers top_n=0` → Liste 0, `caller_count 2`, `status ok`, kein `truncated`.
`hot_paths top_n=0` → Liste 0, `total_edges 464`, `status **ok**` — bei `top_n=1` liefert dieselbe
Op `partial` + `truncated {dropped 52 of 72}`; bei `0` verschwindet der Hinweis.
`duplicates top_n=0` → Liste 0, `groups 392`, `partial` mit einem `truncated`, das die
`max_files`-Kürzung erklärt und die weggefallene `top_n`-Kürzung verschweigt.
Der Guard im selben Plugin (`namespaces.py:671-679`) behauptet „0 means unlimited".

### R45-C-02 — `code_capsule` / `code_symbols` sprengen den Handler
`capsule.py:164`, `symbols_extractor.py:557/559`: `chmod 000` → **`PermissionError`** statt
`status: error`. Gegenprobe `code_search op=symbols` auf derselben Datei: sauber `status: error`
mit `[Errno 13]`.

## Die 21 P2 (je mit Reproduktion im jeweiligen Lane-Bericht)

| ID | Befund | Ort |
|---|---|---|
| A-02 | Fallback-`files_scanned` zählt nur Trefferdateien → „0 gescannt" bei trefferlosem Lauf | `tools/batch.py:1067,1124` |
| A-03 | Fallback ohne `file_glob` schreibt in **jede** Datei des Baums (`.git/config`, `NOTES.md` real geändert) | `tools/batch.py:562,618-627` |
| A-04 | Fallback-Gate prüft alle Dateien in **einer** Sprache → falsch grün / falsch rot | `tools/batch.py:1208` |
| A-05 | Dry-Run vs. Apply bei ast-grep-Metavariablen ohne CLI: `ok/0 Treffer` vs. harter Fehler | `tools/batch.py:490-499` |
| A-06 | CRLF-Datei + `$`-Anker: 0 Treffer, `status ok`, kein Hinweis | `tools/batch.py:630` |
| B-03 | `$A + $B` auf `a + b + c`: valider Rewrite wird komplett abgelehnt | `tools/pattern.py:205-214` |
| B-04 | R44-14: `line` wird geklemmt, `context_end` nicht | `tools/blame.py:204,213-215` |
| B-05 | R44-08: `last_failure()` ohne Methodenfilter → fremder LSP-Fehler als Ursache | `lsp/extra/completion.py:106,490` |
| B-06 | R44-12: unlesbar/nicht-regulär → `ok` + falsche Ursache (9 Ops) | `lsp/heuristics.py:279,368,284` |
| B-07 | `batch_refactor`-Dry-Run ist kein Preview des Apply (R44-04-Lücke) | `tools/batch.py:874-876` |
| B-08 | Batch-Rollback-Payload widerspricht sich bei `pre_existing` | `tools/batch.py:1013-1029` |
| B-09 | `insert_after`/`insert_before` in tab-indentierten Python-Dateien unmöglich | `tools/ast_edit_tools/base.py:340-348` |
| B-10 | `name_path` mit ≥2 Elternstufen: falsch-negativ **und** falsch-positiv | `tools/ast_edit_tools/base.py:160-169` |
| C-03 | 42 Legacy-Tools umgehen den Deckel-Guard; `max_count=0` behauptet `total_commits: 0` bei zwei Commits | `namespaces.py:665-679`, `tools/git.py:345` |
| C-04 | `max_files=0` bedeutet dreierlei: unbegrenzt / null Dateien / Fehler | `duplicates_extractor.py`, `search_by_error`, `impact.py:719` |
| C-05 | `would_write` ist str, `None` oder bool — je Op; bei Body > 4000 Zeichen `None`, `truncated` nennt nur `diff`/`message` | `replace_body.py:287` |
| C-06 | Unlesbare/binäre Datei → `status:ok` mit falschem Grund | `knowledge_graph.py`, `lsp/handlers.py` |
| C-07 | `line`-Obergrenze fehlt bei `callers`/`impact`: `line=1e9` → `ok` mit 0 Treffern | `_guards.py:95` deckt nur `line < 1` |
| C-08 | `depth=0` halbiert den Scan still (`metrics`, `cycle_detector`) | `tools/metrics.py`, `graph_analysis.py:70` |
| C-09 | `code_overview`: `count 7` bei 8 Dateien, innerer `error`, oben `ok` ohne `partial` | `tools/overview.py` |
| C-10 | `path=""` wird still zum Arbeitsverzeichnis (bis 147 Dateien, 186 KB Payload) | Legacy-Pfadauflösung |

## Die 20 P3

A-07 `write_errors` fehlen im Early-Return · A-08 irreführende Fehlertexte im Fallback ·
A-09 `refactor`-Summary zählt Treffer weg · A-10 `CODE_INTEL_NO_AST_GREP` gilt nur für
`batch_refactor` · A-11 `migration` ohne `ast_grep_py`: `partial` statt `error`, Dry-Run ohne
Vorschau · A-12 **Testlücke: der CLI-Schreibpfad `_ast_grep_apply` wird von der r44-Suite nie
gefahren** (13 Tests Fallback, 8 refactor_apply, 97 passed in beiden Modi, 0 Zweig-Unterschiede) ·
B-11 mehrzeiliger String wird mit-eingerückt · B-12 Tab-Vorindent bleibt als Tab · B-13
`git_blame` auf leerer Datei: roher lokalisierter git-Fehler · B-14 `_module_only_reference`
filtert f-String-Treffer weg · B-15 `new_is_template` trotz berechnetem Ergebnis · B-17 zwei
15-s-LSP-Timeouts hintereinander, `definition` verschweigt den Timeout · B-18 Sammel-Scans melden
übersprungene nicht-reguläre Datei nicht · C-11 13 Legacy-Ops ohne `status` · C-12 `cap_output`
deckelt nur den ns-Pfad · C-13 `git_blame limit=0` echo't einen fremden Wert · C-14 `fmt`-Enum
inkonsistent · C-15 `batch_refactor` nach Restore: Zähler fehlen/widersprechen · C-16 `symbols`:
falsche Diagnose bei nicht passendem `pattern` · C-17 `None`-Felder: zwei legitim, eines irreführend.

## Was die Wellen 1-4 halten (belegt grün)

- R44-01 Fallback-Gate: Rollback ist **byte-identisch** (SHA, CRLF-Zähler, Dateimodus geprüft).
- R44-06: latin-1 liefert jetzt eine Änderungsliste statt einer stillen Null.
- R44-09 `\$`-Escape hält, auch gemischt mit `$CAP`.
- R44-10 im **Reparatur**-Fall: eine kaputte Ausgangsdatei blockiert den Rewrite nicht mehr
  (der Verdacht „blockiert weiterhin" ist widerlegt — der Preis ist B-02).
- R44-04: `safe_delete`/`migration`-Dry-Run setzen jetzt den Gate-Hinweis; `refactor` liefert
  `would_write`/`preview`.
- R44-07 rename-Gegenprobe lässt die vier gemeldeten Muster durch.
- R44-13a/b: negative Deckel werden abgelehnt, `max_findings=0` ist unbegrenzt (C-01 zeigt die
  verbliebenen drei Ops).

## Widerlegt (7, aus Lane A/B)

u. a.: „Fallback schreibt ohne jedes Gate" (Gate greift, Rollback byte-identisch) ·
„`_wss_ast_fallback` ist über keinen registrierten Op erreichbar" (zurückgezogen, B-16) ·
„R44-10 blockiert Reparaturen weiter" · „latin-1 = stille Null ohne Änderungsliste".

## Lehre der Runde

Die Vorrunde hat Gates gebaut und **den ast-grep-Zweig** getestet. R45 zeigt: der Fallback-Zweig
ist der gefährlichere — er schreibt in `.git/config`, wenn `file_glob` fehlt (A-03), er verliert
Zeilen (A-01), und die r44-Suite fährt den CLI-Schreibpfad **null** Mal (A-12). Für jede
Gate-Verschärfung gehört ab jetzt ein Fall mit `CODE_INTEL_NO_AST_GREP=1` **und** ohne
`file_glob` in die Suite.

## Empfehlung Runde 46 (Reihenfolge)

1. B-01 + C-02: `file_problem` an die sechste Stelle und in die zwei Legacy-Reader — dieselbe
   Klasse, zwei P1, wenig Risiko.
2. A-01: Ersetzung auf Byte-Offsets umstellen; `match_count` = tatsächlich angewandte Änderungen.
3. C-01: Deckel-0 zentral im Guard normalisieren (`0` → unbegrenzt oder ablehnen), nicht in drei
   Handlern.
4. B-02: Delta-Prüfung im Gate + `gate_skipped`-Marker.
5. A-03: `file_glob`-Default auf Quellcode-Endungen statt „jede Datei".
6. A-12: CLI-Schreibpfad in die Suite aufnehmen.

## Umsetzungsstand der Fixwellen (2026-12-12)

| Welle | Version | Commit | Behoben |
|---|---|---|---|
| 1 | 0.6.123 | `526b9dd` | R45-B-01 (impact-FIFO), R45-C-02 (capsule/symbols PermissionError), `file_problem` prüft Leserechte |
| 2 | 0.6.124 | `bad84de` | R45-A-01 (Datenverlust bei verschachtelten Treffern), ehrliche Zähler (`matches_found`, `nested_skipped`) |
| 3+4+5 | 0.6.126 | `4ee692a` | R45-C-01/C-04 (Deckel 0 = unbegrenzt, 17 Slice-Stellen), R45-B-02 (`gate_skipped` + `status: partial`), R45-A-03 (Fallback nur Quellcode), R45-B-04 (blame-Fenster), R45-C-10 (ns-Pfad: leerer `path`) |
| 6a/7/8 | 0.6.127 | `2a3cba5` | R45-A-02 (`files_scanned` zählt Kandidaten), R45-A-04 (Gate-Sprache je Datei), R45-B-03 (durch `_select_outermost` behoben, neu abgesichert), R45-B-08 (Zähler nach Restore), R45-B-09 (Tab-Einrückung via `_indent_prefix_at`), R45-B-10 (`name_path` in Schreibrichtung), R45-C-08 (`depth < 1` = Fehler) |
| 9 | 0.6.128 | `d3ffacd` | R45-C-07 (`line`-Obergrenze für alle Dispatcher-Ops), R45-C-09 (`overview` zählt alle Dateien, `status: partial` + `errors`) |
| A | 0.6.129 | `c5b1923` | R45-C-05 (`would_write` bool + `would_write_content`), R45-C-06 (unlesbar/FIFO → Fehler in Registrierung *und* Dispatcher), R45-C-10 (leerer Pfad auch im Legacy-Pfad) — neue Datei `_legacy_facade.py` |
| LSP | 0.6.130 | `ea72d4f` | R45-B-05 (`last_failure` mit Methodenfilter, `unsupported_method` zählt nicht mehr als Timeout), R45-B-06 (Pfadprüfung für 27 LSP-Tools; `document_symbols`/`hover`/`definition` auf chmod 000, FIFO und Symlink-Verzeichnis) — Detail: `bughunt-runde47-lsp.md` |
| Rest | 0.6.131 | `6926a03` | R45-A-06 (CRLF + `$`-Anker), R45-A-05 (Guard für Dry-Run *und* Apply), R45-B-07 (Dry-Run baut Kandidat und prüft Syntax), R45-C-03 (`max_count=0`/`max_files=0` = unbegrenzt in der Legacy-Fassade) — Detail: `bughunt-runde48-c03.md` |

Alle fünf P1 der Runde sind behoben; jede Welle mit eigener Gegenprobe im
Worktree (`_select_outermost`, `file_problem`-Rechte, `_fallback_extensions`,
`gate_skipped`) und grüner Suite. Teststand: 5179 passed / 40 skipped / 0 failed
in 195 s (Baseline der Runde: 5152). Pre-Commit: 16/16 Checks, Coverage 91 %,
Sammelminimum 5208 von 5095.

Hinweis zur Historie: Welle 3, 4 und 5 landeten in **einem** Commit
(`4ee692a`, Version 0.6.126). Beide Einzelversuche wurden vom **Coverage-Gate**
abgebrochen, nicht von einem Index-Lock:

- W3 (`0.6.125`) scheiterte an `test_r41_welle2::test_numeric_capture_mit_regex_muster_funktioniert`:
  der neue Quellcode-Filter im Fallback traf die bewusst übergebene `.txt`-Datei.
  Behoben durch die Einzeldatei-Ausnahme in `_fallback_apply` (`valid_extensions = set()`
  wenn `root.is_file()`).
- W4 (`0.6.126`) scheiterte an `test_r45_w5::test_empty_path_is_rejected` — meinem
  eigenen, damals noch falschen Test (er erwartete den Text „kein Ziel" beim
  required-Check). Korrigiert, danach grün.

Im Sammel-Commit waren beide grün (16/16 Checks, 480 s). Die CHANGELOG-Einträge
0.6.125 und 0.6.126 beschreiben genau die enthaltenen Änderungen.

**Noch offen aus R45**: nur die drei P3-Sammelposten (A-07..12, B-11..18,
C-11..17 — 20 Einzel-P3, noch nicht einzeln triagiert). Alle 5 P1 und alle
18 P2 der Runde sind behoben.

## Store-Triage (nachgezogen)

- R44-Session `8d2d67f1-028` (18 Findings, alle `open`): **12 auf `fixed`** (R44-01, -02, -03,
  -04, -06, -07, -08, -09, -10, -11, -13, -14 — Beleg `bughunt-runde45-diff.md`), mit Note auf
  den jeweiligen Rest (der als neues R45-Finding weiterlebt). 4 P3-Sammelposten auf `triaged`
  (Rest in R45 übernommen). **Offen bleiben R44-05** (`2d89a411`, in R45-A-01 zum Datenverlust
  eskaliert) **und R44-12** (`cccb89a1`, als R45-B-06 bestätigt).
  Korrektur gegenüber dem R44-Bericht: **R44-06 ist erledigt** — Lane A hat den latin-1-Fall
  gemessen (Änderungsliste statt stiller Null); die stille Null sitzt im Dry-Run (R45-A-05).
- R43-Session `296af1a0-6e8`: 34 Findings `verified`, **nicht pauschal geschlossen**. Ein
  Sammel-`fixed` wäre unbelegt — der Einzelabgleich gegen 0.6.122 ist ein eigener Durchgang
  (Runde 46). Arbeitsliste mit ID/Severity/Titel:
  `~/.hermes/cache/scratch/r45-code-intel/altlast-r43.json`. Sicher belegt gefixt sind daraus
  `8b98153f`, `d9381a3c`, `9549dcd1`, `a2268d53`, `16b1e606` (R44-Wellen); `d9f52dc3`
  (Platzhalter-Guard) ist **nicht** gefixt, sondern als R45-B-03 wieder da.
- Neue Hunt-Session **`60bb7321-4ee`** mit 29 Einträgen: 5 P1, 21 P2 einzeln und 3 P3-Sammelposten
  (die 20 P3 stehen vollständig in den Lane-Berichten, je ID einzeln aufgeführt).

## Randnotizen

- Während der Runde meldeten zwei fremde plan_follow-Sessions („2026-12-12-fixwelle-1-zu-…",
  `20261212_131029`) 12× „bin in deinem Projekt aktiv". Der Arbeitsbaum blieb bei `2d2b6ac`,
  `git status` zeigte nur die Runde-45-Berichte.
- `debug_all_ops` markiert vier „None-Felder"; zwei sind legitim (`completion.character`,
  `blast_radius.depth_note`), eines ist irreführend (C-05), eines ungeprüft (`insert_after.raw_code`).
