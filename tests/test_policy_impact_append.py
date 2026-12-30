"""Impact-Anhang (t3): callers-Zeile im read_file-Ersatz.

Der read_file-Ersatz (policy._read_file_replacement) haengt an den overview-Text
eine knappe callers-Zeile je Top-Level-Symbol an — nur wenn eine Callgraph-DB
existiert, best effort, mit Zeitbudget. keine DB/keine Symbole/Fehler -> Ersatz
bleibt wie bisher.
"""

from __future__ import annotations

import importlib
import json
import sys
import time
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(scope="module")
def hooks_mod():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(scope="module")
def call_graph():
    return importlib.import_module("code_intel._call_graph")


@pytest.fixture(autouse=True)
def _clean(policy):
    policy.reset_ticket_store()
    yield
    policy.reset_ticket_store()


def _make_py(tmp_path: Path) -> Path:
    target = tmp_path / "mod.py"
    target.write_text("def foo(x):\n    return x + 1\n\n\ndef bar():\n    return foo(1)\n",
                      encoding="utf-8")
    return target


class TestReplacementAnhang:
    def test_impact_line_is_appended(self, policy, hooks_mod, tmp_path, monkeypatch):
        target = _make_py(tmp_path)
        line = "callers: foo=2, bar=0 — code_graph op=callers"
        monkeypatch.setattr(policy, "_impact_line", lambda resolved: line)
        monkeypatch.setattr(hooks_mod, "_overview_payload", lambda r, d: "OVERVIEW-PAYLOAD")
        monkeypatch.setattr(hooks_mod, "_record_guard_usage", lambda *a, **k: None)
        monkeypatch.setattr(hooks_mod, "auto_index_hint", lambda *a, **k: "")

        out = policy._read_file_replacement({"path": str(target)}, "s1")

        assert out is not None
        assert "OVERVIEW-PAYLOAD" in out
        assert out.endswith("\n" + line)
        assert "return x + 1" not in out

    def test_without_impact_no_extra_line(self, policy, hooks_mod, tmp_path, monkeypatch):
        target = _make_py(tmp_path)
        monkeypatch.setattr(policy, "_impact_line", lambda resolved: "")
        monkeypatch.setattr(hooks_mod, "_overview_payload", lambda r, d: "OVERVIEW-PAYLOAD")
        monkeypatch.setattr(hooks_mod, "_record_guard_usage", lambda *a, **k: None)

        out = policy._read_file_replacement({"path": str(target)}, "s1")

        assert out is not None and "callers:" not in out

    def test_impact_error_falls_back_to_passthrough(self, policy, hooks_mod, tmp_path, monkeypatch):
        """Wirft der Anhang, liefert die Middleware den normalen Pfad (fail-open)."""
        target = _make_py(tmp_path)

        def boom(resolved):
            raise RuntimeError("kaputt")

        monkeypatch.setattr(policy, "_impact_line", boom)
        monkeypatch.setattr(hooks_mod, "_overview_payload", lambda r, d: "OVERVIEW")
        monkeypatch.setattr(hooks_mod, "_record_guard_usage", lambda *a, **k: None)
        calls: list = []

        result = policy.on_tool_execution(
            tool_name="read_file", args={"path": str(target)},
            next_call=lambda args: (calls.append(args), "<<LINES>>")[1],
            session_id="s1",
        )

        assert calls, "next_call muss laufen, wenn der Ersatz wirft"
        assert result == "<<LINES>>"


