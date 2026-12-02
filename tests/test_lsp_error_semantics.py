"""Fehler-Semantik der LSP-Bridge (Runde-6-Befunde fdec5d73, 97d1e7f7).

Vorher gaben drei verschiedene Fehlerfälle alle ``None`` zurück:

- Timeout (Server hängt)
- Prozess-Tod (SIGKILL, Absturz)
- JSON-RPC-``error`` (Server lebt, lehnt die Anfrage ab)

Folge: Ein Serverfehler sah aus wie „nichts gefunden" und löste still den
AST-Fallback aus. Und ``_send_heartbeat`` konnte nie fehlschlagen, weil sein
``except``-Zweig durch das ``None`` unerreichbar war.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from code_intel.lsp_bridge import LSPBridge
from code_intel.lsp.bridge.server import (
    LspRequestError,
    LspRpcError,
    LspServerDied,
    LspTimeout,
)


def _bridge() -> LSPBridge:
    bridge = LSPBridge(command="", args=[], root_uri="/tmp", language_id="python")
    bridge._alive = True
    bridge._initialized = True
    bridge._process = MagicMock()
    bridge._process.poll.return_value = None
    bridge._process.returncode = 1
    bridge._write_message = lambda msg: None  # nichts geht auf die Pipe
    return bridge


def _answer_with(bridge: LSPBridge, response: dict) -> None:
    """Antwortet synchron, sobald ein Request rausgeht."""

    def _write(msg):
        bridge._dispatch({"jsonrpc": "2.0", "id": msg["id"], **response})

    bridge._write_message = _write


# =============================================================================
# _dispatch trennt Ergebnis und Fehler
# =============================================================================


def test_dispatch_stores_error_separately():
    bridge = _bridge()
    bridge._dispatch({
        "jsonrpc": "2.0",
        "id": 7,
        "error": {"code": -32601, "message": "Method not found"},
    })
    assert bridge._errors[7]["code"] == -32601
    assert 7 not in bridge._responses


def test_dispatch_keeps_result_without_error():
    bridge = _bridge()
    bridge._dispatch({"jsonrpc": "2.0", "id": 8, "result": [1, 2]})
    assert bridge._responses[8] == [1, 2]
    assert 8 not in bridge._errors


# =============================================================================
# strict=True unterscheidet die drei Fälle
# =============================================================================


def test_strict_raises_rpc_error_with_code():
    bridge = _bridge()
    _answer_with(bridge, {"error": {"code": -32602, "message": "Invalid params"}})

    with pytest.raises(LspRpcError) as excinfo:
        bridge._send_request("textDocument/hover", {}, timeout=1, strict=True)

    assert excinfo.value.code == -32602
    assert excinfo.value.method == "textDocument/hover"
    assert "Invalid params" in str(excinfo.value)


def test_strict_raises_timeout_when_process_still_alive():
    bridge = _bridge()
    with pytest.raises(LspTimeout):
        bridge._send_request("textDocument/hover", {}, timeout=0.05, strict=True)


def test_strict_raises_server_died_when_process_is_gone():
    bridge = _bridge()
    bridge._process.poll.return_value = -9  # SIGKILL
    bridge._process.returncode = -9

    with pytest.raises(LspServerDied) as excinfo:
        bridge._send_request("textDocument/hover", {}, timeout=0.05, strict=True)

    assert "-9" in str(excinfo.value)


def test_lsp_server_died_is_a_request_error():
    """Beide sind Unterklassen, damit Aufrufer grob filtern können."""
    assert issubclass(LspServerDied, LspRequestError)
    assert issubclass(LspTimeout, LspRequestError)
    assert issubclass(LspRpcError, LspRequestError)


# =============================================================================
# Rückwärtskompatibilität: ohne strict bleibt es bei None
# =============================================================================


def test_default_mode_still_returns_none():
    bridge = _bridge()
    _answer_with(bridge, {"error": {"code": -32601, "message": "Method not found"}})
    assert bridge._send_request("textDocument/hover", {}, timeout=1) is None


def test_default_mode_timeout_returns_none():
    bridge = _bridge()
    assert bridge._send_request("textDocument/hover", {}, timeout=0.05) is None


def test_successful_response_is_returned():
    bridge = _bridge()
    _answer_with(bridge, {"result": {"contents": "hello"}})
    assert bridge._send_request("textDocument/hover", {}, timeout=1) == {"contents": "hello"}


# =============================================================================
# Heartbeat — der tote except-Zweig lebt wieder
# =============================================================================


def test_heartbeat_reports_dead_when_process_exited():
    """R12-05: Der Heartbeat fragt den Prozessstatus, nicht den Server per RPC.

    Frueher war der Ping ``textDocument/documentLink`` mit leerer URI. pylsp
    kennt die Methode nicht (-32601) und schrieb pro Heartbeat einen Traceback
    ins LSP-stderr; R11-09 hatte nur das Plugin-Log auf debug gestellt.
    """
    bridge = _bridge()
    bridge._process = MagicMock()
    bridge._process.poll.return_value = -9
    bridge._process.returncode = -9
    bridge._send_request = MagicMock()

    assert bridge._send_heartbeat() is False
    assert bridge._alive is False
    assert bridge._initialized is False
    bridge._send_request.assert_not_called()


def test_heartbeat_is_alive_while_the_process_runs():
    bridge = _bridge()
    bridge._process = MagicMock()
    bridge._process.poll.return_value = None
    bridge._send_request = MagicMock()

    assert bridge._send_heartbeat() is True
    assert bridge._alive is True
    bridge._send_request.assert_not_called()


def test_heartbeat_sends_no_rpc_at_all():
    """Kein standardisierter LSP-Ping existiert — jeder RPC erzeugt Log-Rauschen."""
    bridge = _bridge()
    bridge._process = MagicMock()
    bridge._process.poll.return_value = None
    bridge._send_request = MagicMock(side_effect=AssertionError("kein RPC erwartet"))

    assert bridge._send_heartbeat() is True


def test_heartbeat_returns_true_on_success():
    bridge = _bridge()
    bridge._process = MagicMock()
    bridge._process.poll.return_value = None
    bridge._send_request = MagicMock(return_value=[])
    assert bridge._send_heartbeat() is True
    assert bridge._alive is True


def test_heartbeat_short_circuits_when_not_alive():
    bridge = _bridge()
    bridge._alive = False
    bridge._send_request = MagicMock()
    assert bridge._send_heartbeat() is False
    bridge._send_request.assert_not_called()
