"""R35-06/07/08: Ausgabe-Vertrag der P3-Gruppe.

R35-06: `max_results=0`/`-1` hiessen bei `search` stillschweigend "alles" (486
Treffer ohne Hinweis), bei `symbols` fielen beide still auf den Default zurueck.
Eine Kappung meldete nur `truncated: true` — ohne `dropped`/`of`/`hint`.

R35-08: die Skill-Referenz nannte `tools/test_coverage.py`, das Modul heisst seit
R34-E3 `tools/symbol_tests.py`.
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "a.py").write_text(
        "import os\nimport sys\nimport json\n", encoding="utf-8"
    )
    return tmp_path


# ── R35-06 ────────────────────────────────────────────────────────────

class TestNegativeMeansError:
    def test_search_rejects_negative(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"]({"op": "search", "path": str(project), "query": "import", "max_results": -1})
        )
        assert out["status"] == "error", out
        assert ">=" in out["error"] and "unlimited" in out["error"]

    def test_symbols_rejects_negative(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"]({"op": "symbols", "path": str(project), "max_results": -5})
        )
        assert out["status"] == "error", out

    def test_blame_rejects_negative(self, tmp_path):
        """R12-08-Regel gilt jetzt fuer alle Ops mit max_results/limit."""
        from code_intel import namespaces as ns

        props = {"limit": {"type": "integer"}}
        assert ns._validate_params("git_blame", {"limit": -3}, props) is not None

    def test_zero_stays_allowed(self):
        from code_intel import namespaces as ns

        props = {"max_results": {"type": "integer"}}
        assert ns._validate_params("search", {"max_results": 0}, props) is None


class TestUnlimitedIsNamed:
    def test_zero_is_reported_as_unlimited(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"]({"op": "search", "path": str(project), "query": "import", "max_results": 0})
        )
        assert out["status"] == "ok", out
        assert out["max_results"] == "unlimited"
        assert "unbegrenzt" in out["max_results_note"]


class TestTruncationIsExplained:
    def test_capped_result_says_match_count_is_the_cap(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"]({"op": "search", "path": str(project), "query": "import", "max_results": 1})
        )
        assert out["truncated"] is True
        assert out["match_count_is_capped"] is True
        assert "Deckel" in out["hint"]
        assert out["match_count"] == 1

    def test_uncapped_result_carries_no_hint(self, dispatch, project):
        out = json.loads(
            dispatch["code_search"]({"op": "search", "path": str(project), "query": "import", "max_results": 50})
        )
        assert out["truncated"] is False
        assert "match_count_is_capped" not in out


# ── R35-07 (Enum bereits in test_r35_p2_contract.py) ──────────────────

def test_kind_enum_has_no_second_source_of_truth():
    """Die drei Stellen, die `kind` deklarieren, nennen dieselben Werte."""
    import re

    expected = {"type", "trait", "struct", "interface", "constant"}
    for rel in ("code_tools.py", "tools/export.py", "lsp/tools_handler.py"):
        text = (PLUGIN / rel).read_text(encoding="utf-8")
        # das Enum des `kind`-Feldes, nicht das erste Enum der Datei (fmt)
        start = text.index('"kind": {')
        block = text[text.index('"enum"', start):]
        block = block[: block.index("]")]
        values = set(re.findall(r'"(\w+)"', block))
        assert expected <= values, (rel, sorted(values))


# ── R35-08 ────────────────────────────────────────────────────────────

class TestSkillReference:
    def test_doc_names_the_current_module(self):
        doc = (PLUGIN / "skills/references/handler-raw-contract.md").read_text(encoding="utf-8")
        assert "tools/symbol_tests.py" in doc
        assert "tools/test_coverage.py" not in doc
        assert (PLUGIN / "tools/symbol_tests.py").is_file()
