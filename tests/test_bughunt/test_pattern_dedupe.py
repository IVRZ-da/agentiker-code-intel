"""R14-01: Abgeleitete Patterns duerfen sich nicht endlos vermehren.

Live-Store vor dem Fix: 3922 Eintraege, davon 200 eindeutig — ein Pattern
("Fehlende Return Types") lag 1262-mal, `assert(` 795-mal, `console.log`
410-mal. `_auto_deduce_patterns` versprach im Kommentar eine Pruefung auf
"gleicher name + scan_query", im Code fehlte sie; `save_pattern` vergab fuer
jeden Aufruf eine neue P00N-ID.
"""
from __future__ import annotations

import pytest
from code_intel.bughunt import bughunt_hooks as hooks
from code_intel.bughunt._compat import patterns as pm


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "PATTERNS_DIR", tmp_path)
    monkeypatch.setattr(pm, "SHARED_PATTERNS_FILE", tmp_path / "shared_patterns.json")
    monkeypatch.setattr(pm, "PATTERNS_CORE_MIGRATED", tmp_path / ".scout_migrated")
    return tmp_path / "shared_patterns.json"


def test_save_pattern_reuses_identical_content(store):
    """Zweimal derselbe Inhalt ohne ID -> eine ID, ein Eintrag."""
    first = pm.save_pattern({"name": "Fehlende Return Types", "scan_query": "await\\(",
                             "scan_file_glob": "**/*.{ts,tsx}"})
    second = pm.save_pattern({"name": "fehlende return types", "scan_query": "await\\(",
                              "scan_file_glob": "**/*.{ts,tsx}"})

    assert first == second
    assert len(pm.list_all_patterns()) == 1


def test_save_pattern_keeps_distinct_queries(store):
    pm.save_pattern({"name": "x", "scan_query": "a\\("})
    pm.save_pattern({"name": "x", "scan_query": "b\\("})
    assert len(pm.list_all_patterns()) == 2


def test_save_pattern_without_query_is_not_deduped(store):
    """Ohne scan_query gibt es keinen sinnvollen Key — dann normale ID-Vergabe."""
    a = pm.save_pattern({"name": "nur name"})
    b = pm.save_pattern({"name": "nur name"})
    assert a != b


def _session_with(findings, bh):
    session = bh.BugHuntSession(project="/p")
    session.findings = findings
    return session


def test_deduce_dedupes_identical_findings(store, bh):
    """Zwei Findings mit identischer Evidence -> genau ein Pattern."""
    session = _session_with([
        {"title": "await ohne await", "evidence": "await\\(", "file": "/p/a.ts",
         "severity": "P2"},
        {"title": "await ohne await", "evidence": "await\\(", "file": "/p/b.ts",
         "severity": "P2"},
    ], bh)

    created = hooks._auto_deduce_patterns(session)

    assert len(created) == 1, created
    assert len(pm.list_all_patterns()) == 1


def test_deduce_respects_existing_store(store, bh):
    """Ein bereits vorhandenes Pattern wird nicht neu abgeleitet."""
    pm.save_pattern({"name": "await ohne await", "scan_query": "await\\(",
                     "scan_file_glob": "**/*.{ts,tsx}"})

    session = _session_with([
        {"title": "await ohne await", "evidence": "await\\(", "file": "/p/a.ts",
         "severity": "P2"},
    ], bh)
    created = hooks._auto_deduce_patterns(session)

    assert created == []
    assert len(pm.list_all_patterns()) == 1


def test_deduce_keeps_different_patterns(store, bh):
    session = _session_with([
        {"title": "await", "evidence": "await\\(", "file": "/p/a.ts", "severity": "P2"},
        {"title": "console", "evidence": "console.log(", "file": "/p/a.ts", "severity": "P2"},
    ], bh)

    created = hooks._auto_deduce_patterns(session)

    assert len(created) == 2
    assert len(pm.list_all_patterns()) == 2
