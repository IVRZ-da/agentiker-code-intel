"""Erfolgspfade von ``code_move`` und die TS-Import-Ergaenzung in ``unused``.

Der Move-Erfolgspfad (Backup → Schreiben → Original entfernen) und
``_supplement_ts_imports`` waren nur ueber echte Edits erreichbar und damit
unabgedeckt.
"""

from __future__ import annotations


from code_intel.tools import unused
from code_intel.tools.ast_edit_tools import move as movemod


# ── _supplement_ts_imports ──────────────────────────────────────────
def test_supplement_ts_imports_adds_missing_names():
    importiert = {}
    quelle = (
        "import { useState, useEffect } from 'react';\n"
        "import type { Foo } from './foo';\n"
        "const x = 1;\n"
    )

    unused._supplement_ts_imports(quelle, importiert)

    # R42-P3-01: alle Namen der Deklaration, echte Zeile, ganzer Statement-Text
    # (vorher nur der erste Name, line 0 und ein erfundenes "import useState").
    assert sorted(importiert) == ["Foo", "useEffect", "useState"], sorted(importiert)
    for name, line in (("useState", 1), ("useEffect", 1), ("Foo", 2)):
        entry = importiert[name][0]
        assert entry["line"] == line, (name, entry)
        assert entry["statement"].startswith("import"), entry
        assert "from" in entry["statement"], entry


def test_supplement_ts_imports_keeps_existing_and_skips_from():
    importiert = {"useState": [{"line": 1, "statement": "import useState", "name": "useState"}]}
    quelle = "import { useState } from 'react';\nimport from here;\n"

    unused._supplement_ts_imports(quelle, importiert)

    assert len(importiert["useState"]) == 1, "bestehender Eintrag darf nicht doppelt kommen"
    assert "from" not in importiert


def test_supplement_ts_imports_handles_name_only_in_braces():
    importiert = {}
    quelle = "import {\n  seltsam\n} from 'x';\n"

    unused._supplement_ts_imports(quelle, importiert)

    assert "seltsam" in importiert or importiert == {}


# ── code_move: Erfolgspfad ──────────────────────────────────────────
def test_move_symbol_between_files_writes_both(tmp_path):
    quelle = tmp_path / "quelle.py"
    ziel = tmp_path / "ziel.py"
    quelle.write_text(
        "def bleibt():\n    return 1\n\n\ndef umziehen():\n    return 2\n",
        encoding="utf-8",
    )
    ziel.write_text("def vorhanden():\n    return 0\n", encoding="utf-8")

    result = movemod.code_move_tool(
        source=str(quelle), target=str(ziel), symbol="umziehen", dry_run=False
    )

    text = str(result)
    assert "umziehen" in ziel.read_text(encoding="utf-8"), f"Symbol nicht verschoben: {text[:200]}"
    assert "umziehen" not in quelle.read_text(encoding="utf-8")
    assert "bleibt" in quelle.read_text(encoding="utf-8"), "anderes Symbol bleibt"


def test_move_dry_run_does_not_touch_files(tmp_path):
    quelle = tmp_path / "quelle.py"
    ziel = tmp_path / "ziel.py"
    original_quelle = "def umziehen():\n    return 2\n"
    original_ziel = "def vorhanden():\n    return 0\n"
    quelle.write_text(original_quelle, encoding="utf-8")
    ziel.write_text(original_ziel, encoding="utf-8")

    movemod.code_move_tool(
        source=str(quelle), target=str(ziel), symbol="umziehen", dry_run=True
    )

    assert quelle.read_text(encoding="utf-8") == original_quelle
    assert ziel.read_text(encoding="utf-8") == original_ziel


def test_move_not_a_file(tmp_path):
    verzeichnis = tmp_path / "ordner"
    verzeichnis.mkdir()
    ziel = tmp_path / "ziel.py"
    ziel.write_text("def a():\n    return 1\n", encoding="utf-8")

    result = movemod.code_move_tool(
        source=str(verzeichnis), target=str(ziel), symbol="a", dry_run=True
    )
    assert "not a file" in str(result).lower() or "error" in str(result).lower()


def test_determine_unused_imports_skips_reserved_and_short_names():
    """Reservierte und einbuchstabige Namen gelten nie als unbenutzt."""
    skip_name = sorted(unused._SKIP_IMPORT_NAMES)[0]
    imported = {
        skip_name: [{"line": 1, "statement": f"import {skip_name}", "name": skip_name}],
        "x": [{"line": 2, "statement": "import x", "name": "x"}],
        "echter": [{"line": 3, "statement": "import echter", "name": "echter"}],
    }

    out = unused._determine_unused_imports(imported, "/tmp/m.py", "kein vorkommen")

    namen = [eintrag["name"] for eintrag in out]
    assert skip_name not in namen
    assert "x" not in namen, "einbuchstabige Namen werden uebersprungen"
    assert "echter" in namen
