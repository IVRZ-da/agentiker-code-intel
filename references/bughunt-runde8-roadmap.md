# code_intel — Bughunt Runde 8: Roadmap

**Stand:** 2026-11-30, VERSION 0.6.53, Baseline **3757 passed / 41 skipped / 4 xfailed,
105 s, Coverage 90 %** (990 von 9889 Statements offen).

**Eingang:** 56 Kandidaten aus vier Analysen (A 16, B 15, C 17, D 8), nach Dedupe
**48 einzigartige Befunde**: 5 × P1, 22 × P2, 21 × P3.
Pattern-Scan: 71 Treffer, **0 echte** (alle `false_positive`, siehe `bughunt-runde8.md`).

**Verifikationsgrad:**
- P1: alle fünf von mir selbst reproduziert (Ausgabe unten).
- P2/P3 aus A/B/C: Befund + Belegzitat stehen in den Analysedateien, ich habe sie
  **nicht** einzeln nachgestellt. Beim Fix ist der erste Schritt der Nachweis.
- Quellen: `bughunt-runde8-a-fixes.md`, `-b-lsp.md`, `-c-budgets.md`, `-d-proben.md`.

---

## Welle 1 — P1 (Betrieb + Datenverlust)

| ID | Befund | Quelle | Aufwand |
|---|---|---|---|
| R8-01 | **Der Agent hat keine AST-Pakete.** Runtime `tools/python-3.14.9+…` ohne tree-sitter/ast-grep/6 Grammatiken → jeder AST-Op live aus. Zusätzlich nennt die Tool-Antwort einen falschen Reparaturbefehl (`uv pip install 'hermes-agent[code-intel]'`), richtig ist `hermes pm repair` bzw. `uv pip install --python <sys.executable>` | D1/D2 | 15 min (Betrieb) |
| R8-02 | **`code_batch_refactor`-Fallback korrumpiert Code:** ast-grep-Muster wird als Python-Regex kompiliert. `old_fn()` → `new_fn()()` bei `status: ok`; `console.log($ARG)` findet nie etwas | B12 | 1 h |
| R8-03 | **`code_graph op=dependency_graph` kann kein JSON:** Schema-Enum `mermaid|tree`, Default `mermaid` → Agent bekommt Prosa, obwohl `format=json` funktionieren würde (nicht wählbar) | C1 | 30 min |
| R8-04 | **`code_search op=overview <dir>` ignoriert `format=json`:** liefert Panel-Join, 76 838 Zeichen bei `tools/`, laut C bei Default `max_files=200` bis 3,2 MB; `json.loads` scheitert | C2 | 1 h |
| R8-05 | **Die in `op=help` beworbenen Caps (`max_items`/`max_tokens`) werden nirgends durchgesetzt:** `caps_for()` wird nur von Tests und `help_text()` gelesen. Ist-Größen: search 4,58 MB, export 3,22 MB gegen 1 500 Tok Budget | C3 | 1-2 h |

Reihenfolge: R8-01 zuerst (sonst ist jede Prüfung im Live-Betrieb blind), dann R8-02
(Datenverlust), dann die drei Verträge.

---

## Welle 2 — P2 Code-Korrektheit (Schreibpfade)

