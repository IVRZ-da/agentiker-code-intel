"""Fehlerpfade fuer fehlende AST-Abhaengigkeiten (Bughunt Runde 8, R8-01/R8-D2).

Vorher empfahlen vier Fehlerpfade ``uv pip install 'hermes-agent[code-intel]'``,
ein fuenfter (``overview``) nannte gar keinen Weg. Das Extra installiert in ein
fremdes Environment und laesst den Fehler bestehen — der Agent repariert dann
scheinbar und sieht denselben Fehler wieder.
"""

from __future__ import annotations

import sys
from pathlib import Path

from code_intel._dep_hint import (
    DEP_IMPORTS,
    active_venv,
    install_hint,
    missing_message,
)

VENV = "/home/jo/.hermes/installs/abc/environments/def/venv"

AST_PAKETE = (
    "tree-sitter",
    "ast-grep-py",
    "tree-sitter-python",
    "tree-sitter-typescript",
    "tree-sitter-javascript",
    "tree-sitter-go",
    "tree-sitter-rust",
    "tree-sitter-java",
)


def test_install_hint_nennt_offiziellen_weg():
    assert "hermes pm repair" in install_hint()


def test_install_hint_enthaelt_kein_falsches_extra():
    assert "hermes-agent[code-intel]" not in install_hint()
    assert "hermes-agent[code-intel]" not in missing_message()


def test_active_venv_liest_ersten_venv_site_packages(monkeypatch):
    monkeypatch.setattr(
        sys,
        "path",
        [
            "/usr/lib/python3.13",
            f"{VENV}/lib/python3.14/site-packages",
            "/home/jo/.hermes/tools/python-3.14.9/lib/python3.14/site-packages",
        ],
    )
    assert active_venv() == VENV
    assert f"uv pip install --python {VENV}/bin/python3" in install_hint()


def test_install_hint_faellt_ohne_venv_auf_sys_executable_zurueck(monkeypatch):
    monkeypatch.setattr(sys, "path", ["/usr/lib/python3.13"])
    assert active_venv() is None
    assert sys.executable in install_hint()


def test_dep_imports_deckt_alle_ast_pakete():
    names = [pip_name for pip_name, _ in DEP_IMPORTS]
    for erwartet in AST_PAKETE:
        assert erwartet in names


def _assert_hint(out: str) -> None:
    assert "hermes pm repair" in out
    assert "hermes-agent[code-intel]" not in out


def test_symbols_fehlerpfad_traegt_hinweis(monkeypatch):
    from code_intel.tools import symbols

    monkeypatch.setitem(sys.modules, "tree_sitter", None)
    _assert_hint(symbols.code_symbols_tool(path=__file__))


def test_symbols_extractor_fehlerpfad_traegt_hinweis(monkeypatch):
    from code_intel.tools import symbols_extractor

    monkeypatch.setitem(sys.modules, "tree_sitter", None)
    _assert_hint(symbols_extractor.code_symbols_tool(path=__file__))


def test_search_extractor_fehlerpfad_traegt_hinweis(monkeypatch):
    from code_intel.tools import search_extractor

    monkeypatch.setitem(sys.modules, "tree_sitter", None)
    _assert_hint(search_extractor.code_search_tool(path=__file__))


def test_overview_fehlerpfad_traegt_hinweis(monkeypatch):
    from code_intel.tools import overview

    monkeypatch.setitem(sys.modules, "tree_sitter", None)
    _assert_hint(overview.code_overview_tool(path=__file__))


def test_refactor_fehlerpfad_traegt_hinweis(monkeypatch):
    from code_intel.tools import refactor_extractor

    monkeypatch.setitem(sys.modules, "ast_grep_py", None)
    result = refactor_extractor._code_refactor_single_file(
        Path(__file__), "x", "y", "python", True, 2
    )
    assert "ast-grep-py not installed" in result["error"]
    _assert_hint(result["error"])
