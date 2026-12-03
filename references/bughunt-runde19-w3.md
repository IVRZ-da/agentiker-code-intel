# R19 Welle 3 — Datei-, Encoding- und Index-Kanten

Stand 0.6.73, Skripte `probe_w3.py` und `probe_w4b.py`, Fixtures `fx/w3`,
`fx/repo*`, Rohausgabe `w3.log`, `w4b.log`.

## Prüfmatrix

| Fall | Ergebnis | Bewertung |
|---|---|---|
| UTF-8-BOM | Symbol + Zeile 1 korrekt, `signature` begann mit `\ufeff` | R19-06 (P3, gefixt) |
| CRLF | Zeilen 1 und 4 korrekt, `signature` behält `\r\n` | ok |
| latin-1 / cp1252 mit Umlaut | Zeilen und `'ä'` korrekt (`_ensure_utf8`) | ok |
| Datei ohne Endung (`script_noext`) | `status: error`, „Unsupported language" | ok (dokumentiert) |
| Symlink auf Datei im Projekt | gelesen, Symbolname des Ziels | ok |
| Symlink auf `/etc/hostname` | `Unsupported language` (realpath hat kein `.py`) | ok |
| Symlink auf `/etc/passwd` (`passwd.py`) | `Unsupported language` | ok — kein Read-Escape |
| 2,4 MB Python-Datei (40 000 Symbole) | `status: partial`, 50 geliefert, `dropped 150 of 200` | ok (Deckel) |
| `.gitignore` (`ignored/`, `*.log`) | `index` zählt 2 Dateien, `search`/`todo_finder` finden nichts darin | ok |
| Untracked Datei (`untracked.py`) | `symbols` findet sie, `search` ebenfalls (`files_scanned: 1`) | ok — Verdacht widerlegt |
| Uncommitted Änderung | von `search` gefunden | ok — Verdacht widerlegt |

## R19-06 (P3, gefixt) — BOM in `signature`

`"signature": "\ufeffdef bom_fn():\n    return 1"`. Ursache: `.strip()` entfernt
U+FEFF nicht, weil es in Python kein Whitespace ist. Fix in
`_extract_candidate` (`lstrip("\ufeff")`), die Byte-Offsets bleiben unberührt —
bewusst nicht am Quellpuffer, damit AST-Edits nicht um drei Bytes verrutschen.

## R19-08 (P3, offen) — zwei Zahlen, zwei Bezugsgrößen bei `search`

`query=fmt_err` im eigenen Repo (292 Python-Dateien):

```
status: partial, files_scanned: 27, match_count: 50,
truncated: {dropped: 10, of: 50}, len(results): 40
```

`match_count: 50` ist der Abbruchpunkt der Suche, nicht die Trefferzahl; die
27 gescannten Dateien sind die bis zum Deckel. Wer die Zahl als „so viele
Treffer gibt es" liest, unterschätzt systematisch. Vergleich `query=op_meta`:
292 gescannt, 34 Treffer, `status: ok` — die Suche selbst ist also vollständig,
nur die Zählung bei Deckel ist irreführend.

## Prüfnegativ (kein Befund)

- `search` findet untracked Dateien und uncommittete Änderungen (Verdacht aus
  der ersten Messung beruhte auf dem falschen Ausgabefeld `matches` statt
  `results`).
- `query` als Bezeichner ist **exakt**, nicht Teilstring: `unused_imports`
  findet `_find_unused_imports` nicht, weil der Identifier anders heißt. Kein
  Bug, aber eine UX-Falle (der Hinweistext nennt es „als Bezeichner gesucht").
- Dateien über der Größengrenze werden nicht still übergangen, sondern über
  `truncated`/`status: partial` gemeldet.
