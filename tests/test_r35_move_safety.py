"""R35-W2/W3: move prueft Namenskollision im Ziel und meldet fehlende Importe.

Vorher: eine zweite Definition desselben Namens im Ziel entstand still
(status ok/success true, die bestehende Implementierung war ueberschrieben),
und ein Import, den nur das verschobene Symbol braucht, blieb in der Quelle
zurueck (Ziel kompiliert, NameError zur Laufzeit).
"""
from __future__ import annotations

import json

from code_intel.tools.ast_edit_tools.move import (
    _missing_imports,
    _module_imports,
    code_move_tool,
)

SRC = '''"""Modul."""

import json
import os.path as osp


def helper(x):
    return x * 2


def dump(obj):
    return json.dumps(obj)


def where():
    return osp.join("a", "b")
'''


def _payload(result):
    return json.loads(result)


# ── Import-Erkennung ──────────────────────────────────────────────────

def test_module_imports_collects_bound_names():
    bound = _module_imports("import json\nimport os.path as osp\nfrom x import a as b, c\n")
    assert bound["json"] == "import json"
    assert bound["osp"] == "import os.path as osp"
    assert bound["b"] == "from x import a as b"
    assert bound["c"] == "from x import c"


def test_module_imports_survives_syntax_error():
    assert _module_imports("def broken(:\n") == {}


def test_missing_imports_reports_only_used_names():
    missing = _missing_imports("import json\nimport os\n", "def dump(o):\n    return json.dumps(o)\n", "", "python")
    assert [entry["name"] for entry in missing] == ["json"]


def test_missing_imports_skips_present_names():
    missing = _missing_imports("import json\n", "def dump(o):\n    return json.dumps(o)\n", "import json\n", "python")
    assert missing == []


def test_missing_imports_is_python_only():
    assert _missing_imports("import json\n", "json.dumps(x)\n", "", "typescript") == []


# ── Kollision ─────────────────────────────────────────────────────────

def test_collision_is_refused(tmp_path):
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    src.write_text("def helper(x):\n    return x * 2\n", encoding="utf-8")
    tgt.write_text("def helper(x):\n    return x + 1\n", encoding="utf-8")

    out = _payload(code_move_tool(str(src), "helper", str(tgt), dry_run=False))
    assert out.get("status") == "error", out
    assert "already defines 'helper'" in out.get("error", ""), out
    # Nichts geschrieben.
    assert "x * 2" in src.read_text(encoding="utf-8")
    assert tgt.read_text(encoding="utf-8").count("def helper") == 1


def test_collision_check_runs_before_dry_run(tmp_path):
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    src.write_text("def helper():\n    return 1\n", encoding="utf-8")
    tgt.write_text("def helper():\n    return 2\n", encoding="utf-8")
    out = _payload(code_move_tool(str(src), "helper", str(tgt)))
    assert out.get("status") == "error", out


# ── Fehlende Importe ──────────────────────────────────────────────────

def test_move_reports_missing_imports(tmp_path):
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    src.write_text(SRC, encoding="utf-8")
    tgt.write_text("def other():\n    return 0\n", encoding="utf-8")

    out = _payload(code_move_tool(str(src), "dump", str(tgt), dry_run=False))
    assert out.get("missing_imports") == [{"name": "json", "import": "import json"}], out
    assert out.get("status") == "partial", out
    assert "json" in out.get("message", ""), out

    # Der Move selbst ist durchgelaufen, die Luecke ist dokumentiert.
    assert "def dump" in tgt.read_text(encoding="utf-8")
    assert "def dump" not in src.read_text(encoding="utf-8")


def test_move_with_clean_imports_stays_ok(tmp_path):
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    src.write_text("def pure(x):\n    return x + 1\n", encoding="utf-8")
    tgt.write_text("def other():\n    return 0\n", encoding="utf-8")
    out = _payload(code_move_tool(str(src), "pure", str(tgt), dry_run=False))
    assert out.get("status") == "ok", out
    assert out.get("missing_imports") == []
