"""R25: Regressionstests fuer die Fixwelle 0.6.81.

Jede Klasse schlaegt ohne den zugehoerigen Fix fehl (Vakuum-Probe in Runde 25).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))


def kinds(path):
    from code_intel.tools.symbols import code_symbols_tool

    data = json.loads(code_symbols_tool(path=str(path), _raw=True))
    return {s["name"]: s["kind"] for f in data.get("results", []) for s in f["symbols"]}


class TestMehrfachDeklaration:
    """R25-01: die Kind-Ausnahme lief ueber alle Deklaratoren des Statements."""

    def test_mehrfach_ts(self, tmp_path: Path):
        f = tmp_path / "m.ts"
        f.write_text("const a = 1, f = () => 2, b = 3;\n", encoding="utf-8")
        got = kinds(tmp_path)
        assert got.get("a") == "variable", got
        assert got.get("f") == "function", got
        assert got.get("b") == "variable", got

    def test_mehrfach_js_function_expression(self, tmp_path: Path):
        f = tmp_path / "m.js"
        f.write_text("let c = 4, g = function () {};\n", encoding="utf-8")
        got = kinds(tmp_path)
        assert got.get("c") == "variable", got
        assert got.get("g") == "function", got

    def test_mehrfach_export(self, tmp_path: Path):
        f = tmp_path / "e.ts"
        f.write_text("export const h = () => 6, i = 7;\n", encoding="utf-8")
        got = kinds(tmp_path)
        assert got.get("h") == "function", got
        assert got.get("i") == "variable", got


class TestHeredocShift:
    """R25-02: '<<' im String ist ein Bit-Shift, kein Heredoc."""

    def test_heredoc_shift_python(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command('python -c "print(1 << n)"\ncat src/app.py') == "block"

    def test_heredoc_shift_identifier(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command('python -c "x = y << shift"\ncat src/app.py') == "block"

    def test_heredoc_shift_awk(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command("awk 'BEGIN{print 1 << n}'\ncat src/app.py") == "block"

    def test_echter_heredoc_bleibt_erlaubt(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command(
            "cat <<'EOF' > /tmp/n.txt\nhello cat src/app.py\nEOF"
        ) == "allow"


class TestRedirectZiel:
    """R25-03: der Redirect prueft das Ziel, nicht den Source-Pfad im Argument."""

    def test_redirect_script_mit_json_stdin(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command("python src/tool.py < /tmp/in.json") == "allow"

    def test_redirect_node_mit_txt_stdin(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command("node src/app.js < input.txt") == "allow"

    def test_redirect_fd_dup(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command("python src/tool.py 2<&1") == "allow"

    def test_redirect_auf_source_bleibt_block(self):
        from code_intel.hooks import classify_terminal_command

        assert classify_terminal_command("while read l; do echo $l; done < src/app.py") == "block"
        assert classify_terminal_command("wc -l < src/app.go") == "block"


class TestGoConst:
    """R25-04: Go-Konstanten hatten keinen Query-Block."""

    def test_go_const(self, tmp_path: Path):
        f = tmp_path / "c.go"
        f.write_text(
            "package m\n\nconst C = 2\n\nconst (\n\tC1 = iota\n\tC2\n)\n",
            encoding="utf-8",
        )
        got = kinds(tmp_path)
        assert got.get("C") == "constant", got
        assert got.get("C1") == "constant", got
        assert got.get("C2") == "constant", got


class TestDeclareConst:
    """R25-05: 'declare const' haengt in ambient_declaration."""

    def test_declare(self, tmp_path: Path):
        f = tmp_path / "d.ts"
        f.write_text("declare const DECL: string;\ndeclare var V: number;\n", encoding="utf-8")
        got = kinds(tmp_path)
        assert got.get("DECL") == "variable", got
        assert got.get("V") == "variable", got

    def test_declare_tsx(self, tmp_path: Path):
        f = tmp_path / "d.tsx"
        f.write_text(
            "declare const DECL: string;\nexport function C() { return <div/>; }\n",
            encoding="utf-8",
        )
        got = kinds(tmp_path)
        assert got.get("DECL") == "variable", got
        assert got.get("C") in ("function", "component"), got


class TestKlassenfelder:
    """R25-06: public_field_definition fehlte im Query und in der Kind-Map."""

    def test_felder(self, tmp_path: Path):
        f = tmp_path / "k.ts"
        f.write_text(
            "export class A {\n"
            "  field = 1;\n"
            "  static count = 0;\n"
            "  private secret = 'x';\n"
            "  method() {}\n"
            "}\n",
            encoding="utf-8",
        )
        got = kinds(tmp_path)
        assert got.get("A") == "class", got
        assert got.get("field") == "field", got
        assert got.get("count") == "field", got
        assert got.get("secret") == "field", got
        assert got.get("method") == "method", got

    def test_felder_javascript(self, tmp_path: Path):
        f = tmp_path / "k.js"
        f.write_text(
            "export class B {\n  counter = 0;\n  run() {}\n}\n",
            encoding="utf-8",
        )
        got = kinds(tmp_path)
        assert got.get("counter") == "field", got
        assert got.get("run") == "method", got

    def test_felder_tsx(self, tmp_path: Path):
        f = tmp_path / "k.tsx"
        f.write_text(
            "export class C {\n  open = false;\n  render() { return <div/>; }\n}\n",
            encoding="utf-8",
        )
        got = kinds(tmp_path)
        assert got.get("open") == "field", got


class TestFutureImport:
    """R25-07: '__future__'-Importe sind keine unbenutzten Importe."""

    def test_future(self, tmp_path: Path):
        from code_intel.lsp.heuristics import _ast_fallback_diagnostics

        f = tmp_path / "f.py"
        f.write_text(
            "from __future__ import annotations\nimport os\n\ndef f() -> None:\n    pass\n",
            encoding="utf-8",
        )
        payload = json.loads(_ast_fallback_diagnostics(str(f), "python"))
        messages = [d["message"] for d in payload.get("diagnostics", [])]
        assert not any("annotations" in m for m in messages), messages
        assert any("os" in m for m in messages), messages
