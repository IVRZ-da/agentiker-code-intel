"""R56-03: Guard- und Ersatztexte muessen zur aktiven Tool-Flaeche passen.

Seit 0.6.176 ist der Default die Legacy-Einzeltool-Flaeche (``code_search`` hat
dort kein ``op``-Feld, ``code_lsp``/``code_graph``/… gibt es nur als Dispatcher
mit ``CODE_INTEL_NAMESPACES=1``). Ein Hinweis ``code_search op="overview"``
schickt das Modell im Default in einen garantiert fehlschlagenden Folge-Call.

Geprueft werden beide Modi:
* Default (Legacy): Meldungen nennen ``code_<op>(...)`` und kein ``op="..."``.
* Dispatcher: die bisherige Schreibweise bleibt erhalten.
"""

from __future__ import annotations

import os

import pytest

from code_intel import hooks, policy
# Bare muss aus DEMSELBEN Modulobjekt kommen wie call_hint: conftest raeumt
# code_intel-Submodule zwischen Tests aus sys.modules, ein Import *innerhalb*
# eines Tests liefert eine neue Klasse -> isinstance(value, Bare) waere False.
from code_intel._hints import Bare, call_hint, dispatcher_surface


@pytest.fixture()
def workdir():
    import shutil
    import tempfile

    d = tempfile.mkdtemp(prefix="ci_r56_")
    p = os.path.join(d, "proj")
    os.makedirs(p)
    with open(os.path.join(p, "app.py"), "w", encoding="utf-8") as fh:
        fh.write("def alpha(a):\n    return a\n")
    yield p
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def dispatcher(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")


@pytest.fixture()
def legacy(monkeypatch):
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)


# ── Builder ────────────────────────────────────────────────────────────────


def test_call_hint_legacy_und_dispatcher(monkeypatch):
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
    assert not dispatcher_surface()
    assert call_hint("overview", path="a.py") == 'code_overview(path="a.py")'
    assert call_hint("search", query="alpha", path="src") == 'code_search(query="alpha", path="src")'
    assert call_hint("references", path="a.py", line=7) == 'code_references(path="a.py", line=7)'
    assert call_hint("overview") == "code_overview()"

    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    assert dispatcher_surface()
    assert call_hint("overview", path="a.py") == 'code_search op="overview" path="a.py"'
    assert call_hint("references", path="a.py", line=7) == 'code_lsp op="references" path="a.py" line=7'
    assert call_hint("diff_analysis", path="<repo>") == 'code_review op="diff_analysis" path="<repo>"'
    assert call_hint("workspace_summary", path="<root>") == 'code_meta op="workspace_summary" path="<root>"'
    assert call_hint("unused_finder", path="a.py") == 'code_review op="unused_finder" path="a.py"'


def test_call_hint_bare_bool_int_float(legacy):
    assert call_hint("references", path="a.py", line=Bare("N")) == 'code_references(path="a.py", line=N)'
    assert (
        call_hint("batch_refactor", path="a.py", dry_run=True, max_results=5)
        == 'code_batch_refactor(path="a.py", dry_run=true, max_results=5)'
    )
    assert call_hint("query", ratio=1.5, dry_run=False) == 'code_query(ratio=1.5, dry_run=false)'


# ── terminal-Guard ─────────────────────────────────────────────────────────


def test_grep_guard_legacy_nennt_legacy_call(legacy, workdir):
    out = hooks.on_grep_guard(
        tool_name="terminal", args={"command": f"grep -n alpha {os.path.join(workdir, 'app.py')}"}
    )
    assert out and out["action"] == "block"
    msg = out["message"]
    assert 'code_search(query="alpha"' in msg
    assert "code_search op=" not in msg
    assert "code_lsp op=" not in msg


def test_grep_guard_dispatcher_bleibt_op_syntax(dispatcher, workdir):
    out = hooks.on_grep_guard(
        tool_name="terminal", args={"command": f"grep -n alpha {os.path.join(workdir, 'app.py')}"}
    )
    msg = out["message"]
    assert 'code_search op="search" query="alpha"' in msg


def test_read_guard_menue_legacy(legacy):
    assert "code_overview(" in hooks._guard_message()
    assert 'code_search op=' not in hooks._guard_message()


def test_read_guard_menue_dispatcher(dispatcher):
    assert 'code_search op="overview"' in hooks._guard_message()
    assert "code_overview(" not in hooks._guard_message()


