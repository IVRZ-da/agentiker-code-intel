"""Sprachschluessel-Normalisierung fuer die LSP-Schicht (R41-F2).

``_detect_language_for_lsp`` liefert fuer ``.tsx``/``.jsx`` die eigenen Schluessel
``"tsx"``/``"jsx"``. Mehrere TS/JS-Zweige prueften aber nur
``("typescript", "javascript")`` bzw. die LSP-IDs mit ``react``-Suffix — tsx und
jsx fielen dadurch aus tsconfig-Root, Diagnose-Heuristik und Callee-Heuristik.

Eine Quelle statt jeder Bedingung: hier pruefen, ueberall ``is_tsjs()`` benutzen.
"""
from __future__ import annotations

__all__ = ["is_typescript", "is_javascript", "is_tsjs", "TS_LANGS", "JS_LANGS"]

# Plugin-Schluessel ("tsx", "jsx") und LSP-Sprach-IDs ("typescriptreact", …)
TS_LANGS = frozenset({"typescript", "tsx", "typescriptreact"})
JS_LANGS = frozenset({"javascript", "jsx", "javascriptreact"})


def is_typescript(lang: object) -> bool:
    """True fuer typescript/tsx/typescriptreact."""
    return isinstance(lang, str) and lang in TS_LANGS


def is_javascript(lang: object) -> bool:
    """True fuer javascript/jsx/javascriptreact."""
    return isinstance(lang, str) and lang in JS_LANGS


def is_tsjs(lang: object) -> bool:
    """True fuer jede TypeScript-/JavaScript-Variante, inkl. tsx und jsx."""
    return is_typescript(lang) or is_javascript(lang)
