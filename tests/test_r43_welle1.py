"""Regressionstests der Fixwelle 1 aus Bughunt-Runde 43 (0.6.115).

Themen: gemeinsames Syntax-Gate (``_write_gate``), Platzhalter-Guard mit Form,
``include_decorators``, BOM-Insertion, rename-Modulnamen, explain-FIFO.
Bericht: ``references/bughunt-runde43.md``.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from code_intel._write_gate import syntax_problem
from code_intel.tools.pattern import _rewrite_placeholder_problem


# ── R43-P2-11: gemeinsames Gate ────────────────────────────────────────────


def test_r43_gate_python_rejects_uncompilable():
    """``return`` im Klassenrumpf ist grammatisch erlaubt, aber nicht kompilierbar."""
    assert syntax_problem(b"class A:\n    return 42\n", "a.py") is not None


def test_r43_gate_python_accepts_valid():
    assert syntax_problem(b"def f():\n    return 1\n", "a.py") is None


def test_r43_gate_unknown_language_does_not_block():
    """Ohne Parser wird bewusst nicht blockiert."""
    assert syntax_problem(b"\x00nicht parsebar", "datei.unbekannt") is None


def test_r43_gate_typescript_error():
    assert syntax_problem(b"function f( {", "a.ts") is not None


# ── R43-P1-01: Platzhalter-Guard kennt die Form ────────────────────────────


def test_r43_placeholder_multi_in_pattern_single_in_rewrite():
    """``$$$BODY`` im Pattern darf nicht als ``$BODY`` im Rewrite durchgehen."""
    problem = _rewrite_placeholder_problem(
        "def $NAME($$$ARGS): $$$BODY", "def $NAME(x): $BODY"
    )
    assert problem is not None
    assert "Mehrfach-Capture" in problem


def test_r43_placeholder_single_still_allowed():
    assert _rewrite_placeholder_problem("foo($A)", "bar($A)") is None


# ── R43-P2-11: code_refactor schreibt keinen kaputten Code ─────────────────


def test_r43_refactor_gate_refuses_broken_rewrite(tmp_path):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    target = tmp_path / "alpha.py"
    original = "def alpha(x):\n    return x + 1\n"
    target.write_text(original, encoding="utf-8")

    out = json.loads(
        code_refactor_tool(
            path=str(target), pattern="return $A", rewrite="return $A +", dry_run=False
        )
    )
    assert out["status"] == "error"
    assert "would not parse" in out["error"]
    assert target.read_text(encoding="utf-8") == original


def test_r43_refactor_valid_rewrite_still_writes(tmp_path):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    target = tmp_path / "beta.py"
    target.write_text("def beta(x):\n    return x\n", encoding="utf-8")

    out = json.loads(
        code_refactor_tool(
            path=str(target), pattern="return $A", rewrite="return int($A)", dry_run=False
        )
    )
    assert out["status"] == "ok"
    assert "return int(x)" in target.read_text(encoding="utf-8")


# ── R43-P2-11: code_migration ──────────────────────────────────────────────


def test_r43_migration_gate_skips_broken_files(tmp_path):
    from code_intel.tools.migration import code_migration_tool

    for name in ("m0.py", "m1.py"):
        (tmp_path / name).write_text("def f():\n    return 1\n", encoding="utf-8")

    out = json.loads(
        code_migration_tool(
            path=str(tmp_path),
            rules=[{"name": "brk", "pattern": "return $A", "rewrite": "return $A +"}],
            dry_run=False,
        )
    )
    assert out["status"] != "ok"
    assert out.get("file_errors") or out.get("total_files_changed") == 0
    for name in ("m0.py", "m1.py"):
        assert (tmp_path / name).read_text(encoding="utf-8").endswith("return 1\n")


# ── R43-P2-11: code_batch_refactor ─────────────────────────────────────────


def test_r43_batch_gate_restores_broken_files(tmp_path):
    from code_intel.tools.batch import code_batch_refactor_tool

    original = "def alpha(x):\n    return x + 1\n"
    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text(original, encoding="utf-8")

    raw = code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="return $A",
        rewrite="return $A +",
        file_glob="*.py",
        dry_run=False,
    )
    out = json.loads(raw)
    assert out["status"] == "partial"
    assert out["files_restored"] >= 1
    assert out["parse_errors"]
    for name in ("a.py", "b.py"):
        assert (tmp_path / name).read_text(encoding="utf-8") == original


# ── R43-P2-A5: include_decorators ──────────────────────────────────────────


def test_r43_decorators_kept_without_decorator_in_new_body(tmp_path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "svc.py"
    target.write_text(
        "class Service:\n    @property\n    def label(self):\n        return 'a'\n",
        encoding="utf-8",
    )
    for flag in (True, False):
        out = json.loads(
            code_replace_body_tool(
                path=str(target),
                symbol="label",
                new_body="def label(self):\n    return 'b'\n",
                dry_run=False,
                include_decorators=flag,
            )
        )
        assert out["status"] == "ok", out
        assert "@property" in target.read_text(encoding="utf-8")


def test_r43_decorators_replaced_when_new_body_has_one(tmp_path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "svc2.py"
    target.write_text(
        "class Service:\n    @property\n    def label(self):\n        return 'a'\n",
        encoding="utf-8",
    )
    out = json.loads(
        code_replace_body_tool(
            path=str(target),
            symbol="label",
            new_body="@staticmethod\ndef label(self):\n    return 'b'\n",
            dry_run=False,
            include_decorators=True,
        )
    )
    assert out["status"] == "ok", out
    text = target.read_text(encoding="utf-8")
    assert "@staticmethod" in text
    assert "@property" not in text


# ── R43-P2-A6: insert_before auf BOM-Datei ─────────────────────────────────


def test_r43_bom_insert_before_first_symbol(tmp_path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "bom.py"
    target.write_bytes(b"\xef\xbb\xbfdef alpha():\n    return 1\n\n\ndef beta():\n    return 2\n")

    out = json.loads(
        code_insert_before_tool(
            path=str(target), symbol="alpha", code="def gamma():\n    return 3\n", dry_run=False
        )
    )
    assert out["status"] == "ok", out
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\xef\xbb\xbf") == 1
    text = raw.decode("utf-8-sig")
    assert text.index("def gamma") < text.index("def alpha")
    compile(text, str(target), "exec")


# ── R43-P2-A7: Modulname im Import ist keine Symbolreferenz ────────────────


def test_r43_rename_module_import_is_not_a_reference():
    from code_intel.lsp.tools_handler import _module_only_reference

    assert _module_only_reference("from alpha import Service", "alpha") is True
    assert _module_only_reference("import alpha", "alpha") is True
    assert _module_only_reference("from alpha import alpha", "alpha") is False
    assert _module_only_reference("x = alpha(1)", "alpha") is False
    assert _module_only_reference("def alpha():", "alpha") is False


# ── R43-P1-02: explain darf auf FIFO nicht haengen ─────────────────────────


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="mkfifo fehlt")
def test_r43_fifo_explain_returns_instead_of_hanging(tmp_path):
    fifo = tmp_path / "pipe.py"
    os.mkfifo(fifo)
    code = (
        "import sys\n"
        "from code_intel.tools.explain_extractor import code_explain_tool\n"
        "print(code_explain_tool(path=sys.argv[1], line=1))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code, str(fifo)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1].parent)},
    )
    assert proc.returncode == 0, proc.stderr[-400:]
    assert "Cannot read" in proc.stdout
    # Die Meldung selbst nennt den Grund; im Panel ist sie umbrochen.
    assert "regular" in proc.stdout.replace("\n", " ")
