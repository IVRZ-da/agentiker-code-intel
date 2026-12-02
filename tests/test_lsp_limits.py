"""Resource-Limits der LSP-Kindprozesse.

Runde-6-Befunde:
- 5d3919c5: ``RLIMIT_CPU = (60, 60)`` setzte Soft- und Hard-Limit gleich. Der
  Kernel prüft dann das Hard-Limit zuerst und schickt **SIGKILL** — kein
  SIGXCPU, keine Chance zum Aufräumen. Der Aufrufer sah nur einen Timeout.
- 2fc91a53: ``RLIMIT_AS = 4 GB`` verhinderte den JVM-Start (jdtls) und
  widersprach ``maxTsServerMemory=8192``.

Die Signal-Semantik wird hier mit echten Subprozessen belegt, nicht behauptet.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from code_intel.lsp.bridge import server as srv

PLUGIN_PARENT = str(Path(__file__).resolve().parents[1].parent)

# Busy-Loop, der garantiert CPU-Zeit verbraucht, bis das Limit greift.
_BUSY = """
import resource, sys
soft, hard = int(sys.argv[1]), int(sys.argv[2])
resource.setrlimit(resource.RLIMIT_CPU, (soft, hard))
x = 0
while True:
    x += 1
"""

_APPLY = """
import json, resource, sys
sys.path.insert(0, sys.argv[1])
# Der Subprozess erbt die rlimits vom pytest-Prozess. Senkt ein anderer Test im
# selben xdist-Worker das Hard-Limit, kann setrlimit nicht mehr erhoehen und
# _apply_child_limits() bleibt still unter den Zielwerten — der Test war dann rot,
# obwohl die Funktion korrekt ist. Deshalb hier best effort zuruecksetzen: geprueft
# wird die Funktion, nicht der Zustand des Parents.
for _lim in (resource.RLIMIT_CPU, resource.RLIMIT_AS):
    try:
        resource.setrlimit(_lim, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    except (ValueError, OSError):
        pass
from code_intel.lsp.bridge.server import _apply_child_limits
_apply_child_limits()
print(json.dumps({
    "cpu": list(resource.getrlimit(resource.RLIMIT_CPU)),
    "as": list(resource.getrlimit(resource.RLIMIT_AS)),
}))
"""


def _run(code: str, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": PLUGIN_PARENT}
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        capture_output=True, text=True, timeout=timeout, env=env,
    )


# =============================================================================
# Konfiguration
# =============================================================================


def test_soft_limit_is_lower_than_hard_limit():
    assert srv.LSP_RLIMIT_CPU_SOFT < srv.LSP_RLIMIT_CPU_HARD


def test_cpu_limit_is_no_longer_sixty_seconds():
    """60 s kumulierte CPU-Zeit reichen für pyright/gopls auf mittleren
    Projekten nicht und töteten den Server mitten in der Indexierung."""
    assert srv.LSP_RLIMIT_CPU_SOFT >= 120
    assert srv.LSP_RLIMIT_CPU_HARD >= 300


def test_address_space_allows_a_jvm():
    """jdtls reserviert Heap + Metaspace + Code-Cache + Thread-Stacks; mit
    4 GB scheiterte schon ``java -version`` unter dem Limit."""
    assert srv.LSP_RLIMIT_AS_BYTES >= 8 * 1024**3


def test_ts_server_memory_fits_into_the_address_space():
    """maxTsServerMemory=8192 verlangt 8 GiB Heap — das Limit muss größer sein."""
    assert srv.LSP_RLIMIT_AS_BYTES > 8192 * 1024 * 1024


# =============================================================================
# Der Kindprozess bekommt genau diese Werte
# =============================================================================


def test_apply_child_limits_sets_both_limits():
    result = _run(_APPLY, PLUGIN_PARENT)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["cpu"] == [srv.LSP_RLIMIT_CPU_SOFT, srv.LSP_RLIMIT_CPU_HARD]
    assert data["as"] == [srv.LSP_RLIMIT_AS_BYTES, srv.LSP_RLIMIT_AS_BYTES]


# =============================================================================
# Signal-Semantik: warum soft < hard
# =============================================================================


def test_equal_soft_and_hard_is_killed_with_sigkill():
    """Belegt den alten Fehler: (1,1) endet mit -9 (SIGKILL)."""
    result = _run(_BUSY, "1", "1")
    assert result.returncode == -9, result


def test_soft_below_hard_gets_sigxcpu_first():
    """Mit (1,5) kommt SIGXCPU (-24), also die aufräumbare Variante."""
    result = _run(_BUSY, "1", "5")
    assert result.returncode == -24, result


def test_configured_pair_uses_the_recoverable_variant():
    """Die ausgelieferte Konfiguration muss soft < hard sein — sonst würde
    der Kernel wie im Befund sofort SIGKILL schicken."""
    assert srv.LSP_RLIMIT_CPU_SOFT != srv.LSP_RLIMIT_CPU_HARD
    assert srv.LSP_RLIMIT_CPU_SOFT < srv.LSP_RLIMIT_CPU_HARD
