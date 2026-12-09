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

R39 (P3-07/08/10/17): der Waechter prueft jetzt auch den **Typ** (``True``/``"5"``/
``5.9`` waren vorher stillschweigend Zeile 1 bzw. 5), liest ``line`` auch aus
kwargs (der Host ruft ``handler(args, **kwargs)``), nennt einen Aufruf, der im
Legacy-Modus auch funktioniert, und bleibt bei async-Handlern async.
"""
from __future__ import annotations

import functools
import inspect
from typing import Any, Callable

_LINE_ZERO_OK = frozenset({"git_blame"})

_LINE_HINT = "pass the 1-based line number of the declaration (1 = first line of the file)"


def _fmt_err(message: str) -> str:
    from ._fmt import fmt_err as _fe

    return _fe(message)


def _coerce_line(raw: Any) -> tuple[int | None, str | None]:
    """``(wert, fehlerklasse)`` — bool, float und Fremdtypen sind Fehler (P3-07)."""
    if isinstance(raw, bool):
        return None, "boolean"
    if isinstance(raw, int):
        return raw, None
    if isinstance(raw, str) and raw.strip().lstrip("+-").isdigit():
        return int(raw), None
    return None, type(raw).__name__ if raw is not None else "null"


def _line_problem(op: str, raw: Any) -> str | None:
    """Fehlertext, wenn *raw* als ``line`` unbrauchbar ist — sonst ``None``."""
    value, error = _coerce_line(raw)
    if error is not None:
        return _fmt_err(
            f"code_{op}: line must be an integer (got {raw!r}, {error}) — {_LINE_HINT}."
        )
    if value is None or value < 1:
        return _fmt_err(f"code_{op}: line is 1-based and required (got {raw!r}) — {_LINE_HINT}.")
    return None


def _extract_line(args: Any, kw: dict) -> Any:
    """``line`` aus dem args-Dict oder aus kwargs — der Host nutzt beide Formen."""
    if isinstance(args, dict) and "line" in args:
        return args["line"]
    return kw.get("line")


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

    if inspect.iscoroutinefunction(handler):
        @functools.wraps(handler)
        async def _wrapped_async(args: Any = None, **kw: Any) -> Any:
            problem = _line_problem(op, _extract_line(args, kw))
            if problem is not None:
                return problem
            if args is None:
                return await handler(**kw)
            return await handler(args, **kw)

        _wrapped_async._line_guarded = True  # type: ignore[attr-defined]
        return _wrapped_async

    @functools.wraps(handler)
    def _wrapped(args: Any = None, **kw: Any) -> Any:
        problem = _line_problem(op, _extract_line(args, kw))
        if problem is not None:
            return problem
        # P3-08: ein kwargs-only-Handler braucht keinen positional args.
        if args is None:
            return handler(**kw)
        return handler(args, **kw)

    _wrapped._line_guarded = True  # type: ignore[attr-defined]
    return _wrapped
