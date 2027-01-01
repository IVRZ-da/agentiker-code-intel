# Bughunt Runde 57 — Hauptprozess-Verifikation (P2 + Stichproben)

Datum: 2027-01-01. Repo `/home/jo/dev/plugins/code_intel` @ `9ca2421` (0.6.177). Hunt-only.
Plan `2027-01-01-bughunt-runde-57-auf-code-intel-0-6-177`, Task t5.
Bughunt-Session R57: `4da82123-ed9` (13 Findings, alle `verified`).

## Methodik

Achsen-Berichte (a/b/c) gelesen; Befunde ueber Titel/Root-Cause entdoppelt; den einzigen P2
und fuenf repraesentative P3 am **eigenen Pfad im Hauptprozess** nachgestellt (nicht nur
Test gelesen). Dev-venv (`env -u PYTHONPATH PYTHONPATH=/home/jo/dev/plugins`), erste Zeile
jeder Probe `code_intel.__file__=/home/jo/dev/plugins/code_intel/__init__.py`.

## Dedupe

- **R57-A-01 == R57-B-01** (gleiche Wurzel `projects_bridge.py:410-416`, fehlendes `fchmod` nach
  `os.open`): in der Session als **ein** Befund R57-01 (`afda17d8`) gefuehrt.
- Keine weiteren Doppelungen zwischen A/B/C (Titel + Ort geprueft). Bekannte offene Punkte
  (R56-32, R56-11-Reste, capsule/explain, version_check/manifest, CODE_INTEL_POLICY-Praefix,
  Cross-Prozess-Session-Ops) sind **nicht** neu gezaehlt.

## P2 im Hauptprozess nachgestellt

**R57-02 / R57-A-02** (`_legacy_facade.py:439`, `_limits.py:469`), Finding `5bd42d95`:
`~/.hermes/cache/scratch/r57/a/probe_report_cap.py` (Log `/dev/shm/r57_verify_a02.log`):
- n=20 Findings: raw 6333 B, leg_report_len 6069, `status ok`, `truncated null`.
- n=30 Findings: raw 9313 B → **leg_bytes 264, leg_report_len 81, `status partial`,
  `truncated {"strings": ["report"]}`**.
- n=40 Findings: raw 12293 B → leg_report_len 81.
→ bestaetigt (P2: sichtbarer Funktionsausfall des Legacy-Markdown-Reports ab ~24 Findings).

## P3-Stichproben im Hauptprozess

- **R57-01** (umask, `afda17d8`): `probe_t7_t9.py` (`/dev/shm/r57_verify_b_umask.log`):
  `FAIL R57.mode_0664_umask022 got=0o644 expected=0o664`; R56-07 unter Default-umask gruen.
  Zusatz aus Achse A: umask 077 senkt bestehende 0644/0640 dauerhaft auf 0600.
- **R57-07 / R57-B-04** (Nudge, `26abdde0`): `probe_t14_t16.py`
  (`/dev/shm/r57_verify_b_nudge.log`): `FAILED R57.nudge_content_with_error_word
  {"streak": 0, "since": 3, "emitted": 0, "pending": ""}` → bestaetigt.
- **R57-08 / R57-C-01** (CR total_lines, `8e37ca12`): `probe4.py`
  (`/dev/shm/r57_verify_c_cr.log`): `ns.symbols cr total_lines: 1`, `lf: 6`, `overview cr: 6` → bestaetigt.
- **R57-09 / R57-C-02** (batch-Envelope, `21319d13`): `probe2.py`
  (`/dev/shm/r57_verify_c_batch.log`): `batch 12 search bytes= 9198 status= partial n= 11
  entry_lens= [793 x10, 4]` → bestaetigt (> MAX_OUTPUT_BYTES 8192).
- **R57-13 / R57-C-06** (Temp-Ordner, `eceaf045`): `ls /dev/shm/debug-ops-bughunt-*` →
  `debug-ops-bughunt-hs83t2pv` mit `bughunt/baseline/index.json`, `.index.json.lock`,
  `sessions/4cd5adc9-f23.lock` → bestaetigt (kein Produktdaten-Leak).

Die uebrigen P3 (R57-03, R57-04, R57-05, R57-06, R57-10, R57-11, R57-12) sind mit
Achsen-Fixtures und Ist-Ausgaben belegt (Berichte a/b/c, Scratch `~/.hermes/cache/scratch/r57/`)
und in der Session als `verified` gefuehrt.

## Ergebnis

- **13 unique Befunde: 1 P2 (R57-02), 12 P3, 0 P1.** Rohzahlen der Achsen: A 4, B 4, C 316
  (79 Screening-Datensaetze + 237 Grenzproben) → nach Dedupe 13.
- Fixwelle 0.6.177 (32 Fixpunkte): **28 halten / 4 teilweise (R56-07, -18, -29, -30) / 0 nicht**.
- Session `4da82123-ed9`: 13/13 `verified`.
- Vorrunden-Session `60fff99d-f21` (R56): 32 Findings auf `fixed` triagiert (Restluecken
  verweisen auf R57-01/-05/-06/-07).
