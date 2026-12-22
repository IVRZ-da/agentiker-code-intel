# ADR: Legacy-Einzelmodus (Entscheidung 2026-12-22, Release 0.6.162)

Status: accepted · Kontext: 0.6.157 Namespace-Dispatcher, 0.6.162 Ops-Diaet + Eager-Kern

## Kontext

- Bis 0.6.156 lag jedes Feature als eigenes Tool im Tool-Set (ueber 70 Einzeltool-Namen:
  `code_symbols`, `code_capsule`, `code_search`, `code_blast_radius`, ...). Das Schema kostete
  6.588 Token, davon 870 eager — der Grossteil davon für selten genutzte Ops (Adoptionsanalyse
  2026-12-22: 49 von 72 Ops in 30 d genutzt, 23 nie).
- 0.6.157 fuehrte 7 `code_*`-Dispatcher (+ `bughunt` = 8 Dispatcher-Tools) ein: ein Schema pro
  Gruppe mit `op`-Enum. Gemessene Wirkung: Schema 6.588 → 5.277 Token (Ops-Diaet, t2),
  Eager-Kern `code_search` + `code_lsp`: eager 786 → 1.326 Token (t3); gesamt nach `find`
  (t5) und `repo_map` (t8) 5.447 Token.
- Die alten Einzel-Tools existieren im Code weiter (Facade `_legacy_facade.py`, Profile,
  hunderte Tests). Sie sind nicht mehr Teil der Dispatcher-Schemas; die 7 reinen
  Editor-LSP-Ops (`inlay_hints`, `inline_values`, `selection_range`, `code_lens`,
  `linked_editing`, `document_links`, `folding_range`) wurden in t2 komplett aus den
  Schemas entfernt und sind ausschliesslich ueber den Legacy-Pfad erreichbar.

## Entscheidung

Der **Legacy-Einzelmodus bleibt als Kompatibilitaets-Fassade erhalten, wird aber nicht
mehr beworben.**

1. Dispatcher sind das Primaer-Interface (Steering, README, Skills, Tool-Schemas).
2. Legacy-Einzeltool-Namen bleiben funktional erreichbar (Handler + Profile `all`/`core`/
   `search`/`edit`/`lsp`, 74 Eintraege) — kein Bruch fuer bestehende Tests, Profile oder
   Rollback auf 0.6.161.
3. Doku benennt den Legacy-Modus explizit als deprecated (README-Abschnitt „Dispatcher-Modell
   und Legacy-Einzelmodus", `skills/SKILL.md` Hinweis auf `op=advanced subop=<op>`).
4. Kein neues Feature wird mehr als Einzeltool ergaenzt; neue Ops kommen nur in einen
   Dispatcher (`find` in `code_search`, `repo_map` in `code_meta`).

## Konsequenzen

- Positiv: Schema-Budget bleibt klein (5.447 Token gesamt, eager 1.326); Agenten sehen nur
  8 Tools statt 70; Rollback und Legacy-Tests bleiben moeglich; Ops-Diaet ist umkehrbar.
- Negativ: Zwei Pfade im Code (Dispatcher + Legacy-Facade), Doku muss den Unterschied
  erklaeren; Advanced-Ops sind ueber `op="advanced", subop="<op>"` einen Schritt laenger
  (dafuer bleibt das Enum klein).
- Offen: Abkuendigung der Legacy-Facade fruehestens mit 0.7.0 (eigener Task, Migration
  der Profile und Tests); bis dahin kein Deprecation-Warning-Spam in Tool-Antworten.

## Verworfene Alternativen

- **Legacy sofort loeschen:** bricht Profile, Legacy-Tests und jeden Rollback auf 0.6.161;
  Aufwand weit ueber dem Nutzen (Tokeneffekt bereits durch Schema-Entfernung erreicht).
- **Legacy zusaetzlich eager listen:** kostet ~5.000+ Schema-Token und widerspricht dem
  Eager-Experiment (nur 2 Tools eager).
- **Einzeltool-Namen als Alias im Dispatcher-Schema:** blaeht das `op`-Enum auf und
  verwischt das Modell; `op=advanced subop=...` ist der einzige bewusste Zugeständnis-Pfad.
- **Legacy komplett stillschweigend behalten (ohne Doku):** Agenten und Menschen finden
  die 7 Editor-Ops sonst nicht mehr; deshalb dieser ADR + README-Hinweis.

## Belege

- `references/ops-diaet-2026-12.md` (Nutzungsmatrix, 72 → 65 Schema-Ops, 7 Editor-Ops raus)
- `references/eager-experiment-2026-12.md` (A/B-Regel fuer `code_lsp` eager)
- `references/adoption-nachmessung-2026-12-22.md` (Nutzung, Guard-Volumen, Fehlerbilder)
- `references/benchmark-2026-12.md` (24 Fragen: 73,9 % Token-Ersparnis, Erfolgsquote 100 % vs. 79,2 %)
- `tests/test_namespaces.py`, `tests/test_eager_mark.py`, `tests/test_op_meta.py`,
  `tests/test_tool_profiles.py` (Schema/Profile-Vertraege)
