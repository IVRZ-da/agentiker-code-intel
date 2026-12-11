"""Regressionstests Fixwelle 2 aus Bughunt-Runde 44 (0.6.120).

Thema R44-07: die AST-Gegenprobe zum Rename zaehlte Modulnamen und
String-Literale als Referenzen. Gemessen in R44: vier falsche ``missing_files``
(``import pkg.alpha as a``, ``from pkg.alpha import other``,
``pkg.alpha.f()``, ``LABEL = "alpha"``) — der Rename brach mit „does not cover
every file" ab, obwohl alle Vorkommen gedeckt waren.
Bericht: ``references/bughunt-runde44.md`` (R44-B2).
"""

import pytest

from code_intel.lsp.tools_handler import _module_only_reference

NAME = "alpha"

MODUL_ONLY = [
    "from alpha import Service",
    "from alpha import Service, other",
    "from pkg.alpha import Service",
    "from pkg.alpha import other_thing",
    "from .alpha import x",
    "import alpha",
    "import alpha as a",
    "import pkg.alpha",
    "import pkg.alpha as a",
    "import x, alpha",
    'LABEL = "alpha"',
    "value = 'alpha'",
    "pkg.alpha.other_thing()",
    'msg = "use pkg.alpha"',
]

REAL_REFERENCE = [
    "from alpha import alpha",
    "from alpha import Service as alpha",
    "x = alpha",
    "alpha.foo()",
    "return alpha + 1",
    "def f(alpha):",
    "from other import alpha",
]


@pytest.mark.parametrize("ctx", MODUL_ONLY)
def test_r44_w6_module_only(ctx):
    assert _module_only_reference(ctx, NAME) is True, ctx


@pytest.mark.parametrize("ctx", REAL_REFERENCE)
def test_r44_w6_real_reference(ctx):
    assert _module_only_reference(ctx, NAME) is False, ctx


def test_r44_w6_context_without_name_counts_as_no_reference():
    """Der Sammler liefert nur Zeilen mit dem Namen; kommt er nicht vor, zaehlt
    die Zeile nicht als Referenz (der Rename deckt sie also nicht als fehlend)."""
    assert _module_only_reference("from beta import Service", "alpha") is True


def test_r44_w6_empty_inputs():
    assert _module_only_reference("", "alpha") is False
    assert _module_only_reference("x = alpha", "") is False
