"""Testtools-Overlay fuer die Laufzeit-Env (Umbau A, 2026-12-24).

Die PM-Laufzeit-Venv wird aus uv.lock ohne dev-Gruppe gebaut (pytest fehlt per
Design) und bei jeder Member-Aenderung durch eine neue Generation ersetzt.
Der Pre-Commit installiert pytest & Co. deshalb per --target in ein persistentes
Overlay (Cache-Key Python-Minor + Pins) und reicht es der Release-Suite als
HERMES_RUNTIME_OVERLAY weiter; die managed Venv bleibt unberuehrt.
"""

from __future__ import annotations

import os
import stat
import subprocess
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
HOOK = PLUGIN / "scripts" / "pre-commit-hook"
SUITE = PLUGIN / "scripts" / "run_runtime_suite.sh"


@pytest.fixture(scope="module")
def hook():
    loader = SourceFileLoader("_runtime_testtools_hook", str(HOOK))
    spec = spec_from_loader(loader.name, loader)
    assert spec is not None
    module = module_from_spec(spec)
    loader.exec_module(module)
    return module


def _completed(cmd, rc=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(cmd, rc, stdout, stderr)


def _write_stub_python(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-m" ] && [ "$2" = "pytest" ] && [ "$3" = "--version" ]; then\n'
        '    echo "pytest 9.1.1"; exit 0\n'
        "fi\n"
        'echo "PYTHONPATH=$PYTHONPATH"\n'
        'echo "ARGS=$*"\n',
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class TestOverlayFunction:
    def test_baut_overlay_mit_key_pins_und_ist_idempotent(self, hook, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        fake_py = tmp_path / "fake-python"
        fake_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=30, cwd=None, env=None, input_text=None):
            calls.append(list(cmd))
            if cmd[0] == str(fake_py) and "-c" in cmd:
                return _completed(cmd, 0, "3.14\n")
            return _completed(cmd, 0, "installed\n")

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        overlay, msg = hook.runtime_testtools_overlay(str(fake_py))
        assert msg == ""
        assert overlay is not None
        ov = Path(overlay)
        assert ov == tmp_path / ".cache" / "code_intel-runtime-testtools" / "py3.14-pytest9_1_1"
        sig = (ov / ".ready").read_text(encoding="utf-8")
        assert "pytest==9.1.1" in sig and "hypothesis==" in sig and "pytest-xdist==" in sig
        installs = [c for c in calls if "pip" in c]
        assert len(installs) == 1, calls
        assert "--target" in installs[0], installs[0]
        assert str(ov) == installs[0][installs[0].index("--target") + 1]
        assert "--python" in installs[0]  # Interpreter fuer die Aufloesung, nicht als Install-Ziel
        # Zweiter Aufruf liest nur .ready -> kein zweiter Install
        overlay2, msg2 = hook.runtime_testtools_overlay(str(fake_py))
        assert overlay2 == overlay and msg2 == ""
        assert len([c for c in calls if "pip" in c]) == 1

    def test_lokale_test_grammatik_kommt_ins_overlay(self, hook, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        dist = tmp_path / "dev" / "plugins" / "tree-sitter-rattle" / "dist"
        dist.mkdir(parents=True)
        wheel = dist / "tree_sitter_rattle-0.1.7-cp39-abi3-linux_x86_64.whl"
        wheel.write_bytes(b"PK\x03\x04fake")
        fake_py = tmp_path / "fake-python"
        fake_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)
        calls: list[list[str]] = []

        def fake_run(cmd, timeout=30, cwd=None, env=None, input_text=None):
            calls.append(list(cmd))
            if cmd[0] == str(fake_py) and "-c" in cmd:
                return _completed(cmd, 0, "3.14\n")
            return _completed(cmd, 0, "installed\n")

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        overlay, msg = hook.runtime_testtools_overlay(str(fake_py))
        assert msg == "" and overlay
        installs = [c for c in calls if "pip" in c]
        assert len(installs) == 1
        assert str(wheel) in installs[0], installs[0]
        sig = (Path(overlay) / ".ready").read_text(encoding="utf-8")
        assert "tree_sitter_rattle-0.1.7-cp39-abi3-linux_x86_64.whl" in sig

    def test_ohne_uv_klare_meldung(self, hook, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        fake_py = tmp_path / "fake-python"
        fake_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setattr(hook, "run_cmd", lambda cmd, **kw: _completed(cmd, 0, "3.14\n"))
        monkeypatch.setattr(hook.shutil, "which", lambda name: None)
        overlay, msg = hook.runtime_testtools_overlay(str(fake_py))
        assert overlay is None
        assert "uv nicht gefunden" in msg

    def test_nicht_ausfuehrbarer_interpreter(self, hook, tmp_path):
        overlay, msg = hook.runtime_testtools_overlay(str(tmp_path / "gibtsnicht"))
        assert overlay is None and "nicht ausfuehrbar" in msg

    def test_overlay_install_schreibt_nie_in_die_managed_env(self, hook, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        fake_py = tmp_path / "fake-python"
        fake_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)
        seen: list[list[str]] = []

        def fake_run(cmd, timeout=30, cwd=None, env=None, input_text=None):
            seen.append(list(cmd))
            if cmd[0] == str(fake_py) and "-c" in cmd:
                return _completed(cmd, 0, "3.14\n")
            return _completed(cmd, 0, "ok\n")

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        hook.runtime_testtools_overlay(str(fake_py))
        assert seen
        for cmd in seen:
            if "pip" in cmd:
                assert "--target" in cmd, cmd
                assert str(fake_py) == cmd[cmd.index("--python") + 1], cmd
                assert ".hermes/installs" not in cmd[cmd.index("--target") + 1], cmd
        text = HOOK.read_text(encoding="utf-8")
        assert '"pip", "install", "--python", python, "--target"' in text


class TestHookIntegration:
    def _rt(self):
        return {"python": "/home/x/venv/bin/python3",
                "site": "/home/x/venv/lib/python3.14/site-packages", "env": {}}

    def test_check_runtime_suite_gibt_overlay_weiter(self, hook, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(hook, "REPO_ROOT", str(tmp_path))
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "run_runtime_suite.sh").write_text("exit 0\n", encoding="utf-8")
        monkeypatch.setattr(hook, "_runtime_env", self._rt)
        monkeypatch.setattr(hook, "runtime_testtools_overlay", lambda py: ("/ov/site", ""))
        seen: list = []

        def fake_run(cmd, timeout=30, cwd=None, env=None, input_text=None):
            seen.append({"args": cmd, "env": env or {}, "timeout": timeout})
            return _completed(cmd, 0, "ok\n")

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        assert hook.check_runtime_suite() is True
        env = seen[-1]["env"]
        assert env.get("HERMES_RUNTIME_OVERLAY") == "/ov/site"
        assert env.get("HERMES_RUNTIME_SITE") == self._rt()["site"]
        assert env.get("HERMES_RUNTIME_PY") == self._rt()["python"]

    def test_check_runtime_suite_warnt_ohne_overlay_und_entfernt_alte_var(
            self, hook, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(hook, "REPO_ROOT", str(tmp_path))
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "run_runtime_suite.sh").write_text("exit 0\n", encoding="utf-8")
        monkeypatch.setattr(hook, "_runtime_env", self._rt)
        monkeypatch.setattr(hook, "runtime_testtools_overlay", lambda py: (None, "uv nicht gefunden"))
        monkeypatch.setenv("HERMES_RUNTIME_OVERLAY", "/stale")
        seen: list = []

        def fake_run(cmd, timeout=30, cwd=None, env=None, input_text=None):
            seen.append(env or {})
            return _completed(cmd, 0, "ok\n")

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        assert hook.check_runtime_suite() is True
        assert "HERMES_RUNTIME_OVERLAY" not in seen[-1]
        assert "Testtools-Overlay nicht verfuegbar" in capsys.readouterr().out

    def test_collect_floor_stellt_overlay_vor_pythonpath(self, hook, tmp_path, monkeypatch):
        monkeypatch.setattr(hook, "_runtime_env", lambda: {
            "python": "/home/x/venv/bin/python3",
            "site": "/home/x/venv/lib/python3.14/site-packages",
            "env": {"PYTHONPATH": "/home/jo/.hermes/plugins:/home/x/venv/lib/python3.14/site-packages"},
        })
        monkeypatch.setattr(hook, "runtime_testtools_overlay", lambda py: ("/ov/site", ""))
        seen: list = []

        def fake_run(cmd, timeout=30, cwd=None, env=None, input_text=None):
            seen.append({"args": cmd, "env": env or {}})
            return _completed(cmd, 0, "Sammelminimum: 7096 gesammelt (Minimum 5095)\n")

        monkeypatch.setattr(hook, "run_cmd", fake_run)
        assert hook.check_collect_floor() is True
        pp = seen[-1]["env"].get("PYTHONPATH", "")
        assert pp.startswith("/ov/site:"), pp
        assert "/home/jo/.hermes/plugins" in pp
        assert "/home/x/venv/lib/python3.14/site-packages" in pp


class TestRunRuntimeSuiteScript:
    def _fake_repo(self, tmp_path: Path) -> Path:
        repo = tmp_path / "repo"
        (repo / "scripts").mkdir(parents=True)
        (repo / "scripts" / "run_runtime_suite.sh").write_text(
            SUITE.read_text(encoding="utf-8"), encoding="utf-8"
        )
        (repo / "tests").mkdir()
        return repo

    def test_overlay_landet_vor_site_in_pythonpath(self, tmp_path):
        repo = self._fake_repo(tmp_path)
        stub = tmp_path / "py-stub"
        _write_stub_python(stub)
        env = dict(os.environ)
        env.update({
            "HERMES_RUNTIME_PY": str(stub),
            "HERMES_RUNTIME_SITE": "/rt/venv/lib/python3.14/site-packages",
            "HERMES_RUNTIME_OVERLAY": "/ov/site",
        })
        env.pop("PYTHONPATH", None)
        r = subprocess.run(
            ["bash", str(repo / "scripts" / "run_runtime_suite.sh")],
            capture_output=True, text=True, timeout=60, env=env,
        )
        assert r.returncode == 0, r.stderr
        assert "PYTHONPATH=/ov/site:/rt/venv/lib/python3.14/site-packages" in r.stdout, r.stdout
        assert "ARGS=-m pytest tests -q --no-cov" in r.stdout, r.stdout

    def test_ohne_overlay_bleibt_site_allein(self, tmp_path):
        repo = self._fake_repo(tmp_path)
        stub = tmp_path / "py-stub"
        _write_stub_python(stub)
        env = dict(os.environ)
        env.update({
            "HERMES_RUNTIME_PY": str(stub),
            "HERMES_RUNTIME_SITE": "/rt/site",
        })
        env.pop("PYTHONPATH", None)
        env.pop("HERMES_RUNTIME_OVERLAY", None)
        r = subprocess.run(
            ["bash", str(repo / "scripts" / "run_runtime_suite.sh")],
            capture_output=True, text=True, timeout=60, env=env,
        )
        assert r.returncode == 0, r.stderr
        assert "PYTHONPATH=/rt/site\n" in r.stdout, r.stdout

    def test_script_fragt_hermes_nicht_wenn_env_uebergeben(self, tmp_path):
        repo = self._fake_repo(tmp_path)
        stub = tmp_path / "py-stub"
        _write_stub_python(stub)
        marker = tmp_path / "hermes-called"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        hermes = bin_dir / "hermes"
        hermes.write_text(f"#!/bin/sh\necho called > {marker}\necho '[]'\n", encoding="utf-8")
        hermes.chmod(hermes.stat().st_mode | stat.S_IXUSR)
        env = dict(os.environ)
        env.update({
            "HERMES_RUNTIME_PY": str(stub),
            "HERMES_RUNTIME_SITE": "/rt/site",
            "PATH": f"{bin_dir}:{env.get('PATH', '')}",
        })
        env.pop("HERMES_RUNTIME_OVERLAY", None)
        r = subprocess.run(
            ["bash", str(repo / "scripts" / "run_runtime_suite.sh")],
            capture_output=True, text=True, timeout=60, env=env,
        )
        assert r.returncode == 0, r.stderr
        assert not marker.exists(), "hermes --print-runtime-command darf bei uebergebenen Werten nicht laufen"

    def test_script_static_nennt_overlay(self):
        text = SUITE.read_text(encoding="utf-8")
        assert "${HERMES_RUNTIME_OVERLAY:+$HERMES_RUNTIME_OVERLAY:}" in text
        assert "py314" not in text
