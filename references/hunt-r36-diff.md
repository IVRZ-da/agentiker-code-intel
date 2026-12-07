# R36 — Diff-first-Audit der Fixwellen 0.6.95 / 0.6.96

Messebene: Werkstatt-Repo `/home/jo/dev/plugins/code_intel` @ `a709c87`, LIVE `0.6.96`.
Baseline vor dem ersten Befund: `4735 passed, 41 skipped` (121 s).

## 1. Haelt jeder Fix?

| Fix | Beleg | Urteil |
|---|---|---|
| W4 UTF-16/32-Guard | `tests/test_r35_encoding_guard.py` (14), Guard in insert/safe_delete/replace_body/move | haelt |
| W1 batch-Teilwrite | `test_r35_batch_honesty.py`, Partial-Zweig, Snapshot-Vergleich | haelt |
| W2 move-Kollision | `test_r35_move_safety.py`, `_find_symbol_in_ast` im Ziel | haelt |
| W3 move-Importe | `missing_imports` + `status: partial` | haelt |
| W5 BOM-Fragment | `test_r35_s_rest.py::TestBomFile` (2), `_encode_fragment` | haelt |
| W6 PEP-263-Cookie | `test_r35_cookie_encoding.py`, `latin-1` stabil | haelt |
| W8 Shebang | `TestShebang` (2) | haelt |
| W9 migration-partial | `test_r35_s_rest.py::TestMigrationWriteErrors` | haelt |
| W10 Backup-Warnung | `test_failed_backup_warns_instead_of_silence` | haelt |
| L1/L2 type_hierarchy | `test_r35_type_hierarchy.py`, Wurzelklassen + Zeile | haelt |
| L3 Supertypes-Zeile | `TestSupertypeLine` | haelt |
| L5 leere LSP-Antwort | `test_r35_empty_lsp.py` (10), `empty_lsp_answer` | haelt |
| L6/L7/L9/L10 Meldungen | `test_r35_s_rest.py` | haelt |
| L8 `if cached is not None` | Diagnostics-Cache, `TestDiagnosticsOneBased` | haelt |
| L11/L14 line-Guard | `TestLineGuard` (7 Ops), `namespaces.py:858` | haelt |
| L16 diagnostics 1-basiert | `one_based_diagnostics`, beide Pfade | haelt |
| L18 Subtypes-Cap | `_SUBTYPE_SCAN_MAX_FILES/_TIME_S` | haelt — aber stumm, siehe R36-02 |
| R35-01 ignored_fields | `test_r35_p2_contract.py` | haelt |
| R35-02 symbol+line | dito | haelt |
| R35-03 explain-symbol | dito, `resolve_symbol_position` | haelt |
| R35-04/05 blame | `test_r35_p2_blame.py` (9) | haelt |
| R35-06 max_results | `test_r35_p3_output.py` | haelt |
| R35-07 kind-Enum | dito | haelt |

### Verdachte, die sich nicht bestaetigt haben

- **„Der zentrale `line`-Guard ist toter Code"**: `namespaces.py:858` liest `required` aus dem
  **op-spezifischen** Schema, nicht aus dem Dispatcher-Schema (`required=['op']`). Gegenprobe:
  `code_lsp` `implementations`/`prepare_rename`/`signatures` mit `line=0` liefern
  `"op '…' needs a 1-based line (got 0)"` — der Guard wirkt.
- **„`blame line=0` bricht"**: `code_git_blame` mit `line=0` liefert `status: ok`,
  `line_requested: 0` (Ganzdatei-Modus bleibt). `line` steht dort nicht in der Pflichtliste.
- **„`move` prueft die Quelle nicht"**: `move.py:263` ist eine Schleife ueber
  `(source_path, target_path)` — beide Seiten.
- **„`hooks.py:243 if cached:` ist der L8-Fehler"**: `cached` ist ein 3-Tuple, nie leer-truthy.

## 2. Vakuum-Probe

`git worktree add /tmp/r36-vakuum v0.6.94`, die neun R35-Testdateien hineinkopiert:

