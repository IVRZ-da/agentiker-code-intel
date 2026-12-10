"""R42-Fixwelle 3 — die fuenf Defekte in ``unused_finder``.

1. TS-Supplement erfasste nur den ersten Importnamen und meldete ``line: 0``.
2. Import-Ranges (Byte) gegen Referenzzaehlung (Zeichen): Umlaute vor dem Import
   machten jeden Import "benutzt".
3. Der Verzeichnis-Scan kannte nur ``.py/.ts/.tsx/.js/.jsx`` — Go, Rust und Java
   wurden nie gelesen.
4. ``timeout`` erreichte nur den Funktions-Zweig; der Import-Scan lief voll durch.
5. Go-/Rust-Methodenaufrufe sind ``field_identifier`` — der Referenzzaehler kannte
   den Knoten nicht, also war jede Methode "unbenutzt".
"""

from __future__ import annotations

import json

import pytest

from code_intel._fmt import reset_output_mode, set_output_mode


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


def _import_entries(payload: dict) -> list:
    return [
        e for f in payload.get("files", []) for e in f.get("unused", [])
        if e.get("kind") == "import"
    ]


# ── 1. TS-Supplement ──────────────────────────────────────────────────────

def test_ts_import_liefert_alle_namen_und_die_zeile(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    f = tmp_path / "m.ts"
    f.write_text(
        'import { deadOne, deadTwo, deadThree } from "./x";\n'
        "\nexport const y = 1;\n",
        encoding="utf-8",
    )

    data = json.loads(code_unused_finder_tool(str(f), kinds=["imports"]))
    entries = _import_entries(data)

    assert sorted(e["name"] for e in entries) == ["deadOne", "deadThree", "deadTwo"]
    assert {e["line"] for e in entries} == {1}
    assert all("from" in e["statement"] for e in entries)


def test_ts_import_default_umbenannt_namespace(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    f = tmp_path / "n.ts"
    f.write_text(
        "// header\n"
        'import Default, { alpha, beta as gamma } from "./y";\n'
        'import * as nsMod from "./z";\n'
        "\nexport const y = 1;\n",
        encoding="utf-8",
    )

    data = json.loads(code_unused_finder_tool(str(f), kinds=["imports"]))

    assert sorted(e["name"] for e in _import_entries(data)) == [
        "Default", "alpha", "gamma", "nsMod",
    ]


def test_ts_mehrzeiliger_import_wird_zusammengezogen():
    from code_intel.tools.unused import _iter_ts_import_statements, _names_from_ts_import

    text = 'import {\n  one,\n  two as three,\n} from "./x";\n'
    statements = list(_iter_ts_import_statements(text))

    assert len(statements) == 1, statements
    line, stmt = statements[0]
    assert line == 1
    assert _names_from_ts_import(stmt) == ["one", "three"]


def test_ts_seiteneffekt_import_hat_keinen_namen():
    from code_intel.tools.unused import _names_from_ts_import

    assert _names_from_ts_import('import "./styles.css"') == []


# ── 2. Byte- vs Zeichen-Offsets ───────────────────────────────────────────

def test_byte_span_zu_char_span():
    from code_intel.tools.unused import _byte_span_to_char_span

    data = "# äöü\nimport os\n".encode("utf-8")
    start = data.index(b"import")
    span = _byte_span_to_char_span(data, start, len(data))
    text = data.decode("utf-8")
    assert text[span[0]:span[1]] == "import os\n"


def test_umlaut_vor_dem_import_gilt_nicht_als_benutzung(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    ascii_f = tmp_path / "a.py"
    umlaut_f = tmp_path / "b.py"
    ascii_f.write_text("# padding\n" * 40 + "import os\n\nprint(1)\n", encoding="utf-8")
    umlaut_f.write_text("# äöü padding\n" * 40 + "import os\n\nprint(1)\n", encoding="utf-8")

    a = json.loads(code_unused_finder_tool(str(ascii_f), kinds=["imports"]))
    b = json.loads(code_unused_finder_tool(str(umlaut_f), kinds=["imports"]))

    assert [e["name"] for e in _import_entries(a)] == ["os"], a
    assert [e["name"] for e in _import_entries(b)] == ["os"], b


# ── 3. Extension-Liste ────────────────────────────────────────────────────

def test_scan_extensions_deckt_go_rust_java():
    from code_intel.tools.unused import _scan_extensions

    exts = _scan_extensions()
    for ext in (".py", ".ts", ".js", ".go", ".rs", ".java"):
        assert ext in exts, exts


def test_verzeichnis_scan_liest_go_rust_java(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "a.go").write_text('package main\n\nimport "fmt"\n\nfunc main() {}\n')
    (tmp_path / "b.rs").write_text("use std::collections::HashMap;\n\nfn main() {}\n")
    (tmp_path / "c.java").write_text("import java.util.List;\n\npublic class A { }\n")
    (tmp_path / "d.py").write_text("import os\n\nprint(1)\n")

    data = json.loads(code_unused_finder_tool(str(tmp_path), kinds=["imports"]))

    assert data["files_scanned"] == 4, data
    names = {e["name"] for e in _import_entries(data)}
    assert {"fmt", "HashMap", "List", "os"} <= names, names


# ── 4. timeout wirkt auf den Import-Scan ──────────────────────────────────

def test_scanner_meldet_timeout_im_tupel(tmp_path):
    from code_intel.tools.unused import _scan_unused_imports

    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")

    results, capped, scanned, timed_out = _scan_unused_imports(
        tmp_path, depth=5, max_files=0, timeout=1e-9
    )

    assert timed_out is True
    assert capped is False
    assert scanned == 0, "bei sofortigem Abbruch darf keine Datei gezaehlt sein"
    assert results == []


def test_tool_meldet_partial_bei_timeout(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    for i in range(3):
        (tmp_path / f"f{i}.py").write_text("import os\n", encoding="utf-8")

    data = json.loads(code_unused_finder_tool(
        str(tmp_path), kinds=["imports"], timeout=0.000001,
    ))

    assert data["status"] == "partial", data
    assert data["timed_out"] is True, data
    assert "timed out" in data["warning"].lower(), data.get("warning")


def test_ohne_timeout_bleibt_der_status_ok(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "a.py").write_text("import os\n\nprint(1)\n", encoding="utf-8")

    data = json.loads(code_unused_finder_tool(str(tmp_path), kinds=["imports"], timeout=60))

    assert data["status"] == "ok", data
    assert data.get("timed_out") is not True


# ── 5. Go-Methoden zaehlen als Referenz ──────────────────────────────────

GO_FIXTURE = (
    "package main\n"
    "\n"
    "type Repo struct{}\n"
    "\n"
    "func (r *Repo) Save() {}\n"
    "\n"
    "func (r *Repo) Helper() {}\n"
    "\n"
    "func main() {\n"
    "\tr := &Repo{}\n"
    "\tr.Save()\n"
    "}\n"
)


def test_go_methode_mit_aufruf_ist_nicht_unbenutzt(tmp_path, json_mode):
    from code_intel.tools.unused import code_unused_finder_tool

    (tmp_path / "r.go").write_text(GO_FIXTURE, encoding="utf-8")

    data = json.loads(code_unused_finder_tool(str(tmp_path), kinds=["functions"]))
    unused = {e["name"] for f in data["files"] for e in f["unused"]}

    assert "Save" not in unused, unused
    assert "Helper" in unused, unused
