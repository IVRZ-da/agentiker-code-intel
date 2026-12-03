"""Pool: Lebendigkeit und Shutdown nicht unter dem globalen Lock (R8-35).

``get_bridge`` und ``cleanup_stale_bridges`` riefen ``bridge.is_alive`` bzw.
``bridge.shutdown()`` innerhalb von ``self._lock``. ``is_alive`` reapt einen
toten Prozess (bis 1 s) und loest bei Idle-Timeout ``shutdown()`` aus (bis 5 s)
— solange stand jeder andere Sprach-Aufruf im Prozess.
"""

from __future__ import annotations

import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel.lsp.bridge import pool as pool_mod  # noqa: E402
from code_intel.lsp.bridge.pool import LSPManager  # noqa: E402


class _LockWatcher:
    """Merkt sich, ob das Manager-Lock beim Zugriff gehalten wurde."""

    def __init__(self, manager):
        self._manager = manager
        self.seen_under_lock = None

    def _record(self):
        self.seen_under_lock = self._manager._lock.locked()
        return self.seen_under_lock


class FakeBridge(_LockWatcher):
    def __init__(self, manager, alive=True):
        super().__init__(manager)
        self._alive = alive
        self._process = None
        self._last_used = time.monotonic()
        self.shutdown_called = 0

    @property
    def is_alive(self):
        self._record()
        return self._alive

    def shutdown(self):
        self.shutdown_called += 1
        self.seen_under_lock = self._manager._lock.locked()
        self._alive = False


def test_get_bridge_probes_liveness_without_the_lock(tmp_path, monkeypatch):
    manager = LSPManager()
    monkeypatch.setattr(pool_mod, "_find_workspace_root", lambda p: str(tmp_path))
    file_path = tmp_path / "mod.py"
    file_path.write_text("x = 1\n", "utf-8")

    bridge = FakeBridge(manager, alive=True)
    manager._bridges[("python", str(tmp_path))] = bridge

    result = manager.get_bridge("python", str(file_path))
    assert result is bridge
    assert bridge.seen_under_lock is False, "is_alive lief unter dem Manager-Lock"


def test_dead_bridge_is_dropped(tmp_path, monkeypatch):
    manager = LSPManager()
    monkeypatch.setattr(pool_mod, "_find_workspace_root", lambda p: str(tmp_path))
    file_path = tmp_path / "mod.py"
    file_path.write_text("x = 1\n", "utf-8")

    bridge = FakeBridge(manager, alive=False)
    manager._bridges[("python", str(tmp_path))] = bridge
    # Kein Server installiert -> get_bridge gibt None zurueck, aber der tote
    # Eintrag muss weg sein.
    monkeypatch.setattr(pool_mod, "_resolve_command", lambda cmd: None)
    monkeypatch.setattr(pool_mod, "_auto_install_lsp", lambda cmd, lang: False)
    manager.get_bridge("python", str(file_path))
    assert ("python", str(tmp_path)) not in manager._bridges


def test_cleanup_shuts_down_outside_the_lock():
    manager = LSPManager()
    bridge = FakeBridge(manager)
    bridge._last_used = time.monotonic() - 10_000
    manager._bridges[("python", "/tmp/x")] = bridge

    assert manager.cleanup_stale_bridges(max_age=60) == 1
    assert bridge.shutdown_called == 1
    assert bridge.seen_under_lock is False, "shutdown lief unter dem Manager-Lock"
    assert manager._bridges == {}


def test_shutdown_all_clears_before_shutting_down():
    manager = LSPManager()
    bridge = FakeBridge(manager)
    manager._bridges[("python", "/tmp/y")] = bridge

    manager.shutdown_all()
    assert manager._bridges == {}
    assert bridge.shutdown_called == 1
    assert bridge.seen_under_lock is False
