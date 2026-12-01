"""R8-02: Der Text-Fallback von ``code_batch_refactor`` darf ast-grep-Muster
nicht als Python-Regex ausfuehren.

Beleg vor dem Fix: ``re.compile("old_fn()").sub("new_fn()", "x = old_fn();")``
ergibt ``"x = new_fn()();"`` — gemeldet als ``status: ok``. ``$ARG`` wiederum
ist in ``re`` ein Endanker und matcht nie.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

from code_intel.tools import batch


@pytest.fixture()
def projekt(tmp_path):
    (tmp_path / "a.py").write_text("x = old_fn();\n", encoding="utf-8")
    return tmp_path


class TestAstgrepErkennung:
    @pytest.mark.parametrize(
        "muster,erwartet",
        [
            ("$ARG", "$ARG"),
            ("console.log($$ARGS)", "$$ARGS"),
            ("old_fn(${CALL})", "${CALL}"),
            ("f($1)", "$1"),
            ("old_fn()", None),
            (r"def \w+\(\):", None),
            (r"\$ARG", None),
            ("", None),
        ],
    )
    def test_erkennt_metavariablen(self, muster, erwartet):
        assert batch._astgrep_var_in_pattern(muster) == erwartet


class TestKeineKorruption:
    def test_codefragment_wird_woertlich_ersetzt(self, projekt):
        """Der Kernbefund: ``old_fn()`` als Regex haette ``new_fn()()`` erzeugt."""
        results = batch._fallback_apply(str(projekt), "old_fn()", "new_fn()", "*.py")
        assert len(results) == 1
        assert results[0]["new_text"] == "x = new_fn();\n"
        assert "()()" not in results[0]["new_text"]

    def test_dollar_metavariable_wird_nicht_angewandt(self, projekt):
        results = batch._fallback_apply(
            str(projekt), "console.log($ARG)", "print($ARG)", "*.py"
        )
        assert results == []
        assert (projekt / "a.py").read_text(encoding="utf-8") == "x = old_fn();\n"

    def test_reines_regex_laeuft_weiter(self, projekt):
        results = batch._fallback_apply(str(projekt), r"old_fn\(\)", "new_fn()", "*.py")
        assert len(results) == 1
        assert results[0]["new_text"] == "x = new_fn();\n"


class TestFehlerStattStille:
    def test_subprozess_meldet_klaren_fehler(self, projekt):
        results, error = batch._run_fallback_subprocess(
            "apply", str(projekt), "old_fn($ARG)", "*.py", "new_fn($ARG)"
        )
        assert results is None
        assert error and "$ARG" in error
        assert "nichts geaendert" in error

    def test_reines_regex_geht_in_den_subprozess(self, projekt):
        results, error = batch._run_fallback_subprocess(
            "apply", str(projekt), r"old_fn\(\)", "*.py", "new_fn()"
        )
        assert error is None
        assert results and results[0]["count"] == 1
