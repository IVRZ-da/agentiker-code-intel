"""Plugin-Einstieg (Status-CLI) und Randpfade der AST-Edit-/Extraktor-Helfer.

Deckt die Zweige ab, die im Normalfall nie laufen: Status-Ausgabe, Circuit-Breaker-
Anzeige, fehlende Dateien, Schreibfehler mit Rollback.
"""

from __future__ import annotations

import pytest

import code_intel
from code_intel.tools.ast_edit_tools import move as movemod


# ── __init__: Status-Zeilen ─────────────────────────────────────────
def test_status_summary_with_and_without_file_cache():
    ohne = code_intel._status_show_summary(12, 0)
    mit = code_intel._status_show_summary(12, 7)

    assert any("12" in line for line in ohne)
    assert any("File-read cache" in line for line in mit)


class _Bridge:
    def __init__(self, **info):
        self._info = info
        self._circuit_open_until = info.pop("circuit_until", 0.0)
        self._failure_count = info.pop("failures", 0)

    def get_server_info(self):
        return self._info


def test_format_bridge_line_open_and_closed_circuit():
    offen = code_intel._format_bridge_line(
        "py", _Bridge(alive=True, initialized=True, diagnostic_files=3,
                      circuit_until=1e12, failures=2, last_activity=11.0)
    )
    geschlossen = code_intel._format_bridge_line(
        "py", _Bridge(alive=False, initialized=False)
    )

    assert "diag_files=3" in offen
    assert "CB=open" in offen
    assert "fail=2" in offen
    assert "idle=11s" in offen
    assert "✗" in geschlossen


def test_status_lsp_health_with_bridges():
    class Mgr:
        _bridges = {"py": _Bridge(alive=True)}
        bridges = _bridges

    lines = code_intel._status_show_lsp_health(Mgr())
    assert isinstance(lines, list)


# ── __init__: Slash-Kommando ────────────────────────────────────────
@pytest.mark.parametrize(
    "raw",
    ["", "status", "status summary", "status verbosity 2", "clear",
     "profile", "profile all", "profile unbekannt", "unbekannt"],
)
def test_slash_command_returns_text_or_none(raw):
    out = code_intel._handle_code_intel_slash(raw)
    assert out is None or isinstance(out, str)


def test_slash_clear_reports_success():
    out = code_intel._handle_code_intel_slash("clear")
    assert out and "cleared" in out.lower()


def test_slash_profile_lists_variants():
    assert "Active profile" in (code_intel._handle_code_intel_slash("profile") or "")
    bekannt = code_intel._handle_code_intel_slash("profile all") or ""
    assert "CODE_INTEL_TOOL_PROFILE" in bekannt
    unbekannt = code_intel._handle_code_intel_slash("profile gibt'snicht") or ""
    assert "Unknown profile" in unbekannt or "Available" in unbekannt


# ── move: Fehlerpfade ───────────────────────────────────────────────
def test_move_source_not_found(tmp_path):
    (tmp_path / "ziel.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    result = movemod.code_move_tool(
        source=str(tmp_path / "fehlt.py"), target=str(tmp_path / "ziel.py"),
        symbol="a", dry_run=True,
    )
    assert "not found" in str(result).lower() or "error" in str(result).lower()


def test_move_target_not_found(tmp_path):
    (tmp_path / "quelle.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    result = movemod.code_move_tool(
        source=str(tmp_path / "quelle.py"), target=str(tmp_path / "fehlt.py"),
        symbol="a", dry_run=True,
    )
    assert "not found" in str(result).lower() or "error" in str(result).lower()


