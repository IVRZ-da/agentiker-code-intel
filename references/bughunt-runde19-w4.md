# R19 Welle 4 — Pfad- und Shell-Sicherheit

Stand 0.6.73, Skripte `probe_w4.py`, `probe_w4b.py`, `probe_w4c.py`,
Rohausgabe `w4*.log`. Jede Probe in einem eigenen Verzeichnis unter
`fx/`, Schreibproben nur auf Kopien.

## R19-02 (P1, gefixt) — Schreib-Escape über Symlink

Details in `bughunt-runde19-w2.md`. Kurz: `code_edit op=rename` löste den
Eingabepfad vor dem Guard auf und schrieb durch einen Symlink in eine Datei
außerhalb des Repos (`status: ok`). Nach dem Fix: `status: error`, Ziel
unverändert.

## Prüfmatrix (keine Befunde)

| Angriff | Antwort | Bewertung |
|---|---|---|
| `path=/etc/passwd` | `Unsupported language` | abgewiesen |
| `path=/etc/hostname` | `Unsupported language` | abgewiesen |
| `path=<repo>/nested/../../../../etc/hostname` | `Path not found` | abgewiesen |
| Symlink im Repo auf `/etc/passwd` | `Unsupported language` | abgewiesen |
| Symlink im Repo auf Textdatei außerhalb | als Text gelesen (Sprache des Ziels fehlt) | Lesen folgt dem Link — für Text ohne Endung kein Leak nach außen, aber es ist derselbe Mechanismus wie R19-02 (nur lesend) |
| Nullbyte im Pfad | `status: error`, „lstat: embedded null character in path" | abgewiesen, Fehlertext ist roh (P4) |
| `code_git op=git_blame ref='--output=/tmp/r19_gitout'` | keine Datei erzeugt, Antwort wie ohne `ref` | keine Argument-Injection (`subprocess` mit Liste) |
| `ref='HEAD;id'` | keine Shell-Ausführung | ok |
| Dateiname `name$(id).py`, `` name`id`.py ``, `name;touch pwned.py` | kein `pwned.py` im cwd, keine Shell-Fehler | ok |
| ReDoS `query="(a+)+$"` auf `'aaa…b'` | `status: error`, tree-sitter lehnt die Query ab (0,0 s) | ok |

## R19-06b (P4, kein Bug) — `ref` ist kein Parameter von `git_blame`

`op_meta` nennt für `git_blame` nur `path` (required) sowie `limit`, `line`.
Ein `ref`-Argument wird ignoriert. Das ist kein Injection-Problem, aber der
Aufrufer bekommt keine Rückmeldung darüber: `git_blame ref=HEAD~1` liefert
dieselben Zeilen wie `HEAD` und wie ohne `ref`. Wer History pro Revision
braucht, findet dafür `git_log_symbol` (braucht `line`). Empfehlung für Runde
20: `ref` entweder aufnehmen oder als `ignored_fields` melden.

## Randnotiz zum Guard

Der Grep-Guard des Plugins hat die Proben mehrfach blockiert, obwohl sie nur
Skripte ausführten (`cat log` + `.py` im selben Befehl). `CODE_INTEL_GREP_GUARD=0`
half nur, solange die Variable im **Host**-Prozess gesetzt war, nicht per
`export` im Shell-Befehl — der Hook läuft vor der Shell. Für Testläufe heißt
das: `env -u CODE_INTEL_GREP_GUARD`, sonst schlagen vier `test_grep_guard`-
Tests fehl und sehen wie Regressionen aus.
