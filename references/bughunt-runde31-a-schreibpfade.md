# Bughunt Runde 31 — A: Robustheit der schreibenden Ops

Datum: 2026-12-05 · Werkstatt `/home/jo/dev/plugins/code_intel` @ `a75fcdf` (VERSION 0.6.88)
· Probe gegen die Live-Installation `/home/jo/.hermes/plugins/code_intel` (0.6.88, identisch)
· Fixtures **nur** unter `/home/jo/.hermes/cache/scratch/r31/selfsets/<Fall>/`
· Harness: `/home/jo/.hermes/cache/scratch/r31/probe.py`

## Aufbau

Jeder Fall laeuft im Frischprozess:

```
env -u PYTHONPATH -u SCOUT_DATA_DIR PYTHONPATH=/home/jo/.hermes/plugins \
  HERMES_HOME=$(mktemp -d) /home/jo/.hermes/hermes-agent/venv/bin/python3 \
  /home/jo/.hermes/cache/scratch/r31/probe.py A1,A2,...
```

Aufruf ueber den echten Dispatcher (`namespaces.build_catalog` + `build_tool_specs`,
`_fmt.set_output_mode("json")`) — also durch dieselbe Op-Routing-Schicht wie im Betrieb,
nicht durch die Tool-Funktionen direkt. Messwerte je Fall: SHA-256 (16 Stellen),
geaenderte Zeilen (difflib), `py_compile`-rc, Byte-Vergleich gegen die erwartete Datei,
`import`-rc des importierenden Moduls, Dateimodus, `git status`.

Sprachserver: **pylsp** (`/home/jo/.local/bin/pylsp`); `lsp_server: "pylsp"` in jeder Antwort.

## Falltabelle

