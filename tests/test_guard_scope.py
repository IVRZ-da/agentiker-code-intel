"""0.6.154: terminal-Guard blockt nur noch, was code_* ersetzen kann.

Gemessen (30 d, 1.411 Blocks): 518/586 Lese-Blocks sind Zeilenbereiche
(``sed -n 'a,bp'`` 231, ``head -N`` 135, ``tail -N`` 152) — genau
``read_file(offset, limit)``, das der read_file-Guard immer erlaubt; und
566/775 grep-Blocks sind Regex-/Selektionsabfragen, die
``code_search op=search`` nicht liefert (Substring-Suche: ``"def run"`` und
``"def foo|return"`` liefern 0 Treffer). Der Guard blockt deshalb nur noch
plain-Bezeichner-greps (wie der search_files-Guard) und Ganzdatei-Reads.
"""

from __future__ import annotations

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel.hooks import classify_terminal_command as c  # noqa: E402


class TestGrepScope:
    @pytest.mark.parametrize("command", [
        "grep -n foo src/app.py",
        "grep -rn foo .",
        "grep -n -i foo src/app.py",
        "grep -n -w foo src/app.py",
        "grep -n -A2 foo src/app.py",
        "grep --include=*.py -rn foo .",
        "rg -n foo src/",
        "grep -rn foo . | head -20",
        # t12: Mehrfach-grep im selben Verbund — erster grep ist plain-ident
        "grep -rn foo . | grep -v test",
    ])
    def test_plain_ident_grep_blockt(self, command):
        assert c(command) == "block", command

    @pytest.mark.parametrize("command", [
        # Regex / Text mit Leerzeichen: code_search search findet das nicht.
        "grep -E 'def foo' src/app.py",
        "grep -n 'def foo|return' src/app.py",
        "grep -n 'def run' src/app.py",
        # Selektions-/Ausgabe-Flags
        "grep -v foo src/app.py",
        "grep -c foo src/app.py",
        "grep -l foo src/app.py",
        "grep -L foo src/app.py",
        "grep -o foo src/app.py",
        "grep -q foo src/app.py",
        "grep -f patterns.txt src/app.py",
        "grep --invert-match foo src/app.py",
        # Weiterverarbeitung im selben Verbund (Transformation)
        "grep -rn foo . | sort",
        "grep -rn foo . | awk '{print $1}'",
    ])
    def test_nicht_ersetzbarer_grep_bleibt_frei(self, command):
        assert c(command) == "allow", command


class TestReadScope:
    @pytest.mark.parametrize("command", [
        # Zeilenbereich == read_file(offset, limit)
        "sed -n '1,120p' src/auth/microsoft.ts",
        "sed -n '5p' src/app.py",
        "head -50 app/main.py",
        "head app/main.py",
        "tail -n 20 internal/sync.go",
        "tail -20 build.log",
        "cd /repo && sed -n '1,120p' src/app.ts",
    ])
    def test_zeilenbereich_bleibt_frei(self, command):
        assert c(command) == "allow", command

    @pytest.mark.parametrize("command", [
        "cat src/app.ts",
        "cat ./lib/store.py",
        "sed 1,80p src/app.py",
        "awk '{print $1}' tools/batch.py",
        "nl -ba hooks.py",
        "less src/index.js",
        "cat src/app.py | head -40",
    ])
    def test_ganzdatei_read_blockt(self, command):
        assert c(command) == "block", command

    def test_for_schleife_mit_bereich_bleibt_frei(self):
        assert c("for f in src/*.py; do head -5 $f; done") == "allow"

    def test_for_schleife_mit_cat_blockt(self):
        assert c("for f in src/*.py; do cat $f; done") == "block"
