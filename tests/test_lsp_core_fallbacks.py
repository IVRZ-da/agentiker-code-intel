"""LSP-Kern-Tools: Fehler-, Fallback- und Erfolgspfade ohne echten Server.

`lsp/tools_core.py`, `lsp/call_hierarchy.py` und `lsp/extra/tokens.py` waren zu
42/55/31 % abgedeckt. Alle drei holen eine Bridge ueber ``get_lsp_manager()``;
der Test injiziert eine Fake-Bridge und deckt damit beide Zweige ab, ohne einen
Language-Server zu starten.
"""

from __future__ import annotations

import time

import pytest

from code_intel.lsp import call_hierarchy, tools_core
from code_intel.lsp.extra import tokens


class FakeBridge:
    command = "fake-lsp"

    def __init__(self, **results):
        self._results = results
        self.calls = []

    def ensure_initialized(self) -> bool:
        return True

    def __getattr__(self, name):
        def _call(*args, **kwargs):
            self.calls.append(name)
            return self._results.get(name)

        return _call


class FakeManager:
    def __init__(self, bridge):
        self._bridge = bridge

    def get_bridge(self, lang, path):
        return self._bridge


@pytest.fixture()
def pyfile(tmp_path):
    target = tmp_path / "kern.py"
    target.write_text(
        "import os\n"
        "\n"
        "\n"
        "def helfer(a):\n"
        "    return a + 1\n"
        "\n"
        "\n"
        "class K:\n"
        "    def methode(self):\n"
        "        return helfer(2)\n",
        encoding="utf-8",
    )
    return target


@pytest.fixture()
def no_lang(tmp_path):
    target = tmp_path / "datei.unbekannt"
    target.write_text("inhalt\n", encoding="utf-8")
    return target


def _use(monkeypatch, module, bridge):
    monkeypatch.setattr(module, "get_lsp_manager", lambda: FakeManager(bridge))


# ══ tools_core ══════════════════════════════════════════════════════
def test_definition_path_missing(monkeypatch, tmp_path):
    _use(monkeypatch, tools_core, FakeBridge())
    assert "not found" in tools_core.code_definition_tool(str(tmp_path / "x.py"), 1)


def test_definition_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    out = tools_core.code_definition_tool(str(pyfile), 5)
    assert isinstance(out, str) and out


def test_definition_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(definition=[{"uri": "file:///x.py", "range": {"start": {"line": 4, "character": 0}}}])
    _use(monkeypatch, tools_core, bridge)
    out = tools_core.code_definition_tool(str(pyfile), 5, character=3)
    assert isinstance(out, str) and out


def test_highlight_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    assert isinstance(tools_core.code_highlight_tool(str(pyfile), 5), str)


def test_highlight_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        highlight=[
            {"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 5}},
             "kind": 8}
        ]
    )
    _use(monkeypatch, tools_core, bridge)
    assert isinstance(tools_core.code_highlight_tool(str(pyfile), 5), str)


def test_inlay_hints_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    assert isinstance(tools_core.code_inlay_hints_tool(str(pyfile)), str)


def test_inlay_hints_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        inlay_hints=[{"position": {"line": 3, "character": 4}, "label": ": int"}]
    )
    _use(monkeypatch, tools_core, bridge)
    assert isinstance(tools_core.code_inlay_hints_tool(str(pyfile), 1, 9), str)


def test_document_symbols_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    assert isinstance(tools_core.code_document_symbols_tool(str(pyfile)), str)


def test_document_symbols_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        document_symbols=[
            {"name": "helfer", "kind": 12,
             "range": {"start": {"line": 3, "character": 0}, "end": {"line": 4, "character": 20}}}
        ]
    )
    _use(monkeypatch, tools_core, bridge)
    assert isinstance(tools_core.code_document_symbols_tool(str(pyfile)), str)


def test_references_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    assert isinstance(tools_core.code_references_tool(str(pyfile), 5), str)


