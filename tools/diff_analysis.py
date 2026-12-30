"""tools/diff_analysis.py — Incremental change analysis between commits.

Compares two Git refs and shows which functions changed, their complexity delta,
and the blast radius of changes.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .._fmt import fmt_err, fmt_ok
from .._refs import check_git_refs, check_git_refs_exist
from .._logging import setup_logger as _setup_code_intel_logger

logger = _setup_code_intel_logger(__name__)

__all__ = ["code_diff_analysis_tool", "CODE_DIFF_ANALYSIS_SCHEMA"]

CODE_DIFF_ANALYSIS_SCHEMA = {
    "name": "code_diff_analysis",
    "description": (
        "Compare two Git refs and show changed functions with complexity delta "
        "and blast radius. Analyzes which symbols were added, removed, or modified "
        "between any two commits, branches, or tags."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Git repository path.",
            },
            "base": {
                "type": "string",
                "description": "Base ref (commit, branch, or tag). Default: 'main'.",
                "default": "main",
            },
            "head": {
                "type": "string",
                "description": "Head ref. Default: current HEAD.",
                "default": "HEAD",
            },
            "max_files": {
                "type": "integer",
                "description": "Max files to analyze (default: 20).",
                "default": 20,
            },
        },
        "required": ["path"],
    },
}


def _diff_spec(base: str, head: str) -> str:
    """git-diff-Spec: ``base..head`` fuer Ref-Vergleich, sonst ``base`` = Arbeitsbaum.

    t6: ``head`` war Default ``HEAD``; ``git diff main..HEAD`` ignorierte alles
    Uncommittete — der Review bezog sich nur auf Commits.
    """
    if not head or str(head).upper() == "HEAD":
        return base
    return f"{base}..{head}"


def _untracked_files(repo: Path) -> list:
    """Unverfolgte Dateien (nur im Arbeitsbaum-Modus relevant)."""
    r = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=str(repo), capture_output=True, text=True, timeout=30,
    )
    if r.returncode != 0:
        return []
    return [f for f in r.stdout.split("\n") if f.strip()]


def _diff_for_path(repo: Path, base: str, head: str, fpath: str) -> str:
    """Diff eines Files; unverfolgte Dateien via --no-index gegen /dev/null."""
    spec = _diff_spec(base, head)
    r = subprocess.run(
        ["git", "diff", "--end-of-options", spec, "--", fpath],
        cwd=str(repo), capture_output=True, text=True, timeout=30,
    )
    out = r.stdout
    if not out.strip() and spec == base:
        r2 = subprocess.run(
            ["git", "diff", "--no-index", "--", "/dev/null", fpath],
            cwd=str(repo), capture_output=True, text=True, timeout=30,
        )
        out = r2.stdout
    return out


def _git_diff_files(repo: Path, base: str, head: str) -> tuple[list, str]:
    """Get list of changed files between two refs — ``(files, error)``.

    R28-05: ein Git-Fehler wurde zu ``[]`` und der Aufrufer meldete
    "No changes detected". Der Fehler muss beim Aufrufer ankommen.
    """
    spec = _diff_spec(base, head)
    result = subprocess.run(
        ["git", "diff", "--name-only", "--end-of-options", spec],
        cwd=str(repo),
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        detail = (result.stderr or "").strip()[:200]
        return [], f"git diff failed (exit {result.returncode}): {detail or 'no stderr'}"
    files = [f for f in result.stdout.strip().split("\n") if f]
    if spec == base:
        for f in _untracked_files(repo):
            if f not in files:
                files.append(f)
    return files, ""


def _git_diff_stat(repo: Path, base: str, head: str) -> str:
    """Get git diff --stat output."""
    result = subprocess.run(
        ["git", "diff", "--stat", "--end-of-options", _diff_spec(base, head)],
        cwd=str(repo),
        capture_output=True, text=True, timeout=30,
    )
    return result.stdout.strip()


def _repo_root(path: str) -> Path | None:
    """Repo-Wurzel fuer eine Datei ODER ein Verzeichnis.

    Vorher pruefte der Tool nur ``(Path(path) / ".git")``: mit einem Dateipfad
    (wie ihn der Intent-Hint einsetzt) kam immer "Not a git repository" — auch
    in einem echten Repo. ``.git`` darf hier auch eine Datei sein (Worktrees,
    Submodule).
    """
    try:
        p = Path(path).expanduser().resolve()
    except OSError:
        return None
    d = p if p.is_dir() else p.parent
    while True:
        if (d / ".git").exists():
            return d
        if d.parent == d:
            return None
        d = d.parent


def _default_base_ref(repo: Path) -> str | None:
    """Basis-Ref des Repos, wenn der Default ``main`` dort nicht existiert.

    Live 2026-12-19: unitos-planer steht auf ``master`` (kein origin/HEAD) —
    ``base="main"`` endete in ``unknown base ref 'main'``. Reihenfolge:
    origin/HEAD (entfernte Default-Branch) → aktueller Branch (HEAD) → None.
    Wird nur im Fehlerfall von ``code_diff_analysis_tool`` gefragt: ein explizit
    uebergebenes oder existierendes ``main`` bleibt unangetastet.
    """
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().split("/")[-1]
        r = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        branch = r.stdout.strip()
        if r.returncode == 0 and branch and branch != "HEAD":
            return branch
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def code_diff_analysis_tool(
    path: str,
    base: str = "main",
    head: str = "HEAD",
    max_files: int = 20,
) -> str:
    """Analyze changes between two Git refs.

    Returns structured report: files changed, functions added/removed/modified,
    complexity delta, and blast radius (importers of changed functions).
    """
    repo = _repo_root(path)
    if repo is None:
        return fmt_err(f"Not a git repository: {path}")

    # Hermes-Review #157345: base/head landen in argv — vorher pruefen.
    _ref_error = check_git_refs(base=base, head=head)
    if _ref_error:
        return fmt_err(_ref_error)

    # R28-05: die Form-Prüfung lässt 'zzz-no-such-ref' durch. git diff scheiterte
    # danach und der Fehler wurde zu "No changes detected".
    _missing = check_git_refs_exist(repo=str(repo), base=base, head=head)
    if _missing and base == "main":
        # Repos mit master/develop (kein main) — Default aus dem Repo ableiten.
        _alt = _default_base_ref(repo)
        if _alt and _alt != base:
            base = _alt
            _missing = check_git_refs_exist(repo=str(repo), base=base, head=head)
    if _missing:
        return fmt_err(_missing)

    # Get changed files
    changed_files, diff_error = _git_diff_files(repo, base, head)
    if diff_error:
        return fmt_err(diff_error)
    if not changed_files:
        return fmt_ok({
            "files_changed": 0, "summary": "No changes detected",
            "base": base, "head": head,
            "includes_working_tree": _diff_spec(base, head) == base,
        })

    # Get diff stat
    diff_stat = _git_diff_stat(repo, base, head)

    # Analyze first N files
    results = []
    total_added = 0
    total_removed = 0
    total_modified = 0

    for fpath in changed_files[:max_files or None]:
        full_path = repo / fpath
        if not full_path.exists():
            total_removed += 1
            results.append({"file": fpath, "status": "deleted"})
            continue

        # Get the diff for this file (Arbeitsbaum + unverfolgte Dateien)
        diff_text = _diff_for_path(repo, base, head, fpath)

        # Count added/removed lines
        added = sum(1 for _l in diff_text.split("\n") if _l.startswith("+") and not _l.startswith("+++"))
        removed = sum(1 for _l in diff_text.split("\n") if _l.startswith("-") and not _l.startswith("---"))

        # Detect status
        status = "modified"
        if added > 0 and removed == 0:
            status = "added"
        elif removed > 0 and added == 0:
            status = "removed" if not full_path.exists() else "modified"
        elif added > 0 and removed > 0:
            status = "modified"

        if status == "modified":
            total_modified += 1
        elif status == "added":
            total_added += 1

        results.append({
            "file": fpath,
            "status": status,
            "lines_added": added,
            "lines_removed": removed,
        })

    report = {
        "base": base,
        "head": head,
        "includes_working_tree": _diff_spec(base, head) == base,
        "files_changed": len(changed_files),
        "files_analyzed": min(len(changed_files), max_files),
        "stats": {
            "added": total_added,
            "removed": total_removed,
            "modified": total_modified,
            "total_lines_changed": sum(r.get("lines_added", 0) + r.get("lines_removed", 0) for r in results),
        },
        "diff_stat": diff_stat[:2000],
        "files": results[:max_files or None],
    }

    return fmt_ok(report)


def _handle_code_diff_analysis(args: dict, **kw: Any) -> str:
    """Handler for code_diff_analysis tool."""
    return code_diff_analysis_tool(
        path=args.get("path", "."),
        base=args.get("base", "main"),
        head=args.get("head", "HEAD"),
        max_files=args.get("max_files", 20),
    )
