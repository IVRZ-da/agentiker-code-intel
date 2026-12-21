"""T4 — preset_default=false: T002/C002/C007 nur noch explizit oder ueber 'all'."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]

FLAGGED = {"T002", "C002", "C007"}


def _resolve(name: str) -> list[str]:
    from code_intel.bughunt import bughunt_patterns as bp

    return bp.resolve_preset(name)


def test_flagged_patterns_absent_from_default_presets():
    ts = set(_resolve("typescript-generic"))
    py = set(_resolve("python-backend"))
    medusa = set(_resolve("medusa-backend"))

    assert "T002" not in ts and "C002" not in ts
    assert "C007" not in py
    assert "T002" not in medusa and "C002" not in medusa
    # Signal-Patterns bleiben drin (nicht ueber den Kamm geschert).
    assert "S002" in ts and "S020" in ts
    assert "S001" in py
    assert "C009" in py and "C007" not in py


def test_all_still_returns_full_catalogue():
    ids = _resolve("all")
    assert FLAGGED <= set(ids)
    assert len(ids) == len(set(ids))


def test_explicit_selection_still_works():
    from code_intel.bughunt import bughunt_core as core

    core.init_patterns()
    assert core.get_pattern("T002") is not None
    assert core.get_pattern("C002") is not None
    assert core.get_pattern("C007") is not None


def test_category_expansion_keeps_patterns():
    """patterns=['typescript'] ist eine explizite Wahl und liefert T002 weiter."""
    from code_intel.bughunt import bughunt_core as core
    from code_intel.bughunt.tools import scan as scan_tools

    core.init_patterns()
    resolved, *_ = scan_tools._resolve_scan_patterns(
        ["typescript"], "", [], core, scan_path=str(PLUGIN_ROOT))
    ids = {p.pattern_id if hasattr(p, "pattern_id") else p.get("pattern_id") for p in resolved}
    assert "T002" in ids


def test_pattern_data_flags_are_exactly_the_noisy_three():
    data = json.loads((PLUGIN_ROOT / "bughunt/data/patterns_data.json").read_text(encoding="utf-8"))
    flagged = {
        p["pattern_id"] for group in data["patterns"].values() for p in group
        if p.get("preset_default") is False
    }
    assert flagged == FLAGGED


def test_lint_accepts_flags():
    result = subprocess.run(
        [sys.executable, str(PLUGIN_ROOT / "scripts/lint_patterns.py"), "--json"],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout[-2000:]