```
63 errors in 3,63 s   (0 passed, 0 assertion-Fehler)
```

**Nachtrag 0.6.97 — Vakuum sauber wiederholt** (R36-04 gefixt: `tests/conftest.py`
sucht den Plugin-Root ueber `plugin.yaml`; der Worktree muss `code_intel` heissen, sonst
findet der Import das Package nicht):

```
worktree /tmp/r36-vakuum/code_intel @ v0.6.94 + neue conftest + R35-Tests
37 failed, 20 passed, 6 errors in 9,15 s
```

Damit ist der Beleg da: **37 Tests sind ohne die Fixwellen rot** (echte Assertion-Fehler),
6 enden als `ERROR`, weil sie Symbole importieren, die es auf v0.6.94 noch nicht gibt
(`one_based_diagnostics`, `subtype_cap_warning`). 20 Tests sind auch ohne Fix gruen —
die kodieren Verhalten, das schon vorher stimmte (kein Regressionsbeleg, aber auch kein
Schaden).

Historisch (vor dem Fix): 63 errors, 0 Assertion-Fehler — unbrauchbar.

Der Lauf beweist **nichts** ueber die Notwendigkeit der Fixes: alle sechs gezielt
angesprochenen Tests (`TestMetadataCache`, `TestShebang`, `TestBomFile`) enden als
`ERROR`, nicht als Assertion-Fehler. Ursache: die neuen Testdateien setzen
`sys.path.insert(0, Path(__file__).resolve().parents[2])` — im Worktree zeigt das auf
`/tmp`, nicht aufs Plugin. Gefunden als **R36-04**.

Ein echter Vakuum-Beleg fuer 0.6.95/0.6.96 fehlt also noch.

## 3. Klassen-Suche

Skript: `~/.hermes/cache/scratch/r36-klassen.py` (AST, ohne Fremdwerkzeug).

| Klasse | Fund | Bewertung |
|---|---|---|
| Kappungs-Konstanten | 2 (`MAX_FILE_BYTES`, `MAX_OUTPUT_BYTES`) | beide in `_limits.py` mit `file_problem`-Pfad, kein stiller Deckel |
| stille `except` ohne Log | 84 | nur 3 veraendern eine Antwort: R36-01, R36-03, R36-05 |
| `if cached:`-Muster | 1 (`hooks.py:243`) | harmlos (Tuple) |
| `.encode(encoding)` | 4 | alle im Offset-Map-/Fragment-Pfad hinter dem W4-Guard |
| `except OSError: pass` | 9 | `_offsets.py`-Tempdatei-Aufraeumen (korrekt), Rest in Import-Graph/Atomic |
| `"Path not found"` | 63 | Pfad-Existenz-Checks; die drei falschen aus R35-L6/L9 sind weg |

### Antwortverfaelschende stille Pfade im Detail

1. `tools/unused.py:313` — `_find_unused_imports` liefert nur eine Liste; der Deckel
   (`max_files`) geht als `logger.warning` ins Log. Der Aufrufer (`:757`) leitet
   `limit_reached` aus den **Eintraegen** ab (`references_complete is False`) — bei null
   Treffern ist die Liste leer, also `limit_reached: false`. Gemessen: 334 Python-Dateien
   im Repo, Deckel 40, Antwort „clean".
2. `tools/type_hierarchy.py` — Subtypes-Scan bricht bei 2.000 Dateien / 2 s ab und
   `return result`; kein Feld sagt das.
3. `lsp/tools_handler.py:297-307` — `workspace_symbols` ueberspringt unlesbare und zu
   grosse Dateien mit `continue`, ohne sie zu zaehlen; `files_scanned` beschreibt nur die
   erfolgreichen.

## 4. Screening

`scripts/debug_all_ops.py --mode both`: **70 Ops, 70 ok, 0 semantisch auffaellig**.
Randnotiz: `code_duplicates` reisst das 60-s-Budget (bekannt, R9C-10).
