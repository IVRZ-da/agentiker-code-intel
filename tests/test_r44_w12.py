"""Regressionstests Fixwelle 4 aus Bughunt-Runde 44 (0.6.122).

Thema R44-04: der Dry-Run war keine Vorschau des Apply. ``code_refactor``
meldete im Dry-Run ``status ok`` fuer ein Rewrite, das der Apply mit
„Refused, result would not parse" abgelehnt haette — das Gate lief nur beim
Schreiben. Jetzt baut der Dry-Run denselben Kandidaten, prueft ihn und zeigt
ihn (``would_write``/``preview``). Migration prueft Guard und Gate ebenfalls im
Dry-Run; ``safe_delete`` sagt, dass sein Gate erst beim Apply laeuft.
Bericht: ``references/bughunt-runde44.md`` (R44-A3/A4).
"""

import json

import code_intel._fmt as _fmt
from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool
from code_intel.tools.refactor_extractor import code_refactor_tool


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


def _file(tmp_path, text="def f(x):\n    return x + 1\n"):
    p = tmp_path / "m.py"
    p.write_text(text, encoding="utf-8")
    return p


def test_r44_w12_refactor_dry_run_previews_result(tmp_path):
    _fmt.set_output_mode("json")
    p = _file(tmp_path)
    data = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A + 2",
        language="python", dry_run=True,
    ))
    assert data["status"] == "ok", data
    assert data["would_write"] is True, data
    assert " + 2" in data["preview"], data
    assert p.read_text(encoding="utf-8") == "def f(x):\n    return x + 1\n"


def test_r44_w12_refactor_dry_run_reports_gate_refusal(tmp_path):
    _fmt.set_output_mode("json")
    p = _file(tmp_path)
    data = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A +",
        language="python", dry_run=True,
    ))
    # Abgelehnt wird schon vor dem Gate (Platzhalter-Pruefung) oder vom Gate —
    # in beiden Faellen darf der Dry-Run nicht "ok" sagen.
    assert data.get("would_write") is not True, data
    assert "error" in data, data
    assert p.read_text(encoding="utf-8") == "def f(x):\n    return x + 1\n"


def test_r44_w12_refactor_dry_run_and_apply_agree(tmp_path):
    _fmt.set_output_mode("json")
    p = _file(tmp_path)
    dry = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A + 2",
        language="python", dry_run=True,
    ))
    real = _payload(code_refactor_tool(
        path=str(p), pattern="return $A", rewrite="return $A + 2",
        language="python", dry_run=False,
    ))
    assert dry["would_write"] is True, dry
    assert real["status"] == "ok", real
    assert dry["preview"] == p.read_text(encoding="utf-8")


def test_r44_w12_safe_delete_dry_run_names_missing_gate(tmp_path):
    _fmt.set_output_mode("json")
    p = _file(tmp_path, "def a():\n    return 1\n\n\ndef b():\n    return 2\n")
    data = _payload(code_safe_delete_tool(path=str(p), symbol="b", dry_run=True))
    assert data["status"] == "ok", data
    assert data["would_write"] is True, data
    assert "syntax gate" in data["gate"]
