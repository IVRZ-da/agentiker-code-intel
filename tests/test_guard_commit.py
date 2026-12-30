"""Commit-Gate (t8): git commit mit Source-Aenderungen verlangt code_review.

Module werden bewusst erst im Test geladen (importlib in Helfern) — conftest
loescht code_intel.* zwischen Tests (xdist-Isolation); Modul-Level-Importe
wuerden auf einer veralteten Modulkopie arbeiten.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _hooks():
    return importlib.import_module("code_intel.hooks")


def _usage():
    return importlib.import_module("code_intel.usage")


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    for key in ("CODE_INTEL_GREP_GUARD", "CODE_INTEL_POLICY"):
        monkeypatch.delenv(key, raising=False)
    # Im Pre-Commit exportiert git GIT_DIR/GIT_INDEX_FILE — ohne Bereinigung
    # wuerden die tmp-Repos dieses Tests das Aussen-Repo abfragen.
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PLUGIN_USAGE_LOG", str(tmp_path / "usage.jsonl"))
    _usage().reset_session_ops()
    yield
    _usage().reset_session_ops()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _gate(command: str = "git commit -m x", session_id: str = "s1"):
    return _hooks().on_commit_gate(
        tool_name="terminal", args={"command": command}, session_id=session_id,
    )


def _review_done(session_id: str = "s1") -> None:
    _usage().on_post_tool_call(
        tool_name="code_review", args={"op": "diff_analysis"}, session_id=session_id,
        status="ok",
    )


class TestBlocked:
    def test_commit_with_changed_source_is_blocked(self, repo):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        out = _gate()
        assert isinstance(out, dict) and out["action"] == "block"
        assert "code_review" in out["message"]
        assert "app.py" in out["message"]
        assert "CODE_INTEL_POLICY=0" in out["message"]

    def test_session_without_review_blocks_after_other_session_review(self, repo):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        _review_done("other-session")
        assert _gate(session_id="s1") is not None

    @pytest.mark.parametrize("command", [
        "cd repo && git commit -am 'x'",
        "git commit -m 'fix' --allow-empty --no-verify",
    ])
    def test_command_variants_are_recognised(self, repo, command):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        assert _gate(command) is not None


class TestAllowed:
    def test_review_in_session_allows_commit(self, repo):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        _review_done("s1")
        assert _gate() is None

    def test_docs_only_commit_is_allowed(self, repo):
        (repo / "README.md").write_text("# x\n", encoding="utf-8")
        assert _gate() is None

    def test_clean_tree_is_allowed(self, repo):
        assert _gate() is None

    def test_policy_off_allows(self, repo, monkeypatch):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        monkeypatch.setenv("CODE_INTEL_POLICY", "0")
        assert _gate() is None

    def test_guard_off_allows(self, repo, monkeypatch):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")
        assert _gate() is None

    @pytest.mark.parametrize("command", ["git status", "git diff --stat", "ls -la"])
    def test_non_commit_commands_are_untouched(self, repo, command):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        assert _gate(command) is None

    def test_other_tools_are_untouched(self, repo):
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        assert _hooks().on_commit_gate(
            tool_name="read_file", args={"path": "app.py"}, session_id="s1",
        ) is None

    def test_non_repo_is_fail_open(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)  # kein .git
        assert _gate() is None
