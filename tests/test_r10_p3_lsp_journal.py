"""R10-A11: LSP-Fehlschlag nur melden, wenn er zu dieser Anfrage gehoert.

Vorher haengte ``_with_lsp_note`` den **neuesten** Journal-Eintrag (TTL 120 s)
an jedes Fallback-Ergebnis — auch an ein sauberes "0 Treffer", das nach einem
30 s alten Timeout entstand. Der Agent las dann "retry before trusting it" auf
eine korrekte Antwort.
"""

from __future__ import annotations

import json

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


class FakeBridge:
    def __init__(self, note, expect_age=None):
        self._note = note
        self.expect_age = expect_age
        self.seen_max_age = None

    def last_failure(self, max_age: float = 0.0):
        self.seen_max_age = max_age
        if self._note is None:
            return None
        # Die echte Bridge filtert nach Alter; hier bilden wir das nach.
        age = float(self._note.get("age", 0.0))
        if max_age and age > max_age:
            return None
        return self._note


def test_old_failure_is_not_attached():
    from code_intel.lsp.tools_core import _with_lsp_note

    # R49-B-17: das Fenster ist 30 s (deckt einen 15-s-Timeout samt Nachlauf).
    # Der Vertrag "alter Fehlschlag zaehlt nicht" bleibt — 45 s ist klar drueber.
    bridge = FakeBridge({"kind": "timeout", "message": "45s ago", "age": 45.0})
    payload = json.dumps({"status": "ok", "references": [], "reference_count": 0})

    out = _with_lsp_note(payload, bridge)

    assert "lsp_error" not in json.loads(out)


def test_fresh_failure_is_attached():
    from code_intel.lsp.tools_core import _with_lsp_note

    bridge = FakeBridge({"kind": "timeout", "message": "just now", "age": 0.1})
    payload = json.dumps({"status": "ok", "references": [], "reference_count": 0})

    out = _with_lsp_note(payload, bridge)
    data = json.loads(out)

    assert data["lsp_error"]["kind"] == "timeout"
    assert data["method"] == "ast-fallback"
    assert "retry" in data["hint"]


def test_bridge_is_asked_with_a_bounded_age():
    from code_intel.lsp.tools_core import _with_lsp_note

    bridge = FakeBridge(None)
    _with_lsp_note(json.dumps({"status": "ok"}), bridge)

    assert bridge.seen_max_age, "max_age muss gesetzt sein, sonst gilt wieder die 120-s-TTL"
    assert bridge.seen_max_age <= 30


def test_no_bridge_is_a_noop():
    from code_intel.lsp.tools_core import _with_lsp_note

    payload = json.dumps({"status": "ok"})
    assert _with_lsp_note(payload, None) == payload
