"""R10-B8/B12: Schema und Handler sagen dasselbe.

* ``highlight`` las ``language``, das Schema nannte es nicht → die Antwort
  meldete das Feld als "does not read", obwohl es die Sprachwahl steuert.
* ``callers`` im Fallback riet die Spalte, obwohl ``character`` übergeben wurde.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestHighlightLanguage:
    def test_schema_declares_language(self):
        from code_intel.lsp.tools_core import CODE_HIGHLIGHT_SCHEMA

        props = CODE_HIGHLIGHT_SCHEMA["parameters"]["properties"]
        assert "language" in props

    def test_language_is_not_reported_as_ignored(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def alpha(x):\n    return alpha(x)\n")

        out = json.loads(dispatch["code_lsp"]({
            "op": "highlight", "path": str(path), "line": 1,
            "language": "python", "format": "json",
        }))

        assert "language" not in (out.get("ignored_fields") or []), out.get("ignored_fields")


class TestCallersCharacter:
    def test_fallback_uses_the_given_column(self, tmp_path, monkeypatch):
        from code_intel.lsp import call_hierarchy as ch

        target = tmp_path / "a.py"
        target.write_text("x = foo(); y = bar()\n")
        seen = {}

        class FakeBridge:
            def ensure_initialized(self):
                return True

            def find_references(self, path, line0, char0, **kw):
                seen["char0"] = char0
                return []

        class FakeManager:
            def get_bridge(self, lang, path):
                return FakeBridge()

        monkeypatch.setattr(ch, "get_lsp_manager", lambda: FakeManager())
        ch._fallback_reference_callers(str(target), 1, 15, "python")

        # character=15 (1-basiert) -> Spalte 14 (0-basiert)
        assert seen.get("char0") == 14, seen

    def test_fallback_detects_column_when_none(self, tmp_path, monkeypatch):
        from code_intel.lsp import call_hierarchy as ch

        target = tmp_path / "a.py"
        target.write_text("x = foo()\n")
        seen = {}

        class FakeBridge:
            def ensure_initialized(self):
                return True

            def find_references(self, path, line0, char0, **kw):
                seen["char0"] = char0
                return []

        class FakeManager:
            def get_bridge(self, lang, path):
                return FakeBridge()

        monkeypatch.setattr(ch, "get_lsp_manager", lambda: FakeManager())
        ch._fallback_reference_callers(str(target), 1, None, "python")

        assert isinstance(seen.get("char0"), int)
        assert seen["char0"] >= 0
