"""R28: Regressionstests fuer die Fixwelle zur Bughunt-Runde 28.

Jede Klasse schlaegt ohne ihren Fix fehl (Vakuum-Probe: Fix zuruecknehmen).
Befunde: references/bughunt-runde28.md.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

PLUGIN = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def real_fmt():
    """Das echte ``_fmt``-Modul (conftest ersetzt ``code_intel._fmt`` durch einen Mock)."""
    spec = importlib.util.spec_from_file_location("_r28_real_fmt", PLUGIN / "_fmt.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def dispatch():
    """Echter Dispatcher (conftest ersetzt nur ``_fmt`` durch den JSON-Mock)."""
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


# ═══════════════════════════════════════════════════════════════════════
# R28-01: Erfolgsfeld ``error`` wurde als Fehler gelesen
# ═══════════════════════════════════════════════════════════════════════


class TestStatusContract:
    """R28-01: ``search_by_error`` meldete auf einem Treffer ``status: error``."""

    def test_success_is_not_an_error(self, dispatch, tmp_path):
        (tmp_path / "a.py").write_text("try:\n    pass\nexcept ValueError:\n    pass\n")
        out = dispatch["code_search"]({
            "op": "search_by_error", "path": str(tmp_path), "error": "ValueError",
        })
        data = json.loads(out)
        assert data["status"] == "ok", data
        assert data["total"] >= 1
        assert data["error_type"] == "ValueError"
        assert "error" not in data

    def test_empty_result_stays_ok(self, dispatch, tmp_path):
        (tmp_path / "a.py").write_text("x = 1\n")
        out = dispatch["code_search"]({
            "op": "search_by_error", "path": str(tmp_path), "error": "NotFoundError",
        })
        data = json.loads(out)
        assert data["status"] == "ok", data
        assert data["total"] == 0

    def test_missing_path_is_still_an_error(self, dispatch):
        out = dispatch["code_search"]({
            "op": "search_by_error", "path": "/nonexistent-r28", "error": "Error",
        })
        data = json.loads(out)
        assert data["status"] == "error"
        assert "Path not found" in data["error"]


# ═══════════════════════════════════════════════════════════════════════
# R28-05: ungueltige Git-Refs wurden als "No changes detected" gemeldet
# ═══════════════════════════════════════════════════════════════════════


class TestGitRefs:
    """R28-05: ein Tippfehler im Ref darf kein erfolgreiches Review ergeben."""

    @pytest.mark.parametrize("op", ["diff_analysis", "review_assistant"])
    def test_unknown_base_ref_is_an_error(self, dispatch, op):
        out = dispatch["code_review"]({
            "op": op, "path": str(PLUGIN), "base": "zzz-no-such-ref",
        })
        data = json.loads(out)
        assert data["status"] == "error", data
        assert "unknown base ref" in data["error"]

    @pytest.mark.parametrize("op", ["diff_analysis", "review_assistant"])
    def test_head_equals_head_meint_arbeitsbaum(self, dispatch, op, tmp_path):
        # t6: head=HEAD heisst jetzt "Arbeitsbaum seit base" (vorher HEAD..HEAD = leer,
        # damit waren uncommittete Aenderungen unsichtbar).
        # R56-01: eigenes, sauberes Git-Repo statt PLUGIN — der Test hing an der
        # Arbeitsbaum-Sauberkeit des Plugins (eine untracked Datei machte ihn gruen).
        import subprocess

        repo = tmp_path / "repo"
        repo.mkdir()
        (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
        for args in (
            ["git", "init", "-q"],
            ["git", "config", "user.email", "t@example.invalid"],
            ["git", "config", "user.name", "t"],
            ["git", "add", "a.py"],
            ["git", "commit", "-q", "-m", "init"],
        ):
            subprocess.run(args, cwd=repo, check=True, capture_output=True, timeout=30)
        out = dispatch["code_review"]({
            "op": op, "path": str(repo), "base": "HEAD", "head": "HEAD",
        })
        data = json.loads(out)
        assert data["status"] == "ok", data
        wt = data.get("includes_working_tree")
        if wt is None:
            wt = (data.get("summary") or {}).get("includes_working_tree")
        assert wt is True, data

    def test_unknown_branch_in_pr_impact_is_an_error(self, dispatch):
        out = dispatch["code_review"]({
            "op": "pr_impact", "path": str(PLUGIN),
            "base_branch": "zzz-no-such-branch", "auto_detect": False,
        })
        data = json.loads(out)
        assert data["status"] == "error", data
        assert "git diff failed" in data["error"]


# ═══════════════════════════════════════════════════════════════════════
# R28-04: impact ignorierte symbol=
# ═══════════════════════════════════════════════════════════════════════


class TestImpactSymbol:
    """R28-04: ``impact`` antwortete dateiweit mit risk low statt symbolgenau."""

    def test_symbol_is_read(self, dispatch, tmp_path):
        f = tmp_path / "mod.py"
        f.write_text("def foo():\n    pass\n\ndef bar():\n    foo()\n")
        out = dispatch["code_graph"]({
            "op": "impact", "path": str(f), "symbol": "foo",
        })
        data = json.loads(out)
        assert data["status"] == "ok", data
        assert "symbol" not in (data.get("ignored_fields") or [])

    def test_unknown_symbol_is_an_error(self, dispatch, tmp_path):
        f = tmp_path / "mod.py"
        f.write_text("def foo():\n    pass\n")
        out = dispatch["code_graph"]({
            "op": "impact", "path": str(f), "symbol": "zzzNoSuchSymbol",
        })
        data = json.loads(out)
        assert data["status"] == "error", data
        assert "not found" in data["error"]

    def test_file_level_without_symbol_stays_ok(self, dispatch, tmp_path):
        f = tmp_path / "mod.py"
        f.write_text("def foo():\n    pass\n")
        out = dispatch["code_graph"]({"op": "impact", "path": str(f)})
        data = json.loads(out)
        assert data["status"] == "ok", data


# ═══════════════════════════════════════════════════════════════════════
# R28-07: metrics zaehlte nach dem ersten Docstring alles als Kommentar
# ═══════════════════════════════════════════════════════════════════════

DOCSTRING_SRC = '''"""Modul-Docstring.

