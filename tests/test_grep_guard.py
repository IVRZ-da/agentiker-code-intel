"""Grep-Guard: nur das grep-Segment zaehlt (R9A-06/R9A-12).

Der Guard blockte ``python3 -c "…open('hooks.py')…" | grep``: das Wort ``grep``
und die Endung ``.py`` standen im Python-Programm, nicht im Shell-Aufruf. Der
Agent bekam eine Belehrung statt seines Ergebnisses.
"""

from __future__ import annotations

import sys

import pytest

sys.path.insert(0, "/home/jo/.hermes/plugins")

from code_intel.hooks import classify_terminal_command  # noqa: E402


class TestBlocked:
    @pytest.mark.parametrize("command", [
        "grep -n 'def run' app.py",
        'grep -rn "Config" src/',
        "rg NEEDLE .",
        "cd /repo && grep -i import main.py",
        "python3 - <<'PY'\nprint(1)\nPY\ngrep -c x tools/batch.py",
    ])
    def test_source_grep_is_blocked(self, command):
        assert classify_terminal_command(command) == "block"


class TestAllowed:
    @pytest.mark.parametrize("command", [
        # Systemstatus, Logs, Git — vom Guard nie gemeint.
        "systemctl status nginx | grep running",
        "journalctl -u medusa | grep -i error",
        "git log --oneline | grep v0.6",
        "cat /var/log/syslog | grep nginx",
        "df -h | grep /mnt",
        # Das eigentliche R9A-06-Repro: grep steht im Python-Programm.
        "python3 -c \"print(open('hooks.py').read())\" | grep -c def",
        "cd /repo && python3 - <<'PY' | grep x\nimport pathlib\nprint(pathlib.Path('hooks.py').read_text())\nPY",
        # Kein grep: sed/awk/head duerfen alles.
        "sed -n '1,20p' hooks.py",
        # grep ohne Source-Bezug und ohne rekursiven Scan.
        "grep -c ERROR app.log",
    ])
    def test_non_source_grep_is_allowed(self, command):
        assert classify_terminal_command(command) == "allow"

    def test_quoted_python_program_does_not_count(self):
        """Der Kern von R9A-06: Quoted-Inhalt darf nicht mitzaehlen."""
        command = "python3 -c \"open('hooks.py') and 'grep'\" | grep -c x"
        assert classify_terminal_command(command) == "allow"
