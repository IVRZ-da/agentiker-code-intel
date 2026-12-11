"""Regressionstests Fixwelle 2 aus Bughunt-Runde 44 (0.6.120).

Thema R44-09: ``\\$`` ist als Vertrag dokumentiert (CHANGELOG 0.6.118: „erzeugt
ein wörtliches Dollar-Zeichen"), wurde aber nicht umgesetzt. ``code_refactor``
schrieb den Backslash mit (``log("\\$HOME")``), ``code_batch_refactor`` starb im
Worker mit ``IndexError: unknown group name``.
Bericht: ``references/bughunt-runde44.md`` (R44-B4).
"""

import json

import pytest

from code_intel.tools.batch import _rewrite_to_python_template, code_batch_refactor_tool
from code_intel.tools.pattern import _ast_grep_rewrite
from code_intel.tools.refactor_extractor import code_refactor_tool


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


@pytest.fixture()
def no_ast_grep(monkeypatch, tmp_path):
    empty = tmp_path / "_empty_path"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(empty))


# ── Bausteine ──────────────────────────────────────────────────────────────


def test_r44_w5_rewrite_keeps_literal_dollar():
    assert _ast_grep_rewrite("", r'log("\$HOME")', {}) == 'log("$HOME")'


def test_r44_w5_rewrite_still_interpolates():
    assert _ast_grep_rewrite("", "return $A + 1", {"A": "x"}) == "return x + 1"


def test_r44_w5_rewrite_mixed():
    out = _ast_grep_rewrite("", r'$A.set_env("\$HOME", $B)', {"A": "cfg", "B": "v"})
    assert out == 'cfg.set_env("$HOME", v)'


def test_r44_w5_python_template_escaped_dollar():
    assert _rewrite_to_python_template(r'log("\$HOME")') == 'log("$HOME")'


def test_r44_w5_python_template_capture_still_works():
    assert _rewrite_to_python_template(r"return \1") == r"return \1"
    assert _rewrite_to_python_template("$A + 1") == r"\g<A> + 1"


# ── End to End ─────────────────────────────────────────────────────────────


def test_r44_w5_refactor_writes_literal_dollar(tmp_path):
    p = tmp_path / "cfg.py"
    p.write_text('log("x")\n', encoding="utf-8")
    data = _payload(code_refactor_tool(
        path=str(p), pattern='log($A)', rewrite=r'log("\$HOME")',
        language="python", dry_run=False,
    ))
    assert data.get("status") == "ok", data
    assert p.read_text(encoding="utf-8").strip() == 'log("$HOME")'


def test_r44_w5_batch_escaped_dollar_no_indexerror(tmp_path, no_ast_grep):
    d = tmp_path / "src"
    d.mkdir()
    p = d / "m.py"
    p.write_text("log(x)\n", encoding="utf-8")
    data = _payload(code_batch_refactor_tool(
        path=str(d), pattern=r"log\((\w+)\)", rewrite=r'log("\$HOME")', dry_run=False,
    ))
    assert data.get("status") == "ok", json.dumps(data, ensure_ascii=False)
    text = p.read_text(encoding="utf-8")
    assert text.strip() == 'log("$HOME")', text
    assert "IndexError" not in json.dumps(data)
