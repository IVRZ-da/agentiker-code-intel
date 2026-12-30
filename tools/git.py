"""tools/git.py — Git-based code analysis tools for code_intel plugin.

Tools in this module:
    - code_todo_finder: Scan project for TODO/FIXME/HACK/XXX
    - code_merge_conflict_finder: Find unresolved merge conflict markers
    - code_git_log_symbol: Git log + blame for a symbol
    - code_git_diff_file: Uncommitted git diff
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from .._fmt import fmt_err, fmt_ok

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run_git(cmd: List[str], cwd: str) -> subprocess.CompletedProcess:
    """Run a git command and return the result."""
    try:
        return subprocess.run(
            ["git"] + cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Git command timed out")
    except FileNotFoundError:
        raise RuntimeError("Git not found — is git installed?")


def _find_git_root(path: str) -> Optional[str]:
    """Find the git root directory for a path."""
    target = Path(path).expanduser().resolve()
    if target.is_file() or not target.is_dir():
        target = target.parent
    while not target.exists() and target != target.parent:
        target = target.parent
    try:
        result = _run_git(["rev-parse", "--show-toplevel"], str(target))
        if result.returncode == 0:
            return result.stdout.strip()
        return None
    except (RuntimeError, OSError):
        return None


# ---------------------------------------------------------------------------
# code_todo_finder
# ---------------------------------------------------------------------------

#: Marker, die als Kommentar-Aufgabe zaehlen. Absichtlich ohne "BUG"/"TEMP":
#: beide kommen in Bezeichnern und Prosa vor. Wer sie braucht, uebergibt sie
#: ueber ``include_patterns``.
_TODO_PATTERNS = [
    "TODO",
    "FIXME",
    "HACK",
    "XXX",
    "WORKAROUND",
    "OPTIMIZE",
]

#: Kommentarzeichen der unterstuetzten Sprachen.
_COMMENT_MARKERS = ("#", "//", "/*", "*/", "<!--", "--", ";", "%", "*")

#: Dateitypen ohne Kommentar-Syntax: dort genuegt das Marker-Wort.
_PROSE_EXTENSIONS = (".md", ".txt", ".rst", ".adoc")

#: Default nur Code — Prosa (.md/.txt/.rst/.adoc) ist Rauschen (7d-Messung: 42
#: Treffer, fast alle aus CHANGELOG.md/references/*.md). Doku kommt per
#: ``include_docs=True`` oder explizit in ``include_extensions``.
_EXTENSIONS = [
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rt", ".java",
    ".c", ".cpp", ".h", ".hpp", ".rb", ".php",
    ".yaml", ".yml", ".json", ".toml",
    ".css", ".scss",
]


def _match_marker(text: str, patterns: List[str]) -> Optional[str]:
    """Erstes Marker-Wort mit Wortgrenze in ``text`` (case-sensitive)."""
    for pattern in patterns:
        if re.search(rf"\b{re.escape(pattern)}\b", text):
            return pattern
    return None


def _is_actionable(filepath: str, text: str, marker: str) -> bool:
    """Steht der Marker in einem Kommentar?

    In Code-Dateien muss vor dem Marker ein Kommentarzeichen stehen — sonst
    waere es ein Identifier oder ein String (``return "TODO"``). In Prosa
    (``.md``/``.txt``) genuegt das Wort.
    """
    if filepath.lower().endswith(_PROSE_EXTENSIONS):
        return True
    match = re.search(rf"\b{re.escape(marker)}\b", text)
    if match is None:
        return False
    before = text[: match.start()]
    if not before.strip():
        # Zeile beginnt mit dem Marker (Text-, YAML- oder Kommentarzeile ohne
        # fuehrendes Zeichen) — das ist eine Aufgabe, kein Identifier.
        return True
    return any(marker_char in before for marker_char in _COMMENT_MARKERS)


def code_todo_finder_tool(
    path: str,
    include_patterns: Optional[List[str]] = None,
    include_extensions: Optional[List[str]] = None,
    include_docs: bool = False,
) -> str:
    """Scan a project for TODO/FIXME/HACK/XXX comments.

    Default: Code-Endungen (``_EXTENSIONS``) — Doku (.md/.txt/.rst/.adoc) nur
    mit ``include_docs=True`` oder explizit in ``include_extensions``.
    Uses git grep (if available) or falls back to recursive grep.
    """
    # Typ am Eingang pruefen — vor dem Git-Root-Check, sonst bekommt der
    # Agent "Not inside a git repository" statt des eigentlichen Fehlers.
    # ``include_patterns=[1]`` lief bis in ``re.escape`` und warf TypeError
    # statt fmt_err zu liefern (R7-23).
    for _name, _values in (
        ("include_patterns", include_patterns),
        ("include_extensions", include_extensions),
    ):
        if _values is not None and (
            not isinstance(_values, (list, tuple))
            or not all(isinstance(_v, str) for _v in _values)
        ):
            return fmt_err(f"{_name} must be a list of strings.")

    # R53-08: Muster gingen ungeprueft in ``git grep -E``; ein kaputtes Muster
    # oder ein leeres lieferte "Keine TODOs" (rc != 0 galt als leeres Ergebnis)
    # bzw. matchte JEDE Zeile (leeres Muster -> ``\\b()\\b``).
    if include_patterns is not None:
        if not include_patterns:
            return fmt_err(
                "include_patterns is an empty list — omit the field to use the "
                "default TODO/FIXME/HACK/XXX/WORKAROUND patterns."
            )
        for _pattern in include_patterns:
            if not isinstance(_pattern, str) or not _pattern.strip():
                return fmt_err(
                    "include_patterns contains an empty pattern — an empty "
                    "pattern matches every line."
                )
            try:
                re.compile(_pattern)
            except re.error as exc:
                return fmt_err(
                    f"Invalid pattern in include_patterns: {_pattern!r} ({exc})"
                )

    git_root = _find_git_root(path)
    if not git_root:
        return fmt_err(f"Not inside a git repository: {path}")

    # R53-31: ein fehlender Pfad im Repository hiess "Not inside a git
    # repository" (der Aufruf landete erst im leeren grep).
    _search_target = Path(path).expanduser()
    if not _search_target.exists():
        return fmt_err(f"Path not found: {path}")

    patterns = include_patterns or _TODO_PATTERNS
    exts = list(include_extensions) if include_extensions else list(_EXTENSIONS)
    if include_docs:
        for _ext in _PROSE_EXTENSIONS:
            if _ext not in exts:
                exts.append(_ext)

    try:
        # Build git grep command: Wortgrenzen, case-sensitive (sonst matcht
        # jedes "todo" in Prosa und jeder Identifier wie _TODO_PATTERNS).
        grep_args = ["grep", "-n", "--no-color", "-E"]
        alternation = "|".join(re.escape(p) for p in patterns)
        grep_args.extend(["-e", rf"\b({alternation})\b"])
        grep_args.append("--")

        # R53-31: der Pfad galt nur fuer den git-root — ``git grep`` lief ueber
        # das ganze Repository. Jetzt als Pathspec (Datei direkt, Verzeichnis
        # mit Endungsfilter darunter).
        try:
            _rel = _search_target.resolve().relative_to(Path(git_root).resolve())
        except ValueError:
            _rel = Path(".")
        _rel_str = "" if str(_rel) == "." else _rel.as_posix()
        if _search_target.is_file():
            grep_args.append(_rel_str or ".")
        else:
            _prefix = f"{_rel_str}/" if _rel_str else ""
            for ext in exts:
                grep_args.append(f"{_prefix}*{ext}")

        result = subprocess.run(
            ["git"] + grep_args,
            cwd=git_root,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return fmt_err(f"Search failed: {e}")

    # R53-08: git grep liefert 1 fuer "kein Treffer"; alles andere (128 =
    # kaputte Regex, 2 = anderer Fehler) ist ein Fehler und kein leeres Ergebnis.
    if result.returncode not in (0, 1):
        _err_text = (result.stderr or "").strip().splitlines()
        _first = _err_text[0][:200] if _err_text else "no stderr"
        return fmt_err(f"git grep failed (exit {result.returncode}): {_first}")
    if result.returncode == 1 or not result.stdout.strip():
        return fmt_ok({
            "path": git_root,
            "total": 0,
            "message": "No TODO/FIXME/HACK comments found",
        })

    # Parse results into structured format
    raw_lines = [ln for ln in result.stdout.strip().split("\n") if ln]
    findings = []
    for line in raw_lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        filepath, line_num, text = parts[0], parts[1], parts[2]
        matched = _match_marker(text, patterns)
        if matched is None:
            continue
        if not _is_actionable(filepath, text, matched):
            continue
        findings.append({
            "file": filepath,
            "line": int(line_num),
            "text": text.rstrip("\n"),   # Originalzeile, nichts entfernt
            "marker": matched,
        })

    # Group by file
    files: Dict[str, list] = {}
    for f in findings:
        files.setdefault(f["file"], []).append({
            "line": f["line"],
            "text": f["text"],
        })

    # R53-21: die stillen Pre-Caps (findings[:200], grouped_by_file je Datei
    # [:10]) verschwiegen 130 von 330 Treffern — der zentrale Ausgabe-Deckel
    # kuerzt jetzt sichtbar und zaehlt dropped/of gegen die volle Liste.
    return fmt_ok({
        "path": git_root,
        "total": len(findings),
        "raw_hits": len(raw_lines),
        "filtered_out": len(raw_lines) - len(findings),
        "files": len(files),
        "findings": findings,
        "grouped_by_file": files,
    })


CODE_TODO_FINDER_SCHEMA = {
    "name": "code_todo_finder",
    "description": (
        "Scan a project for TODO, FIXME, HACK, XXX, and WORKAROUND comments "
        "using git grep. Results are grouped by file with line numbers. "
        "Code files only by default; docs (.md/.txt) need include_docs=true. "
        "Useful for technical debt assessment and code review preparation."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to a file or directory inside the git repository.",
            },
            "include_patterns": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Custom regex patterns to search for (default: TODO, FIXME, HACK, XXX, WORKAROUND, KNOWN BUG).",
            },
            "include_extensions": {
                "type": "array",
                "items": {"type": "string"},
                "description": "File extensions to include (default: code only — .py, .ts, .js, .go, .rs, .yaml …; docs only if listed here).",
            },
            "include_docs": {
                "type": "boolean",
                "description": "Also scan prose files (.md, .txt, .rst, .adoc) — off by default (doc noise).",
            },
        },
        "required": ["path"],
    },
}


# ---------------------------------------------------------------------------
# code_merge_conflict_finder
# ---------------------------------------------------------------------------


def code_merge_conflict_finder_tool(path: str) -> str:
    """Find unresolved merge conflict markers (<<<<<<<, =======, >>>>>>>).

    Uses git grep for speed.
    """
    git_root = _find_git_root(path)
    if not git_root:
        return fmt_err(f"Not inside a git repository: {path}")

    try:
        result = subprocess.run(
            ["git", "grep", "-n", "--no-color",
             "-e", "^<<<<<<<", "-e", "^=======$", "-e", "^>>>>>>>",
             "--"],
            cwd=git_root,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return fmt_err(f"Git grep failed: {e}")

    if result.returncode != 0 or not result.stdout.strip():
        return fmt_ok({
            "path": git_root,
            "total": 0,
            "message": "No merge conflict markers found",
        })

    lines = result.stdout.strip().split("\n")
    markers = []
    for line in lines[:100]:
        parts = line.split(":", 2)
        if len(parts) >= 3:
            markers.append({
                "file": parts[0],
                "line": int(parts[1]),
                "marker": parts[2].strip(),
            })

    files_affected = len(set(m["file"] for m in markers))

    return fmt_err({
        "path": git_root,
        "total": len(markers),
        "files_affected": files_affected,
        "markers": markers,
        "message": f"Found {len(markers)} merge conflict markers in {files_affected} files",
    })


CODE_MERGE_CONFLICT_FINDER_SCHEMA = {
    "name": "code_merge_conflict_finder",
    "description": (
        "Find unresolved merge conflict markers (<<<<<<<, =======, >>>>>>>) "
        "in a git repository using git grep. Returns file:line for each marker. "
        "Use this BEFORE committing to ensure no conflict markers remain."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to a file or directory inside the git repository.",
            },
        },
        "required": ["path"],
    },
}


# ---------------------------------------------------------------------------
# code_git_log_symbol
# ---------------------------------------------------------------------------


def _find_symbol_line(path: str, line: int) -> int:
    """Find the definition line of a symbol at or near the given line.

    Uses a simple heuristic: look backward from the given line to find
    a function/class definition keyword.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return line
    content = target.read_text(encoding="utf-8", errors="replace")
    lines = content.split("\n")
    # Search backward from the given line for a definition
    search_start = min(line - 1, len(lines) - 1)
    for i in range(search_start, -1, -1):
        stripped = lines[i].strip()
        if any(stripped.startswith(kw) for kw in
               ["def ", "class ", "async def ", "func ", "func(",
                "function ", "function(", "pub fn ", "pub fn(",
                "fn ", "fn(", "public ", "private ", "protected "]):
            return i + 1  # 1-based
    return line


