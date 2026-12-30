"""Guard-Falschpositive (Adoption-Analyse 2026-12-30, P1-t1).

Vier Klassen von Fehlblocks aus 30 Tagen state.db (422 von 1.658 Terminal-Blocks):
A Interpreter-/pytest-Ausgabe in head/tail (304) — ``python3 x.py 2>&1 | tail -70``
  ist kein Shell-Read; das Lesekommando liest STDIN aus der Pipe.
B Heredoc-Python mit ``for x in y`` (61) — Python-Programm, kein Shell-Loop.
E/D ``git <cmd> | grep`` und Interpreter-Ausgabe ``| grep`` (48) — Filter auf
  fremdem Output, kein Source-Scan (aber ``cat src/app.ts | grep`` bleibt Block).
C ``find . -name '*.py'`` (9) — Listing ohne Lese-Consumer.
"""

from __future__ import annotations

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel.hooks import (  # noqa: E402
    _range_read_source_path,
    classify_terminal_command,
    on_grep_guard,
)


class TestInterpreterPipeAllowed:
    @pytest.mark.parametrize("command", [
        "python3 /home/jo/x/skript.py 2>&1 | tail -70",
        "env -u PYTHONPATH /home/jo/.hermes/hermes-agent/venv/bin/python3 probe.py 2>&1 | head -80",
        "pytest tests/test_grep_guard.py -q 2>&1 | tail -25",
        "node build.js 2>&1 | head -30",
        "./run.py | grep foo",
        "python3 - <<'PY' 2>&1 | grep ERR\nprint('x')\nPY",
    ])
    def test_interpreter_output_is_not_a_source_read(self, command):
        assert classify_terminal_command(command) == "allow", command

    def test_heredoc_python_for_loop_is_not_shell_loop(self):
        command = (
            "cd ~/x && python3 - <<'PY'\n"
            "import os\n"
            "for f in ['a.py', 'b.py']:\n"
            "    print(open(f).read())\n"
            "PY"
        )
        assert classify_terminal_command(command) == "allow"


class TestFilterAllowed:
    @pytest.mark.parametrize("command", [
        "git log --oneline | grep v0.6",
        "git diff HEAD~1 | grep '^+'",
        "python3 scripts/assert_audit.py . 2>&1 | grep -Ev 'not registered' | tail -15",
        "./run.py | head -5 | grep foo",
        "ruby script.rb | tail -20 | grep err",
        # Review t1 Runde 4: Redirect/Kommentar nach grep, --directories=skip,
        # sh im Dateinamen ist kein Shell-Heredoc
        "./run.py | grep foo > out.txt",
        "./run.py | grep foo > /dev/null",
        "./run.py | grep foo # comment",
        "grep --directories=skip foo bar",
        "python3 sh.py <<'PY'\nprint(1)\nPY",
        "find . -name '*.py' | head -20",
        "find . -name '*.py' | xargs wc -l",
        "tail -20 build.log",
    ])
    def test_filter_and_listing_allowed(self, command):
        assert classify_terminal_command(command) == "allow", command


