"""Runde 52, Welle W2a — Fassade/cap_output/kinds/format/Reconciliation.

Regressionstests fuer R52-06 (fmt-Schema-Enum + kw-fmt), R52-07 (doppelte
Kappung), R52-13 (kinds-Array), R52-21 (Stufe-3-Stub), R52-22 (Namespace-
format) und R52-24 (Zaehler nach der Kappung).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


# --- R52-06: Schema-Enum + kw-fmt neben args-dict ---------------------------


def test_r50_export_fmt_enum(dispatch, tmp_path: Path):
    target = tmp_path / "a.py"
    target.write_text("def alpha():\n    return 1\n", encoding="utf-8")

    md = _json(dispatch["code_meta"]({
        "op": "export", "path": str(target), "fmt": "markdown",
        "format": "json",
    }))
    assert md.get("status") != "error", md
    assert "markdown" in md, md

    summary = _json(dispatch["code_meta"]({
        "op": "export", "path": str(target), "fmt": "summary",
        "format": "json",
    }))
    assert summary.get("status") != "error", summary
    assert summary.get("total_symbols", 0) >= 1, summary

    bad = _json(dispatch["code_meta"]({
        "op": "export", "path": str(target), "fmt": "bogus",
        "format": "json",
    }))
    assert bad.get("status") == "error", bad
    assert "bogus" in bad.get("error", ""), bad


def test_unsupported_fmt_accepts_schema_enum_and_checks_kw():
    from code_intel._legacy_facade import unsupported_fmt

    schema = {
        "parameters": {
            "properties": {
                "fmt": {"type": "string", "enum": ["json", "markdown", "summary"]},
            }
        }
    }
    assert unsupported_fmt({"fmt": "markdown"}, {}, schema) is None
    assert unsupported_fmt({}, {"fmt": "summary"}, schema) is None
    assert unsupported_fmt({"fmt": "bogus"}, {}, schema) is not None
    # kw-fmt neben args-dict wurde vorher gar nicht geprueft.
    assert unsupported_fmt({"fmt": "json"}, {"fmt": "bogus"}, schema) is not None


def test_facade_checks_kw_fmt_next_to_args(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade

    target = tmp_path / "a.py"
    target.write_text("x = 1\n", encoding="utf-8")
    seen = {}

    def handler(args, **kw):
        seen.update(args)
        seen.update(kw)
        return json.dumps({"status": "ok", "args": args, "kw": kw})

    schema = {
        "name": "demo",
        "parameters": {
            "properties": {
                "path": {"type": "string"},
                "fmt": {"type": "string", "enum": ["json", "markdown", "summary"]},
            }
        },
    }
    wrapped = legacy_facade(schema, handler)
    bad = _json(wrapped({"path": str(target)}, fmt="bogus"))
    assert bad.get("status") == "error", bad
    assert "bogus" in bad.get("error", ""), bad
    assert not seen, seen

    ok = _json(wrapped({"path": str(target)}, fmt="markdown"))
    assert ok.get("status") == "ok", ok
    assert seen.get("fmt") == "markdown", seen


# --- R52-07: nur eine Kappungsstelle, truncated bleibt original ------------


def test_single_cap_truncation_metadata(dispatch, tmp_path: Path):
    target = tmp_path / "many.py"
    target.write_text(
        "\n\n".join(f"def fn_{i}():\n    return {i}" for i in range(900)),
        encoding="utf-8",
    )
    data = _json(dispatch["code_search"]({
        "op": "symbols", "path": str(target), "format": "json",
    }))
    truncated = data.get("truncated")
    assert isinstance(truncated, dict), data
    assert truncated["of"] == 900, truncated
    symbols = data.get("symbols") or []
    assert truncated["dropped"] == 900 - len(symbols), truncated
    assert data.get("symbol_count") == len(symbols), data
    assert data.get("total_symbols") == 900, data


def test_single_cap_truncation_metadata_duplicates(dispatch, tmp_path: Path):
    body = (
        "def f{n}(x):\n"
        "    y = x + 1\n"
        "    z = y * 2\n"
        "    if z > 10:\n"
        "        z = z - 10\n"
        "    w = z ** 2\n"
        "    return w + y\n"
    )
    target = tmp_path / "dupes.py"
    target.write_text(
        "\n\n".join(body.format(n=i) for i in range(200)),
        encoding="utf-8",
    )
    data = _json(dispatch["code_review"]({
        "op": "duplicates", "path": str(tmp_path), "min_lines": 0,
        "format": "json",
    }))
    assert data.get("truncated"), data
    groups = data.get("duplicates") or []
    assert data.get("total_duplicate_groups") == len(groups), data
    group = max(groups, key=lambda g: g.get("size_before_truncation") or g.get("size") or 0)
    functions = group.get("functions") or []
    assert group["size"] == len(functions), group
    assert group.get("size_before_truncation") == 200, group
    assert data["truncated"]["of"] == 200, data["truncated"]


# --- R52-13: Array-/Enum-Validierung fuer kinds -----------------------------


@pytest.mark.parametrize("bad", ["banana", "imports", 123, {"x": 1}])
def test_unused_kinds_wrong_type_rejected(dispatch, tmp_path: Path, bad):
    target = tmp_path / "a.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")
    out = _json(dispatch["code_review"]({
        "op": "unused_finder", "path": str(target), "kinds": bad,
        "format": "json",
    }))
    assert out.get("status") == "error", out
    text = json.dumps(out, ensure_ascii=False)
    assert "kinds" in text and "array" in text, out


def test_unused_kinds_list_still_works(dispatch, tmp_path: Path):
    target = tmp_path / "a.py"
    target.write_text("import os\n\ndef a():\n    return 1\n", encoding="utf-8")
    out = _json(dispatch["code_review"]({
        "op": "unused_finder", "path": str(target), "kinds": ["imports"],
        "format": "json",
    }))
    assert out.get("status") in ("ok", "partial"), out
    assert "error" not in out or out.get("status") != "error", out


# --- R52-21: Stufe-3-Stub erhaelt Steuerfelder ------------------------------


def test_facade_scalar_dict_stub_keeps_status_and_fields(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade

    target = tmp_path / "a.py"
    target.write_text("x = 1\n", encoding="utf-8")
    counts = {f"f{i}.py": i for i in range(3000)}

    def handler(args, **kw):
        return json.dumps({
            "status": "error",
            "error": "kaputt",
            "hint": "handler hint",
            "warning": "warn",
            "path": str(target),
            "counts": counts,
        })

    out = legacy_facade({"name": "demo"}, handler)({"path": str(target)})
    data = _json(out)
    assert data.get("status") == "error", data
    assert data.get("error") == "kaputt", data
    assert data.get("hint") == "handler hint", data
    assert data.get("warning") == "warn", data
    assert data.get("path") == str(target), data
    assert data.get("truncated") is True, data
    assert data.get("bytes", 0) > 8192, data
    assert "counts" in data.get("keys", []), data
    assert "status" not in data.get("keys", []), data


def test_facade_dict_return_is_capped_and_keeps_status(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade

    target = tmp_path / "a.py"
    target.write_text("x = 1\n", encoding="utf-8")

    def handler(args, **kw):
        return {"status": "ok", "counts": {f"f{i}": i for i in range(3000)}}

    out = legacy_facade({"name": "demo"}, handler)({"path": str(target)})
    assert isinstance(out, str), type(out)
    data = _json(out)
    assert data.get("status") == "ok", data
    assert data.get("truncated") is True, data
    assert "counts" in data.get("keys", []), data


# --- R52-22: ungueltiges format= im Namespace-Pfad ist ein Fehler ----------


@pytest.mark.parametrize("bad", ["bogus", 5])
def test_namespace_invalid_format_errors(dispatch, tmp_path: Path, bad):
    target = tmp_path / "a.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")
    out = _json(dispatch["code_search"]({
        "op": "symbols", "path": str(target), "format": bad,
    }))
    assert out.get("status") == "error", out
    error = out.get("error", "")
    assert "format" in error.lower() and str(bad) in error, out
    assert "ignored_fields" not in out, out


@pytest.mark.parametrize("mode", ["json", "panel", ""])
def test_namespace_valid_format_modes(dispatch, tmp_path: Path, mode):
    target = tmp_path / "a.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")
    payload = {"op": "symbols", "path": str(target)}
    if mode or mode == "":
        payload["format"] = mode
    out = _json(dispatch["code_search"](payload))
    assert out.get("status") in ("ok", "partial"), out
    assert "ignored_fields" not in out, out


def test_namespace_op_owned_format_still_works(dispatch, tmp_path: Path):
    (tmp_path / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    out = _json(dispatch["code_graph"]({
        "op": "dependency_graph", "path": str(tmp_path), "format": "tree",
    }))
    assert out.get("status") in ("ok", "partial"), out
    bad = _json(dispatch["code_graph"]({
        "op": "dependency_graph", "path": str(tmp_path), "format": "svg",
    }))
    assert bad.get("status") == "error", bad
    assert "mermaid" in bad.get("error", ""), bad


# --- R52-24: Zaehler nach der Kappung abgleichen ----------------------------


def test_reconcile_count_reconciles_refactor_and_duplicates():
    from code_intel.namespaces import _reconcile_count

    refactor = {
        "status": "partial",
        "truncated": {"dropped": 25, "of": 30, "hint": "narrow"},
        "files_changed": 30,
        "match_count": 600,
        "results": [
            {"path": f"f{i}.py", "changes": [{"line": j} for j in range(4)]}
            for i in range(5)
        ],
    }
    out = json.loads(_reconcile_count(json.dumps(refactor)))
    assert out["match_count"] == 20, out
    assert out["match_count_before_truncation"] == 600, out
    assert out["files_changed"] == 5, out
    assert out["files_changed_before_truncation"] == 30, out

    dupes = {
        "status": "partial",
        "truncated": {"dropped": 1, "of": 7, "hint": "narrow"},
        "total_duplicate_groups": 5,
        "duplicates": [{
            "size": 903,
            "functions": [{"name": f"f{i}", "file": "a.py", "line": i} for i in range(50)],
        }],
    }
    out = json.loads(_reconcile_count(json.dumps(dupes)))
    assert out["total_duplicate_groups"] == len(out["duplicates"]), out
    assert out["total_duplicate_groups_before_truncation"] == 5, out
    group = out["duplicates"][0]
    assert group["size"] == len(group["functions"]) == 50, group
    assert group["size_before_truncation"] == 903, group


def test_reconcile_count_refactor_after_cap(dispatch, tmp_path: Path):
    for i in range(30):
        lines = [f"print('x{j}')" for j in range(20)]
        (tmp_path / f"m{i}.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = _json(dispatch["code_edit"]({
        "op": "refactor", "path": str(tmp_path),
        "pattern": "print($A)", "rewrite": "log($A)",
        "language": "python", "dry_run": True, "format": "json",
    }))
    assert out.get("truncated"), out
    results = out.get("results") or []
    delivered = sum(
        len(r.get("changes") or []) for r in results if isinstance(r, dict)
    )
    assert out.get("match_count") == delivered, out
    assert out.get("match_count_before_truncation") == 600, out
    changed_files = sum(
        1 for r in results if isinstance(r, dict) and (r.get("changes") or [])
    )
    assert out.get("files_changed") == changed_files, out
    assert out.get("files_changed_before_truncation") == 30, out
