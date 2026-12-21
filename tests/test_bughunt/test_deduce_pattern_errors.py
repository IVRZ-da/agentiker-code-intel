"""R16-14: Programmfehler in der Pattern-Ableitung sind kein Store-Problem.

Vorher zaehlte ``_auto_deduce_patterns`` jede Ausnahme in denselben Topf,
nannte nur den ersten Grund und loggte alles auf debug. Ein AttributeError aus
dem eigenen Code sah damit aus wie eine abgelehnte Validierung.

Neu: erwartbare Ablehnung (ValueError/TimeoutError/PatternStoreCorrupt/OSError)
-> warning mit Gruenden; alles andere -> error mit Traceback (erste drei).
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from code_intel.bughunt import bughunt_hooks
from code_intel.bughunt._compat import patterns as sp


class _Session:
    def __init__(self):
        self.session_id = "s-r16-14"
        self.project = "/tmp/proj"
        self.findings = [
            {"title": "T", "evidence": "x = 1", "file": "a.py",
             "severity": "P2", "category": "other"},
        ]


@pytest.fixture()
def knowing_store(monkeypatch):
    """Dedupe-Index leer, sonst greift der Skip-Zweig vor save_pattern."""
    monkeypatch.setattr(bughunt_hooks, "_pattern_content_keys", lambda: set())


def test_programming_error_is_logged_as_error(monkeypatch, knowing_store, caplog):
    def _boom(_data):
        raise AttributeError("'NoneType' object has no attribute 'strip'")

    monkeypatch.setattr(sp, "save_pattern", _boom)
    with caplog.at_level(logging.DEBUG, logger="code_intel.bughunt.bughunt_hooks"):
        result = bughunt_hooks._auto_deduce_patterns(_Session())

    assert result == []
    messages = [r.getMessage() for r in caplog.records]
    assert any("Programmfehler" in m for m in messages), messages
    error_records = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert error_records, "Programmfehler muessen ueber debug hinaus sichtbar sein"
    # und NICHT als "nicht abgeleitet" (Store-)Warnung gezaehlt werden
    assert not any("nicht abgeleitet" in m for m in messages)


def test_validation_error_is_a_warning_with_reason(monkeypatch, knowing_store, caplog):
    def _reject(_data):
        raise ValueError("name ist erforderlich")

    monkeypatch.setattr(sp, "save_pattern", _reject)
    with caplog.at_level(logging.INFO, logger="code_intel.bughunt.bughunt_hooks"):
        result = bughunt_hooks._auto_deduce_patterns(_Session())

    assert result == []
    messages = [r.getMessage() for r in caplog.records]
    assert any("nicht abgeleitet" in m and "name ist erforderlich" in m
               for m in messages), messages
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


def test_store_corrupt_is_a_skip_not_a_program_error(monkeypatch, knowing_store, caplog):
    def _corrupt(_data):
        raise sp.PatternStoreCorrupt("kaputt")

    monkeypatch.setattr(sp, "save_pattern", _corrupt)
    with caplog.at_level(logging.DEBUG, logger="code_intel.bughunt.bughunt_hooks"):
        bughunt_hooks._auto_deduce_patterns(_Session())

    messages = [r.getMessage() for r in caplog.records]
    assert any("nicht abgeleitet" in m for m in messages), messages
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


def test_success_path_still_returns_ids(monkeypatch, knowing_store):
    monkeypatch.setattr(sp, "save_pattern", lambda d: "PAT_X")
    assert bughunt_hooks._auto_deduce_patterns(_Session()) == ["PAT_X"]


def test_reasons_are_aggregated_per_run(monkeypatch, caplog):
    calls = {"n": 0}

    def _mixed(_data):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("erster Grund")
        raise ValueError("zweiter Grund")

    session = SimpleNamespace(session_id="s2", project="/tmp",
                              findings=[{"title": "A", "evidence": "x=1", "file": "a.py"},
                                        {"title": "B", "evidence": "y=2", "file": "b.py"}])
    monkeypatch.setattr(bughunt_hooks, "_pattern_content_keys", lambda: set())
    monkeypatch.setattr(sp, "save_pattern", _mixed)
    with caplog.at_level(logging.INFO, logger="code_intel.bughunt.bughunt_hooks"):
        bughunt_hooks._auto_deduce_patterns(session)

    warn = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warn and "2 Pattern(s)" in warn[0], warn
    assert "erster Grund" in warn[0] and "zweiter Grund" in warn[0], warn
