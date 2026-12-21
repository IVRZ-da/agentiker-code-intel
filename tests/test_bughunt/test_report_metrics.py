"""T5 — Report-Metriken (FP-Quote, Residuen-Quote, Historie, stop_hint)."""

from __future__ import annotations

import json
from pathlib import Path

from code_intel.bughunt import bughunt_core as core
from code_intel.bughunt.tools.session import bug_hunt_finding, bug_hunt_report, bug_hunt_start


def _d(value):
    return value if isinstance(value, dict) else json.loads(value)


def _start(project: Path) -> str:
    return _d(bug_hunt_start({"project": str(project)}))["session_id"]


def _manual(sid: str, title: str, severity: str = "P3") -> None:
    res = _d(bug_hunt_finding({
        "session_id": sid, "title": title, "severity": severity,
        "file": "src/x.ts", "line": 1,
    }))
    assert res.get("status") == "ok", res


def _auto(sid: str, status: str = "false_positive", line: int = 2) -> None:
    session = core.load_session(sid)
    assert session is not None
    session.add_finding(core.Finding(
        title="auto fund", severity="P2", category="code-quality",
        file="src/x.ts", line=line, pattern_id="C002", evidence="console.log(1)",
    ))
    session.findings[-1]["status"] = status
    core.save_session(session)


def _report(sid: str) -> dict:
    return _d(bug_hunt_report({"session_id": sid, "format": "json"}))


def test_metrics_shapes_and_residue_by_prior_token(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sid1 = _start(project)
    _manual(sid1, "R31-5 ohne Vorrundenbezug")
    sid2 = _start(project)
    _manual(sid2, "R32-1 Nachfolger von R31-5")

    rep = _report(sid2)
    metrics = rep["metrics"]
    assert metrics["manual"] == 1
    assert metrics["manual_severity"] == {"P3": 1}
    assert metrics["residue"] == 1
    assert metrics["residue_share"] == 1.0
    assert metrics["stop_hint"]["verdict"] == "klassenrunde"

    # Historie: beide Sessions, neueste zuerst; die erste kennt keinen Vorgaenger.
    hist = metrics["history"]
    assert [h["session_id"] for h in hist] == [sid2, sid1]
    assert hist[0]["residue_share"] == 1.0
    assert hist[1]["residue_share"] == 0.0


def test_residue_by_keyword(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sid = _start(project)
    _manual(sid, "Zaehler haelt nicht bei leerer Liste")
    _manual(sid, "Ganz normales Finding")

    metrics = _report(sid)["metrics"]
    assert metrics["residue"] == 1
    assert metrics["residue_share"] == 0.5  # 0.5 ist nicht > 50 % -> kein klassenrunde


def test_auto_fp_share(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sid = _start(project)
    _auto(sid, "false_positive", line=2)
    _auto(sid, "open", line=3)
    _auto(sid, "false_positive", line=4)

    metrics = _report(sid)["metrics"]
    assert metrics["auto"] == {"total": 3, "false_positive": 2, "fp_share": 0.667}
    # manuelle Zaehler bleiben getrennt
    assert metrics["manual"] == 0
    assert metrics["residue_share"] == 0.0


def test_stop_hint_stop_after_two_quiet_rounds(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sid1 = _start(project)
    _manual(sid1, "Kleinigkeit eins", "P3")
    sid2 = _start(project)
    _manual(sid2, "Kleinigkeit zwei", "P3")

    metrics = _report(sid2)["metrics"]
    assert metrics["residue_share"] == 0.0
    assert metrics["stop_hint"]["verdict"] == "stop"


def test_stop_hint_weiter_when_high_severity_open(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sid1 = _start(project)
    _manual(sid1, "Kleinigkeit eins", "P3")
    sid2 = _start(project)
    _manual(sid2, "Echter P2-Fund", "P2")

    assert _report(sid2)["metrics"]["stop_hint"]["verdict"] == "weiter"


def test_history_window_caps_at_eight(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sids = []
    for i in range(10):
        sid = _start(project)
        _manual(sid, f"Rundensache Nummer {i}", "P3")
        sids.append(sid)

    metrics = _report(sids[-1])["metrics"]
    assert len(metrics["history"]) == 8
    assert metrics["history"][0]["session_id"] == sids[-1]


def test_no_sessions_list_does_not_break_report(monkeypatch, tmp_path):
    """Ein Core ohne list_sessions (Test-Fakes) darf den Report nicht kippen."""
    from code_intel.bughunt.tools import session as session_tools

    project = tmp_path / "proj"
    project.mkdir()
    sid = _start(project)
    _manual(sid, "Ein Fund", "P3")

    class FakeCore:
        def __init__(self, real):
            self._real = real

        def __getattr__(self, name):
            if name == "list_sessions":
                raise AttributeError(name)
            return getattr(self._real, name)

    monkeypatch.setattr(session_tools.base, "_get_core", lambda: FakeCore(core))
    rep = _d(bug_hunt_report({"session_id": sid, "format": "json"}))
    assert rep["status"] == "ok"
    assert rep["metrics"]["history"] == []
    assert rep["metrics"]["manual"] == 1
