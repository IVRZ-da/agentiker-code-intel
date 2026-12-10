# Bughunt Runde 41 — code_intel 0.6.104

Datum: 2026-12-09 · Hunt-Session `e61328e5-3db` (scope quick) · Plan `code-intel-bughunt-r41`
Repo `/home/jo/dev/plugins/code_intel` · HEAD `b06d491` · Arbeitsbaum sauber
Artefakte: `-offen.md` (R40-Nachmessung), `-diff.md` (Fixwellen-Audit), Lane-Berichte unter
`/home/jo/.hermes/cache/scratch/r41/` (`laneA.md`, `laneB.md`, `laneC.md`, `verifiziert.md`, `preflight.md`).

## Ausgangslage

Baseline **4847 passed, 40 skipped, 0 failed** (161 s) — die Suite ist grün, `v0.6.104` ist
getaggt. Op-Screening aller 70 Ops: **69 ok**, ein „error" (`code_graph.dependency_graph`,
Artefakt der Testmatrix: `direction="both"` ist schema-fremd) und ein semantischer Hinweis
(`type_hierarchy` sendet `character: null`).

## Ergebnis

| Klasse | Zahl | davon im Store einzeln |
|---|---|---|
| P1 | 6 | 6 |
| P2 | 12 | 12 |
| P3 | 17 | 3 Sammel-Einträge |

Store: 21 Findings (`bug_hunt_list`), jede P1 im Hauptprozess nachgestellt.

## Die drei Linien

**1. `code_refactor` ist die schwächste Schreib-Op (4 der 6 P1).**
Der Zweig hat als einziger keinen Symlink-Guard (`resolve()` statt `reject_symlink_target`),
schreibt das auf 300 Zeichen gekürzte Anzeigefeld (`tools/pattern.py:96`) und kennt keinen
Teilausfall: ein `KeyError: 'path'` oder ein `PermissionError` bricht den Lauf ab, nachdem
bereits Dateien geschrieben wurden — der Aufrufer sieht nur eine Exception.
Messung: 348 → 314 B mit `SyntaxError` und `status: ok`; Symlink-Ziel außerhalb des Baums
geändert; `a.py` geschrieben, dann `KeyError`.

**2. `$1`-Templates und `unused_finder` sind stille Nullen.**
`code_batch_refactor` findet im Fallback 2 Treffer im Dry-Run und 0 im Apply (`status: ok`);
der ast-grep-Zweig schreibt `bar()` statt `bar(1)` — das Argument verschwindet.
`unused_finder` liefert für go/rust/java **und** ts/tsx/js `0` bei `status: ok`; nur Python
zählt. Beides ist ein Vertragsproblem: „nichts gefunden" war nie belegt.

**3. Die R40-Diagnose war an vier Stellen veraltet.**
C01, C02, C03, C04 sind in 0.6.104 **behoben** (gemessen mit eigenen Fixtures) — sie stehen
im R40-Bericht als offen, der CHANGELOG nennt sie nicht. A7 ebenfalls behoben. Von 18
nachgemessenen R40-Fällen sind 5 behoben, 1 teilweise (A9) und 12 offen; A3 und A4 wurden
von P2 auf P1 eskaliert (Begründung in `-offen.md`).

## Die sechs P1 (alle im Hauptprozess verifiziert)

| ID | Kern | Ort |
|---|---|---|
| P1-01 | 300-Zeichen-Cap wird geschrieben → Datei parst nicht mehr, `status: ok` | `tools/pattern.py:96` |
| P1-02 | Symlink wird aufgelöst → Schreiben außerhalb des Baums | `tools/refactor_extractor.py:189` |
| P1-03 | `KeyError: 'path'` nach Teilschreibvorgang, keine Partial-Angabe | `tools/refactor_extractor.py:149` |
| P1-04 | `PermissionError` nach Teilschreibvorgang, Docstring sagt „never raises" | `tools/refactor_extractor.py:37` |
| P1-05 | `$1`-Rewrite: Fallback wirkungslos, ast-grep verliert das Argument | `tools/batch.py:545` |
| P1-06 | `unused_finder` strukturell 0 für alle Nicht-Python-Sprachen | `tools/unused.py:41-74` |

## P2 im Überblick

Schreibpfade: PEP-263-Cookie ignoriert (Mojibake), BOM-Datei verweigert Einschub (indent 3),
Methoden-Rumpf nur doppelt eingerückt möglich, CRLF gemischt, Encode-Fehler als `status: ok`.
LSP: leeres Pull-Ergebnis erfindet Diagnosen, `tsx`/`jsx` fallen durch alle Zweige, ~40
Request-URIs unkodiert, `code_action` mit `status: ok` + `partial: true`, `create` ohne
`newUri` landet in CWD. Struktur: `workspace/symbol`-URIs nicht dekodiert (R40-B01 Teilfix),
Subtypes-Suche nur im Basisverzeichnis.

## Fixwellen-Vorschlag

1. **Welle 1 (P1, `code_refactor`)**: `replacement` ungekürzt schreiben, `replacement_preview`
   für die Anzeige; `reject_symlink_target` wie in den Geschwister-Ops; Verzeichnis-Lauf in
   `status: partial` + `error_details[{path,error}]` wie `batch` (R40-A1-Muster); `read_source`
   in den `try`. Das sind vier Änderungen in zwei Dateien und heben P1-01..04 gemeinsam.
