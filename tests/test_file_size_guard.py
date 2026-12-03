"""Grosse Dateien werden nicht gelesen (R8-13).

``tools/symbols.py`` und ``tools/complexity.py`` riefen ``read_bytes()`` ohne
Deckel — eine 300-MB-Datei landete komplett im Speicher, waehrend der
Symbol-Extraktor im Nachbarmodul laengst ``is_too_large`` prueft.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel.tools import complexity as complexity_mod  # noqa: E402
from code_intel.tools import symbols as symbols_mod  # noqa: E402


@pytest.fixture
def big_file(tmp_path):
    f = tmp_path / "big.py"
    f.write_text("x = 1\n", "utf-8")
    return f


def test_symbols_skip_oversized_files(big_file, monkeypatch):
    monkeypatch.setattr(symbols_mod, "is_too_large", lambda p: True)
    symbols, total_lines = symbols_mod._symbols_extract_single(
        big_file, "python", None, None, False
    )
    assert symbols == []
    assert total_lines == 0


def test_complexity_skips_oversized_files(big_file, monkeypatch):
    # complexity importiert den Deckel lokal pro Aufruf -> im Quellmodul patchen
    import code_intel._limits as limits

    monkeypatch.setattr(limits, "is_too_large", lambda p: True)
    data = json.loads(complexity_mod.code_complexity_tool(str(big_file)))
    assert data["status"] == "error"
    assert "exceeds" in data["error"]


def test_small_file_still_works(big_file):
    symbols, total_lines = symbols_mod._symbols_extract_single(
        big_file, "python", None, None, False
    )
    assert total_lines == 2
