# Runde 7 — Security/Injection

Produktionscode (`tools/`, `lsp/`, `code_tools.py`, Root-Module), 27 359 LOC, Stand 0.6.49.
`tests/` bewusst nicht bewertet (Fixtures). Alle Befunde in `/tmp` reproduziert, kein Repo-Eingriff.

## K1 — `code_migration`: `file_glob` bricht aus dem übergebenen Root aus (kein In-Root-Guard) — VERIFIZIERT (P1)
Datei: `tools/migration.py:216` (`for fpath in sorted(target.rglob(file_glob))`), Schreibpfad `:270`
Beleg:
```
rules=[{"pattern":"ESCAPED","rewrite":"OWNED","file_glob":"../../*.txt","language":"typescript"}], path=/tmp/probe7/proj/sub, dry_run=False
→ total_files_changed 2 ; /tmp/probe7/escape.txt: "ESCAPED" → "OWNED"  (zwei Ebenen über path)
```
Folge: `path` ist laut Schema „Project root or directory“, aber `Path.rglob("../../**/*.txt")`
liefert Pfade außerhalb (Python 3.13, gemessen: `['/tmp/probe7/proj/sub/../../escape.txt']`).
Geschrieben wird alles, was `guard_write` durchlässt — das ist nur die Host-Denylist
(`/etc/passwd`, `~/.ssh/*`, `.env`), **nicht** der Projektbaum. Konkret erreichbar:
`~/.bashrc`, `~/.gitconfig`, `~/.config/systemd/user/*.service`, jeder `.py`-Pfad in `$HOME`.
`code_batch_refactor` macht es richtig (`guard_write_in_root(candidate, directory)`,
`tools/batch.py:411`/`:491`) — die Asymmetrie ist der Bug. Ein prompt-injizierter Agent muss
nur `file_glob` statt `path` vergiften; die Erfolgsmeldung nennt weiterhin nur `path`.
Fix: `guard_write_in_root(fpath, target)` statt `guard_write(fpath)`; zusätzlich in `_load_rules_from_yaml`
`file_glob` ablehnen, wenn `Path(file_glob).is_absolute()` oder `".."` in `Path(file_glob).parts`.

## K2 — ReDoS: User-`pattern` wird als Python-Regex kompiliert, ohne Timeout über den ganzen Baum — VERIFIZIERT (P1)
Datei: `tools/batch.py:210`/`:215` (`re.compile(pattern)` + `finditer`), `:256`/`:271` (`subn`), Fallback-Trigger `:431-435`
Beleg:
```
code_batch_refactor(path=/tmp/probe7/redos4, pattern=r"(\w+\w?)+$", file_glob="*.ts", language="ts", dry_run=True)
WARNING code_intel.tools.batch: ast-grep scan failed (rc=8): Cannot parse query as a valid pattern
→ nach 15 s von `timeout 15` gekillt, EXIT=124   (Datei app.ts = 23 Bytes)
Skalierung pur: re.search(r"(\w+\w?)+$", "a"*n+"!") → n=16 0.15 s, n=18 0.87 s, n=20 5.0 s, n=22 >24 s
```
Folge: Jede Zeile mit ~40 Wiederholungen blockiert den Tool-Call praktisch unendlich; `rglob("*")`
läuft vorher über den ganzen Baum (inkl. `.git`) und liest jede Datei komplett — es gibt weder
Zeitbudget noch Größen-/Trefferlimit. Auslöser ist alltäglich: ast-grep nicht installiert
(dokumentierter Fall), ast-grep rc≥2 bei ungültigem Muster, oder ein `language`-Wert, den
ast-grep nicht kennt (`--lang text` → rc=2, ebenfalls EXIT=124). Der Agentenhänger ist nicht
abbrechbar, weil der Timeout-Parameter des Tools den Fallback nicht abdeckt.
Fix: Fallback nur mit `re.escape` (Literal-Suche) oder in einem Subprozess mit hartem
`timeout`; `re.compile` einmal vor der Schleife; `max_results`/`max_bytes` schon im Scan
durchsetzen; `signal.alarm`/`SIGALRM`-Budget um `finditer`/`subn`.

