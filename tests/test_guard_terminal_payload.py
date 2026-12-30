"""Tests fuer R4: terminal-grep-Guard liefert die code_search-Treffer mit.

``grep -n alpha mod.py`` blockt weiter, aber die Blockmeldung enthaelt die
Treffer (code_search op="search") zusaetzlich zur Dateiuebersicht. Regex-Muster
und Glob-Pfade bekommen keine Treffer-Payload; der Guard blockt unveraendert.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in (
        "CODE_INTEL_GREP_GUARD",
        "CODE_INTEL_READ_FILE_GUARD",
        "CODE_INTEL_SEARCH_FILES_GUARD",
    ):
        monkeypatch.delenv(key, raising=False)


def _project(tmp_path: Path):
    mod = tmp_path / "mod.py"
    mod.write_text(
        "def alpha(a):\n    return a\n\n\nclass Beta:\n    pass\n",
        encoding="utf-8",
    )
    return tmp_path


def test_grep_file_block_carries_hits(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(tool_name="terminal", args={"command": "grep -n alpha mod.py"})

    assert out and out["action"] == "block"
    msg = out["message"]
    assert "terminal | grep" in msg
    assert '--- code_search op="search"' in msg, "Treffer-Payload fehlt"
    assert 'query="alpha"' in msg
    assert "Ergebnis schon hier" in msg


def test_grep_dir_block_carries_hits(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(tool_name="terminal", args={"command": "grep -rn alpha ."})

    assert out and out["action"] == "block"
    assert '--- code_search op="search"' in out["message"]
    assert 'query="alpha"' in out["message"]


def test_grep_regex_is_allowed_and_gets_no_hit_payload(hooks, tmp_path, monkeypatch):
    """Regex-grep blockt der Guard nicht (nicht ersetzbar) — keine Treffer-Payload."""
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert hooks.on_grep_guard(
        tool_name="terminal", args={"command": 'grep -n "al.*a" mod.py'}
    ) is None
    assert hooks._grep_hit_payload('grep -n "al.*a" mod.py', {}) == ""


def test_grep_quoted_pattern_queries_identifier_not_path(hooks, tmp_path, monkeypatch):
    """Gequotetes Muster: query muss der Bezeichner sein, nicht der Pfad."""
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(
        tool_name="terminal", args={"command": 'grep -n "alpha" mod.py'}
    )

    assert out and out["action"] == "block"
    assert 'query="alpha"' in out["message"]
    assert 'query="mod.py"' not in out["message"]


def test_empty_replacement_still_blocks(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hooks, "_search_replacement", lambda *_a, **_kw: "")

    out = hooks.on_grep_guard(tool_name="terminal", args={"command": "grep -n alpha mod.py"})

    assert out and out["action"] == "block"
    assert '--- code_search op="search"' not in out["message"]


@pytest.mark.parametrize(
    "command",
    ["", "grep", "grep -n", "grep -n 123 mod.py", "rg", "cat mod.py"],
)
def test_grep_hit_payload_odd_commands_are_harmless(hooks, tmp_path, monkeypatch, command):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload(command, {}) == ""


def test_grep_hit_payload_skips_dir_without_source(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("text\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload("grep -rn alpha docs", {}) == ""


def test_grep_hit_payload_skips_glob_path(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload("grep -n alpha src/*.py", {}) == ""


def test_grep_hit_payload_skips_build_artifacts(hooks, tmp_path, monkeypatch):
    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("function alpha() { return 1; }\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert hooks._grep_hit_payload("grep -n alpha node_modules/pkg/index.js", {}) == ""


# ── t3: Blocktexte kuerzen ─────────────────────────────────────────────────


def test_block_message_short_when_concrete(hooks, tmp_path, monkeypatch):
    (tmp_path / "mod.py").write_text("def alpha(a):\n    return a\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && grep -n alpha mod.py"},
    )
    assert out
    head = out["message"].split("\n\n", 1)[0]
    assert len(head) <= 350, len(head)
    assert "Konkret fuer diesen Aufruf:" in head
    assert "Nutze stattdessen" not in head
    assert "Abschalten" not in head


def test_block_message_full_menu_without_concrete(hooks, tmp_path):
    # tmp_path enthaelt "pytest-of-…" -> \bpytest\b in _ALLOWED laesst durch
    import tempfile

    work = tempfile.mkdtemp(prefix="ci_t3_")
    missing = f"{work}/gibtsnicht.py"
    out = hooks.on_grep_guard(
        tool_name="terminal", args={"command": f"cat {missing}"}
    )
    assert out
    # kein konkreter Aufruf ableitbar -> Menuekarte bleibt als Fallback
    assert "Nimm den Aufruf, der dasselbe liefert" in out["message"]
    assert "Ergebnis schon hier" not in out["message"]


def test_block_message_with_payload_is_capped(hooks, tmp_path, monkeypatch):
    # Bezeichner "alpha" an Wortgrenzen (Fallback-Textsuche), viele/lange Zeilen
    many = "\n".join(
        f"alpha = value_{i:02d}_padding_padding_padding_padding" for i in range(80)
    )
    (tmp_path / "big.py").write_text(many + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && grep -n alpha big.py"},
    )
    assert out
    msg = out["message"]
    # Pfad steht in Konkret-Zeile UND Payload-Header; tiefer tmp_path ~110 Zeichen
    # -> Deckel grosszuegig, gemessener Ø liegt bei ~680 Zeichen (Ziel <= 900).
    assert len(msg) <= 1050, len(msg)
    assert "Ergebnis schon hier" in msg
    assert "gekuerzt" in msg
    assert "1:" in msg  # Trefferzeile mit Zeilennummer, nicht nur der Panel-Kopf
