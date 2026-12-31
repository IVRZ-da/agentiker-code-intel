"""Tests fuer den pre_tool_call-Grep-Guard.

Warum: Die Red Line "kein grep fuer Source-Code" stand in SOUL.md und wurde
zu 73 % ignoriert (2.852 Source-greps vs. 134 code_*-Aufrufe in 90 Tagen).
Der Guard kostet den falschen Aufruf und nennt den richtigen. Wichtig ist,
dass er konservativ bleibt: Build-Logs, Git, systemd und Logs duerfen nie
blockiert werden.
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
def hooks():
    return importlib.import_module("code_intel.hooks")


class TestBlocked:
    """Source-Code grep MUSS blockiert werden."""

    @pytest.mark.parametrize("command", [
        # 0.6.154: geblockt wird nur der plain-Bezeichner-Fall; Textmuster mit
        # Leerzeichen ('def build_catalog') sind fuer code_search search nicht
        # ersetzbar (0 Treffer) und bleiben frei.
        "grep -n build_catalog namespaces.py",
        "cd /home/jo/agentic-shop && grep -rn main .",
        "cat src/app.ts | grep -A3 'useState'",
        "rg Foo src/components/Button.tsx",
        "cd /home/jo/ivory-green-poc && rg export --glob '*.jsx'",
        # R23-03: Praefix vor dem Lese-Kommando darf den Guard nicht umgehen.
        "sudo cat src/app.ts",
        "time cat src/app.py",
        "nice -n 5 cat src/app.py",
        "env FOO=1 cat src/app.php",
        "command cat src/app.rb",
        "exec cat src/app.sql",
        "{ cat src/app.py; }",
        # R23-04: ein Redirect in einem anderen Segment gibt die Zeile nicht frei.
        "cat /tmp/x.log > /dev/null; cat src/main.ts",
        "cat /tmp/a.log >/dev/null && cat src/app.py",
    ])
    def test_source_grep_blocks(self, hooks, command):
        assert hooks.classify_terminal_command(command) == "block"

    def test_hook_returns_block_directive(self, hooks):
        verdict = hooks.on_grep_guard(
            tool_name="terminal", args={"command": "grep -n foo src/main.py"}
        )
        assert verdict is not None
        assert verdict["action"] == "block"
        assert "code_search" in verdict["message"]
        # Der Blocktext darf nur code_intel empfehlen — search_files war der
        # Umweg, den der Guard verhindern soll.
        assert "search_files" not in verdict["message"]
        assert "code_lsp" in verdict["message"] or "code_references" in verdict["message"]
        assert "CODE_INTEL_GREP_GUARD=0" in verdict["message"]


class TestAllowed:
    """Alles andere MUSS durchgehen — sonst ist der Guard Schaedling."""

    @pytest.mark.parametrize("command", [
        "next build 2>&1 | grep -E 'error|warn'",
        "python3 -m pytest tests/ -q 2>&1 | grep passed",
        "git log --oneline | grep plugin",
        "git diff --stat HEAD~1",
        "systemctl status medusa | grep active",
        "journalctl -u nginx -n 50 | grep error",
        "dpkg -l | grep postgres",
        "ss -tlnp | grep 9000",
        "docker ps | grep medusa",
        "tail -50 /var/log/nginx/error.log | grep 502",
        "grep -i sql /etc/postgresql/16/main/pg_hba.conf",
        "ls -la src/",
        "npm run lint",
        # Interpreter-Ausgabe durch head/tail ist KEINE Datei-Leseoperation.
        # Diese Faelle wurden vorher geblockt (False Positive: head in _READ_CMD
        # plus .py im Pfad) und trafen die Token-Disziplin, die Hermes empfiehlt.
        "python3 /home/jo/.hermes/scripts/code_intel_adoption.py --last 30 | head -40",
        "python3 -c \"print(1)\" | head -5",
        "cat README.md",
        "head -20 CHANGELOG.md",
        "uv pip list 2>/dev/null | tail -5",
        # 0.6.154: Zeilenbereich / Regex-grep sind nicht ersetzbar und frei.
        "head -50 src/main.ts",
        "grep -E 'error|warn' src/app.py",
        # R23-02: Trenner im Programmtext eines -c-Aufrufs sind keine Segmente.
        "python3 -c \"import os; print('a; cat b.py')\"",
        "python3 -c \"print('x && cat y.py')\"",
        "git commit -m 'docs: cat src/app.py example'",
    ])
    def test_allowed_commands_pass(self, hooks, command):
        assert hooks.classify_terminal_command(command) == "allow"

    def test_non_terminal_tool_is_ignored(self, hooks):
        assert hooks.on_grep_guard(tool_name="read_file", args={"path": "a.py"}) is None

    def test_terminal_without_grep_is_ignored(self, hooks):
        assert hooks.on_grep_guard(
            tool_name="terminal", args={"command": "ls -la src/"}
        ) is None

    def test_grep_without_source_file_is_ignored(self, hooks):
        assert hooks.on_grep_guard(
            tool_name="terminal", args={"command": "echo hallo | grep hallo"}
        ) is None


class TestKillSwitch:
    def test_env_flag_disables_guard(self, hooks, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")
        assert hooks.on_grep_guard(
            tool_name="terminal", args={"command": "grep -n foo src/main.py"}
        ) is None

    def test_env_flag_default_is_on(self, hooks, monkeypatch):
        monkeypatch.delenv("CODE_INTEL_GREP_GUARD", raising=False)
        assert hooks._guard_enabled() is True
