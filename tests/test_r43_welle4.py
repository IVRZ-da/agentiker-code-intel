"""Regressionstests der Fixwelle 4 aus Bughunt-Runde 43 (0.6.118).

Gruppen (Testnamen-Praefixe entsprechen den Plan-Verifies):

* ``r43_w4_dryrun``   — Dry-Run und Apply sagen dasselbe
* ``r43_w4_encoding`` — Nicht-UTF-8 nicht als UTF-8 lesen
* ``r43_w4_escape``   — Dollar-Literale im Rewrite
* ``r43_w4_scope``    — Migration/impact-Scope ohne Sprach-Mehrheit
* ``r43_w4_surface``  — Eingabe-Validierung an der Tool-Oberflaeche
* ``r43_w4_edges``    — Grenzargumente aus Lane C (C8, C9, C12)
"""

import json
import subprocess
from pathlib import Path

import pytest

from code_intel.lsp.bridge.server import _build_rename_preview
from code_intel.tools.ast_edit_tools.insert import (
    code_insert_after_tool,
    code_insert_before_tool,
)
from code_intel.tools.ast_edit_tools.move import _build_move_diff
from code_intel.tools.batch import code_batch_refactor_tool
from code_intel.tools.blame import code_git_blame_tool
from code_intel.tools.impact import (
    _impact_ast_fallback,
    code_blast_radius_tool,
    code_pr_impact_tool,
)
from code_intel.tools.metrics import code_metrics_tool
from code_intel.tools.migration import code_migration_tool
from code_intel.tools.pattern import _rewrite_placeholder_problem
from code_intel.tools.security import code_security_scan_tool


def _loads(raw):
    return json.loads(raw) if isinstance(raw, str) else raw


# ── Dry-Run-Paritaet ─────────────────────────────────────────────────────


@pytest.fixture
def cls_file(tmp_path):
    f = tmp_path / "alpha.py"
    f.write_text("class A:\n    def alpha(self):\n        return 1\n")
    return f


def test_r43_w4_dryrun_insert_before_shows_indented_block(cls_file):
    """R43-f823a6d3: der Dry-Run zeigte den Roh-code, der Apply schreibt eingerueckt."""
    code = "def before_label(self):\n    return 2"
    dry = _loads(code_insert_before_tool(str(cls_file), "alpha", code, language="python"))
    assert dry["status"] == "ok"
    assert dry["insertion"].startswith("    def before_label"), dry["insertion"]
    assert dry["raw_code"] == code

    applied = _loads(
        code_insert_before_tool(
            str(cls_file), "alpha", code, language="python", dry_run=False
        )
    )
    assert applied["status"] == "ok"
    assert dry["insertion"].strip() in cls_file.read_text()


def test_r43_w4_dryrun_broken_code_refused_like_apply(cls_file):
    """R43-f823a6d3: Dry-Run meldete ok, wo der Apply verweigert."""
    bad = "def ("
    dry = _loads(code_insert_before_tool(str(cls_file), "alpha", bad, language="python"))
    assert dry["status"] == "error"
    applied = _loads(
        code_insert_before_tool(str(cls_file), "alpha", bad, language="python", dry_run=False)
    )
    assert applied["status"] == "error"
    # Datei unveraendert
    assert cls_file.read_text() == "class A:\n    def alpha(self):\n        return 1\n"


def test_r43_w4_dryrun_insert_after_blank_line_and_single_trailing_nl(cls_file):
    """R43-f06dd036: am Dateiende standen zwei Schlussumbrueche."""
    code = "def after():\n    return 3"
    dry = _loads(code_insert_after_tool(str(cls_file), "alpha", code, language="python"))
    assert dry["status"] == "ok"
    applied = _loads(
        code_insert_after_tool(
            str(cls_file), "alpha", code, language="python", dry_run=False
        )
    )
    assert applied["status"] == "ok"
    text = cls_file.read_text()
    # kein "\n\n" am Ende — genau ein Schlussumbruch
    assert text.endswith("return 3\n"), repr(text)
    assert not text.endswith("\n\n"), repr(text)
    # und der Dry-Run zeigt denselben Text
    assert dry["insertion"].rstrip("\n") in text


