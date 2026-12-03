"""R11-11: ``batch_refactor`` darf nicht-UTF-8-Dateien nicht still ueberspringen.

Vorher fuellten sich ``files_scanned``/``files_changed`` ausschliesslich aus den
ast-grep-Treffern. Eine latin-1-Datei erscheint dort nicht, weil ast-grep als
UTF-8 liest — der Aufruf meldete dann ``status: ok``, ``files_scanned: 0``,
``changes_applied: 0`` und hatte nichts geschrieben. Der Text-Fallback zaehlte
dagegen korrekt aus dem Dateisystem; die beiden Pfade liefen auseinander.

Der Test haengt bewusst an keiner globalen Umschaltung: er erkennt am Feld
``used_ast_grep``, welcher Pfad gelaufen ist, und prueft nur den ast-grep-Fall.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = "/home/jo/.hermes/plugins/code_intel"

LATIN1 = "# gr\xfc\xdfe\ndef foo():\n    return 1\n".encode("latin-1")


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def _run(dispatch, directory):
    return json.loads(
        dispatch["code_edit"](
            {
                "op": "batch_refactor",
                "path": str(directory),
                "pattern": "return 1",
                "rewrite": "return 7",
                "file_glob": "**/*.py",
                "language": "python",
                "dry_run": False,
            }
        )
    )


def test_latin1_datei_wird_gemeldet_statt_still_uebersprungen(dispatch, tmp_path):
    """Ohne Fix: status=ok, files_scanned=0, kein skipped_files."""
    path = tmp_path / "legacy.py"
    path.write_bytes(LATIN1)

    data = _run(dispatch, tmp_path)

    if not data.get("used_ast_grep"):
        pytest.skip("ast-grep nicht aktiv — der Fehlerpfad ist der ast-grep-Zweig")

    assert data["status"] == "partial", data
    assert data.get("skipped_count") == 1, data
    skipped = data.get("skipped_files") or []
    assert [s["file"] for s in skipped] == [str(path)]
    assert "utf-8" in skipped[0]["reason"].lower()
    assert data["hint"]

    # Ehrlich: nichts geschrieben, und die Zahl nennt die gelesenen Dateien.
    assert data["files_scanned"] == 0
    assert data["changes_applied"] == 0
    assert path.read_bytes() == LATIN1


def test_utf8_lauf_bleibt_ok_und_zaehlt_gescannt(dispatch, tmp_path):
    """Der Fix darf den Normalfall nicht auf partial heben."""
    path = tmp_path / "modern.py"
    path.write_bytes(b"def foo():\n    return 1\n")

    data = _run(dispatch, tmp_path)

    assert data["status"] == "ok", data
    assert "skipped_files" not in data
    assert data["files_scanned"] == 1
    assert data["changes_applied"] == 1
    assert b"return 7" in path.read_bytes()


def test_gemischt_verzeichnis_schreibt_nur_die_lesbaren(dispatch, tmp_path):
    """Teilerfolg muss partial sein und beide Zahlen nennen."""
    latin = tmp_path / "a_latin.py"
    latin.write_bytes(LATIN1)
    (tmp_path / "b_utf8.py").write_bytes(b"def b():\n    return 1\n")
    (tmp_path / "c_utf8.py").write_bytes(b"def c():\n    return 1\n")

    data = _run(dispatch, tmp_path)

    if not data.get("used_ast_grep"):
        pytest.skip("ast-grep nicht aktiv — der Fehlerpfad ist der ast-grep-Zweig")

    assert data["status"] == "partial", data
    assert data["skipped_count"] == 1
    assert [s["file"] for s in data["skipped_files"]] == [str(latin)]
    assert data["files_scanned"] == 2
    assert b"return 7" in (tmp_path / "b_utf8.py").read_bytes()
    assert b"return 7" in (tmp_path / "c_utf8.py").read_bytes()
    assert latin.read_bytes() == LATIN1
