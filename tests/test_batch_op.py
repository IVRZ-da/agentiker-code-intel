"""Tests fuer ``op="batch"`` — mehrere Ops in EINEM Tool-Call.

Warum: Ein ``terminal``-Call buendelt regelmaessig 3–6 Kommandos und kostet
damit einen Roundtrip. ``code_*`` beantwortete pro Call genau eine Frage und
verlor die Token-Oekonomie — das war einer der Gruende fuer ``grep``-Nutzung.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _handler(ops=("overview", "symbols")):
    ns = importlib.import_module("code_intel.namespaces")

    def _overview(args):
        return json.dumps({"kind": "overview", "path": args.get("path"), "size": 300})

    def _symbols(args):
        return json.dumps({"kind": "symbols", "path": args.get("path"), "count": 7})

    catalog = {
        "code_overview": {
            "handler": _overview,
            "schema": {"parameters": {"properties": {"path": {"type": "string"}},
                                      "required": ["path"]}},
        },
        "code_symbols": {
            "handler": _symbols,
            "schema": {"parameters": {"properties": {"path": {"type": "string"}},
                                      "required": ["path"]}},
        },
    }
    return ns._make_handler("code_search", list(ops), catalog)


class TestBatchOp:
    def test_two_ops_in_one_call(self):
        out = json.loads(_handler()({"op": "batch", "path": "src/a.py",
                                     "ops": [{"op": "overview"}, {"op": "symbols"}]}))
        assert out["group"] == "code_search"
        assert len(out["batch"]) == 2
        assert out["batch"][0]["result"]["kind"] == "overview"
        assert out["batch"][1]["result"]["kind"] == "symbols"

    def test_base_parameters_are_inherited(self):
        out = json.loads(_handler()({"op": "batch", "path": "src/inherit.py",
                                     "ops": [{"op": "overview"}]}))
        assert out["batch"][0]["result"]["path"] == "src/inherit.py"

    def test_sub_op_overrides_base(self):
        out = json.loads(_handler()({"op": "batch", "path": "base.py",
                                     "ops": [{"op": "overview", "path": "sub.py"}]}))
        assert out["batch"][0]["result"]["path"] == "sub.py"

    def test_empty_ops_is_an_error(self):
        out = _handler()({"op": "batch"})
        assert "requires ops" in out or "batch" in out
        assert "overview" in out  # Hilfetext nennt die verfuegbaren Ops

    def test_unknown_sub_op_is_flagged_not_fatal(self):
        out = json.loads(_handler()({"op": "batch", "path": "x.py",
                                     "ops": [{"op": "overview"}, {"op": "nope"}]}))
        assert out["batch"][0]["ok"] is True
        assert out["batch"][1]["ok"] is False

    def test_nesting_is_rejected(self):
        out = json.loads(_handler()({"op": "batch",
                                     "ops": [{"op": "batch", "ops": [{"op": "overview"}]}]}))
        assert out["batch"][0]["error"] == "'batch' cannot nest"

    def test_more_than_ten_ops_are_capped(self):
        subs = [{"op": "overview", "path": f"f{i}.py"} for i in range(14)]
        out = json.loads(_handler()({"op": "batch", "ops": subs}))
        executed = [r for r in out["batch"] if "op" in r]
        assert len(executed) == 10
        assert any("only first 10" in str(r.get("error", "")) for r in out["batch"])
