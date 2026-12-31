"""Grep-Guard: nur das grep-Segment zaehlt (R9A-06/R9A-12).

Der Guard blockte ``python3 -c "…open('hooks.py')…" | grep``: das Wort ``grep``
und die Endung ``.py`` standen im Python-Programm, nicht im Shell-Aufruf. Der
Agent bekam eine Belehrung statt seines Ergebnisses.
"""

from __future__ import annotations


import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel.hooks import classify_terminal_command, on_grep_guard  # noqa: E402


class TestBlocked:
    @pytest.mark.parametrize("command", [
        "grep -n run app.py",
        'grep -rn "Config" src/',
        "rg NEEDLE .",
        "cd /repo && grep -i import main.py",
        "python3 - <<'PY'\nprint(1)\nPY\ngrep -n x tools/batch.py",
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
        # Kein grep: Logs, fremde Formate und schreibende Kommandos sind frei.
        "grep -c ERROR app.log",
        "sed -i 's/a/b/' hooks.py",
    ])
    def test_non_source_grep_is_allowed(self, command):
        assert classify_terminal_command(command) == "allow"

    def test_quoted_python_program_does_not_count(self):
        """Der Kern von R9A-06: Quoted-Inhalt darf nicht mitzaehlen."""
        command = "python3 -c \"open('hooks.py') and 'grep'\" | grep -c x"
        assert classify_terminal_command(command) == "allow"


class TestReadCommands:
    """0.6.70: Lese-Kommandos auf Source waren der groesste Ausweichweg.

    Gemessen (30 Tage, state.db): 5.923 ``cat``/``sed -n``/``head``/``tail``
    auf Source-Dateien — doppelt so viele wie read_file, und der alte Guard
    sah davon nichts.
    """

    @pytest.mark.parametrize("command", [
        "cat src/app.tsx",
        "cat ./lib/store.py",
        "awk '{print $1}' tools/batch.py",
        "nl -ba hooks.py",
        "cd /repo && less src/index.js",
    ])
    def test_source_read_is_blocked(self, command):
        assert classify_terminal_command(command) == "block"

    @pytest.mark.parametrize("command", [
        # Fremde Formate und Systemdateien
        "cat package.json",
        "cat README.md",
        "cat /var/log/syslog",
        "cat .env",
        "tail -20 build.log",
        # Schreibende Kommandos
        "cat > src/app.ts <<'EOF'\nx\nEOF",
        "sed -i 's/a/b/' src/app.ts",
        # Lesen aus Git ist kein Dateizugriff
        "git show HEAD:src/app.ts",
        "git diff src/app.ts",
        # Build/Test-Kontext
        "npm test 2>&1 | tail -20",
        # 0.6.154: Zeilenbereich == read_file(offset, limit) — bleibt frei
        "sed -n '1,120p' src/auth/microsoft.ts",
        "head -50 app/main.py",
        "tail -20 internal/sync.go",
    ])
    def test_non_source_read_is_allowed(self, command):
        assert classify_terminal_command(command) == "allow"


class TestReplacementPayload:
    """Der Block liefert das Ergebnis mit — sonst kostet er einen Turn."""

    def _project(self, tmp_path):
        (tmp_path / "mod.py").write_text(
            "def alpha(a):\n    return a\n\n\nclass Beta:\n    pass\n",
            encoding="utf-8",
        )
        return tmp_path

    def test_read_block_carries_overview(self, tmp_path, monkeypatch):
        self._project(tmp_path)
        monkeypatch.chdir(tmp_path)
        out = on_grep_guard(tool_name="terminal", args={"command": "cat mod.py"})
        assert out and out["action"] == "block"
        assert 'code_overview(' in out["message"]
        assert "alpha" in out["message"], out["message"]

    def test_grep_block_keeps_its_message(self, tmp_path, monkeypatch):
        self._project(tmp_path)
        monkeypatch.chdir(tmp_path)
        out = on_grep_guard(
            tool_name="terminal", args={"command": "grep -n alpha mod.py"}
        )
        assert out and "terminal | grep" in out["message"]

    def test_unknown_path_still_blocks_without_payload(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        out = on_grep_guard(tool_name="terminal", args={"command": "cat fehlt.py"})
        assert out and out["action"] == "block"
        assert "code_overview(" in out["message"] or "code_search op=" in out["message"]

    def test_payload_drops_error_bodies(self, tmp_path, monkeypatch):
        """Fehlt tree-sitter, darf der Guard keine Fehlermeldung als Ersatz zeigen."""
        from code_intel import hooks

        self._project(tmp_path)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(
            hooks, "_replacement_payload", hooks._replacement_payload
        )
        out = on_grep_guard(tool_name="terminal", args={"command": "cat mod.py"})
        assert out and out["action"] == "block"
        assert "Tree-sitter not available" not in out["message"]
