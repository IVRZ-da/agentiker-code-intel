# Bughunt Runde 39 — code_intel 0.6.102

Datum: 2026-12-09 · Session `848d7d6f-9fc` · Repo `/home/jo/dev/plugins/code_intel`
Auftrag: nächster Hunt nach Runde 38 — Diff-Audit der R38-Fixes plus neue Fläche.
Baseline: 4790 passed, 41 skipped (Werkstatt, Python 3.13.5, 151 s).

## Vorgehen

1. Baseline + Live-Op (`code_search op=overview`) — Werkzeug antwortet, kein Cache-Artefakt.
2. **Diff-first**: `git diff v0.6.101..HEAD` gegen die Befundliste der Runde 38,
   jede geänderte Funktion im Frischprozess gemessen → `bughunt-runde39-diff.md`.
3. Drei parallele Tiefen-Lanes (Schreibpfade, Verträge/Fehlerkanäle, Query-Fläche).
4. **Jeder P2 im Hauptprozess nachgestellt** → `bughunt-runde39-proben.md`.
5. Triage in den Store (40 Einträge, `total_findings` nach jedem Write geprüft).

## Ergebnis

| Klasse | Zahl |
|---|---|
| P1 | 0 |
| P2 | 21, davon 19 von mir nachgestellt, 2 per Code + Lane-Live-Beleg |
| P3 | 17 |
| INFO | 2 |
| Regressionen aus R38 | **0** |

Die R38-Fixes halten alle: TS/JS-`class_heritage`, Python-Qualifizierbasis,
`line_guard` an der Registrierung, `action`-Status, ast-grep-Backups (auch bei
relativem Pfad), Fehlerursache im Payload.

## Die drei Muster hinter den Befunden

**1. Eine Fehlerklasse wird punktuell gefixt, nicht systematisch.**
R38 hat die tote TS-`class_heritage`-Query in `type_hierarchy` repariert. Dieselbe
Klasse steckt weiter in `search_by_error` (2×), `_import_graph` (Rust 1×, Java 1×),
`search_extractor` (Feldname `attr`, fehlender `tsx`-Key) und als Leiche in
`code_tools.py`. Ein Smoke-Test, der **jedes** Query-Literal im Repo gegen seine
installierte Grammatik kompiliert (83 Literale, 76 ok, 7 unmöglich), hätte alle
sieben beim ersten Lauf gezeigt. Er existiert nicht — das ist der wichtigste
fehlende Gate.

**2. Der WorkspaceEdit-Apply-Pfad existiert zweimal.**
`lsp/extra/actions.py:_apply_workspace_edit` und `lsp/bridge/server.py:_apply_edits_by_file`
sind funktionale Duplikate. Der BOM-Abzug aus R10-5 wurde nur in `server.py`
nachgezogen; `actions.py` schreibt doppeltes BOM. Auch das Verwerfen von
`create`/`rename`/`delete` und das fehlende `unquote` stehen in beiden Kopien —
ein Fix in einer Kopie lässt die andere alt.

**3. Schreibweite und Statuszeilen sind Selbstauskunft.**
`code_batch_refactor(path=<Datei>)` meldet `files_changed: 3` und meint es ernst —
es hat drei Dateien geändert, obwohl eine angefragt war. `documentChanges` mit
`rename` liefert `status: []` und `applied: False`, obwohl nichts passierte.
`backups_created` fehlt im Fehlerzweig, obwohl Sicherungen auf der Platte liegen.
Die Tests prüfen den Aufruf, nicht den Umfang: der R38-Test für die ast-grep-Backups
legt eine Datei in ein eigenes Verzeichnis und sieht deshalb nicht, dass
Geschwisterdateien mitgeschrieben werden.

## Reihenfolge für die Fixwelle (Vorschlag)

1. **P2-01** (Schreibweite) — höchster Schaden nach aussen, Fix klein (Preview auf
   `Path == target` filtern, Apply auf die Datei beschränken).
2. **P2-07 / P2-03 / P2-05 / P2-04** (Symlink-Zerstörung, BOM, URI-Dekodierung,
   Resource-Ops) — alle vier sitzen in den zwei Apply-Pfaden; erst die Duplikate
   zusammenführen, dann einmal fixen.
