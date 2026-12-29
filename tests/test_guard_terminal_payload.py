"""Tests fuer R4: terminal-grep-Guard liefert die code_search-Treffer mit.

``grep -n alpha mod.py`` blockt weiter, aber die Blockmeldung enthaelt die
Treffer (code_search op="search") zusaetzlich zur Dateiuebersicht. Regex-Muster
und Glob-Pfade bekommen keine Treffer-Payload; der Guard blockt unveraendert.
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
        "CODE_INTEL_GREP_GUARD",
        "CODE_INTEL_READ_FILE_GUARD",
        "CODE_INTEL_SEARCH_FILES_GUARD",
    ):
        monkeypatch.delenv(key, raising=False)


def _project(tmp_path: Path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "def alpha(a):\n    return a\n\n\nclass Beta:\n    pass\n",
        encoding="utf-8",
    )
    return tmp_path


def test_grep_file_block_carries_hits(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(tool_name="terminal", args={"command": "grep -n alpha mod.py"})

    assert out and out["action"] == "block"
    msg = out["message"]
    assert "terminal | grep" in msg
    assert '--- code_search op="search"' in msg, "Treffer-Payload fehlt"
    assert 'query="alpha"' in msg
    assert "Ergebnis schon hier" in msg


def test_grep_dir_block_carries_hits(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(tool_name="terminal", args={"command": "grep -rn alpha ."})

    assert out and out["action"] == "block"
    assert '--- code_search op="search"' in out["message"]
    assert 'query="alpha"' in out["message"]


def test_grep_regex_is_allowed_and_gets_no_hit_payload(hooks, tmp_path, monkeypatch):
    """Regex-grep blockt der Guard nicht (nicht ersetzbar) — keine Treffer-Payload."""
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert hooks.on_grep_guard(
        tool_name="terminal", args={"command": 'grep -n "al.*a" mod.py'}
    ) is None
    assert hooks._grep_hit_payload('grep -n "al.*a" mod.py', {}) == ""


def test_grep_quoted_pattern_queries_identifier_not_path(hooks, tmp_path, monkeypatch):
    """Gequotetes Muster: query muss der Bezeichner sein, nicht der Pfad."""
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(
        tool_name="terminal", args={"command": 'grep -n "alpha" mod.py'}
    )

    assert out and out["action"] == "block"
    assert 'query="alpha"' in out["message"]
    assert 'query="mod.py"' not in out["message"]


def test_empty_replacement_still_blocks(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hooks, "_search_replacement", lambda *_a, **_kw: "")

    out = hooks.on_grep_guard(tool_name="terminal", args={"command": "grep -n alpha mod.py"})

    assert out and out["action"] == "block"
    assert '--- code_search op="search"' not in out["message"]


@pytest.mark.parametrize(
    "command",
    ["", "grep", "grep -n", "grep -n 123 mod.py", "rg", "cat mod.py"],
)
def test_grep_hit_payload_odd_commands_are_harmless(hooks, tmp_path, monkeypatch, command):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload(command, {}) == ""


def test_grep_hit_payload_skips_dir_without_source(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("text\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload("grep -rn alpha docs", {}) == ""


def test_grep_hit_payload_skips_glob_path(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload("grep -n alpha src/*.py", {}) == ""


def test_grep_hit_payload_skips_build_artifacts(hooks, tmp_path, monkeypatch):
    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("function alpha() { return 1; }\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload("grep -n alpha node_modules/pkg/index.js", {}) == ""
