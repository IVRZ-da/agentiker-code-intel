# Nutzungsanalyse code_intel — 2026-12-30 (P1/P2)

Basis: 30 Tage Hermes-Nutzungslog (`code_intel_adoption.py`), Stichdatum 30.12.2026.
Ziel: Anteil code-naher Arbeit mit code_intel (Ziel 25 %) und weniger Reibung
(Guard-Falschpositive, Ersatz-Payloads, Blocktexte, Truncation, Fehlleitung).

## Kennzahlen der 30d-Analyse

| Kennzahl | Wert |
|---|---|
| `code_*`-Calls gesamt | 3.289 = 3,3 % aller Tool-Calls |
| Selbstbezug (Selbstanalyse von code_intel) | 78 % der code_*-Calls |
| Code-nahe Quote | 11 % (Ziel 25 %) |
| Guard-Blocks gesamt | 2.255 |
| Terminal-Blocks (davon Falschpositive) | 1.658 ← 422 FP (25,5 %) = Klassen A 304, B 61, E 25, D 23, C 9 |
| `read_file`-Blocks mit offset/limit | 77 (Text sagte „immer erlaubt“, Policy blockte) |
| grep-Guard Block-Payload-Quote | 48/1.055 = 4,5 % |
| Shell-Read Block-Payload-Quote | 83/788 = 10,5 % |
| Bezeichner-Block Payload-Quote (Referenz) | 89,5 % |
| Blockmeldungen | 2.568 Meldungen = 4,8 Mio Zeichen (~1,2 Mio Tok), Ø ~1.870 Zeichen |
| symbols/overview partial | 284 von 582 |
| durchschnittliche Tok je Erfolg | overview 3.464, symbols 2.162, search 492 |
| ungültige Dispatcher-ops | 33 Calls / 30d (1,0 %), 8× op `-` |
| Query-Fehler | 168, davon 56 = 33 % „Invalid tree-sitter query“ |
| Tool-Schema-Größe | 6.828 Tok |

## P1/P2-Maßnahmen (umgesetzt, Stand 30.12.2026)

1. **Guard-Falschpositive Terminal** (t1, `hooks.py`/`policy.py`): Interpreter-/pytest-Ausgabe in `head`/`tail`
   nicht mehr als Shell-Read blocken; Heredoc-Body vor Loop-Erkennung strippen; `git | grep` und
   Interpreter-Ausgabe `| grep` freigeben; `find -name '*.py'` ohne xargs-Read freigeben.
   Messbezug: 422/1.658 FP (A 304, B 61, E 25, D 23, C 9). Tests: `tests/test_guard_false_positives.py`.
2. **Ersatz-Payload bei grep/Shell-Read** (t2): grep-Block mit Bezeichner+Pfad führt `code_search`
   inline aus (gecappt ~1.800 Zeichen, `_REPLACEMENT_CACHE`, `usage.record_guard_served`) und hängt die
   Trefferliste an; Shell-Read-Pfadauflösung robuster (Segment-Pfad, session_cwd, Quotes).
   Messbezug: grep 4,5 %, Shell-Read 10,5 % → Ziel Niveau Bezeichner 89,5 %. Tests:
   `tests/test_guard_grep_payload.py`, `tests/test_guard_terminal_payload.py`.
3. **Blocktexte kürzen** (t3): Ursache-Zeile + der EINE konkrete Aufruf statt 4-Zeilen-Menükarte
   (Menükarte nur ohne ableitbaren Aufruf). Messbezug: Ø 1.870 → Ziel ≤ 900 Zeichen bei gleicher
   Konkretheit (2.568 Meldungen / 4,8 Mio Zeichen). Tests in Guard-/Policy-Suiten.
4. **Nudge-Filter** (t4): zählt nur Source-Pfade (read_file/search_files auf .md/.json/Pläne nicht;
   terminal-grep nur Source); `write_file` auf NEU angelegte Dateien bekommt keinen
   `code_edit replace_body`-Hinweis; pending nach `code_*`-Call verworfen; max. 3 Nudges/Session.
   Messbezug: 4 Fehlnudges in einer Session (Scratch-.py). Tests: `tests/test_nudge_filter.py`,
   `tests/test_nudge_hint.py`, `tests/test_p2_nudge.py`.
5. **read_file-Bereichsanfragen** (t5): read_file mit offset/limit auf Source wird durchgelassen
   (Ticket wie bisher bzw. automatisch über Inline-overview); nur Ganzdatei-Dumps bleiben
   policy-ersetzt. Messbezug: 77 Blocks/30d mit offset/limit. Tests: `tests/test_policy_range_read.py`,
   `tests/test_policy_middleware.py`.
6. **symbols/overview-Truncation** (t6, `_limits.py`, `tools/symbols*.py`, `tools/overview.py`):
   `op=symbols` respektiert `max_results` (vorher harte 24-Grenze); Kompaktmodus mit Dicts
   `name/line/kind/end_line` (ohne variable/end_line), Budget 4.400 serialisierte Zeichen, Rest-Hinweis
   mit `pattern=<substr>/kind=<kind>`; `overview` kompakt (Variablen nicht einzeln), `depth`-Hinweis,
   Syntax-Warnung bleibt erhalten; `status=ok` wie im Normalpfad. Messbezug: 284/582 partial,
   overview 3.464 / symbols 2.162 vs search 492 Tok. Tests: `tests/test_compact_truncation.py`,
   `tests/test_symbols.py`, `tests/test_code_overview.py`.