| ID | Befund | Quelle |
|---|---|---|
| R8-06 | Offset-Fehler bei Formfeed/Emoji: `_apply_workspace_edit` und `code_format` haben die `_line_starts`/`_utf16_col_to_index`-Korrektur nicht → Datei an falscher Stelle geändert, `status: ok` | B8/B9 |
| R8-07 | `reject_symlink_target` (R7-21) fehlt auf 6 von 11 Schreibpfaden, u. a. `code_rename apply` schreibt durch einen Symlink in eine fremde Datei; `guard_write` kann das nicht sehen (prüft `realpath`) | A3/B7 |
| R8-08 | `O_NOFOLLOW` (R7-27) nur für `.bak`: Haupt-Write (`insert.py:93`, `replace_body.py:131`, `safe_delete.py:147`), Rollback (`_backup.py:68`) und `batch.py:647` (`shutil.copy2` auf `.bak`) bleiben offen | A4/B11 |
| R8-09 | LSP-Lebenszyklus: Heartbeat-Fehler setzt `_alive=False` ohne `shutdown()` → zweiter Server (2 PIDs nachgewiesen); Timeout räumt nichts auf; Exception im Reader-`finally` überspringt `_reap_process` | B1/B2/B14 |
| R8-10 | Timeout und Prozesstod sehen für den Aufrufer aus wie „nichts gefunden“; bei TS/JS wird der Timeout verdoppelt und das leere Ergebnis 5 s gecacht | B3 |
| R8-11 | Systemischer leerer Erfolg: `fmt_ok({"error": …})` → `status: ok`; `code_action` meldet `applied: true` bei komplett abgelehnten Edits; `code_rename` hinterlässt bei Teilfehler ein halb umbenanntes Projekt | B4/B5/B6 |
| R8-12 | `code_format(dry_run=False)` mit CLI-Fallback schreibt nie, meldet `status: ok` + `has_changes: true` | B10 |
| R8-13 | R7-08 nur halb: `is_too_large` fehlt im live genutzten Zwilling `tools/symbols.py:205` (Importeur `export.py`, `capsule.py`) und in `complexity.py:139`; zu große Dateien melden „No symbols found. File may be empty…“ | A1/A2 |
| R8-14 | `changes_applied` (R7-04) gilt weiterhin nicht für den ast-grep-Pfad | A7 |
| R8-15 | `code_unused_finder` erklärt jede Funktion mit Nicht-ASCII-Namen für unbenutzt (latin-1-Dekodierung, R7-20 dort nicht angewendet) | A9 |

---

## Welle 3 — P2 Verträge und Betrieb

| ID | Befund | Quelle |
|---|---|---|
| R8-16 | Ungültiges Regex und „konnte nicht suchen“ werden als „nichts gefunden“ ausgegeben (`files_scanned: 0` + „No matches“); fünf Ops melden `status: ok` | D3/C8 |
| R8-17 | `max_results=0` hat drei Semantiken in einem Dispatcher: search ⇒ „No matches“, symbols/references ⇒ unbegrenzt, gemeinsame Beschreibung „0 = unlimited“ | D4/C4 |
| R8-18 | Verzeichnis-Pfade kappen ohne `truncated`-Kennzeichnung | C5 |
| R8-19 | `workspace_symbols` deklariert `limit`, liest aber `max_results` (wirkungsloses Schema-Feld) | C6 |
| R8-20 | `unused_finder`: `depth` ohne Wirkung, Import-Cap verschluckt, `timed_out` nie gesetzt → Warnung toter Code, abgeschnittener Scan sieht vollständig aus | A5/C7 |
| R8-21 | `code_duplicates`: Sammelphase bricht stumm ab, Rückgabewerte ungenutzt, beide Phasen bekommen je das volle Zeitbudget (bis 2×) | A6 |
| R8-22 | **Das 90-%-Coverage-Gate kann keinen Commit verhindern:** `check_coverage(staged)` Rückgabewert verworfen, danach unbedingt „Alle 13 Checks bestanden“; fail-open bei Timeout | C9 |
| R8-23 | Drei Hook-Artefakte: aktiv ist nur `.githooks/pre-commit → scripts/pre-commit-hook` (90 %). `scripts/pre-commit` (Schwelle 30, pytest-Gate `| tail -3`) ist tot, wird aber scharf, sobald `core.hooksPath` fehlt | A13/C10 |
| R8-24 | `scripts/version_check.py` prüft `VERSION` nicht und ist bei unparsebaren Dateien still grün | C11 |
| R8-25 | `_check_stale` globbt bei **jedem** Cache-Hit 13× das ganze Projekt — der billige Fall wurde der teuerste | A8 |
| R8-26 | Graph-Eviction läuft vor dem Laden und matcht die alten Dateinamen nie | A11 |
| R8-27 | Fallback-Worker hängt am Verzeichnisnamen (einziger absoluter Paket-Import im Baum) | A10 |

