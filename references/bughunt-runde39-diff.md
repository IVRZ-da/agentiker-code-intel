# Bughunt Runde 39 — Diff-Audit der Runde-38-Fixes

Datum: 2026-12-09 · Repo `/home/jo/dev/plugins/code_intel` · Stand `c2c9d98` (0.6.102)
Diff-Basis: `git diff v0.6.101..HEAD` (1 Commit, 15 Dateien, +608/−52)
Baseline: 4790 passed, 41 skipped (Werkstatt, Python 3.13.5, 151 s)

Prüfregel: nicht der Rundentext, sondern der Diff. Jede Zeile gegen den ihr
zugeordneten Befund gehalten, jede geänderte Funktion im Frischprozess
(`PYTHONPATH=/home/jo/dev/plugins`, `env -u PYTHONPATH`) gemessen.

## Erste Messung der Werkzeuge

- `code_search op=overview` (Live-Plugin) → `status: ok` — kein Tree-sitter-Ausfall.
- `code_git op=git_blame` → funktioniert, aber Ausgabe wird bei 50 Zeilen
  gekappt (`partial`, `truncated.dropped: 26`); der angeforderte Zeilenbereich
  150–175 lag ausserhalb der zurückgegebenen ersten 50 Zeilen des Blocks.
  Kein Befund, aber Probe musste mit `line=` enger gefasst werden.

## Urteile

| Fix | Urteil | Beleg |
|---|---|---|
| R38-01 TS-`class_heritage`-Query | **hält** | `probe03_queries.py`: Query kompiliert; `class A extends B`, `class C extends ns.D`, `class E implements I`, `interface F extends G`, `class H<T> extends I2<T>` → alle 5 liefern die Basis (vorher 0/5) |
| R38-02 Python qualifizierte Basis | **hält** | dieselbe Probe: `class C(collections.abc.Sized)` → `collections.abc.Sized`; Mehrfachbasen `(B, Mixin)` → beide; `metaclass=` stoert nicht |
| R38-03 `line_guard` an der Registrierung | **hält mit Lücke** | `probe01_kwargs.py`: args-dict-Form (die der Host nutzt, `tools/registry.py:1085` → `handler(args, **kwargs)`) wird korrekt geprüft; die reine kwargs-Form mit **gültiger** `line=5` wird abgewiesen („got None"). Live-Auswirkung klein, weil der Host `args` immer als dict übergibt — P3-Kandidat |
| R38-04 `action` meldet nur echte Writes | **hält** | `lsp/extra/actions.py:191-217`: `ok_files`/`failed_files` aus `_apply_workspace_edit`-Status (`ok` vs. `error: …`, mehr Statuswerte gibt es dort nicht), Totalausfall → `fmt_err`; `applied` nicht mehr unbedingt `True` |
| R38-05 Backups im ast-grep-Pfad | **hält** (absolute **und** relative Pfadangabe) | `probe02_backup_relativ.py`: `path="src"` bei cwd=Elternverzeichnis → `used_ast_grep: true`, `backups_created: 1`, Datei `bk/20261209-144449-a.py` vorhanden, Datei korrekt `a = 2`. Die im Fix benutzte `Path(_fp).is_file()`-Prüfung funktioniert, weil `_ast_grep_scan` die Pfade inklusive `directory`-Präfix liefert. Auffällig: das Pfadfeld heisst `backup_files` (nicht `backups`), der Payload trägt `backups_created: 1` und die Datei liegt im Backup-Verzeichnis — kein Befund |
| R38-06 ast-grep-Fehlerursache im Payload | **hält** | `tools/batch.py:207-236`: `_fail()` hängt `rc=…: stderr` an `detail_out`, beide Rückgabepfade tragen `Ursache: {_reason}`; Test `test_ast_grep_apply_reports_cause` prüft `"boom"` und `"rc=2"` |
| R38-07 eigener JS-Zweig | **hält** | `probe03_queries.py`: `_JS_CLASS_EXTENDS` kompiliert gegen tree-sitter-javascript; `class A extends B` und `class C extends ns.D` liefern die Basis (vorher: toter Fallback) |

## Hypothesen für die Tiefenanalyse

1. **Lane A** — `backup_file()` im ast-grep-Pfad wird je Kandidat aufgerufen, aber
   Fehler beim Sichern (Fremddatei, Symlink, Rechte) werden nur geloggt
   (`logger.warning`), der Lauf schreibt trotzdem. Kein `failed_backups` im Payload.
2. **Lane A** — `preview` kommt aus `_ast_grep_scan`; bei sehr vielen Treffern
   entstehen entsprechend viele Backups, und `backups` wächst im ast-grep- **und**
   im Fallback-Zweig derselben Liste (Doppelzählung in `backups_created`?).
3. **Lane B** — `line_guard` kwargs-Form (oben gemessen); zusätzlich: Fehlermeldung
   nennt `code_{op}` aus dem **Schema-Namen**, nicht die tatsächlich gewählte Op.
4. **Lane B** — Fehlerklasse „Path not found": `lsp/extra/actions.py:175` meldet
   bei `apply_index` out of range „Path not found" (Datei existiert); ebenso
   `:138` „No LSP bridge for None" und `:146` bei fehlgeschlagener Bridge-Init.
   Frühere Runden haben das Muster punktuell gefixt (Definition, Call-Hierarchy),
   die Klasse ist aber noch breit.
5. **Lane C** — Query-Fläche: weitere Query-Literale (nicht nur type_hierarchy)
   könnten genauso tot sein; `implements A, B` und `interface X extends A, B`
   (mehrere Basen in einem Clause) sind von der neuen Query evtl. nicht gedeckt.
6. **Lane C** — Subtypes-Richtung (wer erbt von X) nutzt dieselbe Query; ob die
   Umkehrung dieselben Kanten findet, ist nicht gemessen.
