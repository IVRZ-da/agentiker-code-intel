"""conftest.py — Shared test infrastructure for code_intel plugin tests.

Provides:
- _fmt mock that returns plain JSON (not rich panels) for test assertions
- tools.registry mock for tests that import the Hermes registry
- hermes_cli mock for __init__.py register() function
- Test isolation via _KEEP list (pytest_runtest_setup)
- Plugin root discovery (R36-04): works in the workshop *and* in a git worktree
"""

from __future__ import annotations

import atexit
import json
import os
import pathlib
import shutil
import sys
import tempfile
import types
import warnings
from typing import Any
from unittest.mock import MagicMock

import pytest

# 0.6.163 (m2): Testlaeufe schrieben in das Produktiv-Datenverzeichnis des
# Host-Profils (~/.hermes/plugin-data/agentiker-code-intel): 236 Callgraph-
# Fixture-DBs (21,6 MB), Test-DBs in code_graph/ und ein Suchindex (21,8 MB).
# HERMES_HOME wird deshalb VOR jedem code_intel-Import auf ein Temp-Verzeichnis
# je Prozess gezwungen — setdefault wirkte nicht, weil die Shell HERMES_HOME
# bereits exportiert. Callgraph-/Suchindex-Pfade zusaetzlich explizit, damit
# auch ein gesetztes Env nicht ins Produktivverzeichnis zielt.
_TEST_HOME = tempfile.mkdtemp(prefix=f"code-intel-test-home-{os.getpid()}-")
# Urspruengliches Home fuer host-abhaengige Integrationstests (z. B.
# test_r11_health_check startet health_check.py gegen die Live-Installation).
# xdist-Worker erben HERMES_HOME des Controllers (bereits Test-Home):
# zuerst den vom Controller exportierten Host-Wert uebernehmen, erst dann
# HERMES_HOME als Fallback lesen.
_HOST_HERMES_HOME = (
    os.environ.get("CODE_INTEL_TEST_HOST_HERMES_HOME", "").strip()
    or os.environ.get("HERMES_HOME", "").strip()
    or str(pathlib.Path.home() / ".hermes")
)
os.environ["CODE_INTEL_TEST_HOST_HERMES_HOME"] = _HOST_HERMES_HOME
os.environ["HERMES_HOME"] = _TEST_HOME
os.environ["CODE_INTEL_CALLGRAPH_DIR"] = os.path.join(
    _TEST_HOME, "plugin-data", "agentiker-code-intel", "callgraph"
)
os.environ["CODE_INTEL_SEARCH_DIR"] = os.path.join(
    _TEST_HOME, "plugin-data", "agentiker-code-intel", "search"
)
atexit.register(shutil.rmtree, _TEST_HOME, ignore_errors=True)

# 0.6.154: Der Guard loggt gelieferte Ersatzleistungen als origin=guard in
# plugin-usage.jsonl. Testlaeufe (viele Guard-Tests mit Payload) duerfen die
# Produktions-Messung nicht fuellen -> eigene Datei je Lauf, bevor ein Test
# hooks/usage importiert.
os.environ.setdefault(
    "PLUGIN_USAGE_LOG",
    os.path.join(tempfile.gettempdir(), f"code_intel_test_usage_{os.getpid()}.jsonl"),
)

# Bughunt-Datenwurzel je xdist-Worker (0.6.160): tests/test_bughunt/conftest.py
# setzt SCOUT_DATA_DIR per setdefault — der Controller importiert das Conftest
# zuerst und gibt seinen Wert an alle Worker weiter, die sich dann eine
# Temp-Datenwurzel teilen. Folge: test_hooks zaehlt offene Sessions fremder
# Testdateien ("Offene Sessions: 3" statt 2). Der Worker-Name steckt in
# PYTEST_XDIST_WORKER; ohne xdist bleibt es beim bisherigen Pfad.
_xdist_worker = os.environ.get("PYTEST_XDIST_WORKER")
if _xdist_worker:
    _bh_data_dir = os.path.join(
        tempfile.gettempdir(), f"bughunt-testdata-{_xdist_worker}-{os.getpid()}"
    )
    os.makedirs(_bh_data_dir, exist_ok=True)
    os.environ["SCOUT_DATA_DIR"] = _bh_data_dir
    os.environ["BUGHUNT_DATA_DIR"] = _bh_data_dir


