"""Regressionstests Fixwelle 2 aus Bughunt-Runde 44 (0.6.120).

Thema R44-08: ``completion`` und ``folding_range`` gaben bei einem Server-Timeout
exakt dieselbe Antwort wie bei „nichts vorzuschlagen" (``status ok``, leere
Liste, kein ``lsp_error``). Nach 15 s Timeout las der Agent „an dieser Stelle
gibt es nichts zu vervollständigen". Der Fehlschlag liegt in
``bridge.last_failure()`` und wird jetzt gemeldet.
Bericht: ``references/bughunt-runde44.md`` (R44-B3).
"""

import json

import pytest

import code_intel.lsp.extra.completion as _completion
from code_intel.lsp.extra.completion import (
    code_completion_tool,
    code_folding_range_tool,
)

TIMEOUT = {"kind": "timeout", "message": "request timed out after 15.0s"}


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


class _Bridge:
    def __init__(self, result=None, failure=None):
        self.result = result
        self.failure = failure

    def ensure_initialized(self):
        return True

    def completion(self, *args, **kwargs):
        return self.result

    def folding_range(self, *args, **kwargs):
        return self.result

    def last_failure(self, max_age=None, method=None, include_unsupported=False):
        # R47: die echte Bridge filtert seit R46-B-05 auf die Methode.
        return self.failure


class _Manager:
    def __init__(self, bridge):
        self.bridge = bridge

    def get_bridge(self, *args, **kwargs):
        return self.bridge


@pytest.fixture()
def pyfile(tmp_path):
    p = tmp_path / "m.py"
    p.write_text("def f(x):\n    return x\n\n\ndef g():\n    return 1\n", encoding="utf-8")
    return p


def _install(monkeypatch, bridge):
    # Modul-Objekt patchen, nicht den String-Pfad: ``code_intel.lsp.extra`` hat
    # das Submodul nicht als Attribut, solange es nicht explizit importiert ist.
    monkeypatch.setattr(_completion, "get_lsp_manager", lambda: _Manager(bridge))


# ── completion ─────────────────────────────────────────────────────────────


def test_r44_w8_completion_timeout_reports_lsp_error(monkeypatch, pyfile):
    _install(monkeypatch, _Bridge(result=None, failure=TIMEOUT))
    data = _payload(code_completion_tool(path=str(pyfile), line=2, language="python"))
    assert data["status"] == "ok", data
    assert data["lsp_error"]["kind"] == "timeout"
    assert "did not answer" in data["note"]
    assert "retry" in data["hint"]


def test_r44_w8_completion_empty_answer_stays_quiet(monkeypatch, pyfile):
    _install(monkeypatch, _Bridge(result=None, failure=None))
    data = _payload(code_completion_tool(path=str(pyfile), line=2, language="python"))
    assert data["status"] == "ok", data
    assert "lsp_error" not in data
    assert data["note"] == "no completions at this position"


def test_r44_w8_completion_items_empty_stays_quiet(monkeypatch, pyfile):
    _install(monkeypatch, _Bridge(result={"items": []}, failure=None))
    data = _payload(code_completion_tool(path=str(pyfile), line=2, language="python"))
    assert "lsp_error" not in data


# ── folding_range ──────────────────────────────────────────────────────────


def test_r44_w8_folding_timeout_with_ast_fallback(monkeypatch, pyfile):
    _install(monkeypatch, _Bridge(result=None, failure=TIMEOUT))
    data = _payload(code_folding_range_tool(path=str(pyfile), language="python"))
    assert data["status"] == "ok", data
    assert data["source"] == "ast-fallback"
    assert data["lsp_error"]["kind"] == "timeout"
    assert data["total"] >= 1


def test_r44_w8_folding_timeout_without_fallback(monkeypatch, tmp_path):
    empty = tmp_path / "empty.py"
    empty.write_text("", encoding="utf-8")
    _install(monkeypatch, _Bridge(result=None, failure=TIMEOUT))
    data = _payload(code_folding_range_tool(path=str(empty), language="python"))
    assert data["lsp_error"]["kind"] == "timeout"
    assert "did not answer" in data["note"]


def test_r44_w8_folding_empty_answer_stays_quiet(monkeypatch, tmp_path):
    empty = tmp_path / "empty.py"
    empty.write_text("", encoding="utf-8")
    _install(monkeypatch, _Bridge(result=None, failure=None))
    data = _payload(code_folding_range_tool(path=str(empty), language="python"))
    assert "lsp_error" not in data
    assert data["note"] == "file has no foldable regions"
