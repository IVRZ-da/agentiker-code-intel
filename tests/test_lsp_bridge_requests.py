"""LSPBridge-Request-Methoden ohne Prozess: Transport, Cache und Guards gemockt.

Die ~40 ``textDocument/*``-Wrapper (``completion``, ``code_lens``, ``folding_range``,
``type_supertypes`` …) waren fast ungetestet, weil sie einen laufenden
Language-Server brauchen. Sie bestehen aber nur aus Guard → open_document →
_send_request → Normalisierung; genau das prueft dieser Block mit einer
Bridge-Instanz ohne Prozess (``__new__``).
"""

from __future__ import annotations

import pytest

from code_intel.lsp.bridge.server import LSPBridge


def bare_bridge(send_result=None, initialized: bool = True):
    """Bridge ohne Prozess: nur die Attribute, die die Wrapper anfassen."""
    bridge = LSPBridge.__new__(LSPBridge)
    bridge._response_cache = {}
    bridge._CACHE_TTL = 5.0
    bridge.sent = []

    bridge.ensure_initialized = lambda: initialized
    bridge.open_document = lambda path: None
    bridge._wait_for_document_ready = lambda: None
    bridge._cache_get = lambda *args, **kwargs: None
    bridge._cache_set = lambda *args, **kwargs: None

    def _send(method, params, timeout=None):
        bridge.sent.append((method, params, timeout))
        return send_result

    bridge._send_request = _send
    return bridge


LOCATION = {"uri": "file:///tmp/x.py", "range": {"start": {"line": 0, "character": 0},
                                                 "end": {"line": 0, "character": 5}}}


@pytest.mark.parametrize(
    "method,args,expected_method",
    [
        ("completion", ("/tmp/x.py", 1, 2), "textDocument/completion"),
        ("code_lens", ("/tmp/x.py",), "textDocument/codeLens"),
        ("folding_range", ("/tmp/x.py",), "textDocument/foldingRange"),
        ("selection_range", ("/tmp/x.py", 1, 2), "textDocument/selectionRange"),
        ("linked_editing", ("/tmp/x.py", 1, 2), "textDocument/linkedEditingRange"),
        ("prepare_rename", ("/tmp/x.py", 1, 2), "textDocument/prepareRename"),
        ("semantic_tokens_full", ("/tmp/x.py",), "textDocument/semanticTokens/full"),
        ("document_link", ("/tmp/x.py",), "textDocument/documentLink"),
        ("type_supertypes", ("/tmp/x.py", 1, 2), "textDocument/prepareTypeHierarchy"),
        ("type_subtypes", ("/tmp/x.py", 1, 2), "textDocument/prepareTypeHierarchy"),
    ],
)
def test_request_wrappers_send_expected_method(method, args, expected_method):
    bridge = bare_bridge(send_result=[LOCATION])

    getattr(bridge, method)(*args)

    assert bridge.sent, f"{method} hat keinen Request gesendet"
    assert bridge.sent[0][0] == expected_method


@pytest.mark.parametrize(
    "method,args",
    [
        ("completion", ("/tmp/x.py", 1, 2)),
        ("code_lens", ("/tmp/x.py",)),
        ("folding_range", ("/tmp/x.py",)),
        ("linked_editing", ("/tmp/x.py", 1, 2)),
        ("prepare_rename", ("/tmp/x.py", 1, 2)),
        ("semantic_tokens_full", ("/tmp/x.py",)),
        ("document_link", ("/tmp/x.py",)),
        ("type_supertypes", ("/tmp/x.py", 1, 2)),
    ],
)
def test_request_wrappers_return_none_without_server(method, args):
    bridge = bare_bridge(send_result=[LOCATION], initialized=False)

    assert getattr(bridge, method)(*args) is None
    assert not bridge.sent, "ohne Initialisierung darf nichts gesendet werden"


def test_semantic_tokens_range_builds_range_params():
    bridge = bare_bridge(send_result={"data": []})

    bridge.semantic_tokens_range("/tmp/x.py", 1, 2, 3, 4)

    _method, params, _timeout = bridge.sent[0]
    assert params["range"]["start"] == {"line": 1, "character": 2}
    assert params["range"]["end"] == {"line": 3, "character": 4}


def test_inline_value_sends_range():
    bridge = bare_bridge(send_result=[{"range": LOCATION["range"], "text": "3"}])

    bridge.inline_value("/tmp/x.py", 0, 0, 0, 4)

    assert bridge.sent[0][0] == "textDocument/inlineValue"


def test_incoming_calls_sends_prepare_then_calls():
    bridge = bare_bridge(send_result=[LOCATION])

    bridge.incoming_calls("/tmp/x.py", 1, 2)

    assert bridge.sent[0][0] in (
        "textDocument/prepareCallHierarchy",
        "callHierarchy/incomingCalls",
    )


def test_get_server_info_and_cached_diagnostics():
    bridge = bare_bridge()
    bridge.command = "fake-lsp"
    bridge.language_id = "python"
    bridge.root_uri = "file:///tmp"
    bridge._process = None  # is_alive ist eine Property ueber _process
    bridge._alive = False
    bridge._initialized = True
    bridge.workspace_folders = []
    bridge._last_activity = 0.0
    bridge._diagnostics_cache = {}

    info = bridge.get_server_info()
    assert info["command"] == "fake-lsp"
    assert info["initialized"] is True
    assert info["diagnostic_files"] == 0

    bridge._diagnostics_cache = {"/tmp/x.py": [{"message": "w"}]}
    assert bridge.get_cached_diagnostics("/tmp/x.py") == [{"message": "w"}]
    assert bridge.get_cached_diagnostics("/tmp/andere.py") is None


def test_normalize_locations_and_uri_to_path():
    assert LSPBridge._uri_to_path("file:///tmp/x.py") == "/tmp/x.py"
    assert LSPBridge._uri_to_path("/tmp/schon.py") == "/tmp/schon.py"

    normalisiert = LSPBridge._normalize_locations([LOCATION])
    assert isinstance(normalisiert, list) and normalisiert

    assert LSPBridge._normalize_locations(None) is None
