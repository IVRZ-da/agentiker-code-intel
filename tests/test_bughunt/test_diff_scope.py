"""T2 — Git-Diff-Scope (filter.since) und Schema-Buendelung limits/filter."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from code_intel.bughunt.core import diffscope
from code_intel.bughunt.tools.scan import bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_start

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def _d(value):
    return value if isinstance(value, dict) else json.loads(value)


def _git(repo: Path, *args: str):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@e", "-c", "user.name=t", *args],
        capture_output=True, text=True,
    )


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    assert _git(repo, "add", "-A").returncode == 0
    assert _git(repo, "commit", "-q", "-m", "init").returncode == 0
    return repo


def _scan(sid: str, path: Path, **extra):
    args = {"session_id": sid, "path": str(path), "patterns": ["S002"]}
    args.update(extra)
    return _d(bug_hunt_scan(args))


# ─── changed_lines (Unit) ──────────────────────────────────────────────


def test_changed_lines_reports_only_modified_ranges(tmp_path):
    lines = [f"line {i}\n" for i in range(1, 11)]
    repo = _repo(tmp_path, {"src/a.py": "".join(lines)})
    lines[1] = "changed 2\n"
    lines[4] = "changed 5\n"
    (repo / "src" / "a.py").write_text("".join(lines), encoding="utf-8")

    ranges = diffscope.changed_lines(str(repo), "HEAD")
    assert ranges["src/a.py"] == [(2, 2), (5, 5)]


def test_changed_lines_deletion_yields_no_range(tmp_path):
    repo = _repo(tmp_path, {"a.py": "one\ntwo\nthree\n"})
    (repo / "a.py").write_text("one\nthree\n", encoding="utf-8")

    ranges = diffscope.changed_lines(str(repo), "HEAD")
    assert ranges.get("a.py", []) == []
    assert diffscope.in_scope(ranges.get("a.py"), 2) is False


def test_changed_lines_includes_untracked_as_full_file(tmp_path):
    repo = _repo(tmp_path, {"a.py": "one\n"})
    (repo / "new.py").write_text("x\ny\n", encoding="utf-8")

    ranges = diffscope.changed_lines(str(repo), "HEAD")
    assert ranges["new.py"] == [(1, 2)]


def test_changed_lines_errors_on_non_repo(tmp_path):
    with pytest.raises(diffscope.DiffScopeError):
        diffscope.changed_lines(str(tmp_path), "HEAD")


def test_changed_lines_errors_on_bad_ref(tmp_path):
    repo = _repo(tmp_path, {"a.py": "one\n"})
    with pytest.raises(diffscope.DiffScopeError):
        diffscope.changed_lines(str(repo), "gibt-es-nicht")


def test_changed_lines_errors_on_empty_since(tmp_path):
    repo = _repo(tmp_path, {"a.py": "one\n"})
    with pytest.raises(diffscope.DiffScopeError):
        diffscope.changed_lines(str(repo), "  ")


# ─── Scan-Integration ──────────────────────────────────────────────────


SECRET_A = 'api_key = "abcdefghijklmnop1234"'
SECRET_B = 'token = "zyxwvutsrqponmlk9876"'


def test_scan_since_keeps_changed_line_and_drops_old(tmp_path):
    repo = _repo(tmp_path, {"src/app.py": f"const n = 1;\n{SECRET_A}\n"})
    # Nur die neue Zeile (Zeile 3) ist geaendert; Zeile 2 stand schon im Commit.
    (repo / "src" / "app.py").write_text(
        f"const n = 1;\n{SECRET_A}\n{SECRET_B}\n", encoding="utf-8")

    sid = _d(bug_hunt_start({"project": str(repo)}))["session_id"]
    res = _scan(sid, repo, **{"filter": {"since": "HEAD"}})

    assert res["status"] == "ok", res
    assert res["auto_findings_count"] == 1
    assert res["diff_scope"] == {"since": "HEAD", "files": 1, "dropped": 1}
    assert res["auto_findings"][0]["line"] == 3


def test_scan_since_includes_untracked_file(tmp_path):
    repo = _repo(tmp_path, {"src/app.py": "const n = 1;\n"})
    (repo / "src" / "new.py").write_text(f"{SECRET_A}\n", encoding="utf-8")

    sid = _d(bug_hunt_start({"project": str(repo)}))["session_id"]
    res = _scan(sid, repo, **{"filter": {"since": "HEAD"}})

    assert res["auto_findings_count"] == 1
    assert res["diff_scope"]["dropped"] == 0


def test_scan_without_since_has_no_diff_scope(tmp_path):
    repo = _repo(tmp_path, {"src/app.py": f"{SECRET_A}\n"})
    sid = _d(bug_hunt_start({"project": str(repo)}))["session_id"]
    res = _scan(sid, repo)
    assert "diff_scope" not in res
    assert res["auto_findings_count"] == 1


def test_scan_since_bad_ref_is_an_error(tmp_path):
    repo = _repo(tmp_path, {"src/app.py": f"{SECRET_A}\n"})
    sid = _d(bug_hunt_start({"project": str(repo)}))["session_id"]
    res = _scan(sid, repo, **{"filter": {"since": "gibt-es-nicht"}})
    assert res["status"] == "error"
    assert "filter.since unbrauchbar" in res["message"]


def test_scan_since_on_non_repo_is_an_error(tmp_path):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "app.py").write_text(f"{SECRET_A}\n", encoding="utf-8")
    sid = _d(bug_hunt_start({"project": str(proj)}))["session_id"]
    res = _scan(sid, proj, **{"filter": {"since": "HEAD"}})
    assert res["status"] == "error"
    assert "kein Git-Repository" in res["message"]


def test_scan_flat_since_still_accepted(tmp_path):
    repo = _repo(tmp_path, {"src/app.py": f"{SECRET_A}\n"})
    sid = _d(bug_hunt_start({"project": str(repo)}))["session_id"]
    res = _scan(sid, repo, since="HEAD")
    assert res["status"] == "ok", res
    assert res["diff_scope"]["since"] == "HEAD"


# ─── Schema-Buendelung + Back-Compat ───────────────────────────────────


def test_scan_schema_groups_limits_and_filter():
    data = json.loads((PLUGIN_ROOT / "bughunt/data/tool_schemas.json").read_text(encoding="utf-8"))
    scan = next(e for e in data if e["name"] == "bug_hunt_scan")
    props = scan["schema"]["parameters"]["properties"]

    assert len(props) <= 8
    assert "limits" in props and "filter" in props
    assert "timeout" not in props and "max_files" not in props and "since" not in props
    assert set(props["limits"]["properties"]) == {"timeout", "max_files"}
    assert set(props["filter"]["properties"]) == {"since", "exclude", "include_tests"}


def test_flat_limits_args_still_work_and_grouped_is_validated(tmp_path):
    repo = _repo(tmp_path, {"src/app.py": f"{SECRET_A}\n"})
    sid = _d(bug_hunt_start({"project": str(repo)}))["session_id"]

    # flach (Alt-Aufruf) — inklusive vorhandener Fehlermeldung
    res = _d(bug_hunt_scan({"session_id": sid, "path": str(repo),
                            "patterns": ["S002"], "max_files": 0}))
    assert res["status"] == "error"
    assert "mindestens 1" in res["message"]
    # gruppiert
    res2 = _d(bug_hunt_scan({"session_id": sid, "path": str(repo), "patterns": ["S002"],
                             "limits": {"max_files": 0}}))
    assert res2["status"] == "error"
    assert "mindestens 1" in res2["message"]
    # gruppiert gueltig
    res3 = _d(bug_hunt_scan({"session_id": sid, "path": str(repo), "patterns": ["S002"],
                             "limits": {"timeout": 20, "max_files": 1000}}))
    assert res3["status"] == "ok", res3
