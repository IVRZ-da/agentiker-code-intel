# Bughunt Runde 11 — code_intel

Stand: 2026-12-02, Version **0.6.65** (Ausgangsbasis 0.6.64)
Session: `94fcfc7c-0fc`

## Vorgehen

Runde 10 wurde am selben Tag abgeschlossen (22/22 P1/P2, 4068 Tests). Diese
Runde hat deshalb nicht den Gesamtcode gelesen, sondern **live gemessen**:
Frischprozess-Dispatch aller sieben Dispatcher gegen echte Dateien, plus die
vier Repo-Scripts, die keine Testabdeckung haben.

| Kennzahl | vorher | nachher |
|---|---|---|
| Suite | 4082 passed, 41 skipped | **4093 passed**, 41 skipped, 0 failed |
| Coverage | 91 % | **90.63 %** (Gate 90) |
| Version | 0.6.64 konsistent | 0.6.65 konsistent |
| Schema-Budget | 4.899 / 4.900 Tokens | unverändert (kein Schema-Text geändert) |
| Dispatcher im Frischprozess | 7/7 antworten | 7/7 antworten |
| Befunde | — | 13 — 1 P1, 6 P2, 5 P3, 1 INFO |

Alle 13 Befunde geschlossen — zwölf im Code, einer im Betrieb (R11-10: fehlende
AST-Pakete in der aktiven Runtime-venv nachinstalliert).

## Befunde

| ID | Sev | Befund | Status |
|---|---|---|---|
| R11-11 | **P1** | `batch_refactor` meldet `ok` und überspringt nicht-UTF-8-Dateien still | gefixt |
| R11-01 | P2 | `comment_ratio` teilt durch `code_lines` statt `total_lines` (11.95 statt 0.7576) | gefixt |
| R11-02 | P2 | `health_check` erwartet 5 gelöschte Tool-Namen und prüft die falsche venv | gefixt |
| R11-03 | P2 | `unused_finder` ignoriert `# noqa: F401` (159 Treffer in `code_tools.py`) | gefixt |
| R11-04 | P2 | `health_check` prüft `kind=function` auf einer Datei ohne Funktionen | gefixt |
| R11-12 | P2 | R10-Fallback-Test unter xdist deterministisch rot, `-n0` grün | gefixt |
| R11-05 | P3 | `symbol_count` fehlt im Envelope, wenn das Ergebnis leer ist | gefixt |
| R11-06 | P3 | `tool_schema_audit` meldet `0/7 registered` (Mock gibt `None`) | gefixt |
| R11-07 | P3 | `validate_gate` dauerhaft rot durch Security-False-Positives | gefixt (Allowlist) |
| R11-08 | P3 | `capsule` verlangt `line`, Doku verspricht `symbol` | gefixt |
| R11-09 | P3 | LSP-Heartbeat loggt pro Ping eine WARNING (`-32601`) | gefixt |
| R11-13 | P3 | Concurrency-Test joint mit 10 s bei 10,9 s Laufzeit | gefixt |
| R11-10 | INFO | AST-Deps fehlten in der aktiven Runtime-venv | gelöst (installiert) |

## Der P1 im Detail

`tools/batch.py:725-742` füllte `files_scanned` und `files_changed` aus den
ast-grep-**Treffern**. Eine Datei, die der Scanner nicht parsen kann, taucht dort
nicht auf. Gemessen, identischer Aufruf, nur Kodierung variiert:

| Datei | status | files_scanned | total_matches | changes_applied | Datei danach |
|---|---|---|---|---|---|
| latin-1 | ok | 0 | 0 | 0 | unverändert |
| UTF-8 | ok | 1 | 1 | 1 | `return 7` |
| latin-1, Fallback (ast-grep aus) | ok | 1 | 1 | 1 | `return 7` |

`refactor` und `migration` schrieben latin-1 korrekt — nur der ast-grep-Pfad von
`batch_refactor` war betroffen, und nur dieser zählte aus den Treffern.

**Fix:** `_probe_candidate_files()` gleicht den ast-grep-Pfad an den Text-Fallback
an — `files_scanned` aus dem Dateisystem, `skipped_files` mit Grund,
`status: partial` statt `ok`. Zusätzlich `CODE_INTEL_NO_AST_GREP=1` als
Prozess-Schalter für den Fallback.

Nachher gemessen: latin-1 → `partial`, `skipped_count: 1`, Datei unverändert und
benannt; UTF-8 → unverändert `ok`, `files_scanned: 1`; Mischverzeichnis →
`partial`, 2 von 3 geschrieben, die dritte genannt.

## Warum kein bestehender Test den P1 fand

`test_batch_fallback_keeps_latin1` beschreibt genau diese Situation — ist aber
unter xdist **deterministisch rot** (3/3 Läufe) und mit `-n0` grün. Der
Monkeypatch auf `batch_mod._find_ast_grep` greift unter xdist nicht; der Test
lief dann in den ast-grep-Pfad und maß je nach Runner etwas anderes. In der
vollen Suite war er grün, weil dort der Patch greift.

Von 4228 Tests prüft **genau einer** ein Repo-Script
(`test_schema_audit_timeout_blocks`). Vier der 13 Befunde liegen in `scripts/`.

