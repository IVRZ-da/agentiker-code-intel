"""R56-01: review_assistant setzt ``includes_working_tree`` auch im Leer-Pfad.

Sauberes Git-Repo, ``base=HEAD``/``head=HEAD`` (Arbeitsbaum-Modus) ohne
Aenderungen -> ``status ok``, ``files_changed 0`` und ``includes_working_tree``
sichtbar (top-level und unter ``summary``). Mit einem echten Ref als ``head``
(``base=HEAD~1``, ``head=alt``) ist der Arbeitsbaum nicht eingeschlossen
(``false``).
"""

from __future__ import annotations

import json
import subprocess

import pytest


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def repo(tmp_path):
    d = tmp_path / "repo"
    d.mkdir()
    (d / "a.py").write_text("x = 1\n", encoding="utf-8")
    for args in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "t@example.invalid"],
        ["git", "config", "user.name", "t"],
        ["git", "add", "a.py"],
        ["git", "commit", "-q", "-m", "init"],
    ):
        subprocess.run(args, cwd=d, check=True, capture_output=True, timeout=30)
    (d / "a.py").write_text("x = 2\n", encoding="utf-8")
    subprocess.run(["git", "commit", "-qam", "change"], cwd=d, check=True,
                   capture_output=True, timeout=30)
    subprocess.run(["git", "branch", "alt"], cwd=d, check=True, capture_output=True, timeout=30)
    return str(d)


def _wt(data: dict):
    """includes_working_tree aus top-level oder summary (summary kann ein str sein)."""
    if "includes_working_tree" in data:
        return data["includes_working_tree"]
    summary = data.get("summary")
    if isinstance(summary, dict):
        return summary.get("includes_working_tree")
    return None


@pytest.mark.parametrize("op", ["diff_analysis", "review_assistant"])
def test_head_equals_head_empty_sets_includes_working_tree(dispatch, repo, op):
    out = dispatch["code_review"]({"op": op, "path": repo, "base": "HEAD", "head": "HEAD"})
    data = json.loads(out)
    assert data["status"] == "ok", data
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    files = data.get("files_changed", summary.get("files_changed"))
    assert files == 0, data
    assert _wt(data) is True, data


def test_review_assistant_empty_path_has_field_top_level_and_summary(dispatch, repo):
    out = dispatch["code_review"](
        {"op": "review_assistant", "path": repo, "base": "HEAD", "head": "HEAD"}
    )
    data = json.loads(out)
    assert data.get("includes_working_tree") is True, data
    assert (data.get("summary") or {}).get("includes_working_tree") is True, data


@pytest.mark.parametrize("op", ["diff_analysis", "review_assistant"])
def test_ref_range_is_not_working_tree(dispatch, repo, op):
    out = dispatch["code_review"]({"op": op, "path": repo, "base": "HEAD~1", "head": "alt"})
    data = json.loads(out)
    assert data["status"] == "ok", data
    assert _wt(data) is False, data
