"""Tests fuer den search_files-Guard (Klartext-Bezeichner auf Source-Pfaden).

Warum so eng: von 2.855 search_files-Calls in 30 Tagen sind 2.390 Regex-Muster
— die kann ``code_search`` nicht ersetzen und sie bleiben frei. Nur 373 sind
ein nackter Bezeichner, und genau dort liefert ``code_search op=search``
dieselben Treffer plus Symbolkontext. Der Guard schickt sie im Blocktext mit;
ein falscher Aufruf kostet damit keinen Turn.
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
    for key in (
        "CODE_INTEL_SEARCH_FILES_GUARD",
        "CODE_INTEL_READ_FILE_GUARD",
        "CODE_INTEL_GREP_GUARD",
    ):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "app.py").write_text(
        '"""x."""\n\n\ndef detect_language(path):\n    return path\n'
    )
    (tmp_path / "notes.md").write_text("# keine Source\n")
    return tmp_path


def test_plain_identifier_on_source_tree_is_blocked(hooks, repo):
    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "content"},
    )

    assert verdict is not None and verdict["action"] == "block"
    assert 'code_search op="search"' in verdict["message"]
    assert "detect_language" in verdict["message"]


def test_block_ships_hits(hooks, repo):
    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "content"},
    )

    assert verdict is not None
    assert "Ergebnis schon hier" in verdict["message"]


def test_regex_pattern_is_allowed(hooks, repo):
    for pattern in ("detect_.*", "^def ", "a|b", "foo(bar)?", "**/*.py"):
        assert hooks.on_grep_guard(
            tool_name="search_files",
            args={"pattern": pattern, "path": str(repo), "target": "content"},
        ) is None, pattern


def test_file_target_is_allowed(hooks, repo):
    assert hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "files"},
    ) is None


def test_source_file_path_is_blocked(hooks, repo):
    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={
            "pattern": "detect_language",
            "path": str(repo / "app.py"),
            "target": "content",
        },
    )

    assert verdict is not None and verdict["action"] == "block"


def test_directory_without_source_is_allowed(hooks, tmp_path):
    only_md = tmp_path / "docs"
    only_md.mkdir()
    (only_md / "a.md").write_text("text\n")

    assert hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(only_md), "target": "content"},
    ) is None


def test_non_source_file_path_is_allowed(hooks, repo):
    assert hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo / "notes.md"), "target": "content"},
    ) is None


def test_switch_turns_guard_off(hooks, repo, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_SEARCH_FILES_GUARD", "0")

    assert hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "content"},
    ) is None


def test_master_switch_turns_guard_off(hooks, repo, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")

    assert hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "content"},
    ) is None


def test_missing_path_is_allowed(hooks, tmp_path):
    assert hooks.on_grep_guard(
        tool_name="search_files",
        args={
            "pattern": "detect_language",
            "path": str(tmp_path / "gibtsnicht"),
            "target": "content",
        },
    ) is None


def test_relative_path_uses_session_cwd(hooks, repo, monkeypatch):
    """path="." meint die Session-cwd (Projekt), nicht das Gateway-cwd (~/.hermes)."""
    import sqlite3

    home = repo.parent / (repo.name + "-hermes-home")
    home.mkdir()
    con = sqlite3.connect(home / "state.db")
    con.execute("create table sessions (id text primary key, cwd text)")
    con.execute("insert into sessions (id, cwd) values ('sess-s', ?)", (str(repo),))
    con.commit()
    con.close()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.chdir(home)  # Prozess-cwd != Projekt

    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": ".", "target": "content"},
        session_id="sess-s",
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "Ergebnis schon hier" in verdict["message"]


def test_directory_hits_keep_file_path(hooks, repo):
    """Review t3 R2: Verzeichnis-Treffer muessen Dateipfad zeigen (a.py:1: …)."""
    (repo / "sub").mkdir()
    (repo / "sub" / "helper.py").write_text("detect_language = 1\n", encoding="utf-8")

    verdict = hooks.on_grep_guard(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "content"},
    )

    assert verdict is not None and verdict["action"] == "block"
    msg = verdict["message"]
    assert "app.py:" in msg
    assert "sub/helper.py:" in msg