---

## Welle 4 — P3 (Aufräumen, Testschuld)

| ID | Befund | Quelle |
|---|---|---|
| R8-28 | Kein Hard-Cap: `max_results=10**9` → 259 685 Zeichen in einem Tool-Result | D5 |
| R8-29 | `op=symbols` auf ein Verzeichnis → 92 171 Zeichen ohne Deckel (R7-16 deckelte nur `overview`) | D6 |
| R8-30 | Leere Datei meldet `total_lines: 1`; `def f(:` erfindet ein Symbol, kein Parse-Fehler-Hinweis | D7 |
| R8-31 | 4 `xfail`-Tests archivieren eine falsche Erwartung (`IndexError`, den Python-Slicing nie wirft) | D8 |
| R8-32 | Zwei R7-10-Lock-Tests können nicht rot werden (`isinstance`-Prüfung; `errors = []` + `assert not errors` = Tautologie) | A14 |
| R8-33 | `test_backup_refuses_symlink_created_after_check` legt den Link **vor** dem Aufruf an → ohne `O_NOFOLLOW` grün | A15 |
| R8-34 | R7-05/R7-07-Tests rufen private Helfer statt der öffentlichen Einstiegspunkte | A16 |
| R8-35 | `is_alive` läuft unter dem Pool-Lock und ruft dort `shutdown()` → bis ~10 s globaler Stillstand aller LSP-Tools | B13 |
| R8-36 | Falscher Fehlertext: „Path not found“ für LSP-Ausfall und für `apply_index` außerhalb des Bereichs | B15 |
| R8-37 | Version-/CHANGELOG-/Datei-Checks im Hook strukturell non-blocking | C12 |
| R8-38 | Drei verschiedene Testzahlen im eigenen Repo | C13 |
| R8-39 | `health_check.py` kann bei Warnungen nie fehlschlagen; `if _ok: pass` toter Code | C14 |
| R8-40 | Union-Schema akzeptiert op-fremde Felder still | C15 |
| R8-41 | Einzeldatei-`truncated` ist Fehlalarm bei exakt erreichter Grenze | C16 |
| R8-42 | `code_export`/`refactor` haben keinen Budget-Parameter | C17 |
| R8-43 | `reject_symlink_target` prüft nur die letzte Pfadkomponente | A12 |

---

## Vorschlag Ablauf

1. **Welle 1 als ein Release** (0.6.54) — R8-01 ist Betriebsarbeit (Reparatur + Fehlertext),
   der Rest ist klein und hochwirksam.
2. **Welle 2** (0.6.55) — jede Änderung mit Rückbau-Nachweis: alter Code → Test rot, Fix → grün.
   Für R8-06/07/08 gilt: erst das Repro schreiben, das heute eine Datei im `/tmp`-Projekt
   beschädigt, dann fixen.
3. **Welle 3** (0.6.56) — Verträge; R8-22/23 zuerst, weil ohne Gate jede weitere Runde blind fliegt.
4. **Welle 4** (0.6.57) — Aufräumen, Testschuld, P3.

## Was diese Runde NICHT gefunden hat

- Ops-Enum ↔ Dispatch-Tabelle ist sauber (Union == Catalog == Enum, `validate_against` OK).
- Token-/Schema-Budget-Gates im Hook sind echt und scharf (4 890/4 900).
- Kein `print(`/stdout im Tool-Pfad; Profilzahlen im README stimmen.
- LSP-Request-ID-Korrelation: kein Fehlversand (monotone IDs, strikte Dispatch-Trennung).
- Symbol-Cache: ein `RLock`, wirksam.
- Pattern-Scan: 0 echte Treffer (dritte Runde in Folge, siehe `bughunt-runde8.md`).