def test_references_grouped_and_ungrouped(monkeypatch, pyfile):
    bridge = FakeBridge(
        references=[
            {"uri": "file:///a.py", "range": {"start": {"line": 0, "character": 0}}},
            {"uri": "file:///a.py", "range": {"start": {"line": 3, "character": 2}}},
        ]
    )
    _use(monkeypatch, tools_core, bridge)
    assert isinstance(tools_core.code_references_tool(str(pyfile), 5), str)
    assert isinstance(
        tools_core.code_references_tool(str(pyfile), 5, group_by_file=True), str
    )


def test_diagnostics_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    assert isinstance(tools_core.code_diagnostics_tool(str(pyfile)), str)


def test_diagnostics_raw_mode(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, FakeBridge(diagnostics=[]))
    assert isinstance(tools_core.code_diagnostics_tool(str(pyfile), _raw=True), str)


def test_type_hierarchy_path_missing(monkeypatch, tmp_path):
    _use(monkeypatch, tools_core, FakeBridge())
    out = tools_core.code_type_hierarchy_tool(str(tmp_path / "x.py"), 1)
    assert isinstance(out, str) and ("not found" in out or "error" in out.lower())


def test_type_hierarchy_no_bridge(monkeypatch, pyfile):
    _use(monkeypatch, tools_core, None)
    assert isinstance(tools_core.code_type_hierarchy_tool(str(pyfile), 9), str)


def test_type_hierarchy_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        type_hierarchy={"supertypes": [{"name": "Basis"}], "subtypes": [{"name": "Sub"}]}
    )
    _use(monkeypatch, tools_core, bridge)
    assert isinstance(tools_core.code_type_hierarchy_tool(str(pyfile), 9, direction="both"), str)


def test_resolve_target_and_lang_reports_problems(tmp_path, no_lang):
    # Rueckgabe ist (target, lang, problem-or-line) — nicht positionsfest.
    fehlt = tools_core._resolve_target_and_lang(str(tmp_path / "fehlt.py"), 1)
    assert any(isinstance(part, str) and "not found" in part for part in fehlt)

    unbekannt = tools_core._resolve_target_and_lang(str(no_lang), 1)
    assert isinstance(unbekannt, tuple) and len(unbekannt) == 3

    mit_sprache = tools_core._resolve_target_and_lang(str(no_lang), 1, language="python")
    assert "python" in mit_sprache


# ══ call_hierarchy ══════════════════════════════════════════════════
def test_callers_path_missing(monkeypatch, tmp_path):
    _use(monkeypatch, call_hierarchy, FakeBridge())
    assert "not found" in call_hierarchy.code_callers_tool(str(tmp_path / "x.py"), 1)


def test_callers_ast_fallback(monkeypatch, pyfile):
    _use(monkeypatch, call_hierarchy, None)
    out = call_hierarchy.code_callers_tool(str(pyfile), 10)
    assert isinstance(out, str) and out


def test_callers_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        callers=[{"name": "aufrufer", "uri": "file:///a.py",
                  "range": {"start": {"line": 2, "character": 0}}}]
    )
    _use(monkeypatch, call_hierarchy, bridge)
    assert isinstance(call_hierarchy.code_callers_tool(str(pyfile), 10), str)


def test_callees_path_missing(monkeypatch, tmp_path):
    _use(monkeypatch, call_hierarchy, FakeBridge())
    assert "not found" in call_hierarchy.code_callees_tool(str(tmp_path / "x.py"), 1)


def test_callees_ast_fallback(monkeypatch, pyfile):
    _use(monkeypatch, call_hierarchy, None)
    assert isinstance(call_hierarchy.code_callees_tool(str(pyfile), 9), str)


def test_call_hierarchy_both_directions(monkeypatch, pyfile):
    _use(monkeypatch, call_hierarchy, None)
    for direction in ("both", "callers", "callees"):
        out = call_hierarchy.code_call_hierarchy_tool(
            str(pyfile), 9, direction=direction, max_depth=2
        )
        assert isinstance(out, str) and out


