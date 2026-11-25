# Runde 7 — Automatischer Pattern-Scan (2026-11-25)

Ausgeführt mit `bughunt(op=scan, patterns=["security"])` gegen den Produktionscode.
Session `8e4bafbc-401`, scope comprehensive.

## Ergebnis

68 automatische Treffer — davon **64 in `tests/`** (absichtliche Fixtures wie
`API_KEY = "sk-1234567890abcdef"` in `tests/test_code_security.py`) und **4 im
Produktionscode**. Alle vier sind bei Prüfung **False Positives**:

| Ort | Pattern | Urteil |
|---|---|---|
| `usage.py:30` | S022 Path Traversal | FP — `Path(os.environ.get(LOG_ENV) or _DEFAULT_LOG)`, Env-Var vom Betreiber gesetzt, kein User-Input |
| `lsp/bridge/server.py:368` | S024 Weak Crypto | FP — sha1 nur als 8-Zeichen-Slug für die stderr-Datei, kein Sicherheitszweck |
| `lsp/bridge/server.py:1349` | S024 Weak Crypto | FP — sha1 als Inhalts-Stamp für didChange-Erkennung |
| `tools/duplicates_extractor.py:293` | S024 Weak Crypto | FP — md5 als Content-Fingerprint für Duplikat-Gruppen |

## Einschränkung der Methode

Der Katalog (`bughunt pattern list`, 69 Einträge) ist auf **TypeScript/Node**
zugeschnitten: `scan_file_glob` ist bei den meisten Patterns `**/*.ts`, die
Scan-Fragen lauten `execSync`, `res.redirect`, `execFile`. Für ein Python-Plugin
bleiben 17 Patterns mit Python-Bezug übrig. Die verbleibende Fläche
(subprocess-Argumentlisten, ast-grep-Aufrufe, Index-Persistenz,
Exception-Verschlucken) deckt der Katalog nicht ab.

**Konsequenz:** Der automatisierte Scan ist für dieses Plugin nur eine
Vorwäsche. Die inhaltliche Arbeit leisten die drei Tiefenanalysen
(S2 Security/Injection, S3 State/Persistenz, S4 Performance/stille Ausfälle).
