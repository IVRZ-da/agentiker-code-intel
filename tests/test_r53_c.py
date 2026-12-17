"""Runde 53, Lane C — R53-20 (references max_results im Fallback) und
R53-33 (character/start_line/end_line-Validierung).

Jeder Test entspricht einem Lauf aus `references/bughunt-runde53.md`.
"""

from __future__ import annotations

import json
from pathlib import Path


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _py(tmp_path: Path, body: str | None = None) -> Path:
    target = tmp_path / "m.py"
    if body is None:
        body = (
            "def alpha():\n"
            "    return alpha()\n"
            "x = alpha\n"
            "y = alpha()\n"
            "z = alpha\n"
        )
    target.write_text(body, encoding="utf-8")
    return target


# --- R53-20: references max_results im AST/Text-Fallback --------------------


def test_references_fallback_applies_max_results_and_reports_total(tmp_path: Path):
    from code_intel.lsp.tools_core import code_references_tool

    target = _py(tmp_path)
    out = _json(code_references_tool(
        str(target), 1, character=5, language="python",
        lsp_first=False, max_results=2,
    ))
    assert out["status"] == "ok", out
    assert out["method"] == "fallback_text", out
    assert out["reference_count"] == 2, out
    assert len(out["references"]) == 2, out
    assert out["total_references"] > 2, out
    assert out["truncated"]["of"] == out["total_references"], out
    assert out["truncated"]["dropped"] == out["total_references"] - 2, out
    assert sum(len(v) for v in out["by_file"].values()) == 2, out


def test_references_fallback_max_results_zero_is_unlimited(tmp_path: Path):
    from code_intel.lsp.tools_core import code_references_tool

    target = _py(tmp_path)
    out = _json(code_references_tool(
        str(target), 1, character=5, language="python",
        lsp_first=False, max_results=0,
    ))
    assert out["status"] == "ok", out
    assert out["reference_count"] == out["total_references"], out
    assert len(out["references"]) == out["total_references"], out
    assert out["reference_count"] > 2, out
    assert "truncated" not in out, out


# --- R53-33: character/start_line/end_line zentral validieren --------------


def test_core_lsp_tools_reject_invalid_character(tmp_path: Path):
    from code_intel.lsp import tools_core

    target = _py(tmp_path)
    for ch in (0, -1, 10 ** 9):
        for fn, kwargs in (
            (tools_core.code_definition_tool, {}),
            (tools_core.code_references_tool, {}),
            (tools_core.code_highlight_tool, {}),
        ):
            out = _json(fn(str(target), 1, character=ch, language="python", **kwargs))
            assert out["status"] == "error", (fn.__name__, ch, out)
            assert "character" in out["error"], (fn.__name__, ch, out)
            assert "got" in out["error"] or "outside" in out["error"], out


def test_character_upper_bound_is_line_width(tmp_path: Path):
    from code_intel.lsp.heuristics import lsp_arg_problem

    target = _py(tmp_path, "def alpha():\n    return 1\n")
    width = len("def alpha():")
    assert lsp_arg_problem("definition", path=str(target), line=1, character=width) is None
    problem = lsp_arg_problem("definition", path=str(target), line=1, character=width + 1)
    assert problem is not None
    assert "outside line 1" in problem


def test_completion_rejects_out_of_range_and_zero_character(tmp_path: Path):
    from code_intel.lsp.tools import _handle_code_completion

    target = _py(tmp_path, "def alpha():\n    return 1\n")
    for ch in (0, -1, 10 ** 9):
        out = _json(_handle_code_completion({
            "path": str(target), "line": 1, "character": ch,
        }))
        assert out["status"] == "error", (ch, out)
        assert "character" in out["error"], (ch, out)
        assert "got" in out["error"] or "outside" in out["error"], out


def test_extra_lsp_handlers_reject_invalid_character(tmp_path: Path):
    from code_intel.lsp.tools import (
        _handle_code_linked_editing,
        _handle_code_prepare_rename,
        _handle_code_selection_range,
        _handle_code_signatures,
    )

    target = _py(tmp_path, "def alpha():\n    return 1\n")
    handlers = (
        _handle_code_signatures,
        _handle_code_selection_range,
        _handle_code_linked_editing,
        _handle_code_prepare_rename,
    )
    for handler in handlers:
        out = _json(handler({
            "path": str(target), "line": 1, "character": 10 ** 9,
        }))
        assert out["status"] == "error", (handler.__name__, out)
        assert "character" in out["error"], (handler.__name__, out)


def test_inlay_hints_validates_line_range(tmp_path: Path):
    from code_intel.lsp.tools import _handle_code_inlay_hints

    target = _py(tmp_path, "x = 1\ny = 2\nz = 3\n")
    for kw, needle in (
        ({"start_line": -1}, "start_line"),
        ({"start_line": 0}, "start_line"),
        ({"start_line": 3, "end_line": 2}, "end_line"),
        ({"end_line": -1}, "end_line"),
    ):
        out = _json(_handle_code_inlay_hints({"path": str(target), **kw}))
        assert out["status"] == "error", (kw, out)
        assert needle in out["error"], (kw, out)
        assert "got" in out["error"], (kw, out)

    # end_line=0 heisst "ganze Datei" und darf den line-Guard passieren.
    from code_intel.lsp.heuristics import lsp_arg_problem

    assert lsp_arg_problem(
        "inlay_hints", path=str(target), start_line=1, end_line=0,
    ) is None
    assert lsp_arg_problem(
        "inlay_hints", path=str(target), start_line=1, end_line=1,
    ) is None


def test_rename_handler_validates_character(tmp_path: Path):
    from code_intel.lsp.tools import _handle_code_rename

    target = _py(tmp_path, "def alpha():\n    return 1\n")
    out = _json(_handle_code_rename({
        "path": str(target), "line": 1, "new_name": "beta", "character": 0,
    }))
    assert out["status"] == "error", out
    assert "character" in out["error"] and "got" in out["error"], out
