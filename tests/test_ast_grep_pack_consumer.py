"""code_intel-Konsumenten lesen Language Packs statt gebuendelter Rattle-Assets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_pack(root: Path, name: str = "rattle", *, ext: str = "rt") -> Path:
    pack = root / name
    pack.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": 1,
        "name": name,
        "extensions": [ext],
        "expando_char": "_",
        "library": f"{name}.so",
        # Absichtlich fehlende Library: sha256-Platzhalter, Datei nicht da.
        "library_sha256": "0" * 64,
        "config": "sgconfig.yml",
        "version": "0.1.0",
    }
    (pack / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (pack / "sgconfig.yml").write_text(
        f"customLanguages:\n  {name}:\n    libraryPath: {name}.so\n"
        f"    extensions: [{ext}]\n    expandoChar: \"_\"\n",
        encoding="utf-8",
    )
    return pack


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.delenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    from code_intel.tools import ast_grep_dynamic as agd

    agd._reset_state_for_tests()
    yield tmp_path
    agd._reset_state_for_tests()


def test_resolve_language_builtin_and_pack(monkeypatch, _isolate):
    from code_intel.tools import pattern

    root = _isolate / "packs"
    _write_pack(root, "demo", ext="dm")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    assert pattern.resolve_ast_grep_language("rust") == "rust"
    assert pattern.resolve_ast_grep_language("demo") == "demo"
    assert pattern.resolve_ast_grep_language("nope") is None
    assert "rattle" not in pattern._AST_GREP_LANG_MAP


def test_bundled_rattle_assets_removed(_isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    assert not (REPO_ROOT / "data" / "ast_grep" / "rattle.so").exists()
    assert not (REPO_ROOT / "data" / "ast_grep" / "sgconfig.yml").exists()
    assert not hasattr(agd, "bundled_library")
    assert not hasattr(agd, "CUSTOM_LANGUAGES")


def test_refactor_reports_missing_pack_library(monkeypatch, _isolate):
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.refactor_extractor import code_refactor_tool

    root = _isolate / "packs"
    _write_pack(root, "rattle")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    src = _isolate / "x.rt"
    src.write_text("fn main() {}\n", encoding="utf-8")
    out = code_refactor_tool(
        path=str(src), pattern="fn $N() {}", rewrite="fn $N() {}", dry_run=True
    )
    assert "fehlt" in out, out


def test_batch_reports_missing_pack_library(monkeypatch, _isolate):
    from code_intel.tools.batch import code_batch_refactor_tool

    root = _isolate / "packs"
    _write_pack(root, "rattle")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    src = _isolate / "x.rt"
    src.write_text("fn main() {}\n", encoding="utf-8")
    out = code_batch_refactor_tool(
        path=str(src), pattern="fn $N() {}", rewrite="fn $N() {}", dry_run=True
    )
    assert "fehlt" in out, out
    assert src.read_text(encoding="utf-8") == "fn main() {}\n"


def test_migration_reports_missing_pack_library(monkeypatch, _isolate):
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.migration import code_migration_tool

    root = _isolate / "packs"
    _write_pack(root, "rattle")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    src = _isolate / "x.rt"
    src.write_text("fn main() {}\n", encoding="utf-8")
    out = code_migration_tool(
        path=str(_isolate),
        rules=[
            {
                "name": "noop",
                "pattern": "fn $N() {}",
                "rewrite": "fn $N() {}",
                "language": "rattle",
            }
        ],
        dry_run=True,
    )
    assert "fehlt" in out, out
