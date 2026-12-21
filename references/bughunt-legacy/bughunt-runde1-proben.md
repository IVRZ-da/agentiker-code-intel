# scout — Runde 1, Track D: Live-Proben der drei Dispatcher

Zehn Aufrufe gegen das laufende Gateway, alle als Grenzfall-Probe (keine
Schreibwirkung außer der Fehlerantwort). Ziel: Verhalten bei falschem `op`,
fehlenden Pflichtparametern und unbekannten IDs.

| # | Dispatcher | Probe | Antwort | Urteil |
|---|---|---|---|---|
| P1 | bughunt | `op=bogus_op` | „Unbekannter op 'bogus_op' … Verfügbar: close, export, …" | gut |
| P2 | bughunt | `op=list` ohne `session_id` | „Session local-57b5ba85… nicht gefunden" | irreführend |
| P3 | bughunt | `op=stats` ohne `session_id` | dieselbe Meldung mit derselben local-ID | irreführend |
| P4 | bughunt | `op=finding`, `session_id=deadbeef-000` | „Session deadbeef-000 nicht gefunden" | gut |
| P5 | bughunt | `op=triage` ohne `finding_ids` | „Pflichtparameter fehlt: finding_ids" | gut |
| P6 | bughunt | `op=verify` ohne `finding_id` | „Pflichtparameter fehlt: finding_id" | gut |
| P7 | analysis | `op=bogus_op` | „Unbekannter op … Verfügbar: architecture, ask, …" (20 Ops) | gut |
| P8 | analysis | `op=inspect` ohne `path` | „Pflichtparameter fehlt: path" | gut |
| P9 | research | `op=bogus_op` | „Unbekannter op … Verfügbar: auto, cleanup, …" (16 Ops) | gut |
| P10 | research | `op=status` ohne `research_id` | „research_id ist erforderlich (oder show_orphans=true)" | gut |

## R1-D1 (P3): `list` und `stats` melden eine erfundene Session statt den fehlenden Parameter

Beide Tools lesen `session_id` ohne Pflichtprüfung. Hermes reicht bei einem
Aufruf ohne das Argument seine eigene Session-ID (`local-<sha256>`) durch —
das Tool versucht sie zu laden und meldet:

```
Session local-57b5ba853b34cb6302a34a46edf9d80b0e54acd7ec7c4fbe8088f31e0c2d43d7 nicht gefunden
```

Für den Aufrufer sieht das nach einer verlorenen Session aus (Datenverlust),
nicht nach einem fehlenden Argument. Die übrigen Tools machen es richtig:
`scan.py:133`, `session.py:54`, `patterns.py:75` prüfen
`if not session_id: return _err("session_id ist erforderlich")`.

`history.py:16-17` kennt das Problem bereits und maskiert `local-`-IDs —
aber nur dort. Der Fix gehört zentral: entweder ein gemeinsamer
`_resolve_session_id(args)`-Helfer für alle Session-Tools, oder mindestens
dieselbe Pflichtprüfung plus `local-`-Ausnahme in `list`, `stats`, `report`,
`export`.

## Nicht bestätigt

- `op=history` mit `project` lieferte zunächst `{"sessions": [], "count": 0}`.
  Gegenprobe im Frischprozess: `list_sessions()` findet 12 Sessions, davon
  eine mit `scout` im Projekt — die vor dem Hunt gab es schlicht nicht.
  Kein Befund, die Null war korrekt.
- Unbekannte `op`s nennen die vollständige Op-Liste, Pflichtparameter werden
  benannt. Keine stillen Nullen in den übrigen acht Proben.
