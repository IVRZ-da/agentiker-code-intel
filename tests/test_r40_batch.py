"""R40 A1/A2/A6: Schreibpfade von code_batch_refactor.

A1 Teilausfall im Guard meldet partial + Backups, A2 Einzeldatei-Payload,
A6 Rewrite auf den leeren String wird geschrieben statt still uebersprungen.
"""

from __future__ import annotations

import json

import pytest

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.tools import batch


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


@pytest.fixture
def ohne_ast_grep(monkeypatch):
    """Fallback erzwingen — sonst entscheidet die Umgebung ueber den Zweig."""
    monkeypatch.setattr(batch, "_find_ast_grep", lambda: None)


# ── A2: Einzeldatei-Modus ───────────────────────────────────────────────────
def test_einzeldatei_payload_zeigt_die_datei(tmp_path, json_mode, ohne_ast_grep):
    proj = tmp_path / "proj"
    proj.mkdir()
    target = proj / "target.ts"
    target.write_text("console.log('x')\n", encoding="utf-8")
    (proj / "other.ts").write_text("console.log('y')\n", encoding="utf-8")
    (proj / "sub").mkdir()
    (proj / "sub" / "deep.ts").write_text("console.log('z')\n", encoding="utf-8")

    out = json.loads(batch.code_batch_refactor_tool(
        path=str(target), pattern="console.log", rewrite="console.warn", dry_run=True,
    ))
    assert out["path"] == str(target), out.get("path")
    assert out["files_scanned"] == 1, out.get("files_scanned")


def test_einzeldatei_ignoriert_kaputtes_geschwister(tmp_path, json_mode, ohne_ast_grep):
    proj = tmp_path / "proj2"
    proj.mkdir()
    target = proj / "target.ts"
    target.write_text("console.log('x')\n", encoding="utf-8")
    (proj / "latin1.ts").write_bytes(b"console.log('caf\xe9')\n")

    out = json.loads(batch.code_batch_refactor_tool(
        path=str(target), pattern="console.log", rewrite="console.warn", dry_run=True,
    ))
    assert out.get("status") == "ok", out.get("status")
    assert "skipped_files" not in out, out.get("skipped_files")


# ── A6: Rewrite auf den leeren String ───────────────────────────────────────
def test_leerer_rewrite_wird_abgelehnt(tmp_path, json_mode, ohne_ast_grep):
    # R41-A10: ein leerer Rewrite "ersetzte" jeden Treffer — also geloescht,
    # mit status ok. Loeschen ist eine eigene Absicht (code_safe_delete); der
    # Test hielt das alte Verhalten fest und ist umgedreht.
    f = tmp_path / "leer.ts"
    f.write_text("console.log(1)\n", encoding="utf-8")

    out = json.loads(batch.code_batch_refactor_tool(
        path=str(f), pattern=r"console\.log\(1\)", rewrite="", dry_run=False,
    ))
    assert out.get("status") == "error", out
    assert "empty" in str(out.get("error", "")), out
    assert f.read_text(encoding="utf-8").strip() == "console.log(1)"


# ── A1: Guard-Verweigerung mitten im Lauf ───────────────────────────────────
def test_guard_teilausfall_meldet_partial_und_schreibt_den_rest(tmp_path, json_mode, ohne_ast_grep, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(tmp_path / "bk"))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "b.ts").write_text("console.log(2)\n", encoding="utf-8")

    proj = tmp_path / "proj3"
    proj.mkdir()
    (proj / "a.ts").write_text("console.log(1)\n", encoding="utf-8")
    (proj / "b.ts").symlink_to(outside / "b.ts")

    out = json.loads(batch.code_batch_refactor_tool(
        path=str(proj), pattern="console.log", rewrite="console.warn", dry_run=False,
    ))
    # Die eigene Datei wurde geschrieben, der Ausreisser als Fehler gemeldet.
    assert "console.warn" in (proj / "a.ts").read_text(encoding="utf-8")
    assert out.get("status") == "partial", out
    assert out.get("write_error_count", 0) >= 1, out
    assert out.get("backups_created", 0) >= 1, out
    # Die Datei ausserhalb bleibt unberuehrt.
    assert "console.log" in (outside / "b.ts").read_text(encoding="utf-8")
