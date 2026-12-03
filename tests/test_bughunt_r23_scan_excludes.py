"""R23: Build-Ausgabe darf in keinem Verzeichnis-Scan als Quellcode zaehlen.

R21-01 schloss Vite-Chunks nur im ImportGraph aus; `search`, `symbols` und
`overview` sammelten ihre Dateien weiter mit blankem ``rglob``. Im Fixture mit
7 Quelldateien und 10 Build-Ausgaben lieferten sie 13 bzw. 11 Dateien und
5 von 6 Treffern aus ``app.min.js``/``chunk-*``/``storybook-static``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

SOURCE_FILES = {
    "src/app.py": "def hello_world():\n    return 'hi'\n",
    "src/main.ts": "export function fooBar(): number {\n  return 1;\n}\n",
    "public/real.ts": "export const publicReal = 1;\n",
    "src/assets/logo.ts": "export const logoSrc = 'x';\n",
}

GENERATED_FILES = {
    "public/admin/assets/chunk-DK4WIVY6-CYCbBMOO.js": "function fooBar(){return 1}\n",
    "public/admin/assets/product-create-RAFFRA25.js": "function fooBar(){return 2}\n",
    "public/admin/assets/index-BbCrwLSf.js": "function fooBar(){return 3}\n",
    "public/assets/real-source.ts": "export const inAssets = 1;\n",
    "dist/bundle.js": "function fooBar(){return 4}\n",
    "coverage/lcov-report/app.js": "function fooBar(){return 5}\n",
    "vendor/lib.go": "package vendor\nfunc FooBar() int { return 6 }\n",
    ".medusa/server/index.js": "function fooBar(){return 7}\n",
    "storybook-static/main.js": "function fooBar(){return 8}\n",
    "app.min.js": "function fooBar(){return 9 }\n",
}


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    for rel, content in {**SOURCE_FILES, **GENERATED_FILES}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


def _rel(paths, root: Path) -> set[str]:
    return {str(Path(p).relative_to(root)) for p in paths}


class TestIsGeneratedFile:
    def test_build_verzeichnisse(self, repo):
        from code_intel._paths import is_generated_file

        for rel in ("dist/bundle.js", "coverage/lcov-report/app.js",
                    "vendor/lib.go", ".medusa/server/index.js"):
            assert is_generated_file(repo / rel, repo) is True, rel

    def test_bundle_dateinamen(self, repo):
        from code_intel._paths import is_generated_file

        for rel in ("public/admin/assets/chunk-DK4WIVY6-CYCbBMOO.js",
                    "public/admin/assets/index-BbCrwLSf.js", "app.min.js"):
            assert is_generated_file(repo / rel, repo) is True, rel

    def test_quelldateien_bleiben(self, repo):
        from code_intel._paths import is_generated_file

        for rel in SOURCE_FILES:
            assert is_generated_file(repo / rel, repo) is False, rel

    def test_root_begrenzt_die_verzeichnispruefung(self, tmp_path: Path):
        """Ein Projekt unter ~/build/ wird nicht komplett verworfen."""
        from code_intel._paths import is_generated_file

        p = tmp_path / "build" / "mein-repo" / "src" / "a.py"
        p.parent.mkdir(parents=True)
        p.write_text("x = 1\n", encoding="utf-8")
        assert is_generated_file(p, tmp_path / "build" / "mein-repo") is False


class TestIterSourceFiles:
    def test_nur_quelldateien(self, repo):
        from code_intel._paths import iter_source_files

        got = _rel(iter_source_files(repo, "*.ts"), repo)
        assert got == {"src/main.ts", "public/real.ts", "src/assets/logo.ts"}


class TestSearchUndSymbols:
    def test_search_scannt_keine_build_ausgabe(self, repo):
        from code_intel.tools.search_extractor import code_search_tool

        d = json.loads(code_search_tool(path=str(repo), query="fooBar", _raw=True))
        assert d["files_scanned"] == len(SOURCE_FILES)
        paths = {Path(r["path"]).name for r in d["results"]}
        assert paths == {"main.ts"}, paths

    def test_symbols_scannt_keine_build_ausgabe(self, repo):
        from code_intel.tools.symbols import code_symbols_tool

        d = json.loads(code_symbols_tool(path=str(repo), _raw=True))
        rows = d.get("symbols") or d.get("results") or []
        paths = {str(Path(r["path"]).relative_to(repo)) for r in rows}
        assert not (paths & set(GENERATED_FILES)), paths & set(GENERATED_FILES)
        assert {"src/app.py", "src/main.ts"} <= paths
        # nicht mehr als die Quelldateien (vorher: 11 von 17)
        assert d["file_count"] <= len(SOURCE_FILES)

    def test_overview_listet_keine_build_ausgabe(self, repo):
        from code_intel.tools.overview import code_overview_tool

        out = code_overview_tool(path=str(repo))
        for marker in ("chunk-", "min.js", "storybook", "real-source", "bundle.js"):
            assert marker not in out, marker


class TestOverviewDedupe:
    def test_ts_funktionen_stehen_einmal(self, tmp_path: Path):
        """Der TS-Query matcht `export function` doppelt (R23-08)."""
        from code_intel.tools.overview import code_overview_tool

        f = tmp_path / "dup.ts"
        f.write_text(
            "export function fooBar(): number {\n  return helperBaz();\n}\n"
            "export function helperBaz(): number { return 1; }\n",
            encoding="utf-8",
        )
        out = code_overview_tool(path=str(f))
        assert out.count("ƒ function fooBar") == 1
        assert out.count("ƒ function helperBaz") == 1
