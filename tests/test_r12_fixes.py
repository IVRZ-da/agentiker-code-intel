"""R12: Regressionstests fuer Bughunt Runde 12.

Deckt die zwei P2 (Envelope-Vertrag von ``dependency_graph``, symbolbasierte
Graph-Abfrage) und die P3 aus dem Dispatcher (Enum/Typ, Fehlertext) sowie den
LSP-Heartbeat ab. Jeder Test schlaegt gegen den Stand 0.6.65 fehl.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = Path("/home/jo/.hermes/plugins/code_intel")
TARGET = str(PLUGIN / "namespaces.py")


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


# ── R12-01: dependency_graph bricht den JSON-Vertrag ─────────────────────


def test_dependency_graph_default_ist_json(dispatch):
    """Vorher kam 'graph LR ...' roh zurueck — kein status, nicht parsebar."""
    out = json.loads(dispatch["code_graph"]({
        "op": "dependency_graph", "path": str(PLUGIN / "tools"),
    }))
    assert out["status"] in ("ok", "partial"), out
    assert out["op"] == "dependency_graph"
    assert out["text"].startswith("graph ")
    # ``format`` steht nur im Envelope, wenn der Aufrufer es gesetzt hat — der
    # Handler-Default (mermaid) ist dem Dispatcher nicht bekannt.
    assert out.get("format") in (None, "mermaid")


def test_dependency_graph_format_json_bleibt_strukturiert(dispatch):
    out = json.loads(dispatch["code_graph"]({
        "op": "dependency_graph", "path": str(PLUGIN / "tools"), "format": "json",
    }))
    assert out["status"] in ("ok", "partial")
    assert "edges" in out
    assert "text" not in out


def test_panel_modus_bleibt_text(dispatch):
    """Der Envelope-Wrapper darf den absichtlich angeforderten Panel-Text nicht anfassen.

    ``dependency_graph`` besitzt ein eigenes ``format`` (mermaid|tree|json);
    dort ist ``panel`` kein gueltiger Wert. Der Panel-Modus greift bei Ops ohne
    eigenen ``format``-Parameter.
    """
    raw = dispatch["code_search"]({
        "op": "overview", "path": TARGET, "format": "panel",
    })
    with pytest.raises(ValueError):
        json.loads(raw)
    assert "namespaces.py" in raw


# ── R12-03: Enum wird durchgesetzt ───────────────────────────────────────


def test_unbekanntes_enum_wird_abgewiesen(dispatch):
    out = json.loads(dispatch["code_search"]({
        "op": "symbols", "path": TARGET, "kind": "quatsch",
    }))
    assert out["status"] == "error", out
    assert "does not accept kind" in out["error"]
    assert "function" in out["error"], "die gueltigen Werte muessen genannt werden"
    assert "File may be empty" not in json.dumps(out)


def test_enum_wert_wird_weiterhin_akzeptiert(dispatch):
    out = json.loads(dispatch["code_search"]({
        "op": "symbols", "path": TARGET, "kind": "function",
    }))
    assert out["status"] in ("ok", "partial"), out
    assert out.get("symbol_count", 0) > 0


# ── R12-04: Typfehler ohne Python-Interna ────────────────────────────────


def test_falscher_typ_nennt_feld_und_erwartung(dispatch):
    out = json.loads(dispatch["code_search"]({
        "op": "symbols", "path": TARGET, "max_results": "viele",
    }))
    assert out["status"] == "error", out
    assert "max_results" in out["error"]
    assert "integer" in out["error"]
    assert "not supported between" not in out["error"]


def test_falscher_pfadtyp_klare_meldung(dispatch):
    out = json.loads(dispatch["code_search"]({
        "op": "overview", "path": {"a": 1},
    }))
    assert out["status"] == "error", out
    assert "path" in out["error"]
    assert "os.PathLike" not in out["error"]


# ── R12-07: leerer Pflichtwert nicht doppelt gemeldet ───────────────────


def test_leerer_pflichtwert_wird_nicht_als_uebergeben_gelistet(dispatch):
    out = json.loads(dispatch["code_search"]({"op": "overview", "path": ""}))
    assert out["status"] == "error", out
    assert "requires path" in out["error"]
    assert "got: nothing" in out["error"]
    assert "got: path" not in out["error"]


# ── R12-02: symbolbasierte Graph-Abfrage ─────────────────────────────────


@pytest.mark.parametrize("op", ["callers", "callees", "blast_radius", "call_hierarchy"])
def test_symbol_ohne_line_funktioniert(dispatch, op):
    """Vorher: 'requires line (... unbekannt: symbol)' bzw. 'Not a file: <dir>'."""
    out = json.loads(dispatch["code_graph"]({
        "op": op, "path": str(PLUGIN), "symbol": "build_catalog",
    }))
    assert out["status"] in ("ok", "partial"), out
    assert "requires line" not in json.dumps(out)


def test_symbol_mit_dateipfad_bleibt_unveraendert(dispatch):
    out = json.loads(dispatch["code_graph"]({
        "op": "callers", "path": TARGET, "line": 227,
    }))
    assert out["status"] in ("ok", "partial"), out


def test_locate_symbol_im_baum(tmp_path):
    from code_intel.tools.symbols_extractor import locate_symbol

    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "a.py").write_text("def unique_marker_xyz():\n    return 1\n")
    (pkg / "b.py").write_text("def other():\n    return 2\n")

    file, line, problem = locate_symbol(str(pkg), "unique_marker_xyz")
    assert problem is None, problem
    assert file.endswith("a.py")
    assert line == 1


def test_locate_symbol_mehrdeutig_und_unbekannt(tmp_path):
    from code_intel.tools.symbols_extractor import locate_symbol

    pkg = tmp_path / "pkg2"
    pkg.mkdir()
    (pkg / "a.py").write_text("def twice():\n    return 1\n")
    (pkg / "b.py").write_text("def twice():\n    return 2\n")

    file, line, problem = locate_symbol(str(pkg), "twice")
    assert file is None and line is None
    assert "ambiguous" in problem
    assert "a.py" in problem and "b.py" in problem

    file, line, problem = locate_symbol(str(pkg), "gibt_es_nicht")
    assert file is None and line is None
    assert "not found" in problem


# ── R12-05: Heartbeat ohne RPC ───────────────────────────────────────────


def test_heartbeat_erkennt_toten_prozess_ohne_rpc(monkeypatch):
    from code_intel.lsp.bridge.server import LSPBridge

    calls = []
    stub = types.SimpleNamespace(
        _alive=True,
        _initialized=True,
        _last_activity=0.0,
        command="pylsp",
        _process=types.SimpleNamespace(poll=lambda: 1, returncode=1),
        _send_request=lambda *a, **k: calls.append(a),
    )
    assert LSPBridge._send_heartbeat(stub) is False
    assert stub._alive is False
    assert calls == [], "der Heartbeat darf keinen JSON-RPC senden"


def test_heartbeat_lebt_ohne_rpc():
    from code_intel.lsp.bridge.server import LSPBridge

    calls = []
    stub = types.SimpleNamespace(
        _alive=True,
        _initialized=True,
        _last_activity=0.0,
        command="pylsp",
        _process=types.SimpleNamespace(poll=lambda: None, returncode=None),
        _send_request=lambda *a, **k: calls.append(a),
    )
    assert LSPBridge._send_heartbeat(stub) is True
    assert stub._last_activity > 0
    assert calls == []


# ── R12-06: Dry-Run prueft den HEAD-Baum ─────────────────────────────────


@pytest.fixture(scope="module")
def hook_module():
    # Die Hook-Datei hat keine ``.py``-Endung — ``spec_from_file_location``
    # liefert dafuer None, deshalb ein expliziter SourceFileLoader.
    from importlib.machinery import SourceFileLoader

    path = PLUGIN / "scripts" / "pre-commit-hook"
    loader = SourceFileLoader("r12_precommit_hook", str(path))
    spec = importlib.util.spec_from_loader("r12_precommit_hook", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_dry_run_nutzt_head_dateien(hook_module):
    files = hook_module.get_head_files()
    assert files, "HEAD-Baum muss Dateien liefern"
    assert "namespaces.py" in files
    # Der Dry-Run darf nicht mehr in den only_docs-Zweig fallen.
    assert hook_module.has_any(files, ".py")
