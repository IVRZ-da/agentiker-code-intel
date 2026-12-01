# Runde 8 — Analyse B-Scan: automatischer Pattern-Scan (0 echte Befunde)

Befehl: `bughunt op=scan patterns=[security, code-quality]` auf `/home/jo/.hermes/plugins/code_intel`.
Ergebnis: **71 Findings (51 × P0, 6 × P1, 14 × P2)**, 34 Einzel-Scans, davon 5 mit
„code_search nicht verfügbar“ übersprungen.

## Verteilung

| Datei | Treffer | Bewertung |
|---|---|---|
| `tests/test_code_security.py` | 64 | **False Positive** — Fixture-Datei mit absichtlichen Secret-/Subprocess-/SQL-Proben |
| `tools/_fallback_worker.py` | 3 | **False Positive** (siehe unten) |
| `lsp/bridge/server.py` | 2 | **False Positive** — SHA1 als Inhalts-Fingerprint |
| `usage.py` | 1 | **False Positive** — in Runde 7 bereits belegt (`usage.py:30`) |
| `tools/duplicates_extractor.py` | 1 | **False Positive** — MD5 als Bucket-Hash |

## Die 7 Treffer außerhalb der Fixture, einzeln geprüft

| ID | Stelle | Befund | Urteil |
|---|---|---|---|
| d8965098 (P0, S023) | `_fallback_worker.py:6` | `subprocess.run(timeout=…)` steht im **Docstring**, nicht im Code | FP |
| bc3df312 (P1, S022) | `_fallback_worker.py:22` | liest `sys.argv[1]` — der Aufrufer ist `batch.py` mit selbst erzeugten Temp-Pfaden | FP |
| 1e875838 (P1, S022) | `_fallback_worker.py:41` | schreibt `sys.argv[2]` — dito | FP |
| fa301f32 (P2, S024) | `lsp/bridge/server.py:368` | SHA1 als Dokument-Stamp | FP (R7 belegt) |
| 1284f29b (P2, S024) | `lsp/bridge/server.py:1382` | `hashlib.sha1(content)` als Stamp, kein Sicherheitszweck | FP |
| b4b9dacf (P2, S024) | `duplicates_extractor.py:320` | `hashlib.md5(normalized_text)` als Gruppierungs-Hash | FP |
| 3ce9e191 (P1, S022) | `usage.py:30` | in R7 als FP belegt | FP |

Alle 71 auf `false_positive` gesetzt.

## Befund über das Werkzeug-Paar (nicht code_intel selbst)

Drittes Mal in Folge (R5: 80 Treffer/0 echt, R7: 68/0, jetzt 71/0): der Scan bewertet
Fixture-Dateien und Nicht-Krypto-Hashes als P0/P1. Nutzen für diese Runde: 0. Aufwand:
34 Scans, 71 Triage-Entscheidungen. Vorschlag für die Roadmap (Scout, nicht code_intel):
`tests/` bei S020/S023 standardmäßig ausschließen und S024 nur melden, wenn der Hash
Teil einer Signatur-/Passwortprüfung ist, nicht als Cache-Key.
