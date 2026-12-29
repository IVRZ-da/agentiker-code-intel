"""Tests fuer R3: search_files-Bezeichnersuche liefert code_search-Treffer (Erfolg).

Die Middleware (policy.on_tool_execution) ersetzt die Klartext-Bezeichnersuche
auf Source-Pfaden durch das Suchergebnis; Regex, Glob, target=files und
Nicht-Source bleiben beim nativen Tool (next_call).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

LINES = "<<LINES>>"


@pytest.fixture(scope="module")
def policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(autouse=True)
def _clean(policy, monkeypatch):
    for key in (
        "CODE_INTEL_POLICY",
        "CODE_INTEL_TICKET_TTL_MIN",
        "CODE_INTEL_GREP_GUARD",
        "CODE_INTEL_SEARCH_FILES_GUARD",
        "CODE_INTEL_READ_FILE_GUARD",
    ):
        monkeypatch.delenv(key, raising=False)
    policy.reset_ticket_store()
    yield
    policy.reset_ticket_store()


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "app.py").write_text(
        '"""x."""\n\n\ndef detect_language(path):\n    return path\n',
        encoding="utf-8",
    )
    (tmp_path / "notes.md").write_text("# keine Source\n", encoding="utf-8")
    return tmp_path


def _next(calls: list):
    def next_call(args):
        calls.append(args)
        return LINES

    return next_call


def test_identifier_search_on_source_returns_hits(policy, repo):
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo), "target": "content"},
        next_call=_next(calls),
        session_id="s1",
    )

    assert calls == [], "next_call darf nicht laufen, wenn der Ersatz liefert"
    assert isinstance(result, str)
    assert "code_search" in result
    assert 'query="detect_language"' in result
    assert "Ergebnis schon hier" in result
    assert '"status": "error"' not in result and "❌ Error" not in result


@pytest.mark.parametrize(
    "args",
    [
        {"pattern": "detect_.*"},
        {"pattern": "detect_language", "file_glob": "*.py"},
        {"pattern": "detect_language", "target": "files"},
        {"pattern": "alpha|beta"},
        {"pattern": ""},
    ],
)
def test_non_identifier_search_passes_through(policy, repo, args):
    calls: list = []
    args = {"path": str(repo), **args}

    result = policy.on_tool_execution(
        tool_name="search_files", args=args, next_call=_next(calls), session_id="s1"
    )

    assert result == LINES and len(calls) == 1


def test_non_source_dir_passes_through(policy, tmp_path):
    only_md = tmp_path / "docs"
    only_md.mkdir()
    (only_md / "a.md").write_text("text\n", encoding="utf-8")
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(only_md), "target": "content"},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_non_source_file_passes_through(policy, repo):
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo / "notes.md")},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_build_artifact_path_passes_through(policy, repo):
    nm = repo / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("function detect_language() { return 1; }\n", encoding="utf-8")
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(nm)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_default_path_dot_uses_cwd(policy, repo, monkeypatch):
    monkeypatch.chdir(repo)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language"},
        next_call=_next(calls),
        session_id="s1",
    )

    assert calls == []
    assert 'query="detect_language"' in result


def test_missing_path_passes_through(policy, tmp_path):
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(tmp_path / "gibtsnicht")},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_policy_disabled_passes_through(policy, repo, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_POLICY", "0")
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_bad_args_never_raise(policy):
    calls: list = []
    assert policy.on_tool_execution(
        tool_name="search_files", args=None, next_call=_next(calls), session_id=""
    ) == LINES
    assert policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": 123, "path": str(Path("/tmp"))},
        next_call=_next(calls),
        session_id="",
    ) == LINES
    assert policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": 123},
        next_call=_next(calls),
        session_id="",
    ) == LINES
    assert len(calls) == 3


def test_empty_payload_falls_back_to_next(policy, repo, monkeypatch):
    from code_intel import hooks

    monkeypatch.setattr(hooks, "_search_replacement", lambda *_a, **_kw: "")
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1


def test_payload_exception_falls_back_to_next(policy, repo, monkeypatch):
    from code_intel import hooks

    def _boom(*_a, **_kw):
        raise RuntimeError("suche kaputt")

    monkeypatch.setattr(hooks, "_search_replacement", _boom)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="search_files",
        args={"pattern": "detect_language", "path": str(repo)},
        next_call=_next(calls),
        session_id="s1",
    )

    assert result == LINES and len(calls) == 1
