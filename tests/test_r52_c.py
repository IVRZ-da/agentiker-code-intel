"""Runde 52 Welle C — Sammel-Scans und Skipped-Behandlung.

Regressionstests zu R52-08 (skipped nach Filtern), R52-09 (endungsloser FIFO),
R52-12 (unlesbare regulaere Dateien), R52-14 (search_by_error max_files),
R52-19 (unused functions skipped), R52-23 (timeout), R52-25 (not_regular-Label)
und R52-27 (unbekannte language).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _mkfifo(path: Path) -> None:
    try:
        os.mkfifo(path)
    except (OSError, AttributeError):
        pytest.skip("kein mkfifo verfuegbar")


def _source_tree(tmp_path: Path, fifo_name: str = "weird.py") -> Path:
    (tmp_path / "a.py").write_text(
        "def a():\n    raise ValueError('x')\n\n\ndef b():\n    return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text(
        "def c():\n    raise ValueError('y')\n\n\ndef d():\n    return 2\n",
        encoding="utf-8",
    )
    _mkfifo(tmp_path / fifo_name)
    return tmp_path


# ── R52-08: skipped erst nach Generated-/Exclude-/Endungsfilter ────────────


def test_paths_skipped_only_for_real_candidates(tmp_path: Path):
    from code_intel._paths import iter_source_files

    tree = _source_tree(tmp_path)
    node = tree / "node_modules"
    node.mkdir()
    _mkfifo(node / "dep.py")
    git = tree / ".git"
    git.mkdir()
    _mkfifo(git / "hook.py")
    _mkfifo(tree / "pipe.txt")
    os.symlink(tree / "nirgends.py", tree / "broken.py")

    exts = {".py"}

    def wanted(p: Path) -> bool:
        if p.suffix.lower() in exts:
            return True
        return p.suffix == "" and not p.is_file()

    skipped: list = []
    files = iter_source_files(tree, "*", skipped=skipped, predicate=wanted)
    assert sorted(p.name for p in files) == ["a.py", "b.py"]
    assert sorted(Path(s).name for s in skipped) == ["weird.py"]


def test_export_no_false_partial_for_excluded_and_pipe_txt(tmp_path: Path):
    tree = _source_tree(tmp_path, fifo_name="pipe.txt")
    node = tree / "node_modules"
    node.mkdir()
    _mkfifo(node / "dep.py")
    os.symlink(tree / "nirgends.py", tree / "broken.py")

    from code_intel.tools.export import code_export_tool

    data = _json(code_export_tool(path=str(tree)))
    assert "files_skipped" not in data, data
    assert data.get("status") != "partial", data
    assert data.get("total_symbols", 0) >= 2, data


def test_ops_ignore_excluded_fifo_pipe_txt_and_broken_symlink(tmp_path: Path):
    tree = _source_tree(tmp_path, fifo_name="pipe.txt")
    node = tree / "node_modules"
    node.mkdir()
    _mkfifo(node / "dep.py")
    os.symlink(tree / "nirgends.py", tree / "broken.py")

    from code_intel.tools.duplicates_extractor import code_duplicates_tool
    from code_intel.tools.export import code_export_tool
    from code_intel.tools.search_by_error import code_search_by_error_tool
    from code_intel.tools.symbols import code_symbols_tool
    from code_intel.tools.unused import code_unused_finder_tool

    outputs = [
        _json(code_export_tool(path=str(tree))),
        _json(code_duplicates_tool(path=str(tree))),
        _json(code_search_by_error_tool(path=str(tree), error="ValueError")),
        _json(code_unused_finder_tool(path=str(tree))),
        _json(code_symbols_tool(path=str(tree))),
    ]
    for data in outputs:
        assert "files_skipped" not in data, data
        assert "file_errors" not in data, data
        assert data.get("status") != "partial", data


# ── R52-09 + R52-25: endungsloser FIFO, Label not_regular ──────────────────


def test_ops_report_extensionless_fifo_as_not_regular(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool
    from code_intel.tools.export import code_export_tool
    from code_intel.tools.search_by_error import code_search_by_error_tool
    from code_intel.tools.symbols import code_symbols_tool
    from code_intel.tools.unused import code_unused_finder_tool

    tree = _source_tree(tmp_path, fifo_name="weird")
    calls = [
        lambda: code_export_tool(path=str(tree)),
        lambda: code_duplicates_tool(path=str(tree)),
        lambda: code_search_by_error_tool(path=str(tree), error="ValueError"),
        lambda: code_unused_finder_tool(path=str(tree)),
        lambda: code_symbols_tool(path=str(tree)),
    ]
    for call in calls:
        data = _json(call())
        assert data.get("files_skipped") == 1, data
        assert data.get("skipped") == {"not_regular": 1}, data
        assert data.get("status") == "partial", data
        assert "NICHT vollstaendig" in (data.get("warning") or ""), data
        assert "unreadable" not in json.dumps(data.get("skipped"), ensure_ascii=False)


def test_ops_do_not_count_pipe_txt_as_skipped(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool
    from code_intel.tools.export import code_export_tool
    from code_intel.tools.search_by_error import code_search_by_error_tool
    from code_intel.tools.unused import code_unused_finder_tool

    tree = _source_tree(tmp_path, fifo_name="pipe.txt")
    for call in (
        lambda: code_export_tool(path=str(tree)),
        lambda: code_duplicates_tool(path=str(tree)),
        lambda: code_search_by_error_tool(path=str(tree), error="ValueError"),
        lambda: code_unused_finder_tool(path=str(tree)),
    ):
        data = _json(call())
        assert "files_skipped" not in data, data
        assert data.get("status") != "partial", data


# ── R52-12: unlesbare regulaere Dateien ─────────────────────────────────────


@pytest.fixture()
def unreadable_tree(tmp_path: Path):
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root ignoriert chmod 000")
    (tmp_path / "good.py").write_text(
        "import os\n\n\ndef good():\n    return 1\n", encoding="utf-8"
    )
    secret = tmp_path / "secret.py"
    secret.write_text("def secret():\n    return 2\n", encoding="utf-8")
    secret.chmod(0)
    try:
        yield tmp_path
    finally:
        secret.chmod(0o644)


def test_export_reports_unreadable_regular_file(unreadable_tree: Path):
    from code_intel.tools.export import code_export_tool

    data = _json(code_export_tool(path=str(unreadable_tree)))
    assert data.get("file_errors") == 1, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data
    assert data.get("total_symbols") == 1, data


def test_symbols_reports_unreadable_regular_file(unreadable_tree: Path):
    from code_intel.tools.symbols import code_symbols_tool

    data = _json(code_symbols_tool(path=str(unreadable_tree)))
    assert data.get("file_errors") == 1, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data
    assert data.get("total_symbols") == 1, data


def test_duplicates_reports_unreadable_regular_file(unreadable_tree: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    data = _json(code_duplicates_tool(path=str(unreadable_tree)))
    assert data.get("file_errors") == 1, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data
    assert data.get("files_scanned") == 1, data


def test_search_by_error_reports_unreadable_regular_file(unreadable_tree: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    data = _json(code_search_by_error_tool(path=str(unreadable_tree), error="ValueError"))
    assert data.get("file_errors") == 1, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data
    assert data.get("files_scanned") == 1, data


def test_unused_reports_unreadable_regular_file(unreadable_tree: Path):
    from code_intel.tools.unused import code_unused_finder_tool

    data = _json(code_unused_finder_tool(path=str(unreadable_tree)))
    assert data.get("file_errors") == 1, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data


# ── R52-14: search_by_error max_files ───────────────────────────────────────


def test_search_by_error_max_files_marks_truncation(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    for i in range(3):
        (tmp_path / f"f{i}.py").write_text(
            "raise ValueError('x')\n", encoding="utf-8"
        )
    data = _json(code_search_by_error_tool(path=str(tmp_path), error="ValueError", max_files=1))
    assert data.get("status") == "partial", data
    assert data.get("files_available") == 3, data
    assert data.get("max_files_reached") is True, data
    assert data.get("truncated", {}).get("dropped") == 2, data
    assert data.get("files_scanned") == 1, data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data


# ── R52-19: unused functions skipped ────────────────────────────────────────


def test_unused_functions_reports_skipped_fifo(tmp_path: Path):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "a.py").write_text(
        "def dead_unused():\n    return 1\n", encoding="utf-8"
    )
    _mkfifo(tmp_path / "weird.py")
    data = _json(code_unused_finder_tool(path=str(tmp_path), kinds=["functions"]))
    assert data.get("files_skipped") == 1, data
    assert data.get("skipped") == {"not_regular": 1}, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data


def test_unused_both_kinds_deduplicates_skipped_fifo(tmp_path: Path):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "a.py").write_text(
        "def dead_unused():\n    return 1\n", encoding="utf-8"
    )
    _mkfifo(tmp_path / "weird.py")
    data = _json(
        code_unused_finder_tool(path=str(tmp_path), kinds=["imports", "functions"])
    )
    assert data.get("files_skipped") == 1, data
    assert data.get("skipped") == {"not_regular": 1}, data


# ── R52-23: timeout=0/-1 ────────────────────────────────────────────────────


def test_duplicates_negative_timeout_is_error(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    (tmp_path / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    data = _json(code_duplicates_tool(path=str(tmp_path), timeout=-1))
    assert data.get("status") == "error", data
    assert "timeout" in (data.get("error") or "").lower(), data


def test_search_by_error_negative_timeout_is_error(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "a.py").write_text("raise ValueError('x')\n", encoding="utf-8")
    data = _json(code_search_by_error_tool(path=str(tmp_path), error="ValueError", timeout=-1))
    assert data.get("status") == "error", data
    assert "timeout" in (data.get("error") or "").lower(), data


def test_duplicates_zero_timeout_disables_budget(tmp_path: Path):
    """R53-13: timeout=0 heisst 'kein Zeitbudget' (wie der Fehlertext sagt).

    R52-23 hatte den Guard nur fuer negative Werte gesetzt; 0 brach den Scan
    sofort ab (timed_out True, files_scanned 0).
    """
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    (tmp_path / "a.py").write_text(
        "def a():\n    return 1\n\n\ndef b():\n    return 2\n", encoding="utf-8"
    )
    data = _json(code_duplicates_tool(path=str(tmp_path), timeout=0))
    assert data.get("timed_out") is False, data
    assert data.get("files_scanned") == 1, data


def test_search_by_error_zero_timeout_disables_budget(tmp_path: Path):
    """R53-13: timeout=0 liefert den vollstaendigen Scan statt sofortigem Abbruch."""
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "a.py").write_text("raise ValueError('x')\n", encoding="utf-8")
    data = _json(code_search_by_error_tool(path=str(tmp_path), error="ValueError", timeout=0))
    assert data.get("timed_out") is False, data
    assert data.get("files_scanned") == 1, data
    assert data.get("total", 0) >= 1, data


# ── R52-27: unbekannte language ─────────────────────────────────────────────


def test_search_by_error_unknown_language_is_error(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "a.py").write_text("raise ValueError('x')\n", encoding="utf-8")
    data = _json(
        code_search_by_error_tool(path=str(tmp_path), error="ValueError", language="bogus")
    )
    assert data.get("status") == "error", data
    err = data.get("error") or ""
    assert "Unsupported language" in err, data
    assert "python" in err and "typescript" in err, data
    assert "bogus" in err, data


def test_search_by_error_language_aliases(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    py = tmp_path / "a.py"
    py.write_text("raise ValueError('x')\n", encoding="utf-8")
    ts = tmp_path / "b.ts"
    ts.write_text('throw new Error("boom");\n', encoding="utf-8")

    for lang in ("py", "python"):
        data = _json(code_search_by_error_tool(path=str(py), error="ValueError", language=lang))
        assert data.get("status") != "error", data
        assert data.get("total", 0) >= 1, data
    for lang in ("ts", "typescript"):
        data = _json(code_search_by_error_tool(path=str(ts), error="Error", language=lang))
        assert data.get("status") != "error", data
        assert data.get("total", 0) >= 1, data
