# Bughunt Runde 18 — 2026-12-03 (0.6.72 → 0.6.73)

Session `a4eb3b26-464`, Scope comprehensive, Fokus: Dispatcher-Vertrag,
Gate-Fail-Closed, LSP-Lebenszyklus, Op-Ergebnisse bei Grenzfaellen,
Nebenlaeufigkeit und Cache-Invalidierung.

## Pruefmatrix

| Probe | Umfang | Ergebnis |
|---|---|---|
| Op-Sweep (Regression gegen R17) | 77 Ops, Default-Argumente | 0 Vertragsbrueche, 20 ok / 5 partial / 52 error (erwartbar: fehlende Pflichtfelder wie `rewrite`, `new_body`, `rules`) |
| Grenzfall-Matrix | 7 Dispatcher x 16 Faelle = 112 Proben | 0 Exceptions, 0 Nicht-JSON; 8 ok / 9 partial / 95 error |
| Nebenlaeufigkeit | 8 Threads x 3 Ops (overview, symbols, callees) = 24 Calls | 0 Abweichungen |
| Cache-Invalidierung | Aenderung in derselben Sekunde, wachsende Datei, Loeschung, Persistenz | alle vier Varianten korrekt (kein veralteter Stand) |
| Schwere Ops | duplicates (Repo/Teilbaum), todo_finder, search, hot_paths, export | nur `duplicates` am Zeitdeckel (60 s, per `timeout=` erhoehbar) |
| Auto-Scan | preset python-backend | 112 Treffer, 0 echte Befunde (siehe R18-04) |

Skripte: `~/.hermes/cache/scratch/bughunt-r18/probe_r18.py`, `probe_cache.py`,
`probe_heavy.py`, `verify_fixes.py`.

## Befunde

### R18-01 (P2, gefixt) — `overview`: `status: ok` neben `error`-Feld

`tools/overview.py` lieferte fuer eine Datei ohne unterstuetzte Sprache
`fmt_ok({"error": "Unsupported language. …"})`. Status und Fehlerfeld
widersprachen sich. `_ensure_status` laesst einen vorhandenen `status` stehen
(by design, `test_existing_status_wins`), deshalb war die Quelle falsch, nicht
der zentrale Pfad. Fix: `fmt_err`, wie in `symbols`, `capsule`, `search`.

Hinweis: Die Klasse ist mit dem neuen Metatest abgedeckt — er prueft **alle**
Ops auf `status == "ok"` zusammen mit `error`.

### R18-02 (P3, gefixt) — Host-Metadaten als Nutzer-Argumente

Der Host mischt `conversation_id`, `session_id`, `task_id`, `user_task` in jede
Anfrage; `_CONTEXT_FIELDS` kannte die Liste bereits, die Fehlerdiagnose nutzte
sie nicht. Folge: `requires path (got: conversation_id, session_id, task_id;
unbekannt: conversation_id, …)`, und `_example_call` schrieb die Session-ID in
den Beispielaufruf. Fix: beide Stellen filtern `_CONTEXT_FIELDS`.

### R18-03 (INFO, wont_fix) — drei Zahlen, drei Bezugsgroessen

`overview` auf ein Verzeichnis: `count` 11 (geliefert), `skipped_by_limit` 91
(wegen `max_files` nicht betrachtet), `count_before_truncation` 200 (gefunden).
Alle korrekt, keine nennt die Baumgroesse offensichtlich. Doku ergaenzt statt
Feld erfunden.

### R18-04 (P3, wont_fix hier) — Auto-Scan ohne Signal

Siehe CHANGELOG. Betrifft das Scout-Plugin: `tests/`, `.hypothesis/constants/`,
`.venv/`, `node_modules/` gehoeren ausgeschlossen; C022 muss Code erkennen, der
Konfliktmarker **findet** (`startswith(b'<<<<<<< ')`, `git grep -e`), statt ihn
zu melden.

## Nicht gefunden (bewusst geprueft)

- **Cache**: keine veralteten Symbol-Antworten, auch nicht bei Aenderung in
  derselben Sekunde oder nach Loeschung (dann `status: error`).
- **Nebenlaeufigkeit**: keine Ausnahmen, kein vermischtes Ergebnis.
- **Grenzfaelle**: Nullbyte im Pfad, Pfad ausserhalb des Repos, `line` als
  String, unbekannter Op — alle als `status: error` mit Hinweis.
- **`duplicates`**: bricht bei 59 s ehrlich ab (`status: partial` + Log), der
  Deckel ist ueber `timeout=` steuerbar — kein Befund.
