"""R14-17: scan hat ein Zeit- und ein Dateilimit.

Vorher lief `bughunt(op='scan')` auf `~` ueber den ganzen Baum: 60 s ohne
Ergebnis, ohne Abbruchmoeglichkeit. Jetzt: `timeout` (Default 30 s) und
`max_files` (Default 5000), geprueft VOR dem Lauf.
"""
from __future__ import annotations

import json

import pytest
from code_intel.bughunt.tools.scan import _tree_too_large, bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_start


def call(handler, args):
    out = handler(args)
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture
def project(tmp_path):
    for i in range(3):
        (tmp_path / f"m{i}.py").write_text(f"print({i})\n", encoding="utf-8")
    return tmp_path


def test_tree_too_large_counts_files(project):
    assert _tree_too_large(str(project), 2, deadline=5) == (True, 3)
    too_big, counted = _tree_too_large(str(project), 10, deadline=5)
    assert too_big is False
    assert counted == 3


def test_tree_limit_refuses_before_scanning(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
        "max_files": 1,
    })
    assert result.get("status") == "error"
    assert "zu gross" in json.dumps(result, ensure_ascii=False)


def test_scan_accepts_timeout_and_max_files(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
        "timeout": 10, "max_files": 1000,
    })
    assert result.get("status") != "error", result


def test_invalid_timeout_is_rejected(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
        "timeout": "abc",
    })
    assert result.get("status") == "error"
    assert "timeout" in json.dumps(result)
