"""Tests fuer den Laufzeit-Env-Check (Bughunt Runde 14/15, R12-10).

Hintergrund: Der Pre-Commit-Hook testete unter Python 3.13, waehrend Hermes unter
3.14 laeuft. In der 3.14-Env fehlten tree-sitter und ast-grep-py — `code_search`
antwortete live mit "Tree-sitter not available", waehrend alle Tests gruen waren.

Der Check darf **nicht** raten: Die aktive Env ist prozessabhaengig (zwei Shells
koennen zwei Envs tragen), deshalb kommt der Interpreter aus
`hermes --print-runtime-command` und die site-packages aus dem PYTHONPATH.
"""

from __future__ import annotations

import importlib.util
import os
import stat
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "scripts" / "pre-commit-hook"
SUITE = REPO / "scripts" / "run_runtime_suite.sh"


@pytest.fixture(scope="module")
def hook():
    """Der Hook hat kein .py — SourceFileLoader statt spec_from_file_location."""
    loader = SourceFileLoader("r14_precommit_hook", str(HOOK))
    spec = importlib.util.spec_from_loader("r14_precommit_hook", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TestRuntimeSitePackages:
    def test_erkennt_venv_site_packages(self, hook, monkeypatch):
        path = "/home/x/.hermes/installs/abc/environments/def/venv/lib/python3.14/site-packages"
        monkeypatch.setattr(hook, "_site_packages_from_ancestors", lambda: None)
        monkeypatch.setenv("PYTHONPATH", f"/some/plugins:{path}")
        assert hook.runtime_site_packages() == path

    def test_proc_spur_schlaegt_pythonpath(self, hook, monkeypatch):
        """R17-02: PYTHONPATH kann nach einer Env-Rotation veraltet sein."""
        alt = "/home/x/old/venv/lib/python3.14/site-packages"
        neu = "/home/x/neu/venv/lib/python3.14/site-packages"
        monkeypatch.setenv("PYTHONPATH", alt)
        monkeypatch.setattr(hook, "_site_packages_from_ancestors", lambda: neu)
        assert hook.runtime_site_packages() == neu

    def test_ignoriert_fremde_pfade(self, hook, monkeypatch):
        monkeypatch.setenv("PYTHONPATH", "/home/jo/.hermes/hermes-agent:/tmp/kram")
        monkeypatch.setattr(hook, "_site_packages_from_ancestors", lambda: None)
        assert hook.runtime_site_packages() is None

    def test_ohne_pythonpath(self, hook, monkeypatch):
        monkeypatch.delenv("PYTHONPATH", raising=False)
        monkeypatch.setattr(hook, "_site_packages_from_ancestors", lambda: None)
        assert hook.runtime_site_packages() is None


class TestRuntimeInterpreter:
    def test_nutzt_die_offizielle_quelle(self, hook, monkeypatch):
        """Kein /proc, kein fester Pfad: immer --print-runtime-command."""
        seen = {}

        class R:
            returncode = 0
            stdout = '["/usr/bin/python3", "-I", "-c", "..."]\n'
            stderr = ""

        def fake_run(cmd, timeout=30, cwd=None, env=None):
            seen["cmd"] = cmd
            return R()

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        assert hook.runtime_interpreter() == "/usr/bin/python3"
        assert seen["cmd"] == ["hermes", "--print-runtime-command"]

    def test_kaputtes_json_ergibt_none(self, hook, monkeypatch):
        class R:
            returncode = 0
            stdout = "kein json\n"
            stderr = ""

        monkeypatch.setattr(hook, "run_cmd", lambda *a, **k: R())
        assert hook.runtime_interpreter() is None

    def test_fehlernder_befehl_ergibt_none(self, hook, monkeypatch):
        class R:
            returncode = 127
            stdout = ""
            stderr = "hermes: not found"

        monkeypatch.setattr(hook, "run_cmd", lambda *a, **k: R())
        assert hook.runtime_interpreter() is None


class TestSmokeIsNotAGate:
    def test_ohne_ermittelbare_env_wird_uebersprungen(self, hook, monkeypatch, capsys):
        """Kein Runtime-Interpreter ist kein Grund, einen Fix aufzuhalten."""
        monkeypatch.setattr(hook, "runtime_interpreter", lambda: None)
        assert hook.check_runtime_smoke() is True
        assert "uebersprungen" in capsys.readouterr().out

    def test_ohne_env_pfad_kein_falscher_alarm(self, hook, monkeypatch, capsys):
        """R17-02: Ohne site-packages ist die Env unbekannt, nicht kaputt.

        Vorher lief der Import gegen den Bootstrap-Python und meldete
        "Plugin laedt NICHT" samt Reparaturbefehl fuer den falschen Interpreter.
        """
        monkeypatch.setattr(hook, "runtime_interpreter", lambda: "/usr/bin/python3")
        monkeypatch.setattr(hook, "runtime_site_packages", lambda: None)
        monkeypatch.setattr(hook, "run_cmd", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("ohne bekannte Env darf kein Import-Test laufen")))
        assert hook.check_runtime_smoke() is True
        out = capsys.readouterr().out
        assert "nicht ermittelbar" in out
        assert "laedt NICHT" not in out
        assert "uv pip install" not in out

    def test_fehlende_pakete_warnen_aber_blockieren_nicht(self, hook, monkeypatch, capsys):
        class R:
            returncode = 1
            stdout = ""
            stderr = 'ModuleNotFoundError: No module named "tree_sitter"\n'

        site = "/tmp/env/venv/lib/python3.14/site-packages"
        monkeypatch.setattr(hook, "runtime_interpreter", lambda: "/usr/bin/python3")
        monkeypatch.setattr(hook, "run_cmd", lambda *a, **k: R())
        monkeypatch.setattr(hook, "runtime_site_packages", lambda: site)
        monkeypatch.setattr(hook, "venv_python_for", lambda s: "/tmp/env/venv/bin/python3")

        assert hook.check_runtime_smoke() is True, "Warnung darf kein Gate sein"
        out = capsys.readouterr().out
        assert "laedt NICHT" in out
        assert "uv pip install --python /tmp/env/venv/bin/python3" in out, \
            "R17-02: der Reparaturbefehl muss den Env-Interpreter nennen"

    def test_gruener_smoke_meldet_die_version(self, hook, monkeypatch, capsys):
        class R:
            returncode = 0
            stdout = "3.14.9\n"
            stderr = ""

        monkeypatch.setattr(hook, "runtime_interpreter", lambda: "/usr/bin/python3")
        monkeypatch.setattr(hook, "run_cmd", lambda *a, **k: R())
        monkeypatch.setattr(hook, "runtime_site_packages",
                            lambda: "/tmp/env/venv/lib/python3.14/site-packages")
        monkeypatch.setattr(hook, "venv_python_for", lambda s: "/tmp/env/venv/bin/python3")

        assert hook.check_runtime_smoke() is True
        assert "3.14.9" in capsys.readouterr().out


