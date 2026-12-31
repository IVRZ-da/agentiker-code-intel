"""t5: read_file-Zeilenbereiche auf Source werden durchgelassen (Policy).

Botschaft der Policy sagt 'read_file(offset=1, limit=120) erlaubt', blockte
Bereichsabrufe aber ohne Ticket (77 Blocks/30d). Jetzt: nur Ganzdatei-Dumps
(ohne offset/limit) werden durch overview ersetzt.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture
def policy():
    mod = _policy()
    mod.reset_ticket_store()
    yield mod
    mod.reset_ticket_store()


def _make_py(tmp_path: Path, name: str = "mod.py") -> Path:
    target = tmp_path / name
    target.write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    return target


@pytest.mark.parametrize(
    "args",
    [
        {"offset": 1, "limit": 120},
        # R56-15: `{"offset": 10}` allein ist kein Fenster (Default-Seite 2000).
        {"limit": 40},
        {"offset": 5, "limit": 20},
    ],
)
def test_decide_read_range_passthrough_without_ticket(policy, args):
    assert policy.decide_read("src/app.py", {"path": "src/app.py", **args}, has_ticket=False) == "passthrough"


@pytest.mark.parametrize("args", [{}, {"path": "src/app.py"}, None])
def test_decide_read_full_file_is_overview(policy, args):
    assert policy.decide_read("src/app.py", args, has_ticket=False) == "overview"
    assert policy.decide_read("src/app.py", args, has_ticket=True) == "overview"


def test_decide_read_non_source_range_still_passthrough(policy):
    assert policy.decide_read("README.md", {"offset": 1, "limit": 20}, has_ticket=False) == "passthrough"


def test_middleware_range_read_passes_without_ticket(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target), "offset": 1, "limit": 120},
        next_call=lambda a: calls.append(a) or "DATEI-INHALT",
        session_id="t5",
    )

    assert result == "DATEI-INHALT"
    assert len(calls) == 1


def test_middleware_full_read_still_replaced(policy, tmp_path):
    target = _make_py(tmp_path)
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=lambda a: calls.append(a) or "DATEI-INHALT",
        session_id="t5",
    )

    assert calls == []
    assert ("code_search" in result or "code_overview" in result) and "code_intel" in result
    assert "DATEI-INHALT" not in result


def test_middleware_full_read_with_ticket_still_replaced(policy, tmp_path):
    target = _make_py(tmp_path)
    policy.ticket_store().record("t5", str(target))
    calls: list = []

    result = policy.on_tool_execution(
        tool_name="read_file",
        args={"path": str(target)},
        next_call=lambda a: calls.append(a) or "DATEI-INHALT",
        session_id="t5",
    )

    assert calls == []
    assert "code_search" in result or "code_overview" in result
