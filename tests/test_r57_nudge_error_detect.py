"""R57-07: Nudge-Filter erkennt Fehlschlaege an der Meldung am Anfang.

Vorher galt ein read_file/patch als fehlgeschlagen, sobald ``error`` oder
``not found`` irgendwo in den ersten 300 Zeichen des Ergebnisses stand —
ein erfolgreicher Read von Code mit ``error = ...`` zaehlte damit nie.
"""

from __future__ import annotations

import importlib

import pytest


def _hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean():
    _hooks().reset_nudge_state()
    yield
    _hooks().reset_nudge_state()


def test_read_mit_error_im_inhalt_zaehlt(tmp_path):
    hooks = _hooks()
    f = tmp_path / "mod.py"
    f.write_text("error = compute()\n", encoding="utf-8")
    for _ in range(3):
        hooks.on_nudge_post_tool_call(
            tool_name="read_file", args={"path": str(f)},
            result="1|error = compute()\n2|return error", session_id="s-inhalt",
        )
    state = hooks._NUDGE_STATE.get("s-inhalt") or {}
    assert state.get("pending"), state
    assert "mod.py" in state.get("pending", "")


@pytest.mark.parametrize(
    "fehler",
    [
        "Error: no such file",
        "File not found: x.py",
        "Path not found: x.py",
        "Permission denied: x.py",
        "Could not read file",
    ],
)
def test_fehler_meldungen_zaehlen_nicht(tmp_path, fehler):
    hooks = _hooks()
    # Datei EXISTIERT — sonst traegt allein der os.path.exists-Guard den Test
    # und die Regex-Pruefung waere nicht ausgefuehrt.
    f = tmp_path / "da.py"
    f.write_text("def x():\n    return 1\n", encoding="utf-8")
    for _ in range(4):
        hooks.on_nudge_post_tool_call(
            tool_name="read_file", args={"path": str(f)},
            result=fehler, session_id="s-fehler",
        )
    state = hooks._NUDGE_STATE.get("s-fehler") or {}
    assert not state.get("pending"), state
    assert int(state.get("streak") or 0) == 0
