"""P1/t2: Commit-Gate muss das Repo aus dem Kommando aufloesen (cd / git -C)."""

from __future__ import annotations

import subprocess

import code_intel.hooks as hooks


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-b", "main", cwd=str(repo))
    _git("config", "user.email", "t@t", cwd=str(repo))
    _git("config", "user.name", "t", cwd=str(repo))
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git("add", "a.py", cwd=str(repo))
    _git("commit", "-m", "init", cwd=str(repo))
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    return repo


def _gate_kwargs(command, session_id="sess-1"):
    return {
        "tool_name": "terminal",
        "args": {"command": command},
        "session_id": session_id,
    }


def _no_gates(monkeypatch):
    import code_intel._settings as settings

    monkeypatch.setattr(hooks, "_guard_enabled", lambda: True)
    monkeypatch.setattr(settings, "get_setting", lambda key, default=None: True)
    monkeypatch.setattr(hooks, "_session_code_review_seen", lambda sid: False)
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: "/home/jo")


def test_commit_gate_blocks_with_cd(tmp_path, monkeypatch):
    _no_gates(monkeypatch)
    repo = _repo(tmp_path)
    cmd = f"cd {repo} && git commit -m 'change'"
    res = hooks.on_commit_gate(**_gate_kwargs(cmd))
    assert res and res.get("action") == "block", "Gate muss bei cd <repo> blocken"
    assert "a.py" in res.get("message", "")


def test_commit_gate_blocks_with_git_dash_c(tmp_path, monkeypatch):
    _no_gates(monkeypatch)
    repo = _repo(tmp_path)
    cmd = f"git -C {repo} commit -m 'change'"
    res = hooks.on_commit_gate(**_gate_kwargs(cmd))
    assert res and res.get("action") == "block"


def test_commit_gate_clean_repo_no_block(tmp_path, monkeypatch):
    _no_gates(monkeypatch)
    repo = _repo(tmp_path)
    _git("checkout", "--", "a.py", cwd=str(repo))
    res = hooks.on_commit_gate(**_gate_kwargs(f"cd {repo} && git commit -m x"))
    assert res is None


def test_commit_repo_dir_parsing(tmp_path, monkeypatch):
    r1 = tmp_path / "x"
    r1.mkdir()
    (r1 / ".git").mkdir()
    r2 = tmp_path / "z"
    r2.mkdir()
    (r2 / ".git").mkdir()
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: "/home/jo")
    assert hooks._commit_repo_dir(f"cd {r1} && git commit -m y", "s") == str(r1)
    assert hooks._commit_repo_dir(f"git -C {r2} commit -m y", "s") == str(r2)
    # kein Repo-Ziel erkennbar -> Session-cwd
    assert hooks._commit_repo_dir("git commit -m y", "s") == "/home/jo"
