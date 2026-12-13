"""Regressionstests Runde 48 — R45-C-03: Deckel 0 in den Legacy-Tools."""

from __future__ import annotations

import json


def test_expand_limits_maps_zero_to_unlimited():
    from code_intel._legacy_facade import _UNLIMITED, expand_limits

    assert expand_limits({"max_count": 0})["max_count"] == _UNLIMITED
    assert expand_limits({"max_files": 0})["max_files"] == _UNLIMITED


def test_expand_limits_leaves_other_values_alone():
    from code_intel._legacy_facade import expand_limits

    src = {"max_count": 0, "max_files": 7, "path": "."}
    out = expand_limits(src)
    assert out["max_files"] == 7
    assert out["path"] == "."
    assert src["max_count"] == 0  # Original unangetastet


def test_legacy_facade_expands_before_the_handler_sees_it():
    from code_intel._legacy_facade import _UNLIMITED, legacy_facade

    seen: dict = {}

    def _handler(args, **kw):
        seen.update(args)
        return json.dumps({"status": "ok", "count": 3})

    guarded = legacy_facade({"name": "code_git_hotspots"}, _handler)
    guarded({"max_count": 0, "path": "."})
    assert seen["max_count"] == _UNLIMITED


def test_legacy_facade_keeps_positive_limit():
    from code_intel._legacy_facade import legacy_facade

    seen: dict = {}

    def _handler(args, **kw):
        seen.update(args)
        return json.dumps({"status": "ok"})

    legacy_facade({"name": "code_git_log"}, _handler)({"max_count": 25})
    assert seen["max_count"] == 25
