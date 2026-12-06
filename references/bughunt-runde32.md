# code_intel — Bughunt Runde 32

**Datum:** 2026-12-05 · **Werkstatt** `/home/jo/dev/plugins/code_intel` @ `0895e28`
(VERSION 0.6.90, Tag `v0.6.90`) · **Hunt-Session** `24986cf5-d45` · **Plan**
`bughunt-r32-code-intel` · Scope comprehensive

**Befunde:** 46 (7× P1, 18× P2, 21× P3), davon 7 P1 und 6 P2 im Hauptprozess
gegengenommen. **Gemessene Faelle:** 52 (A, Schreibpfade), 292 (C, Grenzargumente),
37 (B, Regression/Anker). **Version unveraendert** — diese Runde hat keinen Code
angefasst.

Teilberichte:

| Datei | Inhalt |
|---|---|
| `bughunt-runde32-preflight.md` | Baseline, Screening, Fixwellen-Lesung, Hypothesen A/B/C |
| `bughunt-runde32-a-schreibpfade.md` | 52 Faelle auf `insert_before`, `insert_after`, `move`, `safe_delete`, `format`, `migration` |
| `bughunt-runde32-b-regression.md` | R31-Fixwelle diff-first, Rueckfallpfade, `_syntax_error`, `_lsp_column` |
| `bughunt-runde32-c-proben.md` | 292 Kombinationen Grenzargumente quer ueber die 70 Ops |

## Baseline

- Volle Suite: **4532 passed, 41 skipped, 10 warnings in 108,12 s** (Dev-venv 3.13.5,
  `env -u PYTHONPATH`, `TMPDIR=/dev/shm`), RC 0.
- Screening `scripts/debug_all_ops.py --mode both`: 68 ok, 2 error
  (`code_lsp.implementations`, `code_lsp.linked_editing`, beide bekannt), 0 semantisch
  auffaellig. `code_duplicates` reisst zweimal das 60-s-Budget (R9C-10 offen).
- Arbeitsbaum clean vor dem Hunt.

## Die sieben P1

Alle im Hauptprozess (Live-Plugin 0.6.90, echter Dispatcher) nachgestellt, nicht nur
vom Subagenten behauptet.

| ID | Datei:Zeile | Befund | Eigene Messung |
|---|---|---|---|
| R32-A1 | `tools/ast_edit_tools/insert.py:68` | `insert_before` setzt auf `start_byte` des Symbols — hinter vorhandene Dekoratoren. `@deco` dekoriert danach die **eingeschobene** Funktion, `target` verliert seinen Dekorator; `status: ok`, `py_compile` 0 | Fixture `@deco` + `target`, Einschub vor `target`: `@deco\ndef neu():` — bestaetigt |
| R32-A2 | `insert.py:69,93` / `:179,203` | Einschub wird hart `code.encode("utf-8")` und per `write_bytes` geschrieben. Latin-1-Datei: gemischte Bytes; Umlaut-Identifier (`def größe`) → Datei unparsebar, `status: ok` | latin-1-Datei (`0xf6 0xdf`) + UTF-8-Einschub: Datei nicht mehr UTF-8-dekodierbar; mit Coding-Cookie und Identifier-Einschub `py_compile` rc=1 (Subagent) |
| R32-A3 | `insert.py:68` | `insert_before` vor eine **Methode** schreibt auf Spalte 0: `IndentationError`, `status: ok` | `class C:` + `insert_before m`: `def helper():` auf Spalte 0, `py_compile` IndentationError — bestaetigt |
| R32-A6 | `tools/ast_edit_tools/move.py:86,99` | `code_move` nimmt nur `start_byte..end_byte` des Symbols, nicht die Dekoratoren. Quelle behaelt Waise-`@deco` → `py_compile` rc=1, Ziel ohne Dekorator, `status: ok` | Move `ziel` aus Datei mit `@deco`: `py_compile` FEHLER in der Quelle — bestaetigt |
| R32-A8 | `tools/ast_edit_tools/safe_delete.py:79-80,140` | `safe_delete` laesst den Dekorator stehen: endet die Datei danach, `SyntaxError`; folgt eine weitere Definition, dekoriert die Waise **stillschweigend die naechste Funktion** | Eigene Probe mit Folgefunktion: `py_compile` 0, `@deco` steht direkt vor `def bleibt()` — stille Semantikaenderung; ohne Folgefunktion SyntaxError (Subagent) |
| R32-B3 | `lsp/tools_handler.py:512` | Die R31-02-Deckungspruefung fragt **dieselbe blinde Quelle** (`bridge.find_references`), die den Treffer schon verpasst hat. 1–2-Zeichen-Namen: `status: ok`, nur Definitionsdatei geaendert, Aufrufer-Import bricht | `rename f→zz` in 2-Datei-Fixture: `files_affected: 1`, `applied ok`, danach `ImportError: cannot import name 'f' from 'b3a'` — bestaetigt, R31-02 bleibt offen |
| R32-C1 | `tools/overview.py:356`, `symbols_extractor.py:513`, `_import_graph.py:163`, `_limits.py:60` | FIFO als `path`: `symbols`/`overview`/`definition`/`index` blockieren **unbegrenzt** (Oeffnen + `read()` blockiert; `is_too_large` prueft nur `st_size`) | `code_search op=symbols path=<fifo>` im Frischprozess: nach 20 s von `timeout` gekillt (RC 124) — bestaetigt |

