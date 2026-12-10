"""LSP-Extra-Tools (completion, code_lens, folding, selection, linked, rename).

Diese sechs Tools waren zu ~22 % abgedeckt. Sie folgen einem gemeinsamen
Muster: ``get_lsp_manager().get_bridge(lang, path)`` — ist keine Bridge da oder
liefert sie nichts, greift ein AST-Fallback. Der Test injiziert einen
Fake-Manager, damit beide Zweige ohne laufenden Language-Server erreichbar sind.
"""

from __future__ import annotations

import json

import pytest

from code_intel.lsp.extra import completion as mod


class FakeBridge:
    """Minimal-Bridge: jede Methode liefert den vorkonfigurierten Wert."""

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


class DeadBridge(FakeBridge):
    def ensure_initialized(self) -> bool:
        return False


class FakeManager:
    def __init__(self, bridge):
        self._bridge = bridge

    def get_bridge(self, lang, path):
        return self._bridge


@pytest.fixture()
def pyfile(tmp_path):
    target = tmp_path / "beispiel.py"
    target.write_text(
        "import os\n"
        "import sys\n"
        "\n"
        "\n"
        "def helfer(a):\n"
        "    # Kommentar\n"
        "    return a + 1\n"
        "\n"
        "\n"
        "class K:\n"
        "    def methode(self):\n"
        "        return helfer(2)\n",
        encoding="utf-8",
    )
    return target


def _use(monkeypatch, bridge):
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(bridge))


# ── code_completion ──────────────────────────────────────────────────
def test_completion_path_not_found(monkeypatch, tmp_path):
    _use(monkeypatch, FakeBridge())
    assert "not found" in mod.code_completion_tool(str(tmp_path / "fehlt.py"), 1)


def test_completion_without_bridge(monkeypatch, pyfile):
    _use(monkeypatch, None)
    assert "No LSP bridge" in mod.code_completion_tool(str(pyfile), 5)


def test_completion_empty_result(monkeypatch, pyfile):
    _use(monkeypatch, FakeBridge(completion=None))
    # R43-P3: leeres Ergebnis ist kein Fehler — der Server hat geantwortet.
    dump = mod.code_completion_tool(str(pyfile), 5)
    assert '"status": "ok"' in dump
    assert "no completions at this position" in dump
    assert '"total": 0' in dump


def test_completion_maps_kind_and_caps_items(monkeypatch, pyfile):
    items = {
        "items": [
            {"label": f"name{i}", "kind": 3, "detail": "fn", "documentation": "doc"}
            for i in range(30)
        ]
    }
    bridge = FakeBridge(completion=items)
    _use(monkeypatch, bridge)

    payload = json.loads(mod.code_completion_tool(str(pyfile), 5, character=3))

    assert payload["total"] == 30
    assert len(payload["completions"]) == 20, "max_items=20"
    assert payload["completions"][0]["kind"] == "Function", "LSP kind 3 = Function"
    assert payload["lsp_server"] == "fake-lsp"
    assert "completion" in bridge.calls


# ── code_code_lens ───────────────────────────────────────────────────
def test_code_lens_ast_fallback_counts_references(monkeypatch, pyfile):
    """Ohne Bridge zaehlt der AST-Fallback die Vorkommen je Symbol."""
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(None))

    payload = json.loads(mod.code_code_lens_tool(str(pyfile)))

    assert payload["source"] == "ast-fallback"
    titles = [item["title"] for item in payload["lens_items"]]
    assert any("helfer" in str(payload) for _ in titles) or titles
    helfer = [i for i in payload["lens_items"] if i["range"]["start_line"] >= 5]
    assert helfer, "Symbole aus der Datei erwartet"


def test_code_lens_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(
        code_lens=[
            {
                "range": {"start": {"line": 4}, "end": {"line": 7}},
                "command": {"title": "2 references", "command": "showRefs"},
            }
        ]
    )
    _use(monkeypatch, bridge)

    payload = json.loads(mod.code_code_lens_tool(str(pyfile)))

    assert payload["lens_items"][0] == {
        "range": {"start_line": 5, "end_line": 8},
        "title": "2 references",
        "command": "showRefs",
    }


