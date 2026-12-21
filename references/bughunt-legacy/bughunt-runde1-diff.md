# scout — Runde 1, Track A: Diff-first (v0.6.12 → v0.6.13)

Stand: v0.6.13 (`188953e`), 20.891 Zeilen Produktivcode in 99 Dateien,
2859 Tests gesammelt.

Geprüft wurden die drei Änderungen seit v0.6.12 — es ist der jüngste Code
im Repo und damit der am wenigsten erprobte:

| Bereich | Datei | Änderung | Urteil |
|---|---|---|---|
| Finding-Dedupe | `bughunt/core/model.py:133` | `add_finding_unique()` gibt `(id, created)`; Titel gehört jetzt zum Schlüssel | Kern korrekt, Aufrufer nachziehen fehlt |
| Tool-Antwort | `bughunt/tools/session.py:75` | nutzt `created`, meldet `duplicate: true` | korrekt |
| JSON-Brücke | `analysis/tools/base.py:178` | `_retry_for_json_support()` — Leiter `format` → `_raw` → ohne | Fehlertext-Prüfung zu breit |
| Datenwurzel | `shared/paths.py:45` | `HERMES_HOME` gewinnt, Migration zieht Dateien einzeln nach | plausibel, nicht angefasst |

## R1-A1 (P2): Scan zählt Duplikate als „erfasste Findings"

`bughunt/tools/scan.py:66-85` (`_add_auto_findings`) ruft weiter die
Legacy-Variante `session.add_finding(f)` und sammelt deren Rückgabe:

```python
fid = session.add_finding(f)      # Zeile 81 — ohne created
added.append(fid)
...
"auto_findings_count": len(added_findings)      # Zeile 100
f"Automatische Scans: {len(added_findings)} Findings erfasst."  # Zeile 105
```

`add_finding` ist `add_finding_unique(...)[0]` (`model.py:165-167`); bei einem
Duplikat ist die zurückgegebene ID die des **bestehenden** Eintrags. Der
Aufrufer erfährt nichts davon und zählt weiter.

Beleg (Nachbau der Schleife, identische Struktur):

```
gespeichert: 1 | gezaehlt als erfasst: 4
ids: ['5fc05993', '5fc05993', '5fc05993', '5fc05993']
auto_findings_count = 4 -> Instruction: "Automatische Scans: 4 Findings erfasst."
```

Wirkung: Ein wiederholter Scan über denselben Pfad meldet dieselben Befunde
erneut als neu erfasst; `auto_findings` enthält dieselbe ID mehrfach. Der
Agent, der die Antwort liest, hält den Store für vollständiger als er ist —
genau der Fehlertyp, den v0.6.13 an einer Stelle beendet hat.

Fix-Skizze: `_add_auto_findings` auf `add_finding_unique` umstellen,
`created` zählen, Duplikate separat als `duplicates_skipped` ausweisen.

## R1-A2 (P3): JSON-Retry prüft den Fehlertext im gesamten Payload

`analysis/tools/base.py:191`:

```python
if "unexpected keyword argument" in str(result):
```

Der Test läuft auf `str()` des kompletten Ergebnisses, nicht auf ein
Fehlerfeld. Sucht ein Analyse-Tool nach Code, der diesen Satz enthält
(`code_search`, `search_by_error`), wird der Dispatcher ein zweites Mal
aufgerufen — mit `_raw=True`. Der Treffer wird dann doppelt ausgeführt; bei
einem lesenden Tool ist das nur verschwendete Arbeit, bei einem
schreibenden (`code_edit` über die Brücke) ein zweiter, unbeabsichtigter Lauf.

Fix-Skizze: nur prüfen, wenn `isinstance(result, str)` oder
`result.get("error")` den Text trägt.

## Nicht bestätigt

- Die neue `while d["id"] in taken`-Schleife (`model.py:160`) kann nur bei
  einer echten uuid4-Kollision erneut laufen; `test_store_collision.py`
  deckt den Fall ab.
- `_title_key` normalisiert Whitespace und Case; `"  enum  FEHLT "` trifft
  `"Enum fehlt"` (Test Zeile 42). Kein Befund.
- `add_finding` schließt `wont_fix` nicht aus dem Duplikat-Fenster aus
  (nur `fixed`/`verified`/`false_positive`). Ein erneut gefundener Befund
  auf einem `wont_fix`-Eintrag wird still verworfen — vertretbar, aber
  inkonsistent zu `false_positive`. Beobachtung, kein eigener Befund.
