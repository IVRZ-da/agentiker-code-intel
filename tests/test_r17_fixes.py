"""Bughunt Runde 17: Regressionstests fuer die R17-Fixes.

Jeder Test hier muss ohne den zugehoerigen Fix rot sein. Die Datei ist bewusst
in Klassen je Befund gruppiert, damit ein spaeterer Umbau sieht, welcher Test
welche Zusage haelt.

R17-04  Coverage-Gate akzeptierte rc=1 (= Tests fehlgeschlagen)
R17-05  ['all'] lief nur 7 von 188 Testdateien, Label log
R17-01  Health-Check sah deferred Tools nicht (Registry-Abfrage)
R17-02  Laufzeit-Smoke mass den Bootstrap-Python
R17-03  Release-Skript brach ohne PYTHONPATH ab
R17-06  callers + group_by_file -> NameError
R17-07  git_diff_file meldete immer "No uncommitted changes"
R17-08  git_log_symbol lieferte immer 0 Commits (und las Patch-Zeilen als Commits)
R17-09  blast_radius fand keine direkten Caller, meldete den Dateinamen als Symbol
R17-17  timeline haengt am Prozess-Cwd, kein `-L` in der letzten Zeile
R17-13  version_check gruen bei fehlender Quelle
R17-14  validate_gate-Allowlist pro Check-Name
R17-15  Secret-Scan blockte keine API-Keys
R17-16  Health-Check-LSP-Fixture hart auf code_tools.py:889, Spalte 1-basiert
R17-22  Hook-Datei galt als "nur Dokumentation", kein Ruff, keine Testzuordnung
R17-23  assert_audit gruen bei 0 Tools
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import types
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN = Path(__file__).resolve().parent.parent
HOOK = PLUGIN / "scripts" / "pre-commit-hook"
sys.path.insert(0, str(PLUGIN.parent))

DISPATCHERS = {
    "code_search", "code_lsp", "code_graph", "code_edit",
    "code_review", "code_git", "code_meta",
}


@pytest.fixture(scope="module")
def hook():
    loader = SourceFileLoader("_ci_precommit_hook_r17", str(HOOK))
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


def _fake_run(output: str, rc: int, seen: list | None = None):
    def run_cmd(args, timeout=None, cwd=None, env=None, input_text=None):
        if seen is not None:
            seen.append({"args": list(args), "timeout": timeout, "env": env})
        if "--help" in args:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=rc, stdout=output, stderr="")

    return run_cmd


# ── R17-04: Coverage-Gate prueft den Rueckgabecode ──────────────────────────


class TestR1704CoverageGate:
    def test_failed_tests_block_even_with_high_coverage(self, hook, repo, monkeypatch, capsys):
        """rc=1 heisst ohne --cov-fail-under: Tests fehlgeschlagen."""
        monkeypatch.setattr(
            hook, "run_cmd",
            _fake_run("FAILED tests/test_x.py::test_y - assert False\nTOTAL 9889 494 95%\n", 1),
        )
        assert hook.check_coverage(["a.py"]) is False
        out = capsys.readouterr().out
        assert "Tests fehlgeschlagen" in out

    def test_clean_run_with_high_coverage_still_passes(self, hook, repo, monkeypatch):
        monkeypatch.setattr(hook, "run_cmd", _fake_run("TOTAL 9889 494 95%\n", 0))
        assert hook.check_coverage(["a.py"]) is True


# ── R17-05: 'alle Tests' laeuft wirklich die ganze Suite ────────────────────


class TestR1705FullSuite:
    def test_all_runs_the_tests_directory(self, hook, repo, monkeypatch, capsys):
        seen: list = []
        monkeypatch.setattr(hook, "run_cmd", _fake_run("1 passed in 0.1s\n", 0, seen))
        assert hook.run_tests(["all"]) is True
        args = seen[-1]["args"]
        assert "tests/" in args, args
        assert seen[-1]["timeout"] >= 300, seen[-1]
        assert "alle Tests" in capsys.readouterr().out

    def test_all_reports_failures(self, hook, repo, monkeypatch):
        monkeypatch.setattr(
            hook, "run_cmd",
            _fake_run("FAILED tests/test_z.py::test_q - boom\n1 failed in 0.2s\n", 1),
        )
        assert hook.run_tests(["all"]) is False

    def test_subset_still_runs_only_that_subset(self, hook, repo, monkeypatch):
        seen: list = []
        monkeypatch.setattr(hook, "run_cmd", _fake_run("2 passed\n", 0, seen))
        assert hook.run_tests(["tests/test_a.py", "tests/test_b.py"]) is True
        args = seen[-1]["args"]
        assert "tests/test_a.py" in args and "tests/" not in args


# ── R17-02/03: Env-Aufloesung ohne Raten ────────────────────────────────────


class TestR1702EnvDiscovery:
    def test_venv_python_aus_site_packages(self, hook, tmp_path):
        site = tmp_path / "venv" / "lib" / "python3.14" / "site-packages"
        site.mkdir(parents=True)
        exe = tmp_path / "venv" / "bin" / "python3"
        exe.parent.mkdir()
        exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        assert hook.venv_python_for(str(site)) == str(exe)

    def test_venv_python_ohne_binary(self, hook, tmp_path):
        site = tmp_path / "venv" / "lib" / "python3.14" / "site-packages"
        site.mkdir(parents=True)
        assert hook.venv_python_for(str(site)) is None

    def test_site_packages_nur_aus_echten_env_pfaden(self, hook, monkeypatch, tmp_path):
        monkeypatch.setenv("PYTHONPATH", "/home/jo/.hermes/hermes-agent:/tmp/kram")
        monkeypatch.setattr(hook, "_site_packages_from_ancestors", lambda: None)
        assert hook.runtime_site_packages() is None

    def test_ancestor_fallback_wird_genutzt(self, hook, monkeypatch):
        monkeypatch.delenv("PYTHONPATH", raising=False)
        monkeypatch.setattr(hook, "_site_packages_from_ancestors",
                            lambda: "/home/x/venv/lib/python3.14/site-packages")
        assert hook.runtime_site_packages() == "/home/x/venv/lib/python3.14/site-packages"


class TestR1703ReleaseScript:
    def test_ohne_env_kein_bootstrap_raten(self):
        """Ohne Env-Hinweis muss das Skript ehrlich scheitern, nicht raten."""
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "HERMES_RUNTIME_PY", "HERMES_RUNTIME_SITE")}
        r = subprocess.run(
            ["bash", str(PLUGIN / "scripts" / "run_runtime_suite.sh")],
            capture_output=True, text=True, env=env, timeout=180,
        )
        out = r.stdout + r.stderr
        assert r.returncode == 2, out
        assert "nicht ermittelbar" in out
        assert "uv pip install" not in out

    def test_hook_gibt_die_env_weiter(self, hook, tmp_path, monkeypatch):
        site = "/home/x/venv/lib/python3.14/site-packages"
        monkeypatch.setattr(hook, "REPO_ROOT", str(tmp_path))
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "run_runtime_suite.sh").write_text("exit 0\n", encoding="utf-8")
        monkeypatch.setattr(hook, "_runtime_env",
                            lambda: {"python": "/home/x/venv/bin/python3", "site": site, "env": {}})
        seen: list = []
        monkeypatch.setattr(hook, "run_cmd", _fake_run("ok\n", 0, seen))
        assert hook.check_runtime_suite() is True
        passed_env = seen[-1]["env"] or {}
        assert passed_env.get("HERMES_RUNTIME_SITE") == site
        assert passed_env.get("HERMES_RUNTIME_PY") == "/home/x/venv/bin/python3"


# ── R17-01: Registry-Check kennt deferred Tools ─────────────────────────────


@pytest.fixture(scope="module")
def health_check():
    loader = SourceFileLoader("_r17_health_check", str(PLUGIN / "scripts" / "health_check.py"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TestR1701HealthRegistry:
    def _run(self, hc, monkeypatch, all_names, definitions):
        cwd = os.getcwd()
        fake = types.ModuleType("model_tools")
        fake.get_all_tool_names = lambda: list(all_names)

        def gtd(enabled_toolsets=None, **kwargs):
            if isinstance(definitions, Exception):
                raise definitions
            return [{"function": {"name": n}} for n in definitions]

        fake.get_tool_definitions = gtd
        monkeypatch.setitem(sys.modules, "model_tools", fake)
        # R56-02: diese Tests pruefen die Dispatcher-Flaeche (7/7) — die gilt
        # seit 0.6.176 nur noch mit CODE_INTEL_NAMESPACES=1.
        monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
        hc._issues.clear()
        hc._ok.clear()
        try:
            hc.check_registry()
        finally:
            os.chdir(cwd)
        return list(hc._issues)

    def test_deferred_dispatcher_gelten_als_aktiv(self, health_check, monkeypatch):
        issues = self._run(
            health_check, monkeypatch,
            DISPATCHERS | {"read_file", "tool_search"},
            ["tool_search", "tool_describe", "tool_call"],
        )
        assert not [i for i in issues if i["severity"] == "critical"], issues
        assert any("deferred" in i["detail"] for i in issues), issues
        assert any("7/7" in i["detail"] for i in health_check._ok), health_check._ok

    def test_fehlendes_tool_bleibt_critical(self, health_check, monkeypatch):
        issues = self._run(
            health_check, monkeypatch,
            DISPATCHERS - {"code_git"},
            ["tool_search"],
        )
        assert any(i["severity"] == "critical" and "code_git" in i["detail"] for i in issues), issues


# ── R17-06..09/17: falsche oder leere Op-Ergebnisse ────────────────────────


@pytest.fixture
def gitrepo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    f = repo / "m.py"
    f.write_text(
        "def target(x):\n    return x\n\n\ndef caller():\n    return target(1)\n",
        encoding="utf-8",
    )
    for cmd in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "t@t"],
        ["git", "config", "user.name", "t"],
        ["git", "add", "-A"],
        ["git", "commit", "-qm", "one"],
    ):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
    return repo, f


class TestR1707DiffFile:
    def test_sieht_uncommittete_aenderung(self, gitrepo):
        from code_intel.tools.git import code_git_diff_file_tool

        _repo, f = gitrepo
        f.write_text(f.read_text(encoding="utf-8") + "# change\n", encoding="utf-8")
        out = json.loads(code_git_diff_file_tool(str(f)))
        assert out["has_changes"] is True, out
        assert "change" in out.get("diff", "")

    def test_ohne_aenderung_bleibt_false(self, gitrepo):
        from code_intel.tools.git import code_git_diff_file_tool

        _repo, f = gitrepo
        out = json.loads(code_git_diff_file_tool(str(f)))
        assert out["has_changes"] is False, out


class TestR1708LogSymbol:
    def test_liefert_commits(self, gitrepo):
        from code_intel.tools.git import code_git_log_symbol_tool

        _repo, f = gitrepo
        out = json.loads(code_git_log_symbol_tool(str(f), 1))
        assert out.get("history_scope") in ("line", "file"), out
        assert out["total_commits"] >= 1, out


class TestR1717Timeline:
    def test_unabhaengig_vom_cwd(self, gitrepo, tmp_path, monkeypatch):
        from code_intel.tools.timeline import code_timeline_tool

        _repo, f = gitrepo
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        out = json.loads(code_timeline_tool(str(f), 1))
        assert out["total_commits"] >= 1, out


class TestR1709BlastRadius:
    def test_symbolname_kommt_aus_der_position(self, tmp_path):
        from code_intel.tools.impact import _symbol_name_at

        f = tmp_path / "x.py"
        f.write_text("def target(x):\n    return x\n\n\ndef caller():\n    return target(1)\n",
                     encoding="utf-8")
        assert _symbol_name_at(f, "python", 2) == "target"

    def test_symbolname_faellt_auf_dateiname_zurueck(self, tmp_path):
        from code_intel.tools.impact import _symbol_name_at

        f = tmp_path / "leer.py"
        f.write_text("x = 1\n", encoding="utf-8")
        assert _symbol_name_at(f, "python", 1) is None


class TestR1706GroupByFile:
    def test_callers_group_by_file_crasht_nicht(self, gitrepo):
        from code_intel.lsp.call_hierarchy import code_callers_tool

        _repo, f = gitrepo
        out = json.loads(code_callers_tool(str(f), line=1, group_by_file=True))
        assert "error" not in out, out
        assert out.get("caller_count", 0) >= 1, out


# ── R17-13/14/15/22/23: Gate-Ehrlichkeit ───────────────────────────────────


def _load_script(name: str):
    path = PLUGIN / "scripts" / name
    loader = SourceFileLoader(f"_r17_{name.replace('.', '_')}", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TestR1713VersionCheck:
    def _tree(self, tmp_path, changelog_ok: bool):
        (tmp_path / "VERSION").write_text("0.6.70\n", encoding="utf-8")
        (tmp_path / "plugin.yaml").write_text("version: 0.6.70\n", encoding="utf-8")
        (tmp_path / "pyproject.toml").write_text('version = "0.6.70"\n', encoding="utf-8")
        entry = "## [0.6.70] - 2026-12-02\n" if changelog_ok else "# Changelog ohne Muster\n"
        (tmp_path / "CHANGELOG.md").write_text(entry, encoding="utf-8")
        return tmp_path

    def test_fehlende_quelle_ist_kein_konsistent(self, tmp_path, monkeypatch):
        vc = _load_script("version_check.py")
        monkeypatch.setattr(vc, "REPO_ROOT", self._tree(tmp_path, changelog_ok=False))
        assert vc.check(quiet=True) == 2

    def test_alle_quellen_gleich_ist_gruen(self, tmp_path, monkeypatch):
        vc = _load_script("version_check.py")
        monkeypatch.setattr(vc, "REPO_ROOT", self._tree(tmp_path, changelog_ok=True))
        assert vc.check(quiet=True) == 0


class TestR1714ValidateGate:
    def _run(self, monkeypatch, tmp_path, allowline: str):
        gate = _load_script("validate_gate.py")
        allow = tmp_path / "_r17_allowlist.txt"
        allow.write_text(allowline + "\n", encoding="utf-8")
        monkeypatch.setattr(gate, "ALLOWLIST", allow)
        monkeypatch.setattr(gate, "run_validator", lambda: {"checks": [
            {"name": "declared tools", "ok": True},
            {"name": "declared hooks", "ok": True},
            {"name": "no core override", "ok": True},
            {"name": "security scan", "ok": False,
             "detail": "dangerous: subprocess_shell_injection (code_intel/tools/git.py:88)"},
        ]})
        return gate.main()

    def test_neuer_security_fund_ist_rot(self, monkeypatch, tmp_path):
        assert self._run(monkeypatch, tmp_path, "security scan: Doku-FPs | match=ssh_backdoor") == 1

    def test_gedeckter_fund_ist_freigegeben(self, monkeypatch, tmp_path):
        assert self._run(
            monkeypatch, tmp_path,
            "security scan: Doku-FPs | match=subprocess_shell_injection") == 0

    def test_eintrag_ohne_marker_erlaubt_nichts(self, monkeypatch, tmp_path):
        assert self._run(monkeypatch, tmp_path, "security scan: nur ein Name, kein Marker") == 1


class TestR1715SecretScan:
    def test_api_key_bricht_ab(self, tmp_path, monkeypatch, hook):
        repo = tmp_path / "secrets"
        repo.mkdir()
        # Literal zur Laufzeit zusammensetzen: der Scanner blockt sk-/PEM in
        # JEDER Datei (auch Tests) — ein Literal hier wuerde den Commit der
        # Testdatei selbst verhindern.
        key = "sk-" + "abcdefghijklmnopqrstuvwxyz012345"
        (repo / "leak.py").write_text(f'OPENAI_KEY = "{key}"\n', encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        monkeypatch.setattr(hook, "REPO_ROOT", str(repo))
        assert hook.check_secrets(["leak.py"]) is False

    def test_privater_key_bricht_ab(self, tmp_path, monkeypatch, hook):
        repo = tmp_path / "pem"
        repo.mkdir()
        pem = "-----BEGIN RSA " + "PRIVATE KEY-----"
        (repo / "id.py").write_text(pem + "\nabc\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        monkeypatch.setattr(hook, "REPO_ROOT", str(repo))
        assert hook.check_secrets(["id.py"]) is False


class TestR1708b2LogSymbolPipes:
    def test_patch_zeilen_werden_nicht_zu_commits(self, tmp_path):
        from code_intel.tools.git import code_git_log_symbol_tool

        repo = tmp_path / "pipes"
        repo.mkdir()
        f = repo / "m.py"
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
        for msg, src in (
            ("one", "def target(x):\n    return x | 1\n"),
            ("two", "def target(y):\n    return y | 1\n"),
        ):
            f.write_text(src, encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                            "commit", "-qm", msg], cwd=repo, check=True, capture_output=True)
        out = json.loads(code_git_log_symbol_tool(str(f), 1))
        assert out["total_commits"] == 2, out
        for commit in out["commits"]:
            assert commit["message"] in ("one", "two"), commit
            assert len(commit["hash"]) == 8, commit


class TestR1717b2TimelineLetzteZeile:
    def test_symbol_in_der_letzten_zeile(self, tmp_path):
        from code_intel.tools.timeline import code_timeline_tool

        repo = tmp_path / "eof"
        repo.mkdir()
        f = repo / "a.py"
        f.write_text("x = 1\n\ndef last(): return 1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-qm", "init"], cwd=repo, check=True, capture_output=True)
        out = json.loads(code_timeline_tool(str(f), 3))
        assert out["total_commits"] >= 1, out


class TestR1716bLspFixturePosition:
    def test_spalte_ist_nullbasiert(self):
        import re as _re

        hc = _load_script("health_check.py")
        path, line, col = hc._lsp_fixture_position()
        assert Path(path).exists(), path
        assert line >= 1 and col >= 0
        text = Path(path).read_text(encoding="utf-8").splitlines()[line - 1]
        # An col muss der Bezeichner beginnen (0-basiert), nicht ein Zeichen
        # danach — sonst zeigt goto-definition auf das falsche Zeichen.
        assert _re.match(r"[A-Za-z_]\w*\s*\(", text[col:]), (text, col)


class TestR1709bBlastRadiusFallback:
    def test_fallback_wird_genutzt_wenn_lsp_schweigt(self, tmp_path, monkeypatch):
        import code_intel.lsp_bridge as lsp_bridge
        import code_intel.lsp.call_hierarchy as ch

        f = tmp_path / "b.py"
        f.write_text("def target(x):\n    return x\n\n\ndef caller():\n    return target(1)\n",
                     encoding="utf-8")

        class _NoBridge:
            def get_bridge(self, *_a, **_k):
                return None

        monkeypatch.setattr(lsp_bridge, "get_lsp_manager", lambda *a, **k: _NoBridge())
        monkeypatch.setattr(
            ch, "_fallback_reference_callers",
            lambda *_a, **_k: [{"file": str(f), "line": 6, "text": "    return target(1)"}],
        )
        from code_intel.tools.impact import code_blast_radius_tool

        out = json.loads(code_blast_radius_tool(str(f), line=1))
        assert out["direct_callers"]["method"] == "references", out
        assert out["direct_callers"]["count"] == 1, out
        assert out["direct_callers"]["items"][0]["text"].strip() == "return target(1)"


class TestR1711CalleesSpalte:
    def test_spalte_kommt_aus_der_richtigen_zeile(self, tmp_path, monkeypatch):
        import code_intel.lsp.call_hierarchy as ch

        f = tmp_path / "c.py"
        f.write_text("def target(x):\n    return x\n\n\ndef caller():\n    return target(1)\n",
                     encoding="utf-8")
        seen: dict = {}

        def fake_col(path, line0):
            seen["line0"] = line0
            return 5

        class _Bridge:
            command = "fake"

            def ensure_initialized(self):
                return True

            def outgoing_calls(self, path, line0, char0):
                seen["out_line"], seen["out_char"] = line0, char0
                return []

        class _Manager:
            def get_bridge(self, *_a, **_k):
                return _Bridge()

        monkeypatch.setattr(ch, "_auto_detect_identifier_column", fake_col)
        monkeypatch.setattr(ch, "get_lsp_manager", lambda *a, **k: _Manager())

        ch.code_callees_tool(str(f), line=1, language="python")

        # R17-11: die Spaltenerkennung erwartet die Zeile 0-basiert.
        assert seen["line0"] == 0, seen
        assert (seen["out_line"], seen["out_char"]) == (0, 4), seen


class TestR1721HighlightText:
    def test_text_gehoert_zur_trefferzeile(self, tmp_path, monkeypatch):
        import code_intel.lsp.tools_core as tc

        f = tmp_path / "h.py"
        f.write_text("x = 1\ny = 2\nz = x + 1\n", encoding="utf-8")

        class _Bridge:
            command = "fake"
            root_uri = "file:///tmp"

            def ensure_initialized(self):
                return True

            def document_highlight(self, path, line0, char0):
                # Treffer in der ERSTEN Zeile: context_lines[1] waere "y = 2".
                return [{"range": {"start": {"line": 0, "character": 0},
                                   "end": {"line": 0, "character": 1}}, "kind": 3}]

        class _Manager:
            def get_bridge(self, *_a, **_k):
                return _Bridge()

        monkeypatch.setattr(tc, "get_lsp_manager", lambda *a, **k: _Manager())

        out = json.loads(tc.code_highlight_tool(str(f), line=1, language="python"))
        assert out["highlight_count"] == 1, out
        assert out["highlights"][0]["text"] == "x = 1", out
        assert out["highlights"][0]["line"] == 1, out


class TestR1722HookIsCode:
    def test_hook_datei_wird_getestet(self, hook):
        files = hook.determine_test_files(["scripts/pre-commit-hook"])
        assert files and files != ["all"], files
        assert all(f.startswith("tests/") for f in files), files

    def test_hook_datei_wird_gelintet(self, hook, monkeypatch):
        seen: list = []
        monkeypatch.setattr(hook, "run_cmd", _fake_run("", 0, seen))
        assert hook.ruff_check(["scripts/pre-commit-hook"]) is True
        assert any("--stdin-filename" in call["args"] for call in seen), seen


class TestR1723AssertAudit:
    def test_null_tools_ist_kein_ok(self):
        audit = _load_script("assert_audit.py")
        assert audit.check({"tools": []}) != []

    def test_unter_budget_bleibt_gruen(self):
        audit = _load_script("assert_audit.py")
        result = {"tools": [{"name": "code_search", "tokens": 100}],
                  "eager_tokens": 100, "total_tokens": 100, "tool_count": 1}
        assert audit.check(result, max_eager=4900) == []


# ── R17-12/17-20: LSP-Lebenszyklus ─────────────────────────────────────────


class _FakeProc:
    """Minimaler LSP-Prozess: lebt (poll() -> None), merkt terminate/kill."""

    def __init__(self):
        self.returncode = None
        self.stdin = SimpleNamespace(write=lambda _b: None, flush=lambda: None)
        self.terminated = False
        self.killed = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


def _bridge_with_fake_proc():
    from code_intel.lsp_bridge import LSPBridge

    bridge = LSPBridge(command="", args=[], root_uri="/tmp", language_id="python")
    proc = _FakeProc()
    bridge._process = proc
    bridge._alive = True
    bridge._initialized = True
    bridge._write_message = lambda _msg: None  # kein Writer-Thread im Test
    return bridge, proc


class TestR1712HaengenderServer:
    def test_ein_timeout_toetet_noch_nicht(self):
        bridge, _proc = _bridge_with_fake_proc()
        assert bridge._send_request("textDocument/x", None, timeout=0.01) is None
        assert bridge._alive is True
        assert bridge._consecutive_timeouts == 1

    def test_zwei_timeouts_beenden_und_reapen_den_server(self):
        bridge, proc = _bridge_with_fake_proc()
        bridge._send_request("textDocument/x", None, timeout=0.01)
        bridge._send_request("textDocument/x", None, timeout=0.01)
        assert bridge._alive is False, "haengender Server muss als tot gelten"
        assert bridge._process is None, "Prozess muss freigegeben werden"
        assert proc.terminated or proc.killed, "Prozess muss beendet werden"
        assert bridge._failure_count >= 1, "Circuit Breaker muss es erfahren"

    def test_antwort_setzt_den_zaehler_zurueck(self):
        bridge, _proc = _bridge_with_fake_proc()

        def fake_write(msg):
            with bridge._lock:
                bridge._responses[msg["id"]] = {"result": None}
                event = bridge._pending.get(msg["id"])
            if event is not None:
                event.set()

        bridge._write_message = fake_write
        bridge._consecutive_timeouts = 1
        assert bridge._send_request("textDocument/x", None, timeout=1) == {"result": None}
        assert bridge._consecutive_timeouts == 0


class TestR1720WriterThread:
    def test_shutdown_beendet_den_writer(self):
        from code_intel.lsp_bridge import LSPBridge

        bridge = LSPBridge(command="", args=[], root_uri="/tmp", language_id="python")
        bridge._ensure_writer()
        writer = bridge._writer_thread
        assert writer is not None and writer.is_alive()

        bridge.shutdown()  # _alive False, kein Prozess -> nur Zustand aufraeumen

        assert bridge._writer_thread is None
        assert bridge._write_queue is None
        assert not writer.is_alive(), "Writer-Thread muss das Sentinel sehen"

    def test_zyklus_startet_neuen_writer(self):
        from code_intel.lsp_bridge import LSPBridge

        bridge = LSPBridge(command="", args=[], root_uri="/tmp", language_id="python")
        bridge._ensure_writer()
        first = bridge._writer_thread
        bridge.shutdown()
        bridge._ensure_writer()
        second = bridge._writer_thread
        assert second is not None and second.is_alive()
        assert second is not first
        bridge.shutdown()


# ── R17-10/17-18/17-19: Param- und Help-Vertrag ────────────────────────────


class TestR1710ArrayEnums:
    PROPS = {"kinds": {"type": "array", "items": {"enum": ["functions", "imports"]}}}

    def test_unbekannter_listenwert_wird_abgelehnt(self):
        from code_intel import namespaces as ns

        problem = ns._validate_params("unused_finder", {"kinds": ["banana"]}, self.PROPS)
        assert problem is not None, "kinds=['banana'] muss ein Fehler sein"
        assert "banana" in problem

    def test_gueltiger_listenwert_geht_durch(self):
        from code_intel import namespaces as ns

        assert ns._validate_params("unused_finder", {"kinds": ["imports"]}, self.PROPS) is None


class TestR1718PanelFuerEigeneFormate:
    def _handler(self):
        from code_intel import namespaces as ns

        cat = {
            "code_dependency_graph": {
                "description": "graph",
                "handler": lambda args: json.dumps({"status": "ok", "echo": args}),
                "schema": {"parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "format": {"type": "string", "enum": ["mermaid", "tree"]},
                    },
                    "required": ["path"],
                }},
            },
        }
        return ns._make_handler("code_graph", ["dependency_graph"], cat)

    def test_panel_wird_als_ausgabemodus_akzeptiert(self, capsys):
        out = self._handler()({"op": "dependency_graph", "path": ".", "format": "panel"})
        assert "does not accept" not in out, out

    def test_op_eigenes_format_bleibt_beim_op(self):
        out = self._handler()({"op": "dependency_graph", "path": ".", "format": "tree"})
        assert "does not accept" not in out, out
        assert '"tree"' in out, out


class TestR1719BeispieleSindLauffaehig:
    def test_jede_bedingung_zeigt_einen_wert(self):
        from code_intel.tools import op_meta as om

        for op in om._REQUIRED_ANY:
            assert op in om.OP_META, f"{op} fehlt in op_meta"
            example = om.example_for(op)
            assert ({"line", "symbol", "query", "pattern_ids"} & set(example)), (op, example)

    def test_help_nennt_die_oder_bedingung(self):
        from code_intel.tools import op_meta as om

        text = om.help_text("callers")
        assert "required+:" in text and "line or symbol" in text, text
