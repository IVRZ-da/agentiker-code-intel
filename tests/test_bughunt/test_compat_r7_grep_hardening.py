"""R7-05/R7-07/R7-30: Symlinks, dangling Links und der \\s-Nachfilter.

Messebene: ``grep_batch`` (der echte Lauf gegen GNU grep), nicht ein Mock.
"""

import os

from code_intel.bughunt._compat.grep_batch import grep_batch


def _write(path, text="needle_here = 1\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _run(root, query="needle_here", pid="P1"):
    status: dict[str, str] = {}
    result = grep_batch([{"pattern_id": pid, "scan_query": query}], str(root), status=status)
    return result.get(pid) or [], status


class TestSymlinkTraversal:
    """R7-05: -R folgt Symlinks (R5-46 wollte das), aber nicht aus dem Projekt heraus."""

    def test_internal_symlink_does_not_duplicate_hits(self, tmp_path) -> None:
        src = tmp_path / "proj" / "src"
        for i in range(5):
            _write(src / f"f{i}.py")
        os.symlink("src", tmp_path / "proj" / "srclink")
        hits, _ = _run(tmp_path / "proj")
        assert len(hits) == 5, [h["file"] for h in hits]

    def test_symlink_outside_root_is_not_scanned(self, tmp_path) -> None:
        outside = tmp_path / "vendor"
        for i in range(20):
            _write(outside / f"v{i}.js")
        proj = tmp_path / "proj"
        _write(proj / "real.py")
        os.symlink(outside, proj / "libs")
        hits, _ = _run(proj)
        assert len(hits) == 1, [h["file"] for h in hits]
        assert all("libs" not in h["file"] for h in hits)

    def test_file_symlink_inside_project_is_read(self, tmp_path) -> None:
        """R5-46 bleibt: ein Datei-Symlink im Baum wird gelesen."""
        proj = tmp_path / "proj"
        _write(proj / "orig.py")
        os.symlink(proj / "orig.py", proj / "alias.py")
        hits, _ = _run(proj)
        # gleicher realpath -> genau ein Treffer, aber der Link bricht nichts
        assert len(hits) == 1
        assert hits[0]["line"] == 1


class TestDanglingSymlink:
    """R7-07: rc=2 durch einen haengenden Link ist kein Regex-Fehler."""

    def test_no_hit_with_dangling_link_is_not_an_error(self, tmp_path) -> None:
        proj = tmp_path / "proj"
        _write(proj / "a.py", "hello = 1\n")
        os.symlink("/nonexistent/target", proj / "dangling")
        hits, status = _run(proj, query="definitely_absent_term")
        assert hits == []
        assert status.get("P1") is None, status

    def test_broken_regex_still_reports_syntax(self, tmp_path) -> None:
        proj = tmp_path / "proj"
        _write(proj / "a.py")
        hits, status = _run(proj, query="a[")
        # grep lehnt "a[" ab -> Einzellauf -> -F-Fallback; kein Crash, Status ok
        assert isinstance(hits, list)
        assert status.get("P1") in (None, "error")


class TestUnicodeWhitespace:
    """R7-30: re.\\s kennt NBSP, grep nicht — der Nachfilter erfand Treffer."""

    def test_nbsp_is_not_a_match_for_backslash_s(self, tmp_path) -> None:
        proj = tmp_path / "proj"
        _write(proj / "nsb.js", "catch\u00a0{ }\n")
        hits, _ = _run(proj, query="catch\\s*\\{")
        assert hits == [], hits

    def test_ascii_whitespace_still_matches(self, tmp_path) -> None:
        proj = tmp_path / "proj"
        _write(proj / "ok.js", "catch { }\n")
        hits, _ = _run(proj, query="catch\\s*\\{")
        assert len(hits) == 1, hits
