# Bughunt Runde 39 — Befundliste (konsolidiert, gegengeprüft)

Datum: 2026-12-09 · Repo `/home/jo/dev/plugins/code_intel` · Stand `c2c9d98` (0.6.102)
Hunt-Session: `848d7d6f-9fc` · Baseline: 4790 passed, 41 skipped
Quellen: drei Tiefen-Lanes (`laneA.md`, `laneB.md`, `laneC.md` im Scratch `r39/`),
**jeder P2 im Hauptprozess nachgestellt** (`probe04_schreibpfade.py`,
`probe05_queries_live.py`, `probe06_rest.py`).

## Bilanz

| Klasse | Zahl | nachgestellt |
|---|---|---|
| P1 | 0 | — |
| P2 | 21 | 19 direkt, 2 per Code + Lane-Beleg |
| P3 | 17 | stichprobenartig |
| INFO | 2 | 2 |

Zwei Befunde waren Doppelmeldungen (Lane A B6 = Lane B B2; Lane A C5 = Kommentar-
Widerspruch) und sind hier zusammengeführt. Runde 38 hat **keinen** Regressionsbefund
ausgelöst — alle sieben Fixes halten (siehe `bughunt-runde39-diff.md`).

---

## P2

### P2-01 `code_batch_refactor(path=<einzelne Datei>)` schreibt das ganze Verzeichnis um
`tools/batch.py:738` — `directory = str(target) if target.is_dir() else str(target.parent)`;
danach fließt `path` nirgends mehr ein, `--update-all` läuft über `directory` + `file_glob`.
**Nachgestellt:** Verzeichnis mit `target.ts`, `other.ts`, `sub/deep.ts`, Aufruf mit
`path=target.ts` → `files_changed: 3`, alle drei Dateien geändert (`console.info(t/o/d)`).
Erwartet: 1. Backups existieren, deshalb kein Datenverlust, aber ungefragte Schreibzugriffe.

### P2-02 ast-grep-Midrun-Fehler meldet die angelegten Backups nicht
`tools/batch.py:828-846` — der Fehler-/Partial-Zweig baut sein eigenes `fmt_ok`/`fmt_err`
ohne `backups_created`/`backup_files`; die Liste liegt bereits gefüllt vor (`:808-818`).
**Nachgestellt:** `a.ts` schreibbar, `b.ts` 0444 → ast-grep `rc=6 Permission denied`,
Payload `status: error`, `backups_created: None`; auf Platte zwei Backups (`a.ts`, `b.ts`).

### P2-03 `_apply_workspace_edit` schreibt doppeltes BOM
`lsp/extra/actions.py:94` (`write_source(fp, new_content, encoding)`); der BOM-Abzug aus
`lsp/bridge/server.py:400-402` (R10-5) fehlt in dieser zweiten Kopie des Apply-Pfads.
**Nachgestellt:** Datei mit BOM + Volltext-Edit mit `\ufeff` → Bytes `EF BB BF EF BB BF`,
`status: ok`, BOM-Zahl 2 (erwartet 1).

### P2-04 `documentChanges` mit `create`/`rename`/`delete` wird stillschweigend verworfen
`lsp/extra/actions.py:52-57`, identisch `lsp/bridge/server.py:252-256` — nur die
`textDocument`-Form wird gelesen; Resource-Operationen erzeugen keinen Status-Eintrag.
**Nachgestellt:** `{"kind":"rename", oldUri→newUri}` → `_apply_workspace_edit` liefert `[]`,
`new.py` existiert nicht, kein Fehlertext. `code_action_tool` meldet dann
`applied: False, failed_files: []` — von „nichts zu tun" nicht unterscheidbar.

### P2-05 LSP-URIs werden nicht prozent-dekodiert
`lsp/extra/actions.py:56`, `lsp/bridge/server.py:250/255` — `fp = uri[7:]` ohne `unquote`.
**Nachgestellt:** Datei `x y.py`, URI `file://…/x%20y.py`, ein Edit →
`error: [Errno 2] No such file or directory: '…/x%20y.py'`, Datei unverändert.
Jeder Apply auf Pfaden mit Leerzeichen, `#`, `%` oder Nicht-ASCII ist unmöglich.