class TestImpactLine:
    def test_no_callgraph_db_returns_empty(self, policy, call_graph, tmp_path, monkeypatch):
        monkeypatch.setattr(policy, "_top_level_symbol_names", lambda r, limit=3: ["foo"])
        monkeypatch.setattr(call_graph, "_project_root_for", lambda t: tmp_path)
        monkeypatch.setattr(call_graph, "call_graph_db_path", lambda root: str(tmp_path / "fehlt.db"))

        assert policy._impact_line(str(tmp_path / "mod.py")) == ""

    def test_existing_db_counts_callers(self, policy, call_graph, tmp_path, monkeypatch):
        db = tmp_path / "cg.db"
        db.write_text("", encoding="utf-8")
        monkeypatch.setattr(policy, "_top_level_symbol_names", lambda r, limit=3: ["foo", "bar"])
        monkeypatch.setattr(call_graph, "_project_root_for", lambda t: tmp_path)
        monkeypatch.setattr(call_graph, "call_graph_db_path", lambda root: str(db))
        edges = {
            "foo": [
                ("/a.py", "caller1", "calls", 3),
                ("/b.py", "caller2", "calls", 5),
                ("/a.py", "caller1", "calls", 9),  # Duplikat (file, src)
                ("/x.py", "impl", "implements", 1),  # keine call-Kante
            ],
            "bar": [],
        }
        monkeypatch.setattr(call_graph, "_load_edges", lambda root: edges)

        line = policy._impact_line(str(tmp_path / "mod.py"))

        assert line == "callers: foo=2, bar=0 — code_graph op=callers"

    def test_load_edges_error_falls_back_to_callers_of(self, policy, call_graph, tmp_path, monkeypatch):
        db = tmp_path / "cg.db"
        db.write_text("", encoding="utf-8")
        monkeypatch.setattr(policy, "_top_level_symbol_names", lambda r, limit=3: ["foo"])
        monkeypatch.setattr(call_graph, "_project_root_for", lambda t: tmp_path)
        monkeypatch.setattr(call_graph, "call_graph_db_path", lambda root: str(db))
        monkeypatch.setattr(call_graph, "_load_edges",
                            lambda root: (_ for _ in ()).throw(RuntimeError("anders")))
        monkeypatch.setattr(call_graph, "callers_of",
                            lambda root, name, depth=0: {"direct": [1, 2]})

        assert policy._impact_line(str(tmp_path / "mod.py")) == \
            "callers: foo=2 — code_graph op=callers"

    def test_all_sources_error_returns_empty(self, policy, call_graph, tmp_path, monkeypatch):
        db = tmp_path / "cg.db"
        db.write_text("", encoding="utf-8")
        monkeypatch.setattr(policy, "_top_level_symbol_names", lambda r, limit=3: ["foo"])
        monkeypatch.setattr(call_graph, "_project_root_for", lambda t: tmp_path)
        monkeypatch.setattr(call_graph, "call_graph_db_path", lambda root: str(db))
        monkeypatch.setattr(call_graph, "_load_edges",
                            lambda root: (_ for _ in ()).throw(RuntimeError("anders")))
        monkeypatch.setattr(call_graph, "callers_of",
                            lambda root, name, depth=0: (_ for _ in ()).throw(RuntimeError("x")))

        assert policy._impact_line(str(tmp_path / "mod.py")) == ""

    def test_no_symbols_returns_empty(self, policy, monkeypatch):
        monkeypatch.setattr(policy, "_top_level_symbol_names", lambda r, limit=3: [])
        assert policy._impact_line("/repo/src/app.py") == ""

    def test_slow_callers_times_out(self, policy, call_graph, tmp_path, monkeypatch):
        db = tmp_path / "cg.db"
        db.write_text("", encoding="utf-8")
        monkeypatch.setattr(policy, "_top_level_symbol_names", lambda r, limit=3: ["foo"])
        monkeypatch.setattr(call_graph, "_project_root_for", lambda t: tmp_path)
        monkeypatch.setattr(call_graph, "call_graph_db_path", lambda root: str(db))

        def slow(root):
            time.sleep(0.5)
            return {}

        monkeypatch.setattr(call_graph, "_load_edges", slow)
        monkeypatch.setattr(policy, "_IMPACT_TIMEOUT_S", 0.05)
        start = time.monotonic()

        assert policy._impact_line(str(tmp_path / "mod.py")) == ""
        assert time.monotonic() - start < 0.4


class TestTopLevelSymbols:
    def test_methods_are_filtered_and_limit_applied(self, policy, monkeypatch):
        import code_intel.tools.symbols_extractor as se

        payload = {"symbols": [
            {"name": "foo", "kind": "function"},
            {"name": "foo", "kind": "function"},
            {"name": "CONST", "kind": "variable"},
            {"name": "bar", "kind": "method"},
            {"name": "Main", "kind": "class"},
            {"name": "third", "kind": "function"},
            {"name": "fourth", "kind": "function"},
        ]}
        monkeypatch.setattr(se, "code_symbols_tool", lambda **kw: json.dumps(payload))

        assert policy._top_level_symbol_names("/repo/src/app.py") == ["foo", "Main", "third"]

    def test_symbol_tool_error_returns_empty(self, policy, monkeypatch):
        import code_intel.tools.symbols_extractor as se
        monkeypatch.setattr(se, "code_symbols_tool",
                            lambda **kw: (_ for _ in ()).throw(RuntimeError("x")))

        assert policy._top_level_symbol_names("/repo/src/app.py") == []
