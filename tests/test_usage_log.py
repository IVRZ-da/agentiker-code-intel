"""Nutzungs-Messung für code_intel + Bridge-Muster im Steering-Text.

Zwei Dinge werden hier festgenagelt:

1. ``usage.on_post_tool_call`` schreibt genau eine Zeile pro ``code_*``-Aufruf
   (und keine für Fremd-Tools) — die Grundlage jeder späteren „wird das genutzt?"-Aussage.
2. Der Subagenten-Steering-Text enthält ein *parsbares* ``tool_call``-Muster:
   sechs der sieben Dispatcher sind deferred, ein Name ohne Aufrufpfad ist ein
   toter Verweis.
"""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT))

import usage  # noqa: E402


@pytest.fixture()
def logfile(tmp_path, monkeypatch):
    target = tmp_path / "plugin-usage.jsonl"
    monkeypatch.setenv(usage.LOG_ENV, str(target))
    return target


def _rows(path: pathlib.Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ─── 1. Messung ────────────────────────────────────────────────────────────

def test_records_dispatcher_call_with_op(logfile):
    usage.on_post_tool_call(tool_name="code_search", arguments={"op": "symbols", "path": "x.py"},
                            session_id="s42")
    (row,) = _rows(logfile)
    assert row["plugin"] == "code_intel"
    assert (row["tool"], row["op"], row["session_id"]) == ("code_search", "symbols", "s42")
    assert row["error"] is False


def test_accepts_json_string_arguments(logfile):
    usage.on_post_tool_call(tool_name="code_lsp", arguments='{"op": "references", "line": 3}')
    assert _rows(logfile)[0]["op"] == "references"


def test_counts_legacy_tool_names(logfile):
    usage.on_post_tool_call(tool_name="code_symbols")
    usage.on_post_tool_call(tool_name="code_impact")
    assert [r["tool"] for r in _rows(logfile)] == ["code_symbols", "code_impact"]


def test_ignores_foreign_tools(logfile):
    for name in ("read_file", "terminal", "analysis", "plan_create", "codex"):
        usage.on_post_tool_call(tool_name=name)
    assert not logfile.exists() or _rows(logfile) == []


def test_never_raises_on_bad_payload(logfile):
    usage.on_post_tool_call(tool_name="code_edit", arguments="{kein json")
    usage.on_post_tool_call()
    (row,) = _rows(logfile)
    assert row["op"] is None


def test_shares_the_log_with_scout(logfile):
    """Beide Plugins schreiben in dieselbe Datei — eine Auswertung, zwei Quellen."""
    usage.on_post_tool_call(tool_name="code_graph", arguments={"op": "impact"})
    assert _rows(logfile)[0]["plugin"] == "code_intel"
    assert usage.log_path() == logfile


def test_guard_served_line_has_origin(logfile):
    """Guard-Ersatzleistung: eigene Zeile mit origin=guard, getrennt zaehlbar."""
    usage.record_guard_served("code_search", "overview", "s9")
    (row,) = _rows(logfile)
    assert row["origin"] == "guard"
    assert row["plugin"] == "code_intel"
    assert (row["tool"], row["op"], row["session_id"]) == ("code_search", "overview", "s9")
    assert row["error"] is False and row["status"] == "ok"
    assert row["ts"]


def test_firecrawl_mcp_calls_are_logged_with_their_own_plugin(logfile):
    """Firecrawl-MCP laeuft durch denselben Hook — plugin ist nicht code_intel."""
    usage.on_post_tool_call(tool_name="mcp__firecrawl__firecrawl_search",
                            arguments={"query": "x"}, session_id="s7")
    usage.on_post_tool_call(tool_name="mcp_firecrawl_firecrawl_scrape",
                            arguments={"url": "https://example.com"})
    rows = _rows(logfile)
    assert [r["plugin"] for r in rows] == ["firecrawl", "firecrawl"]
    assert rows[0]["tool"] == "mcp__firecrawl__firecrawl_search"
    assert rows[0]["session_id"] == "s7"


def test_plugin_of_maps_the_three_sources(logfile):
    assert usage.plugin_of("code_search") == "code_intel"
    assert usage.plugin_of("mcp__firecrawl__firecrawl_map") == "firecrawl"
    assert usage.plugin_of("firecrawl_search") == "firecrawl"
    assert usage.plugin_of("read_file") is None
    assert usage.is_firecrawl_tool("mcp__firecrawl__firecrawl_extract")
    assert not usage.is_firecrawl_tool("code_search")


# ─── 2. Steering-Text (eager Dispatcher: kein tool_call-Umweg mehr) ────────

def test_steering_matches_the_real_tool_surface():
    """Welche Dispatcher eager sind, entscheidet ``tools.tool_search``, nicht das Plugin.

    Gemessen 2026-12-02 (config ``tools.tool_search.enabled: on``): nur
    ``code_search`` steht im Tool-Set, die sechs anderen liegen hinter
    ``tool_search``/``tool_call``. Der frueher hier festgehaltene Vertrag
    ("``tool_search: off``, also kein ``tool_call`` im Text") gilt nicht mehr:
    ein Hinweis ohne Bridge-Weg schickt das Modell ins Leere, und das weicht
    dann auf ``cat``/``grep`` aus. Der Text muss BEIDE Wege nennen.
    """
    text = (PLUGIN_ROOT / "hooks.py").read_text(encoding="utf-8")
    assert "tool_call(" in text          # Bridge-Weg ist genannt
    assert "deferred" in text.lower()    # und als solcher markiert
    assert "code_search" in text


def test_steering_states_json_default():
    text = (PLUGIN_ROOT / "hooks.py").read_text(encoding="utf-8")
    assert "Output is JSON" in text
    assert "panel" in text  # format="panel" als Ausweg fuer Menschen


def test_steering_mentions_all_seven_dispatchers():
    text = (PLUGIN_ROOT / "hooks.py").read_text(encoding="utf-8")
    for name in ("code_search", "code_lsp", "code_graph", "code_edit",
                 "code_review", "code_git", "code_meta"):
        assert name in text, name