# ─── R36-04: Plugin-Root ueber Markierung statt Elternindex ────────────────
# Die Tests setzten frueher sys.path.insert(0, parents[2]). Das gilt nur in
# /home/jo/dev/plugins/code_intel; in einem git worktree (/tmp/r36-vakuum)
# zeigt der Index ins Leere und jeder Test endet als ERROR — ein Vakuum-Lauf
# war so nicht moeglich. Gesucht wird das Verzeichnis mit plugin.yaml.
def _find_plugin_root(start: pathlib.Path) -> pathlib.Path:
    for candidate in [start, *start.parents]:
        if (candidate / "plugin.yaml").is_file():
            return candidate
    return start.parent


PLUGIN_ROOT = _find_plugin_root(pathlib.Path(__file__).resolve().parent)
PLUGINS_DIR = PLUGIN_ROOT.parent
if str(PLUGINS_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGINS_DIR))

# Force DEBUG logging for test environments — setup_logger reads this at module import time
os.environ["CODE_INTEL_LOG_LEVEL"] = "DEBUG"

# ─── DeprecationWarning-Filter (importlib __package__ != __spec__.parent) ─
warnings.filterwarnings("ignore", message=".*__package__.*")

# ═══════════════════════════════════════════════════════════════════════════
# _fmt Mock — returns plain JSON instead of rich panels
# ═══════════════════════════════════════════════════════════════════════════

_fmt_mod = types.ModuleType("code_intel._fmt")


def _fmt_ok(data: Any = None, title: str | None = None) -> str:
    """Spiegel von _fmt.fmt_ok — gleiche Signatur ``(data, title)``.

    Die alte Signatur hatte ein zusätzliches ``msg``, das das Original nicht
    kennt. Diese Drift blieb unbemerkt, weil der Mock überall benutzt wird und
    sich selbst prüft (Runde-6-Befund 9a88fff4).
    """
    result: dict[str, Any] = {
        # R41-B5: gleiche Regel wie das Original — partial schlaegt ok.
        "status": "partial" if isinstance(data, dict) and data.get("partial") else "ok"
    }
    if isinstance(data, dict):
        result.update(data)
    if title:
        result["title"] = title
    return json.dumps(result, ensure_ascii=False)


def _fmt_err(msg: str, details: Any = None, title: str | None = None) -> str:
    result: dict[str, Any] = {"status": "error", "error": msg, "message": msg}
    if details:
        result["details"] = details
    if title:
        result["title"] = title
    return json.dumps(result, ensure_ascii=False)


def _fmt_info(msg: str, data: Any = None, title: str | None = None) -> str:
    return json.dumps({"status": "info", "message": msg, **(data or {})}, ensure_ascii=False)


_fmt_mod.fmt_ok = _fmt_ok
_fmt_mod.fmt_err = _fmt_err
_fmt_mod.fmt_info = _fmt_info
_fmt_mod.fmt_json = lambda data: json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _fmt_report(data, title=""):
    """Spiegel von _fmt.fmt_report.

    Der Mock liefert bewusst JSON (wie für alle Formatter), damit Tests die
    Ausgabe parsen können. Die echte Panel-Semantik prüft
    ``tests/test_fmt_report.py`` gegen das echte Modul, und ``test_panel_contract``
    patcht die Tool-Module dafür auf die echte Funktion.
    """
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


_fmt_mod.fmt_report = _fmt_report


def _fmt_result(data, title="✅ Success", raw=False):
    """Spiegel von _fmt.fmt_result: Panel-Mock oder echtes JSON."""
    return _fmt_mod.fmt_json(data) if raw else _fmt_ok(data, title=title)


_fmt_mod.fmt_result = _fmt_result
_fmt_mod.fmt_table = lambda *a, **kw: ""
_fmt_mod.fmt_code = lambda code, lang="", **kw: f"```{lang}\n{code}\n```"
_fmt_mod.fmt_markdown = lambda text: text.strip()
_fmt_mod.fmt_warn = lambda msg, data=None: json.dumps(
    {"status": "warning", "message": msg, **(data or {})}, ensure_ascii=False
)
_fmt_mod.fmt_tree = lambda *a, **kw: str(a) if a else ""
_fmt_mod.fmt_panel = lambda *a, **kw: str(a) if a else ""
_fmt_mod.fmt_compact = lambda data, msg="", title="": json.dumps({**data, **({"message": msg} if msg else {})}, ensure_ascii=False, indent=2)
_fmt_mod._strip_ansi = lambda text, **kw: text
_fmt_mod.STYLE_TITLE = "bold cyan"
_fmt_mod.STYLE_OK = "green"

