# Bughunt Runde 19 — 2026-12-03 (0.6.73 → 0.6.74)

Session `83753c30-8b`, Scope comprehensive. Fokus: **inhaltliche Korrektheit**
der Ergebnisse. Runde 18 hatte Vertrag, Fail-Closed, LSP-Lebenszyklus,
Grenzfälle, Nebenläufigkeit und Cache geprüft — hier ging es um die Frage, ob
die gelieferten Antworten *stimmen*, nicht ob sie formal sauber sind.

## Prüfmatrix

| Welle | Umfang | Ergebnis |
|---|---|---|
| 1 — Sprachgrenzen | 3 Ground-Truth-Dateien (Python/TS/Go) + 6 TS-Varianten, `symbols`/`references` | 1 P2 (TS `abstract class`/`namespace`), 1 P2 offen (Go-`references`) |
| 2 — Edit-Anwendung | 6 Szenarien mit `dry_run=False` (Rename einfach/Kollision/idempotent/Symlink, `replace_body` defekt/korrekt, fehlender Parameter) | 2 P1, 1 P2 |
| 3 — Datei-/Index-Kanten | BOM, CRLF, latin-1, kein Suffix, 2 Symlinks, 2,4 MB, `.gitignore`, untracked, uncommitted | 1 P3 (BOM), 1 P3 offen (`match_count`) |
| 4 — Pfad/Shell-Sicherheit | 3 Pfad-Escapes, 2 Symlinks, Nullbyte, 4 `ref`-Injection-Versuche, 3 Metazeichen-Dateinamen, ReDoS | nur der Symlink-Schreibpfad (R19-02, P1) |
| Regression | volle Suite vor/nach | 4262 → 4272 passed, 41 skipped, 0 failed |

Skripte: `~/.hermes/cache/scratch/bughunt-r19/probe_w*.py`, Rohausgaben
`w*.log`, Fixtures `fx/`. Wellen-Details in
`bughunt-runde19-w1.md` … `-w4.md`.

## Befunde

| ID | Sev | Status | Kurz |
|---|---|---|---|
| R19-01 | P1 | gefixt | `rename` auf belegten Namen erzeugte zwei Definitionen, `status: ok` |
| R19-02 | P1 | gefixt | `rename` schrieb durch Symlink außerhalb des Repos |
| R19-03 | P1 (Betrieb) | gefixt | Live-Runtime ohne `tree_sitter`/`ast_grep_py` — alle AST-Ops antworteten „dependencies not installed" |
| R19-04 | P2 | gefixt | TS `abstract class`/`namespace` lieferten **null** Symbole |
| R19-05 | P2 | gefixt | `replace_body` schrieb nicht parsebaren Code mit `status: ok` |
| R19-05b | P2 | gefixt | `rename` meldete `status: ok` neben `error`-Feld; Schreibfehler je Datei blieben unsichtbar |
| R19-06 | P3 | gefixt | UTF-8-BOM blieb in `signature` |
| R19-07 | P2 | **offen** | Go-`references` findet keine Aufrufer; LSP bekommt `character: -1`; Go-Kinds alle `symbol` |
| R19-08 | P3 | **offen** | `search match_count` nennt den Ausgabe-Deckel als Trefferzahl |

## Korrektur am eigenen Befund

Zwei Verdachtsmomente aus dem ersten Durchlauf waren Messfehler und sind hier
festgehalten, damit sie nicht als Befund weiterwandern:

- „`search` findet untracked Dateien nicht" — falsch. Ich hatte das Feld
  `matches` gelesen; die Antwort heißt `results`. Gegenprobe mit einem
  Mini-Repo: `files_scanned: 1`, `match_count: 2`, beide Treffer da.
- „`git_blame` ignoriert `ref`" — halb richtig: `ref` ist **kein Parameter**
  dieses Ops. Deshalb identische Ausgabe, kein stiller Fehler in der
  Implementierung. Bleibt als P4-Empfehlung (`ignored_fields` melden).

Ebenso: `code_search op=search` lieferte live
„Code intelligence dependencies are not installed" — das war R19-03 (Env),
nicht die Suche. Der Frischprozess mit vollständiger Dev-Venv war die
Gegenprobe.

## Prüfnegativ (bewusst geprüft, kein Befund)

- `.gitignore` wird von `index`, `search` und `todo_finder` respektiert.
- Kein Strom-/Pfad-Escape beim Lesen: `/etc/passwd`, `/etc/hostname` und
  `../`-Pfade werden abgewiesen.
- Keine Git-Argument-Injection (`subprocess` mit Liste), keine
  Shell-Ausführung über Dateinamen (`$(id)`, `;`, Backticks).
- Keine ReDoS: ReDoS-Muster werden als tree-sitter-Query abgelehnt, 0,0 s.
- CRLF, latin-1 und 2,4-MB-Dateien liefern korrekte Zeilen; der Deckel wird
  als `partial` + `truncated` gemeldet.
- Rename fasst String-Literale, Kommentare und Teilwörter (`old_func_2`)
  nicht an.
- `replace_body` mit vollständiger Definition funktioniert und die
  Einrückung der Methode bleibt erhalten.
- Vier `test_grep_guard`-Failures im Zwischenlauf waren die exportierte
  Variable `CODE_INTEL_GREP_GUARD=0`, keine Regression.

## Lehren für die nächste Runde

1. **Ein Test kann den Bug mitkodieren.** `test_replace_method` war grün,
   weil er nur `success` und einen Teilstring prüfte — die geschriebene Datei
   war unparsebar. Bei Schreib-Ops gehört ein `compile()`/Parse in den Test,
   nicht der Vergleich eines Fragments.
2. **`status: ok` ist eine Behauptung.** Drei der vier Fixes drehen sich um
   Antworten, die Erfolg meldeten, während das Ergebnis unbrauchbar war
   (R19-01, R19-02, R19-05). Bei jedem Schreibpfad: Ergebnis nach dem Write
   validieren, nicht die Absicht davor.
3. **Erst gegenprüfen, dann melden.** Zwei von sechs anfänglichen P2 waren
   Ausgabefeld-Fehler meiner Sonde. Die Gegenprobe kostet einen Call.

## Offene Punkte für Runde 20

- R19-07: Go-`references`/`callers` (Receiver-Auflösung, `character: -1`).
- R19-08: `match_count`/`files_scanned` bei Deckel ehrlich benennen.
- `kind` für `abstract_class_declaration` (`class`) und `internal_module`
  (`namespace`) in `_NODE_KIND_MAP` nachziehen.
- Python-Instanzattribute (`self.x = …`) als Symbole aufnehmen — oder in der
  Doku ausdrücklich ausnehmen.
- `git_blame`: `ref` aufnehmen oder ignorierte Felder melden.
