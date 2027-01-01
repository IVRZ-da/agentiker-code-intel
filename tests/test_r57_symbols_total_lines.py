"""R57-08: total_lines zaehlt CR-only-Zeilenenden (alte Mac-Dateien).

Vorher zaehlte ``_count_lines`` nur ``\n`` — eine 6-zeilige CR-only-Datei
meldete ``total_lines: 1``.
"""

from __future__ import annotations

from code_intel.tools import symbols as legacy_symbols
from code_intel.tools import symbols_extractor

CR_ONLY = b"a = 1\rb = 2\rc = 3\rd = 4\re = 5\rf = 6"


def test_count_lines_universelle_newlines():
    assert symbols_extractor._count_lines(b"") == 0
    assert symbols_extractor._count_lines(b"a\rb\rc") == 3
    assert symbols_extractor._count_lines(b"a\rb\rc\r") == 4
    assert symbols_extractor._count_lines(b"a\nb\nc") == 3
    assert symbols_extractor._count_lines(b"a\r\nb\r\nc") == 3
    assert symbols_extractor._count_lines(b"a\r\nb\rc\nd") == 4


def test_symbols_extractor_cr_only_total_lines(tmp_path):
    f = tmp_path / "mac.py"
    f.write_bytes(CR_ONLY)
    _syms, total, _skip = symbols_extractor._symbols_extract_single(
        f, "python", None, None, False,
    )
    assert total == 6, total


def test_symbols_legacy_cr_only_total_lines(tmp_path):
    f = tmp_path / "mac2.py"
    f.write_bytes(CR_ONLY)
    _syms, total = legacy_symbols._symbols_extract_single(
        f, "python", None, None, False,
    )
    assert total == 6, total
    # Zweiter Aufruf trifft den _SYMBOL_CACHE-Zweig (Z. 331) — Review t9: ohne
    # ihn blieb die geaenderte Cache-Hit-Zeile unausgefuehrt.
    _syms2, total2 = legacy_symbols._symbols_extract_single(
        f, "python", None, None, False,
    )
    assert total2 == 6, total2
    assert legacy_symbols._count_lines is symbols_extractor._count_lines
