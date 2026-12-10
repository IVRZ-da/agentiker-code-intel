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


def _path_from(args: Any, kw: dict) -> Any:
    """``path`` aus args-Dict oder kwargs."""
    if isinstance(args, dict) and args.get("path"):
        return args["path"]
    return kw.get("path")


def _line_range_problem(op: str, args: Any, kw: dict) -> str | None:
    """R43-P2 (C2/C5/C14): ``line`` hinter dem Dateiende ist ein Fehler.

    ``blast_radius`` antwortete bei ``line=100000`` in einer 13-Zeilen-Datei
    ueber das *letzte* Symbol („impact LOW"), ``git_log_symbol`` klemmte die
    Zeile still auf die letzte, ``capsule``/``tests_for_symbol``/``action``
    liefen mit ``ok`` in den Handler. ``hover`` prueft die Grenze schon immer —
    die Pruefung gehoert an eine Stelle, nicht in jeden Handler.

    Nur wenn ``path`` eine lesbare regulaere Datei ist; Verzeichnis-/Sync-Ops
    bleiben unberuehrt.
    """
    value, error = _coerce_line(_extract_line(args, kw))
    if error is not None or value is None:
        return None
    if value < 1:
        # R43-P2 (C14): auch als optionales Feld ist eine 1-basierte Zeile < 1
        # sinnlos — ``capsule line=-1`` lief vorher in den Handler und lieferte
        # ``partial`` mit ``symbol: null``. ``git_blame`` darf 0 ("ganze Datei").
        if value == 0 and op in _LINE_ZERO_OK:
            return None
        return _fmt_err(
            f"code_{op}: line must be >= 1 (got {value}) — {_LINE_HINT}."
        )
    path = _path_from(args, kw)
    if not isinstance(path, (str, bytes)) or not path:
        return None
    from ._limits import file_problem

    if file_problem(path) is not None:
        return None
    try:
        with open(path, "rb") as fh:
            total = sum(1 for _ in fh)
    except OSError:
        return None
    if value > total:
        import os as _os

        name = _os.path.basename(str(path))
        return _fmt_err(
            f"code_{op}: line {value} is outside {name} (1..{total}) — the file has "
            f"{total} lines. Pass the 1-based line of the declaration."
        )
    return None


def line_guard(schema: dict, handler: Callable) -> Callable:
    """Ummantelt *handler*, wenn das Schema ``line`` fuehrt.

    Pflichtfeld (``required``): ``line`` muss eine 1-basierte ganze Zahl sein
    (R38-03/R39). Optionales Feld: der Wert wird nicht erzwungen, aber **wenn**
    er gesetzt ist, muss er in der Datei liegen (R43).
    """
    params = (schema.get("parameters") or {}) if isinstance(schema, dict) else {}
    properties = params.get("properties") or {}
    required_list = params.get("required") or []
    if "line" not in properties and "line" not in required_list:
        return handler
    required = "line" in required_list
    op = str(schema.get("name") or "")
    if op.startswith("code_"):
        op = op[len("code_"):]
    # ``git_blame`` dokumentiert ``line=0`` als "ganze Datei" — dort wird nicht
    # ummantelt (R38). Alle anderen Ops bekommen die Bereichspruefung.
    if op in _LINE_ZERO_OK or getattr(handler, "_line_guarded", False):
        return handler

    def _problem(args: Any, kw: dict) -> str | None:
        if required:
            problem = _line_problem(op, _extract_line(args, kw))
            if problem is not None:
                return problem
        return _line_range_problem(op, args, kw)

    if inspect.iscoroutinefunction(handler):
        @functools.wraps(handler)
        async def _wrapped_async(args: Any = None, **kw: Any) -> Any:
            problem = _problem(args, kw)
            if problem is not None:
                return problem
            if args is None:
                return await handler(**kw)
            return await handler(args, **kw)

        _wrapped_async._line_guarded = True  # type: ignore[attr-defined]
        return _wrapped_async

    @functools.wraps(handler)
    def _wrapped(args: Any = None, **kw: Any) -> Any:
        problem = _problem(args, kw)
        if problem is not None:
            return problem
        # P3-08: ein kwargs-only-Handler braucht keinen positional args.
        if args is None:
            return handler(**kw)
        return handler(args, **kw)

    _wrapped._line_guarded = True  # type: ignore[attr-defined]
    return _wrapped
