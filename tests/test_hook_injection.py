"""Regression: pre_llm_call liest den Host-Vertrag (F17).

Der Host ruft ``pre_llm_call`` mit ``user_message`` und ``conversation_history``
auf (``hermes_cli/hooks.py::_DEFAULT_PAYLOADS``). 0.6.40 las nur ``messages`` —
der Hook injizierte nie Kontext und meldete keinen Fehler.
"""

from __future__ import annotations

import pytest
from code_intel import hooks


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev



@pytest.fixture()
def fake_fetch(monkeypatch):
    """Ersetzt die teure Symbol-Abfrage durch eine feste Antwort."""
    calls: list[str] = []

    def _fake(ref):
        calls.append(ref)
        return f"CTX für {ref}"

    monkeypatch.setattr(hooks, "_process_file_ref", _fake)
    hooks._pre_llm_call_cache.clear()
    return calls


def test_user_message_is_used(fake_fetch):
    out = hooks.on_pre_llm_call(
        user_message="schau bitte in app/main.py rein",
        conversation_history=[{"role": "user", "content": "früher"}],
    )
    assert out and "app/main.py" in out
    assert fake_fetch == ["app/main.py"]


def test_messages_still_work(fake_fetch):
    out = hooks.on_pre_llm_call(
        messages=[{"role": "user", "content": "lies tools/base.py"}],
    )
    assert out and "tools/base.py" in out


def test_conversation_history_is_last_resort(fake_fetch):
    out = hooks.on_pre_llm_call(
        conversation_history=[{"role": "user", "content": "und jetzt bugfix in hooks.py"}],
    )
    assert out and "hooks.py" in out


def test_without_any_message_no_output(fake_fetch):
    assert hooks.on_pre_llm_call() is None
    assert fake_fetch == []


def test_non_code_message_is_ignored(fake_fetch):
    assert hooks.on_pre_llm_call(user_message="wie ist das Wetter?") is None
    assert fake_fetch == []


def test_dict_user_message(fake_fetch):
    out = hooks.on_pre_llm_call(user_message={"content": "patch in lsp/server.py"})
    assert out and "lsp/server.py" in out


# ─── Intent-Kurzhinweis (0.6.42) ────────────────────────────────────────────

def test_intent_hint_for_code_question_without_path(fake_fetch):
    out = hooks.on_pre_llm_call(user_message="wo ist die funktion resolve_tool_call?")
    assert out and '"name":"code_search"' in out
    assert fake_fetch == []  # kein Dateipfad -> kein Symbol-Fetch


def test_intent_hint_for_py_extension(fake_fetch):
    """0.6.70: Der Hinweis kommt JETZT AUCH mit Dateipfad.

    Vorher brach er genau dann ab (11 Injektionen in 30 Tagen); "analysiere
    src/x.ts" ist aber der haeufigste Code-Auftrag. Der Pfad steht jetzt im
    fertigen Aufruf, zusaetzlich liefert der Hook Symbolkontext.
    """
    out = hooks.on_pre_llm_call(user_message="wird tools/symbols.py irgendwo benutzt?")
    assert out and "tools/symbols.py" in out
    assert '"name":"code_search"' in out


def test_no_intent_hint_for_smalltalk(fake_fetch):
    assert hooks.on_pre_llm_call(user_message="danke, passt so") is None


def test_no_intent_hint_for_subagents(fake_fetch):
    out = hooks.on_pre_llm_call(
        user_message="wo ist die funktion x?", parent_session_id="sess-1"
    )
    # Subagenten bekommen die (laengere) Subagent-Steering, aber nicht den
    # Kurzhinweis des Haupt-Agenten.
    assert out and "## Code Intelligence" in out
    assert "## code_intel (Code-Frage)" not in out


