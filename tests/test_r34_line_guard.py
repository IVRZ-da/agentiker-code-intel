"""R34-E1: LSP-Handler ohne ``line`` muessen einen Fehler liefern, nicht ``status: ok``."""
from __future__ import annotations

import pytest

from code_intel.lsp.tools_handler import (
    _handle_code_callees,
    _handle_code_callers,
    _handle_code_definition,
    _handle_code_hover,
    _handle_code_references,
    _handle_code_type_hierarchy,
    _require_line,
)

TARGET = "/home/jo/dev/plugins/code_intel/tools/blame.py"


# ── Helper direkt ──────────────────────────────────────────────────────


def test_missing_line_is_an_error():
    problem = _require_line({"path": TARGET}, "references")
    assert problem is not None
    assert "line is 1-based and required" in problem


@pytest.mark.parametrize("value", [0, "0", "", None])
def test_zero_or_empty_line_is_an_error(value):
    assert _require_line({"path": TARGET, "line": value}, "references") is not None


def test_valid_line_passes():
    assert _require_line({"path": TARGET, "line": 5}, "references") is None
    assert _require_line({"path": TARGET, "line": "5"}, "references") is None


def test_symbol_is_rejected_for_lsp_primitives():
    problem = _require_line({"path": TARGET, "symbol": "foo"}, "definition")
    assert problem is not None
    assert "symbol is not supported here" in problem


def test_symbol_is_accepted_where_it_is_implemented():
    assert _require_line({"path": TARGET, "symbol": "foo"}, "callers", allow_symbol=True) is None
    assert _require_line({"path": TARGET, "line": 3}, "callers", allow_symbol=True) is None


def test_neither_line_nor_symbol_is_an_error_even_with_allow_symbol():
    problem = _require_line({"path": TARGET}, "callers", allow_symbol=True)
    assert problem is not None
    assert "pass line or symbol" in problem


def test_hint_points_to_the_symbol_listing():
    assert "code_search op=symbols" in _require_line({"path": TARGET}, "hover")


# ── Handler: der stille Erfolg ist weg ────────────────────────────────


@pytest.mark.parametrize(
    "handler,op",
    [
        (_handle_code_definition, "definition"),
        (_handle_code_references, "references"),
        (_handle_code_hover, "hover"),
        (_handle_code_type_hierarchy, "type_hierarchy"),
    ],
)
def test_handlers_reject_missing_line(handler, op):
    out = handler({"path": TARGET})
    assert f"code_{op}:" in out
    assert "required" in out or "line or symbol" in out


@pytest.mark.parametrize("handler", [_handle_code_callers, _handle_code_callees])
def test_callers_without_line_and_symbol_is_an_error(handler):
    out = handler({"path": TARGET})
    assert "pass line or symbol" in out


def test_callers_passes_guard_when_symbol_is_given(monkeypatch):
    """Mit symbol= darf der Guard nicht greifen (sonst bricht der Komfortpfad)."""
    from code_intel.lsp import tools_handler as th

    monkeypatch.setattr(th, "code_callers_tool", lambda **kw: "TOOL-WAS-CALLED")
    assert th._handle_code_callers({"path": TARGET, "symbol": "target"}) == "TOOL-WAS-CALLED"


def test_references_accepts_symbol_since_p1_t7():
    # t7: references/definition loesen symbol= im Handler in line/character auf.
    out = _handle_code_references({"path": TARGET, "symbol": "target"})
    assert "symbol is not supported here" not in out