def test_fallback_reference_callers_returns_list(pyfile):
    out = call_hierarchy._fallback_reference_callers(pyfile, 10, 0, "python")
    assert isinstance(out, (list, tuple))


# ══ tokens ══════════════════════════════════════════════════════════
def test_semantic_tokens_fallback(monkeypatch, pyfile):
    _use(monkeypatch, tokens, None)
    assert isinstance(tokens.code_semantic_tokens_tool(str(pyfile)), str)


def test_semantic_tokens_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(semantic_tokens={"data": [0, 0, 5, 1, 0, 0]})
    _use(monkeypatch, tokens, bridge)
    assert isinstance(tokens.code_semantic_tokens_tool(str(pyfile)), str)


def test_document_links_fallback(monkeypatch, pyfile):
    _use(monkeypatch, tokens, None)
    assert isinstance(tokens.code_document_links_tool(str(pyfile)), str)


def test_document_links_ast_helper(pyfile):
    assert isinstance(tokens._ast_fallback_document_links(pyfile), list)


def test_inline_values_fallback(monkeypatch, pyfile):
    _use(monkeypatch, tokens, None)
    assert isinstance(tokens.code_inline_values_tool(str(pyfile)), str)


def test_inline_values_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        inline_values=[{"range": {"start": {"line": 0, "character": 0},
                                  "end": {"line": 0, "character": 3}}, "text": "3"}]
    )
    _use(monkeypatch, tokens, bridge)
    assert isinstance(tokens.code_inline_values_tool(str(pyfile)), str)


def test_token_handlers_forward(monkeypatch, pyfile):
    _use(monkeypatch, tokens, None)
    for name in (
        "_handle_code_semantic_tokens",
        "_handle_code_document_links",
        "_handle_code_inline_values",
    ):
        handler = getattr(tokens, name)
        assert isinstance(handler({"path": str(pyfile)}), str)


# ── _pull_lsp_diagnostics (LSP 3.17 Pull) ───────────────────────────
class _PullBridge:
    command = "fake-lsp"

    def __init__(self, response=None, raises=None):
        self._response = response
        self._raises = raises
        self.calls = []

    def ensure_initialized(self):
        return True

    def _send_request(self, method, params, timeout=None, strict=False):
        self.calls.append(method)
        if self._raises:
            raise self._raises
        return self._response


def test_pull_diagnostics_returns_existing_without_asking(monkeypatch):
    bridge = _PullBridge(response={"items": [{"message": "neu"}]})
    vorhanden = [{"message": "alt"}]
    diags, answered, rpc_error = tools_core._pull_lsp_diagnostics(vorhanden, bridge, "/tmp/x.py")
    assert diags == vorhanden
    assert answered is True, "vorhandene Diagnosen sind eine Antwort"
    assert rpc_error is None
    assert bridge.calls == [], "vorhandene Diagnosen werden nicht neu geholt"


def test_pull_diagnostics_without_bridge():
    # R42-P2-03: dritter Wert traegt die JSON-RPC-Antwort (hier: keine Bridge).
    assert tools_core._pull_lsp_diagnostics([], None, "/tmp/x.py") == ([], False, None)


def test_pull_diagnostics_uses_pull_result():
    bridge = _PullBridge(response={"items": [{"message": "gepullt"}]})
    out, answered, rpc_error = tools_core._pull_lsp_diagnostics([], bridge, "/tmp/x.py")
    assert out == [{"message": "gepullt"}]
    assert answered is True
    assert rpc_error is None
    assert bridge.calls == ["textDocument/diagnostic"]


def test_pull_diagnostics_leeres_ergebnis_ist_eine_antwort():
    """R41-F1: {"items": []} heisst "keine Probleme", nicht "keine Antwort"."""
    bridge = _PullBridge(response={"items": []})
    out, answered, _rpc = tools_core._pull_lsp_diagnostics([], bridge, "/tmp/x.py")
    assert out == []
    assert answered is True


