"""R33-W2: batch-Schreibpfade (Backup, Symlink-Root, Write-Fehler, Sub-Results)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

from code_intel.tools import batch as batch_tools


def _run(path, **kw):
    args = {"path": str(path), "pattern": "foo()", "rewrite": "bar()", "file_glob": "**/*.ts", "dry_run": False}
    args.update(kw)
    with patch.object(batch_tools, "_find_ast_grep", return_value=None):
        return json.loads(batch_tools.code_batch_refactor_tool(**args))


def test_batch_writes_without_bak_in_tree(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(tmp_path / "backups"))
    src = tmp_path / "src"
    src.mkdir()
    f = src / "a.ts"
    f.write_text("foo()\n", encoding="utf-8")

    result = _run(src)

    assert result["status"] == "ok", result
    assert f.read_text(encoding="utf-8") == "bar()\n"
    assert not (src / "a.ts.bak").exists(), "kein .bak im Arbeitsbaum"
    assert result["files_actually_changed"] == 1
    assert result["backups_created"] == 1
    assert result["backup_files"], "Backup-Pfad muss nachvollziehbar sein"
    assert Path(result["backup_files"][0]).parent == tmp_path / "backups"


def test_batch_write_error_is_partial(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(tmp_path / "backups"))
    d = tmp_path / "ro"
    d.mkdir()
    (d / "a.ts").write_text("foo()\n", encoding="utf-8")
    os.chmod(d, 0o555)
    try:
        result = _run(d)
    finally:
        os.chmod(d, 0o755)

    assert result["status"] == "partial", result
    assert result["write_errors"], "Schreibfehler muss gemeldet werden"
    assert result["files_actually_changed"] == 0
    assert (d / "a.ts").read_text(encoding="utf-8") == "foo()\n"


def test_batch_symlink_path_scans_own_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(tmp_path / "backups"))
    real = tmp_path / "real"
    real.mkdir()
    (real / "one.ts").write_text("foo()\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    link = work / "linked.ts"
    link.symlink_to(real / "one.ts")

    result = _run(link)

    # Das Link-Ziel darf NICHT beschrieben worden sein. Entweder der Scan
    # findet nichts (work/ ist leer) oder der Root-Guard weist den Write ab —
    # beides ist richtig; falsch waere ein Write in real/.
    assert (real / "one.ts").read_text(encoding="utf-8") == "foo()\n", result
    assert result.get("status") in ("ok", "error", "partial"), result
    assert "work" in str(result.get("path") or result.get("error") or ""), result


def test_batch_keeps_every_sub_result():
    from code_intel import _fmt, namespaces as ns
    from code_intel.namespaces import build_catalog
    import code_intel

    def reg_ast(t):
        code_intel._register_ast_tools(t)

    def reg_lsp(t):
        from code_intel.lsp_bridge import register_lsp_tools

        register_lsp_tools(t)

    cat = build_catalog(reg_ast, reg_lsp)
    handler = ns._make_handler("code_meta", ["workspace_summary", "workspace_symbols"], cat)
    token = _fmt.set_output_mode("json")
    try:
        out = handler({
            "op": "batch",
            "path": "/home/jo/dev/plugins/code_intel",
            "ops": [
                {"op": "workspace_summary"},
                {"op": "workspace_symbols", "query": "e", "max_results": 200},
            ],
        })
    finally:
        _fmt.reset_output_mode(token)

    data = json.loads(out)
    assert len(data["batch"]) == 2, data
    assert [e["op"] for e in data["batch"]] == ["workspace_summary", "workspace_symbols"]
    # Jeder Eintrag bleibt vorhanden, notfalls mit eigenem truncated-Stub.
    for entry in data["batch"]:
        assert entry["result"] is not None
