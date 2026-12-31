# Nachmessung Tool-Surface-Deferral (14 Tage) — Zwischenstand

**Stand:** 2026-12-31 (Tag 0/14 des Nachher-Fensters; Ende 2027-01-14).
**Plan:** `2026-12-31-code-intel-alle-fahigkeiten-auffindbar-m`, Task t9.
**Stichtag:** 2026-12-31T00:00:00+00:00 (Default im Skript; nach dem
Deploy/Restart in t10 ggf. mit `--since` auf den tatsaechlichen Aktivierungs-
zeitpunkt setzen — sonst zaehlt der Zwischenstand noch den Dispatcher-Betrieb).

## Aufruf

    cd /home/jo/dev/plugins/code_intel && env -u PYTHONPATH \
      ~/.hermes/hermes-agent/venv/bin/python3 scripts/adoption_after_deferral.py \
      --days 14 --min-distinct 25 [--json OUT]

`--min-distinct 25` ist das Reife-Gate: vor Fensterende gibt es einen
Zwischenstand (Exit 0) mit Hinweis; ab 2027-01-14 muss das Nachher-Fenster
mindestens 25 distinct Tools zeigen, sonst Exit 1. Verifizierbarer Befehl (t9):
derselbe Aufruf ohne `--json`.

## Zahlen (Log `~/.hermes/logs/plugin-usage.jsonl`, Zwischenstand)

| Kennzahl | vorher (14 d) | nachher (Tag 0) | Delta |
|---|---:|---:|---:|
| Aufrufe | 2.231 | 91 | — |
| Sessions | 163 | 4 | — |
| distinct Tools | 9 | 6 | -3,00 |
| Tools je Session (avg) | 1,40 | 2,75 | +1,35 |
| Tools je Session (max) | 8 | 4 | — |
| Deferred-Anteil % | 10,1 | 12,1 | +2,00 |
| Fehlerquote % | 3,6 | 0,0 | -3,60 |

Top-Tools nachher: `code_search=80`, `code_review=6`, `code_edit=2`,
`bughunt=1`, `?=1`, `code_lsp=1`.

**Einordnung:** Das Nachher-Fenster enthaelt am Stichtag nur den heutigen
Arbeitstag (4 Sessions) und laeuft noch auf der Dispatcher-Flaeche, weil
0.6.176 (Default = deferred Einzeltools) erst in t10 deployt und der laufende
Gateway-Prozess erst danach neu startet. Ein Vergleich der Tool-Breite
Einzeltools (79 Namen) vs. Dispatcher (8 Namen + `op`) ist deshalb erst nach
Deploy aussagekraeftig; der Rueckgang 9 -> 6 distinct Tools ist kein
Deferral-Effekt, sondern kleines Sample derselben Flaeche.

Referenz-Baseline 30 Tage (t4, vor der Umstellung): 4.006 Aufrufe, 376
Sessions, 1,31 Tools/Session, Deferred-Anteil 9,7 %, Fehlerquote 7,4 %
(`references/ab-tool-surface-2027-01.md`).

## tool_search-Trefferquote

- **Deterministisch (Katalog-Eval, t3, 0.6.176):** Recall@5 overall 96/96 =
  **100,0 %**, EN 83/83 = **100,0 %**, DE 13/13 = **100,0 %** (Floors im Test
  `tests/test_tool_catalog_recall.py`: 0,98 / 0,95 / 0,90).
  Repro: `env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3
  scripts/tool_catalog_recall.py --limit-misses 100`.
- **Vorher (t1, 90 Tools):** overall 77,6 %, EN 88,3 %, DE 0,0 %.
- **Live:** `agent.log` zaehlt Aktivierungen (`tool_search activated ...`);
  diese Zahl ist keine Trefferquote (sie entsteht pro Turn, nicht pro Suche).
  Nach dem Deploy zusaetzlich beobachten: ob deferred Aufrufe
  (`tool_call` auf `code_*`/`bug_hunt_*`) im Usage-Log als `tool` erscheinen
  und der Deferred-Anteil steigt, ohne dass die Fehlerquote steigt.

## Endmessung (2027-01-14)

1. Sicherstellen, dass 0.6.176 deployt und der Gateway neu gestartet ist
   (`systemctl --user show -p ActiveEnterTimestamp --value hermes-gateway` >
   Commit-Zeit); sonst Stichtag per `--since <Aktivierung>` setzen.
2. `scripts/adoption_after_deferral.py --days 14 --min-distinct 25 --json …`
   laeuft ohne Zwischenstand-Hinweis durch (Exit 0 = >= 25 distinct Tools).
3. Diesen Bericht mit den Endzahlen und der Einordnung Einzeltool-Namen vs.
   Dispatcher-Ops fortschreiben; Fehlerquote gegen 3,6 % / 7,4 % vergleichen.
