"""U3 — Finding-Klasse: Feld, triage-Parameter, Report-Gruppierung, metrics.classes."""

from __future__ import annotations

import json
from pathlib import Path

from code_intel.bughunt import bughunt_core as core
from code_intel.bughunt.core.model import Finding
from code_intel.bughunt.tools.session import (
    bug_hunt_finding,
    bug_hunt_report,
    bug_hunt_start,
    bug_hunt_triage,
)

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def _d(value):
    return value if isinstance(value, dict) else json.loads(value)


def _session(tmp_path: Path) -> str:
    proj = tmp_path / "proj"
    proj.mkdir()
    return _d(bug_hunt_start({"project": str(proj)}))["session_id"]


def _add(sid: str, title: str) -> str:
    res = _d(bug_hunt_finding({
        "session_id": sid, "title": title, "severity": "P3",
        "file": "src/x.ts", "line": 1,
    }))
    assert res.get("status") == "ok", res
    return res["finding_id"]


def test_finding_roundtrip_keeps_class():
    f = Finding(title="T", finding_class="deadline")
    d = f.to_dict()
    assert d["finding_class"] == "deadline"
    again = Finding.from_dict(d)
    assert again.finding_class == "deadline"
    assert Finding().finding_class == ""


def test_triage_sets_finding_class(tmp_path):
    sid = _session(tmp_path)
    fid = _add(sid, "Ein Fund")
    res = _d(bug_hunt_triage({
        "session_id": sid, "finding_ids": [fid], "finding_class": "  redaction ",
    }))
    assert res.get("status") == "ok", res
    assert res["updates"] == {"finding_class": "redaction"}
    stored = core.load_session(sid).findings[0]
    assert stored["finding_class"] == "redaction"


def test_triage_rejects_non_string_class(tmp_path):
    sid = _session(tmp_path)
    fid = _add(sid, "Ein Fund")
    res = _d(bug_hunt_triage({
        "session_id": sid, "finding_ids": [fid], "finding_class": ["x"],
    }))
    assert res["status"] == "error"
    assert "finding_class" in res["message"]


def test_report_groups_by_finding_class_and_counts_metrics(tmp_path):
    sid = _session(tmp_path)
    f1 = _add(sid, "Fund A")
    f2 = _add(sid, "Fund B")
    f3 = _add(sid, "Fund C")
    _d(bug_hunt_triage({"session_id": sid, "finding_ids": [f1, f2],
                        "finding_class": "deadline"}))
    _d(bug_hunt_triage({"session_id": sid, "finding_ids": [f3],
                        "finding_class": "redaction"}))

    rep = _d(bug_hunt_report({"session_id": sid, "format": "json",
                              "group_by": "finding_class"}))
    assert set(rep["groups"]) == {"deadline", "redaction"}
    assert rep["metrics"]["classes"] == {"deadline": 2, "redaction": 1}

    md = _d(bug_hunt_report({"session_id": sid, "format": "markdown",
                             "group_by": "finding_class"}))
    assert "Klasse: deadline" in md["report"]


def test_report_schema_lists_finding_class_group_by():
    data = json.loads((PLUGIN_ROOT / "bughunt/data/tool_schemas.json").read_text(encoding="utf-8"))
    rep = next(e for e in data if e["name"] == "bug_hunt_report")
    enum = rep["schema"]["parameters"]["properties"]["group_by"]["enum"]
    assert "finding_class" in enum
    triage = next(e for e in data if e["name"] == "bug_hunt_triage")
    props = triage["schema"]["parameters"]["properties"]
    assert len(props) <= 8
    assert "finding_class" in props
