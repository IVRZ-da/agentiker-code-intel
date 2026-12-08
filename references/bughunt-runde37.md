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

## Befunde der Runde (20)

### P2 (6)

| ID | Befund | Stelle |
|---|---|---|
| R37-01 | `pr_impact(path=<Datei>)` → `NotADirectoryError` als Traceback (Klasse R33-B2, Guard fehlt) | `tools/pr_impact.py` |
| R37-02 | `workspace_symbols(query=<int/float/bool>)` → `AttributeError` (R33-A9 offen) | `lsp/tools_handler.py:319` |
| R37-03 | `rename` findet Cross-Package-Nutzer nicht (R33-B3/R32-B3 offen) | `tools/rename.py` |
| R37-04 | `dependency_graph` liefert im JSON-Modus Mermaid statt JSON | `tools/depgraph.py` |
| R37-05 | `type_hierarchy(line=N)` liefert Text statt JSON | `tools/type_hierarchy.py` |
| R37-06 | `type_hierarchy` ignoriert qualifizierte Basen (`collections.abc.Sized`) (R35-L4) | `tools/type_hierarchy.py:19` |

### P3 (12)

| ID | Befund |
|---|---|
| R37-07 | FIFO: `overview` → „0.0 MB over MAX_FILE_BYTES", `hover` → „Path not found", `definition` → `status:ok` |
| R37-08 | `references` kappt still: 1 von 7 Refs, kein `total`, kein `truncated` |
| R37-09 | `dependency_risk(path=<Datei>)` scannt still das Elternverzeichnis (338 Dateien) |
| R37-10 | `dependency_risk`: `import_complexity` immer `null` |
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

## Naechster Schritt (Vorschlag, nicht freigegeben)

Fixwelle 0.6.99, nach Datei geschnitten:

1. **Guards**: `pr_impact` (Verzeichnis-Pruefung wie `workspace_summary`), `workspace_symbols`
   (Typ-Guard auf `query`), `line=0` (1-basierte Ops ablehnen).
2. **Format-Vertrag**: `dependency_graph` und `type_hierarchy` im JSON-Modus auf `fmt_json`.
3. **Deckel-Meldung**: `references`, `overview` bekommen `total`/`truncated` wie `symbols`.
4. **Semantik**: `rename`-Suchwurzel auf Projekt-Root, `dependency_risk` Datei-Pfad ehrlich
   ablehnen oder als Datei-Modus implementieren, `import_complexity` fuellen oder entfernen.
5. **Backup-Vertrag**: entweder Backups zurueck (symlink-sicher) oder Zusage aus Docstring
   und `backups_created` entfernen.
6. **Test**: R37-20 Signatur auf sechs Argumente nachziehen — ein Skip, der einen
   `TypeError` schluckt, ist kein Umgebungs-Skip.
