# Bughunt Runde 12 — Schema gegen Handler (t2)

Datum: 2026-12-02
Frage: Gibt es Felder, die im Schema stehen, aber vom Handler nie gelesen
werden — der Aufrufer setzt einen Parameter, bekommt `status: ok` und der Wert
verschwindet still?

## Methode

1. Alle 7 Namespace-Schemas aus der laufenden Registrierung geholt (103 Felder
   ohne `op`).
2. Für jedes Feld im *gesamten* Produktionscode (96 Dateien, ohne tests/)
   gezählt: Vorkommen als String-Literal und als `.get("<feld>")`.
   Ein Feld, das nur an seiner Deklarationsstelle auftaucht, wäre eine Leiche.
3. Gegenprobe am Tracking, das die Meldung `ignored_fields` erzeugt
   (`namespaces.py:428-487`): nur `get`, `[]`, `in`, `pop`, `setdefault` werden
   mitgezählt. Handler, die `**args`, `dict(args)` oder `args.items()` nutzen,
   würden Felder fälschlich als ungelesen melden.
4. Live-Gegenprobe: 11 Aufrufe über alle sieben Namespaces mit realistischen
   optionalen Feldern.

## Ergebnis

| Prüfung | Befund |
|---|---|
| Felder mit Literal <= 1 und ohne `.get` | **0 von 103** |
| Tracking-Umgehungen (`**args`, `dict(args)`, `.items()`, `copy()`) in tools/ | **0** — Treffer nur in `tools/testgen.py`, wo `args` eine Parameterliste ist, nicht das Payload |
| `help_text`-`required` gegen Legacy-Schema-`required`, 70 Ops | **0 Abweichungen** |
| Falsche `ignored_fields`-Meldungen in 11 Live-Aufrufen | **0** |

Zwei Meldungen sehen auf den ersten Blick falsch aus, sind aber korrekt:

- `code_meta op=export depth=2` -> `ignored_fields: ["depth"]`. `depth` gehört zu
  `op=index` (Union-Schema der Gruppe), `export` liest es nicht.
- `code_edit op=format only_kinds=["quickfix"]` -> `ignored_fields: ["only_kinds"]`.
  `only_kinds` gehört zu `op=action` (LSP-Code-Actions), nicht zu `format`.

Der Dispatcher meldet in beiden Fällen ehrlich statt still zu schlucken — genau
das Verhalten, das R8-40/R10-2 bauen sollte.

## Messfehler, den ich selbst produziert habe

Der erste Lauf meldete eine Abweichung bei `op=search` (help `required: path`,
Schema `required: op`). Ursache war mein Skript: Ich hatte `REG._e["code_search"]`
gelesen — das ist das **Namespace**-Tool (required `["op"]`), nicht das
Legacy-Tool `code_search` im `_CATALOG`. Nach Korrektur: 0 Abweichungen.
Kein Plugin-Fehler.

Verwandter Fallstrick für den nächsten Hunt: Der Registry-Mock muss den
Parameter `name` heißen lassen. Der Host ruft `register(name=...)` als Keyword;
ein Mock mit `def register(self, n, ...)` scheitert mit „missing 1 required
positional argument" und sieht wie „0/7 registered" aus — dieselbe Falle, die
R11-06 schon als Mock-Artefakt entlarvt hat.

## Zwei Fehlermeldungen ohne Handlungsanweisung (P4, keine Bugs)

- `code_graph op=metrics path=<datei>` -> `Not a directory: …/metrics.py`.
  `metrics` erwartet ein Projektverzeichnis. Die Rohmeldung sagt nicht, dass
  hier ein Verzeichnis erwartet wird und welche Ops Datei vs. Verzeichnis wollen.
- `code_git op=timeline path=… max_commits=3` -> `requires line`. Korrekt (der
  Help-Text nennt `required: path, line`), aber `max_commits` wird als „got"
  gelistet statt als „hier nutzlos".

Beides ist bewusst nicht als Finding erfasst: kein Fehlverhalten, nur
Fehlertext-Qualität.

## Fazit

Die Schema-Schicht ist sauber: keine deklarierten Leichen, keine
Tracking-Umgehung, keine falschen Ignorier-Meldungen, Help und Schema stimmen
bei allen 70 Ops überein. Diese Klasse wurde in den Runden 8, 10 und 11
offensichtlich zu Ende abgeräumt — hier ist in Runde 12 nichts mehr zu holen.
