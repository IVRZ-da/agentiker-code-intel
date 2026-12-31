"""Regressionstests Runde 46, Welle 7 — R45-B-03, R45-B-09, R45-B-10.

- B-03: `$A + $B` auf `a + b + c` wurde komplett abgelehnt ("result would not
  parse"); mit `_select_outermost` aus Welle 2 gilt nur noch der aeusserste
  Treffer. Dieser Test haelt das fest.
- B-09: `insert_before`/`insert_after` in tab-indentierten Dateien scheiterten
  mit "unindent does not match any outer indentation level", weil das Pad immer
  aus Leerzeichen bestand.
- B-10: der Elternvergleich in `name_path` lief rueckwaerts — "Outer/Inner/m"
  scheiterte (falsch-negativ) und traf in umgekehrter Verschachtelung das
  falsche Symbol (falsch-positiv).
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev



def _payload(out):
    return json.loads(out) if isinstance(out, str) else out


def _catalog():
    import code_intel as ci
    import code_intel.namespaces as ns

    return ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)


def test_b03_binop_rewrite_applies(tmp_path: Path):
    target = tmp_path / "sum.py"
    target.write_text("x = a + b + c\n", encoding="utf-8")
    out = _catalog()["code_edit"]["handler"](
        {
            "op": "refactor",
            "path": str(target),
            "pattern": "$A + $B",
            "rewrite": "sum2($A, $B)",
            "dry_run": False,
        }
    )
    data = _payload(out)
    assert data["status"] != "error", data
    text = target.read_text(encoding="utf-8")
    assert "sum2(" in text, text
    compile(text, str(target), "exec")


def test_b09_insert_before_keeps_tabs(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "tab.py"
    target.write_text(
        "class C:\n\tdef m(self):\n\t\tx = 1\n\t\treturn x\n", encoding="utf-8"
    )
    data = _payload(
        code_insert_before_tool(
            path=str(target), symbol="C/m", code="y = 2", dry_run=False
        )
    )
    assert data["status"] == "ok", data
    text = target.read_text(encoding="utf-8")
    assert "\ty = 2" in text, repr(text)
    compile(text, str(target), "exec")


def test_b09_insert_after_keeps_tabs(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    target = tmp_path / "tab2.py"
    target.write_text(
        "class T:\n\tdef a(self):\n\t\treturn 1\n", encoding="utf-8"
    )
    data = _payload(
        code_insert_after_tool(
            path=str(target),
            symbol="T/a",
            code="def b(self):\n\treturn 2",
            dry_run=False,
        )
    )
    assert data["status"] == "ok", data
    text = target.read_text(encoding="utf-8")
    assert "\tdef b(self):" in text, repr(text)
    compile(text, str(target), "exec")


def test_b10_nested_name_path_is_found(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    target = tmp_path / "nested.py"
    target.write_text(
        "class Outer:\n    class Inner:\n        def m(self):\n            return 1\n",
        encoding="utf-8",
    )
    data = _payload(
        code_insert_after_tool(
            path=str(target), symbol="Outer/Inner/m", code="x = 1", dry_run=True
        )
    )
    assert data["status"] == "ok", data


def test_b10_reversed_nesting_does_not_match(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    target = tmp_path / "reversed.py"
    target.write_text(
        "class Inner:\n    class Outer:\n        def m(self):\n            return 1\n",
        encoding="utf-8",
    )
    data = _payload(
        code_insert_after_tool(
            path=str(target), symbol="Outer/Inner/m", code="x = 1", dry_run=True
        )
    )
    assert data["status"] == "error", data
    assert "not found" in json.dumps(data, ensure_ascii=False), data
