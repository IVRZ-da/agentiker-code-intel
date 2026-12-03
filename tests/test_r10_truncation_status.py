"""R10-15/R10-16: Kuerzung wird ehrlich gemeldet und nur dort gekuerzt, wo sie gilt.

R10-15: ``_ensure_status`` liess Handler, die ``status: ok`` selbst setzten,
unangetastet — ``overview`` trug ``truncated`` und meldete trotzdem ``ok``.

R10-16: ``max_items`` kuerzte **jede** Liste im Payload auf N Elemente. Bei
``capsule``/``explain`` (1) fiel damit jede Referenz- und Aufruferliste auf ein
Element; bei ``workspace_summary`` blieb 1 von 4 Apps. Diese drei Ops kuerzen
jetzt nicht mehr per Liste, sondern nur per Byte-Budget (``max_tokens``).
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def many_symbols(tmp_path):
    with (tmp_path / "many.py").open("w") as fh:
        for i in range(1200):
            fh.write(f"def fn_{i}(a, b):\n    return a + b + {i}\n\n")
    return tmp_path


class TestTruncatedStatus:
    def test_overview_reports_partial_when_truncated(self, dispatch, many_symbols):
        out = json.loads(dispatch["code_search"]({
            "op": "overview", "path": str(many_symbols), "format": "json",
        }))
        assert out.get("truncated"), "Voraussetzung: Antwort ist gekuerzt"
        assert out["status"] == "partial", out["status"]

    def test_symbols_reports_partial(self, dispatch, many_symbols):
        out = json.loads(dispatch["code_search"]({
            "op": "symbols", "path": str(many_symbols), "format": "json",
        }))
        assert out["status"] == "partial"

    def test_small_overview_stays_ok(self, dispatch, tmp_path):
        path = tmp_path / "small.py"
        path.write_text("def a():\n    return 1\n")
        out = json.loads(dispatch["code_search"]({
            "op": "overview", "path": str(path), "format": "json",
        }))
        assert out["status"] == "ok"


class TestMaxItemsScope:
    """``max_items`` kuerzt jede Liste — fuer diese Ops ist das falsch."""

    def test_ops_without_list_cap(self):
        from code_intel.tools import op_meta

        for op in ("capsule", "explain", "workspace_summary"):
            assert op_meta.caps_for(op)["max_items"] is None, op

    def test_lists_stay_complete_without_max_items(self):
        from code_intel._limits import cap_output

        payload = json.dumps({
            "status": "ok",
            "apps": [{"name": f"app{i}"} for i in range(4)],
            "references": [{"line": i} for i in range(5)],
        })
        out = json.loads(cap_output(payload, limit=100_000, max_items=None))

        assert len(out["apps"]) == 4
        assert len(out["references"]) == 5

    def test_max_items_still_caps_when_set(self):
        from code_intel._limits import cap_output

        payload = json.dumps({"status": "ok", "symbols": [{"n": i} for i in range(5)]})
        out = json.loads(cap_output(payload, limit=100_000, max_items=2))

        assert len(out["symbols"]) == 2
        assert out.get("truncated")