## K3 — Repo-`pnpm-workspace.yaml` schiebt beliebige Verzeichnisse als LSP-Workspace unter — VERIFIZIERT (P2)
Datei: `lsp/discovery.py:254-270` (`_expand_workspace_patterns`), Eingang `:211-215`/`:246-247`
Beleg:
```
repo/pnpm-workspace.yaml:  packages: ["../../../../home/jo/.ssh", "../../../.."]
_find_workspace_folders("/tmp/probe7/repo") → ['/tmp/probe7/repo/../../../../home/jo/.ssh', '/tmp/probe7/repo/../../../..']
```
Folge: `full = root / pattern` wird ungeprüft übernommen und landet über
`pool.py:100`/`:143` in `workspaceFolders` der LSP-Initialisierung
(`server.py`, `{"uri": f"file://{f}"}`). Ein geklontes Fremd-Repo bestimmt damit den
Index-Scope des Sprachservers. `code_workspace_symbols` filtert die Antwort nicht auf den
Projektbaum (`lsp/tools_handler.py:300-312` gibt `file` unverändert zurück), also erscheinen
Symbole samt absoluter Pfade von außerhalb — diese Pfade sind wieder Eingabe für
`code_capsule`/`read_file`. Erlaubt ist damit ein Scope-/Offenlegungs-Sprung über eine Datei,
die der Agent nie als „verdächtig“ liest.
Fix: in `_expand_workspace_patterns` jeden Kandidaten durch `is_within_root(folder, root)`
(siehe `_write_guard.py:65`) schicken und `..`/absolute Patterns verwerfen; in
`code_workspace_symbols` Ergebnisse außerhalb von `bridge.root_uri` markieren oder filtern.

## K4 — Symlink im Repo als Zielpfad: Schreiben landet außerhalb des Projekts, Erfolg meldet den Repo-Pfad — VERIFIZIERT (P3)
Datei: `tools/ast_edit_tools/insert.py:47` (`Path(path).resolve()` + `guard_write`), analog `safe_delete.py:63`, `replace_body.py:53`, `move.py:29/38`, `pattern.py:105`
Beleg:
```
linkapp2/mod.py -> /tmp/probe7/outside_project/real.py
code_insert_before(path="/tmp/probe7/linkapp2/mod.py", symbol="other", code="# INJECTED-VIA-SYMLINK", dry_run=False)
→ Success True ; outside_project/real.py enthält jetzt "# INJECTED-VIA-SYMLINK"
```
Folge: `resolve()` folgt dem Symlink, `guard_write` prüft nur die Host-Denylist
(`/etc/passwd`, `~/.ssh/*`, `.env`) — eine Datei wie `~/.bashrc` oder ein installiertes
Plugin-`.py` ist nicht gedeckt. Der Agent editiert scheinbar eine Projektdatei und ändert in
Wahrheit eine Datei außerhalb; die Antwort nennt den Repo-Pfad, es gibt keine Warnung.
Kein Privilegien-Sprung gegenüber einem direkten Pfad-Aufruf (beides erlaubt), aber der
stille Kanal ist genau das, was `guard_write` verhindern sollte. Zusatz: ist der Symlink-Ziel
ohne Code-Endung, scheitert die Sprach-Erkennung und das Tool meldet „Symbol not found“ —
inkonsistent, aber ungefährlich (verifiziert mit `mod.py -> victim_rc.txt`).
Fix: vor dem Schreiben `Guard`: wenn `Path(path).is_symlink()` → ablehnen (oder Ziel nur
akzeptieren, wenn `is_within_root(realpath, project_root)`), mindestens aber eine Warnung
mit dem realpath in die Antwort.