def test_r43_w4_dryrun_batch_shows_template_not_deletion(tmp_path):
    """R43-f843f807: Dry-Run zeigte new='' (Loeschung), Apply das Template."""
    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 2\n")
    dry = _loads(
        code_batch_refactor_tool(
            str(tmp_path), pattern="return $A", rewrite="return $A + 1",
            language="python", dry_run=True,
        )
    )
    assert dry["status"] == "ok", dry
    change = dry["changes"][0]
    assert change["new"] == "return $A + 1"
    assert change.get("new_is_template") is True


# ── Kodierung ────────────────────────────────────────────────────────────


def _full_text_edit(new_text: str, path: Path) -> dict:
    end_line = max(1, new_text.count("\n"))
    return {
        "changes": {
            path.resolve().as_uri(): [
                {
                    "range": {"start": {"line": 0, "character": 0},
                              "end": {"line": end_line, "character": 0}},
                    "newText": new_text,
                }
            ]
        }
    }


def test_r43_w4_encoding_rename_preview_no_phantom_lines(tmp_path):
    """R43-fc734c59: latin-1-Zeilen mit 0xF6 galten als 'geaendert'."""
    f = tmp_path / "latin.py"
    keep = "".join(f'X{i} = "Gr\u00f6\u00dfe"\n' for i in range(1, 5))
    text = keep + 'def klein():\n    """Gr\u00f6\u00dfe."""\n    return 1\n'
    f.write_bytes(text.encode("latin-1"))
    new_text = text.replace("def klein(", "def gross(")
    from code_intel.lsp.bridge.server import _parse_workspace_edit

    edits = _parse_workspace_edit(_full_text_edit(new_text, f))
    preview = _build_rename_preview(edits, new_name="gross")
    # Nur die def-Zeile (Zeile 5) ist geaendert — die o- und ss-Umlaut-Zeilen
    # 1-4 bleiben gleich und duerfen nicht als Aenderung erscheinen.
    assert preview[0]["lines"] == [5], preview[0]


def test_r43_w4_encoding_rename_preview_counts_lsp_edits(tmp_path):
    """R43-fc734c59: total_edits summierte Vorkommen statt TextEdits."""
    f = tmp_path / "plain.py"
    f.write_text('def klein():\n    return 1\n')
    from code_intel.lsp.bridge.server import _parse_workspace_edit

    edits = _parse_workspace_edit(_full_text_edit("def gross():\n    return 1\n", f))
    entry = _build_rename_preview(edits, new_name="gross")[0]
    assert entry["lsp_edits"] == 1
    assert entry["occurrences"] >= 1


def test_r43_w4_encoding_move_diff_keeps_latin1(tmp_path):
    """R43-e34e0d49: der move-Diff zeigte 'def gr??e(x)'."""
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    old = "def gr\u00f6\u00dfe(x):\n    return x\n"
    new = ""
    diff = _build_move_diff(
        src, tgt,
        old.encode("latin-1"), new.encode("latin-1"),
        b"", old.encode("latin-1"),
    )
    assert "gr\u00f6\u00dfe" in diff
    assert "??" not in diff


# ── Dollar-Escape ────────────────────────────────────────────────────────


def test_r43_w4_escape_dollar_literal_allowed():
    """R43-c5edd815: '$HOME' im Rewrite war nicht ausdrueckbar."""
    assert _rewrite_placeholder_problem("def $NAME(): pass", 'x = "\\$HOME"') is None
    assert _rewrite_placeholder_problem("def $NAME(): pass", 'x = "\\\\$HOME"') is None


def test_r43_w4_escape_unescaped_still_rejected_with_hint():
    problem = _rewrite_placeholder_problem("def $NAME(): pass", 'x = "$HOME"')
    assert problem is not None
    assert "\\$" in problem


def test_r43_w4_escape_batch_forces_text_fallback(tmp_path):
    f = tmp_path / "d.py"
    f.write_text("def f():\n    return 1\n")
    out = _loads(
        code_batch_refactor_tool(
            str(tmp_path), pattern=r"return (\d)", rewrite=r"return \$\1",
            language="python", dry_run=True,
        )
    )
    # R48-B-07: seit der Dry-Run das Rewrite-Ergebnis durch das Syntax-Gate
    # schickt, meldet dieser Lauf den Syntaxfehler (`return $1` ist kein
    # Python). Frueher stand hier ``status == "ok"`` — genau die Luecke, die
    # B-07 beschreibt: der Dry-Run versprach einen Lauf, den apply ablehnt.
    assert out["status"] in ("ok", "partial"), out
    if out["status"] == "partial":
        assert out.get("would_write") is False, out
        assert out.get("parse_errors"), out
    # ast-grep versteht den Dollar-Escape nicht — der Text-Fallback uebernimmt.
    assert out.get("used_ast_grep") is False, out
    assert "$" in out["changes"][0]["new"]