| Fall | Erwartung | Messwert | Urteil |
|---|---|---|---|
| A1 rename einfach (`target`, def + import + 2 Aufrufe) | alle Stellen umbenannt, `py_compile` rc=0 | `files_affected:2 total_edits:2`; Wort-Vorkommen alt 0/0, neu 1/3; `py_compile` 0/0; `b.py` importiert | **OK** |
| A2 rename `dry_run=true` | Hashes unveraendert, Stellen genannt | beide SHA gleich; `preview` nennt 2 Dateien, `lines:[1]` | **OK** (Genauigkeit: F2) |
| A2b Vorschau vs. Realitaet | `preview.lines` == geaenderte Zeilen | real 3 geaenderte Zeilen (`a.py:1`, `b.py:1,5`), Preview meldet `[1]`/`[1]`, `total_edits` 2 fuer 4 Ersetzungen | **BEFUND F2** |
| A2c Rohdaten des LSP-Edits | — | `{documentChanges}` mit **1 Edit je Datei**: `start 0:0 → end 6:0`, `newText` = ganzer Dateiinhalt (72/91 Zeichen) | Erklaerung F2 |
| A3 Symbol existiert nicht | `status=error`, keine Aenderung | `status:error`, `Symbol 'nicht_da' not found in a.py — pass line=`; beide SHA gleich | **OK** |
| A4 zwei Vorkommen in einer Zeile (`f(f(1))`) | beide ersetzt | `files_affected:1 total_edits:1`; `b.py` unveraendert `f(f(1))`, `count_g_calls=0` | **BEFUND F1** |
| A4b Kontrolle 2-Zeichen-Name (`fx`) | beide ersetzt | `files_affected:1`; `b.py` unveraendert | **BEFUND F1** |
| A4c Kontrolle 3-Zeichen-Name (`foo`) | beide ersetzt | `files_affected:2 total_edits:2`; `b.py` = `bar(bar(1))`, 2/2 Aufrufe | **OK** (Schwelle 3 Zeichen) |
| A4d A1-Struktur mit 1-Zeichen-Namen | beide ersetzt | `files_affected:1`; `b.py` bleibt `f(1) + f(2)` | **BEFUND F1** |
| A4e Cross-Op | `references` und `rename` nennen dieselben Dateien | `references`: `reference_count:4 files_affected:2`; `rename(dry)`: `files_affected:1` | **BEFUND F1** |
| A4f Laufzeitbeweis | nach `status:ok` importiert das Modul weiter | `import b` rc **0 → 1**, `ImportError: cannot import name 'f' from 'a'` | **BEFUND F1** |
| A5 Nicht-ASCII (Umlaute + Emoji 🔬 im Docstring) | UTF-8 lesbar, Docstring intakt | byte-exakt == erwartete Datei; `\ufffd`-Zaehler 0; Docstring-Zeile identisch; `py_compile` 0/0 | **OK** |
| A5b Nicht-ASCII in latin-1-Datei | Datei bleibt latin-1 | byte-exakt == `latin-1`-Erwartung (`hex_head 23206772fcdf65…`), `\ufffd` 0 | **OK** |
| A6 CRLF-Datei, Rename | Zeilenenden bleiben | byte-exakt; `crlf=2`, `lf_only=0` vor **und** nach | **OK** |
| A6 BOM-Datei (U+FEFF), Rename | BOM bleibt, genau eins | `head4 efbbbf23` vor/nach, byte-exakt; `bom_first4 efbbbf23` | **OK** |
| A6b `replace_body` auf CRLF | Zeilenenden bleiben | `crlf=3`, `lone_lf=0` | **OK** (Leerzeile: F4) |
| A6c `replace_body`, abschliessender Newline | Dateiende wie vorher | 3 Aufrufe: `trailing_nl` 2 → 3 → 4, Datei +1 Byte je Aufruf | **BEFUND F4** |
| A7 Rename mit 0444-Datei | Abbruch oder klare Meldung je Datei | beide Dateien geschrieben, `status:ok`, Modus bleibt `0o444`, `py_compile` 0/0, kein Teilzustand | **OK** (Rechte: F5) |
| A7b `replace_body` auf 0444 | Fehler, Datei unveraendert | `status:error` `Cannot write file: [Errno 13] Permission denied`, SHA gleich, Modus `0o444` | **OK** |
| A7c `refactor` ueber Verzeichnis mit 0444-Datei | beide geschrieben oder Meldung | `files_scanned:2 files_changed:2 errors:0`; beide `return 5`; Modus `0o444` | **OK** (Rechte: F5) |
| A8 Symlink als Zieldatei | abgelehnt, Ziel unberuehrt | `status:error` `... is a symlink to .../real.py. Pass the target path itself.`; `real`-SHA gleich, Link bleibt Link; Rename ueber `real.py` danach `status:ok` | **OK** |
| A9 Kollision `f` → `g` (g existiert) | abgelehnt, keine Doppeldefinition | `status:error` `Rename rejected: 'g' already exists in …/a.py (function line 5)`; beide SHA gleich, `def g(` 1× | **OK** |
| A10 `refactor` (`return 1` → `return 2`) | beide Stellen, parsebar | `match_count:2`, `return 2` 2×, `return 1` 0×, `py_compile` 0 | **OK** |
| A10 `replace_body` negativ (nur Rumpf) | abgelehnt, nichts geschrieben | `status:error` `Refused, result would not parse (SyntaxError at line 1: unexpected indent)`; SHA vor/nach gleich | **OK** |
| A10 `replace_body` `dry_run` | kein Schreiben | SHA gleich, `diff` 94 Zeichen | **OK** |
| A10b `replace_body` auf latin-1-Datei | Kodierung bleibt | Datei **gemischt**: Kopf `fc df` (latin-1), Docstring `c3b6 c39f` (UTF-8); als UTF-8 nicht dekodierbar (`0xfc at pos 4`); latin-1-Sicht `GrÃ¶ÃŸe in Âµm` | **BEFUND F3** |

## Befunde

### F1 (P1) — `rename` meldet `status:ok` und laesst das importierende Modul kaputt, wenn der Symbolname ≤ 2 Zeichen hat

**Datei:Zeile** `lsp/tools_handler.py:602-649` (Ergebnisblock `files_affected: len(edits_by_file)`
und `_apply_edits_by_file` ab :638), Ursache im Fremdserver, aber ungeprueft durchgelassen.

