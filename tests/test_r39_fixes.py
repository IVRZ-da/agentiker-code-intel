"""R39-Fixwelle — Tests fuer die Befunde der Bughunt-Runde 39.

Namensschema: `test_<thema>_...`, `-k`-Filter je Block in der Commit-Nachricht.
"""
import json

import pytest


def _json(raw):
    try:
        return json.loads(raw)
    except Exception:  # Panel-Ausgabe (fmt_err) im Fehlerfall
        return {"_panel": str(raw)}


# ── P2-01: Einzeldatei-Modus schreibt nur die Datei ─────────────────────────
def _make_tree(tmp_path):
    d = tmp_path / "proj"
    (d / "sub").mkdir(parents=True)
    (d / "target.ts").write_text("console.log(t)\n", encoding="utf-8")
    (d / "other.ts").write_text("console.log(o)\n", encoding="utf-8")
    (d / "sub" / "deep.ts").write_text("console.log(d)\n", encoding="utf-8")
    return d


def test_single_file_only_target_changes(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.batch import code_batch_refactor_tool

    d = _make_tree(tmp_path)
    tok = set_output_mode("json")
    try:
        raw = code_batch_refactor_tool(
            path=str(d / "target.ts"), pattern="console.log($X)",
            rewrite="console.info($X)", file_glob="*.ts",
            dry_run=False, language="typescript",
        )
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert (d / "target.ts").read_text(encoding="utf-8") == "console.info(t)\n"
    assert (d / "other.ts").read_text(encoding="utf-8") == "console.log(o)\n"
    assert (d / "sub" / "deep.ts").read_text(encoding="utf-8") == "console.log(d)\n"
    assert data.get("files_changed") == 1, data


def test_single_file_only_target_changes_fallback(tmp_path, monkeypatch):
    """Ohne ast-grep (Text-Fallback) darf ebenfalls nur die Datei geschrieben werden."""
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools import batch

    monkeypatch.setattr(batch, "_find_ast_grep", lambda: None)
    d = _make_tree(tmp_path)
    tok = set_output_mode("json")
    try:
        raw = batch.code_batch_refactor_tool(
            path=str(d / "target.ts"), pattern="console.log(",
            rewrite="console.info(", file_glob="*.ts",
            dry_run=False, language="typescript",
        )
    finally:
        reset_output_mode(tok)
    _json(raw)
    assert "console.info(" in (d / "target.ts").read_text(encoding="utf-8")
    assert (d / "other.ts").read_text(encoding="utf-8") == "console.log(o)\n"
    assert (d / "sub" / "deep.ts").read_text(encoding="utf-8") == "console.log(d)\n"


def test_directory_mode_still_writes_all(tmp_path):
    """Gegenprobe: Verzeichnismodus muss weiterhin alle Dateien erfassen."""
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.batch import code_batch_refactor_tool

    d = _make_tree(tmp_path)
    tok = set_output_mode("json")
    try:
        code_batch_refactor_tool(
            path=str(d), pattern="console.log($X)", rewrite="console.info($X)",
            file_glob="*.ts", dry_run=False, language="typescript",
        )
    finally:
        reset_output_mode(tok)
    assert "console.info" in (d / "other.ts").read_text(encoding="utf-8")
    assert "console.info" in (d / "sub" / "deep.ts").read_text(encoding="utf-8")


# ── P2-03: kein doppeltes BOM ───────────────────────────────────────────────
def test_bom_is_not_doubled(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    f = tmp_path / "b1.py"
    f.write_bytes(b"\xef\xbb\xbfprint(1)\n")
    status = _apply_workspace_edit({"changes": {f.as_uri(): [{
        "range": {"start": {"line": 0, "character": 0},
                  "end": {"line": 1, "character": 0}},
        "newText": "\ufeffprint(2)\n"}]}})
    assert status[0]["status"] == "ok", status
    data = f.read_bytes()
    assert data.count(b"\xef\xbb\xbf") == 1, data
    assert data == b"\xef\xbb\xbfprint(2)\n"


# ── P2-04: Resource-Operationen werden ausgefuehrt oder gemeldet ────────────
def test_resource_op_rename_applied(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    src = tmp_path / "old.py"
    src.write_text("x = 1\n", encoding="utf-8")
    dst = tmp_path / "new.py"
    status = _apply_workspace_edit({"documentChanges": [{
        "kind": "rename", "oldUri": src.as_uri(), "newUri": dst.as_uri()}]})
    assert status and status[0]["status"] == "ok", status
    assert dst.read_text(encoding="utf-8") == "x = 1\n"
    assert not src.exists()


def test_resource_op_delete_reported(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    f = tmp_path / "d.py"
    f.write_text("x = 1\n", encoding="utf-8")
    status = _apply_workspace_edit({"documentChanges": [{
        "kind": "delete", "oldUri": f.as_uri()}]})
    assert status[0]["status"].startswith("error:"), status
    assert "delete" in status[0]["status"]
    assert f.exists(), "delete darf nicht ausgefuehrt werden"


def test_resource_op_create(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    new = tmp_path / "sub" / "c.py"
    status = _apply_workspace_edit({"documentChanges": [{
        "kind": "create", "uri": new.as_uri(), "newUri": new.as_uri()}]})
    assert status[0]["status"] == "ok", status
    assert new.exists()


# ── P2-05: URI wird prozent-dekodiert ───────────────────────────────────────
def test_workspace_edit_uri_percent_decoded(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    f = tmp_path / "x y.py"
    f.write_text("alpha\n", encoding="utf-8")
    uri = "file://" + str(f).replace(" ", "%20")
    status = _apply_workspace_edit({"changes": {uri: [{
        "range": {"start": {"line": 0, "character": 0},
                  "end": {"line": 0, "character": 5}},
        "newText": "beta"}]}})
    assert status[0]["status"] == "ok", status
    assert f.read_text(encoding="utf-8") == "beta\n"


# ── P2-07: write_source lehnt Symlink-Ziele ab ─────────────────────────────
def test_write_source_rejects_symlink(tmp_path):
    from code_intel._offsets import write_source

    real = tmp_path / "real.py"
    real.write_text("orig = 1\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(real)
    with pytest.raises(OSError) as exc:
        write_source(str(link), "neu = 2\n")
    assert "symlink" in str(exc.value).lower()
    assert link.is_symlink()
    assert real.read_text(encoding="utf-8") == "orig = 1\n"


def test_write_source_allow_symlink_flag(tmp_path):
    from code_intel._offsets import write_source

    real = tmp_path / "real.py"
    real.write_text("orig = 1\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(real)
    write_source(str(link), "neu = 2\n", allow_symlink=True)
    assert not link.is_symlink()
    assert real.read_text(encoding="utf-8") == "orig = 1\n"


# ── P2-08: search_by_error auf TypeScript ───────────────────────────────────
def test_error_search_typescript_finds(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.search_by_error import code_search_by_error_tool

    f = tmp_path / "e.ts"
    f.write_text(
        "class MyError extends Error {}\n"
        "try { f() } catch (e) { g(e) }\n"
        "throw new MyError('x');\n",
        encoding="utf-8",
    )
    tok = set_output_mode("json")
    try:
        data = _json(code_search_by_error_tool(path=str(f), error="MyError"))
    finally:
        reset_output_mode(tok)
    # Vorher: files_scanned 0 (Query unmöglich) und total 0. Jetzt wird die
    # Datei geparst und die Klasse/der throw-Site gefunden.
    assert data.get("files_scanned") == 1, data
    assert data.get("total", 0) >= 1, data


# ── P2-09/P2-10: Import-Graph fuer Rust und Java ────────────────────────────
@pytest.mark.parametrize("name,code,expected", [
    ("m.rs", "use std::collections::HashMap;\n", "std::collections::HashMap"),
    ("M.java", "import java.util.List;\n", "java.util.List"),
])
def test_import_graph_rust_and_java(tmp_path, name, code, expected):
    from code_intel import _import_graph

    f = tmp_path / name
    f.write_text(code, encoding="utf-8")
    got = _import_graph.parse_imports_in_file(str(f))
    assert got, f"{name}: keine Imports erkannt"
    joined = " ".join(str(g) for g in got)
    assert expected in joined, (name, got)


# ── P2-11/P2-12: Presets auf Python und TSX ─────────────────────────────────
def test_preset_member_calls_python(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.search_extractor import code_search_tool

    f = tmp_path / "m.py"
    f.write_text("obj.meth(1)\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        data = _json(code_search_tool(path=str(f), preset="member_calls"))
    finally:
        reset_output_mode(tok)
    assert "_panel" not in data, data
    assert data.get("match_count", 0) >= 1, data


def test_preset_on_tsx_uses_typescript_query(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.search_extractor import code_search_tool

    f = tmp_path / "c.tsx"
    f.write_text("const el = <div>{obj.meth(1)}</div>;\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        data = _json(code_search_tool(path=str(f), preset="member_calls"))
    finally:
        reset_output_mode(tok)
    assert "_panel" not in data, data
    assert data.get("match_count", 0) >= 1, data


# ── P2-13/P2-14/P2-15: type_hierarchy-Supertypes ────────────────────────────
def _sup(path, line):
    from code_intel.tools import type_hierarchy as th
    return th._ast_type_hierarchy_supertypes(str(path), line) or []


def test_hierarchy_ts_generic_and_qualified_bases(tmp_path):
    f = tmp_path / "g.ts"
    f.write_text(
        "class A implements Store<Product> {}\n"
        "interface B extends BaseT<string> {}\n"
        "interface C extends a.b.Base {}\n",
        encoding="utf-8",
    )
    got_a = [s["name"] for s in _sup(f, 1)]
    got_b = [s["name"] for s in _sup(f, 2)]
    got_c = [s["name"] for s in _sup(f, 3)]
    assert got_a == ["Store"], got_a
    assert got_b == ["BaseT"], got_b
    assert got_c, got_c


def test_hierarchy_ts_abstract_and_class_expression(tmp_path):
    f = tmp_path / "ab.ts"
    f.write_text(
        "abstract class D extends Base {}\n"
        "const E = class extends Base {};\n",
        encoding="utf-8",
    )
    assert [s["name"] for s in _sup(f, 1)] == ["Base"]
    assert [s["name"] for s in _sup(f, 2)] == ["Base"]


def test_hierarchy_python_generic_and_splat(tmp_path):
    f = tmp_path / "g.py"
    f.write_text(
        "class A(Generic[T]):\n    pass\n"
        "class B(*bases):\n    pass\n",
        encoding="utf-8",
    )
    assert [s["name"] for s in _sup(f, 1)] == ["Generic"], _sup(f, 1)
    assert [s["name"] for s in _sup(f, 3)] == ["bases"], _sup(f, 3)


# ── P2-16/P2-17/P2-18: Subtypes ─────────────────────────────────────────────
def _subs(path, line):
    from code_intel.tools import type_hierarchy as th
    return th._ast_type_hierarchy_subtypes(str(path), line, {})


def test_hierarchy_subtypes_interface_root(tmp_path):
    (tmp_path / "base.ts").write_text("interface Root {}\n", encoding="utf-8")
    (tmp_path / "kid.ts").write_text("class Kid implements Root {}\n", encoding="utf-8")
    got = _subs(tmp_path / "base.ts", 1) or []
    assert [g.get("name") for g in got] == ["Kid"], got


def test_hierarchy_subtypes_mjs_extension(tmp_path):
    (tmp_path / "kid.ts").write_text("class Kid {}\n", encoding="utf-8")
    (tmp_path / "kid2.mjs").write_text("class Kid2 extends Kid {}\n", encoding="utf-8")
    got = _subs(tmp_path / "kid.ts", 1) or []
    assert "Kid2" in [g.get("name") for g in got], got


def test_hierarchy_subtypes_budget_counts_only_matching_language(tmp_path):
    """2100 .py-Dateien duerfen das Budget fuer ein .tsx-Ziel nicht fressen.

    R40-C08/A5: der Test legte vorher nur 60 Dateien an (das Budget von 2000
    wurde nie erreicht) und das Kind lag in derselben Datei — mit zurueckgedrehtem
    Fix blieb er gruen. Jetzt liegt das Fuellmaterial ueber dem Budget und das
    Kind getrennt in einer .ts-Datei.
    """
    for i in range(2100):
        (tmp_path / f"m{i}.py").write_text("x = 1\n", encoding="utf-8")
    target = tmp_path / "target.tsx"
    target.write_text("class Base {}\n", encoding="utf-8")
    (tmp_path / "kid.ts").write_text("class Kid extends Base {}\n", encoding="utf-8")
    got = _subs(target, 1) or []
    names = [g.get("name") for g in got]
    assert "Kid" in names, (names, "Kind in .ts muss trotz 2100 .py-Dateien gefunden werden")


# ── P2-02: Fehlerzweig nennt die angelegten Backups ─────────────────────────
def test_backup_report_in_error_branch(tmp_path, monkeypatch):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.batch import code_batch_refactor_tool

    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(tmp_path / "bk"))
    d = tmp_path / "proj"
    d.mkdir()
    ok = d / "a.ts"
    ok.write_text("console.log(a)\n", encoding="utf-8")
    bad = d / "b.ts"
    bad.write_text("console.log(b)\n", encoding="utf-8")
    bad.chmod(0o444)
    tok = set_output_mode("panel")
    try:
        out = code_batch_refactor_tool(
            path=str(d), pattern="console.log($X)", rewrite="console.info($X)",
            file_glob="*.ts", dry_run=False, language="typescript",
        )
    finally:
        reset_output_mode(tok)
    backups = list((tmp_path / "bk").iterdir()) if (tmp_path / "bk").exists() else []
    if not backups:
        pytest.skip("ast-grep hat vor dem Backup abgebrochen")
    # Zwei legitime Zweige: Totalausfall (fmt_err mit "Backups: …") oder
    # Teilausfall (fmt_ok mit backups_created). Beide muessen die Sicherungen nennen.
    assert "backup" in out.lower(), out[:600]


# ── P2-06: write_source lehnt FIFO ab statt zu haengen ──────────────────────
def test_write_source_rejects_fifo(tmp_path):
    import os as _os

    from code_intel._offsets import write_source

    fifo = tmp_path / "pipe"
    _os.mkfifo(fifo)
    with pytest.raises(OSError) as exc:
        write_source(str(fifo), "x")
    assert "regular file" in str(exc.value)


# ── P2-19: type_hierarchy-Meldungen nicht mehr vertauscht ───────────────────
def test_type_hierarchy_path_error_not_swapped(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    unk = tmp_path / "x.unk"
    unk.write_text("blah\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        missing = str(code_type_hierarchy_tool(path=str(tmp_path / "nope.ts"), line=1))
        unknown = str(code_type_hierarchy_tool(path=str(unk), line=1))
    finally:
        reset_output_mode(tok)
    assert "Path not found" in missing, missing[:300]
    assert "auto-detect language" in unknown, unknown[:300]


# ── P2-21: dependency_graph lehnt fremde Richtungswerte ab ──────────────────
def test_dependency_graph_rejects_incoming_direction(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.graph_analysis import code_dependency_graph_tool

    (tmp_path / "a.py").write_text("from b import x\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        bad = str(code_dependency_graph_tool(path=str(tmp_path), direction="incoming"))
        good = str(code_dependency_graph_tool(path=str(tmp_path), direction="LR"))
    finally:
        reset_output_mode(tok)
    assert "Unknown direction" in bad, bad[:300]
    assert "graph LR" in good, good[:300]


# ── P3-07/P3-08: line_guard prueft Typ und liest kwargs ─────────────────────
def _guarded(schema_extra=None):
    from code_intel._guards import line_guard

    seen = {}
    def handler(args=None, **kw):
        seen["args"] = args
        seen["kw"] = kw
        return "OK"
    schema = {"name": "code_hover", "parameters": {"required": ["line", "path"]}}
    return line_guard(schema, handler), seen


def test_p3_line_guard_rejects_bool_and_float():
    g, seen = _guarded()
    assert "must be an integer" in g({"path": "/x.py", "line": True})
    assert "must be an integer" in g({"path": "/x.py", "line": 5.9})
    assert g({"path": "/x.py", "line": 5}) == "OK"
    assert seen["args"]["line"] == 5


def test_p3_line_guard_reads_kwargs():
    g, seen = _guarded()
    assert g(path="/x.py", line=7) == "OK", "kwargs-Form muss durchgehen"
    assert seen["kw"]["line"] == 7


# ── P3-02: ueberlappende / invertierte Edits werden abgelehnt ───────────────
def test_p3_overlapping_edits_rejected(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    f = tmp_path / "ov.py"
    f.write_text("alpha beta gamma\n", encoding="utf-8")
    status = _apply_workspace_edit({"changes": {f.as_uri(): [
        {"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 5}},
         "newText": "X"},
        {"range": {"start": {"line": 0, "character": 3}, "end": {"line": 0, "character": 10}},
         "newText": "Y"},
    ]}})
    assert status[0]["status"].startswith("error:"), status
    assert "overlapping" in status[0]["status"]
    assert f.read_text(encoding="utf-8") == "alpha beta gamma\n"


def test_p3_inverted_range_rejected(tmp_path):
    from code_intel.lsp.extra.actions import _apply_workspace_edit

    f = tmp_path / "inv.py"
    f.write_text("alpha beta\n", encoding="utf-8")
    status = _apply_workspace_edit({"changes": {f.as_uri(): [
        {"range": {"start": {"line": 0, "character": 6}, "end": {"line": 0, "character": 2}},
         "newText": "Z"},
    ]}})
    assert status[0]["status"].startswith("error:"), status
    assert f.read_text(encoding="utf-8") == "alpha beta\n"


# ── P3-05: neue Dateien respektieren die umask ──────────────────────────────
def test_p3_new_file_mode_respects_umask(tmp_path):
    import os as _os
    import stat as _stat

    from code_intel._offsets import write_source

    old = _os.umask(0o077)
    try:
        target = tmp_path / "fresh.py"
        write_source(str(target), "x = 1\n")
    finally:
        _os.umask(old)
    mode = _stat.S_IMODE(target.stat().st_mode)
    assert mode == 0o600, oct(mode)


# ── P3-14: Panel-Fehler wird als Fehler erkannt, nicht als Query ────────────
def test_p3_preset_error_reports_unknown_preset(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.search_extractor import code_search_tool

    f = tmp_path / "s.py"
    f.write_text("x = 1\n", encoding="utf-8")
    tok = set_output_mode("panel")
    try:
        out = code_search_tool(path=str(f), preset="gibt_es_nicht")
    finally:
        reset_output_mode(tok)
    assert "nknown preset" in out, out[:300]
