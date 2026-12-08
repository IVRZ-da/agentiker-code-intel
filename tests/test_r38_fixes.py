"""R38 — Regressionstests der Fixwelle 0.6.102.

R38-01: die TypeScript-Query war in der installierten Grammatik unmoeglich
("Impossible pattern") — der TS-Fallback lieferte immer None.
R38-02 / R37-06: qualifizierte Basen (`class X(collections.abc.Sized)`) fehlten.
"""
from __future__ import annotations

import json

import pytest


def _json(text: str) -> dict:
    return json.loads(text)


def _supertypes(path, line):
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    return _ast_type_hierarchy_supertypes(str(path), line)


def test_python_simple_base_still_works(tmp_path):
    f = tmp_path / "plain.py"
    f.write_text("class Plain(object):\n    pass\n", encoding="utf-8")
    res = _supertypes(f, 1)
    assert res and res[0]["name"] == "object"


def test_python_qualified_base(tmp_path):
    f = tmp_path / "qual.py"
    f.write_text(
        "import collections.abc\n\n\n"
        "class Qual(collections.abc.Sized):\n    def __len__(self):\n        return 0\n",
        encoding="utf-8",
    )
    res = _supertypes(f, 4)
    assert res, "qualifizierte Basis nicht erkannt"
    assert res[0]["name"] == "collections.abc.Sized"


def test_python_mixed_bases(tmp_path):
    f = tmp_path / "mix.py"
    f.write_text(
        "import collections.abc\n\n\nclass Mix(Base, collections.abc.Sized):\n    pass\n",
        encoding="utf-8",
    )
    names = {r["name"] for r in (_supertypes(f, 4) or [])}
    assert names == {"Base", "collections.abc.Sized"}, names


def test_typescript_extends_identifier(tmp_path):
    f = tmp_path / "a.ts"
    f.write_text("class Plain extends Object {}\n", encoding="utf-8")
    res = _supertypes(f, 1)
    assert res, "TS extends nicht erkannt (Query unmoeglich?)"
    assert res[0]["name"] == "Object"


def test_typescript_member_expression_base(tmp_path):
    f = tmp_path / "b.ts"
    f.write_text("class Foo extends ns.Base {}\n", encoding="utf-8")
    res = _supertypes(f, 1)
    assert res and res[0]["name"] == "ns.Base"


def test_typescript_implements_and_interface(tmp_path):
    f = tmp_path / "c.ts"
    f.write_text(
        "interface Iface {}\ninterface Sub extends Iface {}\nclass Impl implements Sub {}\n",
        encoding="utf-8",
    )
    assert (_supertypes(f, 2) or [{}])[0].get("name") == "Iface"
    assert (_supertypes(f, 3) or [{}])[0].get("name") == "Sub"


def test_query_compiles_for_both_grammars():
    """Ein 'Impossible pattern' darf nicht wieder still durchrutschen."""
    from code_intel.code_tools import _get_language
    from code_intel.tools.type_hierarchy import _PYTHON_CLASS_EXTENDS, _TS_CLASS_EXTENDS
    from tree_sitter import Query

    pytest.importorskip("tree_sitter")
    Query(_get_language("python"), _PYTHON_CLASS_EXTENDS)
    Query(_get_language("typescript"), _TS_CLASS_EXTENDS)


# ── R37-12: der Schreibfehler traegt seine Ursache im Payload ──────────────
def test_ast_grep_apply_reports_cause(tmp_path):
    from code_intel.tools import batch

    fake = tmp_path / "sg"
    fake.write_text("#!/bin/sh\necho 'boom: pattern invalid' >&2\nexit 2\n", encoding="utf-8")
    fake.chmod(0o755)
    details: list = []
    res = batch._ast_grep_apply(
        str(fake), str(tmp_path), "$A = $B", "$B = $A", "*.py", "python", detail_out=details
    )
    assert res is None
    assert details, "Kein Grund im detail_out"
    assert "boom" in details[0] and "rc=2" in details[0]


def test_ast_grep_apply_success_stays_true(tmp_path):
    from code_intel.tools import batch

    fake = tmp_path / "sgok"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake.chmod(0o755)
    details: list = []
    assert batch._ast_grep_apply(
        str(fake), str(tmp_path), "x", "y", "*.py", "python", detail_out=details
    ) is True
    assert details == []


# ── R38-03 (R37-13): zentraler line-Guard ──────────────────────────────────
def _demo_handler():
    calls = []

    def h(args, **kw):
        calls.append(args)
        return "OK"

    return h, calls


