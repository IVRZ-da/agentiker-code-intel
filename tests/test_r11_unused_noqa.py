"""R11-03: ``unused_finder`` respektiert ``# noqa: F401``.

Ruff und Flake8 werten ``# noqa: F401`` als "bewusst behalten" — typisch fuer
Re-Export-Hubs wie ``code_tools.py``, das ~30 Bloecke der Form
``from .tools.x import (...)  # noqa: E402, F401`` enthaelt. Vorher meldete der
Lauf dort 159 unbenutzte Importe fuer eine Datei mit 19 Symbolen; das Op war
durch Rauschen unbrauchbar.

Wichtig: ``# noqa: E402`` unterdrueckt F401 NICHT. Der Test haelt beide Faelle
auseinander, damit die Pruefung nicht zu breit wird.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = "/home/jo/.hermes/plugins/code_intel"

SOURCE = (
    "import os\n"                       # unbenutzt, kein noqa       -> Befund
    "import sys  # noqa: F401\n"        # unbenutzt, F401 unterdrueckt
    "import json  # noqa\n"             # blankes noqa               -> unterdrueckt
    "import re  # noqa: E402\n"         # nur E402, F401 bleibt      -> Befund
    "from pathlib import Path  # noqa: E402, F401\n"
    "from typing import (\n"
    "    Any,  # noqa: F401\n"           # mehrzeiliger Block
    ")\n"
    "\n"
    "def f():\n"
    "    return 1\n"
)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def _unused_names(dispatch, path):
    data = json.loads(
        dispatch["code_review"]({"op": "unused_finder", "path": str(path), "kinds": ["imports"]})
    )
    return sorted(u["name"] for entry in data.get("files", []) for u in entry.get("unused", []))


def test_noqa_f401_wird_respektiert_e402_nicht(dispatch, tmp_path):
    path = tmp_path / "x.py"
    path.write_text(SOURCE, encoding="utf-8")

    # os: kein noqa. re: nur E402, das deckt F401 nicht ab.
    assert _unused_names(dispatch, path) == ["os", "re"]


def test_re_export_hub_meldet_kein_rauschen(dispatch):
    """Ohne Fix: 159 Treffer in code_tools.py."""
    names = _unused_names(dispatch, PLUGIN + "/code_tools.py")
    assert names == [], names


def test_ein_echter_unbenutzter_import_bleibt_sichtbar(dispatch, tmp_path):
    """Die Unterdrueckung darf nicht zu breit werden."""
    path = tmp_path / "y.py"
    path.write_text("import hashlib\n\n\ndef g():\n    return 2\n", encoding="utf-8")
    assert _unused_names(dispatch, path) == ["hashlib"]
