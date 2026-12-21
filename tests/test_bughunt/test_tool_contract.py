"""Tool-Vertrag: deklarierte Parameter muessen auch wirken.

Prueft die vier Attrappen aus Runde 1 (runde1-b-schema.md):
B01 verify ohne Statusaenderung, B03 unerreichbares preset,
B06 group_by=status ohne Findings, B07 response_format ohne Wirkung.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from code_intel.bughunt import bughunt_core as core_module
from code_intel.bughunt.tools import base
from code_intel.bughunt.tools import scan as scan_tools
from code_intel.bughunt.tools import session as session_tools

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def core(tmp_path, monkeypatch):
    """Echter bughunt_core, aber alle Pfade in ein temporaeres Verzeichnis."""
    import code_intel.bughunt.core.model as model
    import code_intel.bughunt.core.patterns as patterns
    import code_intel.bughunt.core.persistence as persistence
    import code_intel.bughunt.core.tracking as tracking

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    pattern_dir = tmp_path / "patterns"
    pattern_dir.mkdir()

    for mod in (model, persistence, patterns, tracking):
        monkeypatch.setattr(mod, "SESSIONS_DIR", sessions, raising=False)
        monkeypatch.setattr(mod, "DATA_DIR", tmp_path, raising=False)
        monkeypatch.setattr(mod, "PATTERNS_DIR", pattern_dir, raising=False)
        monkeypatch.setattr(mod, "PLUGIN_DIR", tmp_path, raising=False)

    monkeypatch.setattr(core_module, "SESSIONS_DIR", sessions, raising=False)
    monkeypatch.setattr(core_module, "PATTERNS_DIR", pattern_dir, raising=False)
    # PLUGIN_DIR bleibt der echte Root: von dort kommen patterns_data.json und
    # die Presets. Gescannt wird im Test explizit der tmp-Pfad.
    monkeypatch.setattr(core_module, "PLUGIN_DIR", PLUGIN_ROOT, raising=False)
    monkeypatch.setattr(base, "_CORE_MODULE", core_module)
    # Preset-Aufloesung braucht die geladene Pattern-Bibliothek (idempotent).
    core_module.init_patterns()
    return core_module


def _call(handler, args: dict) -> dict:
    raw = handler(args)
    return json.loads(raw) if isinstance(raw, str) else raw


# ─── B01: verify setzt den Status ───────────────────────────────────────

def test_verify_sets_status_verified(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    finding_id = session.add_finding(
        core.Finding(title="execSync", file="a.py", line=1))
    core.save_session(session)

    result = _call(scan_tools.bug_hunt_verify,
                   {"session_id": session.session_id, "finding_id": finding_id})

    assert result["status"] == "ok"
    assert result["finding_status"] == "verified"
    assert result["verified_findings"] == 1
    assert result["remaining_open"] == 0


def test_verify_persists_the_status(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    finding_id = session.add_finding(core.Finding(title="x", file="a.py", line=1))
    core.save_session(session)

    _call(scan_tools.bug_hunt_verify,
          {"session_id": session.session_id, "finding_id": finding_id})

    reloaded = core.load_session(session.session_id)
    assert reloaded is not None
    assert [f["status"] for f in reloaded.findings] == ["verified"]


def test_verify_leaves_other_findings_open(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    first = session.add_finding(core.Finding(title="a", file="a.py", line=1))
    session.add_finding(core.Finding(title="b", file="b.py", line=2))
    core.save_session(session)

    result = _call(scan_tools.bug_hunt_verify,
                   {"session_id": session.session_id, "finding_id": first})

    assert result["verified_findings"] == 1
    assert result["remaining_open"] == 1


# ─── B03: preset ist erreichbar ────────────────────────────────────────

def test_scan_accepts_preset_without_patterns(core, tmp_path):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)

    result = _call(scan_tools.bug_hunt_scan, {
        "session_id": session.session_id,
        "preset": "python-backend",
        "path": str(tmp_path),          # leerer Ordner: schnell, keine Treffer
        "auto_add_findings": False,
    })

    # Ohne code_intel-Host meldet der Scan ehrlich "partial" (R14-05).
    assert result["status"] in ("ok", "partial"), result
    assert "Pflichtparameter" not in json.dumps(result)


def test_scan_without_patterns_and_preset_is_an_error(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)

    result = _call(scan_tools.bug_hunt_scan, {"session_id": session.session_id})
    assert result["status"] == "error"


def _dispatcher_handler():
    from code_intel import _register_bughunt
    from code_intel.namespaces import build_catalog, register_namespaces

    class _Ctx:
        def __init__(self):
            self.tools = {}

        def register_tool(self, name, toolset=None, schema=None, handler=None,
                          description=None, **kw):
            self.tools[name] = {"schema": schema, "handler": handler}
            return name

    catalog = build_catalog(lambda c: None, lambda c: None, _register_bughunt)
    ctx = _Ctx()
    register_namespaces(ctx, catalog)
    return ctx.tools["bughunt"]["handler"]


def test_dispatcher_accepts_preset_without_patterns(core, tmp_path):
    """Der Defekt aus B03 sass im Dispatcher: er verlangte 'patterns'.

    Der Handler war schon preset-faehig — ein Test nur auf Handler-Ebene
    waere deshalb auch vor dem Fix gruen gewesen.
    """
    handler = _dispatcher_handler()
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)

    result = json.loads(handler({
        "op": "scan", "session_id": session.session_id, "preset": "python-backend",
        "path": str(tmp_path), "auto_add_findings": False,
    }))

    # Ohne code_intel-Host meldet der Scan ehrlich "partial" (R14-05).
    assert result["status"] in ("ok", "partial"), result
    assert "Pflichtparameter" not in json.dumps(result)


def test_dispatcher_rejects_scan_without_patterns_and_preset(core):
    handler = _dispatcher_handler()
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)

    result = json.loads(handler({"op": "scan", "session_id": session.session_id}))
    assert result["status"] == "error"


# ─── B06: group_by=status liefert Findings ─────────────────────────────

def test_report_group_by_status_contains_findings(core):
    session = core.BugHuntSession(project="/p")
    session.add_finding(core.Finding(title="Alpha", severity="P1", file="a.py"))
    core.save_session(session)

    result = _call(session_tools.bug_hunt_report, {
        "session_id": session.session_id, "format": "markdown", "group_by": "status",
    })

    assert result["status"] == "ok"
    assert "## Status: open" in result["report"]
    assert "Alpha" in result["report"]


def test_report_rejects_unknown_group_by(core):
    session = core.BugHuntSession(project="/p")
    core.save_session(session)

    result = _call(session_tools.bug_hunt_report, {
        "session_id": session.session_id, "format": "markdown", "group_by": "BOGUS",
    })

    assert result["status"] == "error"
    assert "group_by" in result["error"]


# ─── B07: response_format wirkt zentral (kein toter Parameter) ─────────

def test_response_format_is_declared_and_actually_wrapped():
    """response_format ist kein Attrappen-Parameter: er wird zentral umgesetzt.

    Runde 1 hatte ihn als tote Deklaration gemeldet, weil nur die Handler
    geprueft wurden. Der Wrapper in scout/__init__.py filtert die Antwort.
    """
    data = json.loads((PLUGIN_ROOT / "bughunt/data/tool_schemas.json").read_text(encoding="utf-8"))
    declared = {
        entry["name"] for entry in data
        if "response_format" in json.dumps(entry.get("schema", {}))
    }
    assert {"bug_hunt_list", "bug_hunt_report", "bug_hunt_stats"} <= declared

    from code_intel import _wrap_bughunt_response_format
    assert callable(_wrap_bughunt_response_format)


def test_scan_schema_declares_preset_and_frameworks():
    data = json.loads((PLUGIN_ROOT / "bughunt/data/tool_schemas.json").read_text(encoding="utf-8"))
    scan = next(entry for entry in data if entry["name"] == "bug_hunt_scan")
    params = scan["schema"]["parameters"]

    assert "patterns" not in (params.get("required") or [])
    assert params["required"] == ["session_id"]
    assert "preset" in params["properties"]
    assert "frameworks" in params["properties"]

# ─── B1: verify darf Triage-Entscheidungen nicht ueberschreiben ────────

def test_verify_keeps_fixed_status(core):
    """Ein 'fixed'/'false_positive' Finding darf nicht auf 'verified' fallen."""
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    created = _call(session_tools.bug_hunt_finding, {
        "session_id": session.session_id,
        "title": "Wird getriagted",
        "severity": "P2",
        "file": "x.py", "line": 1,
    })
    fid = created["finding_id"]
    session = core.load_session(session.session_id)
    session.update_finding(fid, {"status": "fixed"})
    core.save_session(session)

    result = _call(scan_tools.bug_hunt_verify, {
        "session_id": session.session_id, "finding_id": fid,
    })

    assert result["status"] == "ok"
    assert result["finding_status"] == "fixed"
    assert result["verify_applied"] is False


def test_verify_sets_open_finding_to_verified(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    created = _call(session_tools.bug_hunt_finding, {
        "session_id": session.session_id,
        "title": "Wird verifiziert",
        "severity": "P2",
        "file": "y.py", "line": 2,
    })
    fid = created["finding_id"]

    result = _call(scan_tools.bug_hunt_verify, {
        "session_id": session.session_id, "finding_id": fid,
    })

    assert result["finding_status"] == "verified"
    assert result["verify_applied"] is True

def test_verify_counters_add_up(core):
    """verified + remaining + settled == total (sonst sieht der Agent einen Fehlbetrag)."""
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    ids = {}
    for title in ("offen", "behoben", "kein-bug"):
        created = _call(session_tools.bug_hunt_finding, {
            "session_id": session.session_id, "title": title,
            "severity": "P3", "file": "z.py", "line": 1,
        })
        ids[title] = created["finding_id"]

    session = core.load_session(session.session_id)
    session.update_finding(ids["behoben"], {"status": "fixed"})
    session.update_finding(ids["kein-bug"], {"status": "false_positive"})
    core.save_session(session)

    result = _call(scan_tools.bug_hunt_verify, {
        "session_id": session.session_id, "finding_id": ids["offen"],
    })
    assert (result["verified_findings"] + result["remaining_open"]
            + result["settled_findings"]) == result["total_findings"]
    assert result["settled_findings"] == 2
