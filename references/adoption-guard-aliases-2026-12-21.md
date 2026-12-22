# Adoption 0.6.154 — Guard-Einschraenkung, origin=guard, tool_search-Aliase

Datenbasis: `~/.hermes/state.db` (messages, 30 Tage bis 2026-12-21), Guard-Blocks
erkannt an `role='tool'`-Inhalt mit `code_intel Guard`, Kommando aus dem
zugehoerigen `tool_calls`-Eintrag (`tool_call_id`). Reproduktion: nur lesende
SQLite-Abfrage + Regex-Klassifikation (Skript `scratch/adopt/guard_comp_probe`
in der Bau-Session, nicht Teil des Plugins).

## Block-Matrix (30 d)

Terminal-Guard-Blocks: **1.411**

| Klasse | Anzahl | Anteil |
|---|---|---|
| grep/rg/egrep/fgrep | 775 | 55 % |
| — davon ohne Sonderflags („simple“) | 443 | 57 % der greps |
| — davon mit -E/-v/-c/-l/-L/-o/-q u. a. | 332 | 43 % der greps |
| — davon ueberhaupt mit plain-Bezeichner-Muster | 209 | 27 % der greps |
| Lesekommando (cat/bat/less/nl/head/tail/sed/awk …) | 586 | 42 % |
| — davorgeschaltet `sed -n 'a,bp'` (Bereich) | 231 | 39 % der reads |
| — `head -N` | 135 | 23 % der reads |
| — `tail -N` | 152 | 26 % der reads |
| — echte Ganzdatei-Reads (cat/awk/less …) | 59 | 10 % der reads |
| sonstige (Command enthaelt Source-Pfad, kein erkanntes Read/grep) | 50 | 4 % |

Befund: 518 von 586 Leseblocks (88 %) sind ausdrueckliche Zeilenbereiche —
genau das, was `read_file(offset, limit)` erlaubt und was der
`read_file`-Guard nie verbietet. Und 566 von 775 grep-Blocks (73 %) sind
Regex-/Selektionsabfragen, die `code_search op=search` nicht ersetzen kann
(der `search_files`-Guard laesst Regex aus genau diesem Grund frei).

## Guard-Einschraenkung

Entscheid: Der terminal-Guard blockt nur noch **ersetzbare** Faelle —
dieselbe Linie wie der search_files-Guard (plain-Bezeichner blockt, Regex
frei) und die read_file-Regel (Bereich erlaubt, Ganzdatei nicht).

**grep-Zweig** (blockt nur wenn alle Bedingungen):
- Muster ist ein plain-Bezeichner (`_PLAIN_IDENT`), nicht Regex/Alternation;
- keine Regex-/Selektionsflags im grep-Aufruf: `-E`, `-v`, `-c`, `-l`, `-L`,
  `-o`, `-q`, `-f` (und `--extended-regexp/--invert-match/--count/
  --files-with-matches/--files-without-match/--only-matching/--quiet/--file`);
- Kontext-/Rekursions-/Gross-Klein-Flags (`-n`, `-r`, `-R`, `-i`, `-w`,
  `-A/-B/-C`) bleiben blockiert, solange das Muster plain ist.
Frei: Regex-greps, `grep -v/-c/-l/-o/-q/-f/-E`.

**Lese-Zweig** (blockt nur Ganzdatei-Reads):
- frei (Zeilenbereich): `sed -n '<a>,<b>p'` / `sed -n '<a>p'`, `head [-N]`,
  `tail [-N]`, auch in Pipelines;
- blockiert: `cat`, `bat`, `less`, `more`, `nl`, `tac`, `strings`, `sed`
  ohne `-n`/Bereich, `awk` ohne Bereich.
`read_file(offset, limit)` bleibt der genannte Ausweg; `_ALLOWED` und
`CODE_INTEL_GREP_GUARD=0` unveraendert.

Erwartung (Obergrenze, aus der Matrix): verbleibende Blocks ≤ 209 (grep) +
59 (Ganzdatei-Reads) + 50 (sonstige) ≈ **318 statt 1.411 (‑77 %)**. Die
Blockmeldung traegt seit 0.6.153 den fallbezogenen Aufruf mit Pfad/Suchbegriff.

## origin=guard

Zaehlung von Guard-Ersatzleistungen in der Nutzungsmessung:
- `usage.record_guard_served(tool, op, session_id, path=...)` schreibt eine
  JSONL-Zeile in `plugin-usage.jsonl` mit `origin: "guard"` (zusaetzlich zu
  den normalen code_*-Zeilen aus `on_post_tool_call`, die unveraendert bleiben).
- Aufgerufen wird es in `on_grep_guard` (und den search_files-/read_file-Guards)
  **nur wenn** der Ersatz-Payload tatsaechlich geliefert wird (nicht bei reiner
  Textmeldung oder Ablehnung).
- `~/.hermes/scripts/code_intel_adoption.py` liest `plugin-usage.jsonl`
  (`PLUGIN_USAGE_LOG`-Override beachten) und weist im Report/Segment
  `via_guard` getrennt aus (Anzahl + Anteil an Source-Suchen); diese Zeilen
  werden **nicht** in `code_intel_share_pct` (code_*-Tool-Calls aus state.db)
  eingerechnet — keine Inflation der Kennzahl.

## tool_search-Aliase

Steering-Sektion `code-intel` heute 2.566 Zeichen (davon deutsche
Zuordnungszeile ~500). `tool_search` indexiert nur die (englischen)
Tool-Beschreibungen; der Fix gehoert in die Sektion (kein Schema-Budget):

- Deutsche Stichwoerter je Dispatcher mit den **englischen Suchbegriffen** in
  Klammern, damit das Modell den tool_search-Query richtig formuliert:
  - `code_lsp` (reference, definition, diagnostics, signature, type,
    implementations)
  - `code_graph` (callers, callees, impact, dependency, cycle)
  - `code_edit` (rename, refactor, replace_body)
  - `code_git` (blame, history, timeline, diff, merge_conflict_finder)
  - `code_review` (review, security, duplicates, tests_for_symbol)
  - `code_meta` (index, workspace_symbols, dependency_risk,
    generate_tests, docstring_generate)
  - `code_search` (overview, symbols, search, search_by_error)
- Schluss-Satz bleibt: bei `tool_search` englische Tool-/Op-Namen suchen,
  nicht die deutsche Formulierung.
- Budget: Gesamtsektion ≤ 3.400 Zeichen (aktuell 2.566; +834 Reserve), im
  Test verankert; alle sieben Dispatcher und die wichtigsten Null-Ops aus
  `references/adoption-analyse-2026-12-21.md` muessen vorkommen.

## Umsetzung und Deploy 0.6.157

- Release 0.6.157 (nicht 0.6.154 — 0.6.154–0.156 sind von der bughunt-Session
  belegt): VERSION/plugin.yaml/pyproject, CHANGELOG-Eintrag, README.
- Commits: 227e561 (Guard-Einschraenkung + test_z-Shims), a8ff531 (origin=guard
  in usage + adoption-Skript), b8f8ed1 (Steering-Aliase), 4187a34 (Release).
- Deploy: `plugin-deploy code_intel` von 0.6.156 auf 0.6.157 @ 4187a347
  (8 Tools, 8 Hooks, 8 Tools erreichbar, swap ok). Neue Sektion/Guard-Regeln/
  Logging greifen ab der naechsten Session; Nachmessung nach 7 Tagen:
  `python3 ~/.hermes/scripts/code_intel_adoption.py --last 7` (guard_blocks →
  guard_served.served, tool_search-Queries mit Treffern pruefen).
