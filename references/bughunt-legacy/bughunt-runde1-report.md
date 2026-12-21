# scout — Bug-Hunt Runde 1 (v0.6.13)

**Datum:** 2026-12-02 · **Session:** `6614cf08-dd7` · **Projekt:** `~/.hermes/plugins/scout`
**Umfang:** 20.891 Zeilen Produktivcode, 99 Dateien, 2859 Tests (2817 grün, 42 skipped)
**Vorgehen:** Diff-first (v0.6.12→v0.6.13) → Pattern-Scan → 10 Live-Proben der drei Dispatcher →
drei Tiefenanalysen (Store, Schema, Scan) → unabhängige Reproduktion aller P1.

## Ergebnis

| Severity | Anzahl | davon bestätigt |
|---|---|---|
| P0 | 1 | 0 (False Positive) |
| P1 | 8 | 8 |
| P2 | 4 | 4 |
| P3 | 2 | 2 |
| **gesamt** | **15** | **14 + 3 FP triagiert** |

Die drei Scan-Treffer (C022 Merge-Marker, S024 md5, S022 Path) sind als False
Positive triagiert — der Scanner findet auf seinem eigenen Repo erwartungsgemäß
Selbstbezüge. Die Tiefenanalysen haben darüber hinaus 75 Einzelbefunde
dokumentiert (`runde1-a-store.md` 22, `runde1-b-schema.md` 33,
`runde1-c-scan.md` 20); die 15 hier sind die konsolidierten, unabhängig
reproduzierten.

## Das Muster dieser Runde

Alle sieben P1 haben dieselbe Form: **der Aufrufer bekommt „ok" oder „Keine
Treffer", während der eigentliche Vorgang nicht stattfindet.**

1. `save_session` schreibt nicht atomar → ENOSPC hinterlässt kaputte Datei (646→60 Zeichen).
2. Kein Locking → zwei Threads, ein Finding auf Platte, zwei Erfolgsmeldungen.
3. 13 Patterns doppelt escaped → S002 (Secrets), S004 (SQLi), S006 (JWT) treffen nie.
4. grep ohne `-E` → C009 und 28 weitere ERE-Patterns finden nichts.
5. `--include admin/*.tsx` → S007 (P0 Auth Bypass) und 6 weitere scannen 0 Dateien.
6. `get_entry` statt `hermes_has_tool` → alle 8 code_intel-Scans „nicht verfügbar".
7. `bug_hunt_verify` setzt keinen Status → Verifikation bleibt `open`.

Dazu passend P2/P3: `preset` unerreichbar, `list`/`stats` melden eine erfundene
`local-…`-Session, JSON-Retry prüft den Fehlertext im ganzen Payload,
`session_id` ungeprüft im Dateipfad.

## Fix-Wellen (Vorschlag, Reihenfolge nach Schaden pro Aufwand)

**Welle 1 — Datenverlust im Store (~2 h)**
A1 `save_session` auf `_atomic_write_json`, A12 `.tmp`-Pfad eindeutig machen
(vorher!), A2 `flock` + Compare-and-Set, A3 `session_id`-Validierung und
`is_relative_to`. Tests: OSError mitten im Write, zwei Threads → 2 Findings,
`../evil` abgewiesen.

**Welle 2 — Scan-Blindheit (~3 h)**
F2 `grep -E`, F1 die 13 `scan_query`-Werte entdoppeln, F3 Globs über
`Path.rglob` statt `--include`, S1 `hermes_has_tool`/`dispatch`.
Voraussetzung: **Fixture-Tabelle** `pattern_id → muss-treffen-Text`; jedes
grep-Pattern muss ein Positivbeispiel finden, sonst ist der Fix nicht prüfbar.

**Welle 3 — Attrappen im Tool-Vertrag (~4 h)**
`verify`/`fix` mit echter Statusänderung + `save_session`, `preset` im Schema,
`group_by="status"` (B06), `response_format` (B07, 17/18 tot),
`finding_ids` als String (B15), stille Nullen bei `graph`/`deadcode`/`list`-
Filtern (B13/B23/B24).

**Welle 4 — Kleinkram**
`wont_fix`-Dedupe, `close()`-Idempotenz, `list_sessions` nach mtime, TTL/Limit
durchsetzen, `scan_count`/`match_count` entfernen oder lesen.

## Empfehlung

Welle 1 und 2 zusammen angehen: ohne Welle 1 kann jeder Hunt Daten verlieren,
ohne Welle 2 findet der Hunt die Hälfte der Klassen nicht, für die er gebaut
ist. Welle 3 ist Vertrauenswürdigkeit — ein Agent, der `verify` glaubt, hört
auf zu prüfen. Welle 4 kann als Aufräum-Ticket mitlaufen.

Jede Welle mit eigenem Commit, CHANGELOG-Eintrag, VERSION-Bump (0.6.13 →
0.6.14 …) und den genannten Regressionstests; der Pre-Commit-Hook prüft
Schema-Budget und Coverage.

## Artefakte

| Datei | Inhalt |
|---|---|
| `bughunt-runde1-diff.md` | Diff-first v0.6.12→v0.6.13, Finding-Dedupe, JSON-Retry |
| `bughunt-runde1-scan.md` | Pattern-Scan, FP-Triage, code-intel-Scans |
| `bughunt-runde1-proben.md` | 10 Live-Proben der drei Dispatcher |
| `runde1-a-store.md` | Store/Persistenz, 22 Befunde |
| `runde1-b-schema.md` | Schema vs. Handler, 33 Befunde |
| `runde1-c-scan.md` | Scan-Pipeline, 20 Befunde |
| `bughunt-runde1-repro.md` | unabhängige Reproduktion der P1 + zwei verworfene Verdachte |

## Nicht geprüft

- Die 12 ADO-/Chrome-DevTools-Pfade (`console_errors`, `network_errors`) — ohne
  laufenden Browser nicht auslösbar.
- Nebenläufigkeit über Prozessgrenzen (nur Threads gemessen); `flock` deckt
  beides ab, der Test für Prozesse fehlt noch.
- Die 42 Runtime-Profile außerhalb der drei Dispatcher (Legacy-Namen).