def code_git_log_symbol_tool(
    path: str,
    line: int,
    max_count: int = 10,
) -> str:
    """Show git commit history for a symbol.

    Uses 'git log -L' to trace changes to the function/class at the
    given line, plus 'git blame' for the last modifier.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    # R29-02: ein Verzeichnis hat keine Zeile und keine Datei-Historie. Vorher
    # lief `_find_symbol_line` in einen IsADirectoryError, der als rohes
    # "[Errno 21] Is a directory" beim Aufrufer ankam.
    if target.is_dir():
        return fmt_err(
            f"'{path}' is a directory — git_log_symbol braucht eine Datei. "
            'Datei waehlen oder mit code_search op=overview path="<ordner>" '
            "in den Baum schauen."
        )

    git_root = _find_git_root(str(target))
    if not git_root:
        return fmt_err(f"Not inside a git repository: {path}")

    # Find the actual definition line
    def_line = _find_symbol_line(str(target), line)

    try:
        # R17-08: '-L' zusammen mit einem Pathspec lehnt git ab ("-L<range>:<file>
        # cannot be used with pathspec", rc 128). Der Rueckgabecode wurde nicht
        # geprueft, commits blieb immer leer und nur der Blame-Zweig fuellte
        # Daten — die Antwort sah plausibel aus. Der Pfad gehoert in die
        # -L-Angabe, relativ zum Repo, und git laeuft im Repo-Root.
        rel_path = os.path.relpath(str(target), git_root)
        log_result = subprocess.run(
            ["git", "log", "-n", str(max_count), "--format=%H|%an|%ai|%s",
             "-L", f"{def_line},{def_line}:{rel_path}"],
            cwd=git_root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        history_scope = "line"
        if log_result.returncode != 0:
            # -L scheitert z.B. bei Dateien ohne Historie an dieser Zeile.
            # Statt still nichts zu liefern: Datei-Historie, klar benannt.
            log_result = subprocess.run(
                ["git", "log", "-n", str(max_count), "--format=%H|%an|%ai|%s",
                 "--", rel_path],
                cwd=git_root,
                capture_output=True,
                text=True,
                timeout=30,
            )
            history_scope = "file"

        # Git blame for the line
        blame_result = subprocess.run(
            ["git", "blame", "-L", f"{def_line},{def_line}",
             "--porcelain", str(target)],
            cwd=git_root,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return fmt_err(f"Git operation failed: {e}")

    commits = []
    if log_result.returncode == 0 and log_result.stdout.strip():
        for entry in log_result.stdout.strip().split("\n"):
            parts = entry.split("|", 3)
            # R17-08b: `git log -L` gibt den Patch mit aus; jede Zeile mit
            # genug "|" wurde vorher als Commit gelesen (aus "d|e" wurde
            # message "d|e"). Nur echte Header (voller 40-Zeichen-Hash) zaehlen.
            if len(parts) >= 4 and re.fullmatch(r"[0-9a-f]{40}", parts[0]):
                commits.append({
                    "hash": parts[0][:8],
                    "author": parts[1],
                    "date": parts[2],
                    "message": parts[3],
                })

    # Parse blame output for author info
    blame_author = ""
    blame_date = ""
    if blame_result.returncode == 0:
        for bline in blame_result.stdout.split("\n"):
            if bline.startswith("author "):
                blame_author = bline[7:].strip()
            elif bline.startswith("author-time "):
                import datetime
                ts = int(bline[12:].strip())
                blame_date = datetime.datetime.fromtimestamp(ts).isoformat()

    return fmt_ok({
        "path": str(target),
        "symbol_line": def_line,
        "history_scope": history_scope,
        "total_commits": len(commits),
        "commits": commits,
        "last_modified_by": blame_author,
        "last_modified_at": blame_date,
    })


CODE_GIT_LOG_SYMBOL_SCHEMA = {
    "name": "code_git_log_symbol",
    "description": (
        "Show git commit history and blame info for a function/class symbol. "
        "Uses 'git log -L' to trace changes to the symbol and 'git blame' "
        "for the last modifier. Returns commit history with author, date, message. "
        "Use for understanding why a symbol was changed and by whom."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Absolute file path containing the symbol.",
            },
            "line": {
                "type": "integer",
                "description": "1-based line number inside the symbol.",
            },
            "max_count": {
                "type": "integer",
                "description": "Maximum number of commits to return (default: 10).",
                "default": 10,
            },
        },
        "required": ["path", "line"],
    },
}


# ---------------------------------------------------------------------------
# code_git_diff_file
# ---------------------------------------------------------------------------


def code_git_diff_file_tool(
    path: str,
    staged: bool = False,
    context_lines: int = 3,
) -> str:
    """Show uncommitted git diff for a file or entire project.

    Uses 'git diff' to show working tree changes.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")

    git_root = _find_git_root(str(target))
    if not git_root:
        return fmt_err(f"Not inside a git repository: {path}")

    try:
        cmd = ["git", "diff"]
        if staged:
            cmd.append("--cached")
        # R17-07: 'git diff -U 3' ist fuer git ein Pfad/Commit ("mehrdeutiges
        # Argument '3'", rc 128). Der Rueckgabecode wurde nicht geprueft, stdout
        # war leer — der Op meldete dauerhaft "No uncommitted changes" und
        # context_lines/staged waren unerreichbar.
        # R17-07b: ein explizites JSON-null in context_lines ergab int(None)
        # -> TypeError (der except-Block faengt nur TimeoutExpired/OSError).
        cmd.append(f"-U{int(context_lines or 3)}")
        # If path is a file, limit diff to that file
        if target.is_file():
            cmd.extend(["--", str(target)])

        result = subprocess.run(
            cmd, cwd=git_root, capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            return fmt_err(
                f"Git diff failed (exit {result.returncode}): {(result.stderr or '').strip()[:160]}"
            )
    except (subprocess.TimeoutExpired, OSError) as e:
        return fmt_err(f"Git diff failed: {e}")

    diff_text = result.stdout.strip()

    if not diff_text:
        return fmt_ok({
            "path": str(target),
            "staged": staged,
            "has_changes": False,
            "message": "No uncommitted changes",
        })

    # Count changed files and lines
    files_changed = set()
    added = 0
    removed = 0
    for line in diff_text.split("\n"):
        if line.startswith("+++ b/") or line.startswith("--- a/"):
            files_changed.add(line[6:])
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1

    return fmt_ok({
        "path": str(target),
        "staged": staged,
        "has_changes": True,
        "files_changed": len(files_changed),
        "lines_added": added,
        "lines_removed": removed,
        "diff": diff_text[:5000],  # cap diff output
    })


CODE_GIT_DIFF_FILE_SCHEMA = {
    "name": "code_git_diff_file",
    "description": (
        "Show uncommitted git diff for a file or the entire project. "
        "Returns a summary (files changed, lines added/removed) and "
        "the diff text. Use staged=true for staged changes (git diff --cached)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "File or directory path to check for changes.",
            },
            "staged": {
                "type": "boolean",
                "description": "Show staged changes instead of working tree (default: false).",
                "default": False,
            },
            "context_lines": {
                "type": "integer",
                "description": "Lines of context around each change (default: 3).",
                "default": 3,
            },
        },
        "required": ["path"],
    },
}


