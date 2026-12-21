"""P3-Block aus Bughunt Runde 2: A7, B8, B9, B10, B11, C9, C10, C11, C12.

A8 (DOMAINS/memory_hint/persist_analysis_session), C13 (FRAMEWORK_MAP/
frameworks_required), C14 (Anker-Patterns) und C15 (Legacy-grep) sind in
0.6.18 nachgezogen und in test_pattern_fixtures.py bzw. test_scanrunner*.py
gepinnt. C11 war bereits korrekt (aeltere Zerlegung per split(":")).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from code_intel.bughunt import bughunt_core as core_module
from code_intel.bughunt.tools import base
from code_intel.bughunt.tools import scan as scan_tools
from code_intel.bughunt.tools import session as session_tools

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def core(tmp_path, monkeypatch):
    import code_intel.bughunt.core.model as model
    import code_intel.bughunt.core.patterns as patterns
    import code_intel.bughunt.core.persistence as persistence
    import code_intel.bughunt.core.tracking as tracking

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    pattern_dir = tmp_path / "patterns"
    pattern_dir.mkdir()
    for mod in (model, persistence, patterns, tracking):
        monkeypatch.setattr(mod, "SESSIONS_DIR", sessions, raising=False)
        monkeypatch.setattr(mod, "DATA_DIR", tmp_path, raising=False)
        monkeypatch.setattr(mod, "PATTERNS_DIR", pattern_dir, raising=False)
        monkeypatch.setattr(mod, "PLUGIN_DIR", tmp_path, raising=False)
    monkeypatch.setattr(core_module, "SESSIONS_DIR", sessions, raising=False)
    monkeypatch.setattr(core_module, "PATTERNS_DIR", pattern_dir, raising=False)
    monkeypatch.setattr(core_module, "PLUGIN_DIR", PLUGIN_ROOT, raising=False)
    monkeypatch.setattr(base, "_CORE_MODULE", core_module)
    core_module.init_patterns()
    return core_module


def _call(handler, args: dict) -> dict:
    raw = handler(args)
    return json.loads(raw) if isinstance(raw, str) else raw


# ─── B8: null/falscher Typ im Dispatcher ────────────────────────────────

class _Tool:
    def __init__(self, name, schema, handler=None):
        self.name = name
        self.schema = schema
        self.handler_module = "scout.tests.fake"
        self.handler_name = "run"
        self.description = "fake"
        self.handler = handler






# ─── B9: preset + patterns zusammen ─────────────────────────────────────

def test_preset_and_explicit_patterns_are_merged(core):
    from code_intel.bughunt.bughunt_patterns import resolve_preset

    preset_ids = resolve_preset("nextjs-storefront")
    resolved, _, _, _stats = scan_tools._resolve_scan_patterns(
        preset_ids + ["S001"], "nextjs-storefront", [], core, scan_path=str(PLUGIN_ROOT))
    ids = {p.pattern_id for p in resolved}
    assert "S001" in ids
    assert len(ids) >= len(preset_ids)


# ─── B10: Fehlermeldungen mit Handlungswert ──────────────────────────────

def test_invalid_category_lists_allowed_values(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    out = _call(session_tools.bug_hunt_finding, {
        "session_id": session.session_id, "title": "x", "severity": "P2",
        "category": "gibt-es-nicht", "file": "a.py", "line": 1,
    })
    assert out["status"] == "error"
    assert "erlaubt:" in (out.get("message") or out.get("error") or "")


def test_invalid_report_format_is_rejected(core):
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    out = _call(session_tools.bug_hunt_report, {
        "session_id": session.session_id, "format": "pdf"})
    assert out["status"] == "error"
    assert "json, markdown" in (out.get("message") or out.get("error") or "")


# ─── C9: Nicht-Dict-Antworten sind kein "ok" ─────────────────────────────

@pytest.mark.parametrize("payload", ["null", "[]", "42", '"text"'])
def test_non_dict_code_intel_payload_is_not_ok(payload):
    from code_intel.bughunt.bughunt_scanrunner import _interpret_code_intel_result

    ok, detail = _interpret_code_intel_result("code_lsp", payload)
    assert ok is False
    assert "unerwartete Antwortform" in str(detail)


def test_dict_payload_stays_ok():
    from code_intel.bughunt.bughunt_scanrunner import _interpret_code_intel_result

    ok, payload = _interpret_code_intel_result("code_lsp", {"findings": []})
    assert ok is True and payload == {"findings": []}


# ─── C10/C11: Einzeldatei und Doppelpunkt im Pfad ────────────────────────

def test_single_file_scan_keeps_the_path(tmp_path):
    from code_intel.bughunt._compat.grep_batch import grep_batch

    target = tmp_path / "one.py"
    target.write_text("import os\n", encoding="utf-8")
    # Mit Glob: das war der eigentliche Befund — _glob_match pruefte gegen
    # relpath(".") und verwarf jeden Treffer.
    result = grep_batch(
        [{"pattern_id": "F1", "scan_query": "import", "scan_file_glob": "**/*.py"}],
        str(target))
    assert len(result["F1"]) == 1, result
    assert result["F1"][0]["file"].endswith("one.py")


def test_single_file_regex_scan(tmp_path):
    from code_intel.bughunt._compat.regex_scan import regex_batch

    target = tmp_path / "one.py"
    target.write_text("x = 1\n", encoding="utf-8")
    result = regex_batch(
        [{"pattern_id": "R1", "scan_query": r"x\s*=", "scan_file_glob": "**/*.py"}],
        str(target))
    assert len(result["R1"]) == 1, result


def test_grep_line_with_colon_in_filename():
    """C11: 'dir/a:1.py:12:inhalt' wurde frueher falsch zerlegt."""
    from code_intel.bughunt._compat.grep_batch import _parse_grep_line

    parsed = _parse_grep_line("dir/a:1.py:12:print(x)")
    assert parsed["file"] == "dir/a:1.py"
    assert parsed["line"] == 12
    assert parsed["match"] == "print(x)"


# ─── C12: Include-Gruppen normalisiert ───────────────────────────────────

def test_same_include_set_runs_once(tmp_path):
    """C12: verschiedene Schreibweisen desselben Dateisatzes liefen doppelt."""
    from code_intel.bughunt._compat.grep_batch import grep_batch

    (tmp_path / "a.js").write_text("let x = 1\n", encoding="utf-8")
    (tmp_path / "b.tsx").write_text("const y = 2\n", encoding="utf-8")

    # Zwei Schreibweisen desselben Dateisatzes: ein Lauf, kein Doppeltreffer.
    result = grep_batch([
        {"pattern_id": "G1", "scan_query": r"let\s", "scan_file_glob": "*.{js,tsx}"},
        {"pattern_id": "G2", "scan_query": r"let\s", "scan_file_glob": "*.{tsx,js}"},
    ], str(tmp_path))
    assert len(result["G1"]) == 1, result
    assert len(result["G2"]) == 1, result


def _schema(op: str) -> dict:
    import json as _json

    path = PLUGIN_ROOT / "bughunt" / "data" / "tool_schemas.json"
    return {e["name"]: e for e in _json.loads(path.read_text(encoding="utf-8"))}[op]["schema"]


def test_fix_persists_the_instruction_but_not_a_status(core):
    """B11: die Beschreibung versprach 'status fixed', der Handler setzte nichts."""
    session = core.BugHuntSession(project=str(PLUGIN_ROOT))
    core.save_session(session)
    created = _call(session_tools.bug_hunt_finding, {
        "session_id": session.session_id, "title": "exec", "severity": "P1",
        "file": "a.py", "line": 3})
    import json as _json

    from code_intel.bughunt.tools import scan as scan_mod
    raw = scan_mod.bug_hunt_fix({
        "session_id": session.session_id, "finding_id": created["finding_id"],
        "fix_instruction": "Ersetze exec durch execFile"})
    out = _json.loads(raw) if isinstance(raw, str) else raw

    assert out["suggested_fix_saved"] is True
    assert out["finding_status"] == "open", "fix behauptet keinen erledigten Fix"
    reloaded = core.load_session(session.session_id)
    finding = next(f for f in reloaded.findings if f["id"] == created["finding_id"])
    assert finding["suggested_fix"] == "Ersetze exec durch execFile"
    assert finding["status"] == "open"


def test_fix_schema_no_longer_promises_a_status_change():
    desc = _schema("bug_hunt_fix")["description"]
    assert "NOT changed" in desc
    assert "status fixed" not in desc


def test_schemas_declare_the_parameters_the_handlers_read():
    """B11: undeklarierte Lese-Parameter — deklarieren oder den Code entfernen.

    `finding`s status/suggested_fix/pattern_id und `pattern`s filter_pattern_id/
    auto_deduce wurden aus dem Code entfernt (Status setzt triage, den Fix
    fix, pattern_id der Scan-Runner) — das 8er-Parameter-Budget bleibt so
    eingehalten. `evidence` ist seit R4-01 deklariert: ohne eigenen Parameter
    speicherte der Handler die Beschreibung doppelt und der Report druckte sie
    als Beweis. history liest path/symbol und deklariert sie.
    """
    finding = _schema("bug_hunt_finding")["parameters"]["properties"]
    assert "category" in finding
    assert "evidence" in finding
    for removed in ("status", "suggested_fix", "pattern_id"):
        assert removed not in finding, removed
    assert len(finding) <= 8
    history = _schema("bug_hunt_history")["parameters"]["properties"]
    for key in ("path", "symbol"):
        assert key in history, key
    pattern = _schema("bug_hunt_pattern")["parameters"]["properties"]
    # R8: filter_pattern_id ist in pattern_id aufgegangen (Budget 8 bleibt).
    assert "pattern_id" in pattern
    assert "filter_pattern_id" not in pattern
    assert "category" in pattern
    assert "auto_deduce" not in pattern
    assert len(pattern) <= 8


def test_triage_descriptions_describe_a_write_not_a_filter():
    tr = _schema("bug_hunt_triage")["parameters"]["properties"]
    assert "New severity" in tr["severity"]["description"]
    assert "New workflow status" in tr["status"]["description"]