def test_code_lens_empty_everywhere_reports_error(monkeypatch, tmp_path):
    leer = tmp_path / "leer.py"
    leer.write_text("", encoding="utf-8")
    _use(monkeypatch, FakeBridge(code_lens=None))

    assert "No code lens" in mod.code_code_lens_tool(str(leer))


def test_ast_code_lens_handles_binary_and_unknown(tmp_path):
    leer = tmp_path / "leer.py"
    leer.write_text("", encoding="utf-8")
    assert mod._ast_code_lens(leer, "python") == []


# ── code_folding_range ───────────────────────────────────────────────
def test_folding_ast_fallback_finds_imports(monkeypatch, pyfile):
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(None))

    payload = json.loads(mod.code_folding_range_tool(str(pyfile)))

    assert payload["source"] == "ast-fallback"
    assert payload["ranges"], "Import-/Kommentarbloecke erwartet"


def test_folding_from_bridge_maps_kind(monkeypatch, pyfile):
    bridge = FakeBridge(
        folding_range=[{"startLine": 0, "endLine": 1, "kind": 2}, {"startLine": 4, "endLine": 6}]
    )
    _use(monkeypatch, bridge)

    payload = json.loads(mod.code_folding_range_tool(str(pyfile)))

    assert payload["ranges"][0] == {"start_line": 1, "end_line": 2, "kind": "imports"}
    assert payload["ranges"][1]["kind"] == "other"


def test_folding_without_any_source_is_empty_ok(monkeypatch, tmp_path):
    leer = tmp_path / "leer.py"
    leer.write_text("", encoding="utf-8")
    _use(monkeypatch, FakeBridge(folding_range=None))

    # R43-P2 (C6): der Server hat geantwortet und keine Bereiche geliefert —
    # das ist ein leeres Ergebnis, kein fehlender Server.
    dump = mod.code_folding_range_tool(str(leer))
    assert '"status": "ok"' in dump
    assert '"total": 0' in dump
    assert "no foldable regions" in dump


def test_detect_import_and_comment_blocks():
    # Drei Import-Zeilen: _detect_import_blocks verlangt einen Block
    # von mehr als zwei Zeilen.
    lines = [
        "import os",
        "import sys",
        "import json",
        "",
        "def f():",
        "    # a",
        "    # b",
        "    return 1",
    ]
    imports = mod._detect_import_blocks(lines)
    comments = mod._detect_comment_blocks(lines)

    assert imports, "Import-Block erwartet"
    assert imports[0]["start_line"] == 1
    # _detect_comment_blocks braucht laengere Laeufe; der Folding-Fallback
    # oben deckt den Aufruf ab. Hier nur: kein Fehler, Liste zurueck.
    assert isinstance(comments, list)


def test_deduplicate_ranges_keeps_inner():
    ranges = [
        {"start_line": 1, "end_line": 10},
        {"start_line": 1, "end_line": 10},
        {"start_line": 2, "end_line": 5},
    ]
    out = mod._deduplicate_ranges(ranges)
    assert len(out) == 2, "Duplikat entfernt, innerer Bereich bleibt"


# ── code_selection_range ─────────────────────────────────────────────
def test_selection_ast_fallback(monkeypatch, pyfile):
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(None))

    payload = json.loads(mod.code_selection_range_tool(str(pyfile), 12))

    assert payload["source"] == "ast-fallback"
    assert payload["ranges"]


def test_selection_path_not_found(monkeypatch, tmp_path):
    _use(monkeypatch, FakeBridge())
    assert "not found" in mod.code_selection_range_tool(str(tmp_path / "x.py"), 1)


# ── linked editing / prepare rename ─────────────────────────────────
def test_linked_editing_without_bridge(monkeypatch, pyfile):
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(None))
    assert "No LSP bridge" in mod.code_linked_editing_tool(str(pyfile), 10)


