"""R56-25/29/31: completion-Leerpfade, Datei-Ops mit Verzeichnis, context_lines/character.

- R56-25: ``completion``-Leerpfade lieferten ``character: null`` ohne ``character_defaulted``.
- R56-29: Datei-Ops mit Verzeichnis als ``path``: teils ``status ok`` + leere Liste,
  teils ``not_regular`` statt "is a directory".
- R56-31: ``context_lines < 0`` und ``character < 1`` waren unvalidiert.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def ns_specs():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools,
                               code_intel._register_bughunt)
    return {s["name"]: s["handler"] for s in ns.build_tool_specs(catalog)}


@pytest.fixture(scope="module")
def legacy():
    import code_intel

    class _Ctx:
        def __init__(self):
            self.tools: dict[str, dict] = {}

        def register_tool(self, name=None, **kw):
            self.tools[name] = kw

    ctx = _Ctx()
    code_intel._register_ast_tools(ctx)
    return {n: t["handler"] for n, t in ctx.tools.items()}


def _json(out) -> dict:
    if isinstance(out, dict):
        return out
    return json.loads(out)


def test_char_fields_nie_null():
    completion = importlib.import_module("code_intel.lsp.extra.completion")
    assert completion._char_fields(None) == {"character": 1, "character_defaulted": True}
    assert completion._char_fields(7) == {"character": 7, "character_defaulted": False}


def test_refactor_context_lines_negativ_wird_abgelehnt(ns_specs, tmp_path):
    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    out = _json(ns_specs["code_edit"]({
        "op": "refactor", "path": str(f), "pattern": "return 1",
        "rewrite": "return 2", "context_lines": -1, "fmt": "json",
    }))
    assert out.get("status") == "error", out
    assert "context_lines" in json.dumps(out), out


def test_blast_radius_character_negativ_wird_abgelehnt(ns_specs, tmp_path):
    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n\n\ndef g():\n    return f()\n", encoding="utf-8")
    out = _json(ns_specs["code_graph"]({
        "op": "blast_radius", "path": str(f), "line": 1, "character": -1, "fmt": "json",
    }))
    assert out.get("status") == "error", out
    assert "character" in json.dumps(out), out


def test_character_null_ist_gueltig_default(ns_specs, tmp_path):
    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    out = _json(ns_specs["code_graph"]({
        "op": "blast_radius", "path": str(f), "line": 1, "fmt": "json",
    }))
    assert out.get("status") != "error", out


def test_lsp_datei_op_mit_verzeichnis_meldet_is_a_directory(tmp_path):
    definition = importlib.import_module("code_intel.lsp.extra.definition")
    (tmp_path / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = definition.code_type_definition_tool(str(tmp_path), line=1)
    assert "is a directory, not a file" in str(out), out[:300]


def test_ast_fallback_meldet_verzeichnis_statt_unbekannter_sprache(tmp_path):
    heuristics = importlib.import_module("code_intel.lsp.heuristics")
    (tmp_path / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = heuristics._ast_fallback_definition(str(tmp_path), 1, None, None)
    assert "is a directory, not a file" in str(out), str(out)[:300]
    out2 = heuristics._ast_fallback_references(str(tmp_path), 1, None, None)
    assert "is a directory, not a file" in str(out2), str(out2)[:300]


def test_verzeichnis_op_mit_verzeichnis_bleibt_erlaubt(legacy, tmp_path):
    (tmp_path / "m.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    out = legacy["code_search"]({"path": str(tmp_path), "pattern": "alpha", "fmt": "json"})
    text = out if isinstance(out, str) else json.dumps(out)
    assert "is a directory, not a file" not in text, text[:300]
    assert "alpha" in text
