# R45-C-03 — Deckel 0 in den Legacy-Tools

## Was gemessen war

Lane C: 42 Legacy-Tools nehmen `max_count`/`max_files` direkt und schneiden
damit ihre Ergebnisliste. `max_count=0` ergab eine leere Liste plus
`status: ok` — für einen Agenten nicht von „es gibt nichts" zu unterscheiden.
Die Dispatcher-Ops wurden in `0.6.126` auf ``0 = unbegrenzt`` gedreht
(`[:feld or None]`, siebzehn Stellen).

## Warum nicht 42 Einzelfixes

Die Legacy-Tools sind nicht 42 verschiedene Verträge, sondern ein Muster: Wert
aus `args` holen, Liste schneiden, Payload bauen. Ein Fix je Tool hätte 42
Stellen mit je eigenem Risiko erzeugt — und beim nächsten Tool wieder gefehlt.
Die Fassade (`_legacy_facade.legacy_facade`) sitzt schon vor allen Legacy-
Handlern (AST-Tools **und** LSP-Tools), also gehört die Abbildung dorthin.

## Entscheidung

``expand_limits`` bildet in den Argumenten ab:

- `max_count == 0` → `1_000_000`
- `max_files == 0` → `1_000_000`
- alles andere bleibt unverändert (auch das Original-Dict des Aufrufers).

Warum ein großer Wert statt `None`: die Legacy-Slices sind `results[:max_count]`
und würden an `None` mit `TypeError` scheitern. `1_000_000` ist für jede
dieser Listen faktisch unbegrenzt (die Scanner haben eigene Budgets:
`_WSS_MAX_FILES`, `MAX_FILES`, Timeouts) und ändert das Verhalten bei
`max_count >= 1` nicht.

Bewusst **nicht** umgestellt: `limit` und `max_results`. Bei `code_search
limit=0` ist „0 Ergebnisse" eine sinnvolle Anfrage („nur zählen"), und eine
Umdeutung dort hätte die Trefferlisten-Semantik der Suche verändert.

## Abgrenzung

Der Text-Fallback der Batch-Ops und die Dispatcher-Ops waren bereits in
`0.6.126` versorgt; diese Änderung schließt die Legacy-Namen (die eigenen
Tools `code_git_hotspots`, `code_unused`, `code_duplicates`, …).

Tests: `tests/test_r48_c03.py` (4 Tests, u. a. dass ein positiver Deckel
unangetastet bleibt und das Aufrufer-Dict nicht mutiert wird).
