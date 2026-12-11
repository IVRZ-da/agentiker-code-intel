"""Regressionstests der Fixwelle 1 aus Bughunt-Runde 44 (0.6.119).

Thema R44-03: eine FIFO (oder ein Geraet) blockiert ``open``/``read_bytes`` bis
ein Schreiber kommt. Gemessen in R44: ``_ast_code_lens`` auf einer FIFO lief bis
``timeout`` (rc=124) — in der Live-Session haengt der Turn unbegrenzt. Fuenf
Lese-Stellen bekommen jetzt ``_limits.file_problem()`` vor dem Lesen:
``_import_graph``, ``code_lens``, ``folding_range``, ``document_links``,
``workspace_symbols``. Bericht: ``references/bughunt-runde44.md``.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from code_intel._import_graph import parse_imports_in_file
from code_intel._limits import file_problem
from code_intel.lsp.extra.completion import _ast_code_lens
from code_intel.lsp.extra.tokens import _ast_fallback_document_links
from code_intel.lsp.tools_handler import _wss_ast_fallback


@pytest.fixture()
def fifo(tmp_path):
    p = tmp_path / "pipe.py"
    os.mkfifo(p)
    return p


def _isolated(snippet: str, timeout: int = 25):
    """Frischprozess mit hartem Timeout — ein Haenger darf den Runner nicht killen."""
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return subprocess.run(
        [sys.executable, "-c", snippet],
        capture_output=True, text=True, timeout=timeout, env=env,
    )


def test_r44_w3_file_problem_detects_fifo(fifo):
    assert file_problem(str(fifo)) == "not_regular"


def test_r44_w3_file_problem_passes_regular_file(tmp_path):
    p = tmp_path / "ok.py"
    p.write_text("x = 1\n", encoding="utf-8")
    assert file_problem(str(p)) is None


def test_r44_w3_import_graph_returns_empty_fast(fifo):
    started = time.monotonic()
    assert parse_imports_in_file(str(fifo)) == []
    assert time.monotonic() - started < 2.0


def test_r44_w3_code_lens_no_hang(fifo):
    started = time.monotonic()
    assert _ast_code_lens(fifo, "python") == []
    assert time.monotonic() - started < 2.0


def test_r44_w3_document_links_no_hang(fifo):
    started = time.monotonic()
    assert _ast_fallback_document_links(str(fifo)) == []
    assert time.monotonic() - started < 2.0


def test_r44_w3_workspace_symbols_skips_fifo(fifo, tmp_path):
    data = _wss_ast_fallback("nothing", tmp_path, None, 50, None)
    assert isinstance(data, dict)
    skipped = data.get("skipped") or {}
    assert skipped.get("unreadable", 0) >= 1, data


def test_r44_w3_folding_range_no_hang_isolated(fifo):
    """``_ast_folding_range`` laeuft isoliert — haengt der Guard nicht, killt der Timeout."""
    code = (
        "import os, time\n"
        "from pathlib import Path\n"
        "from code_intel.lsp.extra.completion import _ast_folding_range\n"
        f"p = Path({str(fifo)!r})\n"
        "t = time.monotonic()\n"
        "r = _ast_folding_range(p, 'python')\n"
        "print('RESULT', r, flush=True)\n"
        "print('MS', int((time.monotonic() - t) * 1000), flush=True)\n"
    )
    proc = _isolated(code, timeout=20)
    assert proc.returncode == 0, proc.stderr[-1200:]
    assert "RESULT []" in proc.stdout, proc.stdout
    ms = int(proc.stdout.rsplit("MS", 1)[1].strip())
    assert ms < 2000, f"{ms} ms"


def test_r44_w3_regular_file_still_read(tmp_path):
    """Der Guard darf normale Dateien nicht aussperren."""
    p = tmp_path / "ok.py"
    p.write_text("def f():\n    return 1\n", encoding="utf-8")
    lens = _ast_code_lens(p, "python")
    assert isinstance(lens, list)
