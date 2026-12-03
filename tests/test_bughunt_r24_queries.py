"""R24/R25: jede Sprache hat eine gueltige Query und findet ihre Grundformen.

Die Assertions nennen konkrete Namen und Kinds. Vor R25-09 prueften sie nur
"Namen nicht leer" — das erfuellten die Fixtures ueber ihre function/class-
Symbole auch ohne die R24-01/R24-03-Query-Bloecke (Vakuum-Test).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))

# name -> (dateiname, quelle, erwartete symbole)
FIXTURES = {
    "python": (
        "p.py",
        "class A:\n    def m(self):\n        return 1\n",
        {"A": "class", "m": "method"},
    ),
    "typescript": (
        "p.ts",
        "export class A { m() { return 1; } }\n"
        "export function f(): void {}\n"
        "export const API_URL = '/x';\n"
        "let counter = 0;\n",
        {"A": "class", "f": "function", "API_URL": "variable", "counter": "variable"},
    ),
    "tsx": (
        "p.tsx",
        "export function C(): JSX.Element { return <div/>; }\n"
        "export const META = { title: 'x' };\n"
        "declare const DECL: string;\n",
        {"C": "component", "META": "variable", "DECL": "variable"},
    ),
    "javascript": (
        "p.js",
        "class A { m() { return 1; } }\nfunction f() {}\nlet B = 2;\n",
        {"A": "class", "f": "function", "B": "variable"},
    ),
    "go": (
        "p.go",
        "package m\n\nfunc F() int { return 1 }\n\ntype T struct{ A int }\n\n"
        "type Named int\n\nconst C = 2\n",
        {"F": "function", "T": "struct", "Named": "type", "C": "constant"},
    ),
    "rust": (
        "p.rs",
        "pub fn f() -> i32 { 1 }\npub struct S { a: i32 }\n",
        {"f": "function", "S": "struct"},
    ),
    "java": ("P.java", "class P { void m() {} }\n", {"P": "class"}),
}


def _syms(d: Path):
    from code_intel.tools.symbols import code_symbols_tool

    return json.loads(code_symbols_tool(path=str(d), _raw=True))


@pytest.mark.parametrize("lang", sorted(FIXTURES))
def test_sprache_findet_symbole(tmp_path: Path, lang):
    from code_intel.tools.symbol_queries import _SYMBOL_QUERIES

    if lang not in _SYMBOL_QUERIES:
        pytest.skip(f"{lang} hat keine Query")
    name, content, expected = FIXTURES[lang]
    (tmp_path / name).write_text(content, encoding="utf-8")
    d = _syms(tmp_path)
    got = {s["name"]: s["kind"] for f in d.get("results", []) for s in f["symbols"]}
    assert got, f"{lang}: keine Symbole gefunden"
    for sym, kind in expected.items():
        assert got.get(sym) == kind, f"{lang}: {sym}={got.get(sym)!r}, erwartet {kind!r} ({got})"
    # kein Symbol darf den Sammel-Kind behalten
    assert "symbol" not in set(got.values()), f"{lang}: unklassifiziertes Kind {got}"
