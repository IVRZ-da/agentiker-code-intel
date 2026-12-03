"""R24-04: iter_source_files folgte Symlinks aus dem Repo heraus."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))


class TestSymlinks:
    def test_link_nach_draussen_wird_uebersprungen(self, tmp_path: Path):
        from code_intel._paths import iter_source_files

        repo = tmp_path / "repo"
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
        outside = tmp_path / "outside.py"
        outside.write_text("geheim = 1\n", encoding="utf-8")
        os.symlink(outside, repo / "src" / "link.py")

        got = [p.name for p in iter_source_files(repo, "*.py")]
        assert got == ["a.py"], got

    def test_link_im_repo_bleibt(self, tmp_path: Path):
        from code_intel._paths import iter_source_files

        repo = tmp_path / "repo"
        (repo / "src").mkdir(parents=True)
        real = repo / "src" / "real.py"
        real.write_text("x = 1\n", encoding="utf-8")
        os.symlink(real, repo / "src" / "alias.py")

        got = sorted(p.name for p in iter_source_files(repo, "*.py"))
        assert got == ["alias.py", "real.py"], got


class TestScanSemantik:
    def test_build_ausgabe_bleibt_draussen(self, tmp_path: Path):
        from code_intel._paths import iter_source_files

        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
        (tmp_path / "node_modules").mkdir()
        (tmp_path / "node_modules" / "dep.py").write_text("y = 2\n", encoding="utf-8")

        got = [p.name for p in iter_source_files(tmp_path, "*.py")]
        assert got == ["a.py"], got
