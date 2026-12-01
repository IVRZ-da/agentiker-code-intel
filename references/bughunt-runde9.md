# code_intel — Bughunt Runde 9: Sammel-Report

**Datum:** 2026-12-01 · **Version:** 0.6.54 (Commit `a5b09d7`) · **Session:** `8ca82eeb-078`
**Baseline:** 3835 passed / 41 skipped / 4 xfailed, 109,93 s (grün).

## Eingang und Zahlen

| Quelle | Befunde | davon neu |
|---|---|---|
| Track A — Regression des 0.6.54-Fixcodes | 13 | 13 (5 P2, 8 P3) |
| Track B — Schreibpfade + LSP (R8-06…15) | 10 R8-Status + 9 neu | 9 (5 P2, 4 P3) |
| Track C — Verträge, Budgets, Hooks (R8-16…43) | 28 R8-Status + 18 neu | 18 (6 P1, 7 P2, 5 P3) |
| Track D — Live-Proben am Werkzeug | 12 Proben | 5 (1 P1, 3 P2, 1 P3) |
| Pattern-Scan (`security`) | 71 | 0 echte (~64 aus `tests/`) |

**Nach Dedupe: 42 neue Befunde** (6 P1, 17 P2, 19 P3) plus **35 offene R8-Befunde**
(3 erledigt: R8-03, R8-28, R8-29; 1 teilweise: R8-32).

