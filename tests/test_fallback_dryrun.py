"""Text-Fallback: Dry-Run und Apply finden dieselben Stellen (R9A-05).

``code_batch_refactor(dry_run=True)`` meldete Treffer, die der anschliessende
Apply-Lauf verweigerte — beide Pfade kompilierten das Muster unterschiedlich:
der Scan nur ``re.compile``/``re.escape``, der Apply lehnte zusaetzlich
ast-grep-Metavariablen ab und nahm Codefragmente woertlich.
"""

from __future__ import annotations

import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel.tools.batch import (  # noqa: E402
    _fallback_apply,
    _fallback_scan,
    _compile_fallback_pattern,
)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("old_fn()\nvalue = 1\n", "utf-8")
    (tmp_path / "b.py").write_text("old_fn(); old_fn()\n", "utf-8")
    return tmp_path


class TestCompileIsShared:
    def test_code_fragment_is_literal(self):
        compiled = _compile_fallback_pattern("old_fn()")
        assert compiled is not None
        assert compiled.findall("old_fn() old_fn_x") == ["old_fn()"]

    def test_metavariable_is_not_evaluated(self):
        """`$ARG` kann der Text-Fallback nicht auswerten — beide Seiten: 0."""
        assert _compile_fallback_pattern("old_fn($ARG)") is None

    def test_plain_regex_still_works(self):
        compiled = _compile_fallback_pattern(r"old_\w+")
        assert compiled is not None
        assert compiled.findall("old_fn old_x") == ["old_fn", "old_x"]


class TestScanAndApplyAgree:
    def test_code_fragment_dry_run_matches_apply(self, project):
        scanned = _fallback_scan(str(project), "old_fn()", "*.py")
        assert scanned, "Dry-Run muss Treffer melden"
        applied = _fallback_apply(str(project), "old_fn()", "new_fn()", "*.py")
        scan_files = {entry["path"] for entry in scanned}
        apply_files = {entry["path"] for entry in applied}
        assert scan_files == apply_files

    def test_metavariable_pattern_is_empty_on_both_sides(self, project):
        assert _fallback_scan(str(project), "old_fn($ARG)", "*.py") == []
        assert _fallback_apply(str(project), "old_fn($ARG)", "new_fn($ARG)", "*.py") == []