# Ausgabe-Modus (Spiegel von _fmt): Default ist "panel" wie im echten Modul.
#
# Der Modus liegt in einem ContextVar mit Token-Reset — genau wie im Original
# (_fmt.py). Ein globales Modulattribut leakte hier früher in alle Folgetests:
# reset_output_mode war ein No-Op, deshalb blieb "json" nach dem ersten
# Dispatcher-Aufruf prozessweit stehen (reihenfolgeabhängige Failures).
#
# Achtung: fmt_ok/_fmt_* im Mock liefern trotzdem JSON — der Mock ersetzt das
# Rich-Rendering komplett. Nur Tools, die `json_mode()` selbst abfragen (z.B.
# overview), verhalten sich hier wie im Panel-Modus.
from contextvars import ContextVar as _ContextVar

_OUTPUT_MODE: _ContextVar = _ContextVar("code_intel_mock_output_mode", default="panel")
_PANEL_VALUES = ("panel", "rich", "text", "human", "pretty", "false", "0", "no", "off")


def _normalize_mode(value=None):
    """Wie _fmt.normalize_mode: ohne Angabe gilt JSON (Agenten-Default)."""
    if value is None:
        return "json"
    return "panel" if str(value).strip().lower() in _PANEL_VALUES else "json"


def _set_output_mode(mode=None):
    """Setzt den Modus und gibt das Token zum Zurücksetzen zurück (wie das Original)."""
    return _OUTPUT_MODE.set(_normalize_mode(mode))


def _reset_output_mode(token=None):
    """Stellt den vorherigen Modus wieder her — kein No-Op mehr."""
    if token is None:
        return
    try:
        _OUTPUT_MODE.reset(token)
    except (ValueError, RuntimeError):  # fremder Context — wie im Original
        pass


setattr(_fmt_mod, "set_output_mode", _set_output_mode)
setattr(_fmt_mod, "reset_output_mode", _reset_output_mode)
setattr(_fmt_mod, "output_mode", lambda: _OUTPUT_MODE.get())
setattr(_fmt_mod, "json_mode", lambda: _OUTPUT_MODE.get() == "json")
setattr(_fmt_mod, "normalize_mode", _normalize_mode)

sys.modules["code_intel._fmt"] = _fmt_mod
sys.modules["_fmt"] = _fmt_mod  # backward compat for direct imports

# ═══════════════════════════════════════════════════════════════════════════
# Hermes Module Mocks
# ═══════════════════════════════════════════════════════════════════════════

# --- hermes_cli ---
_hermes = types.ModuleType("hermes_cli")
_hermes.plugins = types.ModuleType("hermes_cli.plugins")
_hermes.plugins.PluginContext = type(
    "MockPluginContext",
    (),
    {
        "register_tool": lambda *a, **kw: None,
        "register_hook": lambda *a, **kw: None,
        "register_skill": lambda *a, **kw: None,
        "register_command": lambda *a, **kw: None,
    },
)
sys.modules["hermes_cli"] = _hermes
sys.modules["hermes_cli.plugins"] = _hermes.plugins

# --- tools package (for lazy imports in lsp/tools_extra.py, tools/symbols.py) ---
_tools = types.ModuleType("tools")
_tools.registry = types.ModuleType("tools.registry")


class _RegistryMock:
    """Functional registry mock that stores tool registrations."""

    def __init__(self):
        self._entries: dict[str, dict] = {}

    def get_entry(self, name: str) -> Any:
        return self._entries.get(name)

    def register(self, name: str, toolset: str = "", schema: dict | None = None, handler=None, **kwargs) -> None:
        entry = {
            "name": name,
            "toolset": toolset,
            "schema": schema or {},
            "handler": handler or (lambda a: json.dumps({"status": "ok"})),
        }
        # Support both dict-style and object-style access
        self._entries[name] = type("RegistryEntry", (), entry)()

    def deregister(self, name: str) -> None:
        self._entries.pop(name, None)

    def dispatch(self, name: str, args: dict | None = None, **kwargs) -> str:
        entry = self.get_entry(name)
        if entry and entry.handler:
            return entry.handler(args or {})
        return json.dumps({"status": "error", "error": "not found"})

    def get_all_tool_names(self) -> list[str]:
        return list(self._entries.keys())

    def get_toolset_for_tool(self, name: str) -> str | None:
        entry = self.get_entry(name)
        return getattr(entry, "toolset", None) if entry else None


_tools.registry.registry = _RegistryMock()
sys.modules["tools"] = _tools
sys.modules["tools.registry"] = _tools.registry

# ═══════════════════════════════════════════════════════════════════════════
# Mock Registry (for tests that directly test registry registration)
# ═══════════════════════════════════════════════════════════════════════════


