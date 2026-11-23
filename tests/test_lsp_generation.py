"""Reader-Generationen und Lifecycle (Runde-6-Befunde 3e578d4e, Pool-No-op).

Zwei Fehler, die nur unter Last sichtbar werden:

1. Das ``finally`` des Reader-Threads setzte ``_alive = False`` und rief
   ``_reap_process()`` ohne Argument. Starb der Reader der alten Instanz,
   nachdem ein neuer Server gestartet war, tötete er **den neuen Prozess**
   und markierte die frische Bridge als tot.
2. ``cleanup_stale_bridges`` las ``_last_used`` (nie geschrieben → 0.0) und
   fiel auf ``_start_time`` zurück, das es nicht gibt. ``age`` war immer 0,
   keine Bridge wurde je aufgeräumt.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock

from code_intel.lsp_bridge import LSPBridge
from code_intel.lsp.bridge.pool import LSPManager


def _bridge() -> LSPBridge:
    bridge = LSPBridge(command="", args=[], root_uri="/tmp", language_id="python")
    bridge._alive = True
    return bridge


def _proc(returns: int | None = None) -> MagicMock:
    proc = MagicMock()
    proc.poll.return_value = returns
    proc.returncode = returns
    proc.stdout = None
    return proc


# =============================================================================
# Alter Reader darf die neue Instanz nicht abräumen
# =============================================================================


def test_stale_reader_does_not_mark_server_dead():
    bridge = _bridge()
    bridge._generation = 2
    bridge._process = None

    bridge._read_loop(1)  # Reader der Vorgängergeneration

    assert bridge._alive is True


def test_current_reader_marks_server_dead():
    bridge = _bridge()
    bridge._generation = 2
    bridge._process = None

    bridge._read_loop(2)

    assert bridge._alive is False


def test_stale_reader_leaves_pending_waiters_alone():
    bridge = _bridge()
    bridge._generation = 2
    bridge._process = None
    waiter = MagicMock()
    bridge._pending[1] = waiter

    bridge._read_loop(1)

    waiter.set.assert_not_called()


# =============================================================================
# _reap_process räumt nur den übergebenen Prozess ab
# =============================================================================


def test_reap_process_kills_only_the_given_process():
    bridge = _bridge()
    old, new = _proc(), _proc()
    bridge._process = new

    bridge._reap_process(old)

    old.terminate.assert_called_once()
    new.terminate.assert_not_called()
    assert bridge._process is new


def test_reap_process_without_argument_takes_the_current_one():
    bridge = _bridge()
    proc = _proc()
    bridge._process = proc

    bridge._reap_process()

    proc.terminate.assert_called_once()
    assert bridge._process is None


def test_reap_process_ignores_already_dead_process():
    bridge = _bridge()
    proc = _proc(returns=0)  # poll() != None → schon tot
    bridge._process = proc

    bridge._reap_process()

    proc.terminate.assert_not_called()


# =============================================================================
# shutdown räumt auch auf, wenn _alive schon False ist
# =============================================================================


def test_shutdown_reaps_process_even_when_marked_dead():
    bridge = _bridge()
    bridge._alive = False
    bridge._initialized = False
    proc = _proc()
    bridge._process = proc

    bridge.shutdown()

    proc.terminate.assert_called_once()
    assert bridge._process is None


def test_shutdown_is_idempotent():
    bridge = _bridge()
    bridge._alive = False
    bridge._process = None
    bridge.shutdown()
    bridge.shutdown()  # darf nicht werfen


# =============================================================================
# cleanup_stale_bridges benutzt _last_used
# =============================================================================


def _manager_with(bridge: MagicMock, key: str = "python:/tmp") -> LSPManager:
    manager = LSPManager()
    manager._bridges[key] = bridge
    return manager


def test_cleanup_ignores_recently_used_bridge():
    bridge = MagicMock()
    bridge._last_used = time.monotonic()
    bridge._alive = False
    bridge._process = None
    manager = _manager_with(bridge)

    assert manager.cleanup_stale_bridges(max_age=60) == 0
    assert "python:/tmp" in manager._bridges


def test_cleanup_removes_bridge_idle_beyond_max_age():
    bridge = MagicMock()
    bridge._last_used = time.monotonic() - 600
    bridge._alive = False
    bridge._process = None
    manager = _manager_with(bridge)

    assert manager.cleanup_stale_bridges(max_age=60) == 1
    assert "python:/tmp" not in manager._bridges


def test_cleanup_skips_never_used_bridge():
    """Frisch erzeugte Bridge: kein Nutzungszeitpunkt, also nicht aufräumen."""
    bridge = MagicMock()
    bridge._last_used = 0.0
    bridge._last_activity = 0.0
    manager = _manager_with(bridge)

    assert manager.cleanup_stale_bridges(max_age=1) == 0


def test_write_updates_last_used():
    """Der Zeitstempel muss geschrieben werden — sonst ist die Prüfung blind."""
    bridge = _bridge()
    bridge._process = _proc()
    bridge._process.stdin = MagicMock()
    bridge._write_queue = MagicMock()

    before = bridge._last_used
    assert before == 0.0
    bridge._write_message({"jsonrpc": "2.0", "method": "x"})

    assert bridge._last_used > 0.0
