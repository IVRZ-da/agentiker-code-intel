"""Runde 53, Welle Lane A — 14 P2/P3-Befunde (R53-12..19, 23..25, 29, 30, 32).

Jeder Test entspricht einem Lauf aus `references/bughunt-runde53*.md`.
"""

from __future__ import annotations

import json
import os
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


def _mkfifo(path: Path) -> bool:
    try:
        os.mkfifo(path)
        return True
    except (OSError, AttributeError):
        return False


# --- R53-12: fmt/format Grossschreibung, Legacy-format, Modus-Aliase --------


def test_r53_12_fmt_format_normalised_and_rejected(dispatch, tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade, unsupported_fmt
    from code_intel.tools.export import (
        CODE_EXPORT_SCHEMA,
        _handle_code_export,
        code_export_tool,
    )

    target = tmp_path / "a.py"
    target.write_text("def alpha():\n    return 1\n", encoding="utf-8")

    direct = _json(code_export_tool(str(target), fmt="MARKDOWN"))
    assert direct.get("status") != "error", direct
    assert "markdown" in direct, direct

    wrapped = legacy_facade(CODE_EXPORT_SCHEMA, _handle_code_export)
    good = _json(wrapped({"path": str(target), "fmt": "MARKDOWN"}))
    assert good.get("status") != "error", good
    assert "markdown" in good, good

    bad = _json(wrapped({"path": str(target), "format": "bogus"}))
    assert bad.get("status") == "error", bad
    assert "format" in bad.get("error", ""), bad
    bad_kw = _json(wrapped({"path": str(target)}, format="bogus"))
    assert bad_kw.get("status") == "error", bad_kw
    assert unsupported_fmt({"format": "bogus"}, {}, CODE_EXPORT_SCHEMA) is not None

    ns_md = _json(dispatch["code_search"]({
        "op": "symbols", "path": str(target), "format": "markdown",
    }))
    assert ns_md.get("status") == "error", ns_md
    ns_sum = _json(dispatch["code_search"]({
        "op": "overview", "path": str(target), "format": "summary",
    }))
    assert ns_sum.get("status") == "error", ns_sum


# --- R53-13: timeout=0 deaktiviert das Zeitbudget ---------------------------


def test_r53_13_timeout_zero_does_not_abort(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool
    from code_intel.tools.search_by_error import code_search_by_error_tool

    for i in range(2):
        (tmp_path / f"m{i}.py").write_text(
            f"def f{i}(x):\n    y = x + 1\n    try:\n"
            f"        raise ValueError('x')\n    except ValueError:\n"
            f"        return y * 2\n",
            encoding="utf-8",
        )

    dup = _json(code_duplicates_tool(str(tmp_path), timeout=0, min_lines=1))
    assert dup.get("status") not in ("error", "partial"), dup
    assert dup.get("timed_out") is not True, dup
    assert dup.get("total_functions", 0) >= 2, dup
    assert dup.get("files_scanned", 0) >= 2, dup

    sbe = _json(code_search_by_error_tool(
        path=str(tmp_path), error="ValueError", timeout=0
    ))
    assert sbe.get("status") not in ("error", "partial"), sbe
    assert sbe.get("timed_out") is not True, sbe
    assert sbe.get("files_scanned", 0) >= 2, sbe


# --- R53-14: _annotate addiert fremde Handler-Drops nicht -------------------


def test_r53_14_annotate_keeps_handler_truncation_separate():
    from code_intel._limits import MAX_OUTPUT_BYTES, cap_output

    payload = {
        "status": "partial",
        "error_type": "ImportError",
        "total": 60,
        "results": {
            "raise/throw": [{"file": f"a{i}.py", "line": i} for i in range(60)],
            "catch/except": [],
            "custom_classes": [],
        },
        "truncated": {
            "dropped": 100,
            "of": 101,
            "hint": "raise max_files= to scan the whole tree",
            "scope": "files",
        },
    }
    data = json.loads(cap_output(json.dumps(payload), limit=MAX_OUTPUT_BYTES, max_items=50))
    assert data["truncated"]["of"] == 60, data["truncated"]
    assert data["truncated"]["dropped"] == 10, data["truncated"]
    assert data.get("truncated_before_cap", {}).get("of") == 101, data
    assert data["truncated_before_cap"]["dropped"] == 100, data


# --- R53-15: Stufe-3-Stub behaelt Steuerfelder + bleibt gueltiges JSON ------


def test_r53_15_stage3_stub_keeps_partial_timed_out_and_valid_json():
    from code_intel._limits import cap_output

    payload = {
        "status": "error",
        "error": "E" * 5000,
        "message": "M" * 3000,
        "partial": True,
        "timed_out": True,
        "max_files_reached": True,
        "path": "/x/y.py",
    }
    payload.update({f"k{i}": i for i in range(150)})
    capped = cap_output(json.dumps(payload), limit=1000, max_items=50, hint="cap")
    assert len(capped.encode("utf-8")) <= 1000
    data = json.loads(capped)
    assert data["status"] == "error", data
    assert data["truncated"] is True, data
    assert data["partial"] is True, data
    assert data["timed_out"] is True, data
    assert data["max_files_reached"] is True, data
    assert data["error"].startswith("E"), data


# --- R53-16: _reconcile_count gleicht total/returned/blamed/total_returned ab


def test_r53_16_reconcile_count_balances_all_counters():
    from code_intel.namespaces import _reconcile_count

    sbe = {
        "status": "partial",
        "error_type": "ImportError",
        "total": 60,
        "results": {
            "raise/throw": [{"line": i} for i in range(50)],
            "catch/except": [],
            "custom_classes": [],
        },
        "truncated": {"dropped": 10, "of": 60, "hint": "narrow"},
    }
    out = json.loads(_reconcile_count(json.dumps(sbe)))
    assert out["total"] == 50, out
    assert out["total_before_truncation"] == 60, out

    complexity = {
        "status": "partial",
        "returned": 50,
        "hotspots": [{"name": f"f{i}"} for i in range(21)],
        "truncated": {"dropped": 39, "of": 60, "hint": "narrow"},
    }
    out = json.loads(_reconcile_count(json.dumps(complexity)))
    assert out["returned"] == 21, out
    assert out["returned_before_truncation"] == 50, out

    blame = {
        "status": "partial",
        "blamed_lines": 50,
        "lines": [{"line_number": i} for i in range(31)],
        "truncated": {"dropped": 19, "of": 50, "hint": "narrow"},
    }
    out = json.loads(_reconcile_count(json.dumps(blame)))
    assert out["blamed_lines"] == 31, out
    assert out["blamed_lines_before_truncation"] == 50, out

    ws = {
        "status": "partial",
        "total_returned": 400,
        "total_found": 400,
        "symbols": [{"name": f"s{i}"} for i in range(30)],
        "truncated": {"dropped": 370, "of": 400, "hint": "narrow"},
    }
    out = json.loads(_reconcile_count(json.dumps(ws)))
    assert out["total_returned"] == 30, out
    assert out["total_returned_before_truncation"] == 400, out


# --- R53-17: overview ok_count/failed_count und truncated.of nach Cap -------


def test_r53_17_overview_counts_and_truncated_of_match_delivered(dispatch, tmp_path: Path):
    for i in range(12):
        body = "\n\n".join(
            f"def m{i}_{j}():\n    return {j}" for j in range(30)
        )
        (tmp_path / f"f{i}.py").write_text(body + "\n", encoding="utf-8")

    out = _json(dispatch["code_search"]({
        "op": "overview", "path": str(tmp_path), "format": "json",
    }))
    assert out.get("truncated"), out
    files = out.get("files") or []
    delivered_ok = sum(1 for f in files if isinstance(f, dict) and f.get("status") == "ok")
    assert out["count"] == len(files), out
    assert out["ok_count"] == delivered_ok, out
    assert out["failed_count"] == len(files) - delivered_ok, out
    assert out["count_before_truncation"] == 12, out
    assert out.get("ok_count_before_truncation") == 12, out
    truncated = out["truncated"]
    assert truncated["of"] == 12, truncated
    assert truncated["dropped"] == 12 - len(files), truncated
    assert "files" in truncated.get("paths", []), truncated


# --- R53-18: Legacy-Fassade gleicht Zaehler nach dem Cap ab -----------------


def test_r53_18_legacy_cap_reconciles_counters_and_status(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade

    target = tmp_path / "a.py"
    target.write_text("x = 1\n", encoding="utf-8")

    def handler(args, **kw):
        changes = [{"line": j, "code": "x" * 100} for j in range(40)]
        results = [
            {"path": f"f{i}.py", "changes": changes} for i in range(60)
        ]
        return json.dumps({
            "status": "ok",
            "match_count": 2400,
            "files_changed": 60,
            "results": results,
        })

    wrapped = legacy_facade(
        {"name": "demo", "parameters": {"properties": {}}}, handler
    )
    data = _json(wrapped({"path": str(target)}))
    assert data.get("truncated"), data
    assert data["status"] == "partial", data
    results = data.get("results") or []
    delivered_changes = sum(
        len(r.get("changes") or []) for r in results if isinstance(r, dict)
    )
    assert data["match_count"] == delivered_changes, data
    assert data["match_count_before_truncation"] == 2400, data
    assert data["files_changed"] == len(results), data
    assert data["files_changed_before_truncation"] == 60, data


# --- R53-19: Symlink auf Verzeichnis nur fuer Datei-Ops abgelehnt -----------


def test_r53_19_symlink_dir_allowed_for_directory_scan_ops(dispatch, tmp_path: Path):
    from code_intel._legacy_facade import path_problem

    real = tmp_path / "realdir"
    real.mkdir()
    (real / "s.py").write_text("def q():\n    return 1\n", encoding="utf-8")
    link = tmp_path / "symdir"
    link.symlink_to(real, target_is_directory=True)

    assert path_problem("code_capsule", str(link)) is not None
    assert path_problem("code_definition", str(link)) is not None

    symbols = _json(dispatch["code_search"]({
        "op": "symbols", "path": str(link), "format": "json",
    }))
    assert symbols.get("status") in ("ok", "partial"), symbols
    assert symbols.get("error") is None, symbols

    overview = _json(dispatch["code_search"]({
        "op": "overview", "path": str(link), "format": "json",
    }))
    assert overview.get("status") in ("ok", "partial"), overview
    assert overview.get("count", 0) >= 1, overview

    capsule = _json(dispatch["code_search"]({
        "op": "capsule", "path": str(link), "symbol": "q", "format": "json",
    }))
    assert capsule.get("status") == "error", capsule
    assert "symlink to a directory" in capsule.get("error", ""), capsule


# --- R53-23: duplicates max_files Warning/partial + unlesbare Datei ---------


def test_r53_23_duplicates_max_files_warns_and_unreadable_is_not_a_cap(tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    body = (
        "def DUP{n}(x):\n    y = x + 1\n    z = y * 2\n"
        "    w = z ** 2\n    return w + y\n"
    )
    for i in range(3):
        (tmp_path / f"d{i}.py").write_text(
            "\n\n".join(body.format(n=j) for j in range(2)) + "\n",
            encoding="utf-8",
        )
    capped = _json(code_duplicates_tool(
        path=str(tmp_path), max_files=1, min_lines=1, timeout=0
    ))
    assert capped.get("max_files_reached") is True, capped
    assert capped.get("files_available") == 3, capped
    assert capped.get("status") == "partial", capped
    assert "NICHT vollstaendig" in (capped.get("warning") or ""), capped
    assert capped.get("truncated", {}).get("of") == 3, capped

    unr = tmp_path / "unr"
    unr.mkdir()
    (unr / "ok.py").write_text(body.format(n=0), encoding="utf-8")
    locked = unr / "locked.py"
    locked.write_text(body.format(n=1), encoding="utf-8")
    locked.chmod(0o000)
    try:
        if os.geteuid() == 0:
            pytest.skip("root ignoriert chmod 000")
        data = _json(code_duplicates_tool(
            path=str(unr), max_files=200, min_lines=1, timeout=0
        ))
    finally:
        locked.chmod(0o644)
    assert data.get("max_files_reached") is None, data
    assert data.get("file_errors") == 1, data


# --- R53-24: search_by_error FIFO-only verliert skipped nicht ---------------


def test_r53_24_search_by_error_fifo_only_reports_skipped(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    if not _mkfifo(tmp_path / "fifo"):
        pytest.skip("kein mkfifo verfuegbar")

    data = _json(code_search_by_error_tool(path=str(tmp_path), error="ValueError"))
    assert data.get("status") == "error", data
    assert data.get("files_skipped") == 1, data
    assert data.get("skipped") == {"not_regular": 1}, data
    assert "NICHT vollstaendig" in data.get("error", ""), data


# --- R53-25: export fmt=markdown umgeht max_items=50 nicht ------------------


def test_r53_25_export_markdown_respects_max_items(dispatch, tmp_path: Path):
    target = tmp_path / "many.py"
    target.write_text(
        "\n\n".join(f"def f{i}():\n    return {i}" for i in range(80)) + "\n",
        encoding="utf-8",
    )
    out = _json(dispatch["code_meta"]({
        "op": "export", "path": str(target), "fmt": "markdown", "format": "json",
    }))
    assert out.get("status") == "partial", out
    truncated = out.get("truncated") or {}
    assert truncated.get("of") == 80, truncated
    assert truncated.get("dropped") == 30, truncated
    md = out.get("markdown", "")
    rows = [line for line in md.splitlines() if line.startswith("| f")]
    assert len(rows) == 50, len(rows)


# --- R53-29: depth<0 abgelehnt (NS, Legacy, direkter Handler) ---------------


def test_r53_29_negative_depth_rejected_everywhere(dispatch, tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade
    from code_intel.tools.overview import (
        CODE_OVERVIEW_SCHEMA,
        _handle_code_overview,
        code_overview_tool,
    )

    target = tmp_path / "a.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")

    ns = _json(dispatch["code_search"]({
        "op": "overview", "path": str(target), "depth": -1, "format": "json",
    }))
    assert ns.get("status") == "error", ns
    assert "depth" in ns.get("error", ""), ns

    direct = _json(code_overview_tool(str(target), depth=-1))
    assert direct.get("status") == "error", direct
    assert "depth must be >= 0" in direct.get("error", ""), direct

    wrapped = legacy_facade(CODE_OVERVIEW_SCHEMA, _handle_code_overview)
    legacy = _json(wrapped({"path": str(target), "depth": -1}))
    assert legacy.get("status") == "error", legacy
    assert "depth" in legacy.get("error", ""), legacy

    graph = _json(dispatch["code_graph"]({
        "op": "dependency_graph", "path": str(tmp_path), "depth": -1,
        "format": "json",
    }))
    assert graph.get("status") == "error", graph
    assert "depth" in graph.get("error", ""), graph


# --- R53-30: duplicates min_lines/similarity_threshold validiert ------------


def test_r53_30_duplicates_range_validation(dispatch, tmp_path: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    (tmp_path / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")

    for payload in (
        {"op": "duplicates", "path": str(tmp_path), "min_lines": -1, "format": "json"},
        {"op": "duplicates", "path": str(tmp_path), "similarity_threshold": 1.5, "format": "json"},
        {"op": "duplicates", "path": str(tmp_path), "similarity_threshold": -0.1, "format": "json"},
    ):
        out = _json(dispatch["code_review"](payload))
        assert out.get("status") == "error", out

    direct_lines = _json(code_duplicates_tool(str(tmp_path), min_lines=-2))
    assert direct_lines.get("status") == "error", direct_lines
    assert "min_lines" in direct_lines.get("error", ""), direct_lines

    direct_thr = _json(code_duplicates_tool(str(tmp_path), similarity_threshold=-0.5))
    assert direct_thr.get("status") == "error", direct_thr
    assert "similarity_threshold" in direct_thr.get("error", ""), direct_thr


# --- R53-32: Legacy normalise_payload setzt status fuer error-Payloads -----


def test_r53_32_legacy_error_payload_gets_error_status(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade, normalise_payload

    direct = _json(normalise_payload(json.dumps({"error": "kaputt"})))
    assert direct.get("status") == "error", direct

    target = tmp_path / "a.py"
    target.write_text("x = 1\n", encoding="utf-8")
    wrapped = legacy_facade(
        {"name": "demo", "parameters": {"properties": {}}},
        lambda args, **kw: json.dumps({"error": "kaputt"}),
    )
    out = _json(wrapped({"path": str(target)}))
    assert out.get("status") == "error", out
    assert out.get("error") == "kaputt", out
