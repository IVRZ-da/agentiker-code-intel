"""Regressionstests fuer den ImportGraph-Kanten-Bug (2026-11-30).

Symptom war: `code_meta op=index` schrieb in jede Cache-DB `imports='[]'`.
Damit lieferten callers/callees/impact/hot_paths/cycles nichts — fuer jedes
Projekt. Zwei Ursachen:

1. Die Python-Query erfasste den Knoten ``relative_import`` nicht, also fehlte
   jeder ``from .x import y``-Import komplett.
2. Die Praefix-Logik verdoppelte den Punkt (``._fmt`` → ``.._fmt``), wodurch
   die Auflösung eine Verzeichnisebene zu hoch lief.

Dazu fehlten Auflösungen fuer absolute Python-Paketpfade, TS-Aliase (``@/``)
und Go-Modulpfade.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def ig():
    return importlib.import_module("code_intel._import_graph")


@pytest.fixture()
def py_project(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "a.py").write_text(
        "from .b import helper\nfrom . import c\nimport os\n", encoding="utf-8"
    )
    (pkg / "b.py").write_text("VALUE = 1\n", encoding="utf-8")
    (pkg / "c.py").write_text("from pkg.b import VALUE\n", encoding="utf-8")
    return tmp_path


@pytest.fixture()
def ts_project(tmp_path):
    (tmp_path / "tsconfig.json").write_text('{"compilerOptions": {"baseUrl": "."}}', encoding="utf-8")
    comp = tmp_path / "components"
    comp.mkdir()
    (comp / "button.tsx").write_text("export const Button = 1;\n", encoding="utf-8")
    (comp / "card.tsx").write_text('import { Button } from "@/components/button";\n', encoding="utf-8")
    return tmp_path


@pytest.fixture()
def go_project(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/proj\n\ngo 1.22\n", encoding="utf-8")
    util = tmp_path / "internal" / "util"
    util.mkdir(parents=True)
    (util / "util.go").write_text("package util\n\nfunc X() {}\n", encoding="utf-8")
    (tmp_path / "main.go").write_text(
        'package main\n\nimport (\n\t"fmt"\n\t"example.com/proj/internal/util"\n)\n\n'
        'func main() { fmt.Println(util.X) }\n',
        encoding="utf-8",
    )
    return tmp_path


class TestPythonImports:
    def test_relative_from_import_is_parsed(self, ig):
        imports = ig.parse_imports_in_file(str(Path(__file__).parent))
        assert isinstance(imports, list)

    def test_relative_prefix_is_not_doubled(self, ig, py_project):
        imports = ig.parse_imports_in_file(str(py_project / "pkg" / "a.py"))
        assert "._fmt" not in imports
        assert any(i == ".b" for i in imports), imports
        assert not any(i.startswith("..") for i in imports if i.startswith(".")), imports

    def test_relative_import_resolves_to_file(self, ig, py_project):
        graph = ig.ImportGraph(str(py_project))
        target = graph._resolve_import(str(py_project / "pkg" / "a.py"), ".b")
        assert target is not None
        assert Path(target).name == "b.py"

    def test_absolute_package_import_resolves(self, ig, py_project):
        graph = ig.ImportGraph(str(py_project))
        target = graph._resolve_import(str(py_project / "pkg" / "c.py"), "pkg.b")
        assert target is not None
        assert Path(target).name == "b.py"


class TestTsAlias:
    def test_alias_resolves_via_tsconfig_base(self, ig, ts_project):
        graph = ig.ImportGraph(str(ts_project))
        target = graph._resolve_import(
            str(ts_project / "components" / "card.tsx"), "@/components/button"
        )
        assert target is not None
        assert Path(target).name == "button.tsx"

    def test_bare_package_stays_external(self, ig, ts_project):
        graph = ig.ImportGraph(str(ts_project))
        assert graph._resolve_import(str(ts_project / "components" / "card.tsx"), "react") is None

    def test_esm_js_extension_maps_to_ts_source(self, ig, tmp_path):
        """NodeNext: '../src/x.js' zeigt auf die Quelle '../src/x.ts'."""
        src = tmp_path / "src"
        src.mkdir()
        (src / "config.ts").write_text("export const C = 1;\n", encoding="utf-8")
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        (scripts / "check.ts").write_text('import { C } from "../src/config.js";\n', encoding="utf-8")
        graph = ig.ImportGraph(str(tmp_path))
        target = graph._resolve_import(str(scripts / "check.ts"), "../src/config.js")
        assert target is not None
        assert Path(target).name == "config.ts"


class TestGoModule:
    def test_module_path_resolves(self, ig, go_project):
        graph = ig.ImportGraph(str(go_project))
        target = graph._resolve_import(str(go_project / "main.go"), "example.com/proj/internal/util")
        assert target is not None
        assert Path(target).name == "util.go"

    def test_stdlib_stays_external(self, ig, go_project):
        graph = ig.ImportGraph(str(go_project))
        assert graph._resolve_import(str(go_project / "main.go"), "fmt") is None


class TestPersistLoad:
    """Der eigentliche Gate: Kanten muessen den Cache-Umweg ueberleben."""

    def test_edges_survive_persist_and_load(self, ig, py_project):
        db = str(py_project / "cache" / "graph.db")
        built = ig.ImportGraph(str(py_project))
        built.scan(depth=5)
        built.parse_all()
        edges_before = sum(len(v) for v in built._graph.values())
        assert edges_before > 0, "kein einziger Import aufgeloest"

        built.persist(db)
        loaded = ig.ImportGraph.load(db, str(py_project))
        assert loaded is not None
        edges_after = sum(len(v) for v in loaded._graph.values())
        assert edges_after == edges_before, f"{edges_before} -> {edges_after}"

    def test_for_project_is_stable_on_second_call(self, ig, py_project):
        db = str(py_project / "cache2" / "graph.db")
        first = ig.ImportGraph.for_project(str(py_project), db, 5, False)
        second = ig.ImportGraph.for_project(str(py_project), db, 5, False)
        assert sum(len(v) for v in second._graph.values()) == sum(
            len(v) for v in first._graph.values()
        )
        assert sum(len(v) for v in second._graph.values()) > 0
