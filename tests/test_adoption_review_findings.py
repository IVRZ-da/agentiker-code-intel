"""Befunde aus dem Gesamt-Review 0.6.70 — als Regressionstest festgehalten.

Jeder Test hier entspricht einem konkreten Befund des Reviewers (Performance
im Fehlerpfad, freie Auswege am Guard, Fehlblockaden, Einzeldatei-Fallback,
Namespace-Modus). Ohne diese Tests waeren sie beim naechsten Umbau wieder da.
"""

from __future__ import annotations

import json
import sys
import time

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel import hooks  # noqa: E402
from code_intel import namespaces as ns  # noqa: E402
from code_intel.tools.path_hints import suggest_paths  # noqa: E402


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestSuggestionPerformance:
    def test_error_path_is_bounded(self, tmp_path):
        """rglob ueber /home/jo brauchte 27,7 s — der Fehlerpfad muss bounded sein."""
        for i in range(30):
            (tmp_path / f"d{i}").mkdir()
            (tmp_path / f"d{i}" / "datei.py").write_text("x = 1\n", encoding="utf-8")
        start = time.monotonic()
        suggest_paths("gibtsnicht.py", bases=[str(tmp_path)])
        assert time.monotonic() - start < 0.6

    def test_finds_file_in_subdir(self, tmp_path):
        (tmp_path / "src" / "app").mkdir(parents=True)
        target = tmp_path / "src" / "app" / "page.tsx"
        target.write_text("export default 1\n", encoding="utf-8")
        assert str(target) in suggest_paths("page.tsx", bases=[str(tmp_path)])

    def test_skips_node_modules(self, tmp_path):
        (tmp_path / "node_modules" / "x").mkdir(parents=True)
        (tmp_path / "node_modules" / "x" / "page.tsx").write_text("1\n", encoding="utf-8")
        assert suggest_paths("page.tsx", bases=[str(tmp_path)]) == []


class TestGuardReviewFindings:
    @pytest.mark.parametrize("command", [
        "cat src/app.ts 2>/dev/null",      # 2> ist kein Schreib-Redirect
        "cat 'src/app.ts'",                # Quotes
        'cat "src/app.ts"',
        "cat src/*.ts",                    # Globs
        "cat src/{a,b}.ts",
        "find . -name '*.ts' | xargs cat",  # Endung im Quote
    ])
    def test_bypasses_are_closed(self, command):
        assert hooks.classify_terminal_command(command) == "block"

    @pytest.mark.parametrize("command", [
        "cat dist/bundle.js",                       # Build-Artefakt
        "cat node_modules/react/index.js",
        "cat public/vendor/jquery.min.js",
        "cat .next/static/chunks/main.js",
        "sed -i 's/a/b/' src/app.ts",               # schreibt
        "sed -E -i 's/a/b/' src/app.ts",            # mehrere Flags
        "cat package.json",
        "cat > src/app.ts <<'EOF'",
    ])
    def test_legitimate_reads_stay_free(self, command):
        assert hooks.classify_terminal_command(command) == "allow"


class TestSingleFileFallback:
    def test_identifier_on_single_file(self, dispatch, tmp_path):
        """`op=search query="ident" path=<datei>` war eine Sackgasse."""
        f = tmp_path / "mod.py"
        f.write_text("def createTask():\n    return 1\n", encoding="utf-8")
        out = json.loads(dispatch["code_search"](
            {"op": "search", "path": str(f), "query": "createTask"}
        ))
        assert out.get("mode") == "identifier-fallback", out
        assert out["match_count"] >= 1


class TestNamespaceMode:
    def test_legacy_hint_names_legacy_tools(self, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_NAMESPACES", "0")
        hint = hooks._build_intent_hint(["src/auth.ts"])
        assert "code_symbols" in hint
        assert "code_lsp" not in hint

    def test_namespaced_hint_names_dispatchers(self, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
        hint = hooks._build_intent_hint(["src/auth.ts"])
        assert "code_search" in hint
        assert "code_symbols" not in hint
