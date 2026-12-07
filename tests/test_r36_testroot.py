"""R36-04: Test-Root ortsunabhaengig.

Die Tests setzten ``sys.path.insert(0, parents[2])``. Das stimmt nur in
/home/jo/dev/plugins/code_intel; in einem git worktree zeigt der Index ins Leere
und jeder Test endet als ERROR — ein Vakuum-Lauf war so nicht moeglich (R36-04).
Seit 0.6.97 sucht ``tests/conftest.py`` das Verzeichnis mit ``plugin.yaml``.
"""
from __future__ import annotations

import pathlib

import conftest


class TestPluginRootDiscovery:
    def test_root_is_the_plugin_directory(self):
        assert conftest.PLUGIN_ROOT.name == "code_intel", conftest.PLUGIN_ROOT
        assert (conftest.PLUGIN_ROOT / "plugin.yaml").is_file()

    def test_root_sits_on_sys_path_parent(self):
        import sys

        assert str(conftest.PLUGINS_DIR) in sys.path
        assert conftest.PLUGINS_DIR == conftest.PLUGIN_ROOT.parent

    def test_import_uses_this_root(self):
        import code_intel

        loaded = pathlib.Path(code_intel.__file__).resolve()
        assert conftest.PLUGIN_ROOT.resolve() in loaded.parents, loaded

    def test_finder_walks_up_to_the_marker(self, tmp_path):
        """Simuliert einen Worktree: plugin.yaml drei Ebenen ueber tests/."""
        root = tmp_path / "worktree"
        (root / "tests").mkdir(parents=True)
        (root / "plugin.yaml").write_text("name: code_intel\nversion: 0.0.0\n")
        assert conftest._find_plugin_root(root / "tests") == root

    def test_finder_falls_back_without_marker(self, tmp_path):
        weird = tmp_path / "no-marker" / "tests"
        weird.mkdir(parents=True)
        assert conftest._find_plugin_root(weird) == weird.parent


class TestNoParentIndexGuessing:
    def test_r35_tests_do_not_guess_the_root(self):
        here = pathlib.Path(__file__).resolve().parent
        offenders = [
            f.name for f in sorted(here.glob("test_r35_*.py"))
            if "parents[2]" in f.read_text()
        ]
        assert offenders == [], f"weiter mit parents[2]: {offenders}"
