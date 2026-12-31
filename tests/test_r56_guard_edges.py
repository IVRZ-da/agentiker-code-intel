"""R56-15/16/18/19: Guard-/Policy-Randfaelle und Nudge-Filter.

- R56-15: ``offset=1`` allein / ``limit=100000`` / ``offset="0"`` / ``-5`` galten als
  Zeilenbereich und liessen Voll-Reads durch Policy und Guard.
- R56-16: search_files-Guard griff auf Projektwurzeln mit ``src/`` nicht (eine Ebene).
- R56-18: Nudge zaehlte fehlgeschlagene/fehlende ``read_file``-Ziele.
- R56-19: search_files-Guard blockte trotz ``file_glob`` (z. B. ``*.json``).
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


@pytest.fixture(scope="module")
def policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("CODE_INTEL_SEARCH_FILES_GUARD", "CODE_INTEL_READ_FILE_GUARD",
                "CODE_INTEL_GREP_GUARD", "CODE_INTEL_POLICY"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def big_source(tmp_path):
    path = tmp_path / "big.py"
    path.write_text(
        "".join(f"def f{i}():\n    return {i}\n" for i in range(100)), encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("args,expected", [
    ({}, "overview"),
    ({"offset": 1}, "overview"),
    ({"offset": 1, "limit": 50}, "passthrough"),
    ({"limit": 120}, "passthrough"),
    ({"limit": 100000}, "overview"),
    ({"offset": "0", "limit": 50}, "overview"),
    ({"offset": -5, "limit": 50}, "overview"),
    ({"limit": True}, "overview"),
])
def test_decide_read_nur_echtes_fenster_ist_bereich(policy, big_source, args, expected):
    assert policy.decide_read(str(big_source), args) == expected, args


def test_read_file_guard_blockt_offset_allein(hooks, big_source):
    verdict = hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(big_source), "offset": 1},
    )
    assert verdict is not None and verdict["action"] == "block", verdict


def test_read_file_guard_laesst_kleines_fenster_durch(hooks, big_source):
    verdict = hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(big_source), "offset": 1, "limit": 50},
    )
    assert verdict is None, verdict


def test_search_files_guard_greift_auf_repo_root_mit_src(hooks, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "def detect_language(p):\n    return p\n", encoding="utf-8",
    )
    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(tmp_path), "target": "content"},
    )
    assert verdict is not None and verdict["action"] == "block", verdict


def test_search_files_guard_laesst_file_glob_durch(hooks, tmp_path):
    (tmp_path / "app.py").write_text(
        "def detect_language(p):\n    return p\n", encoding="utf-8",
    )
    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(tmp_path), "target": "content",
              "file_glob": "*.json"},
    )
    assert verdict is None, verdict


def test_nudge_ignoriert_fehlgeschlagene_reads(hooks, tmp_path):
    hooks.reset_nudge_state()
    missing = tmp_path / "fehlt.py"
    for _ in range(4):
        hooks.on_nudge_post_tool_call(
            tool_name="read_file", args={"path": str(missing)},
            result="Error: no such file", session_id="s-err",
        )
    state = hooks._NUDGE_STATE.get("s-err") or {}
    assert not state.get("pending"), state
    assert int(state.get("streak") or 0) == 0

    existing = tmp_path / "da.py"
    existing.write_text("def x():\n    return 1\n", encoding="utf-8")
    for _ in range(3):
        hooks.on_nudge_post_tool_call(
            tool_name="read_file", args={"path": str(existing)},
            result="def x():\n    return 1", session_id="s-ok",
        )
    state_ok = hooks._NUDGE_STATE.get("s-ok") or {}
    assert state_ok.get("pending"), state_ok
    assert str(existing) in str(state_ok.get("last_path"))
