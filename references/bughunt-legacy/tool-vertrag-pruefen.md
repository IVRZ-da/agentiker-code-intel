# Tool-Vertrag pruefen: wirkt der deklarierte Parameter?

Ein Schema-Parameter ist ein Versprechen. Diese Prozedur entscheidet, ob er
eingehalten wird — und verhindert den teuersten Fehler dieser Klasse: einen
Parameter „aufraeumen", der zentral doch wirkt.

## Prozedur (in dieser Reihenfolge)

1. **Schema lesen, rekursiv.** Die drei Domaenen speichern Schemas verschieden
   (`{KEY: {…, parameters: {properties}}}` in `analysis/tools/schemas_data.json`,
   `[{name, schema: {parameters: {properties}}}]` in den beiden `data/tool_schemas.json`).
   Ein Walker ueber alle `properties`-Dicts findet jede Deklaration; ein geratener
   Pfad aendert nur eine von drei Domaenen.
2. **Handler lesen.** `args.get("<parameter>")`. Fehlt er hier, ist das noch kein
   Beweis — nur ein Verdacht.
3. **Repo-weit nach dem Namen suchen** (`search_files` ueber `*.py`). Wrapper,
   Decorators, `register()` und `__init__.py` mitpruefen. Beispiel: `response_format`
   wurde von keinem Handler gelesen, aber `_wrap_response_format` in `scout/__init__.py`
   filtert die Antwort, sobald das Schema ihn deklariert. Er war nie tot.
4. **Wirkungstest lesen — vor dem Entfernen.** Gibt es einen Test, der die Wirkung
   behauptet (hier: `concise` ist kleiner als `detailed`)? Dann ist der Parameter
   bewiesen und der Befund falsch. Gibt es keinen, ist das Fehlen ein Befund fuer
   sich (die Suite kann tote Parameter nicht von lebenden unterscheiden).
5. **Erst danach entscheiden:** implementieren oder Deklaration entfernen. Nie
   umgekehrt — ein entfernter Parameter, der zentral wirkt, schaltet eine Funktion
   still ab, und die Suite meldet es erst danach.

## Falltabelle aus dem eigenen Plugin

| Befund | Wahrheit | Konsequenz |
|---|---|---|
| `verify` aendert keinen Status | stimmte: der Handler baute nur eine Anleitung | Status setzen + persistieren, Zaehler (`verified_findings`, `remaining_open`) zurueckgeben |
| `preset` unerreichbar | stimmte: `required: ["patterns"]` liess den Pfad nie zu | Schema auf `required: ["session_id"]`, Handler prueft `patterns oder preset` |
| `group_by=status` liefert nichts | stimmte: der Zweig fehlte, der Report endete nach der Severity-Uebersicht | vierter Zweig + Validierung unbekannter Werte |
| `response_format` in 17/18 tot | **falsch**: zentraler Wrapper in `__init__.py` | nichts entfernen; Test dokumentiert Deklaration + Wrapper |

Die drei echten Faelle haben eines gemeinsam: der Parameter war deklariert, der
Pfad endete vor der Wirkung. Der vierte Fall zeigt die Gegenprobe — ohne
repo-weite Suche haette das „Aufraeumen" eine Funktion abgeschaltet.

## Antwort-Envelope nicht ueberschreiben

Handler liefern `{"status": "ok", …}`. Ein Feld `status` im Nutz-Payload
ueberschreibt es, und jeder Aufrufer, der auf `status == "ok"` prueft, bricht.
Finding-Felder deshalb qualifizieren (`finding_status`), nicht den Envelope-Key
wiederverwenden.

## Handler-Tests gegen den echten Core, nicht gegen Fakes

Ein Fake-Modul zertifiziert die Annahme des Testautors. Zwei Muster, die sich
bewaehrt haben:

- **Echter Core, temporaere Pfade.** `monkeypatch.setattr` auf `SESSIONS_DIR`,
  `DATA_DIR`, `PATTERNS_DIR` in *allen* Submodulen (`model`, `persistence`,
  `patterns`, `tracking`) **und** auf `base._CORE_MODULE`, damit die Handler den
  echten Core treffen. `PLUGIN_DIR` bleibt der echte Root (von dort kommen
  `patterns_data.json` und die Presets), gescannt wird explizit der tmp-Pfad.
- **Presets brauchen `init_patterns()`.** Ohne Initialisierung ist die
  Preset-Bibliothek leer und der Scan antwortet `Unbekanntes Preset … Verfuegbar: `
  — das sieht wie ein Handler-Fehler aus, ist aber eine fehlende Fixture-Zeile.

## Einzelne Properties exakt zurueckholen

Wenn ein Schema-Block versehentlich entfernt wurde und die Datei sonst schon
Aenderungen traegt, nicht `git checkout` auf die ganze Datei (das verwirft die
gewollten Aenderungen). Stattdessen:

```python
head = json.loads(subprocess.run(["git", "-C", root, "show", f"HEAD:{rel}"],
                                 capture_output=True, text=True, check=True).stdout)
# Pfade aller properties-Dicts mit dem Parameter aus HEAD sammeln
# (rekursiv), dann dieselben Pfade in der aktuellen Datei befuellen
```

Das stellt genau die entfernten Bloecke wieder her und laesst Preset-/Text-Fixes
unberuehrt. `indent=2` ist bei allen drei Schema-Dateien idempotent — kein
Reformat-Diff.
