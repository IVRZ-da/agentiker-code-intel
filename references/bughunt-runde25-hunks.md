# Runde 25 — Hunks der Fixwelle 0.6.78..0.6.80

Diff-Scope: `git diff v0.6.78..v0.6.80` (Fixwelle) plus `v0.6.80..HEAD` (Doku-Commit `64b1934`).
Proben: `~/.hermes/cache/scratch/r25/probe_*.py`, Logs gleicher Ordner.

### 1. `_paths.py:92-110` — R24-04 Symlink-Grenze in `iter_source_files`

Fix: Symlinks werden aufgelöst, nur Ziele innerhalb `resolved_root` bleiben.
Probe `probe_symlink.py`: `link_out.py`→außerhalb gefiltert, `link_in.py`→im Repo behalten,
`broken.py` gefiltert, Root-als-Symlink funktioniert, relative Root (`relpath`) identisch,
`pattern sub/*.py` und `*link*.py` unverändert. **Hält.**

Nebenbefund: `iter_source_files(<nicht existierender Pfad>)` liefert `[]` ohne Fehler — die
R9-04-Familie („Tippfehler im Pfad = Projekt sauber") ist damit auf dieser Ebene weiter offen.

### 2. `hooks.py:515-535` — R24-05 `_strip_heredocs`

Fix: Heredoc-Körper wird vor `_split_segments` entfernt.
Probe `probe_guard.py`: Körper-Text mit `cat src/app.py` drin → `allow`; echtes `cat` nach
`EOF` → `block`; `python - <<'PY'` → `allow`. **Hält für den beschriebenen Fall.**

Nebenbefund (R25-02): `_strip_heredocs` läuft vor dem Quoting-Strip und matcht jedes
`<<` + Identifier, auch als Bit-Shift **innerhalb eines Strings**. `python -c "x = y << shift"`
in einer Zeile, danach `cat src/app.py` → Guard `allow`, das `cat` ist unsichtbar.

### 3. `hooks.py:633-638` — R24-02 Redirect-Input auf Quelldatei

Fix: Ein einzelnes `<` im Segment plus `_SRC_PATH_RE` im Roh-Segment → `block`.
Probe: `while read … < src/app.py` → `block`, `wc -l < src/app.go` → `block`,
`wc -l < /tmp/notes.txt` → `allow`. **Hält für den beschriebenen Fall.**

Nebenbefund (R25-03): Der Test fragt nicht, *was* umgeleitet wird. `python src/tool.py <
/tmp/in.json`, `node src/app.js < input.txt` und `python src/tool.py 2<&1` landen alle auf
`block` — der Source-Pfad ist Argument, nicht Redirect-Ziel.

### 4. `tools/symbol_queries.py:61-97 / 272-310 / 355-390` — R24-01 TS/JS-Variablen

Fix: acht zusätzliche Query-Blöcke (`program`/`export_statement` × `lexical_declaration`/
`variable_declaration`) für typescript, tsx, javascript.
Probe `probe_symbols.py`: `export const API_URL`, `export let L`, `export var V`,
`export const A = 1, B = 2` erscheinen; `const f = () => 1` bleibt genau **ein** Symbol
(Dedupe über `(name, start_line)`), `namespace NS { export const inner }` liefert `inner`
einmal. **Hält.**

Nebenbefund (R25-01): siehe Hunk 5.

### 5. `tools/base.py:375-395` + `tools/language.py:83-85` — R24-01 Klassifikation

Fix: `_classify_symbol_kind` gibt für `lexical_declaration` „function" zurück, wenn
*irgendein* Deklarator im Statement ein Arrow/Function-Expression ist; `lexical_declaration`
ist in `_NODE_KIND_MAP` als `variable` eingetragen.
Probe `probe_kinds.py`: `const a = 1, f = () => 2, b = 3` → **a, f, b alle `function`**.
`let c = 4, g = function () {}` → `c` ebenfalls `function`. Root-Cause: die Funktion sieht nur
den Statement-Knoten, nicht den Deklarator des jeweiligen Symbols. **Regression aus R24-01.**

### 6. `tools/symbol_queries.py:452-487` — R24-03 Go-Typen

Fix: `@def` auf `type_spec` statt `type_declaration`, struct/interface-Zweig auch bei
`kind == "type"`, eigener `type_alias`-Block.
Probe `probe_symbols.py`: `T=struct`, `I=interface`, `Alias=type`, `Named=type`, `F=function`,
`M=method`, `V=variable`. **Hält.**

Nebenbefund (R25-04): `const C = 2` und `const ( C1 = iota; C2 )` liefern **kein** Symbol —
im Go-Query existiert kein `const_declaration`/`const_spec`-Block (besteht seit Runde ≤ 24,
nicht durch diese Welle verursacht).
