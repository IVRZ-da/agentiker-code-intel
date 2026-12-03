# R19 Welle 1 — Sprachgrenzfälle (symbols / references / impact)

Stand 0.6.73. Frischprozess-Dispatch (`build_catalog` + `build_tool_specs`),
Fixture-Quellen `fx/ground/`, Skript `probe_w1.py`, Rohausgabe `w1.log`/`w1b.log`.

## Prüfumfang

Drei Ground-Truth-Dateien mit absichtlich unangenehmen Konstrukten:

| Datei | Konstrukte |
|---|---|
| `py_edge.py` | Dekoratoren, verschachtelte Klasse, Property/staticmethod/classmethod, async, Lambda, bedingte Definition, metaclass, Walrus, Closure |
| `ts_edge.ts` | generische `abstract class`, Private-Feld, statische Methode, Overloads, generische Arrow, `namespace`, `enum`, `export default class` |
| `go_edge.go` | Interface, Pointer-Receiver, Embedding, Generics (Struct + Func), anonyme Funktion |

Zusätzlich 6 TS-Minimalvarianten (`ts_v1`…`ts_v6`) zur Isolation.

## Befund R19-04 (P2, gefixt)

| Variante | vorher | nachher |
|---|---|---|
| `export class Plain` | 2 Symbole | 2 |
| `export abstract class Abstract` | **0** | 2 |
| `abstract class NoExport` | **0** | 1 |
| `export default abstract class` | **0** | 1 |
| `export declare class Declared` | 1 | 1 |
| `export namespace NSx` | nur `f`, kein `NSx` | 2 |

Ursache: `abstract_class_declaration`, `internal_module` und `module` sind
eigene tree-sitter-Knotentypen; `tools/symbol_queries.py` kannte nur
`class_declaration`. Empirisch belegt mit einer Knotentyp-Ausgabe
(`probe_ts.py`).

Nach dem Fix erscheinen `Base` (Zeile 11) und `NS` (Zeile 37) in
`ts_edge.ts`; ihre `kind` ist noch `symbol`, weil `_NODE_KIND_MAP` die neuen
Typen nicht kennt (P4, offen).

## Befund R19-07 (P2, offen)

`code_lsp op=references` auf Go-Methoden:

| Probe | Ergebnis |
|---|---|
| `func (b *Base) Area` (Zeile 13) | 2 Treffer, beide die Definitionszeile |
| `func (s Square) Area` (Zeile 20) | 3 Treffer, alle die Definitionszeile |
| Aufrufstelle `s.Area()` (Zeile 36) | **nicht gefunden** |
| Zeile 20 `character=16` | 0 Treffer + Log `JSON-RPC error 0: no identifier found` |
| Zeile 36 `character=14` | 0 Treffer + Log `column is beyond end of line` |
| Log (Python-Pfad) | `JSON-RPC -32700: cannot unmarshal number -1 into Position.character` |

Zwei Sachverhalte: der Client schickt `character: -1` (Server lehnt ab), und
der Go-Server unterscheidet Methoden mit gleichem Namen nicht nach Receiver —
`Base.Area` und `Square.Area` sind nicht trennbar. `code_graph op=callers`
erbt das.

## Prüfnegativ (kein Befund)

- Python-Symbole vollständig bis auf Instanzattribute aus `self.x = …`
  (`value` fehlt, `attr` ist da). `references` löst `self.value` korrekt auf
  (Zeile 25 ↔ 29), nur die Symbol-Liste ist unvollständig → P4, offen.
- Kommentare und String-Literale werden beim Rename **nicht** angefasst
  (`label = "old_func"` und `# old_func:` blieben), Teilwort `old_func_2`
  ebenfalls nicht — korrekt.
- Go-, TS- und Python-Zeilennummern stimmen in allen Fixtures.

## Prüfmatrix-Ergebnis

24 von 27 Symbol-Erwartungen vorher erfüllt, 21 nachher (die drei
TS-Varianten kamen hinzu; `self.x`-Attribute und Go-Typ-Kinds bleiben offen).
