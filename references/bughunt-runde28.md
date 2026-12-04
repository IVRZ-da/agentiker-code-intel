# Bughunt Runde 28 — code_intel 0.6.85

Datum: 2026-12-04 · Basis: `main` @ 71cfc99 (VERSION 0.6.85), Worktree clean
Messebene: frischer Prozess (`env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3`),
`scripts/debug_all_ops.py --mode both` (70 Ops), eigene Dispatcher-/Handler-Proben.
Ausführung: Hetzner, Werkstatt `/home/jo/dev/plugins/code_intel` (nicht die Live-Kopie).

## Baseline

| Prüfung | Ergebnis |
|---|---|
| Volle Suite | 4397 passed, 41 skipped, 5 warnings (112 s) |
| `debug_all_ops` handler+namespace | 66 ok, 4 error, 1 semantisch auffällig |
| Live-Anker | `catalog_size 70`, VERSION 0.6.85, python 3.13.5 |

Die vier roten Ops aus dem Harness waren der Einstieg: zwei davon sind echte Befunde
(`search_by_error`, `export`), zwei sind legitime Leer-Antworten (`implementations`,
`linked_editing` — Python hat keine Linked-Editing-Ranges, die Fixture-Datei keine
Implementierungen).

## Befunde

### R28-01 (P2) — `_ensure_status` deutet das Erfolgsfeld `error` als Fehler

`code_search op=search_by_error` liefert `status: error`, obwohl der Lauf erfolgreich war.
Das Ergebnis trägt ein Feld `error` — darin steht der **gesuchte** Fehlertyp:

```
{"status": "error", "total": 1, "files_scanned": 40, "error": "ImportError"}
```

Ursache: `namespaces.py:412` setzt `status = "error"`, sobald der Schlüssel `error`
vorkommt. Die Envelope-Form von `fmt_err` (`status`/`error`/`message`) wird nicht geprüft.

Fix: Fehler nur erkennen, wenn der Payload wie `fmt_err` aussieht (nur `status`, `error`,
`message`) — oder `search_by_error` benennt sein Feld in `error_type` um. Der zweite Weg
ist der ehrlichere: das Feld ist die Anfrage, kein Fehler.

### R28-02 (P2) — Rich-Panels escapen Markup nicht, `code_meta op=export` stürzt ab

```
code_meta op=export format=panel
-> code_meta: op 'export' failed: closing tag '[/parts…]' at position 72903
   doesn't match any open tag
```

Reproduzierbar am eigenen Repo, auch im Frischprozess. Quelle: der Docstring in
`_paths.py` (`…/plugin-data/agentiker-code-intel[/parts…]`). Minimalprobe:
`_dict_to_table({"k": "x [/y] z"})` → `MarkupError`.

Betroffen sind alle Tabellenzellenpfade in `_fmt.py`: `_dict_to_table` (307),
`_report_renderable` (358), `fmt_table`. Jeder Symbolname, jede Signatur und jeder Pfad
mit `[/` killt den Panel-Modus. Fix: `rich.markup.escape()` beim Befüllen oder `Text`
statt `str` in Zellen — einmal in `_dict_to_table`/`_report_renderable`/`fmt_table`.

### R28-03 (P3) — `export` deklariert `fmt=json`, liest es aber nicht

Der json-Zweig ruft `fmt_report`, das ausschließlich nach dem globalen Ausgabe-Modus
entscheidet. `format=panel` + `fmt=json` liefert weiter ein Panel (und stürzt an R28-02 ab).
Nur `markdown` und `summary` wirken. Fix: `fmt=json` respektieren (`fmt_json`) oder den
Enum-Wert aus dem Schema nehmen.

### R28-04 (P2) — `code_graph op=impact` ignoriert `symbol=` und antwortet „low risk"

```
code_graph op=impact path=<repo> symbol=zzzNoSuchSymbol
-> {"files_affected": [], "reference_count": 50, "risk_level": "low",
    "confidence": "low", "reference_type": "file-level",
    "ignored_fields": ["symbol"], "status": "ok"}
```

