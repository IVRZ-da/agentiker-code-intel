# scout — Runde 1, Track B: Pattern-Scan

Zwei Läufe über `bughunt/` und `shared/`, Patterns `security` + `code-quality`
(34 aufgelöst, Python-Stack erkannt). Keine Tests-Verzeichnisse im Pfad, also
keine Fixture-Treffer.

| Lauf | Pfad | automatische Treffer | übersprungen |
|---|---|---|---|
| 1 | `bughunt/` | 2 (S024, C022) | 5 |
| 2 | `shared/` | 1 (S022) | 5 |

## Triage der drei Treffer: alle False Positive

| ID | Pattern | Ort | Begründung |
|---|---|---|---|
| `15a96b49` | C022 Merge-Marker | `patterns_data.json:739` | Der Treffer ist die Pattern-Definition selbst (`scan_query` enthält `<<<<<<<|>>>>>>>`). Kein Konflikt im Baum. |
| `41e1e78e` | S024 Weak Crypto | `bughunt/core/patterns.py:78` | `hashlib.md5` in `_pattern_hash()` — Dedupe-Schlüssel für Custom-Patterns, keine Sicherheitsfunktion. |
| `a53a9158` | S022 Path Traversal | `shared/usage.py:33` | `Path(os.environ.get(LOG_ENV) or _DEFAULT_LOG)` — Prozess-Env, kein Tool-Argument. |

Der Scan läuft auf dem eigenen Verzeichnis erwartungsgemäß mit Selbstbezug:
C022 findet seine eigene Definition, und ein `md5`-Dedupe-Schlüssel ist kein
Schwachstellen-Signal. Beides ist hier korrekt triagiert, taugt aber als
Beleg, dass der Katalog ohne Kontext-Halbwertszeit arbeitet.

## Der eigentliche Fund: fünf Patterns laufen nie (R1-S1, P1)

Beide Läufe melden dieselben fünf Patterns als

```
⚠️ C020 (Stale TODOs)        code_search (op=todo_finder) nicht verfügbar (Plugin?)
⚠️ C021 (Duplicate Code)     code_review (op=duplicates) nicht verfügbar (Plugin?)
⚠️ C023 (Error Handler)      code_search (op=search_by_error) nicht verfügbar (Plugin?)
⚠️ C024 (Unused Code)        code_review (op=unused_finder) nicht verfügbar (Plugin?)
⚠️ C025 (Error Vulnerabilities) code_search (op=search_by_error) nicht verfügbar (Plugin?)
```

code_intel **ist** installiert und im laufenden Gateway registriert. Die
Meldung behauptet das Gegenteil. Ursache:

- `_run_code_intel_scan` prüft `registry.get_entry(name)` (`bughunt_scanrunner.py:352`).
- `Registry.get_entry` liest nur `self._entries`, die **lokale** Plugin-Registry
  (`shared/registry.py:170`). Host-Tools werden dort nie eingetragen.
- Für den Host gibt es `hermes_registry()` / `hermes_has_tool()`
  (`shared/registry.py:41-63`) — der Scanrunner nutzt sie nicht.

Repro mit Host-Attrappe (kennt die sieben Dispatcher):

```
get_entry('code_search')       -> None
hermes_has_tool('code_search') -> True
dispatch('code_search', {...}) -> ok
host.calls                     -> []
```

Alle acht Keys aus `_CODE_INTEL_SCAN_MAP` enden in „nicht verfügbar":
`code_diagnostics`, `code_duplicates`, `code_search_by_error`,
`code_security_scan`, `code_todo_finder`, `code_unused_finder`,
`console_errors`, `network_errors`.

Damit ist die gesamte code_intel-Hälfte der Bibliothek stumm — inklusive des
Security-Scan-Pfads. Ein Agent, der die Meldung liest, hält es für eine
Umgebungsfrage und sucht nicht im Code.

## Abdeckungs-Beobachtung (kein Befund)

Von 34 Patterns sind 17 grep-basiert und laufen; 5 sind an code_intel
gebunden und laufen nie; die restlichen 12 sind Sprach-Patterns für
TS/Go/Java/Rust, die über den Framework-Filter korrekt ausgeschlossen werden.
Der verwertbare Teil des Katalogs ist damit kleiner als die Zahl 34 suggeriert.
