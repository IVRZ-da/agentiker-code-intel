"""Relative Pfade gegen die Session-cwd aufloesen (0.6.152, Adoption B1).

Der Gateway-Prozess laeuft mit cwd ``~/.hermes``. Tool-Aufrufe wie
``code_search op=overview path="src/auth.ts"`` meinen aber das Projekt der
Session (``sessions.cwd``). Gemessen 30 Tage: ~30 ``Path not found`` auf
relative Pfade — jeder davon war ein Rueckfall auf ``cat``/``read_file``.
"""

from __future__ import annotations

import json

import pytest

from code_intel._paths import resolve_session_relative_path


class _Proj:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        (root / "src").mkdir(exist_ok=True)
        (root / "src" / "a.ts").write_text("export const x = 1;\n")


@pytest.fixture()
def proj(tmp_path):
    return _Proj(tmp_path / "unitos")


def test_relative_pfad_wird_gegen_session_cwd_aufgeloest(proj, monkeypatch):
    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))
    got = resolve_session_relative_path("src/a.ts", "sess-1")
    assert got == str(proj.root / "src" / "a.ts")


def test_prozess_cwd_gewinnt_wenn_pfad_dort_existiert(proj, tmp_path, monkeypatch):
    """Bisheriges Verhalten bleibt: existiert der Pfad relativ zum Prozess-cwd, gilt er."""
    other = tmp_path / "andere"
    (other / "src").mkdir(parents=True)
    (other / "src" / "a.ts").write_text("x")
    monkeypatch.chdir(other)
    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))

    assert resolve_session_relative_path("src/a.ts", "sess-1") == "src/a.ts"


def test_ohne_session_id_bleibt_unveraendert(proj, monkeypatch):
    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))
    assert resolve_session_relative_path("src/a.ts", None) == "src/a.ts"
    assert resolve_session_relative_path("src/a.ts", "") == "src/a.ts"


def test_absoluter_pfad_bleibt_unveraendert(proj, monkeypatch):
    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))
    p = str(proj.root / "src" / "a.ts")
    assert resolve_session_relative_path(p, "sess-1") == p


def test_unbekannter_pfad_bleibt_unveraendert(proj, monkeypatch):
    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))
    assert resolve_session_relative_path("src/fehlt.ts", "sess-1") == "src/fehlt.ts"


def test_tilde_bleibt_unveraendert():
    assert resolve_session_relative_path("~/src/a.ts", "sess-1") == "~/src/a.ts"


def test_leerer_und_nicht_string_bleibt(monkeypatch):
    assert resolve_session_relative_path("", "sess-1") == ""
    assert resolve_session_relative_path(None, "sess-1") == ""


def test_dispatch_loest_relativen_pfad_auf(proj, monkeypatch):
    """End-to-End: der Dispatcher reicht dem Op-Handler den absoluten Pfad."""
    import importlib

    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))
    ns = importlib.import_module("code_intel.namespaces")
    seen = {}

    def _overview(args):
        seen["path"] = args.get("path")
        return json.dumps({"status": "ok", "path": args.get("path")})

    catalog = {
        "code_overview": {
            "handler": _overview,
            "schema": {
                "parameters": {"properties": {"path": {"type": "string"}}, "required": ["path"]},
            },
        },
    }
    handler = ns._make_handler("code_search", ["overview"], catalog)
    out = json.loads(handler({"op": "overview", "path": "src/a.ts", "session_id": "sess-1"}))

    assert out.get("status") == "ok"
    assert seen["path"] == str(proj.root / "src" / "a.ts")


def test_dispatch_ohne_treffer_nennt_weiterhin_fehler(proj, monkeypatch):
    import importlib

    from code_intel import hooks

    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(proj.root))
    ns = importlib.import_module("code_intel.namespaces")

    def _overview(args):
        from code_intel.tools.path_hints import path_error

        return path_error(str(args.get("path")))

    catalog = {
        "code_overview": {
            "handler": _overview,
            "schema": {
                "parameters": {"properties": {"path": {"type": "string"}}, "required": ["path"]},
            },
        },
    }
    handler = ns._make_handler("code_search", ["overview"], catalog)
    out = json.loads(handler({"op": "overview", "path": "src/fehlt.ts", "session_id": "sess-1"}))

    assert "Path not found: src/fehlt.ts" in json.dumps(out)
