"""Projekt-Status — aggregiert je Projekt aus Hermes-Register, Git, code_intel-Caches,
bughunt-Sessions und plan_follow-Plaenen (read-only, t02).

Quellen (alle fehlertolerant gelesen, nie eine Exception nach aussen):
- Projektliste: ``projects_bridge`` (per Dateipfad geladen, wenn ``projects=None``)
- Git: injizierbarer Runner, Default ``git -C <folder> ...`` mit Timeout 2.5 s, noninteraktiv
- code_intel-Caches je Ordner-Hash (sha256(resolved root)[:12]):
  cache/symidx_<h>.json, search_<h>.db, graph_<h>.db, callgraph_<h>.db (Env-Overrides beachtet)
- bughunt/sessions/*.json (Feld ``project``, ``findings[].status``)
- plan_follow-Plaene (Feld ``repo``/``repos``, ``tasks``-Status)

Das Modul laedt nur die Standardbibliothek und ``projects_bridge.py`` per Pfad —
keine Paket-relativen Importe (dashboard/plugin_api.py laedt es per ``_load_module``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger(__name__)

PLUGIN_ID = "agentiker-code-intel"
GIT_TIMEOUT_S = 2.5
CACHE_TTL_S = 60.0

#: Hermes-Plan-Status, die einen Plan als beendet zaehlen (plan_follow-Konvention).
_PLAN_FINISHED_STATUSES = frozenset({"completed", "done", "aborted", "cancelled", "canceled"})
_PLAN_CLOSED_TASKS = frozenset({"completed", "aborted"})
#: bughunt-Finding-Status, die als erledigt gelten (wie dashboard/plugin_api._TICKET_CLOSED).
_BUGHUNT_CLOSED = frozenset({"fixed", "verified", "false_positive", "wont_fix", "closed"})

_EXCLUDE_DIRS = frozenset({
    "node_modules", ".venv", "venv", "__pycache__", ".git", ".next", "dist", "build",
    "target", "out", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".hypothesis",
    ".medusa", ".turbo", ".cache", "coverage", "storybook-static", ".svelte-kit",
    ".nuxt", ".output", "vendor",
})

_MANIFESTS = (
    "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "plugin.yaml",
    "requirements.txt", "Makefile", "pom.xml", "build.gradle", "composer.json", "Gemfile",
)

_LANG_BY_EXT = {
    ".py": "python", ".pyi": "python", ".ts": "typescript", ".tsx": "typescript",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".rs": "rust", ".go": "go", ".java": "java", ".kt": "kotlin", ".kts": "kotlin",
    ".rb": "ruby", ".php": "php", ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp",
    ".hpp": "cpp", ".cs": "csharp", ".swift": "swift", ".sh": "shell", ".bash": "shell",
    ".zsh": "shell", ".sql": "sql", ".vue": "vue", ".svelte": "svelte", ".lua": "lua",
    ".r": "r", ".scala": "scala", ".dart": "dart", ".ex": "elixir", ".exs": "elixir",
}
_MAX_LANG_FILES = 4000
_MAX_LANG_RESULTS = 5
_MAX_VERSION_FILE = 262144
_MAX_SYMIDX_READ = 8 * 1024 * 1024
_MAX_VERIFY = 8

#: Deckel fuer Detail-Listen (Plaene, Bughunt-Sessions) je Projekt (t12).
_DETAIL_LIMIT = 20

_JS_LOCKFILES = (
    ("pnpm-lock.yaml", "pnpm"), ("bun.lockb", "bun"), ("bun.lock", "bun"),
    ("yarn.lock", "yarn"), ("package-lock.json", "npm"),
)
_VERIFY_TARGETS = ("test", "tests", "lint", "typecheck", "check", "build", "format")


# ── Pfade ────────────────────────────────────────────────────────────────────


def hermes_home() -> Path:
    """``$HERMES_HOME`` (Default ``~/.hermes``)."""
    raw = os.environ.get("HERMES_HOME", "").strip()
    return Path(raw) if raw else (Path.home() / ".hermes")


def plugin_data_dir() -> Path:
    """``<hermes-home>/plugin-data/agentiker-code-intel``."""
    return hermes_home() / "plugin-data" / PLUGIN_ID


def _env_dir(var: str, default: Path) -> Path:
    raw = os.environ.get(var, "").strip()
    return Path(raw).expanduser() if raw else default


def _search_dir() -> Path:
    return _env_dir("CODE_INTEL_SEARCH_DIR", plugin_data_dir() / "search")


def _callgraph_dir() -> Path:
    return _env_dir("CODE_INTEL_CALLGRAPH_DIR", plugin_data_dir() / "callgraph")


def _sessions_dir() -> Path:
    raw = (os.environ.get("BUGHUNT_DATA_DIR", "") or os.environ.get("SCOUT_DATA_DIR", "")).strip()
    root = Path(raw).expanduser() if raw else plugin_data_dir()
    return root / "bughunt" / "sessions"


def _plans_dir() -> Path:
    return _env_dir("PLAN_FOLLOW_PLANS_DIR", Path.home() / ".hermes" / "plans")


# ── Datei- und Pfad-Helfer ───────────────────────────────────────────────────


def _file_info(path: Path) -> dict[str, Any]:
    try:
        st = path.stat()
    except OSError:
        return {"exists": False, "bytes": 0, "mtime": None}
    if not path.is_file():
        return {"exists": False, "bytes": 0, "mtime": None}
    return {"exists": True, "bytes": int(st.st_size), "mtime": float(st.st_mtime)}


def _symidx_info(path: Path) -> dict[str, Any]:
    """Symidx-Datei: exists/bytes/mtime plus Anzahl Eintraege (None = nicht lesbar)."""
    info = _file_info(path)
    entries: Optional[int] = None
    if info["exists"] and info["bytes"] <= _MAX_SYMIDX_READ:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict):
            entries = len(data["entries"]) if isinstance(data.get("entries"), dict) else 0
    info["entries"] = entries
    return info


def _hash12(path: str) -> str:
    """Hash wie code_intel: sha256(resolved root)[:12]."""
    root = Path(str(path)).expanduser()
    try:
        resolved = root.resolve()
    except OSError:
        resolved = root
    return hashlib.sha256(str(resolved).encode("utf-8", "replace")).hexdigest()[:12]


def _folder_owns(folder: str, target: str) -> bool:
    f = str(folder or "").rstrip("/\\")
    t = str(target or "").rstrip("/\\")
    if not f or not t:
        return False
    return t == f or t.startswith(f + os.sep) or t.startswith(f + "/")


def _folder_paths(project: dict[str, Any]) -> list[str]:
    """Ordnerpfade eines Projekts (Reihenfolge: primary zuerst, ohne Dubletten)."""
    out: list[str] = []

    def _add(value: Any) -> None:
        if isinstance(value, str) and value and value not in out:
            out.append(value)

    primary = project.get("primary_path")
    if isinstance(primary, str) and primary:
        _add(primary)
    for entry in project.get("folders") or []:
        _add(entry.get("path") if isinstance(entry, dict) else entry)
    return out


def _read_text_limited(path: Path, limit: int = _MAX_VERSION_FILE) -> str:
    try:
        if not path.is_file() or path.stat().st_size > limit:
            return ""
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


# ── Git ──────────────────────────────────────────────────────────────────────


def _default_git_runner(argv: list[str], cwd: str) -> str:
    """git -C <cwd> ... mit Timeout, noninteraktiv; Fehler -> ''."""
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "LANG": "C"})
    try:
        proc = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
            env=env, stdin=subprocess.DEVNULL, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


def _git_stdout(runner: Callable[[list[str], str], str], cwd: str, args: list[str]) -> str:
    try:
        out = runner(["git", "-C", cwd, *args], cwd)
    except Exception:  # noqa: BLE001 — Runner darf nie durchschlagen
        return ""
    return out.strip() if isinstance(out, str) else ""


def _repo_git_info(root: str, runner: Callable[[list[str], str], str]) -> dict[str, Any]:
    branch = _git_stdout(runner, root, ["rev-parse", "--abbrev-ref", "HEAD"]) or None
    head_line = _git_stdout(runner, root, ["log", "-1", "--format=%H%x1f%cs%x1f%s"])
    head_sha = head_date = head_subject = None
    if head_line:
        parts = head_line.split("\x1f")
        head_sha = parts[0] or None
        head_date = parts[1] if len(parts) > 1 and parts[1] else None
        head_subject = parts[2] if len(parts) > 2 and parts[2] else None
    status = _git_stdout(runner, root, ["status", "--porcelain"])
    dirty = len([line for line in status.splitlines() if line.strip()]) if status else 0
    ahead = behind = 0
    counts = _git_stdout(runner, root, ["rev-list", "--count", "--left-right", "@{upstream}...HEAD"])
    if counts:
        parts = counts.split()
        if len(parts) == 2 and all(p.isdigit() for p in parts):
            behind, ahead = int(parts[0]), int(parts[1])
    return {
        "path": root, "branch": branch, "dirty": dirty, "ahead": ahead, "behind": behind,
        "head_sha": head_sha, "head_subject": head_subject, "head_date": head_date,
    }


def _git_section(folders: list[str], runner: Callable[[list[str], str], str]) -> dict[str, Any]:
    repos: list[dict[str, Any]] = []
    for folder in folders:
        try:
            if not (Path(folder) / ".git").exists():
                continue
        except OSError:
            continue
        repos.append(_repo_git_info(folder, runner))
    first = repos[0] if repos else {}
    return {
        "repos": repos,
        "branch": first.get("branch"),
        "dirty": sum(int(r["dirty"]) for r in repos),
        "ahead": sum(int(r["ahead"]) for r in repos),
        "behind": sum(int(r["behind"]) for r in repos),
        "head_sha": first.get("head_sha"),
        "head_subject": first.get("head_subject"),
        "head_date": first.get("head_date"),
    }


# ── Version, Stack, Verify ───────────────────────────────────────────────────


def _detect_version(folder: str) -> dict[str, Any]:
    root = Path(folder)
    text = _read_text_limited(root / "VERSION", 4096)
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if first_line:
        return {"value": first_line[:64], "source": "VERSION"}
    text = _read_text_limited(root / "plugin.yaml")
    match = re.search(r'^version:\s*["\']?([^"\'\s#]+)', text, re.MULTILINE) if text else None
    if match:
        return {"value": match.group(1), "source": "plugin.yaml"}
    text = _read_text_limited(root / "pyproject.toml")
    match = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE) if text else None
    if match:
        return {"value": match.group(1), "source": "pyproject.toml"}
    text = _read_text_limited(root / "package.json")
    if text:
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("version"), str) and data["version"].strip():
            return {"value": data["version"].strip(), "source": "package.json"}
    return {"value": None, "source": None}


def _detect_stack(folder: str) -> dict[str, Any]:
    root = Path(folder)
    manifests = [name for name in _MANIFESTS if (root / name).is_file()]
    counts: dict[str, int] = {}
    seen = 0
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDE_DIRS)
            for name in sorted(filenames):
                lang = _LANG_BY_EXT.get(os.path.splitext(name)[1].lower())
                if lang:
                    counts[lang] = counts.get(lang, 0) + 1
                seen += 1
                if seen >= _MAX_LANG_FILES:
                    break
            if seen >= _MAX_LANG_FILES:
                break
    except OSError:
        pass
    languages = [name for name, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:_MAX_LANG_RESULTS]]
    return {"languages": languages, "manifests": manifests}


def _detect_verify_commands(folder: str) -> list[str]:
    root = Path(folder)
    cmds: list[str] = []
    if (root / "scripts" / "run_tests.sh").is_file():
        cmds.append("scripts/run_tests.sh")
    pkg_text = _read_text_limited(root / "package.json")
    if pkg_text:
        try:
            pkg = json.loads(pkg_text)
        except ValueError:
            pkg = None
        scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
        if isinstance(scripts, dict):
            manager = next((pm for lock, pm in _JS_LOCKFILES if (root / lock).is_file()), "npm")
            cmds.extend(f"{manager} run {name}" for name in _VERIFY_TARGETS if name in scripts)
    if (root / "pytest.ini").is_file() or "[tool.pytest" in _read_text_limited(root / "pyproject.toml"):
        cmds.append("pytest")
    makefile = _read_text_limited(root / "Makefile")
    if makefile:
        cmds.extend(
            f"make {name}" for name in _VERIFY_TARGETS
            if re.search(rf"^{re.escape(name)}\s*:", makefile, re.MULTILINE)
        )
    return list(dict.fromkeys(cmds))[:_MAX_VERIFY]


# ── Index-Caches ─────────────────────────────────────────────────────────────


def _index_info(folder: str) -> dict[str, Any]:
    """Cache-Dateien, die code_intel fuer diesen Ordner-Hash anlegt."""
    root = Path(folder).expanduser()
    h = _hash12(str(root))
    symidx = _symidx_info(plugin_data_dir() / "cache" / f"symidx_{h}.json")
    search_db = _file_info(_search_dir() / f"search_{h}.db")
    graph_db = _file_info(plugin_data_dir() / "code_graph" / f"graph_{h}.db")
    callgraph_db = _file_info(_callgraph_dir() / f"callgraph_{h}.db")
    total = sum(int(part["bytes"]) for part in (symidx, search_db, graph_db, callgraph_db) if part["exists"])
    return {
        "path": str(root), "hash": h, "bytes": total,
        "symidx": symidx, "search_db": search_db, "graph_db": graph_db, "callgraph_db": callgraph_db,
    }


# ── bughunt-Sessions und plan_follow-Plaene ──────────────────────────────────


def _load_bughunt_sessions() -> list[dict[str, Any]]:
    """Sessions als [{session_id, project, findings, open_findings, status, started_at}];
    kaputte Dateien werden uebersprungen."""
    out: list[dict[str, Any]] = []
    try:
        files = sorted(_sessions_dir().glob("*.json"))
    except OSError:
        return out
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        project = data.get("project")
        if not isinstance(project, str) or not project.strip():
            continue
        findings = data.get("findings")
        total = 0
        open_count = 0
        if isinstance(findings, list):
            for finding in findings:
                total += 1
                status = str(finding.get("status") or "open").lower() if isinstance(finding, dict) else "open"
                if status not in _BUGHUNT_CLOSED:
                    open_count += 1
        out.append({
            "session_id": str(data.get("session_id") or path.stem),
            "project": project,
            "findings": total,
            "open_findings": open_count,
            "status": str(data.get("status") or "").lower(),
            "started_at": str(data.get("started_at") or ""),
        })
    return out


def _load_plans() -> list[dict[str, Any]]:
    """Plaene als [{plan_id, goal, repos, finished, done, total_tasks, current_task, created}];
    kaputte Dateien werden uebersprungen."""
    out: list[dict[str, Any]] = []
    try:
        files = sorted(_plans_dir().glob("*.json"))
    except OSError:
        return out
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        repos: list[str] = []
        raw_repos = data.get("repos")
        if isinstance(raw_repos, list):
            repos.extend(r for r in raw_repos if isinstance(r, str) and r.strip())
        single = data.get("repo")
        if isinstance(single, str) and single.strip():
            repos.append(single)
        if not repos:
            continue
        raw_tasks = data.get("tasks")
        tasks: dict[str, Any] = raw_tasks if isinstance(raw_tasks, dict) else {}
        task_statuses = [str(t.get("status") or "pending").lower() for t in tasks.values() if isinstance(t, dict)]
        status = str(data.get("status") or "").lower()
        finished = status in _PLAN_FINISHED_STATUSES or (
            bool(task_statuses) and all(s in _PLAN_CLOSED_TASKS for s in task_statuses)
        )
        out.append({
            "plan_id": str(data.get("plan_id") or path.stem),
            "goal": str(data.get("goal") or ""),
            "repos": repos,
            "finished": finished,
            "done": sum(1 for s in task_statuses if s in _PLAN_CLOSED_TASKS),
            "total_tasks": sum(1 for t in tasks.values() if isinstance(t, dict)),
            "current_task": data.get("current_task") if isinstance(data.get("current_task"), str) else None,
            "created": str(data.get("created") or data.get("created_at") or ""),
        })
    return out


def _bughunt_counts_for(folders: Iterable[str], sessions: Iterable[dict[str, Any]]) -> dict[str, int]:
    folders = list(folders)
    total = findings = open_findings = 0
    for session in sessions:
        project = session.get("project")
        if not isinstance(project, str):
            continue
        if any(_folder_owns(folder, project) for folder in folders):
            total += 1
            findings += int(session.get("findings", 0))
            open_findings += int(session.get("open_findings", 0))
    return {"sessions": total, "findings": findings, "open_findings": open_findings}


def _plan_counts_for(folders: Iterable[str], plans: Iterable[dict[str, Any]]) -> dict[str, int]:
    folders = list(folders)
    total = open_count = 0
    for plan in plans:
        repos = plan.get("repos") or []
        if any(_folder_owns(folder, repo) for folder in folders for repo in repos):
            total += 1
            if not plan.get("finished"):
                open_count += 1
    return {"total": total, "open": open_count}


def _plan_detail_for(folders: Iterable[str], plans: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Offene Plaene zuerst (neueste zuerst), Deckel ``_DETAIL_LIMIT``."""
    folders = list(folders)
    matched = [
        plan for plan in plans
        if any(_folder_owns(folder, repo) for folder in folders for repo in (plan.get("repos") or []))
    ]
    matched.sort(key=lambda p: str(p.get("created") or ""), reverse=True)
    matched.sort(key=lambda p: bool(p.get("finished")))
    items = [
        {
            "plan_id": plan.get("plan_id"),
            "goal": plan.get("goal"),
            "finished": bool(plan.get("finished")),
            "current_task": plan.get("current_task"),
            "done": int(plan.get("done", 0)),
            "total_tasks": int(plan.get("total_tasks", 0)),
            "created": plan.get("created"),
        }
        for plan in matched[:_DETAIL_LIMIT]
    ]
    return {
        "total": len(matched),
        "limit": _DETAIL_LIMIT,
        "truncated": len(matched) > _DETAIL_LIMIT,
        "items": items,
    }