### P2-06 `write_source` hat keinen Dateiart-Guard — FIFO blockiert unbegrenzt
`_offsets.py:231-234` liest die Vorbelegung mit `read_bytes()`; `read_source` prüft
`file_problem()` (`:175-182`), der Schreibpfad nicht.
**Nachgestellt:** `os.mkfifo` + `write_source(fifo, "hi")` im Kindprozess → hängt,
Timeout nach 6 s (`HAENGT (Timeout 6s)`); `read_source(fifo)` wirft dagegen korrekt
`OSError: not a regular file`. Aktuell erreicht kein Aufrufer diesen Pfad (P2, nicht P1).

### P2-07 Symlinks werden beim atomaren Ersatz zerstört (Refactor-Pfade ohne Symlink-Guard)
`_offsets.py:257` (`os.replace`), `tools/pattern.py:107-128` (nur `guard_write`),
`tools/batch.py:951` (nur `guard_write_in_root`). Die LSP-Pfade haben
`reject_symlink_target` (`actions.py:64`), die Refactor-Pfade nicht — inkonsistente Policy.
**Nachgestellt:** `link.py → real.py`, `write_source(link)` → `link.is_symlink(): False`,
`real` behält `orig = 1`. Lane A zusätzlich: Verzeichnismodus zählt die eine logische
Datei doppelt (`files_scanned 2 / files_changed 2`).

### P2-08 `code_search_by_error` ist auf TypeScript/TSX vollständig tot
`tools/search_by_error.py:56,81` — `catch_parameter` existiert in der TS-Grammatik nicht;
`Query(...)` scheitert und der `except` (`:204`) schluckt es.
**Nachgestellt:** `.ts` mit `class E extends Error` + `try/catch` →
`total: 0`, `files_scanned: 0` (Datei wird nicht einmal gezählt). Python-Pfad scannt.
Zweiter, unabhängiger Defekt in derselben Query: `class_heritage → identifier`
(`:64-66,87-89`) — behebt man nur `catch_parameter`, bleibt die Query unmöglich.

### P2-09 Rust-Imports werden nie erkannt
`_import_graph.py:83-93` — Muster `use_path` existiert in tree-sitter-rust nicht.
**Nachgestellt:** `use std::collections::HashMap;` → `parse_imports_in_file` = `[]`.

### P2-10 Java-Imports werden nie erkannt
`_import_graph.py:94-99` — `(import_declaration name: (scoped_identifier))` ist
ein unmögliches Muster (Feld `name` gibt es dort nicht).
**Nachgestellt:** `import java.util.List;` → `[]`.

### P2-11 Preset `member_calls` (Python) benutzt das Feld `attr` statt `attribute`
`search_extractor.py:89` — `Invalid field name`.
**Nachgestellt:** `code_search path=…py preset="member_calls"` →
`Invalid tree-sitter query: Invalid field name at row 0, column 27: attr`.
Der Nutzer bekommt einen Grammatikfehler statt Treffer.

### P2-12 Alle Presets scheitern auf `.tsx`
`search_extractor.py:36-94` — die Preset-Queries haben keinen `tsx`-Key, `detect_language(.tsx)`
liefert `"tsx"`.
**Nachgestellt:** `preset="member_calls"` auf `f6.tsx` → `Invalid syntax at row 0, column 0`
(leere Query). Identische explizite Query auf derselben Datei funktioniert.

### P2-13 `type_hierarchy`: `implements`/`extends` mit Typargumenten oder Qualifier → None
`tools/type_hierarchy.py:59-75` — die Query kennt nur nackte `type_identifier`.
**Nachgestellt:** `class A implements Store<Product>`, `interface B extends BaseT<string>`,
`interface C extends a.b.Base` → alle drei `None`.

### P2-14 `type_hierarchy`: `abstract class` und Klassen-Ausdruck werden nie gefunden
`tools/type_hierarchy.py:38-100` — Knoten `abstract_class_declaration` bzw.
`variable_declarator value: (class …)` fehlen in der Query.
**Nachgestellt:** `abstract class D extends Base` → `None`; `const E = class extends Base {}` → `None`.

### P2-15 `type_hierarchy` (Python): `Generic[T]` und `*bases` → None
`tools/type_hierarchy.py:16-32` — `argument_list` deckt `subscript` und `list_splat` nicht ab.
**Nachgestellt:** `class A(Generic[T])` → `None`; `class B(*bases)` → `None`.
(Die R38-Fixes `collections.abc.Sized`, `(B, Mixin)` und `metaclass=` halten weiter.)

