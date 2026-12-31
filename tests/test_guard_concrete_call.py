"""0.6.153 (Adoption D): Guard-Blockmeldung nennt den fallbezogenen Aufruf.

Bis 0.6.152 standen in der Meldung nur Platzhalter (``<datei>``). Gemessen
(30 Tage, 2.019 Blocks): nach terminal-Bloecken folgten nur 74/1.376 (5 %)
einem code_*-Aufruf; 57 % der Folgekommandos wichen in python/awk-Skripte aus.
Jetzt setzt der Guard den Pfad (und den Suchbegriff) aus dem Kommando ein.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile

import pytest

from code_intel._hints import call_hint
from code_intel.hooks import _guard_concrete_call, on_grep_guard


@pytest.fixture()
def workdir():
    # Nicht tmp_path: dessen Pfad enthaelt "pytest-of-…" und faellt in die
    # _ALLOWED-Ausnahme (\bpytest\b) — der Guard wuerde gar nicht blocken.
    d = tempfile.mkdtemp(prefix="ci_guard_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def src(workdir):
    f = os.path.join(workdir, "app.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("def foo():\n    return 1\n")
    return f


@pytest.fixture(autouse=True)
def _guard_on(monkeypatch):
    for var in (
        "CODE_INTEL_GREP_GUARD",
        "CODE_INTEL_READ_FILE_GUARD",
        "CODE_INTEL_SEARCH_FILES_GUARD",
    ):
        monkeypatch.delenv(var, raising=False)


def test_grep_nennt_pfad_und_suchbegriff(src):
    out = on_grep_guard(
        tool_name="terminal", args={"command": f"grep -n foo {src}"}
    )
    assert out and out["action"] == "block"
    msg = out["message"]
    assert "Konkret fuer diesen Aufruf:" in msg
    assert call_hint("search", query="foo", path=src) in msg


def test_grep_mit_gequotetem_pfad(src):
    out = on_grep_guard(
        tool_name="terminal", args={"command": f'grep -rn "foo" "{src}"'}
    )
    assert out and out["action"] == "block"
    assert f'path="{src}"' in out["message"]
    assert 'query="foo"' in out["message"]


def test_grep_regex_muster_bleibt_frei(src):
    """0.6.154: Regex ist nicht ersetzbar (code_search search: 0 Treffer)."""
    out = on_grep_guard(
        tool_name="terminal", args={"command": f'grep -n "def foo|return" {src}'}
    )
    assert out is None


def test_lesekommando_nennt_overview_pfad(src):
    out = on_grep_guard(tool_name="terminal", args={"command": f"cat {src}"})
    assert out and out["action"] == "block"
    msg = out["message"]
    assert "Konkret fuer diesen Aufruf:" in msg
    assert call_hint("overview", path=src) in msg


def test_glob_pfad_ohne_konkrete_zeile(workdir):
    out = on_grep_guard(
        tool_name="terminal", args={"command": f"cat {workdir}/*.py"}
    )
    assert out and out["action"] == "block"
    assert "Konkret fuer diesen Aufruf" not in out["message"]


def test_fehlender_pfad_ohne_konkrete_zeile(workdir):
    missing = os.path.join(workdir, "gibtsnicht.py")
    out = on_grep_guard(
        tool_name="terminal", args={"command": f"grep -n foo {missing}"}
    )
    assert out and out["action"] == "block"
    assert "Konkret fuer diesen Aufruf" not in out["message"]


def test_guard_payload_wird_als_origin_guard_geloggt(src, tmp_path, monkeypatch):
    """0.6.154: gelieferter Ersatz-Payload schreibt eine origin=guard-Zeile."""
    log = tmp_path / "usage.jsonl"
    monkeypatch.setenv("PLUGIN_USAGE_LOG", str(log))
    out = on_grep_guard(
        tool_name="terminal",
        args={"command": f"grep -n foo {src}"},
        session_id="s1",
    )
    assert out and out["action"] == "block"
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert rows and rows[-1]["origin"] == "guard"
    assert (rows[-1]["tool"], rows[-1]["op"], rows[-1]["session_id"]) == (
        "code_search", "search", "s1",
    )


def test_helper_ohne_pfad_leer():
    assert _guard_concrete_call("cat /etc/hosts", {}) == ("", "")
    assert _guard_concrete_call("", {}) == ("", "")