class MockRegistry:
    """Minimal registry mock for tests."""

    def __init__(self):
        self._entries: dict[str, MagicMock] = {}

    def get_entry(self, name: str) -> MagicMock | None:
        return self._entries.get(name)

    def register(self, name: str, *args, **kwargs) -> None:
        entry = MagicMock()
        entry.name = name
        entry.handler = MagicMock(return_value=json.dumps({"status": "ok"}))
        self._entries[name] = entry

    def deregister(self, name: str) -> None:
        self._entries.pop(name, None)

    def dispatch(self, name: str, args: dict = None, **kwargs) -> Any:
        entry = self.get_entry(name)
        if entry and entry.handler:
            return entry.handler(args or {})
        return None

    def get_all_tool_names(self) -> list[str]:
        return list(self._entries.keys())


@pytest.fixture
def mock_registry() -> MockRegistry:
    """Fixture that provides a clean MockRegistry per test."""
    return MockRegistry()


# ═══════════════════════════════════════════════════════════════════════════
# Test Isolation — _KEEP List
# ═══════════════════════════════════════════════════════════════════════════

# Modules that must NOT be removed between tests (monkeypatch targets)
_KEEP: set[str] = {
    "code_intel",
    "code_intel.code_tools",
    "code_intel._fmt",
    "code_intel._logging",
    "code_intel._import_graph",
    "code_intel.lsp_bridge",
    "code_intel.lsp",
    "code_intel.lsp.bridge",
    "code_intel.lsp.bridge.pool",
    "code_intel.lsp.bridge.server",
    "code_intel.lsp.heuristics",
    "code_intel.lsp.tools_core",
    "code_intel.lsp.tools_extra",
    "code_intel.lsp.tools_handler",
    "code_intel.lsp.extra.actions",
    "code_intel.lsp.extra.completion",
    "code_intel.lsp.extra.definition",
    "code_intel.lsp.extra.signatures",
    "code_intel.lsp.extra.tokens",
    "code_intel.lsp.extra.registration",
    "code_intel.tools",
    "code_intel.tools.base",
    "code_intel.tools.symbols",
    "code_intel.tools.symbols_extractor",
    "code_intel.tools.analysis",
    "code_intel.tools.search",
    "code_intel.tools.edit",
    "code_intel.tools.impact",
    "code_intel.tools.export",
    "code_intel.tools.cache",
    "code_intel.tools.language",
    "code_intel.tools.complexity",
    "code_intel.tools.graph_analysis",
    "code_intel.tools.unused",
    "code_intel.tools.diagram",
    "code_intel.tools.search_by_error",
    "code_intel.tools.duplicates_extractor",
    "code_intel.tools.explain_extractor",
    "code_intel.tools.git",
    "code_intel.tools.custom",
    "code_intel.tools.migration",
    "code_intel.tools.diff_analysis",
    "code_intel.tools.timeline",
    "code_intel.tools.knowledge_graph",
    "code_intel.tools.review_assistant",
    # R43-W3: Tests patchen ``_tests_find_references`` hier; ohne _KEEP wird das
    # Modul zwischen Tests neu importiert und der Patch trifft ein anderes
    # Objekt als die beim Import gebundene Funktion (haelt ihre Globals).
    "code_intel.tools.symbol_tests",
    # Tests patchen ``_DATA_DIR`` (fehlende ast-grep-Library); migration,
    # batch und refactor_extractor binden die Funktionen beim Import an
    # genau dieses Modul — ohne _KEEP zeigt der Patch auf eine frische Kopie.
    "code_intel.tools.ast_grep_dynamic",
}


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Clean up code_intel submodules between tests (except _KEEP list).

    This prevents test-to-test interference from cached module state.
    Note: xdist workers do NOT run this hook reliably — use
    _xdist_isolation_reset fixture instead for xdist-safe cleanup.
    """
    for key in list(sys.modules.keys()):
        if key.startswith("code_intel.") and key not in _KEEP and not key.startswith("code_intel.bughunt"):
            del sys.modules[key]


# ═══════════════════════════════════════════════════════════════════════════
# xdist Isolation — Auto-Reset Fixture (works in parallel workers)
# ═══════════════════════════════════════════════════════════════════════════


@pytest.fixture(autouse=True)
def _xdist_isolation_reset() -> None:
    """Reset plugin global state between tests for xdist worker isolation.

    xdist runs each test worker in a separate subprocess. The
    pytest_runtest_setup hook runs in the main process only — it is NOT
    propagated to xdist workers. This autouse fixture runs IN each worker
    and resets global state that would otherwise leak between tests:

    - _SYMBOL_CACHE / clear_symbol_cache()
    - LSP Manager bridges (shuts down stale servers)
    - _LANGUAGE_PARSERS cache
    - hooks._pre_llm_call_cache
    - _PERSIST_DIR in tools/cache.py

    Without this, tests that pass in isolation fail in the full suite
    because one test's cached state affects another test's assertions.
    """
    # Snapshot code_intel module objects. Several tests delete or re-import them
    # (``del sys.modules["code_intel.x"]`` / ``importlib.reload``), which creates a
    # SECOND module object under the same name: the test module keeps a reference to
    # copy A while ``patch("code_intel.…")`` mutates copy B. That made tests pass in
    # isolation but fail in the full suite (e.g. test_lsp_gaps::test_no_bridge).
    # Restoring the original objects at teardown keeps module identity stable.
    _mod_snapshot = {
        _k: _v for _k, _v in sys.modules.items()
        if _k == "code_intel" or _k.startswith("code_intel.")
    }

    try:
        # Ausgabe-Modus auf den Default zurück: ein Test kann ihn über
        # format=json/_raw setzen. Ohne diesen Reset leakt er in den nächsten
        # Test — genau der Zustand, der zwei Tests reihenfolgeabhängig rot
        # machte (Runde-6-Befund 9f9e0795). Der Token-Reset im Handler greift
        # nur für Aufrufe, die durch _make_handler gehen.
        _OUTPUT_MODE.set("panel")
        from code_intel.tools.base import _LANGUAGE_PARSERS, _SYMBOL_CACHE, clear_symbol_cache
        from code_intel.tools.cache import _PERSIST_DIR as _cache_persist_dir
    except ImportError:
        _LANGUAGE_PARSERS = {}
        _SYMBOL_CACHE = {}
        _cache_persist_dir = {}

        def clear_symbol_cache() -> None:
            _SYMBOL_CACHE.clear()

    clear_symbol_cache()
    _LANGUAGE_PARSERS.clear()

    # Reset cache module persist dir (used in _import_graph tests)
    if isinstance(_cache_persist_dir, dict):
        _cache_persist_dir.clear()

    # Shut down LSP bridges so next test starts fresh
    try:
        from code_intel.lsp.bridge import get_lsp_manager

        mgr = get_lsp_manager()
        mgr.shutdown_all()
    except Exception:
        pass  # LSP manager not initialized yet — noop

    # Clear hook cache
    try:
        from code_intel.hooks import _pre_llm_call_cache

        _pre_llm_call_cache.clear()
    except Exception:
        pass  # Module not imported yet

    # Host-Core-Liste: register() appendet EAGER_TOOLS (code_search) an die echte
    # toolsets-Liste, sobald das Host-Modul importierbar ist. Ohne diesen Reset
    # sieht der naechste Test einen eager code_search und erwartet die Bridge-Form
    # (0.6.152, Fehlschlag in test_plugin_init::TestPreLlmCall).
    # 0.6.153: toolsets importieren, falls es im Worker noch nicht geladen ist —
    # sonst war der Snapshot None, ein spaeterer register()-Test importierte die
    # Liste und appendete, und der Restore hatte nichts zum Zuruecksetzen
    # (xdist-Flake: test_subagent_hint rot im Volllauf, solo gruen).
    _core_toolsets = sys.modules.get("toolsets")
    if _core_toolsets is None:
        try:
            import importlib as _importlib

            _core_toolsets = _importlib.import_module("toolsets")
        except Exception:
            _core_toolsets = None
    _core_snapshot = None
    if _core_toolsets is not None:
        _core_list = getattr(_core_toolsets, "_HERMES_CORE_TOOLS", None)
        if isinstance(_core_list, list):
            _core_snapshot = list(_core_list)

    yield

    # Post-test cleanup (ensures state doesn't leak into next xdist cycle)
    if _core_snapshot is not None and _core_toolsets is not None:
        try:
            _core_ref = getattr(_core_toolsets, "_HERMES_CORE_TOOLS", None)
            if isinstance(_core_ref, list):
                _core_ref[:] = _core_snapshot
        except Exception:
            pass
    for _k, _m in _mod_snapshot.items():
        if sys.modules.get(_k) is not _m:
            sys.modules[_k] = _m
    clear_symbol_cache()
    try:
        mgr.shutdown_all()  # type: ignore[possibly-undefined]
    except Exception:
        pass
