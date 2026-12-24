"""Runde 54, Welle 1 — R54-05/07/11: Symlink-Guard, Extensions, framework categories.

R54-05: ``code_action`` resolvte den Pfad vor dem Guard und schrieb ueber einen
Symlink ins Ziel ausserhalb. R54-07: ``search_by_error`` uebersprang
.mjs/.cjs/.mts/.cts/.pyi im Verzeichnis-Scan (feste Endungsliste). R54-11:
``framework categories`` war unvalidiert -> unbekannte Kategorie lieferte
"ok" + "Keine Frameworks erkannt".
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


# --- R54-05: code_action Symlink-Guard --------------------------------------


def test_code_action_rejects_symlink_before_bridge(tmp_path, monkeypatch):
    import code_intel.lsp.extra.actions as actions

    out_dir = tmp_path / "outside"
    out_dir.mkdir()
    real = out_dir / "real.py"
    real.write_text("alpha = 1\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(real)

    class _NoBridge:
        def get_bridge(self, *a, **k):
            raise AssertionError("bridge must not be reached for a symlink")

    monkeypatch.setattr(actions, "get_lsp_manager", lambda: _NoBridge())
    out = _json(actions.code_action_tool(str(link), 1, apply_index=0, language="python"))
    assert out["status"] == "error", out
    assert "symlink" in out["error"].lower() or "link" in out["error"].lower(), out
    assert real.read_text(encoding="utf-8") == "alpha = 1\n"
    assert link.is_symlink()


# --- R54-07: search_by_error Endungen ---------------------------------------


def test_search_by_error_scans_mjs_and_cjs(tmp_path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "a.js").write_text(
        "class MyError extends Error {}\nfunction f(){ throw new MyError('x'); }\n",
        encoding="utf-8",
    )
    (tmp_path / "b.mjs").write_text(
        "function g(){ throw new RangeError('y'); }\n", encoding="utf-8"
    )
    (tmp_path / "c.cjs").write_text(
        "function h(){ throw new TypeError('z'); }\n", encoding="utf-8"
    )
    out = _json(code_search_by_error_tool(str(tmp_path), "RangeError"))
    assert out.get("status") in (None, "ok", "partial"), out
    assert out["files_scanned"] == 3, out
    assert out["total"] >= 1, out
    assert any(r["file"].endswith("b.mjs") for r in out["results"]["raise/throw"]), out


def test_search_by_error_scans_pyi(tmp_path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "stub.pyi").write_text(
        "def f() -> None:\n    raise ValueError('x')\n", encoding="utf-8"
    )
    out = _json(code_search_by_error_tool(str(tmp_path), "ValueError"))
    assert out["files_scanned"] == 1, out
    assert out["total"] >= 1, out


# --- R54-11: framework categories validiert ---------------------------------


def test_framework_unknown_category_is_error(tmp_path):
    from code_intel.tools.framework_op import code_framework_tool

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    out = _json(code_framework_tool(str(tmp_path), categories=["bogus"]))
    assert out["status"] == "error", out
    assert "Unknown categor" in out["error"], out
    assert "backend" in out["error"] and "frontend" in out["error"], out


def test_framework_valid_category_filter_still_works(tmp_path):
    from code_intel.tools.framework_op import code_framework_tool

    (tmp_path / "package.json").write_text(
        '{"dependencies": {"react": "18.0.0"}}', encoding="utf-8"
    )
    ok = _json(code_framework_tool(str(tmp_path), categories=["frontend"]))
    assert ok["status"] == "ok", ok
    # case-insensitive / Whitespace toleriert
    ok2 = _json(code_framework_tool(str(tmp_path), categories=[" Frontend "]))
    assert ok2["status"] == "ok", ok2


def test_detect_frameworks_rejects_unknown_category(tmp_path):
    from code_intel.tools.framework_detect import detect_frameworks

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    with pytest.raises(ValueError):
        detect_frameworks(str(tmp_path), categories=["bogus"])
