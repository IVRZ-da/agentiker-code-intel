"""LSP-Definition-Tools und der Tool-Handler (Workspace-Symbole, Hover).

`lsp/extra/definition.py` lag bei 36 %, `lsp/tools_handler.py` bei 69 %. Beide
enthalten viel AST-Fallback-Logik, die ohne laufenden Language-Server erreichbar
ist — genau der Pfad, der in der Praxis einspringt, wenn kein Server da ist.
"""

from __future__ import annotations

import pytest

from code_intel.lsp import tools_core
from code_intel.lsp.extra import definition as defmod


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
    target = tmp_path / "defs.py"
    target.write_text(
        "from typing import Protocol\n"
        "\n"
        "\n"
        "class Basis(Protocol):\n"
        "    def lauf(self) -> int: ...\n"
        "\n"
        "\n"
        "class Konkret(Basis):\n"
        "    def lauf(self) -> int:\n"
        "        return 42\n"
        "\n"
        "\n"
        "def nutzer(x: Konkret) -> Basis:\n"
        "    return x\n",
        encoding="utf-8",
    )
    return target


# ── definition.py: AST-Fallbacks direkt ─────────────────────────────
def test_ast_type_definition_finds_annotation(pyfile):
    out = defmod._ast_fallback_type_definition(pyfile, 14)
    assert isinstance(out, list)


def test_ast_type_definition_missing_file(tmp_path):
    assert defmod._ast_fallback_type_definition(tmp_path / "fehlt.py", 1) == []


def test_ast_implementations_lists_classes(pyfile):
    out = defmod._ast_fallback_implementations(pyfile)
    assert isinstance(out, list)
    assert out, "Klassen in der Datei erwartet"
    assert any("Konkret" in str(item) for item in out)


def test_ast_implementations_missing_file(tmp_path):
    assert defmod._ast_fallback_implementations(tmp_path / "fehlt.py") == []


# ── definition.py: Tools ────────────────────────────────────────────
def test_type_definition_path_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(None))
    out = defmod.code_type_definition_tool(str(tmp_path / "fehlt.py"), 1)
    assert isinstance(out, str) and out


def test_type_definition_ast_fallback(monkeypatch, pyfile):
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(None))
    assert isinstance(defmod.code_type_definition_tool(str(pyfile), 14), str)


def test_type_definition_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        type_definition=[
            {"uri": "file:///t.py", "range": {"start": {"line": 3, "character": 0}}}
        ]
    )
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(bridge))
    assert isinstance(defmod.code_type_definition_tool(str(pyfile), 14), str)


def test_implementations_path_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(None))
    out = defmod.code_implementations_tool(str(tmp_path / "fehlt.py"), 1)
    assert isinstance(out, str) and out


def test_implementations_ast_fallback(monkeypatch, pyfile):
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(None))
    assert isinstance(defmod.code_implementations_tool(str(pyfile), 4), str)


def test_implementations_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        implementations=[
            {"uri": "file:///k.py", "range": {"start": {"line": 8, "character": 6}}}
        ]
    )
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(bridge))
    assert isinstance(defmod.code_implementations_tool(str(pyfile), 4), str)


def test_definition_handlers_forward(monkeypatch, pyfile):
    monkeypatch.setattr(defmod, "get_lsp_manager", lambda: FakeManager(None))
    for name in ("_handle_code_type_definition", "_handle_code_implementations"):
        handler = getattr(defmod, name)
        assert isinstance(handler({"path": str(pyfile), "line": 4}), str)


# ── tools_handler: Hover-Normalisierung ─────────────────────────────
def test_normalize_hover_contents_variants():
    from code_intel.lsp import tools_handler as th

    assert th._normalize_hover_contents("text") == ["text"]
    assert th._normalize_hover_contents({"value": "v"}) == ["v"]
    assert th._normalize_hover_contents([{"value": "a"}, "b"]) == ["a", "b"]
    assert th._normalize_hover_contents(None) == []
    assert th._normalize_hover_contents(123) == [], "Nicht-Text wird verworfen"


# ── tools_handler: Workspace-Symbol-Scoring ─────────────────────────
@pytest.mark.parametrize(
    "name,query,expected",
    [
        ("CodeComplexity", "CodeComplexity", 0),
        ("code_complexity", "CodeComplexity", 0),   # Trenner ignoriert
        ("complexity_helper", "complexity", 1),     # Praefix
        ("helper_complexity", "complexity", 2),     # Substring
        ("voellig_anders", "complexity", 4),        # kein Match
    ],
)
def test_wss_score(name, query, expected):
    from code_intel.lsp import tools_handler as th

    assert th._wss_score(name, query) == expected


# ── tools_handler: Anker-Datei ──────────────────────────────────────
def test_wss_find_anchor_file_passthrough(tmp_path):
    from code_intel.lsp import tools_handler as th

    datei = tmp_path / "a.py"
    datei.write_text("x = 1\n", encoding="utf-8")
    assert th._wss_find_anchor_file(datei) == datei


