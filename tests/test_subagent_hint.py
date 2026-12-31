"""Tests fuer den konkreten code_intel-Hinweis in Subagenten.

Warum: Subagenten bekommen zwar die generische Steering (sieben Dispatcher),
aber keinen Pfad. Gemessen (30 Tage, ``state.db``): 209 Subagenten-Sessions,
15.156 Tool-Calls — davon 3.834 ``read_file`` auf Source-Dateien (mehr als im
Haupt-Agenten) gegen 266 code_*-Calls. Der Block setzt die Pfade aus dem
Auftrag ein, damit der erste Zugriff nicht die ganze Datei liest.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("CODE_INTEL_NAMESPACES", "CODE_INTEL_GREP_GUARD"):
        monkeypatch.delenv(key, raising=False)
    # Diese Tests beschreiben die Dispatcher-/Bridge-Form: seit t2 (2026-12-31)
    # ist der Default die Deferred-Einzeltool-Flaeche, Dispatcher nur per Flag.
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    # Diese Installation laeuft mit tool_search an: der Pfad-Block ist die Bridge-Form
    # (code_search ist deferrt, seit 0.6.141 auch das).
    monkeypatch.setenv("CODE_INTEL_BRIDGE_MODE", "1")


@pytest.fixture
def code_file(tmp_path):
    target = tmp_path / "service.py"
    target.write_text("def run():\n    return 1\n")
    return target


def _call(hooks, message, **extra):
    kwargs = {
        "parent_session_id": "parent-1",
        "is_first_turn": True,
        "user_message": message,
    }
    kwargs.update(extra)
    return hooks.on_pre_llm_call(**kwargs)


def test_first_turn_with_path_gets_concrete_block(hooks, code_file):
    out = _call(hooks, f"Prüfe die Regression in {code_file} und berichte.")

    assert out is not None
    assert '"name":"code_search"' in out
    assert str(code_file) in out


def test_no_path_no_intent_block(hooks):
    out = _call(hooks, "Schreibe einen kurzen Befundbericht.")

    assert out is not None  # die generische Steering bleibt
    assert '"name":"code_search"' not in out


def test_second_turn_gets_no_intent_block(hooks, code_file):
    out = _call(hooks, f"Prüfe {code_file}", is_first_turn=False)

    assert '"name":"code_search"' not in (out or "")


def test_missing_absolute_path_is_dropped(hooks, tmp_path):
    out = _call(hooks, f"Prüfe {tmp_path / 'gibtsnicht.py'}")

    assert '"name":"code_search"' not in (out or "")


def test_relative_path_is_kept(hooks):
    out = _call(hooks, "analysiere src/service.py und nenne die Risiken")

    assert '"name":"code_search"' in (out or "")
    assert "src/service.py" in (out or "")


@pytest.fixture
def project_dir(tmp_path):
    root = tmp_path / "repo"
    src = root / "src"
    src.mkdir(parents=True)
    (src / "main.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    return root


def test_directory_task_gets_project_plan(hooks, project_dir):
    out = _call(hooks, f"Untersuche das Projekt {project_dir} und berichte.")

    assert out is not None
    assert '"name":"code_search"' in out
    assert str(project_dir) in out
    assert "Projektauftrag" in out
    assert 'op":"search"' in out


def test_empty_directory_is_dropped(hooks, tmp_path):
    empty = tmp_path / "leer"
    empty.mkdir()
    out = _call(hooks, f"Untersuche das Projekt {empty} und schreibe einen Bericht.")

    assert '"name":"code_search"' not in (out or "")


def test_missing_directory_is_dropped(hooks, tmp_path):
    out = _call(hooks, f"Untersuche das Projekt {tmp_path / 'gibtsnicht'} und berichte.")

    assert '"name":"code_search"' not in (out or "")


def test_file_reference_wins_over_directory(hooks, project_dir):
    code = project_dir / "src" / "main.py"
    out = _call(hooks, f"Prüfe {code} im Projekt {project_dir}.")

    assert '"name":"code_search"' in (out or "")
    assert str(code) in (out or "")
    assert "## code_intel — Projektauftrag" not in (out or "")


def test_directory_task_only_first_turn(hooks, project_dir):
    out = _call(hooks, f"Untersuche das Projekt {project_dir}.", is_first_turn=False)

    assert '"name":"code_search"' not in (out or "")


def test_directory_in_legacy_mode_gets_no_dispatcher_block(hooks, project_dir, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "0")

    out = _call(hooks, f"Untersuche das Projekt {project_dir} und berichte.")

    assert out is not None
    assert '"name":"code_search"' not in out
    assert "code_symbols(" in out


def test_parent_session_unaffected(hooks, code_file):
    """Regression: der Haupt-Agent behaelt seinen eigenen Intent-Hinweis."""
    out = hooks.on_pre_llm_call(
        is_first_turn=False,
        user_message=f"analysiere {code_file}",
    )

    assert out is not None
    assert '"name":"code_search"' in out
    assert str(code_file) in out


def test_child_without_namespace_mode_uses_legacy_text(hooks, code_file, monkeypatch):
    """Bei CODE_INTEL_NAMESPACES=0 darf kein Dispatcher-Block entstehen."""
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "0")

    out = _call(hooks, f"Prüfe {code_file}")

    assert out is not None
    assert "code_symbols(" in out
