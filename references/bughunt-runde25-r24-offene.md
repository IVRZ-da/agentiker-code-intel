# Runde 25 — die drei offenen Punkte aus Runde 24

R24-Notiz: „TS: `export default class X` und `declare module` nicht geprüft · Python-Klasse mit
`__slots__`/Dataclass-Feldern als Symbole? · `git_blame ref` (P4, seit R23 offen)."

Proben: `~/.hermes/cache/scratch/r25/probe_symbols.py` (Log `probe_symbols.log`).

### 1. `export default class` / `declare module` — hält

`export default class Foo { x = 1 }` → `Foo class`, `export default function bar` →
`bar function`, `namespace NS { export const inner = 1 }` → `NS module` + `inner variable`.
Beides über den bestehenden `export_statement`/`class_declaration`-Pfad abgedeckt, keine Lücke.

Offen bleibt `declare`: siehe Punkt 2.

### 2. `declare const X: string` und Python-Dataclass/`__slots__` — ein Befund, ein Fehlalarm

`declare const DECL: string;` → **kein Symbol**. In tree-sitter-typescript ist das
`ambient_declaration` → `lexical_declaration`; der R24-01-Block verlangt `program` oder
`export_statement` als Elternteil, `ambient_declaration` fehlt (R25-05).

Python: `@dataclass class C` liefert `C class` **plus** die Felder `a`, `b` als `variable`;
`class S` mit `__slots__ = ("y",)` liefert `__slots__ variable` (der Slot-Name `y` nicht —
erwartbar, `__slots__` ist ein Attribut, keine Deklaration). Kein Befund.

### 3. `git_blame ref` — kein Befund, Feature-Lücke

`tools/blame.py:122` signiert `code_git_blame_tool(path, line=0, limit=50)` — es gibt keinen
`ref`-Parameter. `tools/op_meta.py:106` bewirbt für `git_blame` nur `path` (required) und
`limit`,`line` (optional). Das ausgelieferte Schema verspricht also nichts, was der Handler
abweist: **kein Vertragsfehler**. `git_blame` kann nur den Arbeitsstand blamen; Blame auf
Tag/Commit bleibt ein Feature-Wunsch (P4), kein Bug.
