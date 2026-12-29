# R55 Hauptprozess-Verifikation — code_intel 0.6.164 (HEAD 263b851)

Frischer Prozess, Dev-Repo (IMPORT `/home/jo/dev/plugins/code_intel/__init__.py`), echter Namespace-Katalog
(`CAT1 = ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)`,
`_fmt.set_output_mode("json")`), FIFO-frei.

Skripte: `~/.hermes/cache/scratch/r55/verify/{verify_all.py,verify_b02.py}`, Logs `verify_r55.log`.
Kommando:
```
cd ~/.hermes/cache/scratch/r55/verify
env -u PYTHONPATH -u BUGHUNT_DATA_DIR PYTHONPATH=/home/jo/dev/plugins HERMES_HOME=$(mktemp -d) TMPDIR=/dev/shm \
  ~/.hermes/hermes-agent/venv/bin/python3 verify_all.py > verify_r55.log 2>&1    # EXIT 0
```
Katalog-Falle (Zeit gekostet): `build_catalog(ci._register_ast_tools, register_lsp_tools, ci._register_bughunt)`
liefert die Namespaces NICHT („name claimed by another toolset“ → 0/8 registriert); für Namespaces
`_register_lsp_and_cache` verwenden, `bughunt` steckt in CAT1, `code_workspace_symbols` nur in CAT2.

## Ergebnis der 9 P2-Kandidaten

| R55-ID | Lane | Check | Messung im Hauptprozess | Status |
|---|---|---|---|---|
| R55-01 | A-01 = B-01 | replace_body CR-only + `@new_dec`, include_decorators=True | status ok, Datei enthält `@old_dec` **und** `@new_dec` (`@old_dec\r@new_dec\rdef target…`), compile true, cr=7/lf=0; CRLF-Kontrolle old=0 new=1 | REPRODUCED |
| R55-02 | A-02 | Cookie Zeile 2 (latin-1), CR-only, new_body mit `ä` | status ok, Bytes `'\xc3\xa4'` (UTF-8) unter latin-1-Cookie, compile true (Mojibake); LF-Kontrolle korrekt `'\xe4'` | REPRODUCED |
| R55-03 | A-04 | batch_refactor über Symlink-Verzeichnis als `path` | status ok, changed=1, `outside/d1/a.py` = `new_fn()\n`, Symlink bleibt, compile true | REPRODUCED |
| R55-04 | B-02 | repo_map `max_tokens=20000` (15 Dateien/375 Fn mit Docstrings, Fixture `/dev/shm/r55probe_b10/proj`) | status partial, **map_len 81**, est 1910, budget 15552, truncated `{strings:[map]}`, 1112 B; `max_tokens=2000` → ok, map_len 6239 | REPRODUCED |
| R55-04b | B-02 | repo_map `focus='x'*9000` (eigene Fixture 22×25) | status partial, map_len 81, focus_len 81, truncated `{strings:[focus,map]}` | REPRODUCED |
| R55-04c | B-02 | eigene Fixture 22×25 ohne focus, `max_tokens=20000` | ok, map_len 6288, est 1550, 7197 B — unter `max_output_bytes` 7872, deshalb kein Schnitt (Grenze: JSON > 7872 B) | Teilbedingung bestätigt |
| R55-05 | B-03 | Call-Graph über `main.c`/`main.cpp`/`x.antt`/`ok.py` | files 1, defs 1, calls 0, **unparsed 3**, warning „…unavailable for language 'c' — code-intel dependencies missing in this Python runtime“; repo_map `call_graph_truncated=true` | REPRODUCED |
| R55-06 | B-06 | CR-only `m.py`: symbols / document_symbols / Call-Graph | symbols `[("a",1,1),("b",1,1)]`, doc_symbols `[("a",1),("b",1)]`, cg defs `a 1 1`, `b 1 1`, call a→b line 1 (erwartet 1/4, 4/4, call 3) | REPRODUCED |
| R55-07 | C-01 | bughunt list mit 60 Findings | status partial, findings_len 21, truncated `{dropped:39, of:60}`, aber count 60, total 60, open_count 60, counts_by_severity `{P3:60}`, kein `count_before_truncation`, 7683 B | REPRODUCED |
| R55-08 | C-02 | Legacy: code_workspace_symbols query `"   "` und code_search_by_error `{}`; code_insert_before code `"   "` | legacy ok/n 0 (ast_fallback), sbe `{}` ok/total 0, insert_before ok/dry_run true; Namespace-Gegenprobe code_meta workspace_symbols query `"   "` → error `missing_field` | REPRODUCED |
| R55-09 | C-04 | code_search symbols über 40 Dateien / 600 Symbole, max_results=20 | status ok, file_count 2, total_symbols 30, **kein** truncated/scan_truncated; max_results=0 → 40 Dateien/600 Symbole | REPRODUCED |

## Nicht nachgestellt (P3, Belege in den Achsenberichten)

R55-10..R55-17 (A-03, A-05, B-04, B-05, B-07, C-03, C-05, C-06) — Lane-Belege in
`bughunt-runde55-{a,b,c}.md`. Stichprobe im Hauptprozess bestätigt die Meldung zu C-05/C-06
nicht zusätzlich geprueft.

## Hinweis aus dem Katalog-Aufbau

Die Warnung „code_intel namespaces: … not registered (name claimed by another toolset)“ erscheint
bei jedem direkten `build_catalog`-Aufruf mit `register_lsp_tools` — nur Stderr-Rauschen der
Probe-Harness, kein Produktbefund (im Betrieb registriert `__init__` einmalig).

## Bilanz

- 9/9 P2-Kandidaten im Hauptprozess reproduziert, **0 P1**.
- Fixwelle 54: 10 Fixes halten, 3 halten nicht (R54-02 via CR-only-Luecke → R55-01;
  R54-03 Regression → R55-05; R54-10 → R55-04).
