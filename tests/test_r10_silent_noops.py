"""R10-9/R10-20/R10-22: drei stille No-Ops, die wie "sauber" aussahen.

* ``unused_finder kinds=['functions']`` auf einer Datei → ``total_unused: 0``
* ``refactor file_glob='**/*.py'`` → Muster ``**/*.py.py``, 0 Dateien
* ``batch_refactor`` ohne ``file_glob``/``language`` → Default ``**/*.ts``/``ts``
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "a.py").write_text("import os\n\n\ndef f():\n    return 1\n")
    (tmp_path / "b.py").write_text("import sys\n\n\ndef g():\n    return 2\n")
    return tmp_path


class TestUnusedFinderFunctions:
    def test_single_file_is_an_error_for_functions(self, dispatch, project):
        out = json.loads(dispatch["code_review"]({
            "op": "unused_finder", "path": str(project / "a.py"), "kinds": ["functions"],
        }))
        assert out["status"] == "error"
        assert "directory" in out["error"]

    def test_single_file_still_works_for_imports(self, dispatch, project):
        out = json.loads(dispatch["code_review"]({
            "op": "unused_finder", "path": str(project / "a.py"),
        }))
        assert out["status"] == "ok"
        assert out["total_unused"] >= 1

    def test_directory_still_works_for_functions(self, dispatch, project):
        out = json.loads(dispatch["code_review"]({
            "op": "unused_finder", "path": str(project), "kinds": ["functions"],
        }))
        assert out["status"] == "ok"


class TestRefactorFileGlob:
    def test_double_extension_glob_finds_files(self, dispatch, project):
        out = json.loads(dispatch["code_edit"]({
            "op": "refactor", "path": str(project),
            "pattern": "return 1", "rewrite": "return 11",
            "file_glob": "**/*.py", "dry_run": True,
        }))
        assert out["status"] == "ok", out
        assert out["match_count"] == 1, out

    def test_bare_extension_glob_works(self, dispatch, project):
        out = json.loads(dispatch["code_edit"]({
            "op": "refactor", "path": str(project),
            "pattern": "return 1", "rewrite": "return 11",
            "file_glob": "py", "dry_run": True,
        }))
        assert out["match_count"] == 1, out


class TestBatchDefaults:
    def test_batch_refactor_without_glob_finds_python(self, dispatch, project):
        out = json.loads(dispatch["code_edit"]({
            "op": "batch_refactor", "path": str(project),
            "pattern": "return 1", "rewrite": "return 11", "dry_run": True,
        }))
        assert out["status"] == "ok", out
        assert out["files_scanned"] >= 1, out
        assert out["total_matches"] == 1, out