class TestTruePositivesStayBlocked:
    @pytest.mark.parametrize("command", [
        "grep -rn foo src/",
        "grep -rn foo src/ | grep -v test",
        "cat src/app.ts",
        "cat src/app.ts | grep -A3 'useState'",
        "bash <<'EOF'\ncat src/app.py\nEOF",
        "find . -name '*.py' | xargs grep foo",
        "find . -name '*.ts' | xargs cat",
        # Review t1: Shell-gewrappte Consumer bleiben Block.
        "find . -name '*.py' | xargs -I{} sh -c 'cat {}'",
        "find . -name '*.py' -exec sh -c 'cat \"$1\"' _ {} \\;",
        "find . -name '*.py' -print | while read f; do cat \"$f\"; done",
        # Review t1 Runde 2: rekursives Pipe-grep, IFS-read, Semikolon im Quote, Interpreter-Reader
        "echo hi | grep -rn foo",
        "bash run.sh | rg foo",
        "./run.py | rg foo",
        "find . -name '*.py' -print | while IFS= read -r f; do cat \"$f\"; done",
        "find . -name '*.py' | xargs -I{} sh -c 'echo x; cat {}'",
        "find . -name '*.py' -exec sh -c 'echo x; cat \"$1\"' _ {} \\;",
        "find . -name '*.py' | xargs -I{} perl -ne 'print' {}",
        "find . -name '*.py' | xargs -I{} python3 -c 'open(1)' {}",
        # Review t1 Runde 3
        "python3 x.py | grep foo ; cat src/app.ts",
        "python3 x.py | grep foo && cat src/app.ts",
        "grep --recursive foo",
        "grep --directories=recurse foo",
        "grep -i -r foo",
        "grep -n -r foo",
        "echo hi | grep -n -r foo",
        "grep -d recurse foo",
        "git -C . grep foo",
        "find . -name '*.py' | xargs -I{} sh -c 'echo x | cat {}'",
        "find . -name '*.py' | xargs -I{} sh -c 'echo x || cat {}'",
        "find . -name '*.py' -print | while IFS=' ' read -r f; do cat \"$f\"; done",
        # Review t1 Runde 4
        "./run.py | grep foo | grep bar src/app.py",
        "./run.py | grep foo | grep -r bar",
        "./run.py | grep foo | rg bar src/",
        "cat <<EOF | bash\ncat src/app.py\nEOF",
    ])
    def test_real_reads_and_scans_still_block(self, command):
        assert classify_terminal_command(command) == "block", command


class TestRangeUnlicensed:
    def _project(self, tmp_path):
        script = tmp_path / "script.py"
        script.write_text("print('hi')\n", encoding="utf-8")
        (tmp_path / "test_x.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
        return script

    @pytest.mark.parametrize("template", [
        "python3 {script} 2>&1 | tail -70",
        "pytest test_x.py -q 2>&1 | tail -25",
        "python3 {script} | head -5",
    ])
    def test_interpreter_pipe_not_blocked_by_ticket_rule(self, tmp_path, template):
        script = self._project(tmp_path)
        out = on_grep_guard(
            tool_name="terminal",
            args={"command": template.format(script=script)},
            session_id="t1-fp",
        )
        assert out is None, out

    @pytest.mark.parametrize("command", [
        "head -20 script.py",
        "sed -n '1,5p' script.py",
        "tail -3 script.py",
        # Review t1 high: Quote-Pfad darf den Ticket-Guard nicht umgehen.
        "head -20 'script.py'",
        'sed -n "1,5p" "script.py"',
    ])
    def test_direct_range_read_still_needs_ticket(self, tmp_path, command, monkeypatch):
        self._project(tmp_path)
        monkeypatch.chdir(tmp_path)
        out = on_grep_guard(
            tool_name="terminal",
            args={"command": command},
            session_id="t1-fp-none",
        )
        assert out and out["action"] == "block", out


class TestRangeReadSourcePath:
    def test_direct_read_returns_path(self):
        assert _range_read_source_path("head -20 src/app.py") == "src/app.py"
        assert _range_read_source_path("sed -n '1,20p' internal/x.ts") == "internal/x.ts"
        # Quote-Pfad zaehlt ebenfalls (Review t1)
        assert _range_read_source_path("head -20 'src/app.py'") == "src/app.py"
        assert _range_read_source_path('tail -5 "src/app.py"') == "src/app.py"

    def test_interpreter_pipe_has_no_read_target(self):
        assert _range_read_source_path("python3 skript.py 2>&1 | tail -70") == ""
        assert _range_read_source_path("pytest test_x.py | head -25") == ""

    def test_non_source_log_has_no_read_target(self):
        assert _range_read_source_path("tail -5 /var/log/nginx/error.log") == ""
