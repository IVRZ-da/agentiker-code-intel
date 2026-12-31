"""R42-Fixwelle 4 — sieben P2 aus den LSP- und Vertrags-Pfaden.

1. ``type_hierarchy`` reichte die 1-basierte ``line`` an eine 0-basierte
   Spaltenerkennung (Payload-character aus der Folgezeile).
2. ``workspace_symbols`` mit Dateipfad nutzte die Datei als Scanwurzel; der
   ``file://``-Zweig war toter Code, weil ``bridge.root_uri`` ein Pfad ist.
3. Eine JSON-RPC-Fehlerantwort galt als "LSP server unavailable".
4. Das ``batch``-Envelope meldete ``ok``, auch wenn alle Sub-Ops ``error`` waren.
5. Anonyme Subtypen (``export default class extends Base``) wurden nie gefunden.
6. ``impact`` zaehlte nur ueber LSP — ohne Treffer: 0 / risk low / keine Warnung.
7. ``capsule`` auf einer Body-Zeile mischte Symbol und Definition.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.lsp.bridge.server import LspRpcError


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev



@pytest.fixture(scope="module")
def catalog():
    """Ein Katalog pro Modul — ``build_catalog`` veraendert globalen Registry-Zustand.

    R42-P2-04-Regression: drei Aufrufe hintereinander setzten "name claimed by
    another toolset" und liessen spaetere Tests im selben xdist-Worker mit einem
    halb gefuellten Katalog zurueck.
    """
    from code_intel.namespaces import build_catalog
    import code_intel as _ci

    return build_catalog(_ci._register_ast_tools, _ci._register_lsp_and_cache)


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


class FakeBridge:
    """Minimaler LSP-Ersatz: nur die Felder, die die Ops tatsaechlich lesen."""

    command = "fake-lsp"
    lang = "python"

    def __init__(self, root_uri="", symbols=None, references=None, defs=None,
                 rpc_error=None, failure=None):
        self.root_uri = root_uri
        self._symbols = symbols or []
        self._references = references or []
        self._defs = defs or []
        self._rpc_error = rpc_error
        self._failure = failure

    def ensure_initialized(self) -> bool:
        return True

    def workspace_symbol(self, query, anchor_file=None):
        return self._symbols

    def find_references(self, path, line, char, include_declaration=False):
        return self._references

    def goto_definition(self, path, line, char):
        return self._defs

    def last_failure(self, max_age=10.0):
        return self._failure

    def _send_request(self, method, params, timeout=10, strict=False):
        if self._rpc_error is not None:
            raise self._rpc_error
        return None

    def get_cached_diagnostics(self, path):
        return None

    def open_document(self, path):
        return None

    def _wait_for_document_ready(self, is_first_request=False):
        return None


class FakeManager:
    def __init__(self, bridge):
        self._bridge = bridge

    def get_bridge(self, lang, path):
        return self._bridge


def _patch(module, bridge):
    return mock.patch.object(module, "get_lsp_manager", lambda: FakeManager(bridge))


# ── 1. type_hierarchy: Spalte aus der angefragten Zeile ───────────────────

@pytest.mark.parametrize("line", [2, 3])
def test_type_hierarchy_character_kommt_aus_derselben_zeile(tmp_path, json_mode, line):
    from code_intel.lsp.heuristics import resolve_character
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    f = tmp_path / "hier.py"
    f.write_text(
        "class Widget:\n"
        "    def create_logger(self, name):\n"
        "        return helper(name)\n"
        "\n"
        "def helper(x):\n"
        "    return x\n",
        encoding="utf-8",
    )

    data = json.loads(code_type_hierarchy_tool(str(f), line, direction="subtypes"))

    assert data["character"] == resolve_character(str(f), line - 1, None), data
    assert data["character"] != resolve_character(str(f), line, None), data


# ── 2. workspace_symbols mit Dateipfad ───────────────────────────────────

def test_workspace_symbols_dateipfad_scannt_verzeichnis(tmp_path, json_mode):
    from code_intel.lsp import tools_handler

    (tmp_path / "a.py").write_text(
        "class Alpha:\n    def run(self):\n        return 1\n", encoding="utf-8"
    )
    (tmp_path / "b.py").write_text("def beta_helper():\n    return 2\n", encoding="utf-8")

    with _patch(tools_handler, FakeBridge(root_uri=str(tmp_path), symbols=[])):
        data = json.loads(
            tools_handler.code_workspace_symbols_tool(
                query="helper", path=str(tmp_path / "a.py")
            )
        )

    assert data["method"] == "ast_fallback", data
    assert Path(data["workspace_root"]) == tmp_path, data["workspace_root"]
    assert data["total_found"] >= 1, data


# ── 3. JSON-RPC-Fehler ist kein "server unavailable" ─────────────────────

def test_diagnostics_nennt_rpc_fehler_statt_server_unavailable(tmp_path, json_mode):
    from code_intel.lsp import tools_core

    f = tmp_path / "d.py"
    f.write_text("import os\n\nprint(1)\n", encoding="utf-8")
    err = LspRpcError(-32601, "Method not found", "textDocument/diagnostic")

    with _patch(tools_core, FakeBridge(root_uri=str(tmp_path), rpc_error=err)):
        data = json.loads(tools_core.code_diagnostics_tool(str(f)))

    blob = json.dumps(data).lower()
    assert data["lsp_error"]["code"] == -32601, data
    assert "server unavailable" not in blob, data
    assert "does not support" in blob, data["warning"]


def test_diagnostics_ohne_rpc_fehler_bleibt_bei_server_unavailable(tmp_path, json_mode):
    """Ohne Fehlercode bleibt der alte Wortlaut — die Heuristik allein geprueft.

    Auf Tool-Ebene haengt das Ergebnis davon ab, ob in der Umgebung ein echter
    pylsp laeuft und was er antwortet (dann kommt R42-P2-03 zum Zug); der
    Vertrag "kein Fehlercode → server unavailable" gehoert an die Funktion.
    """
    from code_intel.lsp.heuristics import _ast_fallback_diagnostics

    f = tmp_path / "d2.py"
    f.write_text("print(1)\n", encoding="utf-8")

    data = json.loads(_ast_fallback_diagnostics(str(f), "python"))

    assert "server unavailable" in json.dumps(data).lower(), data
    assert "lsp_error" not in data, data


def test_unsupported_method_hint_empfiehlt_kein_retry():
    from code_intel.lsp.tools_core import _with_lsp_note

    bridge = FakeBridge(failure={
        "kind": "unsupported_method",
        "message": "textDocument/diagnostic: JSON-RPC -32601 (method not found)",
        "age_seconds": 0.2,
    })

    out = _with_lsp_note(json.dumps({"status": "ok"}), bridge)
    data = json.loads(out)

    assert "does not implement" in data["hint"], data
    assert "retry" not in data["hint"].lower(), data["hint"]


# ── 4. batch-Envelope-Status ─────────────────────────────────────────────

def test_batch_totalausfall_meldet_error(tmp_path, json_mode, catalog):
    missing = str(tmp_path / "gibtsnicht.py")

    data = json.loads(catalog["code_search"]["handler"]({
        "op": "batch",
        "ops": [
            {"op": "symbols", "path": missing},
            {"op": "capsule", "path": missing},
        ],
    }))

    assert data["status"] == "error", data
    assert "all 2 sub-ops failed" in data["error"], data


def test_batch_teilausfall_meldet_partial(tmp_path, json_mode, catalog):
    good = tmp_path / "good.py"
    good.write_text("def alpha():\n    return 1\n", encoding="utf-8")
    missing = str(tmp_path / "gibtsnicht.py")

    data = json.loads(catalog["code_search"]["handler"]({
        "op": "batch",
        "ops": [
            {"op": "symbols", "path": str(good)},
            {"op": "capsule", "path": missing},
        ],
    }))

    assert data["status"] == "partial", data
    assert "1 of 2 sub-ops" in data["warning"], data


def test_batch_alles_ok_bleibt_ok(tmp_path, json_mode, catalog):
    good = tmp_path / "good.py"
    good.write_text("def alpha():\n    return 1\n", encoding="utf-8")

    data = json.loads(catalog["code_search"]["handler"]({
        "op": "batch",
        "ops": [{"op": "symbols", "path": str(good)}],
    }))

    assert data["status"] == "ok", data


# ── 5. Anonyme Subtypen ──────────────────────────────────────────────────

def test_anonymer_subtyp_wird_gefunden(tmp_path, json_mode):
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    (tmp_path / "base.ts").write_text("export class Widget {}\n", encoding="utf-8")
    (tmp_path / "child.ts").write_text(
        "export default class extends Widget {\n  run() { return 1; }\n}\n", encoding="utf-8"
    )

    data = json.loads(code_type_hierarchy_tool(str(tmp_path / "base.ts"), 1, direction="subtypes"))
    subs = data["subtypes"]

    assert subs, data
    anon = [s for s in subs if s.get("anonymous")]
    assert anon, subs
    assert anon[0]["name"] is None and anon[0]["file"].endswith("child.ts"), anon


def test_benannte_subklasse_bleibt_einfach(tmp_path, json_mode):
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    (tmp_path / "base.ts").write_text("export class Widget {}\n", encoding="utf-8")
    (tmp_path / "named.ts").write_text("export class Child extends Widget {}\n", encoding="utf-8")

    data = json.loads(code_type_hierarchy_tool(str(tmp_path / "base.ts"), 1, direction="subtypes"))
    names = [s.get("name") for s in data["subtypes"]]

    assert names == ["Child"], names


# ── 6. impact mit AST-Fallback ───────────────────────────────────────────

def test_impact_ohne_lsp_referenzen_nutzt_fallback(tmp_path, json_mode):
    import code_intel.lsp_bridge as lb
    from code_intel.tools.impact import code_impact_tool

    (tmp_path / "lib.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (tmp_path / "use.py").write_text("from lib import helper\n\nprint(helper())\n", encoding="utf-8")

    with mock.patch.object(lb, "get_lsp_manager",
                           lambda: FakeManager(FakeBridge(root_uri=str(tmp_path), references=[]))):
        data = json.loads(code_impact_tool(str(tmp_path / "lib.py"), line=1, symbol="helper"))

    assert data["reference_type"] == "ast_fallback", data
    assert data["reference_count"] >= 1, data
    assert data["confidence"] == "low", data
    assert "fallback" in data["warning"].lower(), data
    assert any(f["path"].endswith("use.py") for f in data["files_affected"]), data


def test_impact_mit_lsp_bleibt_bei_lsp(tmp_path, json_mode):
    import code_intel.lsp_bridge as lb
    from code_intel.tools.impact import code_impact_tool

    (tmp_path / "lib.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    loc = {"uri": (tmp_path / "use.py").as_uri(), "range": {"start": {"line": 2, "character": 6}}}

    with mock.patch.object(lb, "get_lsp_manager",
                           lambda: FakeManager(FakeBridge(root_uri=str(tmp_path), references=[loc]))):
        data = json.loads(code_impact_tool(str(tmp_path / "lib.py"), line=1, symbol="helper"))

    assert data["reference_type"] == "lsp", data
    assert data["warning"] if "warning" in data else True
    assert data["reference_count"] == 1, data


# ── 7. capsule: Symbol und Definition gehoeren zusammen ──────────────────

def test_capsule_body_zeile_liefert_definition_des_symbols(tmp_path, json_mode):
    from code_intel.tools.capsule import code_capsule_tool

    f = tmp_path / "c.py"
    f.write_text(
        "def used_helper(x):\n"
        "    return x + 1\n"
        "\n"
        "\n"
        "def caller():\n"
        "    return used_helper(41)\n",
        encoding="utf-8",
    )

    data = json.loads(code_capsule_tool(str(f), line=6))

    assert data["symbol"] == "caller", data.get("symbol")
    def_line = (data.get("definition") or {}).get("range", {}).get("start", {}).get("line")
    assert def_line == 4, f"definition line {def_line} (erwartet 4 = 0-basiert fuer Zeile 5)"
    assert data["definition_for"]["symbol"] == "caller", data.get("definition_for")


def test_capsule_deklarationszeile_bleibt_ohne_hinweis(tmp_path, json_mode):
    from code_intel.tools.capsule import code_capsule_tool

    f = tmp_path / "c2.py"
    f.write_text("def solo(x):\n    return x\n", encoding="utf-8")

    data = json.loads(code_capsule_tool(str(f), line=1))

    assert data["symbol"] == "solo", data.get("symbol")
    assert "definition_for" not in data, data.get("definition_for")
