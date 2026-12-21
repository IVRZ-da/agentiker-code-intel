"""U2 — Hooks-Auto-Findings folgen der Cross-Session-Baseline."""

from __future__ import annotations

import json

import pytest
from code_intel.bughunt import bughunt_core as core
from code_intel.bughunt import bughunt_hooks

EVIDENCE = "secret = 'Zx8Qw2Er5Ty7Ui9Op1As3'"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    tracker = core.get_tracker()
    tracker.reset()
    monkeypatch.setattr(bughunt_hooks, "_AUTO_FINDING_CACHE", {})
    yield
    tracker.reset()


def _project(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    return proj


def _seed_session(proj, status: str, evidence: str = EVIDENCE, rule: str = "RULE_X"):
    session = core.BugHuntSession(project=str(proj), scope="auto")
    finding = core.Finding(
        title="Bestehender Fund", severity="P0", file="a.py", line=1,
        evidence=evidence, pattern_id=rule, description="d",
    )
    fid = session.add_finding(finding)
    session.update_finding(fid, {"status": status})
    core.save_session(session)
    return session


def _security_result(file: str = "a.py", line: int = 1, evidence: str = EVIDENCE,
                     rule: str = "RULE_X"):
    finding = {
        "severity": "HIGH", "title": "Hardcoded Secret", "file": file, "line": line,
        "rule": rule, "evidence": evidence, "description": "d", "category": "security",
    }
    return json.dumps({"status": "ok", "findings": {"security": [finding]}})


def _run(proj):
    return bughunt_hooks._auto_create_findings_from_security(
        _security_result(), {"path": str(proj)})


def test_false_positive_from_earlier_session_is_suppressed(tmp_path):
    proj = _project(tmp_path)
    session = _seed_session(proj, "false_positive")
    core.get_tracker().start(session.session_id)

    stats = _run(proj)

    assert stats["baseline_suppressed"] == 1
    assert stats["added"] == 0


def test_wont_fix_is_suppressed(tmp_path):
    proj = _project(tmp_path)
    session = _seed_session(proj, "wont_fix")
    core.get_tracker().start(session.session_id)
    assert _run(proj)["baseline_suppressed"] == 1


def test_fixed_is_not_suppressed(tmp_path):
    proj = _project(tmp_path)
    session = _seed_session(proj, "fixed")
    core.get_tracker().start(session.session_id)

    stats = _run(proj)
    assert stats["baseline_suppressed"] == 0
    assert stats["added"] == 1


def test_different_evidence_is_not_suppressed(tmp_path):
    proj = _project(tmp_path)
    session = _seed_session(proj, "false_positive", evidence="secret = 'AndereWerte123'")
    core.get_tracker().start(session.session_id)

    stats = _run(proj)
    assert stats["baseline_suppressed"] == 0
    assert stats["added"] == 1


def test_disabled_by_env(monkeypatch, tmp_path):
    proj = _project(tmp_path)
    session = _seed_session(proj, "false_positive")
    core.get_tracker().start(session.session_id)
    monkeypatch.setenv("SCOUT_BUGHUNT_BASELINE", "0")

    stats = _run(proj)
    assert stats["baseline_suppressed"] == 0
    assert stats["added"] == 1