class TestReleaseSuite:
    def test_ohne_skript_kein_gruen(self, hook, monkeypatch, tmp_path):
        """Fail-closed: ein fehlendes Skript darf nicht als bestanden gelten."""
        monkeypatch.setattr(hook, "REPO_ROOT", str(tmp_path))
        assert hook.check_runtime_suite() is False

    def test_gate_haengt_an_VERSION(self):
        """Die Release-Suite darf nur beim Versionsbump laufen (110 s)."""
        src = HOOK.read_text(encoding="utf-8")
        assert 'if "VERSION" in staged:' in src
        index = src.index('if "VERSION" in staged:')
        assert "check_runtime_suite()" in src[index:index + 400]


class TestRuntimeSuiteScript:
    def test_ist_ausfuehrbar(self):
        mode = SUITE.stat().st_mode
        assert mode & stat.S_IXUSR, "run_runtime_suite.sh muss ausfuehrbar sein"

    def test_nutzt_die_offizielle_quelle_und_meldet_fehlendes_pytest(self):
        src = SUITE.read_text(encoding="utf-8")
        assert "--print-runtime-command" in src
        assert "pytest fehlt" in src
        assert "--no-cov" in src, "die Suite soll schnell laufen, Coverage macht der Hook"

    def test_skript_findet_einen_interpreter(self):
        """Der JSON-Teil muss auf dieser Maschine funktionieren."""
        import subprocess

        out = subprocess.run(["hermes", "--print-runtime-command"],
                             capture_output=True, text=True, timeout=60)
        if out.returncode != 0:
            pytest.skip("hermes --print-runtime-command nicht verfuegbar")
        import json

        argv = json.loads(out.stdout.strip().splitlines()[-1])
        assert isinstance(argv, list) and os.path.exists(argv[0]), argv
