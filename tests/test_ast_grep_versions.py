"""Versions-Pin fuer ast-grep-py (Rattle-ast-grep-Plan, p2a-deps).

Die Laufzeit-Venv und das Dev-/Test-Venv muessen dieselbe ast-grep-py-Version
haben, die plugin.yaml deklariert. Grund: dynamische Sprachen verhalten sich
zwischen den Bindings unterschiedlich (z. B. expandoChar mit Nicht-ASCII oder
rule-Objekte). Ein stiller Versionsdrift (Test 0.43, Runtime 0.51) taeuscht
gruene Tests vor.
"""

from __future__ import annotations

import re
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "ast-grep-py"


def _declared_version() -> str:
    text = (REPO_ROOT / "plugin.yaml").read_text(encoding="utf-8")
    match = re.search(r'^\s*-\s*"ast-grep-py==([^"]+)"\s*$', text, re.MULTILINE)
    assert match, "plugin.yaml deklariert kein ast-grep-py==<version>"
    return match.group(1)


def test_ast_grep_py_matches_plugin_pin() -> None:
    declared = _declared_version()
    installed = metadata.version(PACKAGE)
    assert installed == declared, (
        f"ast-grep-py {installed} weicht vom Pin {declared} in plugin.yaml ab — "
        f"uv pip install --python <dev-venv>/bin/python3 {PACKAGE}=={declared}"
    )


def test_ast_grep_py_importable_with_dynamic_registration() -> None:
    import ast_grep_py as sg

    assert callable(getattr(sg, "register_dynamic_language", None))
