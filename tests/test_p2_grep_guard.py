"""P2/t12: grep-Guard erfasst plain-ident-grep auch in Mehrfach/Pipeline/Schleifen."""

from __future__ import annotations

import pytest

from code_intel.hooks import classify_terminal_command


@pytest.mark.parametrize(
    "cmd",
    [
        "grep -rn foo src/ | grep -v test",
        "grep -n foo a.py | grep -c x",
        "grep -n foo a.py | grep -n bar",
        "for f in src/*.py; do grep -n foo $f; done",
        "for f in $(ls src/*.ts); do grep -n bar $f; done",
    ],
)
def test_plain_ident_grep_in_compound_is_blocked(cmd):
    assert classify_terminal_command(cmd) == "block", cmd


@pytest.mark.parametrize(
    "cmd",
    [
        # erster grep ist selektions-/regexbasiert -> bleibt frei
        "grep -v foo a.py | grep bar",
        "grep -rn -E 'foo|bar' src/",
        # Transformation im Verbund bleibt frei
        "grep -rn foo src/ | sort",
        # Regex-grep in der Schleife bleibt frei
        "for f in src/*.py; do grep -En 'a|b' $f; done",
        # Log-Scan ohne Source-Endung bleibt frei
        "grep foo /var/log/app.log | grep error",
    ],
)
def test_regex_and_transform_and_logs_stay_free(cmd):
    assert classify_terminal_command(cmd) == "allow", cmd
