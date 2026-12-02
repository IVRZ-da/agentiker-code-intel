# Bughunt Runde 12 — Baseline (t0)

Datum: 2026-12-02 ~14:45
Repo: /home/jo/.hermes/plugins/code_intel
Hunt-Session: 79ca560e-df4

## Ausgangslage

- VERSION 0.6.65, `scripts/version_check.py`: konsistent in CHANGELOG.md, VERSION,
  plugin.yaml, pyproject.toml.
- Vorrunde: Session 94fcfc7c-0fc (Runde 11), 2026-12-02 12:20–13:04, 13 Findings.
  Commit 4ce2476 = v0.6.65 behauptet "ein P1 und sechs P2" gefixt, 4093 passed.
- Abstand zur Vorrunde: ~1,5 h. Deshalb **kein Gesamt-Scan**, sondern Diff-Fokus
  auf die Fix-Fläche (Skill-Regel: nach jedem Release wird der Diff gehunt).

## Diff-Umfang 0.6.64 -> HEAD

26 Dateien, 1023+ / 68-. Produktionscode:

| Datei | + | Thema |
|---|---|---|
| tools/batch.py | 69 | R11-11 files_scanned/skipped_files |
| tools/unused.py | 46 | R11-03 noqa:F401 |
| tools/metrics.py | 6 | R11-01 comment_ratio |
| tools/symbols_extractor.py | 4 | R11-05 symbol_count im Leerfall |
| scripts/health_check.py | 81 | R11-02/R11-04 Dispatcher + Interpreter-Probe |
| scripts/pre-commit-hook | 41 | R11-07 Validate-Gate |
| lsp/bridge/server.py | 11 | R11-09 Heartbeat |
| namespaces.py | 11 | R11-08 capsule-Fehlertext |

Doku/Config: CHANGELOG, README, VERSION, plugin.yaml, pyproject.toml,
skills/SKILL.md (+206), tool-reference.md, core_override_allowlist.txt,
references/bughunt-runde1{0,1}*.md.
Tests: test_bughunt_r7.py, test_code_metrics.py, test_r10_encoding_writes.py
(angepasst) + vier neue Dateien test_r11_*.py (+285).

## Testmenge

`pytest tests -q --no-cov --collect-only` -> **4134/4239 collected (105 deselected)**.

## Status der offenen Vorrunden-Befunde

Der bughunt-Store führt vier Befunde aus Runde 11 noch als `open`, obwohl der
Release-Commit sie als gefixt deklariert. Anker im Code vorhanden:

| Pattern | Sev | Status Store | Anker im Code |
|---|---|---|---|
| R11-11 batch_refactor still | P1 | open | `_probe_candidate_files` (2x), `CODE_INTEL_NO_AST_GREP` (2x), `skipped_files` (7x) |
| R11-12 xdist-roter Fallback-Test | P2 | open | Prozess-Schalter statt Monkeypatch |
| R11-13 Concurrency-Timeout 10s | P3 | open | join-Timeout auf 30s |
| R11-10 AST-Deps fehlen in Runtime-venv | INFO | open | erledigt (commit a208e58) |

Anker-Vorhandensein ist **kein** Beweis — harte Nachmessung in t1.

## Live-Probe des Werkzeugs (Preflight)

`code_search op=overview` auf tools/batch.py im laufenden Gateway:
status=partial, 120 Symbole erkannt, 62 gedroppt (`cap_output`, 8-KB-Deckel).
-> Tree-sitter ist in der aktiven Runtime-venv vorhanden, R11-10 ist damit
faktisch erledigt. Der `partial`-Status ist der bekannte Cap-Effekt, kein Fehler.

## Fazit

Ausgangspunkt sauber: Version konsistent, Suite sammelbar, Werkzeug live nutzbar.
Vier offene Store-Einträge sind Status-Drift aus Runde 11 und werden in t1 gegen
den Code gemessen, nicht geglaubt.
