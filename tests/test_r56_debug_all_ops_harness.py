"""R56-22: Screening-Harness ``scripts/debug_all_ops.py`` — Bughunt, DIR_OPS, format.

- Der Harness baute den Katalog ohne ``_register_bughunt`` -> die 14 Bughunt-Ops
  wurden nie gescreent ("bughunt has no ops in catalog, skipped").
- ``DIR_OPS`` fehlten ``ui_gap``/``repo_map``/``framework`` -> Pfad war eine Datei.
- Globales ``format=text`` war fuer Ops mit eigenem format-Feld ungueltig.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_DIR / "scripts" / "debug_all_ops.py"


def _load():
    spec = importlib.util.spec_from_file_location("debug_all_ops_r56", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def test_dir_ops_enthaelt_ordner_ops():
    for op in ("ui_gap", "repo_map", "framework"):
        assert op in mod.DIR_OPS, op


def test_kein_globales_format_default():
    assert "format" not in mod.FIELD_DEFAULTS
    assert mod.OP_OVERRIDES["dependency_graph"]["format"] == "mermaid"
    assert mod.OP_OVERRIDES["dependency_graph"]["direction"] == "TD"


def test_build_args_nutzt_ordner_fuer_repo_map():
    from code_intel.tools import op_meta

    args = mod.build_args("repo_map", op_meta.OP_META["repo_map"], 1)
    assert args["path"] == str(PLUGIN_DIR)
    assert "format" not in mod.build_args("call_hierarchy", op_meta.OP_META["call_hierarchy"], 1)


def test_bughunt_flow_deckt_alle_14_ops_ab(monkeypatch):
    calls: list[dict] = []

    def fake_call(handler, args, timeout):  # noqa: ARG001
        calls.append(dict(args))
        if args["op"] == "start":
            return json.dumps({"status": "ok", "hunt_id": "h1"}), None, 1.0
        if args["op"] == "finding":
            return json.dumps({"status": "ok", "finding_id": "f1"}), None, 1.0
        return json.dumps({"status": "ok"}), None, 1.0

    monkeypatch.setattr(mod, "call_handler", fake_call)
    entries = mod.bughunt_flow(lambda a: "{}", 30)
    ops = [e["op"] for e in entries]
    assert len(ops) == 14, ops
    assert ops[0] == "bughunt.start" and ops[-1] == "bughunt.delete"
    assert all(e["status"] == "ok" for e in entries)
    # Folgte ops tragen die hunt_id, finding-ops die finding_ids-Liste
    by_op = {c["op"]: c for c in calls}
    assert by_op["scan"]["hunt_id"] == "h1"
    assert by_op["triage"]["finding_ids"] == ["f1"]
    assert by_op["report"]["hunt_id"] == "h1"


def test_bughunt_flow_ohne_hunt_id_ruft_rest_mit_leeren_args(monkeypatch):
    def fake_call(handler, args, timeout):  # noqa: ARG001
        if args["op"] == "start":
            return json.dumps({"status": "error", "error": "kaputt"}), None, 1.0
        return json.dumps({"status": "ok"}), None, 1.0

    monkeypatch.setattr(mod, "call_handler", fake_call)
    entries = mod.bughunt_flow(lambda a: "{}", 30)
    assert entries[0]["op"] == "bughunt.start"
    assert [e["op"] for e in entries[1:]] == [
        "bughunt.list", "bughunt.report", "bughunt.stats", "bughunt.history", "bughunt.pattern",
    ]
