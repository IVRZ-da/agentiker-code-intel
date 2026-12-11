"""Regressionstests Fixwelle 3 aus Bughunt-Runde 44 (0.6.121).

Thema R44-14: ``git_blame`` klemmte eine Zeile hinter dem Dateiende nicht.
``line=173`` in einer 172-Zeilen-Datei kam als ``status ok`` mit
``context_end 197`` zurueck — der Agent las Blame-Daten fuer Zeilen, die es
nicht gibt. (``line=99999`` scheitert dagegen an git selbst.)
Bericht: ``references/bughunt-runde44.md`` (R44-C4).
"""

import json
import subprocess

from code_intel.tools.blame import code_git_blame_tool


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


def _repo(tmp_path, lines=5):
    repo = tmp_path / "repo"
    repo.mkdir()
    f = repo / "a.py"
    f.write_text("".join(f"x{i} = {i}\n" for i in range(1, lines + 1)), encoding="utf-8")
    env = {
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e",
        "HOME": str(tmp_path),
    }
    for cmd in (["git", "init", "-q"], ["git", "add", "a.py"],
                ["git", "-c", "commit.gpgsign=false", "commit", "-qm", "init"]):
        subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True)
    return f


def test_r44_w14_line_behind_eof_is_clamped_and_named(tmp_path):
    f = _repo(tmp_path, lines=5)
    data = _payload(code_git_blame_tool(path=str(f), line=99, limit=4))
    assert data["status"] == "ok", data
    assert data["line_requested"] == 99
    assert data["line_used"] == 5
    assert data["file_lines"] == 5
    assert "clamped" in data["note"]


def test_r44_w14_line_inside_file_is_untouched(tmp_path):
    f = _repo(tmp_path, lines=5)
    data = _payload(code_git_blame_tool(path=str(f), line=3, limit=4))
    assert data["status"] == "ok", data
    assert "line_used" not in data
    assert "note" not in data
    assert data["line_requested"] == 3
    assert data["blamed_lines"] >= 1