**Reproducer** (`selfsets/A4f`):

```
a.py:  def f(x):
           return x
b.py:  from a import f

       def go():
           return f(1)
```

`code_edit op=rename path=a.py symbol=f new_name=zz dry_run=false` →
`{"status":"ok","files_affected":1,"total_edits":1}`, `b.py` unveraendert.
`python -c "import b"` **rc 0 → 1**, `ImportError: cannot import name 'f' from 'a'`.

**Messwerte**

| Groesse | Wert |
|---|---|
| `files_affected` bei `f`/`fx` (1–2 Zeichen) | **1** (nur Definitionsdatei) |
| `files_affected` bei `foo` (3 Zeichen), identische Fixture-Form | **2**, `b.py` = `bar(bar(1))` |
| `code_lsp references` auf dasselbe Symbol | `reference_count: 4`, `files_affected: 2` |
| `py_compile` beider Dateien nach dem Rename | 0 / 0 (der Bruch ist syntaktisch unsichtbar) |

Schwelle zwischen A4b (`fx`, kaputt) und A4c (`foo`, vollstaendig) belegt: es ist die
Namenslaenge, nicht die Fixture-Form. Betroffen sind Kurznamen wie `f`, `x`, `id`, `db`,
`go` — in echtem Code keine Randerscheinung.

**Root-Cause-Vermutung** pylsp/jedi liefert fuer sehr kurze Namen nur lokale Edits
(oder verwirft Referenzen ausserhalb der Datei). `code_rename_tool` prueft nicht, ob die
Edits die Referenzmenge abdecken: der `R19-01`-Konfliktcheck prueft nur, ob der *neue*
Name schon existiert; ein Vergleich `_lsp_references(symbol)` gegen `edits_by_file` fehlt.

**Fix-Skizze** vor `_apply_edits_by_file`: Referenzen zaehlen (`bridge.references(...)`,
der `code_lsp references`-Pfad liefert 4/2). Deckt `sum(edit_count)` die Referenzzahl
nicht ab — oder fehlt eine Datei aus der Referenzliste in `edits_by_file` — dann
`status: "partial"`, `missing_files: [...]` und `dry_run`-Abbruch; kein stilles `ok`.
Alternativ: `len(symbol) < 3` als harte Vorpruefung mit Verweis auf `op=refactor`.

### F2 (P3) — `preview` eines Rename zaehlt Dateien statt Aenderungen und nennt immer Zeile 1

**Datei:Zeile** `lsp/bridge/server.py:251-257` (`_build_rename_preview`) +
`lsp/tools_handler.py:623` (`total_edits = sum(p["edit_count"] …)`).

pylsp liefert **einen** Volltext-TextEdit je Datei (`start 0:0 → end 6:0`,
`newText` = kompletter Dateiinhalt, 72 bzw. 91 Zeichen — A2c). `_build_rename_preview`
zaehlt deshalb `edit_count = 1` und `lines = [start.line+1] = [1]`.

**Messwerte** (A2b, Rename `target` → `renamed_target`, 4 Ersetzungen in 3 Zeilen):

| Groesse | Wert |
|---|---|
| tatsaechlich geaenderte Zeilen | `a.py:[1]`, `b.py:[1,5]` (3 Zeilen) |
| `preview` | `a.py {edit_count:1, lines:[1]}`, `b.py {edit_count:1, lines:[1]}` |
| `total_edits` | 2 (statt 4 Ersetzungen) |

