"""Regressionstests Runde 45, Welle 2 — R45-A-01 (verschachtelte Treffer).

``foo(foo(1))`` mit einem mehrzeiligen inneren Treffer: der aeussere ``er``-Index
zeigte nach der inneren Ersetzung hinter das Dateiende, ``lines_out[sr:er + 1]``
schluckte Folgezeilen und der Op meldete ``status ok`` / ``applied: true``.
Fix: es werden nur die aeussersten, nicht ueberlappenden Treffer angewandt und die
Zahl der gefundenen bleibt als ``matches_found`` sichtbar.
"""

from __future__ import annotations

from pathlib import Path

from code_intel.tools.refactor_extractor import _code_refactor_single_file


class _P:
    def __init__(self, line: int, column: int):
        self.line = line
        self.column = column


class _R:
    def __init__(self, sl, sc, el, ec):
        self.start, self.end = _P(sl, sc), _P(el, ec)


class _M:
    def __init__(self, sl, sc, el, ec):
        self._range = _R(sl, sc, el, ec)

    def range(self):
        return self._range


NESTED = "foo(\n    foo(\n        1\n    )\n)\nx = 9\ny = 10\n"


def _sel(matches):
    """Lazy-Import: die Gegenprobe ohne den Fix soll sammeln koennen, nicht brechen."""
    from code_intel.tools.pattern import _select_outermost

    return _select_outermost(matches)


def test_nested_multiline_keeps_following_lines(tmp_path: Path):
    target = tmp_path / "t.py"
    target.write_text(NESTED, encoding="utf-8")
    result = _code_refactor_single_file(target, "foo($A)", "bar($A)", "python", False, 0)
    after = target.read_text(encoding="utf-8")
    # die eigentliche Regression: Folgezeilen duerfen nicht verschwinden
    assert "x = 9" in after
    assert "y = 10" in after
    assert "bar(foo(" in after
    compile(after, str(target), "exec")
    assert result["applied"] is True


def test_nested_counters_are_honest(tmp_path: Path):
    target = tmp_path / "t.py"
    target.write_text(NESTED, encoding="utf-8")
    result = _code_refactor_single_file(target, "foo($A)", "bar($A)", "python", False, 0)
    assert result["match_count"] == 1
    assert result["matches_found"] == 2
    assert result["nested_skipped"] == 1
    assert len(result["changes"]) == 1


def test_flat_matches_all_applied(tmp_path: Path):
    target = tmp_path / "t.py"
    target.write_text("a = foo(1)\nb = foo(2)\n", encoding="utf-8")
    result = _code_refactor_single_file(target, "foo($A)", "bar($A)", "python", False, 0)
    after = target.read_text(encoding="utf-8")
    assert "bar(1)" in after and "bar(2)" in after
    assert result["match_count"] == 2
    assert result["matches_found"] == 2
    assert "nested_skipped" not in result


def test_dry_run_reports_same_counters_without_writing(tmp_path: Path):
    target = tmp_path / "t.py"
    target.write_text(NESTED, encoding="utf-8")
    result = _code_refactor_single_file(target, "foo($A)", "bar($A)", "python", True, 0)
    assert target.read_text(encoding="utf-8") == NESTED
    assert result["applied"] is False
    assert result["match_count"] == 1
    assert result["matches_found"] == 2


def test_select_outermost_prefers_the_outer_span():
    keep, skipped = _sel([_M(0, 0, 4, 1), _M(1, 4, 3, 5)])
    assert keep == [0]
    assert skipped == 1


def test_select_outermost_keeps_disjoint_spans():
    keep, skipped = _sel([_M(0, 4, 0, 9), _M(1, 4, 1, 9)])
    assert keep == [0, 1]
    assert skipped == 0


def test_select_outermost_same_start_longer_wins():
    keep, _skipped = _sel([_M(0, 0, 0, 5), _M(0, 0, 0, 9)])
    assert keep == [1]
