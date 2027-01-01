"""R57-05: LSP-Datei-Ops auf einem Verzeichnis melden "is a directory, not a file".

R56-29 hatte directory_message nur in completion/definition und den
Heuristik-Fallbacks; hover/highlight/inlay_hints/document_symbols/
type_hierarchy/signatures meldeten Sprachfehler oder status ok + leer.
"""

from __future__ import annotations

import importlib

import pytest

OPS = [
    ("lsp.tools_handler", "code_hover_tool", {"line": 1}),
    ("lsp.tools_core", "code_highlight_tool", {"line": 1}),
    ("lsp.tools_core", "code_document_symbols_tool", {}),
    ("lsp.tools_core", "code_type_hierarchy_tool", {"line": 1}),
    ("lsp.tools_core", "code_inlay_hints_tool", {}),
    ("lsp.extra.signatures", "code_signatures_tool", {"line": 1}),
]


@pytest.mark.parametrize(
    ("mod", "fn", "kw"), OPS, ids=[f"{item[1]}" for item in OPS]
)
def test_lsp_op_auf_verzeichnis_meldet_directory(tmp_path, mod, fn, kw):
    module = importlib.import_module("code_intel." + mod)
    (tmp_path / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = getattr(module, fn)(str(tmp_path), **kw)
    assert "is a directory, not a file" in str(out), str(out)[:300]


def test_lsp_op_auf_datei_bleibt_erlaubt(tmp_path):
    from code_intel.lsp import tools_core

    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    out = tools_core.code_document_symbols_tool(str(f))
    assert "is a directory, not a file" not in str(out)
