"""Modusabhaengige Aufruf-Hinweise fuer Guard- und Ersatztexte (R56-03).

Seit 0.6.176 ist der Default die Einzeltool-Flaeche: 79 Tools, davon 4 eager
(``code_search``, ``code_symbols``, ``code_overview``, ``code_diagnostics``).
``code_search`` hat dort **kein** ``op``-Feld, und ``code_lsp``/``code_graph``/
``code_edit``/``code_review``/``code_meta``/``code_git`` existieren als
Toolnamen nicht — die sieben Namespace-Dispatcher gibt es nur mit
``CODE_INTEL_NAMESPACES=1``.

Ein Hinweis, der fest ``code_search op="overview"`` nennt, schickt das Modell
im Default in einen garantiert fehlschlagenden Folge-Call („Provide 'query',
'preset', or 'pattern'"). Umgekehrt zeigt ``code_overview(path=…)`` im
Dispatcher-Modus ins Leere. Beide Formen kommen daher aus einem Builder:

    dispatcher:  code_search op="overview" path="x"
    legacy:      code_overview(path="x")

Der Legacy-Toolname ist immer ``code_<op>`` (``namespaces._op_tool_name``),
die Dispatcher-Gruppe kommt aus ``namespaces.GROUPS`` — kein zweites Mapping.
"""

from __future__ import annotations

from typing import Any


class Bare(str):
    """Wert ohne Anfuehrungszeichen (Platzhalter wie ``N`` oder ``<repo>``-Liste)."""


def dispatcher_surface() -> bool:
    """True, wenn die Namespace-Dispatcher-Flaeche aktiv ist (Opt-in)."""
    try:
        from .namespaces import namespaces_enabled

        return bool(namespaces_enabled())
    except Exception:  # noqa: BLE001 — ein Hinweis darf nie einen Turn brechen
        return False


_GROUP_CACHE: dict[str, str] = {}


def _group_of(op: str) -> str:
    """Dispatcher-Gruppe (``code_search``, ``code_lsp``, …) zu einer Op."""
    cached = _GROUP_CACHE.get(op)
    if cached:
        return cached
    group = "code_search"
    try:
        from .namespaces import GROUPS

        for name, cfg in GROUPS.items():
            if name == "bughunt":
                continue
            if op in (cfg.get("ops") or ()):
                group = name
                break
    except Exception:  # noqa: BLE001
        pass
    _GROUP_CACHE[op] = group
    return group


def _fmt(value: Any) -> str:
    if isinstance(value, Bare):
        return str(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return f'"{value}"'


def call_hint(op: str, **args: Any) -> str:
    """Kopierbarer Aufruf einer code_intel-Faehigkeit in der aktiven Flaeche.

    ``op`` ist der Kurzname der Op (``overview``, ``symbols``, ``references``,
    ``diff_analysis`` …); ``args`` sind die Parameter in der Reihenfolge, in der
    sie im Hinweis erscheinen sollen. Zeichenketten werden gequotet, Zahlen und
    ``Bare``-Werte nicht.
    """
    if dispatcher_surface():
        rest = " ".join(f"{key}={_fmt(value)}" for key, value in args.items())
        return f'{_group_of(op)} op="{op}"' + (f" {rest}" if rest else "")
    inner = ", ".join(f"{key}={_fmt(value)}" for key, value in args.items())
    return f"code_{op}({inner})"
