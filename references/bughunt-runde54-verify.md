# R54 Hauptprozess-Verifikation — code_intel 0.6.163 (HEAD 8466c8e)

Frischer Prozess, Dev-Repo (IMPORT /home/jo/dev/plugins/code_intel/__init__.py), echter Namespace-Dispatcher
(`ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)`, `_fmt.set_output_mode("json")`).

Kommandos (Skripte liegen unter `~/.hermes/cache/scratch/r54/`):
```
cd ~/.hermes/cache/scratch/r54
env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) TMPDIR=/dev/shm \
  ~/.hermes/hermes-agent/venv/bin/python3 verify_all   > verify_r54.log   2>&1   # EXIT 0, 19 RESULT-Zeilen
... verify_all2 > verify_r54_2.log 2>&1                                           # EXIT 0, R54-10 nachgeschaerft
```

| ID | Check | Ergebnis im Hauptprozess |
|---|---|---|
| R54-01a | replace_body CR-only | status ok, `def after` geloescht, LF in CR-Datei, compile true |
| R54-01b | safe_delete CR-only | status ok, Datei 0 Bytes |
| R54-01c | format CLI CR-only | status ok, method cli_fallback, nl lf 5 / cr 0 |
| R54-01d | batch + migration CR-only mehrzeilig | status ok, nl lf 2 / cr 2 |
| R54-01e | rename CR-only | status error „edit line 4 out of file (file has 1 lines)“ |
| R54-02 | insert_before `@dec("""…""")` | status ok, `@dec` vor `def new`, `def old` ohne Dekorator |
| R54-02b | insert_before `@dec \` + `("x")` | status ok, `@dec` vor `def new` |
| R54-03 | Call-Graph, `_get_parser=None` | files 1 defs 0 calls 0; nach Restore changed 0 defs 0; force -> defs 2 calls 1 |
| R54-04 | `find` Umlaut-Query | tokens `['rdern']`/`['berpr','fen']`, n 0; ASCII-Kontrolle n 1 |
| R54-05 | `action` Symlink (Stub-Bridge) | status ok, applied_files [aussen/real.py], real alpha->beta, Link bleibt Symlink |
| R54-06 | replace_body Kommentar+`@new_dec`, include_decorators True/False | beide status ok, `@old_dec` und `@new_dec` in Datei |
| R54-07 | search_by_error Verzeichnis a.js+b.mjs (RangeError in mjs) | status ok, files_scanned 1, total 0 |
| R54-08 | Import-Graph a.py chmod 0 -> chmod 644 | vorher `[]`, nachher `[]` (0-Kanten dauerhaft) |
| R54-09 | find language Python/PYTHON/ts/banana/python | erst ok n 0 ohne candidate_count; python n 2 candidate_count 2 |
| R54-10 | repo_map grosses Projekt (30x20 Fn), max_tokens 2000/5000/20000 | status partial, map_len 81, estimated_tokens 1995/4437/5490, truncated `{strings:[map]}` |
| R54-11 | framework categories `['bogus']` | status ok, summary „Keine Frameworks erkannt.“ |
| R54-12 | export 20 Dateien | status partial, total_symbols 400, geliefert 36 in 6 Dateien, truncated dropped 14 of 20 |
| R54-13 | workspace_symbols `"   "` vs `""` | `"   "` -> status ok (AST-Fallback 0 Symbole; Lane LSP 3 ungefiltert), `""` -> error missing_field |

Nicht im Hauptprozess nachgestellt (Lane-Belege in `bughunt-runde54-{a,b,c}.md`): P3 R54-14..R54-34 sowie P2-Randdetails (R54-05 mit Stub-Bridge im Hauptprozess belegt).
