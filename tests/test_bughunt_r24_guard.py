"""R24-02/05: Guard — while-read-Bypass und Heredoc-Fehlblockade."""

from __future__ import annotations

import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))

from code_intel.hooks import classify_terminal_command as cls  # noqa: E402


class TestWhileReadBypass:
    """R24-02: die Schleife liest die Datei, ohne ein Lese-Kommando zu nennen."""

    @pytest.mark.parametrize("cmd", [
        "while read l; do echo $l; done < src/app.py",
        "while IFS= read -r line; do echo $line; done < src/main.ts",
        "for f in x; do echo $f; done < hooks.py",
        "wc -l < src/app.go",
    ])
    def test_block(self, cmd):
        assert cls(cmd) == "block", cmd

    @pytest.mark.parametrize("cmd", [
        "while read l; do echo $l; done < /tmp/notes.txt",
        "sort < /var/log/syslog",
        "cat src/app.py > /dev/null",
    ])
    def test_allow(self, cmd):
        assert cls(cmd) == "allow", cmd


class TestHeredocText:
    """R24-05: der Heredoc-Koerper ist Text, kein Shell-Kommando."""

    def test_heredoc_mit_dateinamen_ist_erlaubt(self):
        cmd = "cat <<'EOF' > /tmp/notes.txt\ncat src/app.py\nEOF"
        assert cls(cmd) == "allow"

    def test_heredoc_ohne_quotes(self):
        cmd = "cat <<EOF > /tmp/n.md\nhead -3 src/main.ts\nEOF"
        assert cls(cmd) == "allow"

    def test_echtes_lesen_bleibt_blockiert(self):
        assert cls("cat <<EOF > /tmp/n.md\nEOF\ncat src/app.py") == "block"
