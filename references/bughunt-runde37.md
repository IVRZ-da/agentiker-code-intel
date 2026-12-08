# Bughunt Runde 37 — code_intel 0.6.98

Datum 2026-12-08 · Stand 0.6.98 (HEAD 32532d0) · Hunt-Session `8b1f7a96-bc0`
Vorgaenger: `bughunt-runde36.md` (Fixwelle 0.6.97, Aufraeumwelle 0.6.98).

Messebene: Frischprozess (`PYTHONPATH=/home/jo/dev/plugins`), JSON-Modus ueber
`_fmt.set_output_mode("json")`, Live-Anker gegen die Werkstatt. Artefakte:
`~/.hermes/cache/scratch/r37/` (probe1–5, probe_r36, probe_ops, probe_deckel1–3,
`r33-rest.csv`, `op-screen.csv`, `deckel.csv`, `deckel2.csv`).

## Baseline

- Werkstatt == LIVE == 0.6.98, Arbeitsbaum clean, HEAD `32532d0`.
- `pytest -q --no-cov`: **4759 passed, 42 skipped** in 137,5 s (zweiter Lauf: 176,7 s,
  identische Zahl). R36 meldete 4760/41 — die Differenz ist reproduzierbar und kommt aus
  bedingten Skips (`LSP_TEST=1`, Grammatik-Version), nicht aus einem verlorenen Test.

## Diff-Audit der R36-Fixwelle (0.6.97 / 0.6.98)

Diff `538659e` (0.6.97): 5 Produktivdateien (`tools/unused.py`, `tools/type_hierarchy.py`,
`tools/batch.py`, `lsp/tools_core.py`, `lsp/tools_handler.py`), 4 neue Testdateien,
`tests/conftest.py`. Diff `795729f` (0.6.98): 54 Dateien, davon 49 ausschliesslich Tests.

| Fix | Nachmessung | Ergebnis |
|---|---|---|
| R36-01 unused_finder-Deckel | `max_files=2` auf 6-Datei-Projekt | **haelt**: `status=partial`, `files_scanned=2`, `limit_reached=true`, Warnung nennt die Zahl |
| R36-05 files_skipped | 8-MB-Datei im Projekt | **haelt**: `files_skipped=1`, `skipped={too_large:1}` |
| R36-04 Test-Root | `parents[2]` in `tests/` | **haelt**: nur noch im Test, der es verbietet (`test_r36_testroot.py:50`) |
| R36-02 Subtype-Cap | `_scan_subtypes_in_project(stats=)` | 25 R36-Tests gruen (`pytest -k r36`) |
| R36-03 Snapshot-Loeschung | `_snapshot_files` / `_files_changed_since` | Test-Deckung |

## R33-Rest gegen 0.6.98

Detail: `bughunt-runde37-r33-rest.md`, Rohdaten `r33-rest.csv`.
32 Store-Findings der Session `be2cefab-111` nachgemessen: **28 halten, 4 offen**.

| Offen | Beleg |
|---|---|
| R33-B3 rename-Suchwurzel | `rename` auf `pkga/mod.py` findet `pkgb/user.py` nicht (`files_affected=1`) |
| R33-A9 workspace_symbols | `query=123/1.5/True` → `AttributeError` (`lsp/tools_handler.py:319`) |
| R33-C1 FIFO-Diagnose | `overview` auf FIFO: „0.0 MB — over MAX_FILE_BYTES (5 MB)" |
| R33-C11 dependency_graph | im JSON-Modus kommt `graph LR …` statt JSON |

Zwei **Messfehler** wurden vor der Meldung widerlegt: `blamed_lines` ist eine Zahl
(`len()` darauf warf den R33-B5-TypeError) und `rules_file` erwartet YAML, nicht JSON.

## Befunde der Runde (18)

### P2 (5)

| ID | Befund | Stelle |
|---|---|---|
| R37-01 | `pr_impact(path=<Datei>)` → `NotADirectoryError` als Traceback (Klasse R33-B2, Guard fehlt) | `tools/pr_impact.py` |
| R37-02 | `workspace_symbols(query=<int/float/bool>)` → `AttributeError` (R33-A9 offen) | `lsp/tools_handler.py:319` |
| R37-03 | `rename` findet Cross-Package-Nutzer nicht (R33-B3/R32-B3 offen) | `tools/rename.py` |
| R37-05 | `type_hierarchy(line=N)` liefert Text statt JSON | `tools/type_hierarchy.py` |
| R37-06 | `type_hierarchy` ignoriert qualifizierte Basen (`collections.abc.Sized`) (R35-L4) | `tools/type_hierarchy.py:19` |