3. **Query-Smoke-Gate** bauen (siehe Lehre 1), dann **P2-08 … P2-18** in einem Zug —
   die Fixtures aus `probe05`/`probe06` taugen als Testgrundlage.
4. **P2-02 / P2-06 / P2-19 / P2-20 / P2-21** — Statuskanäle und Fehlertexte.
5. **P3** in der üblichen Reihenfolge; P3-16 (stale Duplikat) vor P2-13/14, damit
   ein Fix nicht am toten Code landet.

## Offene Punkte / Grenzen

- Kein echter LSP-Server im Loop: die WorkspaceEdit-Inhalte stammen aus Stubs, die
  pylsp/pyright-Formate nachbilden. `workspace/applyEdit`-Ablehnung nur per Code.
- P2-19 (`type_hierarchy`-Meldungen) und P2-20 (Path-not-found-Familie) stehen auf
  Code-Lesen + Lane-Live-Beleg: die LSP-Registrierung ist im nackten Frischprozess
  nicht ladbar (`register()` → `ModuleNotFoundError: hermes_yaml`).
- F13 (Budget) nur mit leerem `.py`-Füllmaterial gemessen, nicht mit echten Lastdateien.

## Artefakte

- `references/bughunt-runde39-diff.md` — Diff-Audit der R38-Fixes
- `references/bughunt-runde39-findings.md` — 40 Befunde, konsolidiert
- `references/bughunt-runde39-proben.md` — Gegenproben mit Rohwerten
- Scratch: `~/.hermes/cache/scratch/r39/` (laneA/B/C.md, probe01–probe06)

## Fixwelle (0.6.103)

Alle 40 Befunde sind umgesetzt; Reihenfolge wie oben vorgeschlagen.

| Block | Befunde | Tests |
|---|---|---|
| Schreibpfade | P2-01, P2-07, P2-06, P2-02, P3-05, P3-06, P3-01 | `-k single_file`, `fifo`, `backup_report`, `p3` |
| LSP-Apply | P2-03, P2-04, P2-05, P3-02, P3-03, P3-04 | `-k bom`, `resource_op`, `uri`, `p3` |
| Queries | P2-08…P2-12, P3-14, P3-15, P3-16, P3-17 + Smoke-Gate | `test_query_smoke.py`, `-k query` |
| Type Hierarchy | P2-13…P2-18 | `-k hierarchy` |
| Status/Fehler | P2-19, P2-20, P2-21, P3-07…P3-13 | `-k path_error`, `direction`, `p3` |

**Zwei Abweichungen von der Planung:**

1. **P2-13 (Typargumente bei `extends`)** brauchte kein eigenes Pattern: die
   TypeScript-Grammatik haengt `type_arguments` als Geschwister hinter den
   `identifier`, nicht als `generic_type` in `extends_clause`. Ein
   `generic_type`-Pattern dort ist „Impossible pattern" — das Query-Smoke-Gate
   hat es sofort gezeigt. Fuer `implements` und `interface extends` ist
   `generic_type` dagegen korrekt.
2. **P3-17** wurde beim Bau des Gates zu einem echten P2: `_FALLBACK_QUERY` in
   `tools/unused.py` mischte `function_definition` (Python) und
   `function_declaration` (JS) in EINER Query. In keiner Grammatik kompilierbar,
   der `except` schwieg. Jetzt eine Query je Sprache.

**Wirkung des Smoke-Gates:** beim ersten Lauf drei zusaetzliche tote Queries
gefunden (`duplicates_extractor` TS/TSX, `unused._FALLBACK_QUERY`,
`unused._FALLBACK_QUERY`-Java). Ohne den Test waeren sie in Runde 40 als neue
Befunde aufgetaucht.

**Nicht umgesetzt:** P3-09 (`_LINE_ZERO_OK` toter Code) — bleibt als
dokumentierte Ausnahme, weil `code_git_blame` `line` nicht als Pflichtfeld
fuehrt. Ein Entfernen der Konstante aendert kein Verhalten, verliert aber die
Begruendung im Quelltext.
