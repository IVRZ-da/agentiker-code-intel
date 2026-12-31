"""R11-02/R11-04: ``scripts/health_check.py`` darf ein gesundes Plugin nicht alarmieren.

Vorher erwartete der Registry-Check die fuenf Einzeltools
(``code_symbols``/``code_refactor``/``code_definition``/``code_references``/
``code_search``), die es seit der Namespace-Fusion nicht mehr gibt. Ergebnis war
ein dauerhaftes ``🔴 DEGRADED — 2 critical`` samt ``MISSING TOOLS``, obwohl alle
sieben Dispatcher aktiv waren. Zusaetzlich lief der Symbol-Check mit
``kind="function"`` auf ``code_tools.py`` — einem Re-Export-Hub ohne eigene
Funktionen — und wertete die korrekte Leerantwort als ``critical``.

Der Test startet das Script als eigenen Prozess: es hat Modul-Seiteneffekte und
misst die Umgebung, in der es laeuft.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PLUGIN = Path("/home/jo/.hermes/plugins/code_intel")
# R56-02: die Repo-Kopie pruefen (Live-Installation wird erst beim Release
# getauscht); CODE_INTEL_PLUGIN_DIR lenkt die Datei-Checks auf das Repo.
REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "health_check.py"

DISPATCHERS = (
    "code_search", "code_lsp", "code_graph", "code_edit",
    "code_review", "code_git", "code_meta",
)


def _run(extra_env=None):
    env = os.environ.copy()
    # conftest isoliert HERMES_HOME auf ein Temp-Home; der Health-Check prueft
    # aber die echte Live-Installation dieses Hosts -> Host-Home durchreichen.
    host_home = env.get("CODE_INTEL_TEST_HOST_HERMES_HOME")
    if host_home:
        env["HERMES_HOME"] = host_home
    env["CODE_INTEL_PLUGIN_DIR"] = str(REPO)
    env.pop("CODE_INTEL_NAMESPACES", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        timeout=180,
        env=env,
    )


def test_registry_alarmiert_nicht_mehr():
    proc = _run()
    out = proc.stdout + proc.stderr

    # Die alten Namen duerfen nirgends mehr als Erwartung auftauchen.
    assert "MISSING TOOLS" not in out, out[-2000:]
    assert "DEGRADED" not in out, out[-2000:]

    # R56-02: Default-Flaeche = 4 eager Einzeltools (nicht die 7 Dispatcher).
    assert "4/4 eager Einzeltools aktiv" in out, out[-2000:]
    for name in ("code_search", "code_symbols", "code_overview", "code_diagnostics"):
        assert name in out, out[-2000:]


def test_registry_namespace_modus_zeigt_dispatcher():
    proc = _run({"CODE_INTEL_NAMESPACES": "1"})
    out = proc.stdout + proc.stderr
    assert "MISSING TOOLS" not in out, out[-2000:]
    assert "DEGRADED" not in out, out[-2000:]
    assert "7/7 Dispatcher aktiv" in out, out[-2000:]
    for name in DISPATCHERS:
        assert name in out, out[-2000:]


def test_symbol_check_nutzt_datei_mit_funktionen():
    proc = _run()
    out = proc.stdout + proc.stderr
    assert "code_symbols: FAILED" not in out, out[-2000:]
    # Die exakte Symbolzahl haengt an der Dateigroesse von code_tools.py und
    # wurde hier frueher auf 19 festgenagelt — sie ist damit bei jeder neuen
    # Funktion rot, ohne dass der Check kaputt waere (R12: 22).
    match = re.search(r"code_symbols — (\d+) symbols", out)
    assert match, out[-2000:]
    assert int(match.group(1)) > 0
