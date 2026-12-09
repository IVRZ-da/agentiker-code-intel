"""R40-01: Der Health-Check darf keine fremden Language-Server beenden.

Vorher rief ``scripts/health_check.py`` ein globales Aufraeumen per
Prozessnamens-Muster (``pkill -f "[p]ylsp"``) auf. Im xdist-Testlauf beendete
das die LSP-Server fremder Worker (die Suite kippte mit ``rc=-15``), im Betrieb
die Bridges anderer Sessions. Aufgeraeumt werden darf ausschliesslich, was der
Health-Check selbst gestartet hat.
"""

from __future__ import annotations

import subprocess
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "health_check.py"


def test_kein_globales_prozess_kill_mehr():
    """Kein Kill nach Namensmuster — der trifft fremde Worker und Sessions."""
    src = SCRIPT.read_text("utf-8")
    assert '["pkill"' not in src, (
        "health_check.py darf keine Prozesse nach Namensmuster beenden"
    )
    assert "start_new_session=True" in src
    assert "os.killpg(" in src


def _load_health_check():
    loader = SourceFileLoader("_r40_health_check", str(SCRIPT))
    spec = spec_from_loader(loader.name, loader)
    assert spec is not None
    module = module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_kill_process_group_trifft_nur_das_eigene_kind():
    hc = _load_health_check()
    foreign = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        hc._kill_process_group(child)
        assert child.poll() is not None, "eigenes Kind muss beendet sein"
        assert foreign.poll() is None, "fremder Prozess darf nicht sterben"
    finally:
        foreign.kill()
        foreign.wait(timeout=10)