### P2-16 `subtypes` findet keine Unterklassen einer **Interface**-Wurzel
`tools/type_hierarchy.py:213-215` — `_class_name_at_line` filtert auf `"class"` im Knotentyp.
**Nachgestellt:** `interface Root {}` + `class Kid implements Root {}` → `subtypes = None`,
obwohl `supertypes` von `Kid` funktioniert (Asymmetrie).

### P2-17 `subtypes` scannt nur `.py/.ts/.tsx/.js` — `.jsx/.mjs/.cjs/.mts/.cts` fehlen
`tools/type_hierarchy.py:307` — Glob hart kodiert, `detect_language` kennt die Endungen.
**Nachgestellt:** `class Kid2 extends Kid` in `kid2.mjs` → `subtypes(Kid) = None`.

### P2-18 `subtypes`-Budget: 2000 Dateien gelten sprachübergreifend und in Sortierreihenfolge
`tools/type_hierarchy.py:307-327` — `seen += 1` vor dem Sprachfilter, `.py` läuft zuerst.
**Nachgestellt:** Verzeichnis mit 2100 `.py` + `target.ts` → `limit_reached: True`,
`files_scanned: 2000`, Laufzeit 0,07 s, Ergebnis `None` (Ziel nie erreicht).

### P2-19 `type_hierarchy`: Fehlermeldungen vertauscht
`lsp/tools_core.py:848-853` — fehlender Pfad → „Could not auto-detect language";
existierende Datei mit unbekannter Endung → „Path not found: <existiert>."
Lane-Beleg A/B; die `exists()`-Prüfung steht an der falschen Stelle.

### P2-20 Fehlerklasse „Path not found" für fünf Nicht-Pfad-Ursachen
`lsp/extra/actions.py:146`, `lsp/call_hierarchy.py:538`, `lsp/tools_handler.py:968`,
`lsp/tools_core.py:853`, `lsp/extra/actions.py:175`. Zählung über den AST: 60 Fundstellen,
50 legitim hinter `exists()`, 5 falsch. Live: `apply_index=5` auf eine Datei mit genau
einer Action → „Path not found: /home/jo/dev/plugins/code_intel/_fmt.py" (Datei existiert).
Keine der Stellen nutzt den vorhandenen `path_hints.path_error`.

### P2-21 `dependency_graph` reicht fremde Enum-Werte als Mermaid-Richtung durch
`namespaces.py:268-276` — die Enum-Union der Dispatcher erlaubt `incoming` (ein
call_hierarchy-Wert), `dependency_graph` validiert nicht.
**Nachgestellt:** `direction=incoming` → `graph incoming` (ungültiges Mermaid),
`direction=outgoing` → `graph outgoing`, `LR` → `graph LR` (korrekt).
`call_hierarchy` fängt den Fall selbst ab, `dependency_graph` nicht.

---

## P3

