"""Runde 54, Welle 2 — R54-10 (repo_map Cap/Zaehler) + R54-12 (Export/History/Pattern-Zaehler).

R54-10: repo_map erzeugte JSON ueber dem 8-KB-Ausgabelimit; cap_output kuerzte
dann den ``map``-String auf 80 Zeichen, waehrend Zaehler und estimated_tokens
Vollwerte blieben. R54-12: _reconcile_count kannte weder bughunt
pattern/history-``count`` noch export-``total_files``/``total_symbols``;
history kappte still auf 50.
"""

from __future__ import annotations

import json
from pathlib import Path


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _big_project(root: Path, files: int = 30, funcs: int = 20) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for i in range(files):
        lines = [
            f"def g_{i:02d}_{j:02d}(arg_a, arg_b, arg_c):\n"
            f"    return arg_a + arg_b + arg_c + {j}\n"
            for j in range(funcs)
        ]
        (root / f"mod_{i:02d}.py").write_text("\n".join(lines), encoding="utf-8")


# --- R54-10: repo_map bleibt im Ausgabelimit ---------------------------------


def test_repo_map_fits_output_limit_without_shredding_map(tmp_path):
    from code_intel._limits import MAX_OUTPUT_BYTES
    from code_intel.tools.repo_map import code_repo_map_tool

    proj = tmp_path / "big"
    _big_project(proj)
    raw = code_repo_map_tool(str(proj), max_tokens=2000)
    assert len(raw.encode("utf-8")) <= MAX_OUTPUT_BYTES, len(raw.encode("utf-8"))
    data = _json(raw)
    assert data["status"] == "ok", data
    mp = data.get("map", "")
    assert len(mp) > 500, {"map_len": len(mp), "map": mp[:120]}
    assert "…" not in mp[-40:] or mp.count("\n") > 5
    trunc = data.get("truncated")
    assert not (isinstance(trunc, dict) and trunc.get("strings") == ["map"]), data
    assert data["included_files"] + data["dropped_files"] == data["total_files"]
    assert data["estimated_tokens"] <= data["budget_tokens"] + 50
    assert len(data.get("top_files", [])) >= 1


def test_repo_map_small_project_unchanged_by_limit(tmp_path):
    from code_intel.tools.repo_map import code_repo_map_tool

    proj = tmp_path / "small"
    proj.mkdir()
    (proj / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    data = _json(code_repo_map_tool(str(proj), max_tokens=2000))
    assert data["status"] == "ok", data
    assert "def alpha" in data["map"], data["map"]
    assert data["included_files"] == 1


# --- R54-12: _reconcile_count kennt pattern/sessions/export ----------------


def test_reconcile_count_adjusts_pattern_and_sessions_count():
    from code_intel.namespaces import _reconcile_count

    payload = {
        "status": "partial",
        "patterns": [{"pattern_id": "P1"}, {"pattern_id": "P2"}],
        "count": 67,
        "truncated": {"dropped": 65, "of": 67},
    }
    out = json.loads(_reconcile_count(json.dumps(payload)))
    assert out["count"] == 2, out
    assert out["count_before_truncation"] == 67, out

    payload2 = {
        "status": "partial",
        "sessions": [{"session_id": "s1"}],
        "count": 60,
        "truncated": {"dropped": 59, "of": 60},
    }
    out2 = json.loads(_reconcile_count(json.dumps(payload2)))
    assert out2["count"] == 1, out2
    assert out2["count_before_truncation"] == 60, out2


def test_reconcile_count_adjusts_export_totals():
    from code_intel.namespaces import _reconcile_count

    payload = {
        "status": "partial",
        "total_symbols": 400,
        "total_files": 20,
        "symbols_by_file": {"a.py": [1, 2], "b.py": [3]},
        "truncated": {"dropped": 18, "of": 20},
    }
    out = json.loads(_reconcile_count(json.dumps(payload)))
    assert out["total_files"] == 2, out
    assert out["total_files_before_truncation"] == 20, out
    assert out["total_symbols"] == 3, out
    assert out["total_symbols_before_truncation"] == 400, out


def test_export_via_namespace_reconciles_totals(tmp_path):
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    proj = tmp_path / "exp"
    _big_project(proj, files=20, funcs=20)
    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    handler = {s["name"]: s["handler"] for s in ns.build_tool_specs(catalog)}["code_meta"]
    out = _json(handler({"op": "export", "path": str(proj), "fmt": "json"}))
    assert out["status"] == "partial", out.get("status")
    sbf = out.get("symbols_by_file") or {}
    assert out["total_files"] == len(sbf), out
    assert out["total_symbols"] == sum(len(v) for v in sbf.values()), out
    assert out.get("total_symbols_before_truncation", 0) > out["total_symbols"]


# --- R54-12: history kappt nicht mehr still ----------------------------------


class _FakeCore:
    def __init__(self, sessions):
        self._sessions = sessions

    def list_sessions(self, include_broken=False):
        return list(self._sessions)


def test_history_reports_truncation_instead_of_silent_cap(monkeypatch):
    from code_intel.bughunt.tools import base as bh_base
    from code_intel.bughunt.tools.history import bug_hunt_history

    sessions = [{"session_id": f"s{i}", "project": "/p"} for i in range(60)]
    monkeypatch.setattr(bh_base, "_get_core", lambda: _FakeCore(sessions))
    out = _json(bug_hunt_history({"project": "/p", "limit": 10}))
    assert out.get("status") == "ok", out
    assert len(out["sessions"]) == 10, out
    assert out["count"] == 10, out
    assert out["total_sessions"] == 60, out
    assert out["truncated"]["dropped"] == 50, out
    assert out["truncated"]["of"] == 60, out

    # Grosses limit wird weiter auf 50 begrenzt, aber sichtbar
    out2 = _json(bug_hunt_history({"project": "/p", "limit": 1000}))
    assert len(out2["sessions"]) == 50, out2
    assert out2["total_sessions"] == 60, out2
    assert out2["truncated"]["dropped"] == 10, out2


def test_history_no_truncation_when_all_fit(monkeypatch):
    from code_intel.bughunt.tools import base as bh_base
    from code_intel.bughunt.tools.history import bug_hunt_history

    sessions = [{"session_id": f"s{i}", "project": "/p"} for i in range(3)]
    monkeypatch.setattr(bh_base, "_get_core", lambda: _FakeCore(sessions))
    out = _json(bug_hunt_history({"project": "/p", "limit": 10}))
    assert len(out["sessions"]) == 3, out
    assert "truncated" not in out, out
    assert "total_sessions" not in out, out
