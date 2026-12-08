"""Zentrale Argument-Waechter fuer die Dispatcher.

R38-03 (aus R37-13): ``line`` ist bei den Dispatchern 1-basiert, aber zehn Ops
deuteten ``line=0``/``-1`` still als erste Zeile und lieferten ein plausibles
Falschergebnis — ``timeline`` erfand sogar ``"symbol at line 0"``. Der Waechter
sitzt an der Tool-Registrierung (eine Stelle fuer AST und LSP) und greift nur,
wenn das Schema ``line`` als **required** fuehrt.

Ausnahmen (gemessen, nicht geraten):
- ``git_blame``: ``line=0`` ist dokumentiert als "ganze Datei".
- Ops mit optionalem ``line`` (z. B. ``callers`` mit ``symbol``): dort ist der
  Wert zu Recht irrelevant.
"""
from __future__ import annotations

import functools
from typing import Any, Callable

_LINE_ZERO_OK = frozenset({"git_blame"})

_LINE_HINT = (
    'pass the 1-based line of the declaration — '
    'code_search op=symbols path="<file>" lists them'
)


def _fmt_err(message: str) -> str:
    from ._fmt import fmt_err as _fe

    return _fe(message)


def line_guard(schema: dict, handler: Callable) -> Callable:
    """Ummantelt *handler*, wenn das Schema ``line`` als Pflichtfeld fuehrt."""
    params = (schema.get("parameters") or {}) if isinstance(schema, dict) else {}
    if "line" not in (params.get("required") or []):
        return handler
    op = str(schema.get("name") or "")
    if op.startswith("code_"):
        op = op[len("code_"):]
    if op in _LINE_ZERO_OK or getattr(handler, "_line_guarded", False):
        return handler

    @functools.wraps(handler)
    def _wrapped(args: Any = None, **kw: Any) -> Any:
        plain = args if isinstance(args, dict) else {}
        raw = plain.get("line")
        try:
            value = int(raw or 0)
        except (TypeError, ValueError):
            value = 0
        if value < 1:
            return _fmt_err(
                f"code_{op}: line is 1-based and required (got {raw!r}) — {_LINE_HINT}."
            )
        return handler(args, **kw)

    _wrapped._line_guarded = True  # type: ignore[attr-defined]
    return _wrapped
