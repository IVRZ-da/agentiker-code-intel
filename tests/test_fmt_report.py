"""fmt_report — modusabhängige Ausgabe für Berichts-Ops (Befund 9059f012).

Vorher riefen zehn Ops hart ``fmt_json()``; der dokumentierte ``format="panel"``
Pfad war damit wirkungslos. ``fmt_report`` liefert im Panel-Modus ein Panel und
im JSON-Modus unverändert das JSON — ohne die Ketten anzufassen.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def real_fmt():
    src = PLUGIN_ROOT / "_fmt.py"
    spec = importlib.util.spec_from_file_location("_report_real_fmt", src)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def panel_mode(real_fmt):
    token = real_fmt.set_output_mode("panel")
    yield real_fmt
    real_fmt.reset_output_mode(token)


@pytest.fixture()
def json_mode(real_fmt):
    token = real_fmt.set_output_mode("json")
    yield real_fmt
    real_fmt.reset_output_mode(token)


# =============================================================================
# JSON-Modus: unverändert maschinenlesbar
# =============================================================================


def test_json_mode_returns_parsable_json(json_mode):
    output = json_mode.fmt_report({"files": 3, "edges": 2})
    assert json.loads(output) == {"files": 3, "edges": 2}


def test_json_mode_keeps_all_items(json_mode):
    """Im JSON-Modus wird nichts gekürzt — nur das Panel fasst zusammen."""
    payload = [{"n": i} for i in range(50)]
    output = json_mode.fmt_report(payload)
    assert len(json.loads(output)) == 50


def test_json_mode_handles_scalars(json_mode):
    assert json.loads(json_mode.fmt_report("nur text")) == "nur text"


# =============================================================================
# Panel-Modus: der Pfad, der vorher wirkungslos war
# =============================================================================


def test_panel_mode_returns_a_panel(panel_mode):
    output = panel_mode.fmt_report({"files": 3, "edges": 2})
    assert not output.lstrip().startswith("{"), "fmt_report muss im Panel-Modus ein Panel liefern"
    assert "Report" in output or "files" in output


def test_panel_mode_uses_the_given_title(panel_mode):
    output = panel_mode.fmt_report({"a": 1}, title="🔗 Abhängigkeiten")
    assert "Abhängigkeiten" in output


def test_panel_mode_summarises_long_lists(panel_mode):
    """Ein Panel mit 50 Zeilen ist unlesbar und teurer als JSON."""
    payload = {"duplicates": [{"a": i} for i in range(50)]}
    output = panel_mode.fmt_report(payload)
    assert "50 Einträge" in output
    assert "format=json" in output


def test_panel_mode_renders_short_lists_completely(panel_mode):
    payload = {"items": [{"name": "a"}, {"name": "b"}]}
    output = panel_mode.fmt_report(payload)
    assert "2 Einträge" not in output


def test_panel_mode_handles_top_level_list(panel_mode):
    output = panel_mode.fmt_report([{"name": "a"}, {"name": "b"}])
    assert not output.lstrip().startswith("{")
    assert "name" in output


def test_panel_mode_handles_empty_list(panel_mode):
    output = panel_mode.fmt_report([])
    assert not output.lstrip().startswith("{")


# =============================================================================
# Gating: das Panel darf nicht versehentlich in den JSON-Modus lecken
# =============================================================================


def test_default_mode_is_panel_and_gets_a_panel(real_fmt):
    """Der ContextVar-Default ist 'panel' — dort MUSS das Panel kommen."""
    assert real_fmt.output_mode() == "panel"
    assert not real_fmt.fmt_report({"a": 1}).lstrip().startswith("{")


def test_fmt_json_is_untouched_by_the_new_function(real_fmt):
    """fmt_report darf fmt_json nicht modusabhängig gemacht haben."""
    token = real_fmt.set_output_mode("panel")
    try:
        assert json.loads(real_fmt.fmt_json({"a": 1})) == {"a": 1}
    finally:
        real_fmt.reset_output_mode(token)