Mehr Text.
"""
def f():
    """Kurz."""
    return 1
'''


class TestMetricsLines:
    """R28-07: der Docstring-Block wurde nie geschlossen (nur ``*/`` half)."""

    def test_code_lines_after_docstring(self):
        from code_intel.tools.metrics import _count_file_lines

        total, code, blank, comment = _count_file_lines(DOCSTRING_SRC, "python")
        assert code == 2, (total, code, blank, comment)
        assert comment >= 4
        assert code + blank + comment == total

    def test_block_delimiters_do_not_mix(self):
        from code_intel.tools.metrics import _count_file_lines

        src = 'x = 1\n"""A\nB\n"""\ny = 2\n/* C */\nz = 3\n'
        total, code, blank, comment = _count_file_lines(src, "python")
        assert code == 3, (total, code, blank, comment)

    def test_metrics_ratio_is_plausible(self, tmp_path):
        from code_intel.tools.metrics import code_metrics_tool

        (tmp_path / "a.py").write_text(DOCSTRING_SRC)
        token = None
        try:
            from code_intel import _fmt

            token = _fmt.set_output_mode("json")
        except Exception:
            pass
        try:
            out = code_metrics_tool(path=str(tmp_path))
        finally:
            if token is not None:
                from code_intel import _fmt

                _fmt.reset_output_mode(token)
        data = json.loads(out)
        assert data["code_lines"] == 2, data
        assert data["comment_ratio"] < 0.6, data


# ═══════════════════════════════════════════════════════════════════════
# R28-06 / R28-09: call_hierarchy ohne Daten, callees mit Verzeichnis
# ═══════════════════════════════════════════════════════════════════════


class TestCallHierarchy:
    """R28-06: leeres Ergebnis kam als ``status: ok`` ohne Hinweis."""

    def test_empty_hierarchy_is_partial_with_hint(self, dispatch, tmp_path):
        f = tmp_path / "mod.py"
        f.write_text("def leaf():\n    return 1\n\ndef caller():\n    return leaf()\n")
        out = dispatch["code_graph"]({
            "op": "call_hierarchy", "path": str(f), "symbol": "leaf",
        })
        data = json.loads(out)
        if data.get("incoming") or data.get("outgoing"):
            pytest.skip("LSP lieferte Daten — der Hinweis greift dann nicht")
        assert data["status"] == "partial", data
        assert any("call-hierarchy" in w for w in data.get("warnings", []))

    def test_callees_resolves_symbol_from_directory(self, dispatch):
        out = dispatch["code_graph"]({
            "op": "callees", "path": str(PLUGIN), "symbol": "build_catalog",
        })
        data = json.loads(out)
        assert data["status"] == "ok", data
        assert "Is a directory" not in json.dumps(data)
        assert data["path"].endswith(".py"), data["path"]


# ═══════════════════════════════════════════════════════════════════════
# R28-08: Guard blockte Log-grep wegen einer .py im selben Kommando
# ═══════════════════════════════════════════════════════════════════════


class TestGuardScope:
    """R28-08: Source-Endung galt fuer die ganze Zeile statt je Einheit."""

    @pytest.mark.parametrize("cmd", [
        "python3 gen.py > out.log 2>&1; grep -n 'hits:' out.log",
        "grep -n 'hits:' /tmp/probe.log",
        "tail -20 build.log | grep error",
        "git diff | grep foo",
        "journalctl -u x | grep error",
    ])
    def test_log_grep_stays_allowed(self, cmd):
        from code_intel.hooks import classify_terminal_command as c

        assert c(cmd) == "allow"

    @pytest.mark.parametrize("cmd", [
        "cat src/app.py | grep foo",
        "find . -name '*.py' | xargs grep foo",
        "grep -rn 'foo' .",
        "git grep foo",
        "rg foo src/",
        "git status; cat src/app.py",
    ])
    def test_source_access_still_blocks(self, cmd):
        from code_intel.hooks import classify_terminal_command as c

        assert c(cmd) == "block"


# ═══════════════════════════════════════════════════════════════════════
# R28-03: export fmt=json war wirkungslos
# ═══════════════════════════════════════════════════════════════════════


class TestExportFmt:
    """R28-03: ``fmt=json`` wurde vom globalen Ausgabe-Modus ueberstimmt."""

    def test_force_json_ignores_panel_mode(self, monkeypatch, real_fmt, tmp_path):
        from code_intel.tools import export as E

        monkeypatch.setattr(E, "fmt_json", real_fmt.fmt_json)
        monkeypatch.setattr(E, "fmt_report", real_fmt.fmt_report)
        (tmp_path / "a.py").write_text("def f():\n    pass\n")

        token = real_fmt.set_output_mode("panel")
        try:
            as_panel = E.code_export_tool(path=str(tmp_path))
            as_json = E.code_export_tool(path=str(tmp_path), fmt="json", force_json=True)
        finally:
            real_fmt.reset_output_mode(token)

        assert "total_symbols" not in as_panel or as_panel.lstrip().startswith("╭")
        data = json.loads(as_json)
        assert data["total_symbols"] == 1


# ═══════════════════════════════════════════════════════════════════════
# R28-02: Rich-Panels escapen Markup nicht
# ═══════════════════════════════════════════════════════════════════════

#: So sieht ein echter Wert aus dem Repo aus (Docstring in ``_paths.py``).
DIRTY = 'Path: ``<hermes-home>/plugin-data/agentiker-code-intel[/parts…]``'


class TestMarkupEscaping:
    """R28-02: ein ``[/…]`` in einem Wert warf MarkupError und killte die Op."""

    def test_dict_to_table(self, real_fmt):
        out = real_fmt._capture(real_fmt._dict_to_table({"signature": DIRTY}))
        assert "[/parts…]" in out

    def test_fmt_ok_panel(self, real_fmt):
        token = real_fmt.set_output_mode("panel")
        try:
            out = real_fmt.fmt_ok({"symbols": DIRTY})
        finally:
            real_fmt.reset_output_mode(token)
        assert "agentiker-code-intel" in out

    def test_fmt_report_dict(self, real_fmt):
        token = real_fmt.set_output_mode("panel")
        try:
            out = real_fmt.fmt_report({"symbols_by_file": {"a.py": DIRTY}})
        finally:
            real_fmt.reset_output_mode(token)
        assert "a.py" in out

    def test_fmt_report_list_rows(self, real_fmt):
        token = real_fmt.set_output_mode("panel")
        try:
            out = real_fmt.fmt_report([{"file": "a.py", "sig": DIRTY}])
        finally:
            real_fmt.reset_output_mode(token)
        assert "a.py" in out

    def test_fmt_report_scalar(self, real_fmt):
        token = real_fmt.set_output_mode("panel")
        try:
            out = real_fmt.fmt_report(DIRTY)
        finally:
            real_fmt.reset_output_mode(token)
        assert "agentiker-code-intel" in out

    def test_fmt_table(self, real_fmt):
        out = real_fmt.fmt_table([{"name": "weird[/x]", "line": 12}])
        assert "weird[/x]" in out

    def test_fmt_table_simple(self, real_fmt):
        out = real_fmt.fmt_table_simple([("weird[/x]", 12)], ["name", "line"])
        assert "weird[/x]" in out

    def test_fmt_tree_symbol_name(self, real_fmt):
        out = real_fmt.fmt_tree("📄 a.py", [{"kind": "function", "name": "f[/x]",
                                             "line": 1, "end_line": 2}])
        assert "f[/x]" in out
