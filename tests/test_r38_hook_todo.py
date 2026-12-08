"""R38-C — die Marker-Warnung des Pre-Commit-Hooks trifft nur Quellcode.

Vorher scannte `check_todo_fixme` jede gestagte Datei ohne Wortgrenzen; ein
Changelog, das ueber den Marker-Finder berichtet, warnte bei jedem Doku-Commit.

Die Marker-Strings sind hier absichtlich zusammengesetzt ("TO" "DO"): eine
Testdatei, die die Regel prueft, soll selbst keine Marker im Quelltext tragen —
sonst warnt der Hook bei jedem Commit dieser Datei.
"""
from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "scripts" / "pre-commit-hook"

_MARKERS = ("TO" "DO", "FIX" "ME", "HA" "CK", "X" "XX")


def _load_hook():
    if not HOOK.exists():  # pragma: no cover
        pytest.skip("pre-commit-hook nicht vorhanden")
    loader = SourceFileLoader("pre_commit_hook_r38", str(HOOK))
    spec = importlib.util.spec_from_loader("pre_commit_hook_r38", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture
def hook(tmp_path, monkeypatch):
    mod = _load_hook()
    monkeypatch.setattr(mod, "REPO_ROOT", str(tmp_path))
    return mod


def test_changelog_quote_does_not_warn(hook, tmp_path):
    quote = "/".join(_MARKERS)
    (tmp_path / "CHANGELOG.md").write_text(
        quote + " und `_TODO_PATTERNS` und TODOs\n", encoding="utf-8"
    )
    assert hook.check_todo_fixme(["CHANGELOG.md"]) is True


def test_code_marker_warns(hook, tmp_path):
    (tmp_path / "mod.py").write_text(f"x = 1  # {_MARKERS[0]}: spaeter\n", encoding="utf-8")
    assert hook.check_todo_fixme(["mod.py"]) is False


def test_word_boundaries_skip_identifiers(hook, tmp_path):
    (tmp_path / "ids.py").write_text("_TODO_PATTERNS = ()\nHACKER = 1\nTODOs = 2\n", encoding="utf-8")
    assert hook.check_todo_fixme(["ids.py"]) is True


def test_typescript_is_scanned(hook, tmp_path):
    (tmp_path / "a.ts").write_text(f"// {_MARKERS[1]}: hier\n", encoding="utf-8")
    assert hook.check_todo_fixme(["a.ts"]) is False
