# Bughunt Runde 8 — Welle 1 (Abschluss)

**Session:** `8853ba1f-a1d` · Projekt `/home/jo/.hermes/plugins/code_intel` · Release `0.6.54`

## Ausgangslage

Die Session vom 2026-11-30 enthielt 76 Findings: **71 als `false_positive`
triagiert**, **5 offen** — alle P1. 64 der 71 False Positives stammen aus
`tests/test_code_security.py`, also aus Testdaten mit absichtlich eingebauten
Schwachstellen. Der Scanner prüft `tests/` mit und erzeugt dort systematisch
Rauschen.

## Die fünf offenen P1 — erledigt

| ID | Befund | Fix | Beleg |
|---|---|---|---|
| R8-01 | Agent ohne AST-Pakete, falscher Reparaturhinweis | aktive Runtime-venv installiert; `_dep_hint.py` als eine Quelle | `tests/test_dep_hint.py`, Live-Aufruf |
| R8-02 | `batch_refactor`-Fallback korrumpiert Code | Codefragmente wörtlich, `$`-Metavars abgelehnt | `tests/test_batch_refactor_fallback.py` |
| R8-03 | `dependency_graph` kann kein JSON liefern | Enum `mermaid/tree/json` | `tests/test_code_dependency_graph.py` |
| R8-04 | `overview <dir>` zerstört den JSON-Kanal | eigener JSON-Zweig mit `files`/`count` | `tests/test_output_mode.py` |
| R8-05 | Caps werden nirgends durchgesetzt | `caps_for()` im Dispatch wirksam | `tests/test_output_cap.py` |

## R8-01 — was der Befund nicht wusste

Der Befund nannte „Runtime ohne `hermes pm repair`“. Tatsächlich hat
`hermes pm repair` **gelaufen** und in die *recorded* Umgebung
`installs/…/environments/b493e49d…/venv` geschrieben. Aktiv war aber
`installs/…/environments/2db09014…/venv` — sie steht als **erster**
`site-packages`-Pfad in `sys.path` und entscheidet damit über jeden Import.

Prüfregel für die Zukunft:

```bash
python3 - <<'PY'
import sys
print([p for p in sys.path if p.endswith("site-packages")])
PY
```

Die erste Zeile mit `/venv/` ist die Umgebung, in die installiert werden muss.
`sys.prefix` zeigt dagegen die Basis-Runtime und ist irreführend.

Nach der Installation in die aktive venv war `code_search op=overview` **sofort**
funktionsfähig — ohne Neustart.

## Umgebungs-Fallstrick (wichtig für Testläufe)

In einer Hermes-Session zeigt `PYTHONPATH` auf die aktive 3.14-venv. Die
Test-Suite läuft mit `~/.hermes/hermes-agent/venv` (Python 3.13). Seit dort
`tree_sitter` liegt, importiert 3.13 das 3.14-Paket und scheitert an
`tree_sitter._binding` (cpython-314 passt nicht zu 3.13). Tests deshalb mit
sauberer Umgebung starten:

```bash
env -u PYTHONPATH ~/.hermes/hermes-agent/venv/bin/python3 -m pytest -q
```

## Empfehlung für Runde 9

1. **Security-Scan ohne `tests/`** — 64 von 71 False Positives entfallen damit.
2. **`hermes pm repair` prüfen** — es repariert die recorded, nicht die aktive
   venv. Entweder Hermes-Bug melden oder `_dep_hint.active_venv()` als
   Korrektur verwenden.
3. **Altsession `8e4bafbc-401` schließen** (25.11., 68 false_positive, 8 fixed) —
   sie ist ein Duplikat derselben Hunt auf demselben Projektstand.