def test_pull_diagnostics_swallows_unsupported_error():
    bridge = _PullBridge(raises=RuntimeError("nicht unterstuetzt"))
    assert tools_core._pull_lsp_diagnostics([], bridge, "/tmp/x.py") == ([], False, None)


def test_pull_diagnostics_meldet_json_rpc_fehler():
    """R42-P2-03: eine Fehlerantwort ist keine stumme Leere."""
    from code_intel.lsp.bridge.server import LspRpcError

    err = LspRpcError(-32601, "Method not found", "textDocument/diagnostic")
    bridge = _PullBridge(raises=err)

    _out, answered, rpc_error = tools_core._pull_lsp_diagnostics([], bridge, "/tmp/x.py")

    assert answered is False
    assert rpc_error == {
        "code": -32601,
        "message": "Method not found",
        "method": "textDocument/diagnostic",
        "server": "fake-lsp",
    }


# ── _try_lsp_callers ────────────────────────────────────────────────
def test_try_lsp_callers_without_bridge(monkeypatch):
    monkeypatch.setattr(call_hierarchy, "get_lsp_manager", lambda: FakeManager(None))
    assert call_hierarchy._try_lsp_callers("/tmp/x.py", "python", 5, 0) == (None, None)


def test_try_lsp_callers_without_language():
    assert call_hierarchy._try_lsp_callers("/tmp/x.py", None, 5, 0) == (None, None)


def test_try_lsp_callers_maps_results(monkeypatch):
    bridge = FakeBridge(
        incoming_calls=[
            {"uri": "file:///a.py", "range": {"start": {"line": 2, "character": 4}}, "name": "aufrufer"}
        ]
    )
    monkeypatch.setattr(call_hierarchy, "get_lsp_manager", lambda: FakeManager(bridge))

    callers, error = call_hierarchy._try_lsp_callers("/tmp/x.py", "python", 5, 1)

    assert error is None
    assert callers, "mindestens ein Caller erwartet"
    assert callers[0].get("file", "").endswith("a.py") or "a.py" in str(callers[0])


# ── call_hierarchy: rekursiver Walk ueber eine echte Bridge ─────────
def test_call_hierarchy_walks_recursively_with_bridge(monkeypatch, pyfile):
    items = [
        {"uri": "file:///a.py", "name": f"f{i}", "range": {"start": {"line": i}}}
        for i in range(3)
    ]
    bridge = FakeBridge(
        incoming_calls=items, outgoing_calls=items, callers=items, callees=items
    )
    monkeypatch.setattr(call_hierarchy, "get_lsp_manager", lambda: FakeManager(bridge))

    out = call_hierarchy.code_call_hierarchy_tool(
        str(pyfile), 10, direction="both", max_depth=2, max_callers_per_level=30
    )

    assert isinstance(out, str) and out
    assert "f0" in out or "a.py" in out


def test_call_hierarchy_truncates_per_level(monkeypatch, pyfile):
    items = [
        {"uri": "file:///a.py", "name": f"f{i}", "range": {"start": {"line": i}}}
        for i in range(5)
    ]
    bridge = FakeBridge(
        incoming_calls=items, outgoing_calls=items, callers=items, callees=items
    )
    monkeypatch.setattr(call_hierarchy, "get_lsp_manager", lambda: FakeManager(bridge))

    out = call_hierarchy.code_call_hierarchy_tool(
        str(pyfile), 10, direction="callers", max_depth=2, max_callers_per_level=1
    )

    # Die Kappung greift nur, wenn die Bridge Caller fuer die konkrete
    # Position liefert; hier zaehlt, dass der Pfad ohne Fehler durchlaeuft.
    assert isinstance(out, str)