def test_intent_hint_is_short(fake_fetch):
    """Der Hinweis landet in JEDEM Code-Turn im Prompt.

    Grenze 2800 statt 1250 (0.6.146): +code_meta-Bridge-Block (mit path) und die
    Op-Zeile aller sieben Dispatcher (ohne help/batch). Gemessen: 2152 ohne
    Pfad, 2408 mit absolutem Pfad, 2748 worst case (absoluter Pfad im Git-Repo
    + ops_hint aus _intent_ops_hinweis). Kostet ~540-690 Tokens nur in Turns mit
    Code-Intent und kauft die Op-Oekonomie (70 Ops, ~20 genutzt) plus den
    achten kopierfertigen Block — gegen 4.878 Tok/Request fuer alle eager.
    """
    out = hooks.on_pre_llm_call(user_message="wie ist die struktur diesen codebasis?")
    assert out and len(out) < 3000
    combined = hooks._build_intent_hint(
        [__file__], hooks._intent_ops_hinweis("umbenennen referenzen impact review blame")
    )
    assert len(combined) < 3000  # +14 bughunt-Ops (0.6.154)


def test_code_keywords_cover_german(fake_fetch):
    assert hooks._has_code_keywords("wo ist die Funktion?")
    assert hooks._has_code_keywords("diese Datei prüfen")
    assert hooks._has_code_keywords("bitte umbenennen")
    assert not hooks._has_code_keywords("wie ist das Wetter?")


# ── t14: pre_llm_call-Projektzeile (Setting project_context_line) ─────────────


def _bridge_project(monkeypatch, name, slug, path):
    import importlib

    bridge = importlib.import_module("code_intel.projects_bridge")
    monkeypatch.setattr(bridge, "active_project", lambda: {"name": name, "slug": slug})
    monkeypatch.setattr(bridge, "active_project_path", lambda: path)


def test_project_context_line_default_aus(monkeypatch):
    monkeypatch.delenv("CODE_INTEL_PROJECT_CONTEXT_LINE", raising=False)
    _bridge_project(monkeypatch, "Meins", "meins", "/tmp/meins")
    assert hooks._project_context_line({}) is None


def test_project_context_line_an(monkeypatch):
    import importlib

    monkeypatch.setenv("CODE_INTEL_PROJECT_CONTEXT_LINE", "1")
    _bridge_project(monkeypatch, "Meins", "meins", "/tmp/meins")
    status = importlib.import_module("code_intel.projects_status")
    monkeypatch.setattr(status, "_index_info", lambda path: {
        "bytes": 1_500_000, "symidx": {"entries": 42},
    })
    line = hooks._project_context_line({})
    assert line == (
        "[code_intel] Projekt: Meins (meins) · Ordner: /tmp/meins"
        " · Index: 1.5 MB, 42 Symbole"
    )


def test_project_context_line_ohne_index(monkeypatch):
    import importlib

    monkeypatch.setenv("CODE_INTEL_PROJECT_CONTEXT_LINE", "1")
    _bridge_project(monkeypatch, "Meins", "meins", "/tmp/meins")
    status = importlib.import_module("code_intel.projects_status")
    monkeypatch.setattr(status, "_index_info", lambda path: {"bytes": 0, "symidx": {"entries": None}})
    assert hooks._project_context_line({}) == (
        "[code_intel] Projekt: Meins (meins) · Ordner: /tmp/meins · Index: fehlt"
    )


def test_project_context_line_nicht_in_subagenten(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_PROJECT_CONTEXT_LINE", "1")
    _bridge_project(monkeypatch, "Meins", "meins", "/tmp/meins")
    assert hooks._project_context_line({"parent_session_id": "local-x"}) is None


def test_project_context_line_bridge_fehlt(monkeypatch):
    import importlib

    monkeypatch.setenv("CODE_INTEL_PROJECT_CONTEXT_LINE", "1")
    bridge = importlib.import_module("code_intel.projects_bridge")

    def boom():
        raise RuntimeError("kaputt")

    monkeypatch.setattr(bridge, "active_project", boom)
    assert hooks._project_context_line({}) is None


def test_project_context_line_in_pre_llm_call(fake_fetch, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_PROJECT_CONTEXT_LINE", "1")
    _bridge_project(monkeypatch, "Meins", "meins", "/tmp/meins")
    out = hooks.on_pre_llm_call(user_message="was macht app/main.py?")
    assert out and "[code_intel] Projekt: Meins (meins)" in out
