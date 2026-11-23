# Ausgabe-Modus: JSON fuer Agenten, Panel fuer Menschen (ab 0.6.42)

## Die Regel

Die sieben Dispatcher liefern **JSON** als Default. `format="panel"` gibt die
Rich-Anzeige. `_raw=true` bleibt als Alias (Scout sendet es unveraendert).

Steuerfelder werden im Handler **entfernt**, bevor der op-Handler laeuft:

```python
raw_flag = payload.pop("_raw", None)
mode_flag = payload.pop("format", None)
token = set_output_mode(mode_flag if mode_flag not in (None, "") else raw_flag)
try:
    return _run(payload)
finally:
    reset_output_mode(token)
```

Wer `format`/`_raw` an den op-Handler durchreicht, kassiert
`unexpected keyword argument` — genau dieser Fehler liess Scouts Analysen
jahrelang leer laufen (Panel -> `json.loads` scheitert -> `[]`).

## Warum ContextVar statt Parameter

`fmt_ok`, `fmt_err`, `fmt_table`, `fmt_tree`, `fmt_code`, `fmt_markdown` und
`fmt_result` fragen alle `json_mode()` ab. Damit wirkt der Schalter fuer jeden
Handler, der ueber `_fmt` formatiert — auch fuer die 70 eingefalteten
Einzeltools. Ein `raw`-Parameter pro Funktion waere 70-mal zu verdrahten und
laeuft wieder auseinander.

## _compact_result

Der Dispatcher entfernt danach das `formatted`-Feld (Panel-Duplikat derselben
Daten) und serialisiert ab 6000 Zeichen ohne `indent`. Wirkt nur im
Dispatcher-Pfad, die Einzeltools und ihre Tests bleiben unveraendert.

## Gemessene Wirkung

| Aufruf | vorher | nachher |
|---|---|---|
| `code_search op=symbols` (161-Zeilen-Datei, 7 Symbole) | 3806 Panel | 1454 JSON |
| `code_search op=overview` dieselbe Datei | 8108 | 316 |

Historische DB-Mittel (30 Tage, vor dem Umbau): code_symbols 17684,
code_search 7404, code_overview 8108 Zeichen vs. read_file 3869.

## Fallstricke

- `overview` baute den ASCII-Baum unabhaengig vom Modus. Fix: eigener
  `json_mode()`-Zweig mit `symbols` statt `formatted`-Baum. Neue Tools, die
  Text selbst bauen, brauchen denselben Zweig — `fmt_*` hilft dort nicht.
- `fmt_json` wirft bei nicht-serialisierbaren Objekten `TypeError`
  (`tests/test_fmt.py::test_non_serializable_default_str` haelt das fest).
  Kein `default=str` einbauen.
- Der conftest-Mock in `tests/conftest.py` ersetzt `code_intel._fmt` komplett.
  Neue `_fmt`-Symbole muessen dort gespiegelt werden, sonst schlaegt der
  Import von `namespaces.py` fehl (`ImportError: cannot import name ...`).
- Mock-Default `_MODE = "panel"` setzen, nicht "json": Tools, die
  `json_mode()` selbst abfragen (overview), wuerden sonst in Tests JSON
  liefern und die Baum-Tests brechen.

## Verifikation ohne Hermes

```bash
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python \
  ~/.hermes/scripts/code_intel_bridge_check.py   # Alias + JSON + Symbole > 0
```

Schema- und Hook-Aenderungen wirken erst nach einem Neustart des Prozesses. Bis
dahin ist ein alter Hint oder ein fehlender `format`-Parameter kein neuer Befund,
sondern der Beweis, dass der Reload aussteht.

## Gates: Pre-Commit und Review-Profil

Zwei Stellen, an denen code_intel nicht mehr optional ist:

- `~/.hermes/scripts/code_intel_precommit.py` — Pre-Commit-Gate auf gestagte
  `.py/.ts/.go/.rs/.java` ueber `code_lsp op=diagnostics`. **fail-open bei
  Infrastruktur** (LSP tot, Plugin nicht importierbar, Timeout → durchlassen),
  **fail-closed nur bei echten Diagnostics-Errors**. Ein Gate, das bei kaputter
  Umgebung Commits blockiert, wird nach zwei Tagen ausgebaut.
- Installation ist ein **Wrapper**, kein Symlink auf das Skript:
  `.git/hooks/pre-commit` mit `unset PYTHONPATH` und absolutem
  venv-Interpreter (`~/.hermes/hermes-agent/venv/bin/python`). Mit System-`python3`
  scheitert der Plugin-Import und das Gate laeuft still in den fail-open-Zweig —
  installiert und wirkungslos.
- `~/.hermes/scripts/code_intel_gate_selftest.py` beweist beide Seiten: saubere
  Datei exit 0, kaputte Datei exit 1, plan_follow kennt das Profil. Nach jeder
  Aenderung am Gate laufen lassen; `gate-selftest: ok` ist die Abnahme.
- plan_follow: `review_profile: "code-intel"` (Checks `code_intel_diagnostics`,
  `code_intel_impact_checked`, `no_unused_symbols`, `no_structural_drift`) fuer
  Umbauten an bestehendem Code, nicht fuer Greenfield.

## Nachhalten

`~/.hermes/scripts/code_intel_weekly.py` + Cron „code_intel Wochenkontrolle“
(montags 9:00) meldet ratio_code, Median, leere Rate, Bridge- und Gate-Status.
Zielwert: Anteil `code_*`-Calls ≥ 40 %. Ohne diese Zahl ist jede Aussage
„jetzt ist es first priority“ unbelegt.