## K5 — LSP-stderr-Log: vorhersagbarer Name in `gettempdir()`, `open(..., "ab")` folgt Symlinks — VERIFIZIERT (P3)
Datei: `lsp/bridge/server.py:361-374` (`_stderr_log_path`), `:723-726` (`open(self._stderr_path, "ab")`)
Beleg:
```
_stderr_log_path("python", "/tmp/probe7/repo") → <tmp>/code_intel_lsp_python_repo_429b84a9.stderr.log
Symlink dort vorab angelegt → open(path,"ab").write(b"INJECTED-BY-LSP-STDERR") hängt an die Zieldatei an
```
Folge: Name ist aus Sprache + Projektpfad deterministisch (slug + 8 Zeichen sha1). Auf Hosts
mit geteiltem `TMPDIR` (Default `/tmp`, sticky, 0o41777) kann ein anderer lokaler Nutzer den
Pfad vorab als Symlink auf eine Datei des Hermes-Nutzers legen; der Bridge-Start schreibt dann
LSP-stderr (u. a. Fehlermeldungen aus dem Projekt) an dessen Ende an. Kein Überschreiben
(`"ab"`), aber Injection in z. B. `~/.bashrc`. Einschränkung, ehrlich: in dieser Runtime zeigt
`TMPDIR` auf `~/.hermes/cache/scratch` (0700) — dort ist der Angriff nicht möglich; das Risiko
besteht nur, wenn `TMPDIR` fehlt oder geteilt ist.
Fix: `tempfile.mkstemp(prefix="code_intel_lsp_", suffix=".stderr.log")` (O_EXCL, mode 0600) pro
Bridge-Instanz, Pfad im Objekt halten; oder Logdatei unter `plugin_data_dir("logs")` ablegen.

## K6 — Unvalidierte Argumenttypen/Typen führen zu ungefangenen Exceptions — VERIFIZIERT (P3)
Datei: `tools/migration.py:216`, `tools/git.py:128` (Fehlerbehandlung nur `:158` `except (TimeoutExpired, OSError)`)
Beleg:
```
code_migration_tool(path="/tmp/probe7/repo", rules=[{"pattern":"x","rewrite":"y","file_glob":"/tmp/*.txt"}])
→ NotImplementedError: Non-relative patterns are unsupported
code_todo_finder_tool(path="...", include_patterns=[1]) → TypeError: decoding to str: need a bytes-like object, int found
```
Folge: Kein Sicherheitsgewinn für den Angreifer, aber ein Modell-Tool-Call mit einem falschen
Typ beendet den Handler mit Traceback statt mit `fmt_err` — je nach Dispatcher reißt das den
Turn ab und legt absolute Pfade/Interna offen. `file_glob` ist zusätzlich der Vektor aus K1,
hier nur die Absturzvariante.
Fix: `file_glob`/`include_patterns`/`include_extensions` am Eingang typ- und formprüfen
(`isinstance(x, str)`, keine absoluten Pfade, kein `..`), Fehler als `fmt_err` zurückgeben.

## K7 — `guard_write` ist ohne Host-Modul ein No-op (fail open) — VERIFIZIERT (P3, bewusste Design-Entscheidung)
Datei: `_write_guard.py:31-37`, `:52-54`
Beleg:
```
mit blockiertem `agent`-Import: guard_write("/etc/passwd") → None ; guard_write("~/.ssh/authorized_keys") → None
(is_within_root arbeitet unabhängig davon korrekt: ("/etc/passwd","/home/jo/proj") → False)
```
Folge: Im Hermes-Runtime greift der Guard (verifiziert: `/etc/passwd`, `~/.ssh/authorized_keys`,
`~/.hermes/.env` → denied; `~/.bashrc` → **nicht** denied, Denylist ist absichtlich eng). Wird
das Plugin aber standalone/CLI/fremd geladen (kein `agent.file_safety`), schreibt jeder der 15
Schreibpfade ungeprüft — inklusive `safe_delete`. Der Docstring nennt das „bewusst“, die
Konsequenz ist trotzdem ein Fail-open ohne Warnung im Ergebnis.
Fix: Fallback-Stufe statt No-op — mindestens `is_within_root(path, HERMES_WRITE_SAFE_ROOT)` bzw.
eine kleine eingebaute Denylist (`.ssh`, `.aws`, `.gnupg`, `authorized_keys`, `*.env`,
`/etc/{passwd,shadow,sudoers}`) und ein Warnhinweis im Tool-Ergebnis, wenn der Host-Guard fehlt.

