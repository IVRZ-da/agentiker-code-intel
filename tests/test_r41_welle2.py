"""R41 P1-05/P1-06: $1-Rewrite-Vertrag und ungenutzte Importe je Sprache.

Braucht tree-sitter (alle Faelle) und fuer den ast-grep-Fall zusaetzlich
ast_grep_py; beides ist in der Dev-venv nicht vorhanden, in der Laufzeit-Env
schon. Lauf, der diese Fixes belegt:

    env -u PYTHONPATH <runtime-venv>/bin/python3 -m pytest tests/test_r41_welle2.py -q --no-cov
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("tree_sitter")

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.tools.batch import code_batch_refactor_tool
from code_intel.tools.unused import code_unused_finder_tool


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


def _unused_names(payload: dict) -> list:
    return [e["name"] for f in payload.get("files", []) for e in f.get("unused", [])]


# ── P1-05: $1-Vertrag ──────────────────────────────────────────────────────

def test_numeric_capture_mit_codefragment_wird_abgelehnt(tmp_path, json_mode):
    f = tmp_path / "two.txt"
    f.write_text("foo(1)\nfoo(1)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(f), pattern="foo(1)", rewrite="bar($1)", dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert "$1" in out.get("error", ""), out
    assert f.read_text(encoding="utf-8") == "foo(1)\nfoo(1)\n", "Datei wurde veraendert"


def test_numeric_capture_mit_regex_muster_funktioniert(tmp_path, json_mode):
    f = tmp_path / "re.txt"
    f.write_text("foo(41)\nfoo(42)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(f), pattern=r"foo\((\d+)\)", rewrite="bar($1)", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    assert out.get("total_matches") == 2, out
    assert f.read_text(encoding="utf-8") == "bar(41)\nbar(42)\n"


def test_benannte_metavariable_verliert_das_argument_nicht(tmp_path, json_mode):
    pytest.importorskip("ast_grep_py")
    f = tmp_path / "ok.py"
    f.write_text("def q():\n    return foo(1)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(f), pattern="foo($A)", rewrite="bar($A)", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    assert "bar(1)" in f.read_text(encoding="utf-8"), f.read_text(encoding="utf-8")


# ── P1-06: ungenutzte Importe je Sprache ───────────────────────────────────

@pytest.mark.parametrize("name,content", [
    ("main.go", 'package main\n\nimport "fmt"\n\nfunc main() {}\n'),
    ("t.ts", "import { foo } from './foo'\n\nexport const x = 1\n"),
    ("Main.java", "import java.util.List;\n\npublic class Main {}\n"),
    ("lib.rs", "use std::fmt;\n\nfn main() {}\n"),
    ("clean.py", "import os\n\nx = 1\n"),
])
def test_ungenutzter_import_wird_gefunden(tmp_path, json_mode, name, content):
    f = tmp_path / name
    f.write_text(content, encoding="utf-8")

    out = json.loads(code_unused_finder_tool(path=str(f)))

    assert out.get("total_unused") == 1, out
    assert len(_unused_names(out)) == 1, out


@pytest.mark.parametrize("name,content", [
    ("used.go", 'package main\n\nimport "fmt"\n\nfunc main() { fmt.Println(1) }\n'),
    ("used.ts", "import { foo } from './foo'\n\nexport const x = foo()\n"),
])
def test_genutzter_import_wird_nicht_gemeldet(tmp_path, json_mode, name, content):
    f = tmp_path / name
    f.write_text(content, encoding="utf-8")

    out = json.loads(code_unused_finder_tool(path=str(f)))

    # vorher: der Modulpfad "./foo" zaehlte als Referenz und *jeder* TS-Import
    # war damit still "benutzt"
    assert out.get("total_unused") == 0, out
