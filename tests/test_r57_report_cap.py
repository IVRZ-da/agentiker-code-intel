"""R57-02 (P2): Legacy bug_hunt_report format=markdown wurde auf 81 Zeichen gekuerzt.

Der Markdown-Report ist ein einzelnes String-Feld im JSON-Dict; ``cap_output``
kannte nur "ungekuerzt" (None) oder "fix auf MIN_STRING_CHARS=80". Ab ~24
Findings (> 8 KB) blieb deshalb ``report[:80] + "…"`` uebrig. Stufe 2b
(``_fit_long_strings``) kuerzt wenige lange Strings jetzt budgetbezogen.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


class _Ctx:
    def __init__(self):
        self.tools: dict[str, dict] = {}

    def register_tool(self, name=None, **kw):
        self.tools[name] = kw


@pytest.fixture()
def bughunt_tools(tmp_path: Path, monkeypatch):
    import code_intel

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("BUGHUNT_DATA_DIR", raising=False)
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
    ctx = _Ctx()
    code_intel._register_bughunt(ctx)
    return ctx.tools


def _session_with_findings(tools: dict, count: int) -> str:
    started = json.loads(tools["bug_hunt_start"]["handler"]({"project": "/probe/repo"}))
    sid = started["session_id"]
    for i in range(1, count + 1):
        tools["bug_hunt_finding"]["handler"]({
            "hunt_id": sid,
            "title": f"Finding {i} " + "x" * 40,
            "severity": "P3",
            "file": f"f{i}.py",
            "line": i,
            "description": "d" * 80,
            "evidence": "e" * 80,
        })
    return sid


def test_legacy_markdown_report_40_findings_keeps_budget_sized_report(bughunt_tools):
    from code_intel._limits import MAX_OUTPUT_BYTES

    sid = _session_with_findings(bughunt_tools, 40)
    out = bughunt_tools["bug_hunt_report"]["handler"](
        {"hunt_id": sid, "format": "markdown"}
    )
    text = out if isinstance(out, str) else json.dumps(out)
    assert len(text.encode("utf-8")) <= MAX_OUTPUT_BYTES
    data = json.loads(text)
    report = data.get("report", "")
    # Frueher 81 Zeichen (report[:80] + "…") — jetzt der Grossteil des Budgets.
    assert len(report) >= 4000, len(report)
    assert "# Bug-Hunt Report" in report
    assert data.get("status") in ("partial", "ok")
    # Die Kuerzung bleibt sichtbar (Strings werden annotiert).
    truncated = data.get("truncated")
    if isinstance(truncated, dict):
        assert "report" in truncated.get("strings", [])
    else:
        assert data.get("status") == "partial" or data.get("truncated")


def test_legacy_markdown_report_20_findings_unveraendert(bughunt_tools):
    sid = _session_with_findings(bughunt_tools, 20)
    out = bughunt_tools["bug_hunt_report"]["handler"](
        {"hunt_id": sid, "format": "markdown"}
    )
    text = out if isinstance(out, str) else json.dumps(out)
    data = json.loads(text)
    assert data.get("status") == "ok"
    assert len(data.get("report", "")) > 5000
    assert not data.get("truncated")


def test_cap_output_long_single_string_uses_budget():
    from code_intel._limits import MAX_OUTPUT_BYTES, cap_output

    payload = {"status": "ok", "path": "/x", "report": "# Kopf\n" + ("Zeile\n" * 4000)}
    raw = json.dumps(payload)
    assert len(raw.encode("utf-8")) > MAX_OUTPUT_BYTES

    data = json.loads(cap_output(raw, hint="h"))
    assert len(data["report"]) >= 4000
    assert data["report"].startswith("# Kopf\n")
    assert data["truncated"]["strings"] == ["report"]
    assert len(json.dumps(data, ensure_ascii=False).encode("utf-8")) <= MAX_OUTPUT_BYTES


def test_cap_output_many_short_strings_still_stub():
    """Skalar-Dicts (viele Strings) bleiben in Stufe 3 (R52-21)."""
    from code_intel._limits import cap_output

    payload = {f"k{i}": "v" * 200 for i in range(200)}
    data = json.loads(cap_output(json.dumps(payload)))
    assert data["truncated"] is True
