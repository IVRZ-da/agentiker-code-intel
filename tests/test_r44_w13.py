"""Integrationstests auf die Schreibpfade — R44-11 (0.6.122).

R44-11: die 105 Integrationstests deckten keinen der R43-Schreibpfade ab
(`_write_gate.py`, `pattern.py:86-232`, `batch.py:768-1201` = 0 %), 101 von 105
liefen ohne Language-Server. Diese Datei faehrt die Pfade, die tatsaechlich
schreiben, ueber echte Dateien: kein Mock auf das Gate, keine Fake-Quellen.

Regel, die hier geprueft wird: **kein Schreibpfad hinterlaesst unparsebaren
Code** — weder beim Apply noch im Rollback, und der Aufrufer erfaehrt es.
Bericht: `references/bughunt-runde44.md` (R44-B6).
"""

import ast
import json

import code_intel._fmt as _fmt
from code_intel._write_gate import syntax_problem
from code_intel.tools.batch import code_batch_refactor_tool
from code_intel.tools.refactor_extractor import code_refactor_tool


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


def _good(tmp_path, name="m.py"):
    p = tmp_path / name
    p.write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    return p


# ── Gate selbst ────────────────────────────────────────────────────────────


def test_r44_w13_gate_accepts_valid_and_rejects_broken():
    assert syntax_problem(b"def f():\n    return 1\n", "m.py") is None
    assert syntax_problem(b"def f():\n    return 1 +\n", "m.py") is not None


def test_r44_w13_gate_skips_already_broken_original():
    broken = b"def f():\n    return 1 +\n"
    fixed = b"def f():\n    return 1\n"
    assert syntax_problem(fixed, "m.py", original=broken) is None


# ── refactor: Apply schreibt nur Parsebares ────────────────────────────────


def test_r44_w13_refactor_apply_leaves_parseable_file(tmp_path):
    _fmt.set_output_mode("json")
    p = _good(tmp_path)
    data = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A + 2",
        language="python", dry_run=False,
    ))
    assert data["status"] == "ok", data
    ast.parse(p.read_text(encoding="utf-8"))


def test_r44_w13_refactor_apply_refuses_broken_result(tmp_path):
    _fmt.set_output_mode("json")
    p = _good(tmp_path)
    before = p.read_text(encoding="utf-8")
    data = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A +",
        language="python", dry_run=False,
    ))
    assert data.get("status") != "ok" or data.get("error"), data
    assert p.read_text(encoding="utf-8") == before


# ── batch: Fallback + Rollback ─────────────────────────────────────────────


def test_r44_w13_batch_fallback_leaves_no_broken_file(tmp_path, monkeypatch):
    _fmt.set_output_mode("json")
    empty = tmp_path / "_nopath"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    d = tmp_path / "src"
    d.mkdir()
    files = []
    for name in ("a.py", "b.py"):
        p = d / name
        p.write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
        files.append(p)

    data = _payload(code_batch_refactor_tool(
        path=str(d), pattern=r"return (\w+) \+ 1", rewrite=r"return (\1 + 1", dry_run=False,
    ))
    for p in files:
        ast.parse(p.read_text(encoding="utf-8"))
    # Entweder nichts geschrieben oder zurueckgenommen — nie kaputt.
    assert data["status"] in ("ok", "partial", "error"), data
    if data.get("status") == "partial":
        assert data.get("files_restored") or data.get("parse_errors"), data
