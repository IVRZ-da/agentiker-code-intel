"""Tests fuer den Projekt-Status-Aggregator (``code_intel.projects_status``, t02).

Keine echten git-Aufrufe: der Git-Runner wird injiziert. Alle Pfade (HERMES_HOME,
CODE_INTEL_SEARCH_DIR, CODE_INTEL_CALLGRAPH_DIR, PLAN_FOLLOW_PLANS_DIR) zeigen in tmp_path.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

status_mod = importlib.import_module("code_intel.projects_status")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "search"))
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "callgraph"))
    monkeypatch.delenv("BUGHUNT_DATA_DIR", raising=False)
    monkeypatch.delenv("SCOUT_DATA_DIR", raising=False)
    monkeypatch.setenv("PLAN_FOLLOW_PLANS_DIR", str(tmp_path / "plans"))
    status_mod.reset_cache()
    yield
    status_mod.reset_cache()


def _fake_runner(responses):
    """Runner, der Antworten nach Argument-Tupel (ohne ``git -C cwd``) liefert."""
    calls = []

    def runner(argv, cwd):
        calls.append((list(argv), cwd))
        cmd = tuple(argv[3:])
        for key, value in responses.items():
            if cmd[: len(key)] == tuple(key):
                return value
        return ""

    runner.calls = calls
    return runner


def _raise_runner(argv, cwd):
    raise RuntimeError("git kaputt")


def _data_dir() -> Path:
    return status_mod.hermes_home() / "plugin-data" / "agentiker-code-intel"


def _write_session(project: str, findings: list) -> None:
    sdir = _data_dir() / "bughunt" / "sessions"
    sdir.mkdir(parents=True, exist_ok=True)
    name = f"{abs(hash(project)) % 10**8}-{len(list(sdir.glob('*.json')))}.json"
    (sdir / name).write_text(json.dumps({"project": project, "findings": findings}), encoding="utf-8")


def _write_plan(pdir: Path, name: str, data) -> None:
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / name).write_text(json.dumps(data), encoding="utf-8")


def _project(root: Path, *, pid="p_1", slug="proj", name="Projekt", folders=None, **extra):
    record = {
        "id": pid, "slug": slug, "name": name, "description": None, "archived": False,
        "primary_path": str(root), "source": "hermes",
        "folders": folders if folders is not None else [{"path": str(root), "label": None, "is_primary": True, "added_at": 0}],
    }
    record.update(extra)
    return record


# ── Helfer ──────────────────────────────────────────────────────────────────


def test_hash12_und_folder_owns(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    expected = hashlib.sha256(str(root.resolve()).encode("utf-8", "replace")).hexdigest()[:12]
    assert status_mod._hash12(str(root)) == expected
    assert status_mod._folder_owns("/a/b", "/a/b") is True
    assert status_mod._folder_owns("/a/b", "/a/b/c.py") is True
    assert status_mod._folder_owns("/a/b", "/a/bc") is False
    assert status_mod._folder_owns("", "/a/b") is False
    assert status_mod._folder_owns("/a/b", "") is False


def test_file_info_missing_und_vorhanden(tmp_path):
    missing = status_mod._file_info(tmp_path / "gibts-nicht")
    assert missing == {"exists": False, "bytes": 0, "mtime": None}
    f = tmp_path / "d.txt"
    f.write_text("12345", encoding="utf-8")
    info = status_mod._file_info(f)
    assert info["exists"] is True and info["bytes"] == 5 and info["mtime"] > 0


def test_symidx_info_entries_und_kaputt(tmp_path):
    good = tmp_path / "symidx_good.json"
    good.write_text(json.dumps({"entries": {"a": 1, "b": 2}}), encoding="utf-8")
    assert status_mod._symidx_info(good)["entries"] == 2
    without = tmp_path / "symidx_without.json"
    without.write_text(json.dumps({"project_root": "/x"}), encoding="utf-8")
    assert status_mod._symidx_info(without)["entries"] == 0
    broken = tmp_path / "symidx_broken.json"
    broken.write_text("kein json", encoding="utf-8")
    assert status_mod._symidx_info(broken)["exists"] is True
    assert status_mod._symidx_info(broken)["entries"] is None


def test_index_info_nutzt_hash_und_env_overrides(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    h = status_mod._hash12(str(root))
    cache_dir = _data_dir() / "cache"
    graph_dir = _data_dir() / "code_graph"
    cache_dir.mkdir(parents=True)
    graph_dir.mkdir(parents=True)
    (cache_dir / f"symidx_{h}.json").write_text(json.dumps({"entries": {"a": 1}}), encoding="utf-8")
    (graph_dir / f"graph_{h}.db").write_bytes(b"x" * 10)
    Path(status_mod._search_dir()).mkdir(parents=True, exist_ok=True)
    (Path(status_mod._search_dir()) / f"search_{h}.db").write_bytes(b"y" * 20)
    Path(status_mod._callgraph_dir()).mkdir(parents=True, exist_ok=True)
    (Path(status_mod._callgraph_dir()) / f"callgraph_{h}.db").write_bytes(b"z" * 30)

    info = status_mod._index_info(str(root))
    assert info["hash"] == h
    assert info["symidx"]["exists"] and info["symidx"]["entries"] == 1
    assert info["search_db"]["bytes"] == 20
    assert info["graph_db"]["bytes"] == 10
    assert info["callgraph_db"]["bytes"] == 30
    assert info["bytes"] == info["symidx"]["bytes"] + 60


def test_index_info_ohne_dateien(tmp_path):
    root = tmp_path / "leer"
    root.mkdir()
    info = status_mod._index_info(str(root))
    assert info["bytes"] == 0
    assert all(not info[key]["exists"] for key in ("symidx", "search_db", "graph_db", "callgraph_db"))


def test_folder_paths_primary_zuerst_ohne_dubletten():
    project = {
        "primary_path": "/b",
        "folders": [{"path": "/a"}, {"path": "/b"}, {"path": "/a"}, {"ohne": "path"}, None, 123, {"path": ""}],
    }
    assert status_mod._folder_paths(project) == ["/b", "/a"]
    assert status_mod._folder_paths({"folders": [{"path": "/nur"}]}) == ["/nur"]


# ── Version / Stack / Verify ────────────────────────────────────────────────


def test_detect_version_reihenfolge(tmp_path):
    d = tmp_path / "v"
    d.mkdir()
    (d / "VERSION").write_text("\n0.6.172\n", encoding="utf-8")
    (d / "plugin.yaml").write_text("version: 9.9.9\n", encoding="utf-8")
    (d / "package.json").write_text(json.dumps({"version": "3.0.0"}), encoding="utf-8")
    assert status_mod._detect_version(str(d)) == {"value": "0.6.172", "source": "VERSION"}
    (d / "VERSION").unlink()
    assert status_mod._detect_version(str(d)) == {"value": "9.9.9", "source": "plugin.yaml"}
    (d / "plugin.yaml").write_text("name: x\n", encoding="utf-8")
    (d / "pyproject.toml").write_text('[project]\nversion = "2.0.0"\n', encoding="utf-8")
    assert status_mod._detect_version(str(d)) == {"value": "2.0.0", "source": "pyproject.toml"}
    (d / "pyproject.toml").unlink()
    assert status_mod._detect_version(str(d)) == {"value": "3.0.0", "source": "package.json"}
    (d / "package.json").write_text("kein json", encoding="utf-8")
    assert status_mod._detect_version(str(d)) == {"value": None, "source": None}


def test_detect_stack_sprachen_manifests_und_excludes(tmp_path):
    root = tmp_path / "stack"
    (root / "src").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / ".git").mkdir()
    (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (root / "package.json").write_text("{}", encoding="utf-8")
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    (root / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    (root / "src" / "c.ts").write_text("export {}\n", encoding="utf-8")
    (root / "node_modules" / "ignored.py").write_text("z = 3\n", encoding="utf-8")
    (root / ".git" / "ignored.py").write_text("z = 4\n", encoding="utf-8")

    stack = status_mod._detect_stack(str(root))
    assert stack["manifests"] == ["pyproject.toml", "package.json"]
    assert stack["languages"] == ["python", "typescript"]


def test_detect_verify_commands(tmp_path):
    root = tmp_path / "verify"
    root.mkdir()
    (root / "scripts").mkdir()
    (root / "scripts" / "run_tests.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (root / "package.json").write_text(json.dumps({"scripts": {"test": "x", "lint": "y", "build": "z"}}), encoding="utf-8")
    (root / "pnpm-lock.yaml").write_text("", encoding="utf-8")
    (root / "Makefile").write_text("test:\n\techo hi\n", encoding="utf-8")
    cmds = status_mod._detect_verify_commands(str(root))
    assert cmds[0] == "scripts/run_tests.sh"
    assert "pnpm run test" in cmds and "pnpm run lint" in cmds and "pnpm run build" in cmds
    assert "make test" in cmds
    assert len(cmds) == len(set(cmds)) <= 8


def test_detect_verify_commands_pytest_und_npm_default(tmp_path):
    root = tmp_path / "v2"
    root.mkdir()
    (root / "package.json").write_text(json.dumps({"scripts": {"test": "node t.js"}}), encoding="utf-8")
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    cmds = status_mod._detect_verify_commands(str(root))
    assert "npm run test" in cmds
    assert "pytest" in cmds


def test_detect_verify_commands_kaputte_package_json(tmp_path):
    root = tmp_path / "v3"
    root.mkdir()
    (root / "package.json").write_text("kein json", encoding="utf-8")
    assert status_mod._detect_verify_commands(str(root)) == []


# ── Git ─────────────────────────────────────────────────────────────────────


def test_git_section_ohne_git_ordner(tmp_path):
    root = tmp_path / "kein-git"
    root.mkdir()
    git = status_mod._git_section([str(root), str(tmp_path / "fehlt")], _raise_runner)
    assert git["repos"] == []
    assert git["branch"] is None and git["dirty"] == 0


def test_git_section_mit_fake_runner(tmp_path):
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    runner = _fake_runner({
        ("rev-parse", "--abbrev-ref", "HEAD"): "main\n",
        ("log", "-1", "--format=%H%x1f%cs%x1f%s"): "abc123\x1f2026-12-30\x1ffeat: x\n",
        ("status", "--porcelain"): " M a.py\n?? b.py\n",
        ("rev-list",): "2\t1\n",
    })
    git = status_mod._git_section([str(root)], runner)
    assert git["branch"] == "main"
    assert git["dirty"] == 2
    assert git["ahead"] == 1 and git["behind"] == 2
    assert git["head_sha"] == "abc123"
    assert git["head_date"] == "2026-12-30"
    assert git["head_subject"] == "feat: x"
    repo = git["repos"][0]
    assert repo["path"] == str(root)


def test_git_section_runner_wirft_und_ungueltige_counts(tmp_path):
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    git = status_mod._git_section([str(root)], _raise_runner)
    assert git["repos"][0]["branch"] is None
    assert git["repos"][0]["dirty"] == 0
    bad = _fake_runner({("rev-list",): "keine zahlen\n"})
    git_bad = status_mod._git_section([str(root)], bad)
    assert git_bad["ahead"] == 0 and git_bad["behind"] == 0


def test_default_git_runner_ohne_cwd(tmp_path):
    assert status_mod._default_git_runner(["git", "--version"], str(tmp_path / "fehlt")) == ""


# ── bughunt-Sessions ────────────────────────────────────────────────────────


def test_load_bughunt_sessions_und_fehlertoleranz(tmp_path):
    data = _data_dir() / "bughunt" / "sessions"
    data.mkdir(parents=True)
    (data / "a.json").write_text(json.dumps({
        "project": "/proj/a",
        "findings": [{"status": "fixed"}, {"status": "open"}, {}, "kein-dict"],
    }), encoding="utf-8")
    (data / "b.json").write_text(json.dumps({"project": "/proj/a/sub", "findings": []}), encoding="utf-8")
    (data / "c.json").write_text(json.dumps({"scope": "ohne project"}), encoding="utf-8")
    (data / "kaputt.json").write_text("kein json", encoding="utf-8")
    (data / "liste.json").write_text("[1,2]", encoding="utf-8")

    sessions = status_mod._load_bughunt_sessions()
    assert len(sessions) == 2
    first = next(s for s in sessions if s["project"] == "/proj/a")
    assert first["findings"] == 4
    assert first["open_findings"] == 3


def test_load_bughunt_sessions_ohne_verzeichnis():
    assert status_mod._load_bughunt_sessions() == []


def test_bughunt_counts_for():
    sessions = [
        {"project": "/proj/a", "findings": 3, "open_findings": 2},
        {"project": "/proj/a/sub/x", "findings": 1, "open_findings": 1},
        {"project": "/fremd", "findings": 9, "open_findings": 9},
        {"project": None, "findings": 1, "open_findings": 1},
    ]
    counts = status_mod._bughunt_counts_for(["/proj/a"], sessions)
    assert counts == {"sessions": 2, "findings": 4, "open_findings": 3}
    assert status_mod._bughunt_counts_for([], sessions) == {"sessions": 0, "findings": 0, "open_findings": 0}


# ── plan_follow-Plaene ──────────────────────────────────────────────────────


def test_load_plans_und_counts(tmp_path, monkeypatch):
    pdir = tmp_path / "plans"
    monkeypatch.setenv("PLAN_FOLLOW_PLANS_DIR", str(pdir))
    _write_plan(pdir, "p1.json", {"repo": "/proj/a", "status": "active", "tasks": {"t1": {"status": "pending"}}})
    _write_plan(pdir, "p2.json", {"repos": ["/proj/a"], "status": "completed", "tasks": {}})
    _write_plan(pdir, "p3.json", {"repos": ["/proj/a"], "tasks": {"a": {"status": "completed"}, "b": {"status": "aborted"}}})
    _write_plan(pdir, "p4.json", {"goal": "ohne repo"})
    _write_plan(pdir, "p5.json", {"repos": ["/fremd"], "status": "active"})
    (pdir / "kaputt.json").write_text("kein json", encoding="utf-8")

    plans = status_mod._load_plans()
    assert len(plans) == 4
    finished = [p["finished"] for p in plans]
    assert finished.count(True) == 2
    counts = status_mod._plan_counts_for(["/proj/a"], plans)
    assert counts == {"total": 3, "open": 1}


def test_load_plans_ohne_verzeichnis():
    assert status_mod._load_plans() == []


# ── project_status / build_projects_status ──────────────────────────────────


def test_project_status_end_to_end(tmp_path, monkeypatch):
    root = tmp_path / "meinprojekt"
    (root / "src").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    (root / "pyproject.toml").write_text('[project]\nversion = "0.0.1"\n', encoding="utf-8")
    (root / "src" / "m.py").write_text("x = 1\n", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "run_tests.sh").write_text("#!/bin/sh\n", encoding="utf-8")

    _write_session(str(root), [{"status": "open"}, {"status": "fixed"}])
    _write_session(str(root / "src"), [{"status": "open"}])
    _write_session("/woanders", [{"status": "open"}])

    pdir = tmp_path / "plans"
    monkeypatch.setenv("PLAN_FOLLOW_PLANS_DIR", str(pdir))
    _write_plan(pdir, "p1.json", {"repo": str(root), "status": "active", "tasks": {}})
    _write_plan(pdir, "p2.json", {"repo": str(root), "status": "completed", "tasks": {}})

    h = status_mod._hash12(str(root))
    cache_dir = _data_dir() / "cache"
    cache_dir.mkdir(parents=True)
    (cache_dir / f"symidx_{h}.json").write_text(json.dumps({"entries": {"a": 1}}), encoding="utf-8")

    runner = _fake_runner({
        ("rev-parse", "--abbrev-ref", "HEAD"): "main\n",
        ("log",): "sha1\x1f2026-12-30\x1ftest\n",
        ("status",): " M a\n",
        ("rev-list",): "0\t0\n",
    })
    st = status_mod.project_status(_project(root, pid="p_x", slug="meinprojekt"), git_runner=runner, active_id="p_x")

    assert st["id"] == "p_x" and st["slug"] == "meinprojekt"
    assert st["active"] is True and st["archived"] is False
    assert st["folders"] == [str(root)]
    assert st["primary_path"] == str(root)
    assert st["git"]["branch"] == "main" and st["git"]["dirty"] == 1
    assert st["version"] == {"value": "1.2.3", "source": "VERSION"}
    assert st["stack"]["manifests"] == ["pyproject.toml"]
    assert st["stack"]["languages"] == ["python", "shell"]
    assert st["verify_commands"] == ["scripts/run_tests.sh"]
    assert st["index"]["folders"][0]["hash"] == h
    assert st["index"]["folders"][0]["symidx"]["entries"] == 1
    assert st["index"]["bytes"] > 0
    assert st["cache_mb"] == round(st["index"]["bytes"] / 1_000_000, 2)
    assert st["bughunt"] == {"sessions": 2, "findings": 3, "open_findings": 2}
    assert st["plans"] == {"total": 2, "open": 1}
    assert st["plans_detail"]["total"] == 2
    assert st["plans_detail"]["items"][0]["finished"] is False
    assert st["bughunt_detail"]["total"] == 2
    assert len(st["bughunt_detail"]["items"]) == 2


def test_project_status_ohne_existierende_ordner(tmp_path):
    missing = tmp_path / "gibts-nicht"
    st = status_mod.project_status(_project(missing, pid="p_1"), git_runner=_raise_runner)
    assert st["active"] is False
    assert st["version"] == {"value": None, "source": None}
    assert st["stack"] == {"languages": [], "manifests": []}
    assert st["verify_commands"] == []
    assert st["git"]["repos"] == []
    assert st["index"]["bytes"] == 0
    assert st["cache_mb"] == 0.0


def test_build_projects_status_cache(tmp_path, monkeypatch):
    r1 = tmp_path / "eins"
    r2 = tmp_path / "zwei"
    r1.mkdir()
    r2.mkdir()
    (r1 / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    projects = [_project(r1, pid="p_1", slug="eins"), _project(r2, pid="p_2", slug="zwei")]
    runner = _fake_runner({})

    first = status_mod.build_projects_status(projects, active_id="p_2", git_runner=runner)
    assert first["count"] == 2
    assert first["active_slug"] == "zwei"
    assert first["cache"] == {"hit": False, "age_s": 0.0}
    assert isinstance(first["generated_at"], float)

    second = status_mod.build_projects_status(projects, active_id="p_2", git_runner=runner)
    assert second["cache"]["hit"] is True
    assert second["generated_at"] == first["generated_at"]

    status_mod.reset_cache()
    third = status_mod.build_projects_status(projects, active_id="p_2", git_runner=runner)
    assert third["cache"]["hit"] is False

    no_cache = status_mod.build_projects_status(projects, active_id="p_2", git_runner=runner, cache_ttl=0)
    assert no_cache["cache"]["hit"] is False


def test_build_projects_status_laedt_bridge_wenn_projects_none(tmp_path):
    store = _data_dir() / "projects" / "projects.json"
    store.parent.mkdir(parents=True)
    root = tmp_path / "fallback-projekt"
    root.mkdir()
    store.write_text(json.dumps({
        "version": 1,
        "projects": [{
            "id": "p_f", "slug": "fb", "name": "Fallback", "description": None,
            "primary_path": str(root), "archived": False, "created_at": 1,
            "folders": [{"path": str(root), "label": None, "is_primary": True, "added_at": 1}],
        }],
        "active_id": "p_f",
    }), encoding="utf-8")

    result = status_mod.build_projects_status(git_runner=_fake_runner({}), cache_ttl=0)
    assert result["count"] == 1
    assert result["active_slug"] == "fb"
    entry = result["projects"][0]
    assert entry["source"] == "fallback"
    assert entry["active"] is True


def test_build_projects_status_ohne_projekte():
    result = status_mod.build_projects_status(git_runner=_fake_runner({}), cache_ttl=0)
    assert result == {
        "projects": [], "active_slug": None, "count": 0,
        "generated_at": result["generated_at"], "cache": {"hit": False, "age_s": 0.0},
    }


# ── Detail-Listen (t12) ──────────────────────────────────────────────────────


def test_plan_detail_deckel_und_sortierung():
    plans = [
        {
            "plan_id": f"p{i:02d}",
            "goal": f"Ziel {i}",
            "repos": ["/proj/a"],
            "finished": i % 2 == 0,
            "current_task": "t1",
            "done": i,
            "total_tasks": 20,
            "created": f"2026-12-{i:02d}T10:00:00+00:00",
        }
        for i in range(25)
    ]
    detail = status_mod._plan_detail_for(["/proj/a"], plans)
    assert detail["total"] == 25
    assert detail["limit"] == status_mod._DETAIL_LIMIT == 20
    assert detail["truncated"] is True
    assert len(detail["items"]) == 20
    # 12 offene (ungerade i), dann 13 fertige; jeweils neueste zuerst.
    assert detail["items"][0]["plan_id"] == "p23"
    assert detail["items"][0]["finished"] is False
    assert detail["items"][0]["done"] == 23
    assert detail["items"][11]["plan_id"] == "p01"
    assert detail["items"][12]["plan_id"] == "p24"
    assert detail["items"][12]["finished"] is True
    assert status_mod._plan_detail_for(["/fremd"], plans) == {
        "total": 0, "limit": 20, "truncated": False, "items": [],
    }


def test_bughunt_detail_deckel_sortierung_und_unterordner():
    sessions = [
        {
            "session_id": f"s{i:02d}",
            "project": "/proj/a",
            "status": "closed" if i % 3 == 0 else "open",
            "started_at": f"2026-11-{i + 1:02d}T08:00:00",
            "findings": i,
            "open_findings": i % 4,
        }
        for i in range(25)
    ]
    sessions.append({
        "session_id": "sub1", "project": "/proj/a/sub", "status": "open",
        "started_at": "2026-10-01T00:00:00", "findings": 2, "open_findings": 1,
    })
    sessions.append({"session_id": "none", "project": None, "findings": 1, "open_findings": 1})

    detail = status_mod._bughunt_detail_for(["/proj/a"], sessions)
    assert detail["total"] == 26
    assert detail["truncated"] is True
    assert len(detail["items"]) == 20
    assert detail["items"][0]["session_id"] == "s24"
    assert detail["items"][0]["started_at"] == "2026-11-25T08:00:00"
    assert detail["items"][0]["findings"] == 24
    assert status_mod._bughunt_detail_for(["/fremd"], sessions)["total"] == 0