## Fixes und Verifikation

Jeder Fix hat einen Regressionstest, der ohne ihn rot ist:

| Datei | Tests |
|---|---|
| `tests/test_r11_batch_encoding.py` | 3 (latin-1 gemeldet, UTF-8 unverändert ok, Mischverzeichnis) |
| `tests/test_r11_metrics_ratio.py` | 3 (Anteil, <1 bei Kommentar-Überhang, leere Datei) |
| `tests/test_r11_unused_noqa.py` | 3 (F401 vs. E402, Re-Export-Hub leer, echter Fund bleibt) |
| `tests/test_r11_health_check.py` | 2 (kein MISSING TOOLS/DEGRADED, Symbol-Check) |

Vorher/nachher gemessen:

- `comment_ratio`: 11.9518 → 0.7572 (= comment/total)
- `unused_finder` auf `code_tools.py`: 159 → 0
- `health_check`: `🔴 DEGRADED — 2 critical, 1/5 tools` → `🟡 ATTENTION — 2 warnings, 7/7 tools, 19 symbols`
- `validate_gate`: `✗ fehlgeschlagen` → `✅ 14/15 Checks grün (Allowlist: security scan)`

Vorhandene Tests, die das alte Verhalten zusicherten, wurden bewusst
mitgeändert: `test_code_metrics.py:249` (0.1429 → 0.1, weil die Formel sich
ändert). `test_batch_fallback_keeps_latin1` nutzt jetzt den Prozess-Schalter
statt des unwirksamen Monkeypatch.

## R11-07 im Detail — der Befund gehört Hermes

`validate_gate.py` ruft `hermes plugins validate` auf. Der einzige rote Check
(`security scan`) ist ein False-Positive des **Validators**: er meldet
`ssh_backdoor` aus `bughunt-runde8-a-fixes.md:140` und `sudo_usage` aus
`SKILL.md:994` (Dokumentation) sowie `sudoers_mod`/`system_passwd_access` aus
`_write_guard.py:43` — das ist `_FALLBACK_DENY_PATHS`, die Schutzliste gegen
Schreiben nach `/etc/passwd`, `/etc/sudoers`. Der Scanner hält den Schutz für
den Angriff. Alle übrigen 14 Checks sind grün (manifest, loadable, capability
probe, declared tools/hooks/middleware, built-in tool collisions, no core
override).

Eintrag mit Begründung in `references/core_override_allowlist.txt` — genau der
Zweck dieser Datei. Entfernen, sobald der Validator Doku und Deny-Listen
ausnimmt.

Offen für eine eigene Runde: `validate_gate.py` läuft in **keiner** Pipeline
(nicht im Pre-Commit mit seinen 12 Checks, nicht in `.woodpecker.yml`, das
`ruff check --select S` nutzt). Ein Gate, das nie läuft, liefert keinen Schutz.

## R11-10 — gelöst

Die aktive Runtime-venv
(`~/.hermes/installs/33896eb758177f1b/environments/aabbed2e…/venv`, Python 3.14.9)
hatte keine AST-Pakete, deshalb lieferten `code_search`/`code_edit`/`code_review`
im Gateway nur `Tree-sitter not available`. Reparatur mit dem Weg, den
`_dep_hint.install_hint()` selbst nennt:

```
uv pip install --python <aktive-venv>/bin/python3 \
  'tree-sitter==0.26.1' 'ast-grep-py==0.51.1' 'tree-sitter-python==0.25.0' \
  'tree-sitter-typescript==0.23.2' 'tree-sitter-javascript==0.25.0' \
  'tree-sitter-go==0.25.0' 'tree-sitter-rust==0.24.2' 'tree-sitter-java==0.23.5'
```

Alle acht Pakete haben Wheels für 3.14 (kein Build). Verifikation im
**laufenden** Agenten ohne Gateway-Neustart, weil das Plugin lazy importiert:
`code_search op=symbols` auf `_dep_hint.py` → 11 Symbole, `status: ok`.

Offen bleibt die Ursache: warum die Warnung beim Plugin-Load eine andere venv
(`68cfcaee…`) nennt als der Tool-Aufruf (`aabbed2e…`), und warum `hermes pm
repair` nicht in die aktive venv schreibt. Beides ist Hermes-Seite, nicht Plugin.

Nebenwirkung, die beim Review auffiel: `plan_auto_review` konnte die Coverage
nicht messen (`pytest-cov nicht installiert`) — `pytest-cov 7.1.0` liegt aber im
Agent-venv. Derselbe Wurzelirrtum wie R11-02, eine Ebene höher. Coverage wurde
deshalb manuell gemessen.

## Was die Runde über das Plugin sagt

Die Dispatcher sind exzellent abgedeckt (91 % Coverage), die Werkzeugschicht
darum herum war es nie. Der Health-Check log über den Plugin-Zustand, statt ihn
zu messen — und war dabei gleichzeitig blind für den echten Ausfall und rot bei
korrektem Code. Zwei der drei gefundenen Testmängel (R11-12, R11-13) waren
formal grün und inhaltlich leer.