def _bughunt_detail_for(folders: Iterable[str], sessions: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Sessions zu einem Projekt (neueste zuerst), Deckel ``_DETAIL_LIMIT``."""
    folders = list(folders)
    matched = []
    for session in sessions:
        project = session.get("project")
        if not isinstance(project, str):
            continue
        if any(_folder_owns(folder, project) for folder in folders):
            matched.append(session)
    matched.sort(key=lambda s: str(s.get("started_at") or ""), reverse=True)
    items = [
        {
            "session_id": session.get("session_id"),
            "status": session.get("status"),
            "started_at": session.get("started_at"),
            "findings": int(session.get("findings", 0)),
            "open_findings": int(session.get("open_findings", 0)),
        }
        for session in matched[:_DETAIL_LIMIT]
    ]
    return {
        "total": len(matched),
        "limit": _DETAIL_LIMIT,
        "truncated": len(matched) > _DETAIL_LIMIT,
        "items": items,
    }


# ── Status je Projekt ────────────────────────────────────────────────────────


def project_status(
    project: dict[str, Any],
    *,
    git_runner: Optional[Callable[[list[str], str], str]] = None,
    sessions: Optional[list[dict[str, Any]]] = None,
    plans: Optional[list[dict[str, Any]]] = None,
    active_id: Optional[str] = None,
) -> dict[str, Any]:
    """Status-Dokument eines Projekts (siehe Modul-Docstring fuer die Felder)."""
    runner = git_runner or _default_git_runner
    folders = _folder_paths(project)
    primary = project.get("primary_path") if isinstance(project.get("primary_path"), str) else None
    if not primary and folders:
        primary = folders[0]
    fact_folder: Optional[str] = None
    for candidate in ([primary] if primary else []) + folders:
        try:
            if candidate and Path(candidate).is_dir():
                fact_folder = candidate
                break
        except OSError:
            continue
    version = _detect_version(fact_folder) if fact_folder else {"value": None, "source": None}
    stack = _detect_stack(fact_folder) if fact_folder else {"languages": [], "manifests": []}
    verify = _detect_verify_commands(fact_folder) if fact_folder else []
    index_folders = [_index_info(folder) for folder in folders]
    index_bytes = sum(int(entry["bytes"]) for entry in index_folders)
    sessions_list = sessions if sessions is not None else _load_bughunt_sessions()
    plans_list = plans if plans is not None else _load_plans()
    return {
        "id": project.get("id"),
        "slug": project.get("slug"),
        "name": project.get("name"),
        "description": project.get("description"),
        "archived": bool(project.get("archived")),
        "active": bool(active_id and project.get("id") == active_id),
        "source": project.get("source"),
        "folders": folders,
        "primary_path": primary or None,
        "git": _git_section(folders, runner),
        "version": version,
        "stack": stack,
        "verify_commands": verify,
        "index": {"bytes": index_bytes, "folders": index_folders},
        "bughunt": _bughunt_counts_for(folders, sessions_list),
        "plans": _plan_counts_for(folders, plans_list),
        "plans_detail": _plan_detail_for(folders, plans_list),
        "bughunt_detail": _bughunt_detail_for(folders, sessions_list),
        "cache_mb": round(index_bytes / 1_000_000, 2),
    }


# ── Gesamtliste mit TTL-Cache ────────────────────────────────────────────────

_CACHE: dict[str, Any] = {"key": None, "at": 0.0, "value": None}
_CACHE_LOCK = threading.Lock()


def reset_cache() -> None:
    """TTL-Cache leeren (Tests, manueller Refresh)."""
    with _CACHE_LOCK:
        _CACHE.update({"key": None, "at": 0.0, "value": None})


def _load_bridge() -> Any:
    """``projects_bridge.py`` aus demselben Ordner per Pfad laden."""
    path = Path(__file__).with_name("projects_bridge.py")
    spec = importlib.util.spec_from_file_location("code_intel_projects_bridge_for_status", path)
    if spec is None or spec.loader is None:  # pragma: no cover - nur bei kaputtem Repo
        raise ImportError(f"projects_bridge.py nicht ladbar: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cache_key(
    projects: list[dict[str, Any]],
    active_id: Optional[str],
    include_archived: bool,
    custom_runner: bool,
) -> tuple[Any, ...]:
    return (
        tuple((p.get("slug"), tuple(_folder_paths(p)), bool(p.get("archived"))) for p in projects),
        active_id,
        include_archived,
        custom_runner,
        _sessions_dir().as_posix(),
        _plans_dir().as_posix(),
        _search_dir().as_posix(),
        _callgraph_dir().as_posix(),
        plugin_data_dir().as_posix(),
    )


def build_projects_status(
    projects: Optional[list[dict[str, Any]]] = None,
    *,
    include_archived: bool = False,
    active_id: Optional[str] = None,
    git_runner: Optional[Callable[[list[str], str], str]] = None,
    cache_ttl: float = CACHE_TTL_S,
) -> dict[str, Any]:
    """Status aller Projekte: {projects, active_slug, count, generated_at, cache}.

    ``projects=None`` holt die Liste ueber die Projekt-Bridge (Hermes/Fallback).
    TTL-Cache (Default 60 s) gilt fuer identische Eingaben; ``cache_ttl=0`` umgeht ihn.
    """
    if projects is None:
        bridge = _load_bridge()
        projects = bridge.list_projects(include_archived=include_archived)
        if active_id is None:
            active_id = bridge.get_active_id()
    projects = list(projects or [])
    key = _cache_key(projects, active_id, include_archived, git_runner is not None)
    now = time.time()
    if cache_ttl > 0:
        with _CACHE_LOCK:
            if _CACHE["key"] == key and _CACHE["value"] is not None and now - _CACHE["at"] < cache_ttl:
                cached = dict(_CACHE["value"])
                cached["cache"] = {"hit": True, "age_s": round(now - _CACHE["at"], 1)}
                return cached
    sessions = _load_bughunt_sessions()
    plans = _load_plans()
    statuses = [
        project_status(p, git_runner=git_runner, sessions=sessions, plans=plans, active_id=active_id)
        for p in projects
    ]
    active_slug = next((s["slug"] for s in statuses if s.get("active")), None)
    result: dict[str, Any] = {
        "projects": statuses,
        "active_slug": active_slug,
        "count": len(statuses),
        "generated_at": now,
    }
    if cache_ttl > 0:
        with _CACHE_LOCK:
            _CACHE.update({"key": key, "at": now, "value": result})
    out = dict(result)
    out["cache"] = {"hit": False, "age_s": 0.0}
    return out
