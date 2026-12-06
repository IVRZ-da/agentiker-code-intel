"""R35-L5/L8: leere LSP-Antworten sind Ergebnisse, keine Fehler.

L5: ``implementations``/``type_definition``/``linked_editing`` antworteten auf
ein legitimes Leerergebnis mit ``status: error`` und verschluckten einen echten
Timeout (die Bridge laeuft non-strict und gibt ``None``).

L8: ``code_diagnostics`` pruefte ``if cached:`` — eine leere
``publishDiagnostics``-Liste ("keine Probleme") fiel damit in den
Heuristik-Zweig und trug den Hinweis "LSP server unavailable".
"""
from __future__ import annotations

import json


from code_intel.lsp.extra.completion import code_linked_editing_tool  # noqa: F401
from code_intel.lsp.heuristics import empty_lsp_answer


class FakeBridge:
    command = "fake-lsp"

    def __init__(self, results=None, failure=None, cached=None, linked=None):
        self._results = results if results is not None else []
        self._failure = failure
        self._cached = cached
        self._linked = linked

    def ensure_initialized(self):
        return True

    def open_document(self, path):
        return None

    def _wait_for_document_ready(self, is_first_request=False):
        return None

    def get_cached_diagnostics(self, path):
        return self._cached

    def last_failure(self, max_age=None):
        return self._failure

    def implementations(self, *args):
        return self._results

    def type_definition(self, *args):
        return self._results

    def linked_editing(self, *args):
        return self._linked


class FakeManager:
    def __init__(self, bridge):
        self._bridge = bridge

    def get_bridge(self, lang, path):
        return self._bridge


def _payload(result):
    return json.loads(result)


# ── L5: empty_lsp_answer ──────────────────────────────────────────────

def test_empty_answer_without_failure_is_ok():
    out = _payload(empty_lsp_answer(FakeBridge(), "implementations", "/x.py", 4))
    assert out.get("status") == "ok", out
    assert out.get("count") == 0
    assert "valid empty result" in out.get("note", "")
    assert out.get("method") == "lsp"


def test_empty_answer_with_failure_is_an_error():
    bridge = FakeBridge(failure={"kind": "timeout", "message": "no response in 15s"})
    out = _payload(empty_lsp_answer(bridge, "implementations", "/x.py", 4))
    assert out.get("status") == "error", out
    assert "timeout" in out.get("error", "")
    assert "not checked" in out.get("error", "")


def test_empty_answer_without_bridge_is_ok():
    out = _payload(empty_lsp_answer(None, "type_definition", "/x.py", 1))
    assert out.get("status") == "ok", out


# ── L5: die drei Ops ─────────────────────────────────────────────────

def _patch_manager(monkeypatch, module, bridge):
    monkeypatch.setattr(module, "get_lsp_manager", lambda: FakeManager(bridge))


def test_implementations_empty_is_success(tmp_path, monkeypatch):
    import code_intel.lsp.extra.definition as definition

    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    _patch_manager(monkeypatch, definition, FakeBridge(results=[]))
    out = _payload(definition.code_implementations_tool(str(f), 1))
    assert out.get("status") == "ok", out
    assert out.get("count") == 0
    assert "No implementations found" not in json.dumps(out)


def test_implementations_timeout_is_visible(tmp_path, monkeypatch):
    import code_intel.lsp.extra.definition as definition

    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    bridge = FakeBridge(results=[], failure={"kind": "timeout", "message": "15s"})
    _patch_manager(monkeypatch, definition, bridge)
    out = _payload(definition.code_implementations_tool(str(f), 1))
    assert out.get("status") == "error", out
    assert "timeout" in out.get("error", "")


def test_type_definition_empty_is_success(tmp_path, monkeypatch):
    import code_intel.lsp.extra.definition as definition

    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    _patch_manager(monkeypatch, definition, FakeBridge(results=[]))
    out = _payload(definition.code_type_definition_tool(str(f), 1))
    assert out.get("status") == "ok", out


def test_linked_editing_empty_is_success(tmp_path, monkeypatch):
    import code_intel.lsp.extra.completion as completion

    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    _patch_manager(monkeypatch, completion, FakeBridge(linked=None))
    out = _payload(completion.code_linked_editing_tool(str(f), 1))
    assert out.get("status") == "ok", out
    assert "No linked editing ranges" not in json.dumps(out)


# ── L8: diagnostics ──────────────────────────────────────────────────

def test_clean_server_answer_is_method_lsp(tmp_path, monkeypatch):
    import code_intel.lsp.tools_core as core

    f = tmp_path / "m.py"
    f.write_text("x = 1\n", encoding="utf-8")
    _patch_manager(monkeypatch, core, FakeBridge(cached=[]))
    out = _payload(core.code_diagnostics_tool(str(f)))
    assert out.get("status") == "ok", out
    assert out.get("method") == "lsp", out
    assert out.get("diagnostic_count") == 0
    assert "unavailable" not in json.dumps(out).lower()


def test_real_diagnostics_are_reported(tmp_path, monkeypatch):
    import code_intel.lsp.tools_core as core

    f = tmp_path / "m.py"
    f.write_text("x = 1\n", encoding="utf-8")
    diag = [{"severity": 1, "message": "boom",
             "range": {"start": {"line": 0, "character": 0},
                       "end": {"line": 0, "character": 1}}}]
    _patch_manager(monkeypatch, core, FakeBridge(cached=diag))
    out = _payload(core.code_diagnostics_tool(str(f)))
    assert out.get("method") == "lsp", out
    assert out.get("diagnostic_count") == 1
    assert out.get("errors") == 1


def test_no_bridge_falls_back_with_warning(tmp_path, monkeypatch):
    import code_intel.lsp.tools_core as core

    f = tmp_path / "m.py"
    f.write_text("x = 1\n", encoding="utf-8")

    class NoBridge:
        def get_bridge(self, lang, path):
            return None

    monkeypatch.setattr(core, "get_lsp_manager", lambda: NoBridge())
    out = _payload(core.code_diagnostics_tool(str(f)))
    assert out.get("method") == "ast_heuristic", out
    assert "unavailable" in json.dumps(out).lower()