def test_move_symbol_missing(tmp_path):
    (tmp_path / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8")
    result = movemod.code_move_tool(
        source=str(tmp_path / "a.py"), target=str(tmp_path / "b.py"),
        symbol="gibtsnicht", dry_run=True,
    )
    assert "not found" in str(result).lower() or "error" in str(result).lower()


def test_safe_write_rolls_back_on_error(tmp_path, monkeypatch):
    """R32-A5: der Schreibfehler kommt als Meldung, die Datei bleibt unberuehrt."""
    import code_intel._offsets as offsets

    ziel = tmp_path / "ziel.py"
    original = b"def a():\n    return 1\n"
    ziel.write_bytes(original)

    def boom(*args, **kwargs):
        raise OSError("Platte voll")

    monkeypatch.setattr(offsets, "write_source", boom)

    error = movemod._write_bytes(ziel, b"neu", "utf-8")
    assert error and "Cannot write" in error
    assert ziel.read_bytes() == original, "Datei muss unveraendert bleiben"


def test_move_leaves_no_backup_file(tmp_path):
    """R32-A5: kein .bak mehr neben der Datei — weder im Erfolg noch im Fehler."""
    src = tmp_path / "src.py"
    dst = tmp_path / "dst.py"
    src.write_text("def a():\n    return 1\n\n\ndef ziel():\n    return 2\n", encoding="utf-8")
    dst.write_text("def b():\n    return 3\n", encoding="utf-8")

    assert movemod.code_move_tool(str(src), "ziel", str(dst), dry_run=False) is not None
    assert not (tmp_path / "src.py.bak").exists()
    assert not (tmp_path / "dst.py.bak").exists()
    assert "def ziel" in dst.read_text(encoding="utf-8")


# ── symbols_extractor: Randpfade ────────────────────────────────────
def test_symbols_extract_single_handles_empty_and_unknown(tmp_path):
    from code_intel.tools.symbols_extractor import _symbols_extract_single

    leer = tmp_path / "leer.py"
    leer.write_text("", encoding="utf-8")
    symbols, _, _skip = _symbols_extract_single(leer, "python", None, None, False)
    assert symbols == []

    unbekannt = tmp_path / "x.unbekannt"
    unbekannt.write_text("inhalt\n", encoding="utf-8")
    symbols2, _, _skip = _symbols_extract_single(unbekannt, "unbekannt", None, None, False)
    assert symbols2 == []


def test_symbols_extract_single_respects_kind_filter(tmp_path):
    from code_intel.tools.symbols_extractor import _symbols_extract_single

    datei = tmp_path / "m.py"
    datei.write_text(
        "def funktion():\n    return 1\n\n\nclass Klasse:\n    pass\n", encoding="utf-8"
    )
    # Signatur: (target, lang_key, pattern, kind, include_body)
    nur_klassen, _, _skip = _symbols_extract_single(datei, "python", None, "class", False)
    namen = [s["name"] for s in nur_klassen]
    assert "Klasse" in namen
    assert "funktion" not in namen


def test_ensure_utf8_converts_latin1():
    from code_intel.tools.symbols_extractor import _ensure_utf8

    latin = "grüße".encode("latin-1")
    assert _ensure_utf8(latin).decode("utf-8") == "grüße"
    assert _ensure_utf8(b"reines ascii") == b"reines ascii"


# ── diagram: AST-Fallback-Kanten ────────────────────────────────────
def test_ast_fallback_edges_adds_caller_edges(tmp_path):
    from code_intel.tools.diagram import _add_ast_fallback_edges

    target = tmp_path / "m.py"
    quelle = ["def aufrufer():", "    ziel()", "", "def ziel():", "    return 1"]
    target.write_text("\n".join(quelle), encoding="utf-8")

    lines, gesehen = [], set()
    _add_ast_fallback_edges(lines, gesehen, "ziel_1", "ziel", target, quelle, "python", 2)

    assert lines, "Caller-Kante erwartet"
    assert any("aufrufer" in zeile for zeile in lines)
    assert gesehen, "Kante muss als gesehen markiert sein"


def test_ast_fallback_edges_skips_unknown_suffix(tmp_path):
    from code_intel.tools.diagram import _add_ast_fallback_edges

    ziel = tmp_path / "m.txt"
    ziel.write_text("def aufrufer():\n", encoding="utf-8")

    lines, gesehen = [], set()
    _add_ast_fallback_edges(lines, gesehen, "s", "ziel", ziel, ["def aufrufer():"], "python", 1)
    assert lines == []


def test_tsx_symbols_classified_as_component_and_hook(tmp_path):
    """TSX: PascalCase → component, useXxx → hook, Rest bleibt function."""
    from code_intel.tools.symbols_extractor import _symbols_extract_single

    datei = tmp_path / "app.tsx"
    datei.write_text(
        "function Widget() { return null; }\n"
        "function useThing() { return 1; }\n"
        "function klein() { return 2; }\n",
        encoding="utf-8",
    )

    syms, _, _skip = _symbols_extract_single(datei, "tsx", None, None, False)
    kinds = {s["name"]: s["kind"] for s in syms}

    assert kinds.get("Widget") == "component"
    assert kinds.get("useThing") == "hook"
    assert kinds.get("klein") == "function"