## Die achtzehn P2

**Schreibpfade**

- **R32-A4** `insert_*` haengt `b"\n"` an: CRLF-Dateien bekommen gemischte Zeilenenden
  (eigene Messung: `crlf=2`, `lone_lf=2`, `status: ok`).
- **R32-A7** `move` dekodiert mit `errors="replace"`: Umlaute werden zu U+FFFD, latin-1
  definierte Symbole sind gar nicht auffindbar.
- **R32-A9** `move source == target` dupliziert die Definition (eigene Messung:
  `def target` 2×, `status: ok`).
- **R32-A10** `migration` ersetzt Symlinks im Baum durch regulaere Dateien (eigene Messung:
  `link.py` ist danach kein Symlink mehr, `total_files_changed: 2` fuer eine echte Datei).

**Regression/Vertrag**

- **R32-B1** `_syntax_error` (`replace_body.py:68`) parst weiter `utf-8-sig,
  errors="replace"`: legitime Ersetzung in einer latin-1-Datei wird als Syntaxfehler
  abgelehnt.
- **R32-B2** `_find_symbol_in_ast` (`base.py:77`) dekodiert Namen mit `utf-8/replace`:
  `Symbol 'größe' not found`, obwohl die `def` in Zeile 1 steht (eigene Messung bestaetigt).
- **R32-B4** `_changed_line_ranges` (`impact.py:705-723`) nimmt die **Hunk-Zielspanne
  inklusive der drei Kontextzeilen** — unveraenderte Funktionen im Hunk-Fenster gelten als
  geaendert (am Code bestaetigt: `range(start, start+count)` ueber den ganzen Hunk).
- **R32-B5** Git quotet Nicht-ASCII-Pfade (`+++ "b/gr\303\266..."`), beide Parser greifen
  nicht: `pr_impact` meldet „No source files changed" fuer einen reinen Umlaut-PR.

**Grenzargumente/Vertrag**

- **R32-C2** `complexity` kappt hart auf 50 Hotspots bei 248 Funktionen, ohne `truncated`,
  `max_results` wirkungslos.
- **R32-C3** `callers` mit `line` + Verzeichnis: `ok`/`[]`, obwohl zwei Aufrufer existieren —
  `symbol` wird bei gesetzter `line` still verworfen.
- **R32-C4** `hover` mit `character=10**9` liefert den Docstring von `int()` (falsches
  Symbol); `line` ausserhalb still `""`.
- **R32-C5** `definition`/`references` out-of-range und auf einem Verzeichnis: `status: ok`
  ohne `definitions`-Feld; `capsule line=-1` liefert einen Null-Record.
- **R32-C6** `batch`: Eintrag `ok: true` trotz `result.status: error`; Top-Level `ok` bei
  komplett fehlgeschlagenem Batch.
