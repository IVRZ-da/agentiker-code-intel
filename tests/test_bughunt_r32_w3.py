"""Regressionstests der Bughunt-Runde 32, Welle 3 (Grenzen).

C1 (FIFO blockiert nicht mehr), C2 (complexity-Kappung sichtbar),
C9 (metrics mit Zeitdeckel und ehrlichem scan_truncated).
"""

from __future__ import annotations

import json
import os

from code_intel._limits import is_too_large
from code_intel.tools import metrics as metrics_mod
from code_intel.tools.complexity import code_complexity_tool
from code_intel.tools.symbols import code_symbols_tool


def test_r32_w3_c1_fifo_is_rejected_before_read(tmp_path):
    """R32-C1: eine FIFO gilt als nicht lesbar, statt read_bytes zu blockieren."""
    fifo = tmp_path / "pipe.py"
    os.mkfifo(fifo)

    assert is_too_large(fifo) is True

    # R45-C-02: eine nicht-regulaere Datei wird jetzt als Fehler gemeldet, statt
    # als leere Symbol-Liste zurueckzukommen — der Grund ist damit sichtbar.
    out = json.loads(code_symbols_tool(str(fifo)))
    assert out["status"] == "error"
    assert "Cannot read" in out.get("error", "")
    assert "not_regular" in out.get("error", "")

    fifo.unlink()


def test_r32_w3_c1_regular_file_still_fine(tmp_path):
    """R32-C1 (Gegenfall): regulaere Dateien bleiben lesbar."""
    f = tmp_path / "a.py"
    f.write_text("x = 1\n", encoding="utf-8")

    assert is_too_large(f) is False


def test_r32_w3_c2_complexity_reports_truncation(tmp_path):
    """R32-C2: die Kappung auf 50 Hotspots wird ausgewiesen."""
    for i in range(60):
        (tmp_path / f"m{i}.py").write_text(
            f"def f{i}(x):\n    if x:\n        return 1\n    return 2\n", encoding="utf-8"
        )

    out = json.loads(code_complexity_tool(str(tmp_path), directory=True))

    assert out["total_functions"] >= 60
    assert out["returned"] == 50
    assert out["truncated"]["dropped"] >= 10
    assert out["truncated"]["of"] == out["total_functions"]


def test_r32_w3_c9_metrics_time_budget_is_reported(tmp_path, monkeypatch):
    """R32-C9: ein abgelaufenes Budget steht im Payload, nicht nur im Log."""
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    class _FakeTime:
        def __init__(self):
            self.calls = 0

        def monotonic(self):
            self.calls += 1
            return 0.0 if self.calls <= 1 else 10_000.0

    monkeypatch.setattr(metrics_mod, "time", _FakeTime(), raising=False)

    out = json.loads(metrics_mod.code_metrics_tool(str(tmp_path)))

    assert out.get("scan_truncated") is True
    assert out["scan_reason"] == "time_budget"
