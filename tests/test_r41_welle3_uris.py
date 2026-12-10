"""R41 Welle 3: eine Quelle fuer beide URI-Richtungen.

Belegt F3 (Erzeugung unkodiert), F7 (zwei Dekoder driften) und D01
(workspace/symbol-Pfade und AST-Fallback-Wurzel blieben kodiert).
"""

from __future__ import annotations

import pytest

from code_intel.lsp._uris import path_to_uri, uri_to_path


def test_ascii_pfad_bleibt_wie_vorher():
    assert path_to_uri("/home/jo/proj/a.py") == "file:///home/jo/proj/a.py"


def test_sonderzeichen_werden_kodiert():
    assert path_to_uri("/home/jo/My Proj/a b.py") == "file:///home/jo/My%20Proj/a%20b.py"
    assert path_to_uri("/tmp/a#b.py") == "file:///tmp/a%23b.py"
    assert path_to_uri("/tmp/100%.py") == "file:///tmp/100%25.py"
    assert path_to_uri("/tmp/größe.py") == "file:///tmp/gr%C3%B6%C3%9Fe.py"


@pytest.mark.parametrize("pfad", [
    "/home/jo/proj/a.py",
    "/home/jo/My Proj/a b.py",
    "/tmp/a#b.py",
    "/tmp/größe.py",
])
def test_roundtrip(pfad):
    assert uri_to_path(path_to_uri(pfad)) == pfad


def test_localhost_form_wird_dekodiert():
    # F7: LSPBridge ergab hier "localhost/home/j/x.py"
    assert uri_to_path("file://localhost/home/j/x.py") == "/home/j/x.py"


def test_windows_laufwerk():
    assert path_to_uri("C:/x/y.py") == "file:///C:/x/y.py"
    assert uri_to_path("file:///C:/x/y.py") == "C:/x/y.py"


def test_nicht_file_uri_bleibt_unveraendert():
    assert uri_to_path("untitled:Untitled-1") == "untitled:Untitled-1"


def test_bridge_delegiert_an_die_quelle():
    from code_intel.lsp.bridge.server import LSPBridge

    for uri in ("file://localhost/home/j/x.py", "file:///home/j/My%20Proj/a.py", "untitled:U-1"):
        assert LSPBridge._uri_to_path(uri) == uri_to_path(uri)


def test_workspace_symbol_pfad_ist_dekodiert():
    from code_intel.lsp.tools_handler import _wss_format_symbol_results

    raw = [{
        "name": "foo",
        "kind": 12,
        "location": {"uri": "file:///home/jo/My%20Proj/a.py", "range": {"start": {"line": 0, "character": 0}}},
    }]
    symbols, _truncated = _wss_format_symbol_results(raw, None, 10)
    assert symbols and symbols[0]["file"].endswith("/home/jo/My Proj/a.py"), symbols
