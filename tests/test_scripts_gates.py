"""Tests fuer die beiden CI-Gates (Bughunt Runde 9, R9-05/R9-06).

Beide Skripte bauten ihre Ausgabe und verwarfen sie danach:

* ``version_check.py`` — ``if not quiet: pass``, die Drift-Zeilen wurden nie
  gedruckt (und ``VERSION`` wurde gar nicht geprueft).
* ``health_check.py`` — ``json.loads()`` auf die Rich-Panel-Ausgabe der Tools
  (crashte vor dem ersten Check) und ein ``icon = …`` ohne ``print``.

Ein Gate, das nichts ausgibt, ist kein Gate.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / "scripts" / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def version_check():
    return _load("_ci_version_check", "version_check.py")


@pytest.fixture
def repo(tmp_path, version_check, monkeypatch):
    """Wegwerf-Repo mit den vier Versionsquellen."""
    monkeypatch.setattr(version_check, "REPO_ROOT", tmp_path)
    return tmp_path


def _write_repo(root: Path, version: str, changelog: str | None = None,
                version_file: str | None = None) -> None:
    (root / "plugin.yaml").write_text(f"name: code_intel\nversion: {version}\n", "utf-8")
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "code_intel"\nversion = "{version}"\n', "utf-8"
    )
    (root / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [{changelog or version}] — 2026-12-01\n\n- fix\n", "utf-8"
    )
    (root / "VERSION").write_text(f"{version_file or version}\n", "utf-8")


class TestVersionCheck:
    def test_consistent_repo_is_green_and_says_so(self, repo, version_check, capsys):
        _write_repo(repo, "0.6.55")
        assert version_check.check() == 0
        out = capsys.readouterr().out
        assert "0.6.55" in out
        assert "konsistent" in out

    def test_drift_exits_1_and_prints_the_deviation(self, repo, version_check, capsys):
        _write_repo(repo, "0.6.55", version_file="0.6.54")
        assert version_check.check() == 1
        out = capsys.readouterr().out
        assert "DRIFT" in out
        assert "VERSION: 0.6.54" in out

    def test_version_file_is_checked_at_all(self, repo, version_check):
        """R8-24: VERSION wurde vorher nicht gelesen."""
        _write_repo(repo, "0.6.55", version_file="9.9.9")
        assert version_check.check() == 1

    def test_unparsable_repo_exits_2_with_a_message(self, repo, version_check, capsys):
        assert version_check.check() == 2
        assert "FEHLER" in capsys.readouterr().out

    def test_quiet_still_exits_but_says_nothing(self, repo, version_check, capsys):
        _write_repo(repo, "0.6.55", changelog="0.6.50")
        assert version_check.check(quiet=True) == 1
        assert capsys.readouterr().out.strip() == ""


class TestHealthCheckReport:
    @pytest.fixture(scope="module")
    def health(self, tmp_path_factory):
        import os

        old = os.getcwd()
        os.chdir(tmp_path_factory.mktemp("hc"))
        try:
            return _load("_ci_health_check", "health_check.py")
        finally:
            os.chdir(old)

    def test_healthy_run_reports_checks(self, health):
        health._issues.clear()
        health._ok.clear()
        health.ok("code_symbols", "12 symbols in 4ms")
        health.ok("files", "code_tools.py OK")
        report = health.render_report()
        assert "gesund" in report
        assert "code_symbols" in report

    def test_warnings_appear_in_the_report(self, health):
        health._issues.clear()
        health._ok.clear()
        health.issue("warning", "code_definition", "LSP failure: timeout")
        report = health.render_report()
        assert "ATTENTION" in report
        assert "🟡" in report
        assert "LSP failure" in report

    def test_critical_issue_marks_degraded(self, health):
        health._issues.clear()
        health._ok.clear()
        health.issue("critical", "code_symbols", "FAILED")
        report = health.render_report()
        assert "DEGRADED" in report
        assert "🔴" in report

    def test_quiet_hides_healthy_report(self, health):
        health._issues.clear()
        health._ok.clear()
        health.ok("files", "ok")
        assert health.render_report(quiet=True) == ""

    def test_tools_are_called_in_json_mode(self):
        """Ohne das crasht json.loads() am Rich-Panel (R9-05)."""
        source = (PLUGIN_DIR / "scripts" / "health_check.py").read_text("utf-8")
        assert 'set_output_mode("json")' in source


class TestHookVersionGate:
    """R9C-07/08: der Hook meldete ``✅ Version ? konsistent`` bei kaputter Version."""

    @pytest.fixture(scope="class")
    def hook(self):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        import sys as _sys

        loader = SourceFileLoader(
            "_ci_pre_commit_hook", str(PLUGIN_DIR / "scripts" / "pre-commit-hook")
        )
        spec = spec_from_loader(loader.name, loader)
        module = module_from_spec(spec)
        _sys.modules[loader.name] = module
        loader.exec_module(module)
        return module

    @pytest.fixture
    def repo(self, hook, tmp_path, monkeypatch):
        monkeypatch.setattr(hook, "REPO_ROOT", str(tmp_path))
        (tmp_path / "VERSION").write_text("0.9.9\n", "utf-8")
        (tmp_path / "plugin.yaml").write_text("name: x\nversion: 0.9.9\n", "utf-8")
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nversion = "0.9.9"\n', "utf-8"
        )
        (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## [0.9.9] — 2026\n", "utf-8")
        return tmp_path

    def test_consistent_versions_pass(self, hook, repo):
        assert hook.check_version_consistency() is True

    def test_empty_version_file_fails(self, hook, repo):
        (repo / "VERSION").write_text("", "utf-8")
        assert hook.check_version_consistency() is False

    def test_unparseable_plugin_yaml_fails(self, hook, repo):
        (repo / "plugin.yaml").write_text("name: x\n", "utf-8")
        assert hook.check_version_consistency() is False

    def test_drift_fails(self, hook, repo):
        (repo / "VERSION").write_text("0.9.8\n", "utf-8")
        assert hook.check_version_consistency() is False

class TestBudgetGatesFailClosed:
    """R9C-08: fehlendes Script oder Timeout hiess vorher "Budget ok"."""

    @pytest.fixture(scope="class")
    def hook(self):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        import sys as _sys

        loader = SourceFileLoader(
            "_ci_hook_gates", str(PLUGIN_DIR / "scripts" / "pre-commit-hook")
        )
        spec = spec_from_loader(loader.name, loader)
        module = module_from_spec(spec)
        _sys.modules[loader.name] = module
        loader.exec_module(module)
        return module

    def test_missing_schema_script_blocks(self, hook, monkeypatch):
        monkeypatch.setattr(hook.os.path, "exists", lambda p: False)
        assert hook.check_schema_budget() is False

    def test_schema_audit_timeout_blocks(self, hook, monkeypatch):
        monkeypatch.setattr(hook.os.path, "exists", lambda p: True)
        monkeypatch.setattr(
            hook.subprocess, "run",
            lambda *a, **kw: (_ for _ in ()).throw(TimeoutError("zu langsam")),
        )
        assert hook.check_schema_budget() is False

    def test_missing_assert_audit_blocks(self, hook, monkeypatch):
        monkeypatch.setattr(hook.os.path, "exists", lambda p: False)
        assert hook.check_token_gate() is False

    def test_token_gate_timeout_blocks(self, hook, monkeypatch):
        monkeypatch.setattr(hook.os.path, "exists", lambda p: True)
        monkeypatch.setattr(
            hook.subprocess, "run",
            lambda *a, **kw: (_ for _ in ()).throw(TimeoutError("zu langsam")),
        )
        assert hook.check_token_gate() is False
