"""P2/t8: todo_finder — Code-Endungen als Default, Doku opt-in."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from code_intel.tools.git import code_todo_finder_tool


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def _repo(tmp_path) -> Path:
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("# TODO: code fixme hier\nx = 1\n", encoding="utf-8")
    (repo / "README.md").write_text("TODO: doku punkt\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    return repo


def _files(data: dict) -> set[str]:
    return {f["file"] for f in data.get("findings", [])}


def test_default_skips_docs(tmp_path):
    repo = _repo(tmp_path)
    data = json.loads(code_todo_finder_tool(path=str(repo)))
    assert data.get("status") == "ok", data
    files = _files(data)
    assert "a.py" in files, files
    assert not any(f.endswith(".md") for f in files), files


def test_include_docs_adds_markdown(tmp_path):
    repo = _repo(tmp_path)
    data = json.loads(code_todo_finder_tool(path=str(repo), include_docs=True))
    files = _files(data)
    assert "a.py" in files, files
    assert "README.md" in files, files


def test_explicit_md_extension_works(tmp_path):
    repo = _repo(tmp_path)
    data = json.loads(code_todo_finder_tool(path=str(repo), include_extensions=[".md"]))
    files = _files(data)
    assert files == {"README.md"}, files
