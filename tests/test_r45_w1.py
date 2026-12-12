"""Regressionstests Runde 45, Welle 1 — R45-B-01 und R45-C-02.

Beide Befunde sitzen an Lesestellen, die ``file_problem`` nicht riefen:
``code_impact`` (FIFO im Suchbaum blockiert unbegrenzt) und
``code_capsule``/``code_symbols`` (chmod 000 -> unbehandelter PermissionError).
Zusaetzlich prueft ``test_file_problem_*`` die neue Rechteprobe im Helfer.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Iterator

import pytest

import code_intel
from code_intel._limits import file_problem


def _write(path: Path, text: str) -> Path:
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


@pytest.fixture()
def locked(tmp_path: Path) -> Iterator[Path]:
    target = _write(tmp_path / "locked.py", "def used_func():\n    return 1\n")
    target.chmod(0o000)
    yield target
    target.chmod(0o644)


@pytest.mark.skipif(os.geteuid() == 0, reason="root darf trotzdem lesen")
def test_file_problem_detects_missing_read_permission(locked: Path):
    # ohne die Rechteprobe kam hier None zurueck und der Leser warf PermissionError
    assert file_problem(locked) == "unreadable"


def test_file_problem_still_sees_fifo_as_not_regular(tmp_path: Path):
    fifo = tmp_path / "fifo.py"
    os.mkfifo(fifo)
    assert file_problem(fifo) == "not_regular"


@pytest.mark.skipif(os.geteuid() == 0, reason="root darf trotzdem lesen")
def test_capsule_reports_unreadable_instead_of_raising(locked: Path):
    from code_intel.tools.capsule import code_capsule_tool

    out = code_capsule_tool(str(locked), line=1)
    assert isinstance(out, str)
    assert "Cannot read" in out
    assert "unreadable" in out


@pytest.mark.skipif(os.geteuid() == 0, reason="root darf trotzdem lesen")
def test_symbols_reports_unreadable_instead_of_raising(locked: Path):
    from code_intel.tools.symbols import code_symbols_tool

    out = code_symbols_tool(str(locked), pattern="used_func")
    assert isinstance(out, str)
    assert "Cannot read" in out
    assert "unreadable" in out


def test_capsule_extract_doc_survives_unreadable_file(locked: Path):
    from code_intel.tools.capsule import _capsule_extract_doc

    # darf nicht werfen; der Doc-Pfad ist ein Bonus, kein Pflichtfeld
    assert _capsule_extract_doc(locked, None, 1) == ""


FIFO_PROBE = r"""
import json, sys
from code_intel.tools.impact import code_impact_tool
out = code_impact_tool(path=sys.argv[1], symbol="target")
print(out[:200])
"""


def test_impact_does_not_hang_on_fifo(tmp_path: Path):
    """Ohne den Guard blockiert der Op am read_text der FIFO (R45-B-01).

    Der Aufruf laeuft in einem eigenen Prozess: eine blockierende FIFO wuerde
    die Testsuite (und im Betrieb die Gateway-Session) einfrieren.
    """
    tree = tmp_path / "tree"
    tree.mkdir()
    _write(tree / "a.py", "def target():\n    return 1\n\n\ndef caller():\n    return target()\n")
    os.mkfifo(tree / "fifo.py")
    # Der Kindprozess bekommt genau das Elternverzeichnis des GERADE importierten
    # Pakets — im Arbeitsbaum wie in der Worktree-Gegenprobe.
    pkg_parent = str(Path(str(code_intel.__file__)).resolve().parent.parent)
    env = {**os.environ,
           "PYTHONPATH": os.pathsep.join(
               [pkg_parent] + [p for p in [os.environ.get("PYTHONPATH")] if p])}
    try:
        proc = subprocess.run(
            [sys.executable, "-c", FIFO_PROBE, str(tree)],
            capture_output=True, text=True, timeout=25, cwd=pkg_parent, env=env,
        )
    except subprocess.TimeoutExpired:  # pragma: no cover - nur ohne Fix
        pytest.fail("code_impact blockiert an der FIFO (R45-B-01 zurueck)")
    assert proc.returncode == 0, proc.stderr[-500:]
    # Die Probe kuerzt die Ausgabe auf 200 Zeichen; nur Anfang und Erfolg pruefen.
    assert proc.stdout.strip().startswith("{"), proc.stdout[:200]