### P3 (11)

| ID | Befund |
|---|---|
| R37-07 | FIFO: `overview` → „0.0 MB over MAX_FILE_BYTES", `hover` → „Path not found", `definition` → `status:ok` |
| R37-08 | `references` kappt still: 1 von 7 Refs, kein `total`, kein `truncated` |
| R37-09 | `dependency_risk(path=<Datei>)` scannt still das Elternverzeichnis (338 Dateien) |
| R37-11 | `batch_refactor`-Preview zeigt `new: "$A = $B + 1"` (Template statt `q = 1 + 1`) |
| R37-12 | `batch_refactor` bei Schreibfehler: Ursache (Permission denied) nur im Log |
| R37-13 | `line=0` wird von 1-basierten Ops akzeptiert (`git_blame`, `git_log_symbol`, `prepare_rename`, `timeline`) |
| R37-14 | Dispatcher-Schemas deklarieren die Vereinigung aller Op-Felder; einzelne Ops ignorieren sie still |
| R37-15 | `character`-Semantik je Op inkonsistent (R35-L13) |
| R37-16 | `action` ohne Rollback bei Teilfehler (R35-W11) |
| R37-17 | `batch_refactor`: `backups_created=0` vs. Backup-Zusage (R35-W12, Folge von R33-C4) |
| R37-20 | Test skippt wegen veralteter Signatur: `_find_target_class_name(s,1,"python")` (3 von 6 Args), `TypeError` wird als „tree-sitter not available" geschluckt — der Test prueft nie etwas |

### INFO (2)

| ID | Befund |
|---|---|
| R37-18 | `status=partial` (unused_finder) vs. `status=ok` mit `files_skipped` (workspace_symbols) |
| R37-19 | `symbols(max_results=0)` ohne `total_symbols`; mit Deckel gesetzt |

## Zurueckgezogene Befunde (2)

Zwei Befunde aus der Messphase halten der Gegenprobe nicht stand und wurden vor
der Fixwelle gestrichen:

- **R37-04 (dependency_graph liefert Mermaid)** — falsch gemessen. Die Op wertet
  ihr eigenes `format`-Feld aus (`format="json"` → JSON mit `edge_count=204`,
  `format="mermaid"` → Mermaid). Der Probe-Aufruf hatte nur `json_mode()` gesetzt
  und den Op-Default (`mermaid`) stehen lassen.
- **R37-10 (import_complexity immer None)** — das Feld existiert nicht; die
  Metrik steht in `factors`. Der Probe-Code las `risk_factors` statt `factors`
  und bekam deshalb `None`.

## Was diese Runde ueber die Methodik sagt

1. **Die Vorrunden-Bilanz ist eine Hypothese.** 28 von 32 R33-Findings halten — aber
   die 4 offenen standen in keinem Bericht als offen, nur im Store.
2. **Zwei scheinbare P2 waren Messfehler** (`blamed_lines`-Typ, `rules_file`-Format).
   Erst den Payload ansehen, dann den Befund schreiben.
3. **Der Deckel hat jetzt zwei Gesichter**: `symbols`/`duplicates` melden vorbildlich
   (`dropped/of/hint`), `references`/`overview` schweigen. Die Klasse ist nicht erledigt,
   sondern nur an den geprueften Stellen.
4. **Das Dispatcher-Schema ist keine Op-Doku.** 47 Ops sehen `max_results`, viele ignorieren
   es. Wer das Schema liest, kann nicht wissen, was wirkt.

## Fixwelle 0.6.99 — abgearbeitet (Freigabe: „analysiere und entscheide selbst")

Zwölf der 18 Befunde sind behoben, jeder mit Regressionstest in
`tests/test_r37_fixes.py` (11 Tests) bzw. `test_r36_skip_counts.py`:

| Befund | Umsetzung | Beleg |
|---|---|---|
| R37-01 (P2) | `pr_impact` prueft `is_dir`, nicht nur `exists` | `test_pr_impact_file_path_is_error` |
| R37-02 (P2) | `_wss_score` normalisiert die Query per `str()` | `test_wss_score_accepts_non_string` (4 Werte) |
| R37-03 (P2) | Fallback-Suchwurzel steigt ueber die `__init__.py`-Kette **und** der Symbolname wird durchgereicht (0.6.100) | `test_rename_reports_cross_package_user` |
| R37-05 (P2) | `type_hierarchy` liefert im JSON-Modus ein Objekt | `test_type_hierarchy_json_mode` |
| R37-07 (P3) | `overview` nutzt `file_problem()`: `not_regular` != `too_large` | `test_overview_fifo_is_not_regular` |
| R37-08 (P3) | `references` fuehrt `total_references` + `truncated` | `test_references_truncation_visible` (7 -> 2, dropped 5) |
| R37-09 (P3) | `dependency_risk` weist `input_was_file` + `note` aus | `test_dependency_risk_file_input_is_disclosed` |
| R37-11 (P3) | `new` ist als `new_is_template` markiert | Code + CHANGELOG |
| R37-17 (P3) | Docstring nennt das zentrale Backup-Verzeichnis | Doku |
| R37-18 (INFO) | `workspace_symbols` -> `status=partial` + Warnung | `test_payload_reports_skipped_files` (angepasst) |
| R37-19 (INFO) | `total_symbols` immer gesetzt | `test_symbols_total_without_cap` |
| R37-20 (P3) | Test ruft 6 Argumente, kein stiller Skip | `test_find_target_class_name_signature_runs` |

Nicht in dieser Welle, begruendet: R37-06 (Query-Aenderung braucht
Grammatik-Tests), R37-12 (`_ast_grep_apply` muesste den Fehlertext zurueckgeben),
R37-13 (`line=0` ist bei `git_blame` dokumentiert — erst je Op messen),
R37-14 (Schema-Budget), R37-15 (`character`-Semantik), R37-16 (`action`-Rollback).

**Nachtrag 0.6.100:** Der Anker gegen die deployte Kopie fiel bei R37-03 durch
(`files_affected=1`). Zwei Ursachen, beide behoben: `_rename_missing_files` bekam
den Symbolnamen nicht (fiel auf den Dateistamm `mod` zurueck) und
`_find_workspace_root` liefert ohne `.git` das Dateiverzeichnis, weshalb der
`except`-Fallback nie griff. Die Suchwurzel wird jetzt auch bei erfolgreichem
Lookup ueber die `__init__.py`-Kette erweitert. Lehre: der Frischprozess-Anker
gegen die **deployte** Kopie ist Teil des Fixes, nicht die Kuer.

## Runde 38 — Ausblick

Die sechs vertagten Befunde und die zwei Vorrunden-Reste, die eine eigene Probe
brauchen:

1. **R37-06 / R35-L4** `type_hierarchy`: Query um `attribute`-Basen erweitern
   (`class X(collections.abc.Sized)`), danach Grammatik-Gegenprobe Python/TS.
2. **R37-12** `_ast_grep_apply` gibt bei Fehler `None` ohne Text zurueck — der
   stderr muss bis in den Payload (Rueckgabe `(ok, detail)`).
3. **R37-13** `line=0`: je Op messen, welcher 1-basiert ist. `git_blame`
   dokumentiert 0 als „ganze Datei" — ein pauschaler Guard waere falsch.
4. **R37-14** Dispatcher-Schema als Feldsammelbecken: braucht eine
   Budget-Entscheidung (4.888/4.900 Tokens eager), z. B. `op=help` um die
   wirksamen Felder je Op erweitern statt das Schema zu splitten.
5. **R37-15** `character`-Semantik: `references(0)` = Auto-Erkennung,
   `hover(0)` = Fehler. Einheitlich definieren, dann Tests je Op.
6. **R37-16** `action`: Teilfehler eines `WorkspaceEdit` brauchen einen
   Rollback oder mindestens `applied: false` + `applied_files`.
7. **R35-W12** `batch_refactor` legt im ast-grep-Pfad keine Backups an (der
   Docstring ist jetzt ehrlich, die Funktion fehlt weiter).
8. **R36-Nachlauf** `status=partial` vs. `ok`: mit R37-18 ist
   `workspace_symbols` nachgezogen; weitere Ops mit `files_skipped` pruefen.
