"""Erfolgs-Vertrag: jede JSON-Antwort traegt ``status`` (Welle 2).

Befund R9C-03: ``fmt_ok`` setzt ``status: ok``, ``fmt_err`` ``status: error`` —
aber Handler, die ihr JSON selbst bauen (``duplicates``, ``call_hierarchy``,
Teile von ``search``), liessen das Feld weg. Ein Agent, der auf ``status``
verzweigt, funktionierte bei Fehlern und scheiterte beim Erfolg.
"""

from __future__ import annotations

import json

import pytest

from code_intel.namespaces import _ensure_status
from pathlib import Path


def _payload(out: str) -> dict:
    data = json.loads(out)
    assert isinstance(data, dict)
    return data


class TestEnsureStatus:
    def test_missing_status_becomes_ok(self):
        assert _payload(_ensure_status('{"total": 3}'))["status"] == "ok"

    def test_error_field_becomes_error(self):
        data = _payload(_ensure_status('{"error": "boom"}'))
        assert data["status"] == "error"

    def test_truncated_becomes_partial(self):
        data = _payload(_ensure_status('{"truncated": true, "items": []}'))
        assert data["status"] == "partial"

    def test_existing_status_wins(self):
        data = _payload(_ensure_status('{"status": "warning", "message": "x"}'))
        assert data["status"] == "warning"

    def test_panel_text_is_untouched(self):
        panel = "┏━━ ✅ Success ━━┓\n┃ total 3 ┃\n┗━━━━━━━━━┛"
        assert _ensure_status(panel) == panel

    def test_json_list_is_untouched(self):
        out = '[{"a": 1}]'
        assert _ensure_status(out) == out

    def test_broken_json_is_untouched(self):
        out = '{"a": '
        assert _ensure_status(out) == out


@pytest.fixture(scope="module")
def dispatch():
    """Baut die echten Namespace-Handler (wie der Agent sie sieht)."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))  # Werkstatt, nicht Live (R23-10)
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestDispatchCarriesStatus:
    """Ein Stichproben-Set ueber alle sieben Gruppen."""

    def test_review_duplicates(self, dispatch, tmp_path):
        (tmp_path / "a.py").write_text("def f():\n    return 1\n", "utf-8")
        data = _payload(dispatch["code_review"]({"op": "duplicates", "path": str(tmp_path)}))
        assert data["status"] in {"ok", "partial"}

    def test_meta_workspace_symbols(self, dispatch, tmp_path):
        (tmp_path / "a.py").write_text("def alpha():\n    return 1\n", "utf-8")
        data = _payload(
            dispatch["code_meta"](
                {"op": "workspace_symbols", "path": str(tmp_path), "query": "alpha"}
            )
        )
        assert data["status"] in {"ok", "partial"}

    def test_unknown_op_is_error(self, dispatch):
        data = _payload(dispatch["code_search"]({"op": "gibtsnicht"}))
        assert data["status"] == "error"

    def test_missing_required_param_is_error(self, dispatch):
        data = _payload(dispatch["code_search"]({"op": "overview"}))
        assert data["status"] == "error"
