# Bughunt Runde 40 — code_intel 0.6.103 → Fixwelle 0.6.104

Datum: 2026-12-09 · Session `3e8a7252-5bd` · Hunt-Session-ID `3e8a7252-5bd`
Repo `/home/jo/dev/plugins/code_intel` · Basis: `b18ab7d` (0.6.103, Runde-39-Fixwelle)
Voller Bericht: `~/.hermes/plugin-data/agentiker-scout/bughunt/exports/code_intel-runde40.md`

## Ausgangslage

Die Runde-39-Fixwelle lag als 0.6.103 im Arbeitsbaum, als der Hunt startete, und
wurde während des Hunts committet (`b18ab7d`) — **mit roter Suite und ohne Tag**.
Baseline: 2 failed, 4821 passed, 41 skipped.

## Ergebnis

| Klasse | Zahl |
|---|---|
| P1 | 1 |
| P2 | 17 |
| P3 | 12 |
| INFO | 0 |

Vorgehen: Diff-first-Audit der R39-Fixes (25 geprüft, 22 halten), drei parallele
Tiefen-Lanes, jeder P1 und jeder eigene P2 im Frischprozess nachgestellt.

## Die zwei Muster

**1. Ein Prozess-Kill nach Namensmuster ist ein Fremdzugriff.**
`scripts/health_check.py` beendete jeden `pylsp` im System. Der Test, der das
Script zweimal pro Suite startet, machte damit die Suite reihenfolgeabhängig rot;
im Betrieb reisst derselbe Pfad fremden Sessions die Bridge weg. Der Fix
(`_run_isolated` + `_kill_process_group`) raeumt nur die eigene Prozessgruppe.

**2. Ein Test, der ins Leere patch, misst die Umgebung.**
40 Teststellen patchten `lsp.tools_handler.get_lsp_manager`, seit dem
`extra/`-Split (v0.6.12) laeuft der Code in `lsp/extra/*`. Die Tests starteten
echte Language-Server und waren nur gruen, solange der Server zufaellig antwortete.
`_patch_lsp_manager()` patch alle Bindungen mit demselben Mock.

## Fixwelle 0.6.104

Behoben: R40-01 (P1), R40-02, R40-03 (Suite/Tag), A1, A2, A5, A6, B01, B02, B04,
C08, C09 (+ neu C11).

Offen für Runde 41: A3 (Rewrite-Parität), A4 (unused-Queries go/rust/java —
braucht den Sprach-Key durch den Extraktor, sonst False Positives), B03 (drei
Statusverträge), C01-C04 (Import-Graph-Phantome, abstract+implements, kind-Feld,
qualifizierte Subscript-Basis), C05/C07, und der P3-Block A7-A9/B05-B09.

## Artefakte

- `~/.hermes/cache/scratch/r40/r40-rote-tests.md` — P1 mit Gegenprobe
- `~/.hermes/cache/scratch/r40/r40-diff-audit.md` — Fix-für-Fix-Urteil
- `~/.hermes/cache/scratch/r40/r40-verifiziert.md` — eigene Repro-Zahlen
- `~/.hermes/cache/scratch/r40/laneA.md | laneB.md | laneC.md` — Tiefen-Lanes
- `~/.hermes/cache/scratch/r40/gegenprobe-deselect.log` — 4821 passed, 0 failed
