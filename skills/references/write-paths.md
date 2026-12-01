# Schreibpfade: die fuenf stillen Fehler und ihre Regeln

Jeder Handler, der eine Datei veraendert (LSP-WorkspaceEdit, `code_format`,
`code_rename`, `code_refactor`, `ast_edit_tools/*`), kann falsch schreiben, ohne
einen Fehler zu melden — Ergebnis `status: ok`, Datei kaputt. Diese Regeln sind
zentral in `_offsets.py` (Umrechnung, Lesen, atomares Schreiben) und
`_write_guard.py` (Symlink-Kette) umgesetzt; sie gelten fuer jeden neuen Pfad.

## 1. LSP-Spalten sind UTF-16-Code-Units, keine Zeichen

Ein Emoji oder jedes Zeichen ausserhalb der BMP belegt zwei Units. Wer die Spalte
roh als Python-Index nimmt, landet hinter dem Emoji eine Spalte zu weit links und
aendert das falsche Zeichen — ohne Fehler.

```python
from code_intel._offsets import line_starts, position_to_offset
starts = line_starts(content)
off = position_to_offset(content, start["line"], start["character"], starts=starts)
if off is None:            # Zeile hinter dem Dateiende -> Fehler, kein Clamp
    raise ValueError(f"edit line {start['line']} out of file ({len(starts)} lines)")
```

Alle Offsets **einmal gegen den Originalinhalt** berechnen und die Edits
absteigend nach Offset anwenden. Nach jedem Edit neu zu rechnen ist nicht nur
langsam, es verschiebt auch die Basis der naechsten Edits.

## 2. Zeilenende ist `\r\n`, `\r` oder `\n` — sonst nichts

`str.splitlines()` trennt zusaetzlich an `\x0b`, `\x0c`, `\x1c-\x1e`, `\x85`,
`\u2028`, `\u2029`. Eine Datei mit Formfeed bekommt damit andere Zeilennummern
als der LSP-Server sieht → Edit in der falschen Zeile. `_offsets.split_lines()`
kennt nur die drei echten Zeilenenden.

## 3. Kodierung und Zeilenenden erhalten

`open(path).read()` + `open(path, "w")` ist zweimal falsch: `errors="replace"`
macht aus latin-1 U+FFFD, und ohne `newline=""` wird aus CRLF still eine
LF-Datei — ein eine Zeile grosser „Fix“, der den ganzen Diff aufblaeht.

```python
from code_intel._offsets import read_source, write_source
text, encoding = read_source(path)      # BOM/utf-8/latin-1 erkannt, Zeilen roh
...
write_source(path, text, encoding)      # gleiche Kodierung, atomar
```

## 4. Symlinks: die ganze Elternkette pruefen

`Path(path).resolve()` folgt dem Link — danach ist nicht mehr feststellbar, dass
in eine fremde Datei geschrieben wird. Eine Pruefung nur auf `is_symlink()` des
letzten Elements laesst `proj/linkdir/mod.py` durch: der Agent editiert scheinbar
die Projektdatei und trifft `~/.bashrc`.

`reject_symlink_target(path)` laeuft die Kette bis zur Wurzel und liefert einen
Klartext-Fehler. Reihenfolge im Handler: **erst** `reject_symlink_target`, **dann**
`guard_write`, **dann** `resolve()`. Ein Projekt, das selbst hinter einem Symlink
liegt, wird bewusst abgelehnt — der echte Pfad ist die Loesung.

## 5. Atomar schreiben, Backup ausserhalb des Repos

`write_source` schreibt in eine temporaere Datei im Zielverzeichnis, `fsync`, dann
`os.replace`. Ein Abbruch (Timeout, Kill, voller Datentraeger) laesst damit die
alte Datei stehen statt einer halben. Datei-Modus bleibt erhalten; identischer
Inhalt wird nicht neu geschrieben (kein mtime-Bump, kein Backup).

`backup=True` legt die Vorgaengerfassung unter
`~/.hermes/cache/scratch/code_intel_backups` ab (`CODE_INTEL_BACKUP_DIR` lenkt um)
und gibt den Pfad zurueck; der Handler nimmt ihn ins Ergebnis auf. Bewusst nicht
als `.bak` neben der Datei — das landet im naechsten Commit.

## 6. Erfolgsmeldungen gehoeren an das geschriebene Objekt

`applied: true` nur, wenn `write_source` wirklich geschrieben hat, und `dry_run`
muss durch **alle** Zweige durchgereicht werden (auch den CLI-Fallback von
`code_format`). Ein Formatter-Fallback, der einen Diff erzeugt und dann nichts
schreibt, ist ein Bericht ueber Arbeit, die nicht passiert ist.

## Testmuster (tests/test_edit_offsets.py, tests/test_atomic_write.py)

Pro Regel ein Gegenfall — der Wunschfall allein laesst genau die Regression durch:

| Test | baut |
|---|---|
| Emoji-Offset | `s = '😀x'; t = 9`, Edit bei LSP-Spalte 11 trifft `t`, nicht das Leerzeichen davor |
| Formfeed | Zeile mit `\x0c` zaehlt als EINE Zeile |
| CRLF | nach dem Edit sind die `\r\n` byteweise unveraendert |
| latin-1 | Datei mit `gr\xfc\xdfe` bleibt byteidentisch bis auf den Edit |
| BOM | `utf-8-sig`-Praefix ueberlebt |
| Zeile hinterm Ende | `status: error`, Datei unveraendert (kein Anhang ans EOF) |
| Symlink-Kette | `linkdir/mod.py` wird abgelehnt, Zieldatei unveraendert |
| `os.replace` schlaegt fehl | alter Inhalt steht, keine `.tmp`-Leiche |
| identischer Inhalt | `write_source` gibt `None`, mtime unveraendert |
| Modus | `chmod 600` bleibt nach dem Schreiben |
