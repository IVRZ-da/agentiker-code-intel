"""Tests fuer das blockierende Coverage-Gate (Bughunt Runde 9, R9-07).

``check_coverage`` gab es seit Runde 6, aber ``main`` rief es ohne Auswertung
auf: der Rueckgabewert wurde verworfen und danach »✅ Alle 13
Pre-Commit-Checks bestanden« gedruckt. Empirisch belegt: ein Wegwerf-Repo mit
24 % Coverage liess den Commit durch (``scratch/r9cov``).

Ausserdem war das Gate an vier Stellen fail-open (Timeout, fremder Exitcode,
fehlender Report) — ein nicht messbarer Lauf galt als bestanden.
"""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest

HOOK = Path(__file__).resolve().parent.parent / "scripts" / "pre-commit-hook"


@pytest.fixture(scope="module")
def hook():
    loader = SourceFileLoader("_ci_precommit_hook", str(HOOK))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def repo(hook, tmp_path, monkeypatch):
    (tmp_path / ".coveragerc").write_text("[run]\nsource = code_intel\n", "utf-8")
    monkeypatch.setattr(hook, "REPO_ROOT", str(tmp_path))
    return tmp_path


def _fake_run(output: str, rc: int):
    """Ersetzt run_cmd: Probe (--help) ohne --timeout, Messlauf mit Report."""

    def run_cmd(args, timeout=None, cwd=None, env=None):
        if "--help" in args:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=rc, stdout=output, stderr="")

    return run_cmd


class TestCoverageGate:
    def test_high_coverage_passes(self, hook, repo, monkeypatch):
        monkeypatch.setattr(hook, "run_cmd",
                            _fake_run("TOTAL   9889    985    90%\n", 0))
        assert hook.check_coverage(["a.py"]) is True

    def test_low_coverage_blocks(self, hook, repo, monkeypatch):
        monkeypatch.setattr(hook, "run_cmd",
                            _fake_run("TOTAL   1600   1216    24%\n", 0))
        assert hook.check_coverage(["a.py"]) is False

    def test_timeout_is_fail_closed(self, hook, repo, monkeypatch):
        monkeypatch.setattr(hook, "run_cmd", _fake_run("", 124))
        assert hook.check_coverage(["a.py"]) is False

    def test_broken_run_is_fail_closed(self, hook, repo, monkeypatch):
        monkeypatch.setattr(hook, "run_cmd", _fake_run("ImportError: boom", 2))
        assert hook.check_coverage(["a.py"]) is False

    def test_missing_report_is_fail_closed(self, hook, repo, monkeypatch):
        monkeypatch.setattr(hook, "run_cmd", _fake_run("no coverage here", 0))
        assert hook.check_coverage(["a.py"]) is False

    def test_no_python_files_skips_the_gate(self, hook, repo, monkeypatch):
        def boom(*a, **k):  # pragma: no cover - darf nicht laufen
            raise AssertionError("Coverage-Lauf ohne .py-Datei")

        monkeypatch.setattr(hook, "run_cmd", boom)
        assert hook.check_coverage(["README.md"]) is True


class TestMainWiring:
    """Der eigentliche Befund: der Rueckgabewert wurde ignoriert."""

    @pytest.fixture
    def stubbed(self, hook, monkeypatch):
        monkeypatch.setattr(sys, "argv", ["pre-commit-hook"])
        monkeypatch.setattr(hook, "get_staged_files", lambda: ["a.py"])
        # Nur die Checks, die main() aufruft — nicht run_cmd (das ist ein Helfer).
        for name in (
            "print_header",
            "check_version_consistency",
            "check_tag_exists",
            "check_yaml_files",
            "check_toml_files",
            "check_file_sizes",
            "check_changelog",
            "check_todo_fixme",
            "check_git_diff",
            "check_merge_conflicts",
            "run_readme_generator",
            "check_schema_budget",
            "check_token_gate",
            "check_debug_statements",
            "ruff_check",
            "run_tests",
            "check_coverage",
        ):
            monkeypatch.setattr(hook, name, lambda *a, **k: True)
        monkeypatch.setattr(hook, "check_coverage", lambda staged: False)
        return hook

    def test_low_coverage_aborts_the_commit(self, stubbed):
        assert stubbed.main() == 1

    def test_passing_coverage_allows_the_commit(self, stubbed, monkeypatch):
        monkeypatch.setattr(stubbed, "check_coverage", lambda staged: True)
        assert stubbed.main() == 0