Das ist genau der Pruefschritt, den die eigene Doku als Sicherheitsgate empfiehlt
(„always dry_run first"): er zeigt weder die Zeile 5 noch die Zahl der Aenderungen.
Ein Agent, der nur `preview[].lines` liest, prueft die falsche Stelle.

**Fix-Skizze** `_build_rename_preview` zusaetzlich: pro Datei `old_name`-Vorkommen im
Zielbereich zaehlen (`newText.count(...)` bzw. Diff der Zeilen) und `changed_lines` aus
einem Zeilen-Diff gegen den Originalinhalt fuellen; `total_edits` aus der Diff-Zahl, nicht
aus `len(tedits)`.

### F3 (P2) — `replace_body` schreibt `new_body` immer als UTF-8: latin-1-Dateien werden gemischt und unlesbar

**Datei:Zeile** `tools/ast_edit_tools/replace_body.py:133` (`new_body.encode("utf-8")`),
Write in `:199` (`target.write_bytes`) — die Datei-Kodierung wird nie bestimmt.
`refactor` hat genau das in R10-1 ueber `read_source`/`write_source` geloest, `replace_body` nicht.

**Reproducer** (`selfsets/A10b`): Datei `# grüße - latin-1\ndef alt(x):\n    return x\n`
als latin-1 geschrieben, dann `replace_body` mit
`def alt(x):\n    """Größe in µm."""\n    return x * 2\n`.

**Messwerte**

| Groesse | Wert |
|---|---|
| Bytes Kopf | `23206772fcdf65` = `# gr\xfc\xdfe` (latin-1, unveraendert) |
| Bytes Docstring | `4772c3b6c39f65` = `Gr` + `c3b6` + `c39f` + `e` (**UTF-8**) |
| als UTF-8 dekodierbar | **False** (`0xfc … position 4`) |
| latin-1-Sicht | `GrÃ¶ÃŸe in Âµm` |
| `status` | `ok`, `Replaced function 'alt' (lines 2-3).` |

Kontrast A5b: `rename` auf derselben Art Datei ist byte-exakt latin-1 — der Defekt ist
spezifisch `replace_body`.

**Fix-Skizze** `encoding = detect_encoding(source_bytes)` (aus `_offsets`), `new_body`
damit kodieren; kann `new_body` in dieser Kodierung nicht dargestellt werden, mit
`fmt_err` abbrechen statt zu mischen. Zusaetzlich vor dem Schreiben
`new_content.decode(encoding)` als Plausibilitaet.

### F4 (P3) — `replace_body` haengt bei der letzten Definition je Aufruf eine Leerzeile an

**Datei:Zeile** `tools/ast_edit_tools/replace_body.py:180` — `new_body` behaelt seinen
abschliessenden Newline, der Knoten-`end_byte` umfasst den Datei-Newline nicht.

**Messwerte** (`selfsets/A6d`, 3x `replace_body` auf `def alt` am Dateiende):

| Aufruf | Dateilaenge | abschliessende Newlines |
|---|---|---|
| Start | 25 | 1 |
| 1 | 30 | 2 |
| 2 | 31 | 3 |
| 3 | 32 | 4 |

Unbounded growth: +1 Byte (Leerzeile) pro Aufruf, sichtbar als Diff-Rauschen in jedem
Folge-Commit. CRLF-Variante (A6b) zeigt dasselbe (`crlf` 2 → 3).

**Fix-Skizze** vor dem Zusammensetzen `new_body = new_body.rstrip("\r\n")` und den
Original-Zeilenabschluss aus `source_bytes[end_byte:end_byte+2]` wiederverwenden; wenn
`end_byte` das Dateiende ist, den Newline-Zustand der Originaldatei exakt uebernehmen.

### F5 (P3) — Rechte-Bit: `rename`/`refactor` ueberschreiben 0444-Dateien still, `replace_body` nicht

**Datei:Zeile** `_offsets.py:177-186` (`mkstemp` + `os.replace`, umgeht den Dateimodus)
gegen `tools/ast_edit_tools/replace_body.py:198-199` (`write_bytes` → `PermissionError`).

**Messwerte**

| Op auf 0444-Datei | Ergebnis | Modus danach |
|---|---|---|
| `rename` (A7) | `status:ok`, Inhalt geaendert, kein Hinweis | `0o444` |
| `refactor` (A7c) | `files_changed:2 errors:0` | `0o444` |
| `replace_body` (A7b) | `status:error`, `Permission denied`, Inhalt unveraendert | `0o444` |

Kein Datenschaden (atomar, Modus erhalten, kein Teilzustand), aber zwei Schreibpfade
behandeln dieselbe Bedingung gegensaetzlich — ein Agent kann sich auf „0444 schuetzt"
nicht verlassen. `os.replace` ist hier bewusst gewaehlt (Atomaritaet, R9B-05); sinnvoll
waere nur ein Hinweis: wenn `stat.S_IMODE` kein `S_IWUSR` hat, `warnings: ["… was
read-only, rewritten via atomic replace"]` in die Antwort.

## WIDERLEGT (naechste Runde nicht nochmal pruefen)

| Punkt | Beleg |
|---|---|
| **CRLF wird beim Rename nicht normiert.** | A6: `crlf.py` byte-exakt == Erwartung, `crlf=2`/`lf_only=0` vor und nach; keine `open(...,"w")`-Falle. |
| **BOM bleibt genau einmal erhalten.** | A6: `head4 efbbbf23` vor/nach, byte-exakt; der R10-5-Dedup (`server.py:347`) greift nur bei doppeltem BOM. |
| **Umlaute/Emoji im Docstring ueberleben den Rename byte-gleich.** | A5: Datei == `src.replace(name)`, `\ufffd`-Zaehler 0, `py_compile` 0/0. |
| **Auch latin-1 ueberlebt den Rename.** | A5b: byte-exakt latin-1; der Volltext-Edit wird korrekt zurueckkodiert. |
| **`dry_run=true` schreibt nicht.** | A2: beide SHA gleich; A10: `replace_body` `dry_run` SHA gleich, `diff` 94 Zeichen. |
| **Nicht existierendes Symbol aendert nichts.** | A3: `status:error`, beide SHA gleich. |
| **Symlink-Ziel wird abgelehnt, Ziel unberuehrt.** | A8: `Write denied: … is a symlink to …`; `real`-SHA gleich, Link bleibt Link. |
| **Namenskollision wird erkannt, keine stille Doppeldefinition.** | A9: `Rename rejected: 'g' already exists … (function line 5)`, beide SHA gleich, `def g(` 1×. |
| **Zwei Vorkommen in einer Zeile werden beide ersetzt** — solange der Name ≥ 3 Zeichen hat. | A4c: `bar(bar(1))`, 2/2; `total_edits` 2. |
| **`refactor` ersetzt alle Treffer und bleibt parsebar.** | A10: `match_count:2`, `return 2` 2×, `py_compile` 0. |
| **`replace_body` lehnt einen unvollstaendigen Rumpf ab, ohne zu schreiben.** | A10: `SyntaxError at line 1: unexpected indent`, SHA vor/nach gleich, Text ohne `return 42`. |
| **Kein halb geschriebener Zustand bei Teilfehlern.** | A7/A7c: entweder beide Dateien konsistent oder (A7b) Fehler + unveraenderte Datei; `os.replace` ist atomar. |
| **`replace_body` erhaelt CRLF im eingefuegten Body.** | A6b: `lone_lf=0` (R10-C9 haelt). |

## Offene Punkte / naechste Runde

1. F1 gegen **pyright** statt pylsp wiederholen (`/usr/bin/pyright-langserver` ist
   installiert): ist die Luecke serverunabhaengig? Die fehlende Deckungspruefung ist es.
2. Gilt die 3-Zeichen-Schwelle auch fuer Methoden/Klassen (`self.f`) und fuer TS/Go?
3. Nach einem F1-Fix: `status:partial` muss auch im `preview` sichtbar sein (`missing_files`).
4. Nicht geprueft (ausserhalb Auftrag): `insert_before`, `insert_after`, `move`,
   `safe_delete`, `format`, `migration`.

## Beweis: nichts ausserhalb von scratch veraendert

`git -C /home/jo/dev/plugins/code_intel status --porcelain` → nur die Berichtsdateien
dieser Runde (`references/bughunt-runde31-preflight.md`, `…-b-konsistenz.md`, diese Datei);
`git diff` leer. Alle Fixture-Schreibvorgaenge liegen unter
`/home/jo/.hermes/cache/scratch/r31/selfsets/` (24 Fall-Verzeichnisse), Probe-Skript
`/home/jo/.hermes/cache/scratch/r31/probe.py`.
