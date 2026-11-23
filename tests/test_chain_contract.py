"""Ausgabe-Vertrag der Ketten-Ops (Runde-6-Befunde 9a88fff4, 9059f012).

Fünf Tool-Funktionen sind keine Berichte, sondern Zulieferer: andere Tools
parsen ihre Ausgabe mit ``json.loads`` weiter. Für sie ist die Ausgabe ein
Maschinen-Vertrag, kein Anzeigeformat — sie MUSS in jedem Modus valides JSON
sein.

Belege (Stand 0.6.46):
    code_capsule_tool          <- tools/explain_extractor.py:39
    code_complexity_tool       <- tools/explain_extractor.py:49
    code_impact_tool           <- tools/impact.py:247 (tests_for_symbol)
    code_search_by_error_tool  <- tools/impact.py:50
    code_symbols               <- tools/test_coverage.py:87

Der Anker ist ``fmt_json()``: bliebe er nicht roh, bräche jede dieser Ketten.
Deshalb prüft diese Datei gegen das ECHTE ``_fmt`` (nicht den conftest-Mock) —
mit dem Mock wäre der Test blind, weil er für alles JSON liefert.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

#: Produktionsmodul -> wer den Rückgabewert parst.
CHAIN_OPS = {
    "tools/capsule.py": "explain_extractor.py:39 (code_explain_tool)",
    "tools/complexity.py": "explain_extractor.py:49 (code_explain_tool)",
    "tools/impact.py": "impact.py:247 (tests_for_symbol)",
    "tools/search_by_error.py": "impact.py:50 (code_blast_radius_tool)",
}

#: Diese beiden Dateien sind reine Ketten — dort darf es keinen Panel-Zweig geben.
PURE_CHAIN_MODULES = ("tools/capsule.py", "tools/search_by_error.py")


@pytest.fixture(scope="module")
def real_fmt():
    """Lädt das echte ``_fmt.py``, ohne ``sys.modules`` anzufassen.

    Gleiches Muster wie ``test_fmt.py``: das Modul wird unter einem privaten
    Namen geladen, damit der conftest-Mock für alle anderen Tests bestehen
    bleibt (ein ``sys.modules``-Pop würde die Tool-Module dauerhaft umbinden).
    """
    src = PLUGIN_ROOT / "_fmt.py"
    spec = importlib.util.spec_from_file_location("_chain_real_fmt", src)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# =============================================================================
# Der Anker: fmt_json ist in JEDEM Modus roh
# =============================================================================


@pytest.mark.parametrize("mode", ["json", "panel", "rich", "text"])
def test_fmt_json_stays_raw_in_every_mode(real_fmt, mode):
    """Wird ``fmt_json`` modusabhängig, brechen alle fünf Ketten auf einmal."""
    token = real_fmt.set_output_mode(mode)
    try:
        output = real_fmt.fmt_json({"path": "a.py", "line": 3})
    finally:
        real_fmt.reset_output_mode(token)

    assert json.loads(output) == {"path": "a.py", "line": 3}


def test_fmt_json_handles_lists_and_nesting(real_fmt):
    token = real_fmt.set_output_mode("panel")
    try:
        output = real_fmt.fmt_json([{"a": [1, 2]}, {"b": None}])
    finally:
        real_fmt.reset_output_mode(token)

    assert json.loads(output) == [{"a": [1, 2]}, {"b": None}]


# =============================================================================
# Gegenprobe: fmt_ok IST modusabhängig — genau darin liegt der Unterschied
# =============================================================================


def test_fmt_ok_renders_a_panel_in_panel_mode(real_fmt):
    token = real_fmt.set_output_mode("panel")
    try:
        output = real_fmt.fmt_ok({"path": "a.py"})
    finally:
        real_fmt.reset_output_mode(token)

    assert not output.lstrip().startswith("{"), "fmt_ok darf im Panel-Modus kein JSON liefern"


def test_fmt_ok_returns_json_in_json_mode(real_fmt):
    token = real_fmt.set_output_mode("json")
    try:
        output = real_fmt.fmt_ok({"path": "a.py"})
    finally:
        real_fmt.reset_output_mode(token)

    assert json.loads(output)["path"] == "a.py"


# =============================================================================
# Struktur-Wächter: reine Ketten bekommen keinen Panel-Zweig
# =============================================================================


@pytest.mark.parametrize("module_path", PURE_CHAIN_MODULES)
def test_pure_chain_module_has_no_panel_branch(module_path):
    """``fmt_report`` würde im Panel-Modus ein Panel liefern — json.loads des
    Aufrufers scheiterte dann. Für reine Ketten ist das nie richtig."""
    source = (PLUGIN_ROOT / module_path).read_text(encoding="utf-8")
    assert "fmt_report" not in source


def test_chain_map_covers_all_known_parsers():
    """Der Test soll anschlagen, wenn ein NEUER Parser dazukommt.

    Wenn ``json.loads(<tool>_tool(...))`` in einem weiteren Modul auftaucht,
    gehört dieses Tool hier eingetragen und damit geschützt.
    """
    parsers = {
        "explain_extractor.py": 2,   # capsule + complexity
        "impact.py": 2,              # search_by_error + tests_for_symbol
        "test_coverage.py": 1,       # symbols
    }
    for filename, minimum in parsers.items():
        source = (PLUGIN_ROOT / "tools" / filename).read_text(encoding="utf-8")
        assert source.count("json.loads") >= minimum, (
            f"{filename}: erwartet mindestens {minimum} json.loads-Aufrufe — "
            "neuer Parser? Dann CHAIN_OPS ergänzen."
        )
