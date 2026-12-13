"""Regressionstests Runde 47 — R45-B-05 und R45-B-06.

B-05: `last_failure()` ohne Methodenfilter meldete den jüngsten Fehlschlag
      irgendeiner Methode — pylsp antwortet dem Heartbeat auf
      `textDocument/documentLink` mit -32601, und `completion`/`folding_range`
      lasen das als „Timeout, bitte wiederholen".
B-06: unlesbar/FIFO/Symlink-auf-Verzeichnis kamen als `status: ok` mit falscher
      Ursache zurück; jetzt greift dieselbe Fassade wie bei den AST-Tools.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest


class _FakeBridge:
    """Minimalbrücke: nur das Fehlerjournal, ohne Prozess."""

    def __init__(self):
        self._failures = []

    # die echten Methoden aus LSPBridge nachbauen
    from code_intel.lsp.bridge.server import LSPBridge as _B

    _note_failure = _B._note_failure
    last_failure = _B.last_failure
    _FAILURE_TTL = 120.0


def test_note_failure_stores_the_method():
    bridge = _FakeBridge()
    bridge._note_failure("timeout", "textDocument/hover: no response", method="textDocument/hover")
    note = bridge.last_failure(max_age=30.0)
    assert note["method"] == "textDocument/hover"
    assert note["kind"] == "timeout"


def test_foreign_unsupported_method_is_not_reported():
    """Der gemessene Fall: Heartbeat -32601 darf completion nicht als Fehler erscheinen."""
    bridge = _FakeBridge()
    bridge._note_failure(
        "unsupported_method",
        "textDocument/documentLink: JSON-RPC -32601 (method not found)",
        method="textDocument/documentLink",
    )
    assert bridge.last_failure(max_age=10.0) is None


def test_unsupported_method_is_visible_when_asked_for():
    bridge = _FakeBridge()
    bridge._note_failure(
        "unsupported_method", "textDocument/documentLink: -32601", method="textDocument/documentLink"
    )
    assert bridge.last_failure(max_age=10.0, include_unsupported=True)["kind"] == "unsupported_method"


def test_method_filter_picks_the_right_entry():
    bridge = _FakeBridge()
    bridge._note_failure("timeout", "doc-a: no response", method="textDocument/completion")
    bridge._note_failure("rpc_error", "doc-b: JSON-RPC -32000", method="textDocument/foldingRange")
    assert bridge.last_failure(max_age=60.0, method="textDocument/completion")["kind"] == "timeout"
    assert bridge.last_failure(max_age=60.0, method="textDocument/foldingRange")["kind"] == "rpc_error"
    assert bridge.last_failure(max_age=60.0, method="textDocument/hover") is None


def test_method_filter_still_respects_max_age():
    bridge = _FakeBridge()
    bridge._note_failure("timeout", "alt", method="textDocument/hover")
    bridge._failures[-1]["at"] = time.monotonic() - 500
    assert bridge.last_failure(max_age=10.0, method="textDocument/hover") is None


def test_real_failure_is_still_reported():
    bridge = _FakeBridge()
    bridge._note_failure("timeout", "textDocument/hover: no response", method="textDocument/hover")
    note = bridge.last_failure(max_age=10.0)
    assert note is not None
    assert note["kind"] == "timeout"


# --- B-06: Pfadprüfung für die LSP-Tools ------------------------------------


def test_symlink_to_directory_is_rejected(tmp_path: Path):
    from code_intel._legacy_facade import path_problem

    real = tmp_path / "realdir"
    real.mkdir()
    link = tmp_path / "symlink_dir"
    link.symlink_to(real)
    err = path_problem("code_definition", str(link))
    assert err is not None
    assert "symlink to a directory" in json.loads(err)["error"]


def test_real_directory_is_still_allowed(tmp_path: Path):
    from code_intel._legacy_facade import path_problem

    assert path_problem("code_workspace_symbols", str(tmp_path)) is None


def test_lsp_registration_wraps_the_handler():
    from code_intel.lsp.handlers import _register_lsp_tool

    class _Ctx:
        def __init__(self):
            self.registered = {}

        def register_tool(self, **kw):
            self.registered[kw["name"]] = kw["handler"]

    ctx = _Ctx()
    schema = {"name": "code_fake_lsp", "description": "x", "parameters": {"properties": {}}}
    _register_lsp_tool(ctx, schema, lambda args, **kw: json.dumps({"status": "ok"}))
    assert getattr(ctx.registered["code_fake_lsp"], "_legacy_facade", False) is True


def test_lsp_tool_refuses_unreadable_file(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade

    target = tmp_path / "locked.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    target.chmod(0o000)
    try:
        if os.geteuid() == 0:
            pytest.skip("root ignoriert chmod 000")
        guarded = legacy_facade(
            {"name": "code_document_symbols"}, lambda args, **kw: '{"status": "ok"}'
        )
        out = guarded({"path": str(target)})
    finally:
        target.chmod(0o644)
    assert json.loads(out)["status"] == "error"
