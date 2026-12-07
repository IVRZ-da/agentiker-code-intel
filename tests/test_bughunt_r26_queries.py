"""R26-D: Regressionstests fuer die Deklarationsluecken je Sprache.

Befunde R26-08..R26-14 aus references/bughunt-runde26.md.
Jede Klasse schlaegt ohne ihren Query-Block fehl (Vakuum-Probe).
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


def syms(path) -> list[tuple[str, str]]:
    """(name, kind)-Paare aller Symbole unter ``path``."""
    from code_intel.tools.symbols import code_symbols_tool

    data = json.loads(code_symbols_tool(path=str(path), _raw=True))
    return [(s["name"], s["kind"]) for f in data.get("results", []) for s in f["symbols"]]


class TestJavaScriptPrivate:
    """R26-08: private Klassenfelder tragen private_property_identifier."""

    def test_private_und_static_private(self, tmp_path: Path):
        f = tmp_path / "k.js"
        f.write_text(
            "class K {\n  #priv = 3;\n  static #sp = 4;\n  method() {}\n}\n",
            encoding="utf-8",
        )
        got = syms(tmp_path)
        assert ("#priv", "field") in got, got
        assert ("#sp", "field") in got, got
        assert ("method", "method") in got, got


class TestJavaScriptDestructuring:
    """R26-09: Objekt- und Array-Muster erzeugten kein Symbol."""

    def test_objekt_muster(self, tmp_path: Path):
        f = tmp_path / "d.js"
        f.write_text("const { d1, d2: d3 } = obj;\n", encoding="utf-8")
        got = syms(tmp_path)
        assert ("d1", "variable") in got, got
        assert ("d3", "variable") in got, got

    def test_array_und_rest_muster(self, tmp_path: Path):
        f = tmp_path / "a.js"
        f.write_text("const [d4, ...d5] = arr;\n", encoding="utf-8")
        got = syms(tmp_path)
        assert ("d4", "variable") in got, got
        assert ("d5", "variable") in got, got


class TestTypeScriptDeclareFunction:
    """R26-10: declare function haengt in ambient_declaration > function_signature."""

    def test_declare_function(self, tmp_path: Path):
        f = tmp_path / "d.ts"
        f.write_text(
            "declare function df(): void;\ndeclare const dc: string;\n", encoding="utf-8"
        )
        got = syms(tmp_path)
        assert ("df", "function") in got, got
        assert ("dc", "variable") in got, got


class TestGoVarGroup:
    """R26-11: var-Gruppen haben var_spec_list als Zwischenknoten."""

    def test_var_gruppe(self, tmp_path: Path):
        f = tmp_path / "v.go"
        f.write_text(
            "package p\n\nvar (\n\tV1 = 1\n\tV2 int\n)\n", encoding="utf-8"
        )
        got = syms(tmp_path)
        assert ("V1", "variable") in got, got
        assert ("V2", "variable") in got, got

    def test_mehrere_namen_in_gruppe(self, tmp_path: Path):
        f = tmp_path / "m.go"
        f.write_text("package p\n\nvar (\n\tA, B int\n)\n", encoding="utf-8")
        got = syms(tmp_path)
        assert ("A", "variable") in got, got
        assert ("B", "variable") in got, got


class TestRustStatics:
    """R26-12: static, union und macro_rules hatten keinen Block."""

    def test_static(self, tmp_path: Path):
        f = tmp_path / "s.rs"
        f.write_text("static S: i32 = 1;\nconst C: i32 = 1;\n", encoding="utf-8")
        got = syms(tmp_path)
        assert ("S", "variable") in got, got
        assert ("C", "constant") in got, got

    def test_union_und_macro(self, tmp_path: Path):
        f = tmp_path / "u.rs"
        f.write_text(
            "union U { a: u8 }\nmacro_rules! mac { () => {} }\n", encoding="utf-8"
        )
        got = syms(tmp_path)
        assert ("U", "struct") in got, got
        assert ("mac", "macro") in got, got


class TestJavaDeclarations:
    """R26-13: Konstruktor, record, @interface und Interface-Defaults fehlten."""

    def test_konstruktor(self, tmp_path: Path):
        f = tmp_path / "C.java"
        # mehrzeilig: Klasse und Konstruktor teilen sonst (Name, Zeile) und der
        # Dedupe-Schluessel verwirft den zweiten Treffer
        f.write_text("class C {\n  C() {}\n  void m() {}\n}\n", encoding="utf-8")
        got = syms(tmp_path)
        assert ("C", "class") in got, got
        assert ("C", "method") in got, got
        assert ("m", "method") in got, got

    def test_record_und_annotation(self, tmp_path: Path):
        f = tmp_path / "R.java"
        f.write_text(
            "record R(int x) {}\n@interface Ann { String value(); }\n", encoding="utf-8"
        )
        got = syms(tmp_path)
        assert ("R", "class") in got, got
        assert ("Ann", "interface") in got, got

    def test_interface_default_und_static(self, tmp_path: Path):
        f = tmp_path / "I.java"
        f.write_text(
            "interface I2 { void m(); default void d() {} static void s() {} }\n",
            encoding="utf-8",
        )
        got = syms(tmp_path)
        assert ("I2", "interface") in got, got
        assert ("m", "method") in got, got
        assert ("d", "method") in got, got
        assert ("s", "method") in got, got


class TestPythonTuple:
    """R26-14: Zuweisung an ein Muster (pattern_list)."""

    def test_tuple_zuweisung(self, tmp_path: Path):
        f = tmp_path / "t.py"
        f.write_text("x, y = 1, 2\nz = 3\n", encoding="utf-8")
        got = syms(tmp_path)
        assert ("x", "variable") in got, got
        assert ("y", "variable") in got, got
        assert ("z", "variable") in got, got
