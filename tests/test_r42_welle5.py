"""R42-P3-Sammelposten (0.6.114) — Regressionstests fuer Welle 5.

Die Faelle sind aus `scratch/r42w5/probe_*.py` abgeleitet: dort gegen echte
Handler gemessen, hier als Test mit denselben Erwartungen.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _json(payload):
    return json.loads(payload)


@pytest.fixture(autouse=True)
def _json_output_mode():
    """Die Ops liefern Text, solange kein Ausgabemodus gesetzt ist."""
    import code_intel._fmt as _fmt

    token = _fmt.set_output_mode("json")
    try:
        yield
    finally:
        _fmt.reset_output_mode(token)


# ── A7: create auf existierender Datei ──────────────────────────────────────
def test_create_on_existing_file_is_skipped_not_ok(tmp_path):
    from code_intel.lsp._uris import path_to_uri
    from code_intel.lsp.extra.actions import _apply_resource_operation

    f = tmp_path / "vorhanden.py"
    f.write_text("x = 1\n")

    res = _apply_resource_operation({"kind": "create", "newUri": path_to_uri(str(f))})

    assert res["status"] == "skipped", res
    assert "already exists" in res["note"]
    assert f.read_text() == "x = 1\n"


# ── A8: unlesbare Datei im Migration-Report ─────────────────────────────────
@pytest.mark.skipif(os.geteuid() == 0, reason="root liest auch 0000-Dateien")
def test_migration_reports_unreadable_file(tmp_path):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "a.py").write_text("x = 1\n")
    secret = tmp_path / "secret.py"
    secret.write_text("x = 9\n")
    os.chmod(secret, 0)
    try:
        res = _json(code_migration_tool(
            path=str(tmp_path), dry_run=True,
            rules=[{"pattern": "x = $A", "rewrite": "z = $A", "file_glob": "**/*.py"}],
        ))
    finally:
        os.chmod(secret, stat.S_IRUSR | stat.S_IWUSR)

    assert res["skipped_files_count"] >= 1, res
    assert any("secret.py" in entry["file"] for entry in res["skipped_files"])
    assert res["status"] == "partial"


# ── A9: Regel-Fehler bricht den Lauf nicht ab ───────────────────────────────
def test_migration_reports_rule_error_as_partial(tmp_path):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "a.py").write_text("x = 1\n")
    res = _json(code_migration_tool(
        path=str(tmp_path), dry_run=False,
        rules=[
            {"pattern": "x = $A", "rewrite": "z = $A", "file_glob": "**/*.py"},
            # TS-Syntax auf Python: ast-grep wirft "cannot get matcher".
            {"pattern": "def $F($$$ARGS) { $$$BODY }",
             "rewrite": "def $F($$$ARGS) { pass }", "file_glob": "**/*.py"},
        ],
    ))

    assert res["status"] == "partial", res
    assert res["rule_error_count"] >= 1
    # Regel 1 hat trotzdem geschrieben — der Teilstand bleibt sichtbar.
    assert "z = 1" in (tmp_path / "a.py").read_text()


# ── A10: dry_run laeuft auf demselben Pfad wie der Apply ────────────────────
@pytest.mark.parametrize("new_body", ["def m(self):\nreturn 2\n", "return 3\n"])
def test_replace_body_dry_run_matches_apply(tmp_path, new_body):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    src = "class A:\n    def m(self):\n        return 1\n"
    f_dry = tmp_path / "dry.py"
    f_dry.write_text(src)
    f_app = tmp_path / "app.py"
    f_app.write_text(src)

    r_dry = _json(code_replace_body_tool(
        path=str(f_dry), symbol="m", new_body=new_body, dry_run=True))
    r_app = _json(code_replace_body_tool(
        path=str(f_app), symbol="m", new_body=new_body, dry_run=False))

    if r_app.get("status") == "ok":
        assert r_dry["would_write"] == f_app.read_text()
    else:
        assert r_dry["status"] == "error"
        assert f_app.read_text() == src


# ── A11: UNC-Roundtrip ─────────────────────────────────────────────────────
def test_unc_roundtrip_is_reversible():
    from code_intel.lsp._uris import path_to_uri, uri_to_path

    uri = path_to_uri("//server/share/x.ts")
    assert uri == "file://server/share/x.ts"
    assert uri_to_path(uri) == "//server/share/x.ts"


def test_posix_roundtrip_unchanged():
    from code_intel.lsp._uris import path_to_uri, uri_to_path

    assert uri_to_path(path_to_uri("/tmp/x.ts")) == "/tmp/x.ts"
    assert uri_to_path("file:///C:/x") == "C:/x"


# ── duplicates: Zeitbudget ist partial ─────────────────────────────────────
def test_duplicates_timeout_reports_partial(tmp_path, monkeypatch):
    from code_intel.tools import duplicates_extractor as dups

    logs = []
    monkeypatch.setattr(dups.logger, "warning", lambda *a, **k: logs.append(a))

    def fake_groups(*args, **kwargs):
        return [], True

    monkeypatch.setattr(dups, "_detect_duplicate_groups", fake_groups)
    out = dups._format_duplicate_results([], top_n=5, total_functions=3,
                                         path=str(tmp_path), timed_out=True)
    data = _json(out)
    assert data["status"] == "partial"
    assert data["partial"] is True
    assert data["timed_out"] is True


# ── C14/C15/C16/C17: unused_finder ─────────────────────────────────────────
def test_unused_functions_report_files_scanned(tmp_path):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "a.go").write_text("package main\n\nfunc Helper() int {\n\treturn 1\n}\n")
    res = _json(code_unused_finder_tool(path=str(tmp_path), kinds=["functions"]))

    assert res["files_scanned"] > 0
    assert res["scan_files"]["functions"] > 0


def test_unused_functions_respect_depth(tmp_path):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "tief" / "tiefer").mkdir(parents=True)
    (tmp_path / "flach.py").write_text("def flat_unused():\n    return 1\n")
    (tmp_path / "tief" / "tiefer" / "b.py").write_text("def deep_unused():\n    return 1\n")

    res = _json(code_unused_finder_tool(path=str(tmp_path), kinds=["functions"], depth=1))
    names = [u["name"] for f in res["files"] for u in f["unused"]]

    assert "flat_unused" in names
    assert "deep_unused" not in names


def test_same_name_definitions_are_told_apart(tmp_path):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "core.py").write_text(
        "class Base:\n    def run(self):\n        return 1\n\n\n"
        "class Child:\n    def run(self):\n        return 2\n"
    )
    res = _json(code_unused_finder_tool(path=str(tmp_path), kinds=["functions"]))
    run_lines = [u["line"] for f in res["files"] for u in f["unused"] if u["name"] == "run"]

    assert sorted(run_lines) == [2, 7], res


def test_go_types_get_their_own_kind(tmp_path):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "t.go").write_text(
        "package main\n\ntype WeitWeg struct {\n\tA int\n}\n\ntype Alias = int\n\n"
        "func Unused() int {\n\treturn 1\n}\n")
    res = _json(code_unused_finder_tool(path=str(tmp_path), kinds=["functions"]))
    kinds = {u["name"]: u["kind"] for f in res["files"] for u in f["unused"]}

    assert kinds["WeitWeg"] == "struct"
    assert kinds["Alias"] == "type"
    assert kinds["Unused"] == "function"


# ── C20: tests_for_symbol ohne Position ────────────────────────────────────
def test_tests_for_symbol_requires_position(tmp_path):
    from code_intel.tools.symbol_tests import code_tests_for_symbol_tool

    f = tmp_path / "x.py"
    f.write_text("def foo():\n    return 1\n")
    res = _json(code_tests_for_symbol_tool(path=str(f)))

    assert res["status"] == "error"
    assert "line or symbol required" in res["error"]


# ── C10/C11/C12/C13: type_hierarchy ────────────────────────────────────────
def test_anonymous_supertype_has_file_and_declaration_line(tmp_path):
    from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

    f = tmp_path / "k.ts"
    f.write_text("class Base {}\nexport default class extends Base {\n  x() { return 1; }\n}\n")
    supers = _ast_type_hierarchy_supertypes(str(f), 2)

    assert supers and supers[0]["name"] == "Base"
    assert supers[0]["file"] == str(f)
    assert supers[0]["line"] == 1
    assert supers[0]["kind"] == "class"


def test_type_hierarchy_json_respects_direction(tmp_path, monkeypatch):
    from code_intel.lsp import tools_core

    # Der Ausgabemodus ist prozessweit und wird von anderen Testmodulen
    # umgeschaltet; hier interessiert nur der JSON-Zweig.
    monkeypatch.setattr(tools_core, "json_mode", lambda: True)
    f = tmp_path / "h.py"
    f.write_text("class Base:\n    pass\n\n\nclass Child(Base):\n    pass\n")
    res = _json(tools_core.code_type_hierarchy_tool(
        path=str(f), line=5, direction="subtypes"))

    assert res["supertypes"] == []
    assert res["subtypes"] is not None


def test_type_hierarchy_warns_without_fallback_language(tmp_path, monkeypatch):
    from code_intel.lsp import tools_core

    monkeypatch.setattr(tools_core, "json_mode", lambda: True)
    f = tmp_path / "t.go"
    f.write_text("package main\n\ntype Base struct{}\n\ntype Child struct {\n\tBase\n}\n")
    res = _json(tools_core.code_type_hierarchy_tool(
        path=str(f), line=5, direction="supertypes"))

    warnings = " ".join(res.get("warnings") or [])
    assert "no AST type-hierarchy fallback" in warnings, res


# ── C21: call_hierarchy format ─────────────────────────────────────────────
def test_call_hierarchy_accepts_tree_format(tmp_path):
    from code_intel.lsp.call_hierarchy import code_call_hierarchy_tool

    f = tmp_path / "y.py"
    f.write_text("def a():\n    b()\n\n\ndef b():\n    pass\n")
    res = _json(code_call_hierarchy_tool(path=str(f), symbol="a", format="tree"))

    assert res.get("format") == "tree"
    assert res.get("tree") == res.get("rendered")


def test_call_hierarchy_rejects_unknown_format(tmp_path):
    from code_intel.lsp.call_hierarchy import code_call_hierarchy_tool

    f = tmp_path / "y.py"
    f.write_text("def a():\n    pass\n")
    res = _json(code_call_hierarchy_tool(path=str(f), symbol="a", format="mermaid"))

    assert res["status"] == "error"
    assert "format" in res["error"]


# ── C22: batch erbt nur passende Basis-Felder ──────────────────────────────
def test_batch_drops_base_fields_the_sub_op_cannot_take(tmp_path):
    import code_intel as ci
    from code_intel import namespaces as ns

    catalog = ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)
    f = tmp_path / "z.py"
    f.write_text("def a():\n    b()\n\n\ndef b():\n    pass\n")

    out = catalog["code_graph"]["handler"]({
        "op": "batch",
        "path": str(f),
        "direction": "LR",
        "ops": [{"op": "call_hierarchy", "symbol": "a"},
                {"op": "callers", "symbol": "b"}],
    })
    data = _json(out)
    stats = [entry.get("status") for entry in data.get("batch") or []]

    assert "error" not in stats, data
    dropped = data["batch"][0].get("dropped_base_fields") or []
    assert "direction" in dropped