def test_read_file_guard_legacy(legacy, workdir):
    big = os.path.join(workdir, "big.py")
    with open(big, "w", encoding="utf-8") as fh:
        fh.write("\n".join(f"def f{i}():\n    return {i}\n" for i in range(120)))
    out = hooks.on_grep_guard(tool_name="read_file", args={"path": big})
    assert out and out["action"] == "block"
    msg = out["message"]
    assert "code_overview(" in msg
    assert '--- code_overview(path="' in msg
    assert " op=" not in msg


def test_search_files_guard_legacy(legacy, workdir):
    out = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "alpha", "path": os.path.join(workdir, "app.py")},
    )
    assert out and out["action"] == "block"
    msg = out["message"]
    assert 'code_search(query="alpha"' in msg
    assert "code_search op=" not in msg


# ── Commit-Gate ────────────────────────────────────────────────────────────


def test_commit_gate_message_legacy(legacy):
    msg = hooks._commit_gate_message_for(1, "a.py", set())
    assert 'code_diff_analysis(path="<repo>")' in msg
    assert 'code_security_scan(path="<repo>")' in msg
    assert 'code_unused_finder(path="<repo>")' in msg
    assert " op=" not in msg
    assert "[offen]" in msg


def test_commit_gate_message_dispatcher(dispatcher):
    msg = hooks._commit_gate_message_for(1, "a.py", set())
    assert 'code_review op="diff_analysis" path="<repo>"' in msg
    assert 'code_review op="security_scan" path="<repo>"' in msg


def test_commit_gate_erledigt_auch_mit_legacy_namen(legacy):
    msg = hooks._commit_gate_message_for(1, "a.py", {"code_security_scan"})
    line = [ln for ln in msg.splitlines() if "code_security_scan" in ln][0]
    assert "[erledigt]" in line


def test_session_code_review_seen_legacy_und_dispatcher():
    import importlib

    usage = importlib.import_module("code_intel.usage")

    usage.reset_session_ops()
    try:
        usage._remember_session_op("s-legacy", "code_diff_analysis", None)
        assert hooks._session_code_review_seen("s-legacy") is True
        usage._remember_session_op("s-legacy-other", "code_search", "search")
        assert hooks._session_code_review_seen("s-legacy-other") is False
        usage._remember_session_op("s-disp", "code_review", "diff_analysis")
        assert hooks._session_code_review_seen("s-disp") is True
    finally:
        usage.reset_session_ops()


# ── Nudge / Policy / Auto-Zeilen ───────────────────────────────────────────


def test_nudge_legacy(legacy):
    line = hooks._nudge_line("/repo/src/app.py", "")
    assert 'code_overview(path="/repo/src/app.py")' in line
    assert 'code_impact(path="<datei>"' in line
    assert " op=" not in line
    patch_line = hooks._nudge_line("/repo/src/app.py", "patch")
    assert 'code_replace_body(path="/repo/src/app.py"' in patch_line
    assert 'code_refactor(path="/repo/src/app.py")' in patch_line
    no_path = hooks._nudge_line("", "")
    assert 'code_search(query="<begriff>", path="<repo>")' in no_path


def test_nudge_dispatcher(dispatcher):
    line = hooks._nudge_line("/repo/src/app.py", "")
    assert 'code_search op="overview" path="/repo/src/app.py"' in line
    patch_line = hooks._nudge_line("/repo/src/app.py", "patch")
    assert 'code_edit op="replace_body"' in patch_line


def test_policy_execute_code_message_legacy(legacy):
    msg = policy._execute_code_message("src/app.py")
    assert "code_overview(path=" in msg
    assert 'op="overview"' not in msg


def test_policy_execute_code_message_dispatcher(dispatcher):
    msg = policy._execute_code_message("src/app.py")
    assert 'code_search op="overview"' in msg


# ── Die legacy Namen existieren in der Default-Registrierung ───────────────


def test_legacy_hints_nennen_registrierte_tools():
    """Jeder im Legacy-Menue genannte Name ist in der Default-Flaeche registriert."""
    import code_intel
    from code_intel.lsp_bridge import register_lsp_tools
    from code_intel.namespaces import build_catalog

    catalog = build_catalog(lambda t: code_intel._register_ast_tools(t), register_lsp_tools)
    for name in (
        "code_symbols", "code_overview", "code_search", "code_references",
        "code_capsule", "code_diff_analysis", "code_security_scan",
        "code_unused_finder", "code_replace_body", "code_refactor",
    ):
        assert name in catalog, f"{name} fehlt in der Default-Registrierung"
    # und die Dispatcher-Namen gibt es dort NICHT
    for name in ("code_lsp", "code_graph", "code_edit", "code_review", "code_meta"):
        assert name not in catalog
