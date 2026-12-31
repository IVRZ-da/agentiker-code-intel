"""Host-Kontext-Felder duerfen nicht als Nutzer-Argumente oder Fehlertext auftauchen (t7).

Hermes haengt an JEDEN Tool-Call seine Kontextfelder (``session_id`` =
``local-<sha256>``, ``conversation_id``, ``task_id``, ``user_task``). Die
bughunt-Tools haben historisch ebenfalls ``session_id`` als Hunt-Session
bezeichnet — daraus entstand der Konflikt (0.6.167 behoben, Hunt-Arg heisst
``hunt_id``, ``session_id`` bleibt Legacy-Alias). Diese Datei pinnt das
Verhalten fuer beide Flaechen (Dispatcher + deferred Einzeltools).
"""

from __future__ import annotations

import json

import pytest

from code_intel import namespaces as ns

HOST_ID = "local-" + "a" * 64
HOST_CTX = {
    "session_id": HOST_ID,
    "conversation_id": "conv-LEAK",
    "task_id": "task-LEAK",
    "user_task": "prompt-LEAK",
}
LEAK_MARKERS = (HOST_ID, "conv-LEAK", "task-LEAK", "prompt-LEAK")


def _no_host_leak(text: str) -> bool:
    return not any(marker in text for marker in LEAK_MARKERS)


@pytest.fixture(scope="module")
def catalog():
    from code_intel import _register_ast_tools, _register_bughunt
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    return ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)


@pytest.fixture(scope="module")
def bughunt_dispatch(catalog):
    return ns._make_handler("bughunt", ns.GROUPS["bughunt"]["ops"], catalog)


@pytest.fixture(scope="module")
def search_dispatch(catalog):
    return ns._make_handler("code_search", ns.GROUPS["code_search"]["ops"], catalog)


# ─── Dispatcher-Flaeche ────────────────────────────────────────────────────


def test_dispatch_bughunt_without_hunt_id_ignores_host_session(bughunt_dispatch):
    out = bughunt_dispatch({"op": "list"}, **HOST_CTX)
    assert _no_host_leak(out)
    assert "ungueltige session_id" not in out
    data = json.loads(out)
    assert data["status"] == "error"
    assert "hunt_id" in (data.get("error") or "")


def test_dispatch_bughunt_agent_session_alias_wins_over_host(bughunt_dispatch):
    out = bughunt_dispatch({"op": "list", "session_id": "deadbeef-001"}, **HOST_CTX)
    assert _no_host_leak(out)
    data = json.loads(out)
    assert data["status"] == "error"
    assert "deadbeef-001" in (data.get("error") or "")
    assert "Host-Session" not in (data.get("error") or "")


def test_dispatch_bughunt_explicit_host_id_as_hunt_id_explained(bughunt_dispatch):
    out = bughunt_dispatch({"op": "list", "hunt_id": HOST_ID}, **HOST_CTX)
    data = json.loads(out)
    assert data["status"] == "error"
    err = data.get("error") or ""
    assert "Host-Session-ID" in err and "hunt_id" in err


def test_dispatch_missing_path_error_filters_context(search_dispatch):
    out = search_dispatch({"op": "search"}, **HOST_CTX)
    assert _no_host_leak(out)
    data = json.loads(out)
    assert data["status"] == "error"
    err = data.get("error") or ""
    assert "requires path" in err
    assert "got: nothing" in err


def test_dispatch_ignored_fields_exclude_context(search_dispatch, tmp_path):
    target = tmp_path / "mod.py"
    target.write_text("alpha = 1\n", encoding="utf-8")
    out = search_dispatch(
        {"op": "search", "path": str(target), "pattern": "alpha",
         "format": "json", "bogus_extra": "x"},
        **HOST_CTX,
    )
    assert _no_host_leak(out)
    data = json.loads(out)
    assert data.get("status") == "ok"
    ignored = data.get("ignored_fields") or []
    assert "bogus_extra" in ignored
    assert not set(ignored) & set(HOST_CTX)


# ─── Deferred Einzeltool-Flaeche (Default seit 0.6.176) ────────────────────


@pytest.mark.parametrize("tool", ["bug_hunt_list", "bug_hunt_history", "bug_hunt_report"])
def test_legacy_bughunt_tools_ignore_host_session(catalog, tool):
    handler = catalog[tool]["handler"]
    out = str(handler({}, **HOST_CTX))
    assert _no_host_leak(out)
    assert "ungueltige session_id" not in out
    # Es fehlt das Hunt-Argument — die Meldung verlangt es, statt die Host-ID zu laden.
    assert "hunt_id" in out or "session_id" in out


def test_legacy_bughunt_agent_session_alias_not_overwritten(catalog):
    handler = catalog["bug_hunt_list"]["handler"]
    out = str(handler({"session_id": "deadbeef-001"}, **HOST_CTX))
    assert _no_host_leak(out)
    assert "deadbeef-001" in out


def test_legacy_bughunt_explicit_host_id_explained(catalog):
    handler = catalog["bug_hunt_list"]["handler"]
    out = str(handler({"hunt_id": HOST_ID}, **HOST_CTX))
    assert "Host-Session-ID" in out
    assert "ungueltige hunt_id" in out


def test_legacy_code_tools_survive_host_context(catalog, tmp_path):
    target = tmp_path / "mod.py"
    target.write_text("def alpha():\n    return 1\n", encoding="utf-8")
    handler = catalog["code_symbols"]["handler"]
    out = str(handler({"path": str(target)}, **HOST_CTX))
    assert _no_host_leak(out)
    assert "alpha" in out


# ─── Persistenz-Validierung ────────────────────────────────────────────────


def test_persistence_explains_host_session_id():
    from code_intel.bughunt.core.persistence import session_id_validation_error

    msg = session_id_validation_error(HOST_ID)
    assert msg is not None
    assert "Host-Session-ID" in msg and "hunt_id" in msg


def test_persistence_caps_error_text():
    from code_intel.bughunt.core.persistence import session_id_validation_error

    msg = session_id_validation_error("x" * 100_000)
    assert msg is not None
    assert len(msg) < 300, len(msg)
    assert "hoechstens 64" in msg