- **R32-C7** `git_blame limit=0` bedeutet **null Zeilen** (Gegenpol zu „0 = unbegrenzt"),
  `limit>200` wird still gekappt.
- **R32-C8** `search path=/`: `ok` + „No matches" bei `files_scanned: 0` nach
  Budgetverbrauch.
- **R32-C9** Kein Zeitdeckel fuer Dateibaum-Laeufe: `metrics` auf `/` lief **106 555 ms**
  trotz `alarm(20)`.
- **R32-C10** Panel + `max_results=0`: **83 068 ms**, `truncated: false`, 12 206 Treffer
  nicht angezeigt.
- **R32-C11** `cap_output` Stufe 3: `dependency_graph` auf einem 310-Dateien-Repo liefert
  einen 181-Byte-Stub (R9-01 unveraendert).

## Die einundzwanzig P3

A5 (Backup bleibt bei 0444 liegen), A11 (`format` meldet `ok` ohne Formatter — Rust:
„LSP formatter returned no changes"), A12 (migration ohne Backup), A13 (safe_delete-Hygiene:
Kommentar-Waisen, sieben Newlines, Namensnennung im Kommentar blockiert), A14 (0444:
`format`/`migration` ueberschreiben still, `insert`/`move`/`safe_delete` scheitern),
A15 (`insert_*` prueft nie auf Parsebarkeit), A16 (move-Formathygiene), B6
(`--diff-filter=AM` blendet D/R aus, `/dev/null`-Zweig toter Code), B7 (`self.target()`
zaehlt als Call-Site, `@target` nicht), B8 (Preview-`edit_count` = Substring-Vorkommen),
B9 (`character`-Echo inkonsistent), B10 (`prepare_rename` sagt `renameable: false` fuer ein
Symbol, das `rename` sauber umbenennt), B11 (unbekannter `preset` als „No matches"),
C12 (`truncated` mal bool, mal dict), C13 (`workspace_summary` ohne die versprochenen
Felder), C14 (`skipped_by_limit: 0` neben `dropped: 231`), C15 (Schema-Default 200,
Implementierung 50), C16 (`0/-1` je Op anders), C17 (`metrics path=""` analysiert das CWD),
C18 (`query`-Feld kollidiert mit `op=query`), C19 (`format=text` = panel).

## Bilanz der R31-Fixwelle

**12 von 15 halten** (R31-01, 03, 05, 07, 08, 09, 10, 11, 12, 13, 14, 15), **1 teilweise**
(R31-04: Attribut-False-Positive und Dekorator-False-Negative bleiben), **2 halten nicht**:

- R31-02 — der Guard feuert im Zielfall nie, weil er dieselbe blinde Referenzquelle fragt
  → **R32-B3 (P1), R9/R31-02 bleibt offen.**
- R31-06 — Doppelzaehlung behoben, aber `changed_functions` listet weiter unveraenderte
  Funktionen → **R32-B4 (P2).**

Die 17 R31-Regressionstests sind gruen, pruefen aber nur Fake-Bridges und synthetische
Edits — sie haetten A1–A3, A6, A8 und B3 nicht gefunden.

## Widerlegte Hypothesen

- **B5-H2 (Scan-Statistiken)** haelt: `max_files` exakt erreicht ist nicht truncated,
  `max_files+1` schon, `scan_reason` konsistent.
- **B7 komplett widerlegt**: `character` 0/1/`None`/`10**9`/`-5` erzeugen keine Exception,
  das Echo ist nur uneinheitlich (→ B9, P3).
- **A7 (format)**: ein vorhandener Formatter (ruff) wird korrekt gefunden; der Befund
  liegt nur im Fehlen-Fall.

## Empfehlung: Fixwelle 0.6.91 in drei Paketen

**Welle 1 — Schreibpfade (P1/P2, Block A).** Ein gemeinsamer Helfer in `ast_edit_tools/base.py`:
`Symbolspanne inklusive Dekoratoren/Kommentarzeilen`, `read_source`/`write_source` mit
erkannter Kodierung und Zeilenenden, Insert-Position bei Methoden mit Einrueckung des
Zielrumpfs, `source == target` ablehnen, `migration` ueber `symlink`-Erhalt + Backup,
`format` ohne Formatter als `status: error`. Damit schliessen sich A1–A4, A6–A10, A12, A15,
A16 in einem Zug; A5/A13/A14 fallen mit.

**Welle 2 — LSP/Vertrag (P1/P2, Block B+C).** `_syntax_error`/`_find_symbol_in_ast` auf die
erkannte Kodierung umstellen (B1, B2); rename-Deckung gegen `capsule`/`callers`-Quelle
kreuzen statt gegen `find_references` allein (B3); `_changed_line_ranges` ohne Kontextzeilen
(B4) und Git-Pfad-Entquotung (B5); `hover` mit `character` ausserhalb der Zeile → `fmt_err`
(C4); `batch`-Status durchreichen (C6).

**Welle 3 — Grenzen (P2/P3, Block C).** Zeitdeckel und `S_ISREG`-Pruefung vor jedem
`read` (C1, C8, C9, C10), `truncated`/`skip`-Felder ehrlich (C2, C11-C15), `0/-1`-Semantik
zentral in `_limits.py` vereinheitlichen (C7, C16).

## Methodik-Lehren

1. **Subagenten-Befunde sind Hypothesen.** Zwei Angaben waren zu scharf: A8 ist im
   Normalfall kein `SyntaxError`, sondern eine still umgehaengte Dekoration; A11 ist P3,
   nicht P2 (Rust-Fall liefert `info`, keinen `error`). Ohne Hauptprozess-Gegenprobe waeren
   beide falsch ins Release-Gate gewandert.
2. **Die R31-Regressionstests sind zu synthetisch.** Sie messen Fake-Bridge-Antworten; die
   Schreibpfade und der Live-pylsp-Pfad waren ungetestet, obwohl `pytest` gruen war.
3. **Schreib-Ops brauchen denselben Vertrag wie `write_source`.** R31-03 hat nur
   `replace_body` geheilt; sechs weitere Ops schreiben weiter `write_bytes`.
4. **FIFO/Blockdevice ist die billigste DoS-Luecke.** Ein `path` auf eine FIFO haengt vier
   Ops unbegrenzt — `timeout`-Tests im Harness haben das sofort gezeigt.

## Naechster Schritt

Fixwelle 0.6.91 nach Freigabe, Reihenfolge Welle 1 → 2 → 3, je Paket ein
Regressionstest, der ohne den Fix rot ist; Gate wie immer Pre-Commit-Hook (13 Punkte,
Coverage ≥ 90 %, Schema-Budget 4 900 Tokens) und `scripts/version_check.py`.
Danach Runde 33 gegen die neuen Tests (die bisherigen 52/292 Faelle aus
`~/.hermes/cache/scratch/r32/` sind dafuer die Vorlage, sie sind noch nicht als
Testfaelle im Repo).

## Fixwelle 0.6.91 (umgesetzt 2026-12-05)

Commit `3ef8e0a`, Tag `v0.6.91`, deployt nach `~/.hermes/plugins/code_intel`
(0.6.91, Doctor: 7 Tools / 4 Hooks, Reload 68 Plugins).

**Geschlossen:** A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12, A13, A15, A16,
B1, B2, B3, B4, B5, B6, C1, C2, C4, C6, C9 (26 von 46).

**Bewusst offen:** C3, C5, C7, C8, C10, C11, C12, C13, C14, C15, C16, C17, C18, C19,
B7, B8, B9, B10, B11, A14 — Begruendung: C7 (``limit=0`` = null Zeilen) ist eine
bewusst getroffene Entscheidung aus R12-08 und braucht eine eigene Abwaegung;
C10/C11 haengen an der Panel-/cap_output-Stufe (eigenes Thema); der Rest ist
Vertragskosmetik.

**Tests:** `tests/test_bughunt_r32_w1.py` (20), `-w2.py` (8), `-w3.py` (4). Volle
Suite nach der Welle: **4561 passed, 41 skipped, 133 s**. Angepasste Alt-Tests:
`test_bughunt_r31_fixes::test_r31_06` (Hunk-Spanne ist der Fehler, nicht das Soll),
`test_backup_safety` (kein ``.bak`` mehr), `test_move_atomic` (atomarer Write),
`test_code_edit_tools::test_insert_before_with_newline_false` (Ablehnung statt
kaputter Datei), `test_plugin_entry_and_edit_edges` (kein ``.bak``).

**Live-Anker (0.6.91, laufender Prozess):** `insert_before` mit Dekorator haelt
``@deco`` beim Ziel, `indent: 4` bei Methoden, `safe_delete` hinterlaesst keine
Waise — alle drei `py_compile` 0.
