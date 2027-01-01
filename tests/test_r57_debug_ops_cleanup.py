"""R57-13: debug_all_ops raeumt seinen Temp-Datenordner debug-ops-bughunt-* auf.

Vorher blieb ``tempfile.mkdtemp(prefix="debug-ops-bughunt-")`` nach jedem Lauf
in /tmp liegen.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "debug_all_ops.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("debug_all_ops_r57", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_temp_datenordner_wird_aufgeraeumt(tmp_path, monkeypatch):
    mod = _load_script()
    created: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def fake_mkdtemp(*args, **kwargs):
        d = real_mkdtemp(dir=str(tmp_path), prefix=kwargs.get("prefix", "x-"))
        created.append(Path(d))
        return d

    monkeypatch.setattr(tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(sys, "argv", [
        "debug_all_ops.py", "--only", "bughunt", "--mode", "namespace",
        "--out", str(tmp_path / "report.json"),
    ])
    mod.main()
    assert created, "mkdtemp wurde nicht aufgerufen"
    assert not created[0].exists(), "Temp-Ordner debug-ops-bughunt-* blieb liegen"
