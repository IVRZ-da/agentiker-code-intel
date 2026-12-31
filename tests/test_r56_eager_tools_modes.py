"""R56-20/30: ``eager_tools`` gilt nur fuer die aktive Flaeche; Steering-Text dynamisch.

- R56-20: ``CODE_INTEL_EAGER_TOOLS=code_lsp`` in der Default-Einzeltool-Flaeche
  lieferte ``('code_lsp',)`` — ein Name, der dort nicht registriert ist, waehrend
  alle 4 Default-Eager-Tools deferred wurden.
- R56-30: ``_deferred_steering_text`` nannte immer die 4 Default-Namen und
  ``~75 more``, unabhaengig vom Setting.
"""

from __future__ import annotations

import pytest

import code_intel


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("CODE_INTEL_EAGER_TOOLS", raising=False)
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
    yield


def test_default_flaeche_ignoriert_dispatcher_namen(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_lsp")
    assert code_intel._eager_tools() == code_intel._EAGER_DEFAULT


def test_default_flaeche_filtert_gemischt(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_lsp,code_capsule,bughunt,bug_hunt_start")
    assert code_intel._eager_tools() == ("code_capsule", "bug_hunt_start")


def test_default_flaeche_akzeptiert_einzeltool(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search,code_capsule")
    assert code_intel._eager_tools() == ("code_search", "code_capsule")


def test_dispatcher_modus_ignoriert_einzeltool_namen(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_lsp,code_capsule")
    assert code_intel._eager_tools() == ("code_lsp",)


def test_universe_deckz_aktive_flaeche(monkeypatch):
    default_universe = code_intel._eager_universe()
    assert len(default_universe) == 79, len(default_universe)
    assert "code_capsule" in default_universe
    # code_lsp ist nur der Dispatcher-Name; die Einzeltools heissen code_hover, ...
    assert "code_lsp" not in default_universe
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    assert code_intel._eager_universe() == set(code_intel._EAGER_DISPATCHER_DEFAULT)


def test_steering_text_nutzt_eager_setting(monkeypatch):
    default_text = code_intel._deferred_steering_text("standing-facts.md")
    assert "Always loaded (direct): `code_search` (text/AST search)" in default_text
    assert "`code_symbols` (symbols of a file)" in default_text
    assert "~75 more code tools" in default_text

    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search,code_capsule")
    text = code_intel._deferred_steering_text("standing-facts.md")
    assert "Always loaded (direct): `code_search` (text/AST search), `code_capsule`." in text, text
    assert "~77 more code tools" in text, text
    assert "code_symbols" not in text.split("more code tools")[0]
