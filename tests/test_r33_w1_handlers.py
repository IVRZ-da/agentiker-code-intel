"""R33-W1b/c/d: Handler-Guards, Markup-Sicherheit, Symbol-Deckel."""
from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from code_intel import _fmt


def _json(text):
    if isinstance(text, dict):
        return text
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return None


@contextmanager
def json_mode():
    token = _fmt.set_output_mode("json")
    try:
        yield
    finally:
        _fmt.reset_output_mode(token)


def test_workspace_summary_on_file_is_error(tmp_path):
    from code_intel.tools.workspace import code_workspace_summary_tool

    f = tmp_path / "x.py"
    f.write_text("x = 1\n", encoding="utf-8")
    with json_mode():
        data = _json(code_workspace_summary_tool(str(f)))
    assert data is not None
    assert data["status"] == "error"
    assert "Not a directory" in data["error"]


def test_workspace_summary_on_dir_still_works(tmp_path):
    from code_intel.tools.workspace import code_workspace_summary_tool

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    with json_mode():
        data = _json(code_workspace_summary_tool(str(tmp_path)))
    assert data["status"] == "ok"


def test_timeline_without_line_is_error(tmp_path):
    from code_intel.tools.timeline import _handle_code_timeline

    with json_mode():
        data = _json(_handle_code_timeline({"path": str(tmp_path / "x.py")}))
    assert data["status"] == "error"
    assert "line" in data["error"]


def test_string_param_rejected_before_handler():
    from code_intel.namespaces import _validate_params

    props = {"query": {"type": "string"}}
    msg = _validate_params("workspace_symbols", {"query": 123}, props)
    assert msg is not None and "string" in msg

    # tolerante Felder bleiben erlaubt (migration: rules als JSON-String)
    props_rules = {"rules": {"type": "string"}}
    assert _validate_params("migration", {"rules": ["a"]}, props_rules) is None


def test_dispatch_catches_handler_exception():
    from code_intel import namespaces as ns

    def _boom(_args, **_kw):
        raise KeyError("line")

    schema = {
        "name": "code_boom",
        "parameters": {"properties": {"path": {"type": "string"}}},
    }
    catalog = {"code_boom": {"schema": schema, "handler": _boom}}
    handler = ns._make_handler("code_test", ["boom"], catalog)
    with json_mode():
        out = _json(handler({"op": "boom", "path": "/tmp/x.py"}))
    assert out is not None and out["status"] == "error"
    assert "failed" in out["error"]


@pytest.mark.parametrize("fmt_name", ["fmt_err", "fmt_warn", "fmt_info"])
def test_panel_formatters_do_not_parse_markup(fmt_name):
    token = _fmt.set_output_mode("panel")
    try:
        out = getattr(_fmt, fmt_name)("Path not found: /tmp/nope[/x].py")
    finally:
        _fmt.reset_output_mode(token)
    assert "nope[/x].py" in out
    assert "closing tag" not in out


def test_symbols_truncation_is_reported(tmp_path):
    from code_intel.tools.symbols_extractor import _handle_code_symbols

    f = tmp_path / "big.py"
    f.write_text("\n\n".join(f"def f{i}():\n    return {i}" for i in range(50)) + "\n", encoding="utf-8")
    with json_mode():
        data = _json(_handle_code_symbols({"path": str(f), "max_results": 10}))
    assert data["status"] == "ok"
    assert data["symbol_count"] == 10
    assert data["total_symbols"] == 50
    assert data["truncated"]["dropped"] == 40
    assert data["truncated"]["of"] == 50


def test_symbols_no_truncation_when_under_limit(tmp_path):
    from code_intel.tools.symbols_extractor import _handle_code_symbols

    f = tmp_path / "small.py"
    f.write_text("def a():\n    pass\n\n\ndef b():\n    pass\n", encoding="utf-8")
    with json_mode():
        data = _json(_handle_code_symbols({"path": str(f)}))
    assert data["symbol_count"] == 2
    assert "truncated" not in data
