"""R35-04/05: `git_blame` verliert Metadaten bzw. ueberschreitet `limit`.

R35-04: `git blame --porcelain` schreibt `author`, `author-mail` und
`author-time` nur beim ersten Block eines Commits. Der Parser setzte bei jedem
Blockanfang `current = {}` — die Folgezeilen desselben Commits hatten
`author: "Unknown"`, `timestamp: ""`.

R35-05: bei `line > 0` lieferte `2*context+1` Zeilen (limit=4 → 5).
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

SHA = "8f382481aabbccddeeff00112233445566778899"


def _porcelain_two_lines_one_commit() -> str:
    """Zwei Zeilen desselben Commits: Metadaten nur im ersten Block (git-Format)."""
    return "\n".join([
        f"{SHA} 1 1 2",
        "author Alex Example",
        "author-mail <alex@example.com>",
        "author-time 1700000000",
        "author-tz +0000",
        "committer Alex Example",
        "committer-mail <alex@example.com>",
        "committer-time 1700000000",
        "committer-tz +0000",
        "summary initial",
        "filename a.py",
        "\tfirst line",
        f"{SHA} 2 2",
        "\tsecond line",
        "",
    ])


class TestMetadataCache:
    def test_second_block_inherits_author_and_timestamp(self):
        from code_intel.tools.blame import _parse_blame_porcelain

        lines = _parse_blame_porcelain(_porcelain_two_lines_one_commit())
        assert [entry["content"] for entry in lines] == ["first line", "second line"]
        assert all(entry["commit_hash"] == SHA for entry in lines)
        assert all(entry["author"] == "Alex Example" for entry in lines), lines
        assert all(entry["author_email"] == "alex@example.com" for entry in lines)
        assert all(entry["timestamp"].startswith("2023-11-1") for entry in lines), lines

    def test_different_commits_keep_their_own_author(self):
        from code_intel.tools.blame import _parse_blame_porcelain

        other = "1111111111111111111111111111111111111111"
        text = "\n".join([
            f"{SHA} 1 1 1",
            "author Alex Example",
            "author-time 1700000000",
            "\tfirst line",
            f"{other} 1 2 1",
            "author Berta Other",
            "author-time 1700000100",
            "\tsecond line",
            "",
        ])
        lines = _parse_blame_porcelain(text)
        assert [entry["author"] for entry in lines] == ["Alex Example", "Berta Other"]


# ── End-to-End gegen ein echtes Repository ────────────────────────────

@pytest.fixture()
def repo(tmp_path, monkeypatch):
    # R35-Blame-Isolation: im Pre-Commit-Hook zeigt GIT_DIR auf das umgebende
    # Repo. Das Fixture putzt seine eigene Umgebung — aber `code_git_blame_tool`
    # laeuft im selben Prozess und erbte GIT_DIR weiter, suchte also den
    # aeusseren Repo-Baum und lieferte fremde Autoren. Deshalb hier am Prozess
    # selbst entfernen, nicht nur am subprocess.
    for var in (
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    ):
        monkeypatch.delenv(var, raising=False)

    def run(*args):
        return subprocess.run(
            ["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True
        )

    run("init", "-q")
    run("config", "user.email", "dev@example.com")
    run("config", "user.name", "Dev Example")
    (tmp_path / "m.py").write_text(
        "".join(f"x{i} = {i}\n" for i in range(1, 9))
    )
    run("add", "m.py")
    run("commit", "-q", "-m", "first")
    (tmp_path / "m.py").write_text(
        "".join(f"x{i} = {i}\n" for i in range(1, 10))
    )
    run("add", "m.py")
    run("commit", "-q", "-m", "second")
    return tmp_path


class TestLimit:
    @pytest.mark.parametrize("limit", [1, 2, 4, 5])
    def test_blamed_lines_never_exceeds_limit(self, repo, limit):
        from code_intel.tools.blame import code_git_blame_tool

        out = json.loads(code_git_blame_tool(str(repo / "m.py"), line=5, limit=limit))
        assert out["status"] == "ok", out
        assert out["blamed_lines"] == len(out["lines"]) == limit, out
        assert out["context_end"] - out["context_start"] + 1 == limit

    def test_reported_window_contains_the_requested_line(self, repo):
        from code_intel.tools.blame import code_git_blame_tool

        out = json.loads(code_git_blame_tool(str(repo / "m.py"), line=5, limit=3))
        assert out["context_start"] <= 5 <= out["context_end"]

    def test_whole_file_limit_still_works(self, repo):
        from code_intel.tools.blame import code_git_blame_tool

        out = json.loads(code_git_blame_tool(str(repo / "m.py"), line=0, limit=3))
        assert out["blamed_lines"] == 3

    def test_author_is_present_on_every_line(self, repo):
        from code_intel.tools.blame import code_git_blame_tool

        out = json.loads(code_git_blame_tool(str(repo / "m.py"), line=0, limit=20))
        assert out["blamed_lines"] >= 9
        for entry in out["lines"]:
            # R35-04 prueft, dass Metadaten NICHT fehlen — nicht, wie der Autor
            # heisst: im Pre-Commit-Hook setzt git GIT_AUTHOR_*/GIT_COMMITTER_*
            # aus der Umgebung, dann heisst der Commit anders als im Fixture
            # erwartet. "Unknown"/"" ist der Fehler, jeder Name ist in Ordnung.
            assert entry["author"] and entry["author"] != "Unknown", entry
            assert entry["timestamp"], entry
            assert entry["commit_hash"], entry
