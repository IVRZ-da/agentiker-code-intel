"""Regressionstests der Fixwelle 1 aus Bughunt-Runde 44 (0.6.119).

Thema R44-01: ``code_batch_refactor`` prueft im **Text-Fallback** nicht, ob das
Rewrite noch parst. Der ast-grep-Zweig rollt seit R43-P2-11 zurueck, der
``re.sub``-Zweig schrieb ungeprueft: gemessen in R44 drei Dateien
``return ((x) + 1`` mit ``status ok``. Bericht: ``references/bughunt-runde44.md``.
"""

import json
from pathlib import Path

import pytest

from code_intel.tools.batch import code_batch_refactor_tool


def _payload(out):
    if isinstance(out, dict):
        return out
    return json.loads(out)


@pytest.fixture(autouse=True)
def _no_ast_grep_cli(monkeypatch, tmp_path):
    """Ohne ast-grep auf PATH laeuft der Text-Fallback (der reale Fall)."""
    empty = tmp_path / "_empty_path"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(empty))


@pytest.fixture()
def py_tree(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    originals = {}
    for i in (1, 2, 3):
        p = d / f"m{i}.py"
        p.write_text(f"def f{i}(x):\n    return x + {i}\n", encoding="utf-8")
        originals[p] = p.read_bytes()
    return d, originals


def _compile_ok(path: Path) -> bool:
    try:
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
    except SyntaxError:
        return False
    return True


def test_r44_w1_fallback_rolls_back_broken_rewrite(py_tree):
    """Drei kaputte Ergebnisse — alle drei muessen zurueckgenommen werden."""
    d, originals = py_tree
    out = code_batch_refactor_tool(
        path=str(d),
        pattern=r"return (\w+)",
        rewrite=r"return ((\1)",
        dry_run=False,
    )
    data = _payload(out)
    assert data["status"] == "partial", json.dumps(data, ensure_ascii=False)
    assert data.get("used_ast_grep") is False
    assert data["files_restored"] == 3
    assert data["files_actually_changed"] == 0
    assert len(data["parse_errors"]) == 3
    for p, before in originals.items():
        assert p.read_bytes() == before, f"{p.name} wurde nicht zurueckgenommen"
        assert _compile_ok(p)


def test_r44_w1_fallback_reports_parse_error_reason(py_tree):
    d, _ = py_tree
    data = _payload(code_batch_refactor_tool(
        path=str(d),
        pattern=r"return (\w+)",
        rewrite=r"return ((\1)",
        dry_run=False,
    ))
    err = data["parse_errors"][0]["error"]
    assert "SyntaxError" in err or "parse error" in err
    assert "nicht anwendbar" in data["error"]


def test_r44_w1_fallback_applies_valid_rewrite(py_tree):
    """Das Gate darf ein gueltiges Rewrite nicht blockieren."""
    d, originals = py_tree
    data = _payload(code_batch_refactor_tool(
        path=str(d),
        pattern=r"return (\w+) \+ (\d)",
        rewrite=r"return \1 * \2",
        dry_run=False,
    ))
    assert data["status"] == "ok", data
    assert data["files_actually_changed"] == 3
    for p, before in originals.items():
        assert p.read_bytes() != before
        assert "return x * " in p.read_text(encoding="utf-8")
        assert _compile_ok(p)


def test_r44_w1_fallback_dry_run_never_writes(py_tree):
    d, originals = py_tree
    data = _payload(code_batch_refactor_tool(
        path=str(d),
        pattern=r"return (\w+)",
        rewrite=r"return ((\1)",
        language="python",
        dry_run=True,
    ))
    assert data["dry_run"] is True
    for p, before in originals.items():
        assert p.read_bytes() == before


def test_r44_w1_fallback_keeps_backups(py_tree):
    """Der Rollback laesst die Sicherung stehen — sie ist die zweite Chance."""
    d, _ = py_tree
    data = _payload(code_batch_refactor_tool(
        path=str(d),
        pattern=r"return (\w+)",
        rewrite=r"return ((\1)",
        dry_run=False,
    ))
    assert data["backups_created"] == 3
    assert len(data["backup_files"]) == 3


def test_r44_w1_fallback_typescript_rollback(tmp_path):
    """Auch Nicht-Python laeuft durch das Gate (tree-sitter-Fehlerknoten)."""
    d = tmp_path / "ts"
    d.mkdir()
    p = d / "m.ts"
    p.write_text("export function f(x: number) {\n  return x + 1;\n}\n", encoding="utf-8")
    before = p.read_bytes()
    data = _payload(code_batch_refactor_tool(
        path=str(d),
        pattern=r"return x \+ (\d)",
        rewrite=r"return x + (\1",
        dry_run=False,
    ))
    assert data["status"] == "partial", data
    assert data["files_restored"] == 1
    assert p.read_bytes() == before


def test_r44_w1_fallback_gate_unknown_language_does_not_block(tmp_path):
    """Ohne Parser wird nicht blockiert (bewusste Plausibilitaetspruefung)."""
    d = tmp_path / "txt"
    d.mkdir()
    p = d / "note.unknownext"
    p.write_text("hello return world\n", encoding="utf-8")
    data = _payload(code_batch_refactor_tool(
        path=str(d),
        pattern=r"return (\w+)",
        rewrite=r"return ((\1)",
        dry_run=False,
    ))
    # Datei geaendert, aber kein Fehlurteil ohne Grammatik
    assert "files_restored" not in data or data["files_restored"] == 0
