"""R41 Welle 3: tsx/jsx als TS/JS (F2), Pull-Sentinel (F1), Diagnose-Deckel (F6)."""

from __future__ import annotations

import json

import pytest

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.lsp import heuristics, tools_core
from code_intel.lsp.langs import is_javascript, is_tsjs, is_typescript


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


# ── F2: Sprach-Normalisierer ───────────────────────────────────────────────

@pytest.mark.parametrize("lang", ["typescript", "tsx", "typescriptreact"])
def test_typescript_varianten(lang):
    assert is_typescript(lang) and is_tsjs(lang)


@pytest.mark.parametrize("lang", ["javascript", "jsx", "javascriptreact"])
def test_javascript_varianten(lang):
    assert is_javascript(lang) and is_tsjs(lang)


@pytest.mark.parametrize("lang", ["python", "go", "rust", "java", "", None])
def test_nicht_tsjs(lang):
    assert not is_tsjs(lang)


TSX_SRC = "import { unusedThing } from './x'\n\nexport const a = 1\n"


def test_tsx_diagnose_heuristik_wie_typescript(tmp_path):
    f = tmp_path / "probe.tsx"
    f.write_text(TSX_SRC, encoding="utf-8")

    as_tsx = json.loads(heuristics._ast_fallback_diagnostics(str(f), "tsx"))
    as_ts = json.loads(heuristics._ast_fallback_diagnostics(str(f), "typescript"))

    assert as_ts.get("diagnostic_count", 0) >= 1, as_ts     # Kontrolle
    assert as_tsx.get("diagnostic_count") == as_ts.get("diagnostic_count"), (as_tsx, as_ts)


def test_tsx_callees_wie_typescript(tmp_path):
    f = tmp_path / "callee.tsx"
    f.write_text("function run() {\n  foo();\n  bar();\n}\n", encoding="utf-8")

    as_tsx = json.loads(heuristics._ast_fallback_callees(str(f), 1, "tsx"))
    as_ts = json.loads(heuristics._ast_fallback_callees(str(f), 1, "typescript"))
    assert as_tsx.get("callees") == as_ts.get("callees"), (as_tsx, as_ts)
    names = [c.get("name") for c in as_tsx.get("callees", [])]
    assert "foo" in names and "bar" in names, names


# ── F1: leeres Pull-Ergebnis ist eine Antwort ──────────────────────────────

class _FakeBridge:
    command = "fake-lsp"
    root_uri = ""

    def __init__(self, response):
        self.response = response

    def ensure_initialized(self):
        return True

    def open_document(self, _path):
        return None

    def close_document(self, _path):
        return None

    def _wait_for_document_ready(self, **_kwargs):
        return True

    def _send_request(self, *args, **kwargs):
        return self.response

    def get_cached_diagnostics(self, _path):
        return None


def test_leeres_pull_ergebnis_gilt_als_antwort(tmp_path):
    diags, answered, _rpc = tools_core._pull_lsp_diagnostics(
        [], _FakeBridge({"items": []}), "/x/a.py"
    )
    assert diags == []
    assert answered is True


def test_keine_antwort_bleibt_unanswered():
    diags, answered, _rpc = tools_core._pull_lsp_diagnostics(
        [], _FakeBridge(None), "/x/a.py"
    )
    assert diags == []
    assert answered is False


def test_saubere_datei_bekommt_keine_erfundene_diagnose(tmp_path, json_mode, monkeypatch):
    f = tmp_path / "clean.py"
    f.write_text("print('hi')\n", encoding="utf-8")

    class _Mgr:
        def get_bridge(self, lang, path):
            return _FakeBridge({"items": []})

    monkeypatch.setattr(tools_core, "get_lsp_manager", lambda: _Mgr())
    out = json.loads(tools_core.code_diagnostics_tool(path=str(f), language="python"))

    assert out.get("method") == "lsp", out
    assert out.get("diagnostic_count") == 0, out


# ── F6: Deckel sichtbar ────────────────────────────────────────────────────

def test_diagnose_deckel_meldet_truncated(tmp_path, json_mode, monkeypatch):
    f = tmp_path / "many.py"
    f.write_text("print('x')\n", encoding="utf-8")

    class _Bridge(_FakeBridge):
        def get_cached_diagnostics(self, _path):
            return [{"severity": 1, "message": f"e{i}", "range": {"start": {"line": i, "character": 0}}} for i in range(25)]

    class _Mgr:
        def get_bridge(self, lang, path):
            return _Bridge(None)

    monkeypatch.setattr(tools_core, "get_lsp_manager", lambda: _Mgr())
    out = json.loads(tools_core.code_diagnostics_tool(path=str(f), language="python"))

    assert out.get("diagnostic_count") == 25, out
    assert len(out.get("diagnostics", [])) == 20, out
    assert out.get("truncated") == {"dropped": 5, "of": 25}, out
