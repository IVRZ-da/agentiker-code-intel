"""R14-12 + R14-28: Fixture-Heuristik und Severity-Deckel.

R14-28: ``test_``-Praefix galt ueberall — auch fuer echte Produktionsmodule
(``src/test_runner.py``, ``app/test_model.py``), die dadurch auf P3 fielen.
R14-12: gedeckelt wurden nur P0/P1; C011 (``assert``, P2) bestimmte mit 6211
Treffern aus ``tests/`` Zaehlung und Cap.
"""
from __future__ import annotations

import pytest
from code_intel.bughunt.tools.scan import _capped_severity, _is_fixture_file


@pytest.mark.parametrize("path,expected", [
    ("tests/test_scan.py", True),
    ("tests/conftest.py", True),
    ("src/foo_test.py", True),
    ("web/app.spec.ts", True),
    ("app/test_model.py", False),
    ("src/test_runner.py", False),
    ("src/contest.py", False),
])
def test_fixture_detection(path, expected):
    assert _is_fixture_file(path) is expected


@pytest.mark.parametrize("severity,path,expected", [
    ("P0", "tests/test_x.py", "P3"),
    ("P1", "tests/test_x.py", "P3"),
    ("P2", "tests/test_x.py", "P3"),
    ("P3", "tests/test_x.py", "P3"),
    ("P4", "tests/test_x.py", "P4"),
    ("P2", "src/app.py", "P2"),
    ("P0", "src/test_runner.py", "P0"),
])
def test_cap_covers_all_fixture_hits(severity, path, expected):
    assert _capped_severity(severity, path) == expected