# ── Scope ────────────────────────────────────────────────────────────────


def test_r43_w4_scope_migration_covers_all_languages(tmp_path):
    """R43-ca297268: ohne language-Feld wurde nur die Mehrheitssprache migriert."""
    (tmp_path / "a.py").write_text("def f():\n    return 1\n")
    (tmp_path / "b.py").write_text("def g():\n    return 1\n")
    (tmp_path / "c.js").write_text("function h() {\n  return 1;\n}\n")
    out = _loads(
        code_migration_tool(
            str(tmp_path),
            rules=[{"name": "r1", "pattern": "return $A", "rewrite": "return $A + 1"}],
            dry_run=False,
        )
    )
    assert out["status"] == "ok", out
    assert "1 + 1" in (tmp_path / "a.py").read_text()
    assert "1 + 1" in (tmp_path / "c.js").read_text(), out


def test_r43_w4_scope_impact_fallback_scans_project_root(tmp_path):
    """R43-550b68a3: der Fallback zaehlte nur unter target.parent."""
    (tmp_path / ".git").mkdir()
    src = tmp_path / "src"
    src.mkdir()
    tests = tmp_path / "tests"
    tests.mkdir()
    target = src / "lib.py"
    target.write_text("def target_fn():\n    return 1\n")
    (tests / "test_lib.py").write_text("def test_x():\n    target_fn()\n")
    hits, _scanned, _capped, root = _impact_ast_fallback(target, "target_fn", 1)
    assert str(tests / "test_lib.py") in hits, (hits, root)
    assert root == str(tmp_path)


# ── Oberflaeche ──────────────────────────────────────────────────────────


def test_r43_w4_surface_cap_output_labels_root_map():
    """R43-095939da: das Label einer gekuerzten Root-Map hiess '{}'."""
    from code_intel._limits import _keep_fn, _walk

    lists: list = []
    data = {f"key{i}": [i] * 5 for i in range(50)}
    _walk(data, _keep_fn(1.0, 3), 100, lists, [], path="")
    labels = [entry[0] for entry in lists]
    assert "<root>{}" in labels, labels
    assert "{}" not in labels


def test_r43_w4_surface_metrics_negative_depth(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    out = _loads(code_metrics_tool(str(tmp_path), depth=-1))
    assert out["status"] == "error"
    assert "depth must be >= 0" in out["error"]


def test_r43_w4_surface_security_unknown_severity(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    out = _loads(code_security_scan_tool(str(tmp_path), severity="bogus"))
    assert out["status"] == "error"
    assert "unknown severity" in out["error"]


# ── Grenzargumente ───────────────────────────────────────────────────────


def test_r43_w4_edges_blame_limit_zero_means_unlimited(tmp_path):
    """R43-C8: das Schema sagt '0 = unlimited', der Handler lieferte 0 Zeilen."""
    repo = tmp_path / "repo"
    repo.mkdir()
    f = repo / "a.py"
    f.write_text("x = 1\ny = 2\n")
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e",
           "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True, env=env)
    out = _loads(code_git_blame_tool(str(f), line=0, limit=0))
    lines = out.get("lines") or out.get("blame") or []
    assert len(lines) >= 2, out


def test_r43_w4_edges_pr_impact_rejects_zero_max_files(tmp_path):
    """R43-C9: max_files=0 schnitt die letzte Datei weg, ohne Fehler."""
    out = _loads(code_pr_impact_tool(path=str(tmp_path), max_files=0))
    assert out["status"] == "error"
    assert "max_files must be >= 1" in out["error"]


def test_r43_w4_edges_blast_radius_depth_zero_has_note(tmp_path):
    """R43-C12: depth<=0 meldete impact LOW ohne Hinweis."""
    f = tmp_path / "a.py"
    f.write_text("def target():\n    return 1\n")
    out = _loads(code_blast_radius_tool(str(f), line=1, depth=0))
    assert out.get("depth") == 0, out
    assert out.get("depth_note"), out
