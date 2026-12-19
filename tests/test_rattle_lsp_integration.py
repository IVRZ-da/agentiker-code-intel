"""Integration: rattle-lsp ueber die code_intel-LSP-Bridge (.rt).

Der Live-Test verbindet die echte Bridge mit dem installierten ``rattle-lsp``
(Launcher ~/.local/bin/rattle-lsp). Fehlt der Server, wird der Bridge-Test
uebersprungen; die Registry-/Hint-Tests laufen immer.
"""

from __future__ import annotations

import shutil

import pytest

from code_intel.lsp.bridge.server import _LANGUAGE_SERVERS, _resolve_command

LIB = "pub fn shared(a: u8) -> u8 {\n    a + 1\n}\n"
MAIN = "fn main() -> u8 {\n    let x = shared(1);\n    x\n}\n"


def test_language_servers_registry_has_rattle():
    configs = _LANGUAGE_SERVERS["rattle"]
    assert configs[0]["command"] == "rattle-lsp"
    assert "--stdio" in configs[0]["args"]
    assert configs[0]["language_id"] == "rattle"


def test_auto_install_hint_for_rattle_lsp():
    from code_intel.lsp.auto_install import _get_install_hint

    hint = _get_install_hint("rattle-lsp")
    assert hint and "rattle-lsp" in hint


@pytest.mark.skipif(shutil.which("rattle-lsp") is None, reason="rattle-lsp nicht installiert")
def test_rattle_lsp_resolves_on_path():
    assert _resolve_command("rattle-lsp")


def test_symbol_position_column_for_rattle(tmp_path):
    from code_intel.lsp.heuristics import resolve_character
    from code_intel.tools.symbols_extractor import resolve_symbol_position

    target = tmp_path / "lib.rt"
    target.write_text(LIB, encoding="utf-8")
    line, char, error = resolve_symbol_position(str(target), "shared")
    assert error is None and line == 1
    column = resolve_character(str(target), 0, char)
    assert column == LIB.splitlines()[0].index("shared") + 1


@pytest.mark.skipif(shutil.which("rattle-lsp") is None, reason="rattle-lsp nicht installiert")
def test_bridge_end_to_end(tmp_path):
    (tmp_path / "lib.rt").write_text(LIB, encoding="utf-8")
    main = tmp_path / "main.rt"
    main.write_text(MAIN, encoding="utf-8")

    from code_intel.lsp.bridge.pool import get_lsp_manager

    manager = get_lsp_manager()
    bridge = manager.get_bridge("rattle", str(main))
    assert bridge is not None
    try:
        line = MAIN.splitlines()[1].index("shared")
        assert line > 0
        assert bridge.ensure_initialized()

        locations = bridge.goto_definition(str(main), 1, line)
        assert locations, "definition expected via rattle-lsp"
        assert locations[0]["uri"].endswith("lib.rt")

        refs = bridge.find_references(str(main), 1, line)
        assert refs and any(r["uri"].endswith("lib.rt") for r in refs)

        hover = bridge.hover(str(main), 1, line)
        assert hover and "pub fn shared" in hover["contents"]["value"]

        symbols = bridge.document_symbols(str(main))
        assert [s["name"] for s in symbols] == ["main"]

        bad = tmp_path / "bad.rt"
        bad.write_text("fn broken( {\n", encoding="utf-8")
        diagnostics = bridge.publish_diagnostics(str(bad))
        assert diagnostics, "syntax diagnostics expected from rattle-lsp"
        assert any("syntax error" in d.get("message", "") for d in diagnostics)
    finally:
        bridge.shutdown()
