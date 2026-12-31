"""Regressionstests Runde 46, Gruppe A — R45-C-05, C-06, C-10.

Die drei Befunde haben dieselbe Wurzel (jedes Legacy-Tool holt ``path`` selbst
aus args und baut seinen Payload selbst) und werden zentral in
``_legacy_facade`` behandelt.
"""

from __future__ import annotations

import json
import os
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



def _json(text: str) -> dict:
    return json.loads(text)


# --- C-10: leerer Pfad -------------------------------------------------------


def test_empty_path_is_rejected_by_facade():
    from code_intel._legacy_facade import path_problem

    err = path_problem("code_security", "")
    assert err is not None
    assert "kein Ziel" in _json(err)["error"]


def test_whitespace_path_is_rejected_by_facade():
    from code_intel._legacy_facade import path_problem

    err = path_problem("code_security", "   ")
    assert err is not None


def test_directory_is_not_rejected():
    from code_intel._legacy_facade import path_problem

    assert path_problem("code_overview", "/tmp") is None


def test_relative_missing_path_is_left_to_the_tool():
    from code_intel._legacy_facade import path_problem

    assert path_problem("code_overview", "gibt-es-nicht-xyz.py") is None


# --- C-06: unlesbare Datei / FIFO -------------------------------------------


def test_unreadable_file_is_rejected(tmp_path: Path):
    from code_intel._legacy_facade import path_problem

    target = tmp_path / "locked.py"
    target.write_text("x = 1\n", encoding="utf-8")
    target.chmod(0o000)
    try:
        if os.geteuid() == 0:
            pytest.skip("root ignoriert chmod 000")
        err = path_problem("code_callers", str(target))
    finally:
        target.chmod(0o644)
    assert err is not None
    assert "cannot read" in _json(err)["error"]


def test_fifo_is_rejected(tmp_path: Path):
    from code_intel._legacy_facade import path_problem

    fifo = tmp_path / "pipe.py"
    os.mkfifo(fifo)
    err = path_problem("code_symbols", str(fifo))
    assert err is not None
    assert "not a regular file" in _json(err)["error"]


def test_facade_blocks_capsule_on_unreadable_file(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade
    from code_intel.tools.capsule import CODE_CAPSULE_SCHEMA, _handle_code_capsule

    target = tmp_path / "locked2.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    target.chmod(0o000)
    try:
        if os.geteuid() == 0:
            pytest.skip("root ignoriert chmod 000")
        guarded = legacy_facade(CODE_CAPSULE_SCHEMA, _handle_code_capsule)
        out = guarded({"path": str(target)})
    finally:
        target.chmod(0o644)
    data = _json(out)
    assert data["status"] == "error", data


# --- C-05: would_write -----------------------------------------------------


def test_would_write_string_becomes_bool_plus_content():
    from code_intel._legacy_facade import normalise_payload

    out = normalise_payload(json.dumps({"status": "ok", "would_write": "def f():\n    pass\n"}))
    data = _json(out)
    assert data["would_write"] is True
    assert data["would_write_content"].startswith("def f()")
    assert "would_write_content_truncated" not in data


def test_would_write_string_is_truncated():
    from code_intel._legacy_facade import normalise_payload

    big = "x" * 5000
    data = _json(normalise_payload(json.dumps({"status": "ok", "would_write": big})))
    assert data["would_write"] is True
    assert data["would_write_content_truncated"] is True
    assert len(data["would_write_content"]) == 4000


def test_would_write_none_becomes_true_with_note():
    from code_intel._legacy_facade import normalise_payload

    data = _json(normalise_payload(json.dumps({"status": "ok", "would_write": None})))
    assert data["would_write"] is True
    assert "not included" in data["would_write_note"]


def test_would_write_bool_is_untouched():
    from code_intel._legacy_facade import normalise_payload

    original = json.dumps({"status": "ok", "would_write": True})
    assert normalise_payload(original) == original


def test_non_json_payload_is_untouched():
    from code_intel._legacy_facade import normalise_payload

    assert normalise_payload("plain text") == "plain text"


# --- Dispatcher-Pfad --------------------------------------------------------


def test_dispatcher_rejects_empty_path_for_legacy_op():
    import code_intel as ci
    import code_intel.namespaces as ns

    catalog = ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)
    out = catalog["code_git"]["handler"]({"op": "git_blame", "path": "   "})
    data = _json(out) if isinstance(out, str) else out
    assert data["status"] == "error", data
    assert "kein Ziel" in json.dumps(data, ensure_ascii=False)
