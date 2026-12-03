"""Regression: pre_llm_call liest den Host-Vertrag (F17).

Der Host ruft ``pre_llm_call`` mit ``user_message`` und ``conversation_history``
auf (``hermes_cli/hooks.py::_DEFAULT_PAYLOADS``). 0.6.40 las nur ``messages`` —
der Hook injizierte nie Kontext und meldete keinen Fehler.
"""

from __future__ import annotations

import pytest

from code_intel import hooks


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
    assert out and 'code_search op="overview"' in out
    assert fake_fetch == []  # kein Dateipfad -> kein Symbol-Fetch


def test_intent_hint_for_py_extension(fake_fetch):
    """0.6.70: Der Hinweis kommt JETZT AUCH mit Dateipfad.

    Vorher brach er genau dann ab (11 Injektionen in 30 Tagen); "analysiere
    src/x.ts" ist aber der haeufigste Code-Auftrag. Der Pfad steht jetzt im
    fertigen Aufruf, zusaetzlich liefert der Hook Symbolkontext.
    """
    out = hooks.on_pre_llm_call(user_message="wird tools/symbols.py irgendwo benutzt?")
    assert out and "tools/symbols.py" in out
    assert 'code_search op="overview"' in out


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

    Grenze 900 statt 800 seit 0.6.75: sechs kopierfertige Bridge-Bloecke statt
    einem (gemessen 847 Zeichen mit Pfad, 819 ohne). Jeder Block spart dem
    Modell tool_search + tool_describe, also zwei Turns — die ~47 Zeichen mehr
    sind der guenstigere Handel.
    """
    out = hooks.on_pre_llm_call(user_message="wie ist die struktur diesen codebasis?")
    assert out and len(out) < 900


def test_code_keywords_cover_german(fake_fetch):
    assert hooks._has_code_keywords("wo ist die Funktion?")
    assert hooks._has_code_keywords("diese Datei prüfen")
    assert hooks._has_code_keywords("bitte umbenennen")
    assert not hooks._has_code_keywords("wie ist das Wetter?")
