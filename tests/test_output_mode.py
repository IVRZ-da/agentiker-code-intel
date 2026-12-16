"""Ausgabe-Modus der Namespace-Dispatcher (0.6.42).

Drei Zusagen, die hier festgehalten werden:

1. ``format="json"`` ist der Default — ein Agent bekommt Daten, kein Panel.
2. ``_raw=True`` bleibt als Alias gültig (Scout sendet es unverändert).
3. ``format``/``_raw`` erreichen den op-Handler **nicht** — sonst kassiert er
   ein ``unexpected keyword argument``, und genau dieser Fehler war der Grund,
   warum Scout jahrelang leere Symbollisten bekam.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib

import pytest

from code_intel import namespaces as ns

SRC_FMT = pathlib.Path(__file__).resolve().parent.parent / "_fmt.py"


# ─── echtes _fmt-Modul (der conftest ersetzt code_intel._fmt durch einen Mock) ──

@pytest.fixture(scope="module")
def real_fmt():
    spec = importlib.util.spec_from_file_location("_code_intel_fmt_mode", SRC_FMT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


# ─── Dispatcher-Fixture ──────────────────────────────────────────────────────

@pytest.fixture
def captured():
    """Sammelt die Argumente, die beim op-Handler ankommen."""
    seen: dict = {}

    def _handler(args):
        seen.update(args)
        return json.dumps({"status": "ok", "args": args})

    return seen, _handler


@pytest.fixture
def search_spec(captured):
    seen, handler = captured
    catalog = {
        "code_symbols": {
            "schema": {
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string", "description": "file"}},
                    "required": ["path"],
                }
            },
            "handler": handler,
            "description": "symbols",
        }
    }
    specs = ns.build_tool_specs(catalog)
    spec = next(s for s in specs if s["name"] == "code_search")
    return spec, seen


# ═══════════════════════════════════════════════════════════════════════
# Schema
# ═══════════════════════════════════════════════════════════════════════

def test_control_fields_stay_out_of_the_schema(search_spec):
    """`format`/`_raw` kosten in jedem Turn mit — sie stehen deshalb nicht im
    Schema (harte Gates: code_edit 4200 / code_search 3600 Zeichen, 4900
    eager-Tokens). Der Handler akzeptiert sie trotzdem, siehe die
    Verdrahtungs-Tests unten und skills/SKILL.md.
    """
    spec, _ = search_spec
    props = spec["schema"]["parameters"]["properties"]
    assert "format" not in props
    assert "_raw" not in props


# ═══════════════════════════════════════════════════════════════════════
# Verdrahtung: Steuerfelder erreichen den Handler nicht
# ═══════════════════════════════════════════════════════════════════════

def test_control_fields_do_not_reach_the_op_handler(search_spec):
    spec, seen = search_spec
    spec["handler"]({"op": "symbols", "path": "x.py", "format": "json", "_raw": True})
    assert seen == {"path": "x.py"}, seen


def test_default_call_has_no_control_fields(search_spec):
    spec, seen = search_spec
    spec["handler"]({"op": "symbols", "path": "y.py"})
    assert seen == {"path": "y.py"}


def test_unknown_format_value_does_not_break_dispatch(search_spec):
    """R52-22: ein unbekanntes format wird abgelehnt, statt still ignoriert zu
    werden (Legacy-Fassade und Namespace-Pfad gleich). Vorher galt R10-13: der
    Wert blieb Parameter der Op."""
    spec, seen = search_spec
    out = spec["handler"]({"op": "symbols", "path": "z.py", "format": "yaml"})
    assert seen == {}
    data = json.loads(out)
    assert data["status"] == "error"
    assert "yaml" in data["error"]


def test_help_still_works_with_format(search_spec):
    spec, _ = search_spec
    out = spec["handler"]({"op": "help", "format": "json"})
    assert "help" in json.loads(out)


# ═══════════════════════════════════════════════════════════════════════
# echtes _fmt: JSON vs Panel
# ═══════════════════════════════════════════════════════════════════════

def test_json_mode_yields_plain_json(real_fmt):
    real_fmt.set_output_mode("json")
    assert real_fmt.json_mode() is True
    out = real_fmt.fmt_ok({"symbols": [{"name": "x"}]})
    assert "\x1b[" not in out and "│" not in out
    # Seit 0.6.47 trägt auch der Erfolg ein status-Feld — wie Fehler, Warnung
    # und Info. Vorher war Erfolg das einzige Format ohne (Befund 6a15a201).
    assert json.loads(out) == {"status": "ok", "symbols": [{"name": "x"}]}


def test_panel_mode_still_renders_a_panel(real_fmt):
    real_fmt.set_output_mode("panel")
    out = real_fmt.fmt_ok({"symbols": 1})
    assert "\x1b[" in out or "│" in out


def test_err_and_tables_are_json_in_agent_mode(real_fmt):
    real_fmt.set_output_mode("json")
    err = json.loads(real_fmt.fmt_err("kaputt"))
    assert err["status"] == "error" and err["error"] == "kaputt"
    rows = json.loads(real_fmt.fmt_table([{"a": 1}, {"a": 2}]))
    assert rows == [{"a": 1}, {"a": 2}]
    code = real_fmt.fmt_code("x = 1", lang="python")
    assert code == "x = 1" and "\x1b[" not in code


def test_mode_is_context_scoped(real_fmt):
    real_fmt.set_output_mode("panel")
    token = real_fmt.set_output_mode("json")
    assert real_fmt.json_mode() is True
    real_fmt.reset_output_mode(token)
    assert real_fmt.json_mode() is False


@pytest.mark.parametrize("value,expected", [
    (None, "json"), ("json", "json"), ("panel", "panel"), ("", "json"),
    (True, "json"), (False, "panel"), ("yaml", "json"), ("RAW", "json"),
])
def test_normalize_mode(real_fmt, value, expected):
    assert real_fmt.normalize_mode(value) == expected


def test_fmt_result_respects_agent_mode(real_fmt):
    real_fmt.set_output_mode("json")
    out = real_fmt.fmt_result({"a": 1}, raw=False)
    assert json.loads(out) == {"a": 1}


# ═══════════════════════════════════════════════════════════════════════
# _compact_result: Panel-Duplikate und Whitespace raus
# ═══════════════════════════════════════════════════════════════════════

def test_compact_result_drops_formatted_duplicate():
    payload = json.dumps({"symbols": [{"name": "x"}], "formatted": "x (L1)\n" * 50})
    data = json.loads(ns._compact_result(payload))
    assert "formatted" not in data
    assert data["symbols"] == [{"name": "x"}]


def test_compact_result_keeps_non_json_untouched():
    assert ns._compact_result("") == ""
    assert ns._compact_result("op help text") == "op help text"
    assert ns._compact_result(None) is None


def test_compact_result_switches_to_single_line_when_large():
    rows = [{"name": f"sym{i}", "line": i} for i in range(400)]
    out = ns._compact_result(json.dumps(rows, indent=2))
    assert "\n" not in out
    assert len(json.loads(out)) == 400


def test_compact_result_keeps_indent_for_small_payloads():
    out = ns._compact_result(json.dumps({"a": 1}))
    assert "\n" in out  # indent=2 bleibt bei kleinen Ergebnissen


# ═══════════════════════════════════════════════════════════════════════
# Op-eigener `format`-Parameter (dependency_graph: mermaid|tree)
#
# Regression für Runde-6-Befund f97c5809: _make_handler poppte `format` aus
# jedem Payload. dependency_graph deklariert den Namen selbst, bekam ihn nie
# zu sehen und fiel still auf mermaid zurück.
# ═══════════════════════════════════════════════════════════════════════

@pytest.fixture
def graph_spec():
    """code_graph mit einer Op, die `format` selbst deklariert."""
    seen: dict = {}

    def _handler(args):
        seen.update(args)
        return "graph LR\n  a --> b"

    catalog = {
        "code_dependency_graph": {
            "schema": {
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "root"},
                        "format": {
                            "type": "string",
                            "enum": ["mermaid", "tree"],
                            "description": "Output format: 'mermaid' (default) or 'tree'",
                        },
                    },
                    "required": ["path"],
                }
            },
            "handler": _handler,
            "description": "dep graph",
        }
    }
    spec = next(s for s in ns.build_tool_specs(catalog) if s["name"] == "code_graph")
    return spec, seen


def test_op_own_format_reaches_the_handler(graph_spec):
    spec, seen = graph_spec
    spec["handler"]({"op": "dependency_graph", "path": "/tmp", "format": "tree"})
    assert seen.get("format") == "tree", seen


def test_schema_keeps_the_op_format_enum(graph_spec):
    spec, _ = graph_spec
    prop = spec["schema"]["parameters"]["properties"]["format"]
    assert prop["enum"] == ["mermaid", "tree"]


def test_schema_description_does_not_promise_panel_for_that_group(graph_spec):
    spec, _ = graph_spec
    assert "format='panel'" not in spec["description"]


def test_op_own_format_is_not_mistaken_for_an_output_mode(graph_spec):
    spec, seen = graph_spec
    # R17-18 hat den Vertrag geaendert: 'panel' ist der Ausgabemodus und wird
    # konsumiert, auch wenn das Op selbst ein `format` deklariert. Der Handler
    # sieht kein format und die Ausgabe geht als Panel-Text raus.
    # (Frueher warf der Dispatcher hier einen Enum-Fehler — die Op-Werte
    # mermaid|tree galten als die einzige Wahrheit, obwohl der Aufrufer
    # sichtbar den Menschen-Modus wollte.)
    out = spec["handler"](
        {"op": "dependency_graph", "path": "/tmp", "format": "panel"}
    )
    assert "does not accept" not in out, out
    assert "format" not in seen, "der Ausgabemodus darf den Handler nicht erreichen"
    assert seen.get("path") == "/tmp", seen
    assert "graph LR" in out, out


def test_op_own_format_still_rejects_unknown_values(graph_spec):
    spec, seen = graph_spec
    out = json.loads(spec["handler"](
        {"op": "dependency_graph", "path": "/tmp", "format": "svg"}
    ))
    assert out["status"] == "error", out
    assert "mermaid" in out["error"], "die gueltigen Op-Werte muessen genannt werden"
    assert seen == {}, "der Handler darf diesen Wert nicht sehen"


def test_other_ops_in_the_same_group_keep_the_control_field(graph_spec):
    """Regel gilt pro Op, nicht pro Gruppe: eine Op ohne eigenes `format`
    bekommt das Steuerfeld weiterhin nicht zu sehen."""
    spec, seen = graph_spec
    spec["handler"]({"op": "help", "format": "json"})
    assert "format" not in seen


# ─── R8-04: overview auf ein Verzeichnis respektiert format=json ──────────────

def test_overview_directory_respects_json_mode(tmp_path, monkeypatch):
    """Vorher kam bei ``format=json`` Panel-Prosa mit ``\\n\\n``-Joins zurück —
    76 838 Zeichen auf ``tools/``, kein ``json.loads`` möglich."""
    from code_intel.tools import overview

    (tmp_path / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(overview, "json_mode", lambda: True)

    payload = json.loads(overview.code_overview_tool(str(tmp_path)))
    assert payload["status"] == "ok"
    assert payload["count"] == 1
    assert payload["files"][0]["symbols"]


def test_overview_directory_panel_mode_keeps_text(tmp_path, monkeypatch):
    from code_intel.tools import overview

    (tmp_path / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(overview, "json_mode", lambda: False)

    out = overview.code_overview_tool(str(tmp_path))
    assert "a.py" in out