2. **Welle 2 (P1, Sprache)**: `$1`-Template-Vertrag ehrlich machen (Fallback ablehnen oder
   implementieren; ast-grep auf `$A`-Syntax normalisieren) und `unused_finder` den Sprach-Key
   durchreichen (R40-A4-Diagnose), sonst `status: unsupported` statt `0`.
3. **Welle 3 (P2)**: ein `path_to_uri()`/Dekoder für beide Richtungen, Sprach-Normalisierer
   für `tsx`/`jsx`, Pull-Sentinel, Offsets, Deckel mit `truncated`.
4. **Welle 4 (P3 + Testhärtung)**: die Sammeleinträge, dazu der R40-Bericht als Korrektur
   (zwei Zeilen) und die weichen Tests (C10 `pytest.skip`, Query-Gate `checked >= 30`).

## Nicht geprüft / offen geblieben

- R41-B3, F4–F12 (Lane B) teils per Code-Inspektion bzw. Fake-Bridge; im Bericht dort als
  „nicht im Betrieb belegt" markiert.
- Die echten LSP-Server-Startpfade (neue Prozesse) wurden nicht angefasst — der Health-Check
  killt seit 0.6.104 nur die eigene Prozessgruppe, die drei Lanes haben das nicht widerlegt.
- Die R40-P3-Reste (B03, B06, B07, B09, C10) sind weiter offen und hier nur referenziert.

## Umgesetzt (Stand 2026-12-10)

- **0.6.105** (`55fd4d2`, Tag `v0.6.105`): Welle 1 = P1-01..04, sechs
  Regressionstests, Gegenprobe 5/6 rot auf dem Stand davor.
- **0.6.106** (`cab0d7b`, Tag `v0.6.106`): Welle 2 = P1-05/P1-06, zehn Tests,
  Gegenprobe 5/10 rot. Dabei zwei zusätzliche Ursachen gefunden, die im
  Rundenbericht noch nicht standen: `import { foo } from './foo'` zählte den
  Namen über den Modulpfad als Referenz (jeder TS-Import galt damit als
  benutzt), und `_SKIP_IMPORT_NAMES` (List/Set/Dict) wirkte sprachunabhängig
  und schluckte `import java.util.List`.
- Beide Stände sind deployt und live geprüft (`code_edit op=refactor` liefert
  `replacement_preview`; `$1`+Codefragment wird abgelehnt;
  `code_review op=unused_finder` findet `fmt` in einer Go-Datei).
- Offen bleiben Welle 3 (URIs, tsx/jsx-Normalisierung, Pull-Sentinel) und
  Welle 4 (P3-Sammeleinträge)
- **0.6.107** (`6ae756f`, Tag `v0.6.107`): Welle 3 = `path_to_uri()` an einer
  Stelle (36 Bau-Stellen), `uri_to_path()` als einziger Dekoder (localhost,
  Laufwerk, Roundtrip), `lsp/langs.py` mit `is_tsjs()`, Pull-Sentinel
  (`{"items": []}` ist eine Antwort), Diagnose-Deckel meldet `truncated`.
  29 neue Tests; vier Bestandstests auf die Tupel-Signatur gezogen.
- **0.6.108** (`f638080`, Tag `v0.6.108`): Welle 4 = die elf offenen P2/P3.
  Write-Pfad (PEP-263, BOM, flacher Rumpf, CRLF, Encode=error), LSP
  (`resolve_character` 1-basiert, Unused-Wortgrenze, rg-Windows-Pfade,
  Type-Definition-Zeile, Timeout-Meldung, Circuit-Reset, include_declaration,
  partial-Status, create ohne newUri), Analyse (leerer Rewrite abgelehnt,
  Subtypes-Kurzname, anonyme export-default-Klasse). 26 neue Tests, drei
  Bestandstests bewusst umgedreht, Vorher/Nachher auf `v0.6.107` gemessen.
- Nach Welle 4 bleiben nur: A11 (migration-Dateipfad), A12
  (insert_after-Leerzeile), C07-Scanwurzel (`target.parent` statt
  Projektwurzel) und D02 (toter Fallback-Query, nicht reproduziert). Die drei
  Sammel-Findings stehen im Store auf `in_progress`.
- **0.6.109** (`a7d44e6`, Tag `v0.6.109`): Restpunkte. `code_migration` lehnt
  einen Dateipfad ab (vorher stiller Null-Lauf), `code_insert_after` setzt die
  Naht (eine Leerzeile vor Inhalt, genau ein Umbruch am Dateiende), der
  sprachgemischte Fallback-Query in `_setup_query` ist entfernt, und der
  `type_hierarchy`-Payload fuehrt die aufgeloeste Spalte. Zehn neue Tests in
  `tests/test_r41_rest.py`, Repro in `scratch/r41/rest_repro.md`.
- **Widerlegt:** die C07-Scanwurzel-Behauptung. `rglob` laeuft rekursiv ab
  `target.parent`; eine Probe mit Basis in `src/` und Sub in `src/deep/` findet
  den Sub. Kein Code geaendert.
- Damit ist R41 vollstaendig abgearbeitet (21 Befunde, alle `fixed`).
