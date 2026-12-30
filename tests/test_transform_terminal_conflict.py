"""Merge-Konflikt-Anhang (t9): transform_terminal_output bei "<<<<<<<"."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _hooks():
    return importlib.import_module("code_intel.hooks")


CONFLICT_OUTPUT = (
    "Auto-merging app.py\n"
    "CONFLICT (content): Merge conflict in app.py\n"
    "<<<<<<< HEAD\nx = 1\n=======\nx = 2\n>>>>>>> feature\n"
)


def _none(*_a, **_k):
    return None


class TestMergeHint:
    def test_marker_output_gets_hint_line(self, monkeypatch):
        hooks = _hooks()
        monkeypatch.setattr(hooks, "_conflict_count", lambda path: 2)
        out = hooks.on_transform_terminal_output(output=CONFLICT_OUTPUT)
        assert out is not None and out.startswith(CONFLICT_OUTPUT + "\n")
        line = out.splitlines()[-1]
        assert line.startswith("code_intel merge-conflict:")
        assert "1 Datei(en)" in line and "(1 Marker im Output" in line
        assert "finder: 2 Konflikt(e)" in line
        assert "app.py" in line
        assert 'merge_conflict_finder" path="app.py"' in line

    def test_both_modified_path_is_recognised(self, monkeypatch):
        hooks = _hooks()
        monkeypatch.setattr(hooks, "_conflict_count", lambda path: 1)
        out = hooks.on_transform_terminal_output(
            output="both modified: web/ui.ts\n<<<<<<< HEAD\n"
        )
        assert out is not None and "web/ui.ts" in out.splitlines()[-1]

    def test_unknown_path_still_hints(self, monkeypatch):
        hooks = _hooks()
        monkeypatch.setattr(hooks, "_conflict_count", lambda path: _none())
        out = hooks.on_transform_terminal_output(output="<<<<<<< HEAD\na\n=======\nb\n")
        line = out.splitlines()[-1]
        assert "Datei im Output ungenannt" in line
        assert 'path="<datei>"' in line
        assert "finder:" not in line

    def test_count_error_keeps_hint_without_number(self, monkeypatch):
        hooks = _hooks()
        monkeypatch.setattr(hooks, "_conflict_count",
                            lambda path: (_ for _ in ()).throw(RuntimeError("x")))
        out = hooks.on_transform_terminal_output(output=CONFLICT_OUTPUT)
        assert out is not None and "finder:" not in out.splitlines()[-1]

    def test_hint_is_capped(self, monkeypatch):
        hooks = _hooks()
        monkeypatch.setattr(hooks, "_conflict_count", lambda path: None)
        output = CONFLICT_OUTPUT + "x" * 5000
        out = hooks.on_transform_terminal_output(output=output)
        line = out.splitlines()[-1]
        assert len(line) <= hooks._MERGE_CONFLICT_MAX_CHARS


class TestNotTriggered:
    def test_output_without_marker_returns_none(self, monkeypatch):
        hooks = _hooks()
        monkeypatch.setattr(hooks, "_conflict_count", lambda path: 1)
        assert hooks.on_transform_terminal_output(output="alles sauber\n") is None

    def test_non_string_output_returns_none(self):
        assert _hooks().on_transform_terminal_output(output=None) is None
        assert _hooks().on_transform_terminal_output() is None
