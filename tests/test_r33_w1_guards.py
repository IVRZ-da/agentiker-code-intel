"""R33-W1: FIFO/Non-Regular-Guards und Handler-Vertraege.

Die FIFO-Faelle laufen als Subprozess: ein blockierender ``open()`` laesst sich
im selben Prozess nicht per Timeout abfangen (R33-C1a).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import PLUGINS_DIR  # noqa: E402 — Root nicht raten

PLUGIN_PARENT = str(PLUGINS_DIR)  # str: _RUNNER formatiert per repr() in eine -c-Zeile

_RUNNER = (
    "import json,sys;sys.path.insert(0,{parent!r});import code_intel\n"
    "from code_intel.namespaces import build_catalog\n"
    "def a(t): code_intel._register_ast_tools(t)\n"
    "def l(t):\n from code_intel.lsp_bridge import register_lsp_tools;register_lsp_tools(t)\n"
    "cat=build_catalog(a,l)\n"
    "name=sys.argv[1];args=json.loads(sys.argv[2])\n"
    "print(cat[name]['handler'](args))\n"
)


def _call(name: str, args: dict, timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", _RUNNER.format(parent=PLUGIN_PARENT), name, json.dumps(args)],
        capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "PYTHONPATH": PLUGIN_PARENT}, cwd="/",
    )


FIFO_CASES = {
    "code_format": {"path": None},
    "code_diagnostics": {"path": None},
    "code_definition": {"path": None, "line": 1, "character": 1},
    "code_hover": {"path": None, "line": 1, "character": 1},
    "code_document_symbols": {"path": None},
    "code_references": {"path": None, "line": 1, "character": 1},
    "code_completion": {"path": None, "line": 1, "character": 1},
    "code_symbols": {"path": None},
    "code_search": {"op": "overview", "path": None},
}


@pytest.mark.parametrize("op", sorted(FIFO_CASES))
def test_fifo_does_not_block(tmp_path, op):
    fifo = tmp_path / "p.py"
    os.mkfifo(fifo)
    args = {k: (str(fifo) if v is None else v) for k, v in FIFO_CASES[op].items()}
    proc = _call(op, args, timeout=15)
    assert proc.returncode == 0, f"{op} endete mit rc={proc.returncode}: {proc.stderr[-300:]}"
    assert "Timeout" not in proc.stderr


def test_read_source_rejects_fifo(tmp_path):
    from code_intel._offsets import read_source

    fifo = tmp_path / "p.py"
    os.mkfifo(fifo)
    with pytest.raises(OSError, match="not a regular file"):
        read_source(fifo)


def test_file_problem_distinguishes_reason(tmp_path):
    from code_intel._limits import MAX_FILE_BYTES, file_problem

    fifo = tmp_path / "p.py"
    os.mkfifo(fifo)
    assert file_problem(fifo) == "not_regular"

    big = tmp_path / "big.py"
    big.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    assert file_problem(big) == "too_large"

    ok = tmp_path / "ok.py"
    ok.write_text("x = 1\n", encoding="utf-8")
    assert file_problem(ok) is None
    assert file_problem(tmp_path / "missing.py") == "unreadable"
