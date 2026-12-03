# R19 Welle 2 — Edit-Anwendung (`dry_run=False`)

Stand 0.6.73, Skript `probe_w2.py`, Fixtures `fx/w2/`, Rohausgabe `w2.log`
und `probe_w2_fix.log`. Alle Proben laufen gegen Kopien, nie gegen das Repo.

## R19-01 (P1, gefixt) — Kollision erzeugt zwei Definitionen

Fixture `rename_collision/c.py`:

```python
def a(): return 1
def b(): return 2
def c(): return a() + b()
```

`code_edit op=rename symbol=a new_name=b dry_run=False`

| | vorher | nachher |
|---|---|---|
| Antwort | `status: ok`, `total_edits` | `status: error` mit „'b' already exists … function line 4" |
| Datei | zwei `def b()`, `c()` ruft `b() + b()` | unverändert |

Die Umbenennung ist semantisch nicht reparierbar: die zweite Definition
überschreibt die erste, jeder Aufruf zeigt auf die falsche Funktion. Deshalb
Abbruch statt Warnung. Cross-File-Kollisionen (Import-Namensraum) werden nur
als `warnings` gemeldet — Scope-Analyse wäre hier Overengineering.

## R19-02 (P1, gefixt) — Symlink-Escape beim Schreiben

Reproduktion im echten git-Repo (`git init`, ein Commit):

```
repo/sym_out.py -> ../outside_secret.py
code_edit op=rename path=repo/sym_out.py symbol=outside_sym new_name=renamed_outside
```

| | vorher | nachher |
|---|---|---|
| Antwort | `status: ok`, `applied[0].file = .../outside_secret.py`, `total_edits: 1` | `status: error` „Write denied: '…/sym_out.py' is a symlink to '…/outside_secret.py'" |
| Zieldatei außerhalb | `def renamed_outside()` | unverändert `def outside_sym()` |

Ursache: `Path(path).expanduser().resolve()` lief **vor** jedem Guard; der
LSP bekam den echten Zielpfad. `_apply_edits_by_file` prüft Symlinks korrekt,
sah aber nur noch das aufgelöste Ziel. Fix: `reject_symlink_target(path)` vor
dem Resolve.

## R19-05 (P2, gefixt) — `replace_body` schreibt kaputten Code

`symbol=m`, `new_body="        return 42\n        extra = 1"` (nur Rumpf)

| | vorher | nachher |
|---|---|---|
| Antwort | `status: ok`, „Replaced method 'm' (lines 2-3)" | `status: error`, „Refused, result would not parse (SyntaxError at line 3 …)" |
| Datei | `class K:` + eingerückter Rumpf ohne `def` → `SyntaxError` | unverändert |

Zusatz: `tree-sitter-python` akzeptiert die kaputte Datei **fehlerfrei**
(`has_error: False`) — für Python entscheidet deshalb `ast.parse`. Für andere
Sprachen bleibt tree-sitter die Prüfung.

Semantik dokumentiert: `new_body` beginnt am `def`-Token (Einrückung der
ersten Zeile steht im Prefix, Folgezeilen bringen ihre eigene mit). Der
bestehende Test `test_replace_method` benutzte die kaputte Variante mit vier
führenden Leerzeichen und war grün, weil er nur `success` und einen
Teilstring prüfte — korrigiert, prüft jetzt `compile()`.

## R19-05b (P2, gefixt) — `status: ok` mit `error`-Feld

Zwei Rückgaben in `code_rename_tool` nutzten `fmt_ok({"error": …})`:
fehlende LSP-Bridge und „Server liefert keine Edits". Beide jetzt `fmt_err`.
Zusätzlich: ein fehlgeschlagener Datei-Schreibvorgang war nur ein String im
`applied`-Array bei `status: ok`; jetzt `status: error`/`partial` + `errors`.

## Prüfnegativ (kein Befund)

- Idempotenz: zweiter Rename auf den bereits gesetzten Namen wird jetzt
  abgelehnt (Kollision) statt still `ok` zu melden — kein Schaden, aber die
  Meldung spricht von „already exists", nicht von „bereits umbenannt".
- Rename ändert nur Dateien mit echten Referenzen; eine zweite Datei mit
  gleichnamiger Definition bleibt unangetastet.
- `rename` ohne `symbol`/`line` → sauberer Fehler mit Hinweis.
- String-Literale und Kommentare bleiben unverändert (korrekt).
