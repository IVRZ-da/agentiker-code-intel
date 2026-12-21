"""R14-18: Finding-Felder haben eine Obergrenze.

Ein 100-KB-Titel landete unveraendert in jeder Liste: `stats` antwortete mit
100 KB, `list` mit 225 KB (zus\u00e4tzlich doppelte Zaehler).
"""
from __future__ import annotations

import json

import pytest
from code_intel.bughunt.tools.session import bug_hunt_finding, bug_hunt_start


def call(handler, args):
    out = handler(args)
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture
def session_id(tmp_path):
    return call(bug_hunt_start, {"project": str(tmp_path)})["session_id"]


def _finding(sid, **overrides):
    args = {"session_id": sid, "title": "ok", "severity": "P2", "category": "security"}
    args.update(overrides)
    return call(bug_hunt_finding, args)


def test_normal_field_sizes_pass(session_id):
    out = _finding(session_id, title="Kurzer Titel", description="x" * 500)
    assert out.get("status") != "error", out


def test_title_over_limit_is_rejected(session_id):
    out = _finding(session_id, title="T" * 201)
    assert out.get("status") == "error"
    assert "zu lang" in json.dumps(out, ensure_ascii=False)


def test_description_over_limit_is_rejected(session_id):
    out = _finding(session_id, description="D" * 4001)
    assert out.get("status") == "error"
    assert "description" in json.dumps(out)


def test_evidence_over_limit_is_rejected(session_id):
    out = _finding(session_id, evidence="E" * 4001)
    assert out.get("status") == "error"
    assert "evidence" in json.dumps(out)


def test_control_characters_are_rejected(session_id):
    out = _finding(session_id, title="titel\x00mit NUL")
    assert out.get("status") == "error"
    assert "Steuerzeichen" in json.dumps(out, ensure_ascii=False)


def test_newline_in_description_is_allowed(session_id):
    out = _finding(session_id, description="Zeile 1\nZeile 2")
    assert out.get("status") != "error", out
