"""Einheitlicher Reparaturhinweis fuer fehlende AST-Abhaengigkeiten.

Hintergrund (Bughunt Runde 8, R8-01/R8-D2): Vier Fehlerpfade empfahlen
``uv pip install 'hermes-agent[code-intel]'``. Das Extra installiert in ein
fremdes Environment — die ``hermes-agent``-Checkout-venv bzw. das
Basis-Interpreter-Verzeichnis — und laesst den Fehler bestehen, wenn der Agent
in einer anderen Runtime-venv laeuft.

Belegt am 2026-12-01: aktiv war ``~/.hermes/installs/<id>/environments/<id>/venv``
(erster ``site-packages``-Eintrag in ``sys.path``), waehrend ``hermes pm repair``
in ein *anderes* Environment schrieb und der Import weiter scheiterte. Richtig
ist ``hermes pm repair`` **plus** eine Pruefung, dass die Pakete im aktiven
Interpreter ankommen; notfalls direkt in die aktive venv installieren.
"""

from __future__ import annotations

import sys
from typing import List, Tuple

#: (pip-Name, Importname) — eine Quelle fuer ``_ensure_deps`` und die Fehlerpfade.
DEP_IMPORTS: List[Tuple[str, str]] = [
    ("tree-sitter", "tree_sitter"),
    ("ast-grep-py", "ast_grep_py"),
    ("tree-sitter-python", "tree_sitter_python"),
    ("tree-sitter-typescript", "tree_sitter_typescript"),
    ("tree-sitter-javascript", "tree_sitter_javascript"),
    ("tree-sitter-go", "tree_sitter_go"),
    ("tree-sitter-rust", "tree_sitter_rust"),
    ("tree-sitter-java", "tree_sitter_java"),
    ("PyYAML", "yaml"),
    ("rich", "rich"),
]

#: Nur die AST-Pakete — mehr braucht der Reparaturbefehl nicht zu nennen.
_AST_PACKAGES = [name for name, _ in DEP_IMPORTS[:8]]


def active_venv() -> str | None:
    """Pfad der aktiven Laufzeit-venv, soweit aus ``sys.path`` ableitbar.

    Gesucht wird der erste ``site-packages``-Eintrag, dessen Pfad eine
    ``venv``-Komponente enthaelt. Genau dieser Eintrag entscheidet zur Laufzeit,
    ob ein ``import tree_sitter`` gelingt — ``sys.prefix`` tut das nicht, weil
    Hermes die Laufzeit-venv zusaetzlich in ``sys.path`` haengt.
    """
    for entry in sys.path:
        normalised = entry.replace("\\", "/")
        if not normalised.endswith("/site-packages"):
            continue
        head, sep, _ = normalised.partition("/lib/python")
        if sep and (head.endswith("/venv") or "/venv/" in head):
            return head
    return None


def install_hint() -> str:
    """Kopierbarer Reparaturbefehl fuer das tatsaechlich aktive Environment."""
    venv = active_venv()
    python = f"{venv}/bin/python3" if venv else sys.executable
    packages = " ".join(f"'{name}'" for name in _AST_PACKAGES)
    target = (
        f"die aktive Runtime-venv {venv}"
        if venv
        else f"das aktive Environment ({sys.prefix})"
    )
    return (
        "Reparatur: 'hermes pm repair' — danach pruefen, ob die Pakete in "
        f"{target} ankommen; sonst: uv pip install --python {python} {packages}"
    )


def missing_message(what: str = "Code intelligence") -> str:
    """Vollstaendige Fehlermeldung fuer einen AST-Fehlerpfad."""
    return f"{what} dependencies are not installed. {install_hint()}"


__all__ = [
    "DEP_IMPORTS",
    "active_venv",
    "install_hint",
    "missing_message",
]
