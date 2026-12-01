# code_intel — Bughunt Runde 9: Abschluss

**Datum:** 2026-12-01 · **Session:** `8ca82eeb-078` (**geschlossen**) · **Scope:** comprehensive
**Projekt:** `/home/jo/.hermes/plugins/code_intel`

## Zahlen

| Größe | Wert |
|---|---|
| Findings in der Session | 83 |
| davon `false_positive` | 72 (64 aus dem Pattern-Scan über `tests/`) |
| davon `fixed` | 11 |
| Version bei Hunt-Beginn | 0.6.54 |
| Version bei Abschluss | 0.6.59 |
| Testsuite Anfang → Ende | 3835 → 3944 passed (+109), 41 skipped, 4 xfailed |

Vollständiger Finding-Dump (100 KB JSON→Markdown):
`/home/jo/.hermes/plugin-data/agentiker-scout/bughunt/exports/code_intel-runde9.md`

Einzelreports:
`bughunt-runde9.md` (Sammelreport), `-a-regression.md`, `-b-schreibpfade.md`,
`-c-vertraege.md`, `-d-proben.md`, `-roadmap.md`, `-welle1-abschluss.md`,
`-welle2-abschluss.md`.

## Was gefixt ist (4 Wellen, 4 Commits)

| Release | Commit | Inhalt |
|---|---|---|
| 0.6.56 | `9e72ba0` | Welle 1 — sechs P1: Cap zerstörte Nutzlast, `direction`-Enum, stille Schreiber (Symlink/Emoji/Latin-1), `health_check`/`version_check` stumm, Coverage-Gate wirkungslos |
| 0.6.57 | `908eda3` | Welle 2 — Verträge: `_ensure_status` in jeder Antwort, `max_results`/`limit` mit einer Semantik (0 = unbegrenzt), `op=batch` durch `cap_output`, Fallback-Scan = Apply, `write_source` atomar, LSP-Reap, Hook fail-closed, Grep-Guard |
| 0.6.58 | `7b440c5` | Welle 3 — LSP-Fehlschlag-Journal (`timeout`/`died`), `is_alive`/`shutdown` nicht mehr unter dem Pool-Lock, leere Datei = 0 Zeilen, Syntaxfehler mit `syntax_errors` |
| 0.6.59 | `3dc5354` | Welle 4 — `ignored_fields`, `status: partial` statt `ok` bei Teilausfall, `is_too_large` in `symbols.py`/`complexity.py`, Schema-Budget/Token-Gate fail-closed, toter Hook entfernt |

Jeder Fix hat einen Regressionstest, der ohne ihn rot ist (Aussage der Welle-Abschlüsse,
nicht in dieser Runde gegengeprüft).

## Bewusst offen geblieben (Eingang für Runde 10)

Diese Punkte stehen im Sammelreport, tauchen aber in keinem der vier Wellen-Commits auf:

- **R9-04** — `unused_finder` auf einem nicht existierenden Pfad liefert
  `total_unused: 0`, `files: []` (Tippfehler im Pfad = „Projekt ist sauber").
- **R9B-02** — CRLF-Dateien werden beim Schreiben komplett auf LF normalisiert.
- **R9B-03-Rest** — Latin-1-Transkodierung: Fix in Welle 1 gemeldet, Gegenprobe fehlt.
- **R9C-10/R9C-15** — `code_duplicates`-Zeitbudget, `call_hierarchy`-JSON-Envelope.
- **R9A-11/R9A-13** — `count` nach Kappung, Formatierungsverlust bei kleinen Dicts.
- **R8-31/32/38** — 4 `xfail`-Tests, Concurrency-Tautologie, widersprüchliche
  Testzahlen in README/SKILL (Welle 4 hat nur README/SKILL-Zahlen angefasst).
- **Pattern-Scan** — scannt weiterhin `tests/` mit; 64 der 71 Treffer sind Fixtures.
  `SCOUT_SCAN_EXCLUDES` ist nicht gesetzt.

Ob diese Punkte wirklich offen sind, entscheidet Runde 10 **am Code**, nicht am CHANGELOG
(Track D).

## Methodik-Lehren aus dieser Runde

1. **Live-Aufrufe über den Tool-Dispatcher beweisen nichts über den Repo-Stand.** Der
   Gateway hält importierte Plugin-Module im Cache; R9-02 wurde gegen Code von vor dem
   Fix als P1 gemeldet. Prüfanker ist entweder eine Signatur/Zeilenzahl, die sich mit dem
   Fix ändert, oder der Frischprozess-Harness.
2. **Subagenten-Urteile sind Hypothesen.** Track A hat einen reproduzierbaren P1 als
   „widerlegt" gemeldet (Ein-Datei-Verzeichnis statt Mehrdatei-Verzeichnis).
3. **Der Pattern-Scan liefert seit vier Runden 0 echte Treffer.** Wertvoll waren
   Parameter-Wirkungs-Analyse und Live-Proben auf Grenzfällen.
