"""LSP-Timeout ist ein Fehler, kein leeres Ergebnis (R8-10).

Der Nicht-strict-Pfad von ``_send_request`` gibt bei Timeout ``None`` zurueck.
Die Aufrufer machen daraus ``[]``/``None``, und der Tool-Layer meldet
"nichts gefunden". Ein haengender Language-Server sah damit aus wie sauberer
Code ohne Treffer.
"""

from __future__ import annotations

import json
import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel.lsp.bridge.server import LSPBridge  # noqa: E402
from code_intel.lsp.tools_core import _with_lsp_note  # noqa: E402


def _bridge() -> LSPBridge:
    bridge = object.__new__(LSPBridge)
    bridge._failures = __import__("collections").deque(maxlen=8)
    bridge._FAILURE_TTL = 120.0
    return bridge


class TestFailureJournal:
    def test_empty_journal_returns_none(self):
        assert _bridge().last_failure() is None

    def test_timeout_is_recorded(self):
        bridge = _bridge()
        bridge._note_failure("timeout", "textDocument/references: no response within 15.0s")
        note = bridge.last_failure()
        assert note["kind"] == "timeout"
        assert "no response" in note["message"]

    def test_latest_failure_wins(self):
        bridge = _bridge()
        bridge._note_failure("timeout", "first")
        bridge._note_failure("died", "second")
        assert bridge.last_failure()["kind"] == "died"

    def test_stale_failure_is_ignored(self):
        bridge = _bridge()
        bridge._note_failure("timeout", "alt")
        bridge._failures[-1]["at"] = time.monotonic() - 999
        assert bridge.last_failure() is None

    def test_max_age_overrides_ttl(self):
        bridge = _bridge()
        bridge._note_failure("timeout", "alt")
        bridge._failures[-1]["at"] = time.monotonic() - 30
        assert bridge.last_failure(max_age=60) is not None
        assert bridge.last_failure(max_age=5) is None


class TestFallbackCarriesTheNote:
    def test_note_is_attached_to_the_fallback_payload(self):
        bridge = _bridge()
        bridge._note_failure("timeout", "textDocument/definition: no response within 15.0s")
        payload = json.dumps({"status": "ok", "definitions": [], "method": "ast"})
        data = json.loads(_with_lsp_note(payload, bridge))
        assert data["lsp_error"]["kind"] == "timeout"
        assert data["method"] == "ast-fallback"
        assert "may be incomplete" in data["hint"]

    def test_clean_bridge_leaves_the_payload_alone(self):
        payload = json.dumps({"status": "ok", "definitions": []})
        assert _with_lsp_note(payload, _bridge()) == payload

    def test_no_bridge_is_a_no_op(self):
        payload = json.dumps({"status": "ok"})
        assert _with_lsp_note(payload, None) == payload

    def test_non_json_payload_is_returned_unchanged(self):
        bridge = _bridge()
        bridge._note_failure("timeout", "x")
        assert _with_lsp_note("kein json", bridge) == "kein json"
