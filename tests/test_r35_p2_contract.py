"""R35-01/02/03/07: Vertragsfehler der P2-Gruppe.

- R35-01: `ignored_fields` meldete das Pflichtfeld `path`, wenn der Handler vor
  dem Lesen abbrach (callers/callees/call_hierarchy ohne line und symbol).
- R35-02: `symbol` neben einer gueltigen `line` wurde hart abgelehnt.
- R35-03: `explain` versprach "line or symbol", kannte `symbol` nicht und
  antwortete direkt aufgerufen mit `status: ok` und lauter Nullen.
- R35-07: `kind`-Enum von export/workspace_symbols kannte `type` und `trait` nicht.
"""
from __future__ import annotations

import json

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


SOURCE = """def alpha(x):
    return x + 1


def beta(y):
    return alpha(y)
"""


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "a.py").write_text(SOURCE)
    return tmp_path


# ── R35-01 ────────────────────────────────────────────────────────────

class TestIgnoredFieldsOnEarlyAbort:
    @pytest.mark.parametrize("op", ["callers", "callees", "call_hierarchy"])
    def test_required_path_is_never_reported_as_unread(self, dispatch, project, op):
        out = json.loads(dispatch["code_graph"]({"op": op, "path": str(project / "a.py")}))
        assert out["status"] == "error", out
        # Der Fehler nennt den echten Grund ...
        assert "line" in json.dumps(out).lower()
        # ... und path steht nicht als "ungelesen" da.
        assert "path" not in (out.get("ignored_fields") or []), out

    def test_optional_field_is_still_reported(self, dispatch, project):
        out = json.loads(
            dispatch["code_graph"]({"op": "hot_paths", "path": str(project), "direction": "LR"})
        )
        assert out.get("ignored_fields") == ["direction"], out


# ── R35-02 ────────────────────────────────────────────────────────────

class TestSymbolBesideLine:
    def test_symbol_with_valid_line_is_accepted(self):
        from code_intel.lsp.tools_handler import _require_line

        assert _require_line({"path": "x.py", "line": 5, "symbol": "foo"}, "definition") is None

    def test_symbol_without_line_is_still_rejected(self):
        from code_intel.lsp.tools_handler import _require_line

        problem = _require_line({"path": "x.py", "symbol": "foo"}, "definition")
        assert problem is not None
        assert "symbol is not supported here" in problem

    @pytest.mark.parametrize("value", [0, "0", "", None])
    def test_symbol_with_unusable_line_is_rejected(self, value):
        from code_intel.lsp.tools_handler import _require_line

        assert _require_line({"path": "x.py", "line": value, "symbol": "foo"}, "hover") is not None


# ── R35-03 ────────────────────────────────────────────────────────────

class TestExplainSymbol:
    def test_symbol_resolves_the_line(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"](
                {"op": "explain", "path": str(project / "a.py"), "symbol": "beta"}
            )
        )
        assert out["status"] == "ok", out
        assert out["symbol"] == "beta"
        assert out["line"] == 5

    def test_unknown_symbol_is_an_error_not_zeros(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"](
                {"op": "explain", "path": str(project / "a.py"), "symbol": "nope"}
            )
        )
        assert out["status"] == "error", out
        assert "symbols" in json.dumps(out).lower()  # Ausweich-Op wird genannt

    def test_without_line_and_symbol_is_an_error(self, dispatch, project):
        out = json.loads(dispatch["code_search"]({"op": "explain", "path": str(project)}))
        assert out["status"] == "error", out

    def test_direct_call_without_line_does_not_report_ok_with_zeros(self, tmp_path):
        from code_intel.tools.explain_extractor import code_explain_tool

        f = tmp_path / "m.py"
        f.write_text(SOURCE)
        out = json.loads(code_explain_tool(str(f), None))
        assert out["status"] == "error", out


# ── R35-07 ────────────────────────────────────────────────────────────

class TestKindEnum:
    """R35-07 wird auf der Validierung geprueft: dort lehnte der Dispatcher ab,
    was `symbols` beim Nachbar-Op akzeptiert."""

    @pytest.fixture(scope="class")
    def props(self):
        import code_intel
        from code_intel import namespaces as ns
        from code_intel.lsp_bridge import register_lsp_tools

        catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
        return ns._param_meta(catalog, ns.GROUPS["code_meta"]["ops"])

    @pytest.mark.parametrize("kind", ["type", "trait", "struct", "interface"])
    def test_export_and_workspace_symbols_share_the_symbols_enum(self, props, kind):
        from code_intel import namespaces as ns

        for op in ("export", "workspace_symbols"):
            assert ns._validate_params(op, {"kind": kind}, props) is None, (op, kind)

    def test_unknown_kind_is_still_rejected(self, props):
        from code_intel import namespaces as ns

        problem = ns._validate_params("export", {"kind": "banana"}, props)
        assert problem is not None and "banana" in problem
