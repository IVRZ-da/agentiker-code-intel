"""Leere Datei und Syntaxfehler ehrlich melden (R8-30).

Zwei Lügen im Overview: eine 0-Byte-Datei meldete ``total_lines: 1``, und
``def f(:`` lieferte ein Symbol ``f`` ohne jeden Hinweis — der Agent hielt
kaputten Code für strukturierten.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel._fmt import set_output_mode  # noqa: E402
from code_intel.tools.overview import code_overview_tool  # noqa: E402
from code_intel.tools.symbols_extractor import code_symbols_tool  # noqa: E402


@pytest.fixture(autouse=True)
def json_out():
    set_output_mode("json")
    yield
    set_output_mode("panel")


def _overview(path, **kw):
    return json.loads(code_overview_tool(str(path), **kw))


def _symbols(path, **kw):
    return json.loads(code_symbols_tool(str(path), _raw=True, **kw))


class TestEmptyFile:
    def test_zero_byte_file_has_zero_lines(self, tmp_path):
        f = tmp_path / "empty.py"
        f.write_bytes(b"")
        assert _overview(f)["total_lines"] == 0

    def test_zero_byte_file_says_it_is_empty(self, tmp_path):
        f = tmp_path / "empty.py"
        f.write_bytes(b"")
        data = _overview(f)
        assert data["symbols"] == []
        assert "empty" in data.get("message", "").lower()

    def test_one_line_without_newline_is_one_line(self, tmp_path):
        f = tmp_path / "one.py"
        f.write_text("x = 1", "utf-8")
        assert _overview(f)["total_lines"] == 1


class TestBrokenSyntax:
    def test_broken_file_is_flagged(self, tmp_path):
        f = tmp_path / "broken.py"
        f.write_text("def f(:\n", "utf-8")
        data = _overview(f)
        assert data.get("syntax_errors") is True
        assert "syntax errors" in data.get("hint", "")

    def test_valid_file_has_no_flag(self, tmp_path):
        f = tmp_path / "ok.py"
        f.write_text("def f():\n    return 1\n", "utf-8")
        data = _overview(f)
        assert "syntax_errors" not in data

    def test_symbols_output_carries_the_flag_too(self, tmp_path):
        f = tmp_path / "broken.py"
        f.write_text("def f(:\n", "utf-8")
        data = _symbols(f)
        assert data.get("syntax_errors") is True
        assert "syntax errors" in data.get("hint", "")
