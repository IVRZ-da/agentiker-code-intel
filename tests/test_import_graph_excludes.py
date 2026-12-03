"""Build-Artefakte gehoeren nicht in den Import-Graph.

Gemessen auf ivory-green-poc (0.6.75): 5.715 indizierte Dateien, davon ueber
3.200 Vite-Chunks unter ``public/admin/assets``. ``hot_paths`` zeigte danach
689 Caller auf ein Chunk und keinen Quellcode. Nach dem Filter: 491 Dateien,
0 Build-Artefakte.
"""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

from code_intel._import_graph import ImportGraph  # noqa: E402


def test_gebundelte_dateien_werden_uebersprungen(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.ts").write_text("export const a = 1;\n", encoding="utf-8")
    assets = tmp_path / "public" / "admin" / "assets"
    assets.mkdir(parents=True)
    # Sprechende Vite-Namen mit Hash-Suffix — keine Regex trennt die sicher
    # von Quellcode, deshalb greift hier die public/*/assets-Regel.
    for name in ("chunk-DK4WIVY6-CYCbBMOO.js",
                 "product-create-RAFFRA25-DajFUoXu.js",
                 "index-BbCrwLSf.js"):
        (assets / name).write_text("x", encoding="utf-8")
    (tmp_path / "app.min.js").write_text("x", encoding="utf-8")
    (tmp_path / "src" / "runtime.min.js").write_text("x", encoding="utf-8")

    graph = ImportGraph(str(tmp_path))
    graph.scan(depth=5)
    names = {f.name for f in graph.files}

    assert "main.ts" in names
    assert not names & {
        "chunk-DK4WIVY6-CYCbBMOO.js", "product-create-RAFFRA25-DajFUoXu.js",
        "index-BbCrwLSf.js", "app.min.js", "runtime.min.js",
    }


def test_build_verzeichnisse_werden_uebersprungen(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")
    for d in (".medusa/admin", "coverage/lcov", "storybook-static", ".turbo"):
        p = tmp_path / d
        p.mkdir(parents=True)
        (p / "bundle.js").write_text("x", encoding="utf-8")

    graph = ImportGraph(str(tmp_path))
    graph.scan(depth=5)
    assert {f.name for f in graph.files} == {"main.py"}


def test_quellcode_in_assets_bleibt(tmp_path):
    """`src/assets` ist kein Build-Ziel — nur public/*/assets ist eines."""
    (tmp_path / "src" / "assets").mkdir(parents=True)
    (tmp_path / "src" / "assets" / "theme.ts").write_text("export const t = 1;\n", encoding="utf-8")

    graph = ImportGraph(str(tmp_path))
    graph.scan(depth=5)
    assert {f.name for f in graph.files} == {"theme.ts"}
