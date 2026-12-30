"""P1/t6: diff_analysis + review_assistant sehen Arbeitsbaum-Aenderungen."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from code_intel.tools.diff_analysis import code_diff_analysis_tool
from code_intel.tools.review_assistant import code_review_assistant_tool


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def _repo(tmp_path) -> Path:
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-m", "init")
    # Arbeitsbaum: eine Datei geaendert, eine neu (unverfolgt)
    (repo / "a.py").write_text(
        "def alpha():\n    # TODO hier aufraeumen\n    return 2\n", encoding="utf-8"
    )
    (repo / "neu.py").write_text(
        "def beta():\n    print('debug')\n    return 42\n", encoding="utf-8"
    )
    return repo


def test_diff_analysis_includes_working_tree(tmp_path):
    repo = _repo(tmp_path)
    raw = code_diff_analysis_tool(path=str(repo), base="main")
    data = json.loads(raw)
    assert data.get("status") == "ok", data
    assert data["includes_working_tree"] is True
    files = {f["file"] for f in data["files"]}
    assert "a.py" in files, files
    assert "neu.py" in files, "unverfolgte Datei muss dabei sein"
    assert data["files_changed"] >= 2


def test_diff_analysis_explicit_head_stays_pure(tmp_path):
    repo = _repo(tmp_path)
    raw = code_diff_analysis_tool(path=str(repo), base="main", head="main")
    data = json.loads(raw)
    assert data.get("includes_working_tree") is False
    assert data.get("files_changed", 0) == 0, data


def test_review_assistant_includes_working_tree(tmp_path):
    repo = _repo(tmp_path)
    raw = code_review_assistant_tool(path=str(repo), base="main")
    data = json.loads(raw)
    assert data.get("status") == "ok", data
    summary = data["summary"]
    assert summary["includes_working_tree"] is True
    reviewed = {f.get("file") for f in data["files"]}
    assert "neu.py" in reviewed, reviewed
