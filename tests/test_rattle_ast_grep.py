"""ast-grep fuer Rattle (dynamische Sprache).

Gemessen am 2026-12-19 (ast-grep-py 0.51.1/0.43.0, ast-grep CLI 0.44.0):
- Die Python-API braucht ``register_dynamic_language({... "extensions": [...],
  "expando_char": "_"})`` vor dem ersten ``SgRoot(src, "rattle")``.
- Die CLI braucht ``-c sgconfig.yml``; ab CLI 0.50 zusaetzlich
  ``--custom-languages allow``.
- Fehlt die Library, ist das ein ehrlicher Fehler — kein stiller 0-Treffer-Lauf.

Hinweis: tests/conftest.py raeumt code_intel.*-Module vor jedem Test aus
(_KEEP-Liste); Imports der Tools deshalb INNERHALB der Tests/Fixture.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "rattle_sample.rt"
SRC = (
    "fn main() {\n"
    "    let a = b.chars();\n"
    "    let c = d.chars();\n"
    "}\n"
)


@pytest.fixture(autouse=True)
def _reset_dynamic_state():
    from code_intel.tools import ast_grep_dynamic as agd

    agd._reset_state_for_tests()
    yield
    agd._reset_state_for_tests()


def _write_rt(tmp_path: Path) -> Path:
    p = tmp_path / "x.rt"
    p.write_text(SRC, encoding="utf-8")
    return p


def _ast_grep_cli() -> str | None:
    from code_intel.tools.batch import _find_ast_grep

    return _find_ast_grep()


def test_lang_map_has_rattle():
    from code_intel.tools.pattern import _AST_GREP_LANG_MAP

    assert _AST_GREP_LANG_MAP.get("rattle") == "rattle"


def test_bundled_library_and_config():
    from code_intel.tools import ast_grep_dynamic as agd

    lib = agd.bundled_library("rattle")
    cfg = agd.bundled_config()
    assert lib.is_file(), f"fehlt: {lib}"
    assert lib.stat().st_size > 100_000
    assert cfg.is_file(), f"fehlt: {cfg}"
    text = cfg.read_text(encoding="utf-8")
    assert "rattle" in text and "rattle.so" in text and 'expandoChar: "_"' in text
    assert agd.dynamic_language_available("rattle") is True
    assert agd.dynamic_language_available("python") is False
    assert agd.dynamic_language_unavailable_reason("python") is None


def test_python_api_registers_and_matches():
    sg = pytest.importorskip("ast_grep_py")
    from code_intel.tools import ast_grep_dynamic as agd

    agd.ensure_dynamic_languages(sg)
    root = sg.SgRoot(FIXTURE.read_text(encoding="utf-8"), "rattle").root()
    assert root.kind() == "source_file"
    assert len(root.find_all(kind="function_item")) == 2
    # Eigener Quelltext: expandoChar "_" macht $$$ARGS/$$$BODY erst matchbar.
    root2 = sg.SgRoot(SRC, "rattle").root()
    hits = root2.find_all(pattern="fn $N($$$ARGS) { $$$BODY }")
    assert len(hits) == 1
    name = hits[0].get_match("N")
    assert name is not None and name.text() == "main"
    chars = root2.find_all(pattern="$X.chars()")
    assert len(chars) == 2


def test_missing_library_registration_is_noop(monkeypatch, tmp_path):
    sg = pytest.importorskip("ast_grep_py")
    from code_intel.tools import ast_grep_dynamic as agd

    monkeypatch.setattr(agd, "_DATA_DIR", tmp_path / "data_fehlt")
    assert agd.dynamic_language_available("rattle") is False
    reason = agd.dynamic_language_unavailable_reason("rattle")
    assert reason and "fehlt" in reason
    agd.ensure_dynamic_languages(sg)  # wirft nicht
    assert agd.custom_language_cli_args("/usr/bin/ast-grep", "rattle") == []


def test_cli_args_and_version_gate(monkeypatch):
    from code_intel.tools import ast_grep_dynamic as agd

    monkeypatch.setattr(agd, "_cli_version", lambda _p: (0, 44, 0))
    args = agd.custom_language_cli_args("/usr/bin/ast-grep", "rattle")
    assert args[0] == "-c" and args[1].endswith("sgconfig.yml")
    assert "--custom-languages" not in args
    # Built-in-Sprachen bekommen keine Zusatzargumente.
    assert agd.custom_language_cli_args("/usr/bin/ast-grep", "python") == []

    monkeypatch.setattr(agd, "_cli_version", lambda _p: (0, 50, 0))
    args50 = agd.custom_language_cli_args("/usr/bin/ast-grep", "rattle")
    assert args50[-2:] == ["--custom-languages", "allow"]
    assert "-c" in args50

    # Unbekannte Version -> kein Flag (aeltere CLIs lehnen es ab).
    monkeypatch.setattr(agd, "_cli_version", lambda _p: None)
    args_unknown = agd.custom_language_cli_args("/usr/bin/ast-grep", "rattle")
    assert "--custom-languages" not in args_unknown

    assert agd.parse_cli_version("ast-grep 0.44.0") == (0, 44, 0)
    assert agd.parse_cli_version("ast-grep 0.50.1\n") == (0, 50, 1)
    assert agd.parse_cli_version("kein banner") is None


def test_code_refactor_python_api(tmp_path):
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.refactor_extractor import code_refactor_tool

    p = _write_rt(tmp_path)
    out = json.loads(
        code_refactor_tool(
            path=str(p), pattern="$X.chars()", rewrite="$X.bytes()", dry_run=False
        )
    )
    assert out.get("status") == "ok", out
    text = p.read_text(encoding="utf-8")
    assert "b.bytes()" in text and "d.bytes()" in text
    assert ".chars()" not in text


def test_code_refactor_missing_library_is_error(monkeypatch, tmp_path):
    pytest.importorskip("ast_grep_py")
    from code_intel.tools import ast_grep_dynamic as agd
    from code_intel.tools.refactor_extractor import code_refactor_tool

    monkeypatch.setattr(agd, "_DATA_DIR", tmp_path / "data_fehlt")
    p = _write_rt(tmp_path)
    out = json.loads(
        code_refactor_tool(
            path=str(p), pattern="$X.chars()", rewrite="$X.bytes()", dry_run=True
        )
    )
    assert out.get("status") == "error", out
    assert "fehlt" in json.dumps(out, ensure_ascii=False)


def test_code_batch_refactor_cli_rattle(tmp_path):
    if not shutil.which("ast-grep") and not shutil.which("sg"):
        pytest.skip("ast-grep CLI nicht installiert")
    if _ast_grep_cli() is None:
        pytest.skip("kein ast-grep-Binary auf PATH")
    from code_intel.tools.batch import code_batch_refactor_tool

    p = _write_rt(tmp_path)
    out = json.loads(
        code_batch_refactor_tool(
            path=str(p),
            pattern="let $V = $E;",
            rewrite="let mut $V = $E;",
            dry_run=False,
        )
    )
    assert out.get("used_ast_grep") is True, out
    assert out.get("status") in ("ok", "partial"), out
    text = p.read_text(encoding="utf-8")
    assert "let mut a = b.chars();" in text
    assert "let mut c = d.chars();" in text


def test_code_batch_refactor_missing_library_is_error(monkeypatch, tmp_path):
    from code_intel.tools import ast_grep_dynamic as agd
    from code_intel.tools.batch import code_batch_refactor_tool

    monkeypatch.setattr(agd, "_DATA_DIR", tmp_path / "data_fehlt")
    p = _write_rt(tmp_path)
    out = json.loads(
        code_batch_refactor_tool(
            path=str(p),
            pattern="let $V = $E;",
            rewrite="let mut $V = $E;",
            dry_run=True,
        )
    )
    assert out.get("status") == "error", out
    assert "fehlt" in json.dumps(out, ensure_ascii=False)


def test_code_migration_rattle(tmp_path):
    pytest.importorskip("ast_grep_py")
    from code_intel.tools.migration import code_migration_tool

    p = _write_rt(tmp_path)
    out = json.loads(
        code_migration_tool(
            path=str(tmp_path),
            rules=[
                {
                    "name": "chars-to-bytes",
                    "pattern": "$X.chars()",
                    "rewrite": "$X.bytes()",
                    "language": "rattle",
                }
            ],
            dry_run=False,
        )
    )
    assert out.get("status") in ("ok", "partial"), out
    text = p.read_text(encoding="utf-8")
    assert "b.bytes()" in text and ".chars()" not in text
