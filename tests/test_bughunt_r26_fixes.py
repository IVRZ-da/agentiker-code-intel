"""R26: Regressionstests fuer die P2-Welle der Fixrunde 26.

Jede Klasse schlaegt ohne ihren Fix fehl (Vakuum-Probe: Fix-Zeile entfernen).
Befunde: references/bughunt-runde26.md (R26-01, R26-02, R26-03).
"""

from __future__ import annotations

from pathlib import Path

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

MULTI_TS = "const a = 1, f = () => 2, b = 3;\n"


class TestAllowedScope:
    """R26-01: ein erlaubter Kontext galt fuer das ganze Kommando statt je Einheit."""

    def test_git_kontext_oeffnet_cat_nicht(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("git status --short; cat src/app.py") == "block"

    def test_pytest_kontext_oeffnet_cat_nicht(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("pytest -q; cat hooks.py") == "block"

    def test_etc_kontext_oeffnet_cat_nicht(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("cat /etc/nginx/nginx.conf; cat src/app.py") == "block"

    def test_und_verkettung(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("git log --oneline -1 && cat src/app.py") == "block"

    def test_erlaubte_einheiten_bleiben_erlaubt(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("git log --oneline -3; git status") == "allow"
        assert c("pytest -q --no-cov") == "allow"
        assert c("journalctl -u hermes-gateway | grep -i error") == "allow"
        assert c("cat /var/log/nginx/error.log") == "allow"

    def test_pipe_erbt_den_kontext(self):
        # Regression: 'git diff | grep hooks.py' war erlaubt und muss es bleiben
        from code_intel.hooks import classify_terminal_command as c

        assert c("git diff | grep hooks.py") == "allow"
        assert c("git log --oneline | grep fix") == "allow"


class TestGitGrep:
    """R26-02: git grep ist immer rekursiv, wurde aber nie als Scan erkannt."""

    def test_git_grep_ohne_pfad(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("git grep -n 'def '") == "block"

    def test_git_grep_mit_glob(self):
        from code_intel.hooks import classify_terminal_command as c

        assert c("git grep -n 'def ' -- '*.py'") == "block"

    def test_git_log_grep_flag_bleibt_erlaubt(self):
        # --grep ist ein Commit-Filter, kein Code-Scan
        from code_intel.hooks import classify_terminal_command as c

        assert c("git log --grep=fix --oneline") == "allow"


class TestOverviewKinds:
    """R26-03: overview und ast_edit reichten name_node nicht durch."""

    def test_overview_mehrfach(self, tmp_path: Path):
        from code_intel.tools.overview import _build_overview_tree

        f = tmp_path / "m.ts"
        f.write_text(MULTI_TS, encoding="utf-8")
        got = {s["name"]: s["kind"] for s in _build_overview_tree(f.read_bytes(), "typescript")}
        assert got == {"a": "variable", "f": "function", "b": "variable"}, got

    def test_ast_edit_mehrfach(self, tmp_path: Path):
        from code_intel.tools.ast_edit_tools.base import _find_symbol_in_ast

        f = tmp_path / "m.ts"
        f.write_text(MULTI_TS, encoding="utf-8")
        assert _find_symbol_in_ast(str(f), "a")["kind"] == "variable"
        assert _find_symbol_in_ast(str(f), "f")["kind"] == "function"
        assert _find_symbol_in_ast(str(f), "b")["kind"] == "variable"

    def test_symbols_bleibt_korrekt(self, tmp_path: Path):
        # Gegenprobe: der bereits gefixte Pfad darf nicht abweichen
        from code_intel.tools.symbols import extract_symbols

        got = {s["name"]: s["kind"] for s in extract_symbols(MULTI_TS.encode(), "typescript")}
        assert got == {"a": "variable", "f": "function", "b": "variable"}, got