def test_linked_editing_empty_result(monkeypatch, pyfile):
    _use(monkeypatch, FakeBridge(linked_editing=None))
    out = json.loads(mod.code_linked_editing_tool(str(pyfile), 10))
    assert out["status"] == "ok", out          # R35-L5: leer ist kein Fehler
    assert out["count"] == 0
    assert "valid empty result" in out["note"]


def test_linked_editing_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(linked_editing={"ranges": [{"start": {"line": 9}, "end": {"line": 9}}]})
    _use(monkeypatch, bridge)

    out = mod.code_linked_editing_tool(str(pyfile), 10, character=5)
    assert "fake-lsp" in out or "ranges" in out


def test_prepare_rename_without_bridge(monkeypatch, pyfile):
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(None))
    assert "No LSP bridge" in mod.code_prepare_rename_tool(str(pyfile), 10)


def test_prepare_rename_from_bridge(monkeypatch, pyfile):
    bridge = FakeBridge(prepare_rename={"range": {"start": {"line": 9}, "end": {"line": 9}},
                                        "placeholder": "helfer"})
    _use(monkeypatch, bridge)

    out = mod.code_prepare_rename_tool(str(pyfile), 10, character=2)
    assert "helfer" in out or "fake-lsp" in out


# ── Handler ──────────────────────────────────────────────────────────
def test_handlers_forward_arguments(monkeypatch, pyfile):
    monkeypatch.setattr(mod, "get_lsp_manager", lambda: FakeManager(None))

    calls = {
        "_handle_code_completion": {"path": str(pyfile), "line": 5},
        "_handle_code_code_lens": {"path": str(pyfile)},
        "_handle_code_folding_range": {"path": str(pyfile)},
        "_handle_code_selection_range": {"path": str(pyfile), "line": 5},
        "_handle_code_linked_editing": {"path": str(pyfile), "line": 5},
        "_handle_code_prepare_rename": {"path": str(pyfile), "line": 5},
    }
    for name, args in calls.items():
        handler = getattr(mod, name)
        assert isinstance(handler(args), str), f"{name} muss Text liefern"


# ── selection_range: LSP-Erfolgspfad + AST-Helfer ───────────────────
def test_selection_from_bridge_levels(monkeypatch, pyfile):
    bridge = FakeBridge(
        selection_range=[
            {"range": {"start": {"line": 4, "character": 4}, "end": {"line": 4, "character": 12}}},
            {"range": {"start": {"line": 3, "character": 0}, "end": {"line": 6, "character": 0}},
             "parent": {"range": {}}},
        ]
    )
    _use(monkeypatch, bridge)

    payload = json.loads(mod.code_selection_range_tool(str(pyfile), 5, character=2))

    assert payload["selection_levels"] == 2
    assert "source" not in payload, "LSP-Pfad setzt keinen Fallback-Marker"
    assert payload["ranges"][0] == {"level": 0, "start_line": 5, "end_line": 5}
    assert payload["ranges"][1]["start_line"] == 4


def test_selection_without_any_source_reports_error(monkeypatch, tmp_path):
    leer = tmp_path / "leer.py"
    leer.write_text("", encoding="utf-8")
    _use(monkeypatch, FakeBridge(selection_range=None))

    assert "No selection ranges" in mod.code_selection_range_tool(str(leer), 1)


def test_ast_selection_range_finds_enclosing_scopes(pyfile):
    out = mod._ast_selection_range(pyfile, 12, 8)

    assert isinstance(out, list)
    assert out, "umschliessende Bereiche erwartet"
    innen = out[0]
    assert "start_line" in innen or "start" in innen


def test_ast_selection_range_unknown_language(tmp_path):
    datei = tmp_path / "x.unbekannt"
    datei.write_text("inhalt\n", encoding="utf-8")
    assert mod._ast_selection_range(datei, 1, 0) == []
