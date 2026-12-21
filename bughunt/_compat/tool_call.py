"""scout/shared/tool_call.py — Dispatch-Helfer fuer Tool-Aufrufe aus Tools/Hooks.

Früher in ``analysis/tools/base.py``. Nach dem Entfernen der analysis-Domain
wohnt der Code hier, damit bughunt (und spaeter research) weiter andere
Plugin-Tools ueber die Registry (code_intel) aufrufen koennen.

Ausfuehren in einem Einzel-Thread mit Watchdog; ``ANALYSIS_TOOL_TIMEOUT`` (env)
wird weiter respektiert, ``SCOUT_TOOL_TIMEOUT`` hat Vorrang.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Any

logger = logging.getLogger("scout.tool_call")

# Max Timeout pro Tool-Call (Sekunden). Kann via env var überschrieben werden.
_DEFAULT_TOOL_TIMEOUT = int(
    os.environ.get("SCOUT_TOOL_TIMEOUT")
    or os.environ.get("ANALYSIS_TOOL_TIMEOUT")
    or "120"
)

# Thread-Pool für Timeout-fähige Tool-Dispatches
_timeout_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="scout-timeout")


def _shutdown_executors() -> None:
    """Executor beim Prozessende sauber beenden (Reload leakt sonst Threads)."""
    try:
        _timeout_executor.shutdown(wait=False, cancel_futures=True)
    except Exception:  # pragma: no cover - Shutdown darf nie werfen
        pass


atexit.register(_shutdown_executors)


def _run_tool(name: str, inject_format: bool = True, **kwargs: Any) -> Any:
    """Dispatch + JSON-Normalisierung — ohne eigene Thread-Warteschlange.

    R11/S3-02: Der gemeinsame 4-Thread-Pool machte jeden Timeout zur
    Kollateralschädigung: vier haengende Calls belegten den Pool, danach lief
    ein instant antwortender Handler in den Timeout seines Aufrufers und wurde
    beschuldigt. ``_parallel_dispatch`` startet diese Funktion deshalb in
    seinem eigenen Executor, ``_call_tool`` in einem Einzel-Thread.
    """
    from code_intel.bughunt._compat.registry import registry
    from code_intel.bughunt._compat.tool_alias import registry_is_available, resolve_tool_call

    # code_intel 0.6.25: alte Einzelnamen auf die Namespace-Dispatcher
    # umschreiben (code_security_scan -> code_review/op=security_scan).
    tool_name, args = resolve_tool_call(name, kwargs, registry_is_available())

    # code_intel liefert ohne JSON-Modus ein rich-Panel (fuer Menschen). Das
    # ist kein JSON, ``json.loads`` scheitert und die Aufrufer sehen leere
    # Listen. Ab 0.6.42 heisst der Schalter ``format="json"``; aeltere
    # Versionen und der Legacy-Modus kennen nur ``_raw=True``.
    # R21-B1: ``inject_format=False`` fuer Ziele, die ``format`` nicht bewerben.
    # Der analysis-Dispatcher lehnt ein unbekanntes Argument je Op ab
    # ("'format' gehoert zu op=architecture/diff/ui_gap") — darum kam
    # ``bug_hunt_stats`` nie an einen Risk-Score.
    wants_json = inject_format and "format" not in args and "_raw" not in args
    if wants_json:
        args["format"] = "json"

    result = registry.dispatch(tool_name, args)
    result = _retry_for_json_support(tool_name, args, result, wants_json)

    if isinstance(result, str):
        try:
            return json.loads(result)
        except (json.JSONDecodeError, TypeError):
            return result
    return result


def _call_tool(name: str, watchdog_timeout: float = _DEFAULT_TOOL_TIMEOUT,
               inject_format: bool = True, **kwargs: Any) -> Any:
    """Ruft ein Tool aus dem globalen Registry auf.

    Nutzt tools.registry für den Dispatch — das funktioniert sowohl
    mit Built-in- als auch mit Plugin-Tools (code_intel, etc.).

    Args:
        name: Tool-Name (z.B. "code_symbols")
        watchdog_timeout: Wartezeit des Watchdogs (Default 120, via env
            ANALYSIS_TOOL_TIMEOUT). R20-C1: der Parameter hiess frueher
            ``timeout`` und schluckte damit das gleichnamige Tool-Argument —
            dieselbe Klasse wie R19-D1 in ``_call_tool_direct``.
        **kwargs: Tool-Argumente (``timeout`` geht jetzt an das Tool durch)

    Returns:
        Tool-Ergebnis (dict/list/str) oder {"error": ...} bei Fehler/Timeout.
    """
    try:
        # Dispatch in Thread mit Timeout
        future = _timeout_executor.submit(_run_tool, name, inject_format, **kwargs)
        try:
            return future.result(timeout=watchdog_timeout)
        except FuturesTimeout:
            logger.warning("tool call %s timed out after %ds", name, watchdog_timeout)
            return {"error": f"timeout after {watchdog_timeout}s", "tool": name}
    except Exception as e:
        logger.warning("tool call %s failed: %s", name, e)
        return {"error": str(e), "tool": name}


def _retry_for_json_support(tool_name: str, args: dict[str, Any], result: Any,
                            wants_json: bool) -> Any:
    """Stufenplan, wenn das Ziel-Tool den JSON-Schalter nicht kennt.

    1. ``format="json"``  (code_intel >= 0.6.42, Dispatcher)
    2. ``_raw=True``      (code_intel < 0.6.42, Legacy-Einzeltools)
    3. ohne Schalter      (Tool kann beides nicht — Panel bleibt Panel)
    """
    if not wants_json:
        return result

    from code_intel.bughunt._compat.registry import registry

    if "unexpected keyword argument" in str(result):
        retry_args = {k: v for k, v in args.items() if k != "format"}
        retry_args["_raw"] = True
        try:
            result = registry.dispatch(tool_name, retry_args)
        except Exception as e:  # noqa: BLE001
            logger.debug("retry mit _raw fuer %s fehlgeschlagen: %s", tool_name, e)
            return result

        if "unexpected keyword argument '_raw'" in str(result):
            try:
                result = registry.dispatch(
                    tool_name, {k: v for k, v in args.items() if k != "format"}
                )
            except Exception as e:  # noqa: BLE001
                logger.debug("retry ohne Schalter fuer %s fehlgeschlagen: %s", tool_name, e)
    return result


def _call_tool_direct(name: str, watchdog_timeout: int = _DEFAULT_TOOL_TIMEOUT,
                      **kwargs: Any) -> Any:
    """Ruft ein Tool direkt OHNE Thread-Executor auf.

    Verwendet registry.dispatch() im aktuellen Thread.
    Notwendig für Tools die signal.signal()/signal.alarm() verwenden
    (z.B. code_unused_finder) — diese funktionieren nicht im Thread.

    Args:
        name: Tool-Name (z.B. "code_symbols")
        watchdog_timeout: eigenes Budget des Wrappers (derzeit nicht durchgesetzt)
        **kwargs: Tool-Argumente

    Returns:
        Tool-Ergebnis oder {"error": ...} bei Fehler.

    R19-D1: der Parameter hiess ``timeout`` und schluckte jedes ``timeout=`` des
    Aufrufers — ``analysis_deadcode`` meinte damit das Tool-Limit von
    ``code_unused_finder`` (das Tool kennt ``timeout`` und warnt „Scan timed out
    after Ns"), bekam aber immer seinen Default von 60 s. Ein Watchdog ist hier
    nicht implementiert (der Aufruf laeuft im aktuellen Thread); das Zeitlimit
    gehoert an das Tool.
    """
    try:
        from code_intel.bughunt._compat.registry import registry
        from code_intel.bughunt._compat.tool_alias import registry_is_available, resolve_tool_call

        tool_name, args = resolve_tool_call(name, kwargs, registry_is_available())
        wants_json = "format" not in args and "_raw" not in args
        if wants_json:
            args["format"] = "json"
        result = registry.dispatch(tool_name, args)
        result = _retry_for_json_support(tool_name, args, result, wants_json)
        if isinstance(result, str):
            try:
                return json.loads(result)
            except (json.JSONDecodeError, TypeError):
                return result
        return result
    except Exception as e:
        logger.warning("direct tool call %s failed: %s", name, e)
        return {"error": str(e), "tool": name}