`symbol` steht im Gruppenschema („File path or symbol name for callers/callees queries"),
`impact` hat diesen Parameter nicht. Der Dispatcher meldet das (gut), lässt aber
`status: ok` stehen — der Agent liest „low risk" und ändert. Fix: `symbol` in `impact`
auflösen (wie `callers`) oder bei übergebenem `symbol` ohne `line` mit
`status: error` + Hinweis ablehnen.

### R28-05 (P2) — ungültige Git-Refs liefern `status: ok` „No changes detected"

```
code_review op=diff_analysis base=zzz-no-such-ref
-> {"status": "ok", "files_changed": 0, "summary": "No changes detected"}
```

`_git_changed_files`/`_git_diff_files` geben bei `returncode != 0` still `[]` zurück
(`tools/diff_analysis.py:62`, `tools/review_assistant.py:62`); `pr_impact` genauso.
Ein Review-Werkzeug, das einen Tippfehler im Ref als „nichts geändert" verkauft, ist
gefährlicher als eines, das schweigt. `tools/git.py:515` macht es richtig
(`Git diff failed (exit N): …`). Fix: Rückgabe `(list, error)` und durchreichen.

### R28-06 (P3) — `call_hierarchy` meldet `ok` + `(none)`, während `callees` 117 Aufrufe findet

`call_hierarchy path=namespaces.py line=664` → `incoming: []`, `outgoing: []`,
`rendered: "… (none) …"`, `status: ok`. Dieselbe Position über `callees`: 117 Aufrufe,
`callers` findet Aufrufer. Ursache: pylsp liefert keine `callHierarchy`-Daten, es gibt
keinen AST-Fallback und keinen Hinweis — anders als `callers`/`callees`, die beide auf
Heuristik zurückfallen. Fix: bei leeren Listen `status: partial` + Hinweis
„LSP ohne callHierarchy — nutze callers/callees".

### R28-07 (P3) — `metrics` zählt nach dem ersten Docstring jede Zeile als Kommentar

`_count_file_lines` öffnet bei `"""` den Block-Zustand, schließt ihn aber nur bei `*/`
(`tools/metrics.py:61`). Für `namespaces.py`:

| | total | code | blank | comment |
|---|---|---|---|---|
| tool | 946 | 0 | 106 | 840 |
| tokenize | 946 | ~732 | 106 | 108 |

Projektaggregat entsprechend falsch: `code_lines 5297`, `comment_ratio 0.76` bei 87 413
Zeilen. Fix: Delimiter je Sprache (`"""`/`'''` für Python) und beim Schließen prüfen.

### R28-08 (P3) — Guard blockt Log-grep, wenn im selben Kommando ein `.py`-Pfad steht

```
python3 gen.py > out.log 2>&1; grep -n 'hits:' out.log   -> block (erwartet: allow)
```

`hooks.py:693` prüft `_SRC_EXT` gegen die ganze Zeile statt je grep-Segment — R26-01 wurde
nur für den `_ALLOWED`-Zweig umgesetzt. In dieser Session zweimal real aufgetreten
(grep auf `probe_markup.log`). Kosten: ein zusätzlicher Turn pro Fehlblockade.
Gegenprobe `tail -20 build.log | grep error` → allow, `git status; cat src/app.py` → block,
`git grep foo` → block: die übrigen Regeln greifen.

### R28-09 (P3) — `callees` mit Verzeichnis als `path`: `status ok` + Warnung

```
code_graph op=callees path=<repo> symbol=build_catalog
-> {"method": "fallback", "warning": "[Errno 21] Is a directory: '…'", "status": "ok"}
```

Das Gruppenschema beschreibt `path` als „Project root path" — wer der Beschreibung folgt,
bekommt Erfolg ohne Ergebnis. Fix: `symbol` auflösen (wie `callers`) oder `status: error`.

## Geprüft und verworfen (keine Befunde)

- `code_graph op=impact depth=0/1/2` → R26-20 bleibt Fehlbefund (Runde 27 hat den Vertrag
  getestet; die Fixture `tools/base.py` hat keine Klassen).
- `implementations` / `linked_editing` „error": legitime Leer-Antworten für Python bzw.
  die Fixture-Datei, keine Regression.
- `cap_output` auf `dependency_graph`/`security_scan`: gültiges JSON, `truncated`-Block mit
  `dropped/of/hint`. Bei `security_scan` bleiben 1 von 145 Findings — mit Hinweis, akzeptiert.
  Beobachtung: bei `dependency_graph` (Text-Envelope) fehlt der Hinweis auf `format=json`;
  der Agent sieht 80 Zeichen ohne Weg zum vollen Graphen. Kein Finding, aber Kandidat.
- Parametervalidierung, `ignored_fields`, `batch`-Deckel (`_MAX_BATCH`), Enum-Konflikte
  (`direction`) arbeiten wie dokumentiert. `callers direction=LR` wird akzeptiert und als
  ignoriert gemeldet — bewusster Union-Kompromiss, nur Doku-Hinweis.
- `run_runtime_suite.sh` / Pre-Commit-Gates unverändert grün.

## Nicht geprüft (Runde 29)

- MCP-Server: existiert in 0.6.85 nicht (`rglob("*mcp*")` leer) — Task entfällt.
- Schreibpfade unter Last (`batch_refactor`, `rename`, `move`, `safe_delete` mit gleichzeitigen
  Reads), Windows-Pfade, `code_edit op=action`.
- `duplicates`-Zeitbudget (60 s) nur indirekt über den Harness berührt.

## Fixreihenfolge (Vorschlag)

1. R28-02 (Markup-Escape, ein Ort in `_fmt.py`, deckt alle Ops ab)
2. R28-01, R28-05, R28-04 (Status-Vertrag: Erfolg darf nicht lügen)
3. R28-07, R28-06, R28-09, R28-08, R28-03
