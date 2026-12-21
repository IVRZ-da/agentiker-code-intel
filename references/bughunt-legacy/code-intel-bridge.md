# Bruecke Scout -> code_intel (Setzung ab 0.6.42)

## Die Kette

`analysis/*` ruft code_intel ueber die alten Einzelnamen auf
(`code_symbols`, `code_diagnostics`, `code_overview`). Drei Schichten muessen
zusammenpassen:

1. **Alias** (`shared/tool_alias.py`): `code_symbols` -> `code_search` + `op=symbols`.
   Umschreiben passiert nur, wenn der Alias-Zielname existiert und der alte
   Name **nicht** — im Legacy-Modus (`CODE_INTEL_NAMESPACES=0`) bleibt alles.
2. **JSON-Schalter** (`analysis/tools/base.py::_call_tool`): sendet
   `format="json"`. Dreistufige Leiter bei `unexpected keyword argument`:
   `format` -> `_raw` -> ohne Schalter. Ohne diesen Schalter kam ein Rich-Panel
   zurueck, `json.loads` scheiterte, `_summarize_symbols("panel-text")` gab `[]`
   — Scout meldete "0 Symbole" statt eines Fehlers.
3. **Summarizer** (`_summarize_symbols`): verkraftet Liste, `{"symbols": [...]}`
   und `{"results": [...]}`; String -> `[]` (bewusst, siehe Test).

## Pruefen

```bash
# ohne Hermes, prueft Alias + JSON + Symbolzahl
~/.hermes/hermes-agent/venv/bin/python ~/.hermes/scripts/code_intel_bridge_check.py
# muss exit 0 liefern und symbols >= 5

# Unit-Ebene
cd ~/.hermes/plugins/scout
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python -m pytest tests/test_code_intel_bridge.py -q
```

`analysis inspect` auf eine Python-Datei mit >5 Symbolen muss `count > 0`
liefern. Vor dem Fix war das immer 0 — das ist die Regression, die der Test
`test_code_intel_bridge.py` und der Bridge-Check abfangen.

## Fallstricke

- `resolve_tool_call` schreibt **nicht** um, wenn das Praedikat beide Namen
  fuer vorhanden haelt. Test-Praedikate muessen nur die sieben Dispatcher
  kennen, sonst testet man den Legacy-Pfad.
- `bughunt/bughunt_scanrunner.py` liess 13 Patterns mit
  `scan_type="code_search"` als **grep** laufen, obwohl `scan_query` ein Regex
  war (code_search ist ein AST-Tool). Seit 0.6.12 heissen die 11 Regex-Patterns
  `grep` — Label und Ausfuehrung stimmen; `code_search` bleibt nur als Altform
  fuer Custom-Patterns in user-Daten erlaubt. `test_library_has_no_mislabelled_code_search`
  haelt den Rueckfall auf.
- **Zwei Patterns waren strukturell kaputt:** C021/C024 hatten in `scan_query`
  den *Tool-Namen* stehen (`code_duplicates`, `code_unused_finder`). Der grep-Scan
  suchte damit nach dem Wort "code_duplicates" im Quellcode — jahrelang 0 Funde,
  ohne Fehlermeldung. Regel: `scan_query` muss ein suchbarer Ausdruck sein; soll
  ein Werkzeug laufen, braucht es einen eigenen `scan_type`, der in
  `_CODE_INTEL_SCAN_MAP` (tool, op, kwargs, finding_extractor) steht. Die
  Extraktoren gegen die *echten* Rueckgabeformen bauen (`duplicates[].functions[]`,
  `files[].unused[]`) und mit leerem/`None`-Payload testen.
- `_run_code_intel_scan` sendet jetzt explizit `format="json"`. Der Default ist
  zwar JSON, aber ein spaeterer Default-Wechsel wuerde die Scans sonst wieder
  still in Panel-Text kippen.