| ID | Befund | Datei |
|---|---|---|
| P3-01 | `backups_created` zählt Scan-Kandidaten, nicht geschriebene Dateien (2 Backups / 1 Änderung) | `tools/batch.py:808-818` |
| P3-02 | Edits ohne Overlap-/Range-Prüfung: überlappend → `'Xamma'`, invertiert → `'alpha bet beta gamma'`, jeweils `status: ok` | `lsp/extra/actions.py:90-93` |
| P3-03 | Action mit `command` und JSON-`null`-Result meldet `applied: False`, obwohl ausgeführt; server-seitiges `workspace/applyEdit` wird hart abgelehnt | `lsp/extra/actions.py:208`, `lsp/bridge/server.py:1402` |
| P3-04 | `action(apply_index=N)` mit Action ohne `edit`/`command` meldet Success + `applied: False` ohne Warnung (R38-04-Zweig) | `lsp/extra/actions.py:174-200` |
| P3-05 | Neue Dateien 0644, `chmod` umgeht umask 077 | `_offsets.py:241,256` |
| P3-06 | Hardlinks werden gebrochen (`nlink > 1`, anderer Name behält alten Inhalt) | `_offsets.py:257` |
| P3-07 | `line_guard` prüft nur `< 1`, nicht den Typ: `line=True/"5"/5.9` laufen im Legacy-Modus durch, der Namespace-Pfad weist sie ab | `_guards.py:47-55` |
| P3-08 | `line_guard` ruft `handler(args, **kw)` positional und liest `line` nur aus `args`: kwargs-only-Handler → `TypeError`; `handler(None, line=5)` → „got None" | `_guards.py:44-56` |
| P3-09 | Guard-Hinweis nennt im Legacy-Modus einen unbrauchbaren Aufruf (`code_search op="symbols"` → „Invalid tree-sitter query") | `_guards.py:21-24` |
| P3-10 | `references`/`definition` auf unbekannter Endung: `status: ok` ohne Ergebnisliste, nur `warning` | `lsp/heuristics.py:256,338` |
| P3-11 | `code_index` auf Verzeichnis ohne unterstützte Dateien: `status: ok`, `files_indexed: 0`, kein Hinweis | `tools/knowledge_graph.py:153-160` |
| P3-12 | `max_depth` wird still auf 5 gekappt, kein `max_depth`/Warnung im Payload | `lsp/call_hierarchy.py:533` |
| P3-13 | Preset-Fehlererkennung per `startswith("{")` — `fmt_err` liefert ein Panel, der Fehlertext wird als Query kompiliert | `search_extractor.py:247,641` |
| P3-14 | Unused-Imports ohne go/rust/java, toter Sprach-Key `jsx` | `unused.py:33-60,249-251` |
| P3-15 | Stale Duplikat der R38-kaputten TS/Python-Class-Extends-Query, unreferenziert | `code_tools.py:80-105` |
| P3-16 | `_LINE_ZERO_OK` ist toter Code (`code_git_blame` hat `line` nicht als Pflichtfeld) | `_guards.py:19,36-42` |
| P3-17 | Sync-Wrapper macht async-Handler sync (`entry.is_async` False) — heute 0 async Handler, latent | `_guards.py:44-56` |

## INFO

- **INFO-01** `backup_file` folgt Symlinks; der Kommentar `tools/batch.py:959`
  („dort mit O_NOFOLLOW") ist falsch. `CODE_INTEL_BACKUP_DIR` als Symlink wird gefolgt.
- **INFO-02** `ast-grep` spiegelt das Pfad-Präfix; künftige Aufrufer mit relativem
  `directory` bekämen 0 Backups (`Path(rel).is_file()` ist cwd-abhängig). Heute nicht
  erreichbar, weil `batch.py:735` immer `abspath` normalisiert.

---

## Widerlegt (nicht gemeldet, geprüft)

1. **R38-05 Pfadformat** — Fix wirkt, absolut und relativ gemessen.
2. **Doppelzählung `backups` über ast-grep + Fallback** — nein, lokale Liste, Zweige exklusiv.
3. **`write_source` Kodierung/Zeilenenden/Atomarität** — CRLF bleibt, ASCII→UTF-8 ok,
   Modus bestehender Dateien bleibt, kein tmp-Rest.
4. **`_snapshot_files` Größenrisiko** — 40,8 MB `.ts` liefert keinen Treffer, RSS +0 MB.
5. **Host-Aufrufform** `handler(args_dict, task_id=…)` — 17/17 guarded Tools ok.
6. **Doppeltes Wrappen** — idempotent (`line_guard(schema, line_guard(…)) is h`).
7. **Schema-Validierung** — 68 von 70 Tools mit `required`, 0 Ops ohne Fehlermeldung bei
   leerem Payload; 0 Ghost-Properties über 105 Properties; 0 Typkonflikte.
8. **Gekappte Suche** ist sichtbar (`status: partial`, `truncated{dropped, of, hint}`).
9. **`format=panel`** wirkt auf allen sieben Gruppen.
10. **`code_refactor`** — `dry_run`-Default schreibt nichts, kein Rollback ist als
    `partial` + `error_details` gemeldet.
11. **ast-grep-Spalten bei Umlauten** — zeichenbasiert, kein Byte-Drift.
12. **Query-Smoke:** 83 Query-Literale, 76 kompilieren, 7 unmöglich (P2-08/09/10/11 + vier
    Duplikate in `duplicates_extractor`).

## Nicht nachgestellt (Begründung)

- **P2-19** nur per Code + Lane-Live-Beleg (die LSP-Registrierung braucht den
  Host-`PluginContext`; `register()` scheitert im nackten Frischprozess an `hermes_yaml`).
- **P3-01 … P3-17** nicht einzeln; Code gelesen, wo möglich stichprobenartig gemessen.
- **P3-03** `workspace/applyEdit`-Ablehnung nur per Stub, nicht gegen einen echten Server.
