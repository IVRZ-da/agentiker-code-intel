"""AnTT (.antt): Extension-Maps, LSP-Gatekeeper, Server-Eintrag, Install-Hinweis.

AnTT ist der Beweispruefer des Rattle-Oekosystems (Upstream anthropics/rattle/antt).
Semantik/Diagnostics kommen vom echten ``antt lsp``; es gibt bewusst keine
tree-sitter-Grammatik fuer .antt in code_intel (AST-Tools greifen auf ihre
Standard-Fehlerpfade zurueck, der LSP-Pfad traegt die Pruefung).
"""

from __future__ import annotations

import shutil

import pytest

from code_intel import _import_graph
from code_intel.code_tools import _EXT_TO_LANG, detect_language
from code_intel.lsp.bridge.pool import _detect_language_for_lsp
from code_intel.lsp.bridge.server import _LANGUAGE_SERVERS, _resolve_command
from code_intel.tools import base as base_mod
from code_intel.tools import language as lang_mod


def test_ext_maps_cover_antt():
    for mapping in (
        lang_mod._EXT_TO_LANG,
        base_mod._EXT_TO_LANG,
        _EXT_TO_LANG,
        _import_graph._EXT_TO_LANG,
    ):
        assert mapping.get(".antt") == "antt"


def test_detect_language_antt(tmp_path):
    p = tmp_path / "x.antt"
    p.write_text("x : Type 0\n", encoding="utf-8")
    assert detect_language(str(p)) == "antt"
    assert detect_language(str(p), explicit_lang="antt") == "antt"


def test_detect_language_for_lsp_antt_gatekeeper(tmp_path):
    # Gatekeeper in lsp/bridge/pool.py: fehlt .antt hier, wird der LSP-Pfad
    # in allen Tools stumm uebersprungen (nur AST-Fallback).
    assert _detect_language_for_lsp(str(tmp_path / "x.antt")) == "antt"


def test_language_servers_registry_has_antt():
    configs = _LANGUAGE_SERVERS["antt"]
    assert configs[0]["command"] == "antt"
    assert configs[0]["args"] == ["lsp"]
    assert configs[0]["language_id"] == "antt"


def test_auto_install_hint_for_antt():
    from code_intel.lsp.auto_install import _get_install_hint

    hint = _get_install_hint("antt")
    assert hint and "antt" in hint


@pytest.mark.skipif(shutil.which("antt") is None, reason="antt nicht installiert")
def test_antt_resolves_on_path():
    assert _resolve_command("antt")


def test_antt_does_not_disturb_rattle():
    assert _LANGUAGE_SERVERS["rattle"][0]["command"] == "rattle-lsp"
    assert _EXT_TO_LANG[".rt"] == "rattle"
    assert _detect_language_for_lsp("/x/y.rt") == "rattle"
