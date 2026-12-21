"""T3 — Fixture-Default-Skip (include_tests) und filter.exclude."""

from __future__ import annotations

import json
from pathlib import Path

from code_intel.bughunt.tools.scan import bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_start

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def _d(value):
    return value if isinstance(value, dict) else json.loads(value)


SECRET_A = 'api_key = "abcdefghijklmnop1234"'
SECRET_B = 'token = "zyxwvutsrqponmlk9876"'


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    for rel, content in files.items():
        p = proj / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return proj


def _scan(sid: str, path: Path, **extra):
    args = {"session_id": sid, "path": str(path), "patterns": ["S002"]}
    args.update(extra)
    return _d(bug_hunt_scan(args))


def _start(proj: Path) -> str:
    return _d(bug_hunt_start({"project": str(proj)}))["session_id"]


def test_tests_are_skipped_by_default(tmp_path):
    proj = _project(tmp_path, {
        "src/app.py": SECRET_A + "\n",
        "tests/test_app.py": SECRET_B + "\n",
    })
    sid = _start(proj)
    res = _scan(sid, proj)

    assert res["status"] == "ok", res
    assert res["auto_findings_count"] == 1
    assert res["filtered"] == {"tests": 1, "exclude": 0}
    assert res["fixture_findings_count"] == 0
    assert all("tests/" not in f.get("file", "") for f in res["auto_findings"])


def test_include_tests_brings_them_back(tmp_path):
    proj = _project(tmp_path, {
        "src/app.py": SECRET_A + "\n",
        "tests/test_app.py": SECRET_B + "\n",
    })
    sid = _start(proj)
    res = _scan(sid, proj, **{"filter": {"include_tests": True}})

    assert res["auto_findings_count"] == 2
    assert res["filtered"]["tests"] == 0
    assert res["fixture_findings_count"] == 1


def test_running_the_fixture_dir_directly_is_not_skipped(tmp_path):
    proj = _project(tmp_path, {
        "src/app.py": SECRET_A + "\n",
        "tests/test_app.py": SECRET_B + "\n",
    })
    sid = _start(proj)
    res = _scan(sid, proj / "tests")

    assert res["auto_findings_count"] == 1
    assert res["filtered"]["tests"] == 0


def test_exclude_glob_drops_matching_candidates(tmp_path):
    proj = _project(tmp_path, {
        "src/app.py": SECRET_A + "\n",
        "src/generated/gen.py": SECRET_B + "\n",
    })
    sid = _start(proj)
    res = _scan(sid, proj, **{"filter": {"exclude": ["src/generated/**"]}})

    assert res["auto_findings_count"] == 1
    assert res["filtered"]["exclude"] == 1
    assert all("generated" not in f.get("file", "") for f in res["auto_findings"])


def test_exclude_list_of_text_required(tmp_path):
    proj = _project(tmp_path, {"src/app.py": SECRET_A + "\n"})
    sid = _start(proj)
    res = _scan(sid, proj, **{"filter": {"exclude": "src/**"}})
    assert res["status"] == "error"
    assert "Liste von Texten" in res["message"]
    res2 = _scan(sid, proj, **{"filter": {"exclude": [1, 2]}})
    assert res2["status"] == "error"


def test_include_tests_must_be_bool(tmp_path):
    proj = _project(tmp_path, {"src/app.py": SECRET_A + "\n"})
    sid = _start(proj)
    res = _scan(sid, proj, **{"filter": {"include_tests": "yes"}})
    assert res["status"] == "error"
    assert "include_tests" in res["message"]


def test_default_filter_block_is_present_with_zeros(tmp_path):
    proj = _project(tmp_path, {"src/app.py": SECRET_A + "\n"})
    sid = _start(proj)
    res = _scan(sid, proj)
    assert res["filtered"] == {"tests": 0, "exclude": 0}