> **Messfehler korrigiert (2026-12-01, 16:2x):** R9-02 („overview `<dir>` format=json
> liefert mehrere JSON-Objekte") ist **zurückgezogen**. Die Live-Probe traf den
> veralteten Modul-Cache des laufenden Gateways (der `_cut`-Marker sagte noch
> „chars" statt „bytes", also Code vor 0.6.54). Gegen den aktuellen Stand liefert
> `overview <verzeichnis> format=json` ein valides Dokument — im laufenden Prozess
> **und** im frischen `build_catalog`-Dispatch. R8-04 ist vollständig behoben.
> Konsequenz für die Methode: Live-Aufrufe über den Tool-Dispatcher beweisen nichts
> über den Repo-Stand, solange der Gateway-Prozess alte Module hält. Prüfanker ist
> eine Zeilenzahl/Signatur, die sich mit dem Fix ändert, oder der
> Frischprozess-Harness (`scratch/r9probe/dispatch_probe.py`).

Details: `-a-regression.md` (139 Z.), `-b-schreibpfade.md` (584 Z.),
`-c-vertraege.md` (332 Z.), `-d-proben.md` (Leitfaden + Belege).

---

## P1 — falsches Ergebnis oder Datenverlust (6)

| ID | Befund | Datei:Zeile | Live-Beleg |
|---|---|---|---|
| R9-01 | **`cap_output` zerstört Nutzlast statt sie zu kürzen.** Passt ein Listenelement nicht ins Budget, wird die *ganze* Antwort durch `{truncated,bytes,hint,keys}` ersetzt. Drei Ops betroffen: `dependency_graph format=json` (52 701 B → 188 B, **0 Kanten**), `code_meta op=export` (3 330 254 B → 175 B, **0 von 15.818 Symbolen**), `overview <dir>` mit einer großen Datei (60 305 B → 171 B, **0 Dateien**) | `_limits.py:71-100` | selbst nachgestellt (3×) |
| R9-02 | ~~`overview <verzeichnis> format=json` liefert mehrere JSON-Objekte~~ — **zurückgezogen**, siehe Kasten oben (Cache-Artefakt) | — | gegen aktuellen Stand widerlegt |
| R9-03 | **`code_graph` Direction-Enum-Konflikt:** Schema erlaubt nur `LR\|TD`, `call_hierarchy` braucht `incoming\|outgoing\|both`. Mit dem schema-konformen Wert `direction=LR` kommt eine **leere Antwort (0 Zeichen)** | `namespaces.py` (Union-Schema), `lsp/call_hierarchy.py` | selbst nachgestellt |
| R9-04 | **`unused_finder` auf einem nicht existierenden Pfad** liefert `total_unused: 0`, `files: []` — Tippfehler im Pfad heißt „Projekt ist sauber" | `tools/unused.py` | C: Repro |
| R9-05 | **`scripts/health_check.py` crasht** beim ersten Tool-Aufruf: `json.loads()` auf ein Rich-Panel (Default-Modus `panel` seit 0.6.42) → der Report wird nie gedruckt | `scripts/health_check.py` | C: Repro |
| R9-06 | **`scripts/version_check.py` gibt überhaupt nichts aus** (`if not quiet: pass`, Drift-Strings werden gebaut und nie geprintet) → das CI-Gate ist stumm | `scripts/version_check.py:56-66` | C: Repro |
| R9-07 | **Coverage-Gate kann keinen Commit verhindern** (R8-22, jetzt empirisch): Wegwerf-Repo mit 24 % Coverage → Commit landet, „✅ Alle 13 Pre-Commit-Checks bestanden", Exit 0. Ursache `pre-commit-hook:984` (Rückgabewert verworfen) + vier Fail-open-Zweige | `scripts/pre-commit-hook:984` | C: Repro |
| R9-08 | **Stiller Datenverlust in Schreibpfaden:** Emoji/Formfeed → falsche Zeile geändert, `status: ok` (R8-06); Symlink im *Elternverzeichnis* → fremde Datei geändert, `success: true` (R8-07 verschärft: 8 von 14 Pfaden ungeschützt); latin-1-Dateien werden still nach UTF-8 transkodiert (`gr\xfc\xdfe` → `gr\uFFFD\uFFFD`) (R9B-03) | `lsp/extra/actions.py:69`, `tools/insert.py:93`, `tools/refactor_extractor.py` | B: 13 Repros |

---

## P2 — falsches Verhalten mit Workaround (17)

**Ausgabe/Verträge**
- `op=batch` läuft komplett am Deckel vorbei: 49 435 B bei 8 KB Limit (`namespaces.py:364`)
- `max_results` hat vier Semantiken; `search` kennt Default 50 und `0` = „nichts" (R8-17)
- Cap-Hinweis nennt `limit=`, das es in `code_search` nicht gibt; wirksam ist `max_results` (R9C-12)
- `overview`-Verzeichnis: `count=50` bei `files=6` nach Kappung (R9A-11)
- `code_search` Dir-Modus kann `fmt_ok`/`fmt_err` nicht von Treffern trennen (`startswith("{")`, R8-16)
- `_cut` schneidet Zeichen statt Bytes → bis +42 % über Limit (live 11 340 B bei 8 000)
- Fallback-Dry-Run kompiliert weiter als Regex: Vorschau `old:"old_fn"` ≠ Apply `old_fn()` (R9A-05)

**Parameter ohne Wirkung**
- `limit` in `workspace_symbols` (wirksam ist das **nicht deklarierte** `max_results`) — live: `limit=1` → 4 Treffer
- `depth` in `unused_finder`, `character` in `code_explain`; 766 op×Feld-Kombinationen werden still akzeptiert

**Schreibpfade**
- CRLF-Dateien werden komplett auf LF umgeschrieben (2 → 0 CRLF, live) — `actions.py:65/85`, `tools_handler.py`
- `code_format`/`code_rename`/`code_refactor` schreiben ohne Backup und nicht atomar (halb geschriebene Datei bei Abbruch)
- `code_refactor`/`code_migration` melden `status: ok` bei `errors: N > 0`

**LSP**
- Tote Bridge wird ohne `shutdown()` verworfen → live 2–3 LSP-Prozesse; Heartbeat-Timeout setzt `_alive=False` ohne Aufräumen (R8-09)
- Timeout/Prozesstod sehen wie „nichts gefunden" aus; TS/JS verdoppelt Timeout, leeres Ergebnis 5 s gecacht (R8-10)
- `is_alive` läuft unter dem Pool-Lock und ruft dort `shutdown()` → 2 s globaler Stillstand aller LSP-Tools (R8-35)

**Hooks/Tests**
- Hook meldet „✅ Version ? konsistent", wenn keine Version geparst wurde (R9C-07)
- `check_schema_budget`/`check_token_gate` fail-open bei Exception/Timeout (R9C-08)
- `scripts/pre-commit` (Schwelle 30) druckt „below 50 %" und misst 4 Testdateien (R9C-13); `_check_stale` globbt bei jedem Cache-Hit 13× das Projekt (R8-25)
- Grep-Guard blockiert `python3 x.py | grep error` (False-Positive, R9A-06)

---

## P3 — Kosmetik, Testschuld, Doku (19)

Top-Level-Liste in `cap_output` → ungültiges JSON (latent) · verschachtelte Listen ungekürzt ·
`keep//=2` zu grob (50 statt 79) · Codefragment + Rewrite-Metavar = stiller No-Op ·
leere Datei `total_lines: 1` und `def f(:` erfindet ein Symbol · `call_hierarchy` liefert Prosa statt JSON ·
`duplicates`/`unused_finder` ohne `status`-Feld · falsche Meldung „Path not found" bei `apply_index` ·
`code_format` wirft `UnicodeDecodeError` · `apply_index`-Range fehlt · Grep-Guard False-Negative
(`rg TODO`) · 4 `xfail`-Tests mit falscher Erwartung · Concurrency-Test ist Tautologie (`errors=[]`) ·
Testzahlen im Repo widersprüchlich (3835 vs. 2614 vs. 3757) · `if _ok: pass` · `count=50` vs. `files=6`.

---

## R8-Status (38 offene Befunde der Runde 8)

| Status | IDs |
|---|---|
| **erledigt** | R8-03 (`dependency_graph` kann JSON — aber s. R9-01), R8-28, R8-29 (nur Dispatcher-Ebene; Legacy-Pfad `CODE_INTEL_NAMESPACES=0` bleibt offen) |
| **teilweise** | R8-32 (die `isinstance`-Prüfung *kann* rot werden; die Concurrency-Prüfung bleibt Tautologie) |
| **offen bestätigt** | R8-04 (s. R9-02), R8-06…R8-27, R8-30…R8-43 — 35 Stück, alle mit Datei:Zeile in den Track-B/C-Reports |

Damit ist die Runde-8-Roadmap **nicht** erledigt: Welle 2 zu ~10 %, Welle 3 zu ~5 %, Welle 4 zu ~0 %.

---

## Korrektur eines Subagenten-Befunds

Track A meldet unter „Abgleich mit Track D", D1 (overview-JSON) sei „für HEAD widerlegt".
Das ist **falsch**: der Aufruf wurde zweimal reproduziert und liefert zwei JSON-Objekte
(`mini/` mit 2 Dateien und `tools/` mit 48). Vermutliche Ursache der Fehleinschätzung:
Test mit einem Verzeichnis, das nur **eine** Datei enthält — dann ist die Ausgabe zufällig
valides JSON. R9-02 bleibt P1.

Ebenso gilt „dependency_graph JSON ist sauber" (mein D9) **nur für Mini-Projekte**: ab
~8 KB kippt der Cap die Antwort in einen Metadaten-Stub (R9-01). Beide Aussagen sind
miteinander verträglich, die Einschränkung war nur nicht notiert.

---

## Dominantes Muster dieser Runde

**Der leere Erfolg.** 14 der 43 Befunde sind dieselbe Form: `status: ok` (oder `success: true`)
bei einem Ergebnis, das der Aufrufer nicht von „nichts gefunden" unterscheiden kann.
- Eingabe kaputt (ungültiges Regex, Tippfehler-Pfad, `apply_index` außerhalb) → „No matches"
- Ausgabe abgeschnitten → Metadaten-Stub ohne `status: ok`
- Interne Exception → `except: continue`, `symbols = []`
- Schreibfehler → `changes_applied` ohne echten Write

Die zweite Familie ist **stilles Umschreiben**: CRLF→LF, latin-1→UTF-8, Symlink-Ziel,
falsche Zeile. Beide Familien haben dieselbe Wurzel — es gibt keinen gemeinsamen
Erfolgs-Vertrag, an dem jeder Op gemessen wird (R8-11).

## Was sauber ist

- `cap_output` greift auf dem Hauptpfad aller sieben Dispatcher (inkl. Panel), `max_items` wirkt.
- `_dep_hint.active_venv()` zeigt korrekt auf die erste `/venv/…/site-packages` (nicht `sys.prefix`).
- `batch`-Fallback korrumpiert nicht mehr (`new_fn()()` ist weg, `$ARG` im Pattern wird abgelehnt).
- `create_backup` ist sauber, ast-grep-Spalten sind Zeichen (nicht Bytes), `_apply_edits_by_file` behandelt CRLF korrekt.
- `create_backup`-Rollback und ast-grep-Write-Fehler sind fail-closed.
- Ops-Enum ↔ Katalog ↔ Dispatch ist konsistent; LSP-Request-ID-Korrelation ohne Fehlversand.
- Pattern-Scan: 0 echte Treffer (vierte Runde in Folge) — aber nur, weil `tests/` mitgescannt wird.
