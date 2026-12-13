"""Runde 50, Welle B — R49-15 (cap_output im Legacy-Pfad), R49-10 (f-String),
R49-11 (new_is_template), R49-18 (Snapshot-Zähler)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


# --- R49-15: cap_output gilt auch für die Legacy-Tools ---------------------


def test_facade_caps_oversized_payload(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade

    target = tmp_path / "a.py"
    target.write_text("x = 1\n", encoding="utf-8")

    def handler(args, **kw):
        return json.dumps(
            {"status": "ok", "rows": [{"i": i, "text": "x" * 200} for i in range(300)]}
        )

    wrapped = legacy_facade({"name": "demo"}, handler)
    out = wrapped({"path": str(target)})
    assert len(out.encode()) <= 8 * 1024 + 512, len(out.encode())
    data = _json(out)
    assert data.get("truncated") or len(data) != 300


# --- R49-10: f-String-Ausdruck ist eine Referenz --------------------------


@pytest.mark.parametrize(
    "context,expected",
    [
        ('msg = f"{alpha()}"', False),
        ('LABEL = "alpha"', True),
        ("x = alpha", False),
        ("from pkg.alpha import other", True),
    ],
)
def test_fstring_expression_counts_as_reference(context, expected):
    from code_intel.lsp.tools_handler import _module_only_reference

    assert _module_only_reference(context, "alpha") is expected


# --- R49-11: literales Rewrite ist das Ergebnis, kein Template -------------


def test_batch_literal_rewrite_is_not_marked_as_template(tmp_path: Path):
    from code_intel.tools.batch import code_batch_refactor_tool

    (tmp_path / "one.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = code_batch_refactor_tool(
        path=str(tmp_path), pattern="return 1", rewrite="return 11", dry_run=True
    )
    data = _json(out)
    changes = data.get("changes") or data.get("preview") or []
    assert changes, data
    first = changes[0]
    assert first.get("new") == "return 11", first
    assert not first.get("new_is_template"), first
