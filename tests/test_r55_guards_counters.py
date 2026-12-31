"""Runde 55 — R55-03 (Symlink-Wurzel), R55-07/R55-14 (Zaehler), R55-08 (Legacy).

R55-03: ``code_batch_refactor`` folgte einer Symlink-Wurzel (Link-Verzeichnis
oder Link im Elternpfad) und schrieb ausserhalb des uebergebenen Baums.
R55-07: bughunt op=list lieferte 21/60 Findings, meldete count/open_count/
counts_by_severity aber vor der Kappung.
R55-14: bughunt op=history: Top-Level-truncated beschrieb nur die Byte-Cap-
Stufe (of=50) statt der Gesamtzahl (total_sessions=60).
R55-08: Legacy-Fassade prueft Pflichtfelder/Leerzeichen nicht (R54-13 wirkte
nur im Namespace-Dispatcher).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _need_tree_sitter() -> None:
    pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


# --- R55-03: Symlink-Wurzel -------------------------------------------------


def test_batch_refactor_rejects_symlink_dir_root(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.batch import code_batch_refactor_tool

    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "a.py"
    target.write_text("old_fn()\n", encoding="utf-8")
    proj = tmp_path / "proj"
    proj.mkdir()
    link = proj / "dlink"
    os.symlink(outside, link)

    out = _json(code_batch_refactor_tool(
        str(link), "old_fn()", "new_fn()", dry_run=False, language="python",
    ))
    assert out["status"] == "error", out
    assert "symlink" in (out.get("error") or "").lower(), out
    assert target.read_text(encoding="utf-8") == "old_fn()\n"
    assert os.path.islink(link)


def test_batch_refactor_rejects_symlink_in_parent_path(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.batch import code_batch_refactor_tool

    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "b.py"
    target.write_text("old_fn()\n", encoding="utf-8")
    proj = tmp_path / "proj"
    (proj / "sub").mkdir(parents=True)
    os.symlink(outside, proj / "sub" / "plink")

    out = _json(code_batch_refactor_tool(
        str(proj / "sub" / "plink" / "b.py"), "old_fn()", "new_fn()",
        dry_run=False, language="python",
    ))
    assert out["status"] == "error", out
    assert target.read_text(encoding="utf-8") == "old_fn()\n"


# --- R55-07: bughunt list — Zaehler nach der Kappung -------------------------


def _list_payload(n_delivered: int = 21, total: int = 60) -> str:
    return json.dumps({
        "status": "partial",
        "count": total,
        "total": total,
        "open_count": total,
        "counts_by_severity": {"P0": 0, "P1": 0, "P2": 0, "P3": total, "INFO": 0},
        "findings": [
            {"title": f"F{i}", "severity": "P3", "status": "open"}
            for i in range(n_delivered)
        ],
        "truncated": {"dropped": total - n_delivered, "of": total, "hint": "x"},
    }, ensure_ascii=False)


def test_reconcile_count_findings_list_counters():
    from code_intel.namespaces import _reconcile_count

    data = _json(_reconcile_count(_list_payload()))
    assert data["count"] == 21, data["count"]
    assert data["count_before_truncation"] == 60, data
    assert data["open_count"] == 21, data["open_count"]
    assert data["open_count_before_truncation"] == 60, data
    assert data["counts_by_severity"]["P3"] == 21, data["counts_by_severity"]
    assert data["counts_by_severity_before_truncation"]["P3"] == 60, data


def test_reconcile_count_untruncated_findings_unchanged():
    from code_intel.namespaces import _reconcile_count

    payload = json.loads(_list_payload(n_delivered=60, total=60))
    payload.pop("truncated")
    assert _reconcile_count(json.dumps(payload, ensure_ascii=False)) == json.dumps(
        payload, ensure_ascii=False
    )


# --- R55-14: history — of/dropped auf die Gesamtzahl ------------------------


def test_reconcile_count_history_merges_two_truncation_stages():
    from code_intel.namespaces import _reconcile_count

    payload = {
        "status": "partial",
        "count": 37,
        "count_before_truncation": 50,
        "total_sessions": 60,
        "sessions": [{"session_id": f"s{i:02d}"} for i in range(37)],
        "truncated": {"dropped": 13, "of": 50, "hint": "x"},
        "truncated_before_cap": {"dropped": 10, "of": 60, "scope": "sessions"},
    }
    data = _json(_reconcile_count(json.dumps(payload)))
    assert data["truncated"]["of"] == 60, data["truncated"]
    assert data["truncated"]["dropped"] == 23, data["truncated"]
    assert data["count"] == 37 and data["count_before_truncation"] == 50, data


# --- R55-08: Legacy-Fassade prueft Pflichtfelder ---------------------------


def _legacy(schema: dict, handler):
    from code_intel._legacy_facade import legacy_facade

    return legacy_facade(schema, handler)


_SCHEMA = {
    "name": "code_workspace_symbols",
    "parameters": {
        "properties": {
            "query": {"type": "string"},
            "path": {"type": "string"},
        },
        "required": ["query", "path"],
    },
}


def test_legacy_facade_rejects_whitespace_required_field():
    called = []
    wrapped = _legacy(_SCHEMA, lambda args=None, **kw: called.append(1) or '{"status": "ok"}')
    out = _json(wrapped({"query": "   ", "path": "/tmp/r55-nonexistent.py"}))
    assert not called, called
    assert out["status"] == "error", out
    assert "query" in out["error"] and "missing_field" in out["error"], out


def test_legacy_facade_rejects_missing_required_field():
    called = []
    wrapped = _legacy(_SCHEMA, lambda args=None, **kw: called.append(1) or '{"status": "ok"}')
    out = _json(wrapped({}))
    assert not called, called
    assert out["status"] == "error", out
    assert "missing_field" in out["error"], out


def test_legacy_facade_accepts_valid_arguments():
    wrapped = _legacy(_SCHEMA, lambda args=None, **kw: '{"status": "ok", "n": 1}')
    out = _json(wrapped({"query": "add", "path": "/tmp/r55-nonexistent.py"}))
    assert out["status"] == "ok", out
    assert out["n"] == 1


def test_legacy_facade_path_blank_keeps_own_path_error():
    """``path`` mit Leerzeichen: die Pfadpruefung meldet, nicht missing_field."""
    wrapped = _legacy(_SCHEMA, lambda args=None, **kw: '{"status": "ok"}')
    out = _json(wrapped({"query": "add", "path": "   "}))
    assert out["status"] == "error", out
