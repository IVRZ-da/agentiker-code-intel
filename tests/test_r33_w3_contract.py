"""R33-W3: Vertragskorrekturen (Generik-Split, Diagramm-Symbol, Test-Fallback, Kanten)."""
from __future__ import annotations

import json
from contextlib import contextmanager

from code_intel import _fmt


@contextmanager
def json_mode():
    token = _fmt.set_output_mode("json")
    try:
        yield
    finally:
        _fmt.reset_output_mode(token)


def test_split_top_level_keeps_generics():
    from code_intel.tools.export import _split_top_level

    assert _split_top_level("a: dict[str, int], b: int") == ["a: dict[str, int]", " b: int"]
    assert _split_top_level("x: Callable[[int, str], bool], y: int") == [
        "x: Callable[[int, str], bool]",
        " y: int",
    ]
    assert _split_top_level('s: str = "a,b"') == ['s: str = "a,b"']


def test_docstring_parameters_keep_generic_types(tmp_path):
    from code_intel.tools.export import code_docstring_generate_tool

    f = tmp_path / "m.py"
    f.write_text("def f(a: dict[str, int], b: int) -> None:\n    pass\n", encoding="utf-8")
    with json_mode():
        data = json.loads(code_docstring_generate_tool(str(f), 1))
    names = [p["name"] for p in data["parameters"]]
    assert names == ["a", "b"], data["parameters"]
    assert data["parameters"][0]["type"].startswith("dict[str")


def test_diagram_symbol_keeps_explicit_name(tmp_path):
    from code_intel.tools.diagram import code_diagram_symbol_tool

    f = tmp_path / "d.py"
    f.write_text(
        "def zipfe():\n    return 1\n\n\ndef caller():\n    return zipfe()\n",
        encoding="utf-8",
    )
    with json_mode():
        out = code_diagram_symbol_tool(str(f), line=1, symbol="zipfe")
    assert "zipfe" in out
    assert "Call Graph: d" not in out


def test_tests_for_symbol_uses_text_fallback(tmp_path, monkeypatch):
    from code_intel.tools import test_coverage as tc

    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "src" / "mod.py").write_text("def zipfe():\n    return 1\n", encoding="utf-8")
    (repo / "tests" / "test_mod.py").write_text(
        "from src.mod import zipfe\n\n\ndef test_zipfe():\n    assert zipfe() == 1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(tc, "_tests_find_references", lambda *a, **kw: {})

    with json_mode():
        data = json.loads(tc.code_tests_for_symbol_tool(str(repo / "src" / "mod.py"), line=1))
    assert data["method"] == "text-fallback", data
    assert data["total_tests_found"] >= 1, data
    assert data["test_files"]
