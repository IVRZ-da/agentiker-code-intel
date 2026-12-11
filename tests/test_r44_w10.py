"""Regressionstests Fixwelle 3 aus Bughunt-Runde 44 (0.6.121).

Thema R44-06: ``batch_refactor`` zeigte im Text-Fallback das Rewrite-Template
als ``new`` (``"return (\\1 or 0)"`` statt ``"return (a or 0)"``) — der Dry-Run
war keine Vorschau des Apply. Die zweite Haelfte des Befunds („latin-1 →
``status ok`` mit leerer Aenderungsliste") ist widerlegt: ``read_source``
erkennt latin-1, der Fallback arbeitet die Datei ab, und der ast-grep-Zweig
meldet sie als ``skipped_files`` mit Hinweis.
Bericht: ``references/bughunt-runde44.md`` (R44-C1).
"""

import json

import pytest

import code_intel._fmt as _fmt
from code_intel.tools.batch import code_batch_refactor_tool


@pytest.fixture(autouse=True)
def _json_mode():
    _fmt.set_output_mode("json")
    yield


@pytest.fixture()
def no_ast_grep(monkeypatch, tmp_path):
    empty = tmp_path / "_empty_path"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(empty))


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


def _latin1_dir(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    (d / "l.py").write_bytes('s = "Gr\xfc\xdfe"\nreturn s\n'.encode("latin-1"))
    return d


def test_r44_w6_fallback_preview_shows_result(tmp_path, no_ast_grep):
    d = _latin1_dir(tmp_path)
    data = _payload(code_batch_refactor_tool(
        path=str(d), pattern=r"return (\w+)", rewrite=r"return (\1 or 0)", dry_run=True,
    ))
    assert data["status"] == "ok", data
    change = data["changes"][0]
    assert change["new"] == "return (s or 0)", change
    assert "new_is_template" not in change


def test_r44_w6_fallback_preview_with_dollar_template(tmp_path, no_ast_grep):
    d = tmp_path / "src2"
    d.mkdir()
    (d / "d.py").write_text("return x\n", encoding="utf-8")
    data = _payload(code_batch_refactor_tool(
        path=str(d), pattern=r"return (\w+)", rewrite="return $A", dry_run=True,
    ))
    # $A ist keine Regex-Gruppe — der Fallback rechnet nichts und markiert
    # das Feld ehrlich als Template, statt ein Ergebnis zu behaupten.
    change = data["changes"][0]
    assert change["new_is_template"] is True, change


def test_r44_w6_latin1_file_is_processed_not_silent(tmp_path, no_ast_grep):
    d = _latin1_dir(tmp_path)
    data = _payload(code_batch_refactor_tool(
        path=str(d), pattern=r"return (\w+)", rewrite=r"return (\1 or 0)", dry_run=False,
    ))
    assert data["files_scanned"] == 1, data
    assert data["files_changed"] == 1, data
    assert "or 0" in (d / "l.py").read_bytes().decode("latin-1")
