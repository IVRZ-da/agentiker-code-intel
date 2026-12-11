"""Regressionstests Fixwelle 3 aus Bughunt-Runde 44 (0.6.121).

Thema R44-13: der Negativ-Guard deckte nur ``max_results``/``limit`` ab. Die
uebrigen Deckel liefen mit -1 in den Handler und endeten als stille Nulllaeufe:
``duplicates max_files=-1`` → ``total 0``, ``search_by_error max_findings=-1``
→ 0 Treffer, ``graph_query top_n=-1`` → leere Knotenliste, jeweils ``status ok``.
Jetzt gilt fuer jedes Deckelfeld: 0 = unbegrenzt, negativ = Fehler.
Bericht: ``references/bughunt-runde44.md`` (R44-C3).
"""

import pytest

from code_intel.namespaces import _validate_params

INT = {"type": "integer"}


@pytest.mark.parametrize("field", ["max_results", "limit", "top_n", "max_files", "max_findings"])
def test_r44_w13_negative_cap_is_error(field):
    problem = _validate_params("x", {field: -1}, {field: INT})
    assert problem is not None, field
    assert ">= 0" in problem
    assert field in problem


@pytest.mark.parametrize("field", ["max_results", "limit", "top_n", "max_files", "max_findings"])
def test_r44_w13_zero_stays_unlimited(field):
    assert _validate_params("x", {field: 0}, {field: INT}) is None


def test_r44_w13_future_max_prefix_covered():
    assert _validate_params("x", {"max_nodes": -3}, {"max_nodes": INT}) is not None


def test_r44_w13_non_cap_int_unaffected():
    assert _validate_params("x", {"depth": -1}, {"depth": INT}) is None


def test_r44_w13_bool_not_treated_as_int():
    assert _validate_params("x", {"max_files": False}, {"max_files": {"type": "boolean"}}) is None
