"""T1 — Cross-Session-Baseline: Fingerprint, Index, Suppression im Scan."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from code_intel.bughunt import bughunt_core as core
from code_intel.bughunt.core import baseline as bl
from code_intel.bughunt.tools.scan import bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_finding, bug_hunt_start, bug_hunt_triage


def _d(value):
    return value if isinstance(value, dict) else json.loads(value)


SECRET_LINE = 'api_key = "abcdefghijklmnop1234"\n'


@pytest.fixture(autouse=True)
def _isolated_index(monkeypatch, tmp_path):
    idx = tmp_path / "baseline-index.json"
    monkeypatch.setattr(bl, "baseline_index_path", lambda: idx)
    return idx


def _project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True, exist_ok=True)
    (proj / "src" / "app.py").write_text(SECRET_LINE, encoding="utf-8")
    return proj


def _scan(proj: Path, sid: str | None = None, **extra):
    if sid is None:
        sid = _d(bug_hunt_start({"project": str(proj)}))["session_id"]
    args = {"session_id": sid, "path": str(proj), "patterns": ["S002"]}
    args.update(extra)
    return sid, _d(bug_hunt_scan(args))


def _created_finding(sid: str) -> dict:
    session = core.load_session(sid)
    assert session is not None
    assert session.findings, "Scan hat kein Finding angelegt"
    return session.findings[0]


def _triage(sid: str, finding_id: str, status: str) -> None:
    res = _d(bug_hunt_triage({
        "session_id": sid, "finding_ids": [finding_id], "status": status,
    }))
    assert res.get("status") == "ok", res


# ─── Fingerprint (Unit) ────────────────────────────────────────────────


def test_fingerprint_ignores_whitespace_and_absolute_paths(tmp_path):
    root = str(tmp_path)
    a = bl.fingerprint("S002", "src/app.py", "api_key =  'abcdefghijklmnop1234'", root)
    b = bl.fingerprint("S002", str(tmp_path / "src" / "app.py"),
                       "  api_key =\t'abcdefghijklmnop1234'  ", root)
    assert a == b


def test_fingerprint_differs_on_pattern_file_or_evidence(tmp_path):
    root = str(tmp_path)
    base = bl.fingerprint("S002", "src/app.py", "line", root)
    assert base != bl.fingerprint("S003", "src/app.py", "line", root)
    assert base != bl.fingerprint("S002", "src/other.py", "line", root)
    assert base != bl.fingerprint("S002", "src/app.py", "other", root)


def test_rel_path_and_baseline_root(tmp_path):
    proj = tmp_path / "proj"
    sub = proj / "src"
    sub.mkdir(parents=True)
    assert bl.rel_path(str(sub / "app.py"), str(proj)) == "src/app.py"
    assert bl.rel_path("src/app.py", str(proj)) == "src/app.py"
    assert bl.baseline_root(str(proj), str(sub)) == str(proj.resolve())
    assert bl.baseline_root(str(proj), str(tmp_path / "elsewhere")) == str((tmp_path / "elsewhere").resolve())


# ─── Integration: Scan ────────────────────────────────────────────────


def test_false_positive_is_suppressed_in_later_session(tmp_path):
    proj = _project(tmp_path)
    sid1, res1 = _scan(proj)
    assert res1["auto_findings_count"] == 1, res1.get("baseline")
    finding = _created_finding(sid1)
    assert finding["pattern_id"] == "S002"
    _triage(sid1, finding["id"], "false_positive")

    sid2, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 1
    assert res2["baseline"]["by_pattern"] == {"S002": 1}
    assert res2["auto_findings_count"] == 0


def test_wont_fix_is_suppressed(tmp_path):
    proj = _project(tmp_path)
    sid1, _ = _scan(proj)
    _triage(sid1, _created_finding(sid1)["id"], "wont_fix")

    _, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 1
    assert res2["auto_findings_count"] == 0


def test_fixed_is_not_suppressed(tmp_path):
    proj = _project(tmp_path)
    sid1, _ = _scan(proj)
    _triage(sid1, _created_finding(sid1)["id"], "fixed")

    _, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 0
    assert res2["auto_findings_count"] == 1


def test_open_is_not_suppressed(tmp_path):
    proj = _project(tmp_path)
    _scan(proj)
    _, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 0
    assert res2["auto_findings_count"] == 1


def test_other_project_is_not_suppressed(tmp_path):
    proj_a = _project(tmp_path / "a")
    sid1, _ = _scan(proj_a)
    _triage(sid1, _created_finding(sid1)["id"], "false_positive")

    proj_b = tmp_path / "b" / "proj"
    (proj_b / "src").mkdir(parents=True)
    (proj_b / "src" / "app.py").write_text(SECRET_LINE, encoding="utf-8")
    _, res_b = _scan(proj_b)
    assert res_b["baseline"]["suppressed"] == 0
    assert res_b["auto_findings_count"] == 1


def test_disabled_by_env(monkeypatch, tmp_path):
    proj = _project(tmp_path)
    sid1, _ = _scan(proj)
    _triage(sid1, _created_finding(sid1)["id"], "false_positive")

    monkeypatch.setenv("SCOUT_BUGHUNT_BASELINE", "0")
    _, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 0
    assert res2["auto_findings_count"] == 1


def test_newest_status_wins(tmp_path):
    proj = _project(tmp_path)
    sid1, _ = _scan(proj)
    finding = _created_finding(sid1)
    _triage(sid1, finding["id"], "false_positive")

    # Spaetere Session haelt denselben Fund wieder offen -> kein Baseline-Eintrag.
    later = core.BugHuntSession(project=str(proj))
    later.add_finding(core.Finding(
        title=finding["title"], severity="P0", category=finding.get("category", "security"),
        file=finding.get("file", "src/app.py"), line=finding.get("line", 1),
        pattern_id="S002", evidence=finding.get("evidence", ""),
    ))
    core.save_session(later)

    _, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 0


def test_subdirectory_scan_matches_project_baseline(tmp_path):
    proj = _project(tmp_path)
    sid1, _ = _scan(proj)
    _triage(sid1, _created_finding(sid1)["id"], "false_positive")

    _, res2 = _scan(proj, path=str(proj / "src"))
    assert res2["baseline"]["suppressed"] == 1


def test_corrupt_index_is_rebuilt(_isolated_index, tmp_path):
    proj = _project(tmp_path)
    sid1, _ = _scan(proj)
    _triage(sid1, _created_finding(sid1)["id"], "false_positive")

    _isolated_index.write_text("{kaputt", encoding="utf-8")
    _, res2 = _scan(proj)
    assert res2["baseline"]["suppressed"] == 1


def test_manual_finding_flow_unaffected(tmp_path):
    """op=finding ist kein Auto-Scan-Kandidat und bleibt von der Baseline unberuehrt."""
    proj = _project(tmp_path)
    sid = _d(bug_hunt_start({"project": str(proj)}))["session_id"]
    res = _d(bug_hunt_finding({
        "session_id": sid, "title": "Manueller Fund in Test", "severity": "P2",
        "file": "test/app_test.py", "line": 3, "pattern_id": "S002",
        "evidence": SECRET_LINE.strip(),
    }))
    assert res.get("status") == "ok", res
    assert res.get("finding_id")
