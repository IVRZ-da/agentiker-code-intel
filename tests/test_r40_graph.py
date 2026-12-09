"""R40 Lane C — Import-Graph-Phantomkanten (C01) + Type-Hierarchy (C02–C04).

Jeder Test ist mit zurueckgedrehtem Fix rot:
- C01: `from .helpers import thing` erzeugte eine Kante auf thing.py und damit
  einen falschen Zyklus; `from . import c as cc` verlor die Kante auf c.py.
- C02: `abstract class A implements I` lieferte None, mit extends nur die
  extends-Basis.
- C03: das `kind` einer Basis stammte vom Kindknoten.
- C04: qualifizierte Subscript-Basen (`typing.Generic[T]`, `a.b.Base[T]`)
  wurden nicht erkannt.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def _skip_unless_parser(lang_key: str) -> None:
    try:
        from code_intel.tools.language import _get_language, _get_parser

        if _get_language(lang_key) is None or _get_parser(lang_key) is None:
            pytest.skip(f"tree-sitter {lang_key} parser not available")
    except Exception:  # pragma: no cover — Grammatik fehlt
        pytest.skip(f"tree-sitter {lang_key} grammar not installed")


def _build_graph(root: Path):
    from code_intel._import_graph import ImportGraph

    g = ImportGraph(str(root))
    g.scan()
    g.parse_all()
    return g


def _by_name(graph) -> dict:
    return {Path(k).name: {Path(v).name for v in vs} for k, vs in graph.graph.items()}


# ── C01: from-Import eines NAMENS ist keine Modul-Kante ─────────────────────
def test_from_module_attr_creates_no_phantom_sibling_edge(tmp_path):
    pkg = tmp_path / "p"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "helpers.py").write_text("thing = 1\n", encoding="utf-8")
    (pkg / "views.py").write_text(
        "from .helpers import thing\n\n\ndef render():\n    pass\n", encoding="utf-8"
    )
    (pkg / "thing.py").write_text("from .views import render\n", encoding="utf-8")

    graph = _build_graph(tmp_path)
    edges = _by_name(graph)

    assert edges["views.py"] == {"helpers.py"}, edges
    assert "thing.py" not in edges["views.py"]
    # Vorher: views -> thing und thing -> views war ein Phantom-Zyklus.
    assert graph.find_cycles() == [], graph.find_cycles()


def test_relative_module_import_with_alias_keeps_edge(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "a.py").write_text("from . import c as cc\n", encoding="utf-8")
    (pkg / "c.py").write_text("x = 1\n", encoding="utf-8")

    from code_intel._import_graph import parse_imports_in_file

    imports = parse_imports_in_file(str(pkg / "a.py"))
    assert "./c" in imports, imports

    edges = _by_name(_build_graph(tmp_path))
    # "./c" muss als Kante ankommen; "." loest auf das Paket-__init__.py auf.
    assert edges["a.py"] == {"c.py", "__init__.py"}, edges


def test_from_import_names_do_not_become_edges(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "a.py").write_text(
        "from .b import helper, other\nfrom .b import helper as hh\n", encoding="utf-8"
    )
    (pkg / "b.py").write_text("helper = 1\nother = 2\n", encoding="utf-8")

    from code_intel._import_graph import parse_imports_in_file

    imports = parse_imports_in_file(str(pkg / "a.py"))
    assert ".b" in imports, imports
    assert "./helper" not in imports, imports
    assert "./other" not in imports, imports


# ── C02: abstract class — implements wird mit erfasst ───────────────────────
TS_ABSTRACT = (
    "interface I {}\n"          # 1
    "interface J {}\n"          # 2
    "class Base {}\n"           # 3
    "abstract class A1 implements I {}\n"              # 4
    "abstract class A2 extends Base implements I, J {}\n"  # 5
)


def test_abstract_class_without_extends_finds_implements(tmp_path):
    _skip_unless_parser("typescript")
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "abs.ts"
    f.write_text(TS_ABSTRACT, encoding="utf-8")
    result = _ast_type_hierarchy_supertypes(str(f), 4)
    assert result is not None
    assert [r["name"] for r in result] == ["I"], result


def test_abstract_class_extends_and_implements_both_found(tmp_path):
    _skip_unless_parser("typescript")
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "abs.ts"
    f.write_text(TS_ABSTRACT, encoding="utf-8")
    result = _ast_type_hierarchy_supertypes(str(f), 5)
    assert result is not None
    assert {r["name"] for r in result} == {"Base", "I", "J"}, result


# ── C03: kind beschreibt die BASIS, nicht das Kind ──────────────────────────
TS_KINDS = (
    "interface Root {}\n"       # 1
    "class Base {}\n"           # 2
    "class Kid implements Root {}\n"        # 3
    "interface I2 extends Base {}\n"        # 4
    "const E = class extends Base {};\n"    # 5
)


def test_interface_base_is_labelled_interface(tmp_path):
    _skip_unless_parser("typescript")
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "kinds.ts"
    f.write_text(TS_KINDS, encoding="utf-8")
    result = _ast_type_hierarchy_supertypes(str(f), 3)
    assert result and result[0]["name"] == "Root", result
    assert result[0]["kind"] == "interface", result


def test_class_base_is_labelled_class(tmp_path):
    _skip_unless_parser("typescript")
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "kinds.ts"
    f.write_text(TS_KINDS, encoding="utf-8")
    assert _ast_type_hierarchy_supertypes(str(f), 4)[0]["kind"] == "class"
    assert _ast_type_hierarchy_supertypes(str(f), 5)[0]["kind"] == "class"


def test_unknown_base_keeps_class_default(tmp_path):
    """Gegenprobe: Basis ausserhalb der Datei → kind bleibt gesetzt ('class')."""
    _skip_unless_parser("python")
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "foo.py"
    f.write_text("class Foo(Bar): pass\n", encoding="utf-8")
    result = _ast_type_hierarchy_supertypes(str(f), 1)
    assert result is not None
    assert result[0]["kind"] == "class"


# ── C04: qualifizierte Subscript-Basis ──────────────────────────────────────
PY_SUBSCRIPT = (
    "import typing\n"                    # 1
    "class X(typing.Generic[T]):\n"      # 2
    "    pass\n"
    "class Y(a.b.Base[T], Z):\n"         # 4
    "    pass\n"
)


def test_qualified_subscript_base_is_found(tmp_path):
    _skip_unless_parser("python")
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "sub.py"
    f.write_text(PY_SUBSCRIPT, encoding="utf-8")

    x = _ast_type_hierarchy_supertypes(str(f), 2)
    assert x is not None
    assert [r["name"] for r in x] == ["typing.Generic"], x

    y = _ast_type_hierarchy_supertypes(str(f), 4)
    assert y is not None
    assert {r["name"] for r in y} == {"a.b.Base", "Z"}, y
