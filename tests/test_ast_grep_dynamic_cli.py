"""CLI-Versions- und Feature-Cache fuer dynamische ast-grep-Sprachen.

Deckt zwei Robustheitsluecken ab:
- Der Versionscache war nur an den Pfad gebunden; ein CLI-Upgrade im laufenden
  Prozess (Gateway) blieb unbemerkt. Jetzt zaehlt Pfad + mtime.
- Ist das --version-Banner nicht lesbar, wurde das Trust-Flag stillschweigend
  weggelassen — moderne CLIs verweigern dann die dynamische Library. Jetzt
  entscheidet eine einmalige ``run --help``-Probe auf ``--custom-languages``.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _reset_state():
    from code_intel.tools import ast_grep_dynamic as agd

    agd._reset_state_for_tests()
    yield
    agd._reset_state_for_tests()


def _fake_exe(tmp_path):
    exe = tmp_path / "ast-grep"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    return exe


def test_cli_version_cache_invalidates_on_mtime(monkeypatch, tmp_path):
    from code_intel.tools import ast_grep_dynamic as agd

    exe = _fake_exe(tmp_path)
    calls = []
    state = {"banner": "ast-grep 0.44.0"}

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(stdout=state["banner"], stderr="", returncode=0)

    monkeypatch.setattr(agd.subprocess, "run", fake_run)

    assert agd._cli_version(str(exe)) == (0, 44, 0)
    assert len(calls) == 1
    # gleicher Pfad, gleiche mtime -> Cache
    assert agd._cli_version(str(exe)) == (0, 44, 0)
    assert len(calls) == 1

    st = exe.stat()
    os.utime(exe, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    state["banner"] = "ast-grep 0.51.4"
    assert agd._cli_version(str(exe)) == (0, 51, 4)
    assert len(calls) == 2


def test_unknown_banner_falls_back_to_help_probe(monkeypatch, tmp_path):
    from code_intel.tools import ast_grep_dynamic as agd

    exe = _fake_exe(tmp_path)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1] == "--version":
            return SimpleNamespace(
                stdout="custom banner without version", stderr="", returncode=0
            )
        if cmd[1:3] == ["run", "--help"]:
            return SimpleNamespace(
                stdout="Usage: ast-grep run\n  --custom-languages <POLICY>",
                stderr="",
                returncode=0,
            )
        return SimpleNamespace(stdout="", stderr="unexpected", returncode=2)

    monkeypatch.setattr(agd.subprocess, "run", fake_run)
    spec = SimpleNamespace(config_path=tmp_path / "sgconfig.yml")
    monkeypatch.setattr(agd, "get_pack", lambda name: spec if name == "rattle" else None)
    monkeypatch.setattr(agd, "pack_error", lambda _spec: None)

    args = agd.custom_language_cli_args(str(exe), "rattle")
    assert args[0] == "-c"
    assert args[-2:] == ["--custom-languages", "allow"]
    assert len(calls) == 2  # --version + run --help

    # Help-Probe ist ebenfalls gecacht (Pfad + mtime).
    args2 = agd.custom_language_cli_args(str(exe), "rattle")
    assert args2 == args
    assert len(calls) == 2


def test_unknown_banner_without_help_option_omits_flag(monkeypatch, tmp_path):
    from code_intel.tools import ast_grep_dynamic as agd

    exe = _fake_exe(tmp_path)

    def fake_run(cmd, **kwargs):
        if cmd[1] == "--version":
            return SimpleNamespace(stdout="weird banner", stderr="", returncode=0)
        return SimpleNamespace(
            stdout="Usage: ast-grep run --pattern <PAT> --lang <LANG>",
            stderr="",
            returncode=0,
        )

    monkeypatch.setattr(agd.subprocess, "run", fake_run)
    spec = SimpleNamespace(config_path=tmp_path / "sgconfig.yml")
    monkeypatch.setattr(agd, "get_pack", lambda name: spec if name == "rattle" else None)
    monkeypatch.setattr(agd, "pack_error", lambda _spec: None)

    args = agd.custom_language_cli_args(str(exe), "rattle")
    assert args[0] == "-c"
    assert "--custom-languages" not in args
