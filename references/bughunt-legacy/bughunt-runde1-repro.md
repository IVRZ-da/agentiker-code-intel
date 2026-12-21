# scout — Runde 1, Track E: Unabhängige Reproduktion der P0/P1

Jeder P1 aus den drei Tiefenanalysen wurde hier selbst nachgemessen — die
Subagenten-Summaries sind Selbstauskunft. Zusätzlich zwei Befunde, die ich
während der Prüfung verworfen habe.

| Befund | Quelle | Reproduziert? | Kernzahl |
|---|---|---|---|
| Code-Intel-Scans laufen nie (`get_entry`) | eigener Scan | ja | 8/8 Map-Keys „nicht verfügbar", `host.calls = []` |
| `save_session` nicht atomar | A1 | ja | 646 → 60 Zeichen, Datei danach invalide |
| Last-Write-Wins | A2 | ja | 2 Threads → 1 Finding auf Platte |
| `session_id` Traversal | A3 | ja | `load_session('../evil')` liest außerhalb |
| 13 Patterns doppelt escaped | C-F1 | ja | C002/S002 roh `False`, entdoppelt `True` |
| grep läuft in BRE | C-F2 | ja | C009: BRE 0, ERE 2 Treffer |
| `--include` mit Verzeichnisanteil | C-F3 | ja | admin/api-Globs 0 Treffer, `**/*.{ts,tsx}` 2 |
| `bug_hunt_verify` ändert nichts | B01 | ja | Status bleibt `open`, notes leer |
| `preset` unerreichbar | B03 | ja | „Pflichtparameter fehlt: patterns" |

## Im Detail

**A1 — `save_session`.** Zieldatei `race.json` (646 Zeichen, valides JSON) mit
einem halb-schreibenden `write_text` und `OSError(28)` beschrieben: danach 60
Zeichen, `JSONDecodeError: Unterminated string starting at line 4 column 12`,
`finding-from-A` weg. `_atomic_write_json` (tmp + rename) existiert in
derselben Datei, wird aber nur von `patterns.py` benutzt (`persistence.py:28`
vs. `:42`).

**A2 — Last-Write-Wins.** Zwei Threads laden `race` (0 Findings), warten an
einer `threading.Barrier`, fügen je eines hinzu und speichern. Auf Platte:
`['finding-from-A']` — 1 statt 2, kein Fehler. Kein Lock im Plugin.

**A3 — Traversal.** `<tmp>/evil.json` mit `project="GEKAPERT"` angelegt;
`load_session('../evil')` liefert genau diese Session. `delete_session` baut
denselben Pfad.

**C-F1 — doppelt escaped.** Der JSON-Wert von C002 trägt zwei Backslashes vor
dem Punkt. `re.search(roh, "console.log('x')")` → `False`;
`re.search(entdoppelt, ...)` → `True`. Dasselbe für S002 gegen
`api_key = <dummy>`. Gezählt: genau 13 Einträge.

**C-F2 — BRE.** `grep 'except(\s+\w+)?\s*:\s*pass\s*$'` trifft in BRE 0
Zeilen, `grep -E` dieselbe Datei 2 Zeilen. Der Runner ruft `grep` ohne `-E`
(`bughunt_scanrunner.py:64`).

**C-F3 — Includes.** Mit der echten Funktion `run_grep_scan`:
`**/*.{ts,tsx}` → 2 Treffer, `**/admin/**/*.tsx` → 0,
`**/api/**/route.ts` → 0, `**/api/**/*.ts` → 0. Der Umbau
`replace('**/','')` erzeugt `admin/*.tsx`, und `grep --include` matcht gegen
den Basisnamen.

**B01 — verify.** Temp-Store, Finding `6d04f914`, `bug_hunt_verify` aufgerufen:
Antwort enthält `status: open`; nach erneutem Laden unverändert, `notes` leer.

**B03 — preset.** Live `bughunt(op="scan", preset="security")` ohne
`patterns` → `scan: Pflichtparameter fehlt: patterns`. Der Pfad
`preset_name = args.get("preset")` wird nie erreicht.

## Zwei Befunde, die ich selbst verworfen habe

| Verdacht | Prüfung | Ergebnis |
|---|---|---|
| `history` findet keine Sessions (live 0 Treffer bei 10 Dateien) | `list_sessions()` im Frischprozess, Filter auf `scout` | 12 Sessions, davon 1 mit `scout` — die frühere gab es nicht. Kein Bug. |
| `list`/`stats` haben keine Pflichtprüfung | `session.py:104-105` gelesen | Prüfung existiert. Ursache ist die `local-`-ID, die der Namespace-Dispatcher vor dem Handler einsetzt. Befund präzisiert, nicht gestrichen. |

Dazu ein Messfehler auf meiner Seite: Ein Repro-Lauf gab sechsmal
„Session nicht gefunden", weil ich `SESSIONS_DIR` im persistenten
Python-Kernel auf ein Temp-Verzeichnis gepatcht und nicht zurückgesetzt hatte.
Kein Plugin-Fehler, keine Duplikate im Store (7 → 13 unverändert korrekt).

## Test-Baseline

`pytest -q --no-cov` auf v0.6.13: **2817 passed, 42 skipped, 0 failed**
(35 s). Kein vorhandener Test deckt Atomarität, Nebenläufigkeit, die 13
doppelt escapeden Patterns, BRE/ERE oder die Glob-Umwandlung ab — die
P1-Befunde sind alle durch grüne Tests hindurchgekommen.
