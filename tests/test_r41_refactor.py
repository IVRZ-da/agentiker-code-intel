"""R41 P1-01..04: Schreibpfade von code_refactor.

Diese Tests brauchen ``ast_grep_py`` und werden ohne das Paket uebersprungen —
in der Dev-venv fehlt es, in der Runtime-Env ist es vorhanden. Der Lauf, der
diese Fixes belegt, ist deshalb:

    env -u PYTHONPATH <runtime-venv>/bin/python3 -m pytest tests/test_r41_refactor.py -q --no-cov

Fälle: Deckel auf 300 Zeichen wurde geschrieben (P1-01), Symlink-Ziel ausserhalb
des Baums (P1-02), KeyError 'path' nach Teilschreibvorgang (P1-03), unlesbare
Datei bricht den Verzeichnis-Lauf ab (P1-04).
"""

from __future__ import annotations

import ast
import json
import os

import pytest

pytest.importorskip("ast_grep_py")

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.tools.refactor_extractor import code_refactor_tool


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


# ── P1-01: langer Rewrite darf nicht gekuerzt werden ────────────────────────

def test_langer_rewrite_wird_vollstaendig_geschrieben(tmp_path, json_mode):
    expr = " + ".join(f"value_{i:02d}" for i in range(40))
    f = tmp_path / "lang.py"
    f.write_text(f"def f():\n    return {expr}\n", encoding="utf-8")

    out = json.loads(code_refactor_tool(
        path=str(f), pattern="return $X", rewrite="return wrap($X)", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    assert out.get("applied") is True, out
    text = f.read_text(encoding="utf-8")
    ast.parse(text)                      # vorher: SyntaxError mitten im Ausdruck
    assert "value_39" in text, text[-80:]
    assert text.count("(") == text.count(")"), text


def test_preview_ist_gekappt_aber_replacement_nicht(tmp_path, json_mode):
    expr = " + ".join(f"value_{i:02d}" for i in range(40))
    f = tmp_path / "lang2.py"
    f.write_text(f"def f():\n    return {expr}\n", encoding="utf-8")

    out = json.loads(code_refactor_tool(
        path=str(f), pattern="return $X", rewrite="return wrap($X)", dry_run=True,
    ))
    change = out["changes"][0]
    assert len(change["replacement"]) > 300, len(change["replacement"])
    assert len(change["replacement_preview"]) == 300


# ── P1-02: Symlink-Ziel ausserhalb des Baums ────────────────────────────────

def test_symlink_datei_wird_verweigert(tmp_path, json_mode):
    outside = tmp_path / "outside"
    outside.mkdir()
    real = outside / "real.py"
    real.write_text("def g():\n    return 1\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(real)

    out = json.loads(code_refactor_tool(
        path=str(link), pattern="return 1", rewrite="return 42", dry_run=False,
    ))

    assert "error" in out, out
    assert "symlink" in json.dumps(out).lower(), out
    assert "return 1" in real.read_text(encoding="utf-8"), "Ziel wurde geaendert"


def test_symlink_auf_verzeichnis_bleibt_erlaubt(tmp_path, json_mode):
    """Regressionsschutz: ein Projektpfad darf selbst ein Symlink sein."""
    real_dir = tmp_path / "proj"
    real_dir.mkdir()
    (real_dir / "m.py").write_text("def g():\n    return 1\n", encoding="utf-8")
    link_dir = tmp_path / "projlink"
    link_dir.symlink_to(real_dir, target_is_directory=True)

    out = json.loads(code_refactor_tool(
        path=str(link_dir), pattern="return 1", rewrite="return 42", dry_run=True,
    ))
    assert out.get("status") == "ok", out
    assert out.get("match_count", 0) >= 1, out


# ── P1-03: Fehler einer Datei darf den Verzeichnis-Payload nicht sprengen ───

def test_guard_fehler_bricht_verzeichnis_nicht_ab(tmp_path, json_mode):
    outside = tmp_path / "outside"
    outside.mkdir()
    real = outside / "link_mod.py"
    real.write_text("def z():\n    return 1\n", encoding="utf-8")

    proj = tmp_path / "proj"
    proj.mkdir()
    good = proj / "a.py"
    good.write_text("def a():\n    return 1\n", encoding="utf-8")
    (proj / "z_link.py").symlink_to(real)

    out = json.loads(code_refactor_tool(
        path=str(proj), pattern="return 1", rewrite="return 2", dry_run=False,
    ))

    assert out.get("status") == "partial", out          # vorher: KeyError nach aussen
    assert out.get("errors", 0) >= 1, out
    assert "return 2" in good.read_text(encoding="utf-8")
    assert "return 1" in real.read_text(encoding="utf-8")


# ── P1-04: unlesbare Datei ──────────────────────────────────────────────────

@pytest.mark.skipif(os.geteuid() == 0, reason="root umgeht Dateirechte")
def test_unlesbare_datei_bricht_verzeichnis_nicht_ab(tmp_path, json_mode):
    proj = tmp_path / "proj2"
    proj.mkdir()
    good = proj / "a.py"
    good.write_text("def a():\n    return 1\n", encoding="utf-8")
    bad = proj / "z_bad.py"
    bad.write_text("def z():\n    return 1\n", encoding="utf-8")
    os.chmod(bad, 0o000)
    try:
        out = json.loads(code_refactor_tool(
            path=str(proj), pattern="return 1", rewrite="return 2", dry_run=False,
        ))
    finally:
        os.chmod(bad, 0o644)

    assert out.get("status") == "partial", out
    assert out.get("errors", 0) >= 1, out
    assert "return 2" in good.read_text(encoding="utf-8")
