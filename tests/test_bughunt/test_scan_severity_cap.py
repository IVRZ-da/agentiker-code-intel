"""R14-03 + R14-04: Severity-Cap fair und Summary deckungsgleich.

R14-03: Die Summary zaehlte Roh-Severities, gespeichert wurde gedeckelt — eine
Antwort nannte 41 P0, die Session hatte 2.
R14-04: Der Cap lief in Kandidatenreihenfolge; Testrauschen (C011) verdrangte
P0 aus spaeteren Patterns.
"""
from __future__ import annotations

import json

import pytest
from code_intel.bughunt.tools.scan import bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_start


def call(handler, args):
    out = handler(args)
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture
def project(tmp_path):
    # Fixture-Pfad + P0-Pattern: der Deckel senkt beim Speichern auf P3.
    # R14-28: das Verzeichnis entscheidet — "test_"-Praefix allein gilt nicht
    # mehr als Fixture (sonst wuerde src/test_runner.py entschaerft).
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_secrets.py").write_text(
        "api_key = 'abcdefghijklmnop1234'\n", encoding="utf-8")
    return tmp_path


def test_summary_reports_the_severity_that_is_stored(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    # T3: Fixture-Pfade sind per Default uebersprungen; fuer den Deckel-Test
    # werden sie mit include_tests=True wieder zugelassen.
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["S002"],
        "filter": {"include_tests": True},
    })

    assert result["auto_findings_count"] == 1
    # Der einzige Treffer liegt in einer Fixture-Datei -> beim Speichern P3.
    assert "P0:" not in result["summary"], result["summary"]
    assert "P3: 1 Treffer" in result["summary"], result["summary"]


def test_cap_prefers_severe_candidates(bh):
    """Cap=1, vier Kandidaten: der P0 muss durchkommen, nicht der erste P2."""
    from code_intel.bughunt.tools.scan import _add_auto_findings

    session = bh.BugHuntSession(project="/p")
    scan_result = {"auto_findings": [
        {"title": f"rauschen {i}", "severity": "P2", "category": "code-quality",
         "file": f"/p/a{i}.py", "line": i, "evidence": "print(x)", "pattern_id": "C007"}
        for i in range(3)
    ] + [
        {"title": "echt", "severity": "P0", "category": "security",
         "file": "/p/b.py", "line": 1, "evidence": "api_key=...", "pattern_id": "S002"},
    ]}

    _add_auto_findings(session, scan_result, bh, max_findings=1)

    stored = [f.get("severity") for f in session.findings]
    assert stored == ["P0"], stored
    dropped = scan_result["cap_dropped"]
    assert dropped["count"] == 3
    assert dropped["by_severity"] == {"P2": 3}
    assert dropped["patterns"] == ["C007"]


def test_no_cap_leaves_drop_stats_empty(bh):
    from code_intel.bughunt.tools.scan import _add_auto_findings

    session = bh.BugHuntSession(project="/p")
    scan_result = {"auto_findings": [
        {"title": "eins", "severity": "P1", "category": "security",
         "file": "/p/a.py", "line": 1, "evidence": "x", "pattern_id": "S001"},
    ]}
    _add_auto_findings(session, scan_result, bh, max_findings=10)
    assert scan_result["cap_dropped"]["count"] == 0
    assert scan_result["cap_dropped"]["by_severity"] == {}
