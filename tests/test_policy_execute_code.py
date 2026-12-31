"""Tests fuer R5: execute_code-Gate (Source am code_intel vorbei gelesen).

subprocess/os.system/os.popen mit grep/sed/cat auf Source-Pfade und
open()/Path.read_text() auf Source blocken mit code_search-Hinweis; schreibendes
open (w/a/x/+) und Non-Source bleiben frei. hermes_tools.terminal laeuft ueber
handle_function_call und wird vom bestehenden grep-Guard erfasst.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(scope="module")
def hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean(policy, monkeypatch):
    for key in (
        "CODE_INTEL_POLICY",
        "CODE_INTEL_TICKET_TTL_MIN",
        "CODE_INTEL_GREP_GUARD",
        "CODE_INTEL_SEARCH_FILES_GUARD",
        "CODE_INTEL_READ_FILE_GUARD",
    ):
        monkeypatch.delenv(key, raising=False)
    policy.reset_ticket_store()
    yield
    policy.reset_ticket_store()


@pytest.fixture
def repo(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text(
        "def alpha(x):\n    return x + 1\n", encoding="utf-8"
    )
    (tmp_path / "notes.md").write_text("# Notizen\n", encoding="utf-8")
    return tmp_path


def _call(policy, code, tool_name="execute_code", session_id="s1"):
    return policy.on_pre_tool_call_execute_code(
        tool_name=tool_name, args={"code": code}, session_id=session_id
    )


# ─── Shell-Varianten ─────────────────────────────────────────────────────────


def test_subprocess_grep_blocked_with_hits(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "import subprocess\nsubprocess.run('grep -rn alpha src/app.py', shell=True)\n"

    out = _call(policy, code)

    assert out and out["action"] == "block"
    msg = out["message"]
    assert "execute_code" in msg and "code_search" in msg
    assert "src/app.py" in msg
    assert 'query="alpha"' in msg
    assert "CODE_INTEL_POLICY=0" in msg


def test_subprocess_list_form_is_blocked(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "import subprocess\nsubprocess.run(['grep', '-rn', 'alpha', 'src/app.py'])\n"

    out = _call(policy, code)

    assert out and out["action"] == "block"
    assert "code_overview(" in out["message"] or 'op="search"' in out["message"]


def test_os_system_cat_blocked(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "import os\nos.system('cat src/app.py')\n"

    out = _call(policy, code)

    assert out and out["action"] == "block"
    assert "src/app.py" in out["message"]


def test_subprocess_sed_read_blocked(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = 'import subprocess\nsubprocess.run(\'sed -n "1,20p" src/app.py\', shell=True)\n'

    out = _call(policy, code)

    assert out and out["action"] == "block"


def test_subprocess_grep_on_log_is_allowed(policy, repo):
    code = "import subprocess\nsubprocess.run('grep -c ERROR app.log', shell=True)\n"

    assert _call(policy, code) is None


def test_subprocess_grep_on_markdown_is_allowed(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "import subprocess\nsubprocess.run('grep -n foo notes.md', shell=True)\n"

    assert _call(policy, code) is None


# ─── Python-Lesevorgaenge (AST) ──────────────────────────────────────────────


def test_open_read_blocked(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)

    out = _call(policy, "text = open('src/app.py').read()\n")

    assert out and out["action"] == "block"
    assert "src/app.py" in out["message"]


def test_open_write_is_allowed(policy, repo):
    assert _call(policy, "open('src/app.py', 'w').write('x')\n") is None
    assert _call(policy, "open('src/app.py', mode='w')\n") is None


def test_open_on_non_source_is_allowed(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)

    assert _call(policy, "open('notes.md').read()\n") is None


def test_path_read_text_blocked(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "from pathlib import Path\ntext = Path('src/app.py').read_text()\n"

    out = _call(policy, code)

    assert out and out["action"] == "block"
    assert "src/app.py" in out["message"]


def test_path_write_text_is_allowed(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "from pathlib import Path\nPath('src/app.py').write_text('x')\n"

    assert _call(policy, code) is None


def test_string_literal_is_not_flagged(policy, repo, monkeypatch):
    """AST-praezise: 'open(\"...\")' in einem String ist kein Dateizugriff."""
    monkeypatch.chdir(repo)
    code = 's = "open(\'src/app.py\').read()"\nprint(s)\n'

    assert _call(policy, code) is None


def test_syntax_error_falls_back_to_regex(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "open('src/app.py')\n  kaputte einrueckung\n"

    out = _call(policy, code)

    assert out and out["action"] == "block"


def test_pure_python_is_allowed(policy, repo):
    code = "import json\nprint(json.dumps({'a': 1}))\n"

    assert _call(policy, code) is None


# ─── Abgrenzung zu hermes_tools / anderen Tools ──────────────────────────────


def test_hermes_tools_terminal_covered_by_grep_guard(policy, hooks, repo, monkeypatch):
    monkeypatch.chdir(repo)
    code = "from hermes_tools import terminal\nterminal('grep -rn alpha src/app.py')\n"

    assert _call(policy, code) is None, "hermes_tools laeuft ueber handle_function_call"

    guard = hooks.on_grep_guard(
        tool_name="terminal", args={"command": "grep -rn alpha src/app.py"}
    )
    assert guard and guard["action"] == "block"


def test_other_tool_name_is_ignored(policy, repo):
    out = policy.on_pre_tool_call_execute_code(
        tool_name="terminal", args={"command": "cat src/app.py"}, session_id="s1"
    )
    assert out is None


def test_policy_disabled_skips_gate(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    monkeypatch.setenv("CODE_INTEL_POLICY", "0")

    assert _call(policy, "open('src/app.py').read()\n") is None


def test_bad_args_never_raise(policy):
    assert policy.on_pre_tool_call_execute_code(tool_name="execute_code", args=None) is None
    assert policy.on_pre_tool_call_execute_code(
        tool_name="execute_code", args={"code": 123}
    ) is None
    assert policy.on_pre_tool_call_execute_code(
        tool_name="execute_code", args={}
    ) is None
    assert policy.on_pre_tool_call_execute_code() is None


def test_payload_failure_still_blocks(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)

    def _boom(*_a, **_kw):
        raise RuntimeError("payload kaputt")

    hooks_mod = importlib.import_module("code_intel.hooks")
    monkeypatch.setattr(hooks_mod, "_overview_payload", _boom)
    monkeypatch.setattr(hooks_mod, "_search_replacement", _boom)

    out = _call(policy, "import os\nos.system('cat src/app.py')\n")

    assert out and out["action"] == "block"
    assert "code_intel" in out["message"]