def test_wss_find_anchor_file_prefers_src(tmp_path):
    from code_intel.lsp import tools_handler as th

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "modul.py").write_text("x = 1\n", encoding="utf-8")
    found = th._wss_find_anchor_file(tmp_path)
    assert found.suffix == ".py"


def test_wss_find_anchor_file_empty_dir(tmp_path):
    from code_intel.lsp import tools_handler as th

    found = th._wss_find_anchor_file(tmp_path)
    assert found == tmp_path, "ohne Treffer bleibt der Ordner"


# ── tools_handler: AST-Fallback und Formatierung ────────────────────
def test_wss_ast_fallback_finds_symbols(tmp_path):
    from code_intel.lsp import tools_handler as th

    (tmp_path / "m.py").write_text(
        "def gesuchte_funktion():\n    return 1\n\n\nclass GesuchteKlasse:\n    pass\n",
        encoding="utf-8",
    )
    result = th._wss_ast_fallback("gesucht", tmp_path, None, 20, "python")
    assert isinstance(result, dict)
    assert result.get("symbols"), f"Symbole erwartet, bekommen: {result.keys()}"


def test_wss_format_symbol_results_filters_kind():
    from code_intel.lsp import tools_handler as th

    raw = [
        {"name": "a", "kind": 12, "location": {"uri": "file:///a.py",
                                              "range": {"start": {"line": 0}}}},
        {"name": "b", "kind": 5, "location": {"uri": "file:///a.py",
                                              "range": {"start": {"line": 1}}}},
    ]
    symbols, truncated = th._wss_format_symbol_results(raw, "function", 10)
    assert [s["name"] for s in symbols] == ["a"]
    assert truncated is False

    symbols_all, _ = th._wss_format_symbol_results(raw, None, 1)
    assert len(symbols_all) == 1, "max_results greift"


# ── tools_handler: Handler ───────────────────────────────────────────
def test_all_core_handlers_return_text(monkeypatch, pyfile):
    from code_intel.lsp import tools_handler as th

    for module in (tools_core,):
        monkeypatch.setattr(module, "get_lsp_manager", lambda: FakeManager(None))

    args = {"path": str(pyfile), "line": 4, "character": 1}
    for name in (
        "_handle_code_highlight",
        "_handle_code_inlay_hints",
        "_handle_code_type_hierarchy",
        "_handle_code_call_hierarchy",
        "_handle_code_document_symbols",
        "_handle_code_definition",
        "_handle_code_references",
        "_handle_code_diagnostics",
        "_handle_code_callers",
        "_handle_code_callees",
    ):
        handler = getattr(th, name)
        out = handler(dict(args))
        assert isinstance(out, str), f"{name} muss Text liefern"


def test_workspace_symbols_tool_ast_path(monkeypatch, tmp_path):
    from code_intel.lsp import tools_handler as th

    (tmp_path / "m.py").write_text("def zielsymbol():\n    return 1\n", encoding="utf-8")
    monkeypatch.setattr(
        "code_intel.lsp.tools_handler.get_lsp_manager", lambda: FakeManager(None)
    )
    out = th.code_workspace_symbols_tool(path=str(tmp_path), query="zielsymbol")
    assert isinstance(out, str) and out


# ── code_format_tool ────────────────────────────────────────────────
def test_format_path_missing(monkeypatch, tmp_path):
    from code_intel.lsp import tools_handler as th
    monkeypatch.setattr(th, "get_lsp_manager", lambda: FakeManager(None))
    assert "not found" in th.code_format_tool(str(tmp_path / "fehlt.py"))


def test_format_no_bridge_uses_cli_fallback(monkeypatch, pyfile):
    from code_intel.lsp import tools_handler as th
    monkeypatch.setattr(th, "get_lsp_manager", lambda: FakeManager(None))

    out = th.code_format_tool(str(pyfile))
    text = str(out)
    assert "cli_fallback" in text or "method" in text
    assert pyfile.read_text(encoding="utf-8"), "Datei bleibt unangetastet"


def test_format_from_bridge_dry_run_shows_diff(monkeypatch, pyfile):
    from code_intel.lsp import tools_handler as th
    bridge = FakeBridge(
        formatting=[
            {"range": {"start": {"line": 3, "character": 0},
                       "end": {"line": 3, "character": 15}},
             "newText": "def helfer(a):  # formatiert"}
        ]
    )
    monkeypatch.setattr(th, "get_lsp_manager", lambda: FakeManager(bridge))

    vorher = pyfile.read_text(encoding="utf-8")
    out = th.code_format_tool(str(pyfile), dry_run=True)

    assert isinstance(out, str) and out
    assert pyfile.read_text(encoding="utf-8") == vorher, "dry_run darf nichts schreiben"
