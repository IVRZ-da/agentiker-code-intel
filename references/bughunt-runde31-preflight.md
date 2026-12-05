# Bughunt Runde 31 — Preflight

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `a75fcdf` (VERSION 0.6.88)
· Live `~/.hermes/plugins/code_intel` VERSION 0.6.88 (identisch) · Plan `bughunt-r31-code-intel`

## Baseline

| Pruefung | Ergebnis |
|---|---|
| Volle Suite (Dev-venv 3.13.5, `TMPDIR=/dev/shm/r31tmp`, `env -u PYTHONPATH`) | **4456 passed, 41 skipped, 6 warnings in 107,2 s** |
| Screening `scripts/debug_all_ops.py --mode both` (70 Ops) | **68 ok, 2 error, 0 semantisch auffaellig** |
| Rote Ops | `code_lsp.implementations` (keine Implementierungen fuer Symbol) und `code_lsp.linked_editing` (keine Ranges) — beide seit R28 als legitime Leerantwort gefuehrt, kein Befund |
| Arbeitsbaum vor dem Hunt | clean (`git status --porcelain` leer) |

Rohdaten: `/home/jo/.hermes/cache/scratch/r31-baseline.log`, `r31-ops.json`, `r31-ops.log`.
Das Screening liefert in dieser Runde **keinen** Einstieg — alle Befunde muessen aus gezielten
Proben kommen.

## R30-Fixwelle

Geprueft gegen `git diff v0.6.87..HEAD -- lsp tools` (9 Quelldateien, 228 Insertions), nicht
gegen das CHANGELOG.

| Fix | Deklarierter Ort | Urteil |
|---|---|---|
| R30-01 `transitive_importers` | `tools/impact.py` (blast_radius + pr_impact) | haelt: Feld, `unit`/`method`/`hint`, Empfehlungstext umbenannt |
| R30-02 Cache-Stamp | `lsp/bridge/server.py::_cached_read_lines` + `_stat_stamp` | haelt: `(mtime_ns, size)` im Tupel, Altform `len>2` |
| R30-03 Text-Fallback | `lsp/call_hierarchy.py::_callers_from_text_references` | haelt mechanisch: `_raw` existiert (`lsp/tools_core.py:394/497`), Fallback nur ohne LSP |
| R30-04 Depth-Cut | `tools/path_hints.py::walk_files(stats=…)` + `search_extractor.py` | haelt: `stats` im `finally`, `scan_reason`/`scan_hint` in beiden Scannern |
| R30-05 `_definition_kind` | `tools/unused.py` | haelt |
| R30-06 `_directory_error` | `tools/graph_analysis.py` (drei Ops) | haelt |
| R30-07 `implementations`-Text | `lsp/extra/definition.py` | haelt (Screening zeigt den neuen Text) |
| R30-08 `character` | `lsp/extra/completion.py` | haelt fuer `None`; Grenzfall `0` offen (siehe H8) |

Offene Punkte aus R30: keine (Report-Abschnitt „Naechster Schritt" abgearbeitet).

## Hypothesenliste (Auftrag der Proben)

Aus dem Diff abgeleitet, jede mit konkreter Vermutung. Pruefen, belegen oder widerlegen —
ein widerlegter Punkt gehoert als `WIDERLEGT` in den Probebericht.

- **H1 `character=0`.** `int(character) if character else 1` — eine explizit uebergebene Spalte 0
  (LSP ist 0-basiert) wird still zu 1, `character_defaulted` meldet dabei `false`. Eingabe
  veraendert, ohne Hinweis.
- **H2 Cache-Gleichstand.** Stamp ist `(mtime_ns, size)`; bei gleicher Groesse und
  zurueckgesetzter mtime (Restore, `os.utime`) bleibt der Cache bis 30 s stale. Nur ein
  Befund, wenn ohne `utime` reproduzierbar (normale Schreibvorgaenge muessen frisch sein).
- **H3 Text-Fallback-Filter.** `"(" or "=" or "return"` zaehlt Zuweisungen ohne Aufruf
  (`x = target`) und Kommentarzeilen als Call-Site; Deklarationsfilter greift nur bei
  exakt gleicher Zeile, eine mehrzeilige `def`-Signatur wird als Aufruf gezaehlt.
- **H4 `walk_files`-Finalizer.** Bei `break`/`return` aus der Konsumentenschleife ist `stats`
  erst gefuellt, wenn der Generator geschlossen ist. Bleibt `stats` leer, ist
  `scan_truncated` false, obwohl der Walk abbrach.
- **H5 Pr-Impact-Doppelzaehlung.** `blast_radius.transitive` summiert je Funktion
  `transitive_importers` — dieselbe importierende Datei wird fuer jede geaenderte Funktion
  erneut gezaehlt.
- **H6 `scan_truncated` durch Nachlauf.** `(time.monotonic() - scan_start) >= budget` markiert
  auch dann truncated, wenn der Walk vollstaendig durchlief und nur die Auswertung das Budget
  riss — `scan_reason: "time_budget"` waere dann falsch.
- **H7 `capsule.lines: [null]`.** `top_references[].lines` enthaelt `null` statt Zeilennummern
  (belegt an `lsp/extra/completion.py::code_completion_tool`).
- **H8 0-/1-basierte Zeilen.** `capsule.line` (1-basiert) vs. `definition.range.start.line`
  (0-basiert) im selben Payload — ein Agent, der die Range nimmt, landet eine Zeile zu frueh.

## Messachsen dieser Runde

Bisher gedeckt: Deklarationsluecken je Sprache (R26), kind-map/depth (R27), Status-Vertrag/
Markup (R28), Schema-Vertragsprobe aller (Op,Feld)-Paare (R29), Semantik-Wahrheit + Staleness
(R30). Neu in R31:

1. **Schreibpfade** (`code_edit op=rename|refactor`) — Encoding, Rollback bei Teilfehler,
   Syntax-Erhalt, Grenzfaelle (kein Treffer, mehrere Treffer in einer Zeile, Nicht-ASCII).
2. **Cross-Op-Konsistenz** — dasselbe Symbol durch search/symbols/capsule/definition/
   references/callers/impact/complexity/coverage; Widerspruch zwischen zwei `status: ok`
   ist der Befund (H7, H8).
3. **R30-Regression** — die Rueckfallpfade der letzten Welle (H1–H6), nicht ihre Erfolgsfaelle.

## Harness-Regeln

- Proben im Frischprozess: `env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=~/.hermes/plugins`,
  `HERMES_HOME`/`SCOUT_DATA_DIR` auf `mktemp -d`, `_fmt.set_output_mode("json")`.
- Erste Ausgabezeile jeder Probe = aufgeloeste Wurzel; Positiv- und Gegenfall im selben Skript.
- Reverts/Vakuum nur in `git worktree`-Kopien, nie im Arbeitsbaum.
- `git status --porcelain` am Ende muss leer sein (nur Berichtsdateien duerfen erscheinen).
