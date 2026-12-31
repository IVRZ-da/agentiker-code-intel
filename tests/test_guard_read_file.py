"""Tests fuer den read_file-Guard (pre_tool_call, grosse Source-Dateien).

Warum: Der grep-Guard kennt nur ``terminal``. Daneben stehen 1.351 Voll-Reads
auf Source-Dateien in 30 Tagen (gemessen in ``state.db``), davon 455 mit mehr
als 300 Zeilen — rund 277.000 Zeilen Kontext, die als Symboluebersicht reichen
waeren. Geblockt wird nur der ungeteilte Dump; jeder Zeilenbereich bleibt frei,
und der Block liefert die Uebersicht gleich mit (das ist der Mechanismus, der
nachweislich wirkt: 541 Guard-Treffer in 30 Tagen).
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
    for key in ("CODE_INTEL_READ_FILE_GUARD", "CODE_INTEL_GREP_GUARD"):
        monkeypatch.delenv(key, raising=False)


def _make_py(tmp_path: Path, lines: int, name: str = "big.py") -> Path:
    target = tmp_path / name
    body = ['"""Fixture."""'] + [f"def f{i}():\n    return {i}\n" for i in range(lines // 2)]
    target.write_text("\n".join(body) + "\n")
    return target


def test_large_file_full_read_is_blocked(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    verdict = hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)})

    assert verdict is not None, "400-Zeilen-Datei ohne offset/limit muss blocken"
    assert verdict["action"] == "block"
    # t3: ganze Meldung inkl. Payload gedeckelt (Ziel Ø <= 900 Zeichen)
    assert len(verdict["message"]) <= 950, len(verdict["message"])
    assert "read_file" in verdict["message"]
    assert "offset=1, limit=120" in verdict["message"]
    assert 'code_overview(' in verdict["message"]
    # t3: Kurzform bei vorhandenem Uebersicht-Payload (Menuekarte nur als Fallback)
    assert "CODE_INTEL_READ_FILE_GUARD=0" not in verdict["message"]


def test_block_ships_overview(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    verdict = hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)})

    assert verdict is not None
    # Der Ersatz ist der eigentliche Wirkmechanismus — nicht nur eine Belehrung.
    assert "Ergebnis schon hier" in verdict["message"], "Payload fehlt im read_file-Block"


def test_range_read_is_allowed(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(target), "limit": 120}
    ) is None
    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(target), "offset": 1, "limit": 200}
    ) is None


def test_small_file_is_allowed(hooks, tmp_path):
    target = _make_py(tmp_path, 40)

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_mid_size_file_is_blocked_since_threshold_120(hooks, tmp_path):
    """Schwelle 120 (vorher 300): 200-Zeilen-Dump lief ungeblockt durch.

    Messung 30 Tage: 1.380 Voll-Reads auf Source <=300 Zeilen, davon 726 im
    Bereich 121-300 — genau diese Luecke schliesst die neue Schwelle.
    """
    target = _make_py(tmp_path, 200)

    verdict = hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)})

    assert verdict is not None and verdict["action"] == "block"


def test_file_below_threshold_is_allowed(hooks, tmp_path):
    # lines=60 -> 91 Zeilen (jeder Block bringt 3 Zeilen mit)
    target = _make_py(tmp_path, 60)

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_non_source_file_is_allowed(hooks, tmp_path):
    target = tmp_path / "notes.md"
    target.write_text("\n".join(f"Zeile {i}" for i in range(800)))

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_build_artifact_is_allowed(hooks, tmp_path):
    target = tmp_path / "dist" / "bundle.js"
    target.parent.mkdir()
    target.write_text("\n".join(f"var x{i} = {i};" for i in range(800)))

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_missing_file_is_allowed(hooks, tmp_path):
    """Nicht aufloesbar -> kein Block. Der Guard darf nie ins Leere greifen."""
    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": str(tmp_path / "gibtsnicht.py")}
    ) is None


def _make_state_db(home: Path, session_id: str, cwd: str) -> None:
    import sqlite3

    home.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(home / "state.db")
    con.execute("create table sessions (id text primary key, cwd text)")
    con.execute("insert into sessions (id, cwd) values (?, ?)", (session_id, cwd))
    con.commit()
    con.close()


def test_relative_path_uses_session_cwd(hooks, tmp_path, monkeypatch):
    """Relative Pfade gehoeren zur Session-cwd, nicht zum Gateway-cwd (~/.hermes).

    Sonst ist der Guard fuer ``read_file(path="big.py")`` fail-open: das
    Prozess-cwd der Hooks ist ~/.hermes, die Session arbeitet im Projekt.
    """
    project = tmp_path / "project"
    project.mkdir()
    _make_py(project, 400, name="big.py")
    home = tmp_path / "hermes-home"
    _make_state_db(home, "sess-1", str(project))
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.chdir(tmp_path)  # Prozess-cwd != Projekt

    verdict = hooks.on_grep_guard(
        tool_name="read_file", args={"path": "big.py"}, session_id="sess-1"
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "Ergebnis schon hier" in verdict["message"]
    # Ohne passende Session bleibt der relative Pfad unaufloesbar (fail-open).
    assert hooks.on_grep_guard(
        tool_name="read_file", args={"path": "big.py"}, session_id="fremd"
    ) is None


def test_session_cwd_with_space_and_parens_delivers_payload(hooks, tmp_path, monkeypatch):
    """Session-cwd mit Leerzeichen/Klammern: Block + Payload (Review-Finding low).

    ``_replacement_payload`` parste den Pfad aus dem Shell-Kommando mit
    ``_SRC_PATH_RE`` — ``my proj (1)/big.py`` verlor so den Payload still.
    Der read_file-Guard ruft jetzt ``_overview_payload(resolved, raw_path)``.
    """
    project = tmp_path / "my proj (1)"
    project.mkdir()
    _make_py(project, 400, name="big.py")
    home = tmp_path / "hermes-home-space"
    _make_state_db(home, "sess-s", str(project))
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.chdir(tmp_path)

    verdict = hooks.on_grep_guard(
        tool_name="read_file", args={"path": "big.py"}, session_id="sess-s"
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "Ergebnis schon hier" in verdict["message"]
    assert "code_overview" in verdict["message"] or "code_search" in verdict["message"]


def test_overview_payload_cache_keyed_by_display_path(hooks, tmp_path):
    """Cache-Key enthaelt display_path: Header passt zum jeweiligen Aufruf.

    Frueher war der Cache nur nach ``resolved`` geschluesselt — derselbe Pfad
    mit anderer relativer Schreibweise bekam den Header des ersten Aufrufs.
    """
    target = _make_py(tmp_path, 400)
    a = hooks._overview_payload(str(target), "big.py")
    b = hooks._overview_payload(str(target), "src/big.py")

    assert 'path="big.py"' in a
    assert 'path="src/big.py"' in b
    assert "Ergebnis schon hier" in b


def test_session_cwd_uses_hermes_home_override(hooks, tmp_path, monkeypatch):
    """Profil-/Routed-Turns: context-locale get_hermes_home-Override gewinnt.

    Stub statt importorskip, damit der Test im Projekt-Runner (ohne Hermes-Venv)
    nicht uebersprungen wird; Home-Pfad mit '#'/' ' prueft zugleich die
    SQLite-URI-Maskierung.
    """
    import sys
    import types

    fake = types.ModuleType("hermes_constants")
    override = {"home": str(tmp_path / "noch-nicht-da")}
    setattr(fake, "get_hermes_home", lambda: override["home"])
    monkeypatch.setitem(sys.modules, "hermes_constants", fake)

    project = tmp_path / "proj"
    project.mkdir()
    _make_py(project, 400, name="big.py")
    home = tmp_path / "override #home"
    _make_state_db(home, "sess-o", str(project))
    override["home"] = str(home)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "falscher-home"))

    verdict = hooks.on_grep_guard(
        tool_name="read_file", args={"path": "big.py"}, session_id="sess-o"
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "Ergebnis schon hier" in verdict["message"]


def test_terminal_relative_path_uses_session_cwd(hooks, tmp_path, monkeypatch):
    """"cat big.py" im Terminal: Pfad gehoert zur Session-cwd, Payload kommt mit."""
    project = tmp_path / "proj-t"
    project.mkdir()
    _make_py(project, 400, name="big.py")
    home = tmp_path / "hermes-home-t"
    _make_state_db(home, "sess-t", str(project))
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.chdir(tmp_path)

    verdict = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": "cat big.py"},
        session_id="sess-t",
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "Ergebnis schon hier" in verdict["message"]


def test_switch_turns_guard_off(hooks, tmp_path, monkeypatch):
    target = _make_py(tmp_path, 400)
    monkeypatch.setenv("CODE_INTEL_READ_FILE_GUARD", "0")

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_master_switch_turns_guard_off(hooks, tmp_path, monkeypatch):
    """CODE_INTEL_GREP_GUARD=0 schaltet alles ab, nicht nur grep."""
    target = _make_py(tmp_path, 400)
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")

    assert hooks.on_grep_guard(tool_name="read_file", args={"path": str(target)}) is None


def test_terminal_guard_unaffected(hooks):
    """Regression: der grep-Zweig bleibt, wie er war.

    Bewusst ohne tmp_path im Kommando: ``pytest-of-jo`` im Pfad trifft die
    Allowlist (``\\bpytest\\b``) und gibt jeden Test-Lauf frei — genau so soll es
    sein.
    """
    verdict = hooks.on_grep_guard(
        tool_name="terminal", args={"command": "grep -n f1 src/app.py"}
    )

    assert verdict is not None and verdict["action"] == "block"
    assert "terminal | grep" in verdict["message"]


def test_other_tools_untouched(hooks, tmp_path):
    target = _make_py(tmp_path, 400)

    for tool in ("write_file", "patch", "search_files", "code_search"):
        assert hooks.on_grep_guard(tool_name=tool, args={"path": str(target)}) is None
