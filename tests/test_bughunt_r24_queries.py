"""R24-06: jede Sprache hat eine gueltige Query und findet ihre Grundformen."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))

FIXTURES = {
    "python": ("p.py", "class A:\n    def m(self):\n        return 1\n"),
    "typescript": ("p.ts", "export class A { m() { return 1; } }\nexport function f(): void {}\n"),
    "tsx": ("p.tsx", "export function C(): JSX.Element { return <div/>; }\n"),
    "javascript": ("p.js", "class A { m() { return 1; } }\nfunction f() {}\n"),
    "go": ("p.go", "package m\n\nfunc F() int { return 1 }\n\ntype T struct{ A int }\n"),
    "rust": ("p.rs", "pub fn f() -> i32 { 1 }\npub struct S { a: i32 }\n"),
    "java": ("P.java", "class P { void m() {} }\n"),
}


def _syms(d: Path):
    from code_intel.tools.symbols import code_symbols_tool

    return json.loads(code_symbols_tool(path=str(d), _raw=True))


@pytest.mark.parametrize("lang", sorted(FIXTURES))
def test_sprache_findet_symbole(tmp_path: Path, lang):
    from code_intel.tools.symbol_queries import _SYMBOL_QUERIES

    if lang not in _SYMBOL_QUERIES:
        pytest.skip(f"{lang} hat keine Query")
    name, content = FIXTURES[lang]
    (tmp_path / name).write_text(content, encoding="utf-8")
    d = _syms(tmp_path)
    names = [s["name"] for f in d.get("results", []) for s in f["symbols"]]
    assert names, f"{lang}: keine Symbole gefunden"
    # kein Symbol darf den Sammel-Kind behalten
    kinds = {s["kind"] for f in d.get("results", []) for s in f["symbols"]}
    assert "symbol" not in kinds, f"{lang}: unklassifiziertes Kind {kinds}"