7. **Falsch-Dispatcher-Ops umleiten** (t7, `namespaces.py`): exakter Treffer in genau einer anderen
   Gruppe leitet automatisch um (z. B. `code_search op=references → code_lsp`,
   `op=unused_finder → code_review`, `op=diagnostics → code_lsp`, `code_meta op=stats → bughunt`,
   `code_lsp op=rename → code_edit`), note „op gehoert zu … — dort ausgefuehrt“; Suffix-Alias in
   derselben Gruppe (`blame → git_blame`); Mehrbesitzer-ops nennen Kandidatengruppen; fehlende op
   (`""`/`-`) fällt auf Default `code_search: search` zurück; Host-Kontext/Pfadauflösung, Nutzer-
   `session_id`-Alias und op-eigenes Format bleiben erhalten. Messbezug: 33 ungültige ops (1,0 %),
   8× `-`. Tests: `tests/test_cross_dispatcher_ops.py`, `tests/test_namespaces.py`.
8. **Query-Syntaxfehler mit Hinweis** (t8, `tools/search_extractor.py`): Query wird vor dem Parsen
   kompiliert (einmalig); bei Syntaxfehler `query_error` mit Zeile/Spalte (1-basiert + row/column
   0-basiert), gültiger Beispiel-Query der Datei-Sprache (tsx→typescript) und „Fuer Symbolnamen:
   op=symbols/search“; Text-Fallback (status ok, `tree_sitter_error`) und Fehlerzweig (Whitespace/
   leer, Preset-Fehler) angereichert, Hints werden gemergt; leeres Verzeichnis validiert vorab.
   Messbezug: 56 von 168 Fehlern = 33 % „Invalid tree-sitter query“. Tests:
   `tests/test_query_syntax_hint.py`, `tests/test_query_smoke.py`, `tests/test_search_op_fallback.py`.
9. **Index-Abgleich Adoption-Report** (t9, `~/.hermes/scripts/code_intel_adoption.py`): Store zählt
   distinct Dateipfade je Projekt (`store_files`/`store_projects`), Status-`files_total` wird gegen
   dieselben indexierten Projekte verglichen (`status_compare_files`, 1.620 = 1.620 statt 1.620 vs.
   2.331 Knoten), neue Warnung „Statusdatei veraltet“ bei Alter > 48 h; REPOS-Liste um
   `dev/fts5_memory` und `dev/delegation_profile_router` ergänzt (ivory-green-poc, agentic-shop,
   shop.agentiker.de, unitos-planer, Plugins bereits enthalten). Tests: `tests/test_scripts_gates.py`
   + CLI-Check `--last 1 --json`.

## Offene Punkte / Restpunkte

- t11: Release 0.6.171 (VERSION/plugin.yaml/pyproject/CHANGELOG, README regenerieren, SKILL.md-Guard-Regeln).
- t12: Deploy + Smoke 0.6.171 (Gateway-Neustart durch Johannes von außen; Smoke-Liste in
  `references/nutzungsanalyse-2026-12-30.md` / t12-Task; Live-VERSION, classify_terminal_command,
  grep-Payload, Blocktext knapp, Nudge fehlt).
- t13: 14d-Nachmessung und Verdict.

## Deploy + Smoke 0.6.171 (t12)

- Commit `53e901e` (release 0.6.171), alle 16 Pre-Commit-Checks gruen (372 Tests + 7.616 Release-Suite,
  Coverage 91 %, Schema 8 Tools / 27.313 Zeichen ≈ 6.828 Tokens).
- `plugin-deploy code_intel`: 0.6.170 → 0.6.171, `swapped in`, reloaded 69 Plugins/3 Adapter,
  8 Tools erreichbar; Live-VERSION `0.6.171` (Live-Dir `~/.hermes/plugins/code_intel`).
- Smoke (gegen Live-Dateien in frischem Prozess):
  - `classify_terminal_command('python3 skript.py | tail -5') == allow` ✓
  - `classify_terminal_command('git log | grep x') == allow` ✓
  - grep-Block-Payload inline: `_grep_hit_payload('grep -rn classify_terminal_command hooks.py')`
    liefert Trefferliste (267 Zeichen, Treffer `1961: def classify_terminal_command`) ✓
  - Nudge: `_is_code_losing_call('read_file', 'x.md') == False` (Markdown zaehlt nicht) ✓
  - Blocktext knapp / Nudge nach `write_file` neuer Datei: durch Pre-Commit-Tests
    `test_guard_*`/`test_nudge_*` abgedeckt (372 passed) ✓
- Gateway: `systemctl --user is-active hermes-gateway` = active (ActiveEnterTimestamp 15:21:39,
  vor Deploy). **Offen:** Neustart durch Johannes von aussen (Gateway-Lebenszyklus ausserhalb der
  Gateway-Session), damit der laufende Prozess die neuen Handler-/Hook-Module und Tool-Schemata
  laedt; bis dahin laufen im laufenden Prozess noch die alten Module (0.6.170), die Live-Dateien
  sind 0.6.171.

## Wiedervorlage

Wiedervorlage: **2027-01-13** — 14d-Nachmessung mit `code_intel_adoption.py --last 14` und `--json`
(code_*-Quote, code-nahe Quote vs. Ziel 25 %, guard_served, Blockarten, FP-Quote, symbols/overview
partial, ops_invalid). Bericht: `references/nutzungsanalyse-nachmessung-2027-01-13.md` mit
`Verdict:` (P1/P2 wirksam ja/nein, Liste offener Restpunkte). Verweis: Task t13.