## Geprüft und unauffällig

- **subprocess:** alle Aufrufe sind argv-Listen; `shell=True`, `os.system`, `os.popen` kommen im
  Produktionscode **nicht** vor (grep über `tools/ lsp/ code_tools.py`). Keine Shell-Interpretation
  eines Tool-Arguments.
- **git-Option-Injection:** `base`/`head` laufen durch `validate_git_ref` + `--end-of-options`
  (`tools/diff_analysis.py:58/70/120`, `tools/review_assistant.py:59/70`); Pfade stehen überall
  hinter `--` (`git log -L`, `git blame`, `git diff`, `git grep`). `git grep` nutzt `-e` mit
  `re.escape` und `--` vor den Pfadspecs (`tools/git.py:127-140`).
- **ast-grep-Aufruf:** `--pattern`, `--lang`, `--globs` sind eigene argv-Elemente, das Verzeichnis
  ist das letzte Positional und immer `Path(...).resolve()` (absolut, beginnt mit `/`) — ein
  Pattern wie `--config=/tmp/x.yml` kann daher nicht als Flag gelesen werden (`tools/batch.py:60-110`).
- **rg in `lsp/heuristics.py:175`:** der Identifier stammt aus dem Quelltext an der Cursorposition
  (nur alnum/`_`, siehe `:155-165`) → kein führendes `-`, kein `--pre=…`.
- **ruff/prettier (`lsp/tools_handler.py:695`):** der Pfad ist ausschließlich Flag-*Wert*
  (`--stdin-filename`, `--stdin-filepath`), kein Positional.
- **LSP-Serverstart:** Kommando + Args kommen aus der statischen Registry (`pool.py:120-145`), nicht
  aus Tool-Argumenten; `shutil.which`-Auflösung, `cwd`/`env` aus Allowlist, RLIMIT_CPU/AS im Kind.
- **pip-Auto-Install (`__init__.py:508-532`):** nur bei `CODE_INTEL_AUTO_INSTALL=1`, feste
  Paketliste, `sys.executable -m pip`, argv-Liste.
- **YAML (`tools/migration.py:117`):** `safe_load`; `pattern/rewrite/file_glob/language/name` werden
  auf `str` normalisiert, `None` und Nicht-Liste abgelehnt. Alias-Bombe geprüft und **nicht**
  wirksam: 9-stufige `&a`-Kaskade (396 B) parst in 0,007 s, weil nur die Top-Level-Liste iteriert
  wird (kein rekursiver Walk).
- **Code-Ausführung aus Daten:** kein `exec(`, `eval(`, `pickle`, `marshal`, `yaml.load` (unsafe);
  `importlib.import_module` nur mit konstanten Namen (`__init__.py:488`).
- **Cache/Temp:** Symbol-Cache unter `<hermes-home>/plugin-data/...` (Home 0700), Dateiname mit
  sha256-Slug — nicht in `/tmp`, keine festen Namen. `.bak`-Dateien: Symlink-Check + `guard_write`
  (`ast_edit_tools/_backup.py:28-45`, Runde-5-F13).
- **`code_todo_finder`-Regex:** `re.escape(pattern)` um jedes `include_patterns`-Element, `-E`
  bleibt damit literal; keine ReDoS-Fläche.
- **Schreibpfade-Inventar:** 15 Stellen (`write_text`/`write_bytes`/`open("w")`), davon 14 mit
  `guard_write` (K4) und `code_batch_refactor` zusätzlich mit `guard_write_in_root`; einzige
  Ausnahme ohne In-Root-Prüfung ist `code_migration` (K1).
- **Nicht vorhanden:** `semgrep`, `npx`, `tsc` werden nicht als Prozess gestartet (nur als
  Pattern-Strings in `tools/security.py`).
