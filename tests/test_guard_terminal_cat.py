"""terminal-cat/sed-Gate (t4): Lese-Kommandos auf Source + Ticket-Pflicht fuer Bereiche.

cat/awk/nl/less waren bereits blockiert. Neu (t4): head/tail/sed -n (Zeilenbereiche)
laufen nicht mehr am Ticket-System vorbei — wie read_file(offset, limit) brauchen sie
ein Ticket (code_search/code_lsp der Session auf die Datei). Bloecke liefern die
Overview als Payload mit; Non-Source/Logs und nicht aufloesbare Pfade bleiben frei.

Hinweis: Kommandos nutzen bewusst RELATIVE Pfade (chdir tmp_path) — tmp_path enthaelt
"pytest-of-jo", und das Wort "pytest" trifft die _ALLOWED-Ausnahme des Guards.
Module werden erst im Test geladen (conftest loescht code_intel.* zwischen Tests).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _hooks():
    return importlib.import_module("code_intel.hooks")


def _policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for key in ("CODE_INTEL_GREP_GUARD", "CODE_INTEL_POLICY"):
        monkeypatch.delenv(key, raising=False)
    _policy().reset_ticket_store()
    yield
    _policy().reset_ticket_store()


@pytest.fixture
def target(tmp_path, monkeypatch):
    target = tmp_path / "mod.py"
    target.write_text("def alpha(x):\n    return x + 1\n\n\ndef beta():\n    return alpha(1)\n",
                      encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return target


def _guard(command: str, session_id: str = "t4-cat-1"):
    return _hooks().on_grep_guard(
        tool_name="terminal", args={"command": command}, session_id=session_id,
    )


class TestRangesNeedTicket:
    @pytest.mark.parametrize("pattern", [
        "head -20 mod.py",
        "tail -5 mod.py",
        "sed -n '1,20p' mod.py",
    ])
    def test_range_read_on_source_without_ticket_is_blocked(self, target, pattern):
        out = _guard(pattern)
        assert isinstance(out, dict), f"{pattern} muss blocken"
        assert out["action"] == "block"
        assert "code_search" in out["message"] or "code_overview" in out["message"]

    def test_block_carries_overview_payload(self, target):
        out = _guard("head -20 mod.py")
        assert "kein Turn noetig" in out["message"], "Overview-Payload muss mitkommen"
        assert "mod.py" in out["message"]

    def test_range_read_with_ticket_is_allowed(self, target):
        _policy().ticket_store().record("t4-cat-1", str(target))
        assert _guard("head -20 mod.py") is None
        assert _guard("sed -n '1,20p' mod.py") is None

    def test_ticket_is_bound_to_session(self, target):
        _policy().ticket_store().record("t4-cat-other", str(target))
        assert _guard("head -20 mod.py", session_id="t4-cat-1") is not None

    def test_cat_stays_blocked_even_with_ticket(self, target):
        _policy().ticket_store().record("t4-cat-1", str(target))
        out = _guard("cat mod.py")
        assert isinstance(out, dict) and out["action"] == "block"

    def test_cat_carries_payload(self, target):
        out = _guard("cat mod.py")
        assert out["action"] == "block"
        assert "kein Turn noetig" in out["message"]


class TestAllowed:
    @pytest.mark.parametrize("command", [
        "head -20 README.md",
        "sed -n '1,5p' /var/log/syslog",
        "tail -5 app.log",
        "head -20 /etc/hosts",
        "head -20 missing_module.py",
    ])
    def test_non_source_and_unresolvable_stay_allowed(self, target, command):
        assert _guard(command) is None

    def test_guard_disabled_allows_everything(self, target, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")
        assert _guard("head -20 mod.py") is None
        assert _guard("cat mod.py") is None

    def test_non_terminal_tool_is_untouched(self, target):
        assert _hooks().on_grep_guard(
            tool_name="read_file", args={"path": str(target), "offset": 1, "limit": 5},
            session_id="t4-cat-1",
        ) is None