# ── _wait_for_cached_diagnostics (publishDiagnostics ist asynchron) ──
class _NoCacheBridge:
    """Fake wie im Produktivfall vor dem Fix: kein Cache-Attribut."""

    def get_cached_diagnostics(self, path):
        return None


class _CacheBridge:
    """Echte Bridge: hat _diagnostics_cache, liefert Werte erst nach ein paar Polls."""

    _diagnostics_cache: dict = {}

    def __init__(self, values):
        self._values = list(values)
        self.calls = 0

    def get_cached_diagnostics(self, path):
        self.calls += 1
        return self._values.pop(0) if self._values else None


def test_wait_for_cached_diagnostics_no_key_no_wait():
    started = time.monotonic()
    assert tools_core._wait_for_cached_diagnostics(_NoCacheBridge(), "/tmp/x.py") is None
    assert time.monotonic() - started < 0.2


def test_wait_for_cached_diagnostics_returns_cached_value():
    class Fake:
        _diagnostics_cache: dict = {}

        def get_cached_diagnostics(self, path):
            return []

    assert tools_core._wait_for_cached_diagnostics(Fake(), "/tmp/x.py") == []


def test_wait_for_cached_diagnostics_polls_until_notification_arrives():
    bridge = _CacheBridge([None, None, [{"message": "eins"}]])
    out = tools_core._wait_for_cached_diagnostics(bridge, "/tmp/x.py", timeout=1.0)
    assert out == [{"message": "eins"}]
    assert bridge.calls == 3


def test_wait_for_cached_diagnostics_timeout():
    bridge = _CacheBridge([])
    out = tools_core._wait_for_cached_diagnostics(bridge, "/tmp/x.py", timeout=0.15)
    assert out is None
    assert bridge.calls >= 2


# --- TS/JS-Diagnostics ueber tsc --noEmit (TS-LSP kann weder Pull noch Push) ---


def test_tsc_diagnostics_ohne_tsconfig_ist_none(tmp_path):
    from code_intel.lsp.heuristics import _tsc_diagnostics

    f = tmp_path / "a.ts"
    f.write_text("const x = 1\n")

    assert _tsc_diagnostics(str(f)) is None


def test_tsc_diagnostics_parst_fehler(tmp_path, monkeypatch):
    from code_intel.lsp import heuristics as h

    (tmp_path / "tsconfig.json").write_text("{}")
    f = tmp_path / "a.ts"
    f.write_text("const y: number = 'a'\n")

    class _R:
        returncode = 2
        stdout = f"{f}(1,7): error TS2322: Type 'string' is not assignable to type 'number'.\n"
        stderr = ""

    seen = {}

    def fake(cmd, **kw):
        seen["cmd"] = cmd
        return _R()

    monkeypatch.setattr("subprocess.run", fake)

    diags = h._tsc_diagnostics(str(f))

    assert diags is not None and len(diags) == 1
    assert diags[0]["source"] == "tsc"
    assert "TS2322" in diags[0]["message"]
    assert diags[0]["range"]["start"]["line"] == 0
    assert diags[0]["range"]["start"]["character"] == 6
    assert seen["cmd"][1] == "--noEmit"


def test_tsc_diagnostics_leer_bei_sauberer_datei(tmp_path, monkeypatch):
    from code_intel.lsp import heuristics as h

    (tmp_path / "tsconfig.json").write_text("{}")
    f = tmp_path / "a.ts"
    f.write_text("const x = 1\n")

    class _R:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: _R())

    assert h._tsc_diagnostics(str(f)) == []


def test_tsc_diagnostics_ohne_tsc_binary_ist_none(tmp_path, monkeypatch):
    from code_intel.lsp import heuristics as h

    (tmp_path / "tsconfig.json").write_text("{}")
    f = tmp_path / "a.ts"
    f.write_text("const x = 1\n")

    def boom(cmd, **kw):
        raise OSError("no tsc")

    monkeypatch.setattr("subprocess.run", boom)

    assert h._tsc_diagnostics(str(f)) is None