def test_line_guard_blocks_zero_and_negative():
    from code_intel._guards import line_guard

    h, calls = _demo_handler()
    g = line_guard({"name": "code_demo", "parameters": {"required": ["line"]}}, h)
    for bad in (0, -1, "0", None, ""):
        out = g({"line": bad})
        assert "1-based" in out, (bad, out)
    assert calls == [], "Handler wurde trotz ungueltiger Zeile gerufen"
    assert g({"line": 1}) == "OK"
    assert len(calls) == 1


def test_line_guard_spares_optional_and_blame():
    from code_intel._guards import line_guard

    h, _calls = _demo_handler()
    opt = {"name": "code_callers", "parameters": {"required": ["path"]}}
    assert line_guard(opt, h) is h
    blame = {"name": "code_git_blame", "parameters": {"required": ["line"]}}
    assert line_guard(blame, h) is h, "git_blame: line=0 ist dokumentiert"
    once = line_guard({"name": "code_x", "parameters": {"required": ["line"]}}, h)
    assert line_guard({"name": "code_x", "parameters": {"required": ["line"]}}, once) is once


def test_registration_wraps_every_required_line_op():
    import code_intel
    from code_intel.lsp.handlers import register_lsp_tools

    class _Ctx:
        def __init__(self):
            self.tools: dict = {}

        def register_tool(self, name="", handler=None, **_kw):
            self.tools[name] = handler

        def register_hook(self, *_a, **_k):
            return None

    ctx = _Ctx()
    code_intel._register_ast_tools(ctx)
    register_lsp_tools(ctx)
    assert len(ctx.tools) > 50

    ugly = []
    for name, handler in ctx.tools.items():
        schema_line_required = getattr(handler, "_line_guarded", False)
        if not schema_line_required:
            continue
        out = str(handler({"path": "/nonexistent", "line": 0}))
        if "1-based" not in out:
            ugly.append(name)
    assert not ugly, f"nicht geschuetzt: {ugly}"


# ── R38-04 (R37-16): action behauptet keinen Erfolg bei Teilfehler ─────────
def test_action_partial_write_is_not_success(tmp_path, monkeypatch):
    import os as _os

    if hasattr(_os, "geteuid") and _os.geteuid() == 0:  # pragma: no cover
        pytest.skip("root ignoriert Dateirechte")

    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.lsp.extra import actions as A

    good = tmp_path / "good.py"
    good.write_text("x = 1\n", encoding="utf-8")
    bad = tmp_path / "bad.py"
    # 0444 reicht nicht: write_source schreibt per tempfile + os.replace und
    # umgeht die Dateirechte. Ein Symlink auf eine fremde Datei blockt
    # deterministisch (reject_symlink_target).
    outside = tmp_path.parent / "outside.py"
    outside.write_text("fremd\n", encoding="utf-8")
    bad.symlink_to(outside)

    def _edit(fp):
        return {
            "range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}},
            "newText": "z",
        }

    edit = {"changes": {
        f"file://{good}": [_edit(good)],
        f"file://{bad}": [_edit(bad)],
    }}

    class _Bridge:
        command = "fake"
        root_uri = f"file://{tmp_path}"

        def ensure_initialized(self):
            return True

        def code_action(self, *_a, **_k):
            return [{"title": "fix", "kind": "quickfix", "edit": edit}]

    class _Manager:
        def get_bridge(self, *_a, **_k):
            return _Bridge()

    monkeypatch.setattr(A, "get_lsp_manager", lambda: _Manager())
    monkeypatch.setattr(A, "_filter_diagnostics_in_range", lambda *a, **k: [])
    monkeypatch.setattr(A, "_detect_language_for_lsp", lambda _p: "python")

    tok = set_output_mode("json")
    try:
        raw = A.code_action_tool(path=str(good), line=1, apply_index=0)
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data.get("applied") is True, data
    assert data.get("partial") is True, data
    assert data.get("applied_files") == [str(good)], data
    assert data.get("failed_files") and data["failed_files"][0]["file"] == str(bad), data


# ── R38-05 (R35-W12): Backups auch im ast-grep-Pfad ────────────────────────
def test_batch_refactor_backs_up_before_ast_grep(tmp_path, monkeypatch):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.batch import code_batch_refactor_tool

    src = tmp_path / "src"
    src.mkdir()
    f = src / "a.py"
    f.write_text("a = 1\n", encoding="utf-8")
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(tmp_path / "bk"))

    tok = set_output_mode("json")
    try:
        raw = code_batch_refactor_tool(
            path=str(src), pattern="a = 1", rewrite="a = 2",
            file_glob="*.py", dry_run=False, language="python",
        )
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data.get("used_ast_grep") is True, data
    assert data.get("backups_created", 0) >= 1, data
    assert f.read_text(encoding="utf-8") == "a = 2\n"
    assert list((tmp_path / "bk").iterdir()), "kein Backup abgelegt"
