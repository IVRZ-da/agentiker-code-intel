"""Regressionstests Fixwelle 2 aus Bughunt-Runde 44 (0.6.120).

Thema R44-10: das Syntax-Gate prueft nur das Ergebnis. In einer Datei, die
**vor** dem Edit schon nicht parste, wird dadurch jeder unschuldige Rewrite mit
„The rewrite would have produced broken code" abgelehnt — der Reparaturpfad ist
genau dort zu. ``syntax_problem(..., original=...)`` ueberspringt das Gate, wenn
das Original schon fehlerhaft war; der Batch meldet das als ``pre_existing``.
Bericht: ``references/bughunt-runde44.md`` (R44-B5).
"""

import json

import pytest

from code_intel._write_gate import syntax_problem
from code_intel.tools.batch import code_batch_refactor_tool
from code_intel.tools.refactor_extractor import code_refactor_tool

GOOD = b"def f(x):\n    return x + 1\n"
BROKEN = b"def f(x)\n    return x + 1\n"


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


@pytest.fixture()
def no_ast_grep(monkeypatch, tmp_path):
    """Ohne ast-grep auf PATH laeuft der Text-Fallback (der reale Fall)."""
    empty = tmp_path / "_empty_path"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(empty))


# ── Gate selbst ────────────────────────────────────────────────────────────


def test_r44_w4_gate_skips_when_original_broken():
    assert syntax_problem(BROKEN, "x.py", original=BROKEN) is None


def test_r44_w4_gate_blocks_when_original_was_fine():
    assert syntax_problem(BROKEN, "x.py", original=GOOD) is not None


def test_r44_w4_gate_without_original_keeps_behaviour():
    assert syntax_problem(BROKEN, "x.py") is not None


def test_r44_w4_gate_passes_good_result_on_broken_original():
    assert syntax_problem(GOOD, "x.py", original=BROKEN) is None


# ── refactor ───────────────────────────────────────────────────────────────


def test_r44_w4_refactor_works_in_broken_file(tmp_path):
    """Der Rewrite ist unschuldig — die Datei war es vorher."""
    p = tmp_path / "broken.py"
    p.write_bytes(BROKEN)
    data = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A + 2",
        language="python", dry_run=False,
    ))
    # R45-B-02: der Reparaturpfad bleibt offen (Apply lief), aber der Vorbehalt
    # steht jetzt im Payload — vorher war die Antwort ein glattes `ok`.
    assert data.get("status") in ("ok", "partial"), data
    assert "gate_skipped" in data, data
    # Der Apply lief durch (vorher: "Refused, result would not parse").
    assert " + 2" in p.read_text(encoding="utf-8")


def test_r44_w4_refactor_still_blocks_broken_rewrite_in_good_file(tmp_path):
    p = tmp_path / "good.py"
    p.write_bytes(GOOD)
    data = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return (($A)",
        language="python", dry_run=False,
    ))
    assert data.get("status") == "error", data
    assert "would not parse" in json.dumps(data)[:400] or "would have produced" in json.dumps(data)
    assert p.read_bytes() == GOOD


# ── batch: pre_existing statt Rollback ─────────────────────────────────────


def test_r44_w4_batch_marks_pre_existing_separately(tmp_path, no_ast_grep):
    d = tmp_path / "src"
    d.mkdir()
    good = d / "a.py"
    good.write_bytes(GOOD)
    bad = d / "b.py"
    bad.write_bytes(BROKEN)

    data = _payload(code_batch_refactor_tool(
        path=str(d), pattern=r"return (\w+)", rewrite=r"return ((\1)", dry_run=False,
    ))
    assert data["status"] == "partial", json.dumps(data, ensure_ascii=False)
    assert data["files_restored"] == 1, data
    assert data["files_pre_existing"] == 1, data
    # Das gesunde File ist zurueckgenommen, das vorher kaputte nicht.
    assert good.read_bytes() == GOOD
    assert "pre_existing" in data["error"]
