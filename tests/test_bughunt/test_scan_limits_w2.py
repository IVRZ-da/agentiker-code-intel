"""R15-17/20/21/22/36: Scan-Grenzen und Fixture-Zaehler.

- fixture_findings_count war bei auto_add_findings=false immer 0
- allow_file wurde in der Fehlermeldung angeboten, stand nicht im Schema
- _tree_too_large zaehlte node_modules/.git mit (grep schliesst sie aus)
- max_files=-1 ergab ">-1 Dateien" statt eines Wertfehlers
- _is_fixture_file enthielt einen toten Zweig
"""
from __future__ import annotations

import json
from pathlib import Path

from code_intel.bughunt.tools import scan as scan_tools

REPO = Path(__file__).resolve().parents[2]


def _d(x):
    return x if isinstance(x, dict) else json.loads(x)


def test_fixture_count_is_reported_without_auto_add(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_secrets.py").write_text(
        "api_key = 'abcdefghijklmnop1234'\n", encoding="utf-8")

    from code_intel.bughunt.tools.scan import bug_hunt_scan
    from code_intel.bughunt.tools.session import bug_hunt_start

    sid = _d(bug_hunt_start({"project": str(tmp_path)}))["session_id"]
    # T3: Fixture-Pfade werden per Default uebersprungen — der Zaehler wird mit
    # include_tests=True geprueft (Filter selbst: test_scan_filters.py).
    res = _d(bug_hunt_scan({"session_id": sid, "path": str(tmp_path),
                            "patterns": ["S002"], "auto_add_findings": False,
                            "filter": {"include_tests": True}}))

    assert res["fixture_findings_count"] >= 1, res.get("fixture_findings_count")
    assert res["auto_findings"], "der Kandidat muss in der Antwort stehen"


def test_file_hint_does_not_offer_unreachable_option():
    """R15-20: das Schema-Limit (8 Parameter) macht allow_file unerreichbar —
    die Fehlermeldung darf es deshalb nicht anbieten."""
    source = Path(scan_tools.__file__).read_text(encoding="utf-8")
    assert "allow_file=true setzen" not in source


def test_tree_too_large_ignores_excluded_dirs(tmp_path):
    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    for i in range(30):
        (nm / f"f{i}.js").write_text("x\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    too_big, counted = scan_tools._tree_too_large(str(tmp_path), 5, deadline=5)

    assert too_big is False
    assert counted <= 5, counted


def test_tree_too_large_still_counts_real_tree(tmp_path):
    for i in range(12):
        (tmp_path / f"f{i}.py").write_text("x = 1\n", encoding="utf-8")

    too_big, counted = scan_tools._tree_too_large(str(tmp_path), 5, deadline=5)
    assert too_big is True
    assert counted > 5


def test_max_files_must_be_positive():
    from code_intel.bughunt.tools.scan import bug_hunt_scan
    from code_intel.bughunt.tools.session import bug_hunt_start

    tmp = Path("/tmp") / "r15-maxfiles"
    tmp.mkdir(exist_ok=True)
    sid = _d(bug_hunt_start({"project": str(tmp)}))["session_id"]

    for value in (0, -1):
        res = _d(bug_hunt_scan({"session_id": sid, "path": str(tmp),
                                "patterns": ["C011"], "max_files": value}))
        assert res["status"] == "error"
        assert "mindestens 1" in res["message"]


def test_fixture_rule_has_no_dead_branch():
    source = Path(scan_tools.__file__).read_text(encoding="utf-8")
    assert "return name.startswith(\"test_\") and bool(segments & _FIXTURE_DIRS)" not in source
