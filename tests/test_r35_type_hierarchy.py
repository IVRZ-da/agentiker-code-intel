"""R35-L1/L2: type_hierarchy findet die Zielklasse und den AST-Fallback wieder.

L1: ``lsp/tools_core.py:843`` importierte ``from .code_tools`` — dieses Modul
existiert im Paket ``code_intel.lsp`` nicht. Der ImportError verschwand in
``except Exception`` + ``logger.debug``, deshalb antwortete der Op fuer Python
und TypeScript immer mit ``(none)/(none)``.

L2: ``_find_target_class_name`` suchte den Zielnamen mit dem ``extends``-Query,
der nur ``class X(Base):`` matcht — Wurzelklassen (``class Base:``) wurden nie
gefunden, und genau die haben Subklassen.
"""
from __future__ import annotations


import pytest

from code_intel.tools.type_hierarchy import _class_name_at_line


def _hierarchy(path, line):
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    return code_type_hierarchy_tool(str(path), line)


@pytest.fixture()
def tree(tmp_path):
    f = tmp_path / "inh.py"
    f.write_text(
        "class Base:\n"
        "    pass\n"
        "\n"
        "\n"
        "class Child(Base):\n"
        "    pass\n"
        "\n"
        "\n"
        "class Grand(Child):\n"
        "    pass\n",
        encoding="utf-8",
    )
    return f


# ── L1: der AST-Pfad ist erreichbar ───────────────────────────────────

def test_ast_fallback_is_reachable(tree):
    out = _hierarchy(tree, 5)
    assert "via AST analysis" in out, out
    assert "(none)" not in out.split("Subtypes")[0], out


def test_import_cycle_does_not_break_lsp_module():
    """Der falsche relative Import haette hier einen ImportError geworfen."""
    from code_intel.lsp import tools_core  # noqa: F401

    from code_intel.code_tools import (
        _ast_type_hierarchy_subtypes,
        _ast_type_hierarchy_supertypes,
    )

    assert callable(_ast_type_hierarchy_supertypes)
    assert callable(_ast_type_hierarchy_subtypes)


# ── L2: Wurzelklassen werden gefunden ─────────────────────────────────

def test_root_class_lists_its_subtypes(tree):
    out = _hierarchy(tree, 1)
    subtypes = out.split("Subtypes")[1]
    assert "Child" in subtypes, out
    assert "(none)" not in subtypes, out


def test_child_lists_super_and_subtypes(tree):
    out = _hierarchy(tree, 5)
    supers, subs = out.split("Subtypes")
    assert "Base" in supers, out
    assert "Grand" in subs, out


def test_leaf_class_has_no_subtypes(tree):
    out = _hierarchy(tree, 9)
    subs = out.split("Subtypes")[1]
    assert "(none)" in subs, out


def test_class_name_at_line_finds_root_class(tree):
    from code_intel.tools.language import _get_parser

    parser = _get_parser("python")
    source = tree.read_bytes()
    parsed = parser.parse(source)
    assert _class_name_at_line(parsed, source, 1) == "Base"
    assert _class_name_at_line(parsed, source, 5) == "Child"
    assert _class_name_at_line(parsed, source, 2) is None