# ---------------------------------------------------------------------------
# Handler functions for registry dispatch
# ---------------------------------------------------------------------------


def _handle_code_todo_finder(args, **kw):
    return code_todo_finder_tool(
        path=args.get("path", ""),
        include_patterns=args.get("include_patterns"),
        include_extensions=args.get("include_extensions"),
        include_docs=bool(args.get("include_docs", False)),
    )


def _handle_code_merge_conflict_finder(args, **kw):
    return code_merge_conflict_finder_tool(
        path=args.get("path", ""),
    )


def _handle_code_git_log_symbol(args, **kw):
    return code_git_log_symbol_tool(
        path=args.get("path", ""),
        line=args.get("line", 0),
        max_count=args.get("max_count", 10),
    )


def _handle_code_git_diff_file(args, **kw):
    return code_git_diff_file_tool(
        path=args.get("path", ""),
        staged=args.get("staged", False),
        context_lines=args.get("context_lines", 3),
    )


__all__ = [
    "code_todo_finder_tool", "code_merge_conflict_finder_tool",
    "code_git_log_symbol_tool", "code_git_diff_file_tool",
    "CODE_TODO_FINDER_SCHEMA", "CODE_MERGE_CONFLICT_FINDER_SCHEMA",
    "CODE_GIT_LOG_SYMBOL_SCHEMA", "CODE_GIT_DIFF_FILE_SCHEMA",
    "_handle_code_todo_finder", "_handle_code_merge_conflict_finder",
    "_handle_code_git_log_symbol", "_handle_code_git_diff_file",
]
