"""Contract tests: plugin.yaml `provides_*` must match what register() registers.

`hermes plugins validate` (the Hermes plugin-catalog CI gate) diffs two sets:

* ``undeclared = registered - provides_*``  -> hard failure
* ``unregistered = provides_* - registered`` -> warning only

The plugin registers either 7 namespace dispatchers (default) or the 70 legacy
``code_*`` tools (``CODE_INTEL_NAMESPACES=0``). Only the default set is declared:
the catalog validates the default configuration, and declaring 70 legacy names
would emit 70 "declared but not registered" warnings on every run.

These tests pin that decision so a future registration change cannot silently
break the catalog gate again (PR #4 on GitHub was exactly that failure).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from code_intel import namespaces as ns

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = PLUGIN_ROOT / "plugin.yaml"


# ─── Recorders ───────────────────────────────────────────────────────────────


class _HookRecorder:
    """Records hooks/middleware/commands; everything else is a no-op."""

    def __init__(self) -> None:
        self.hooks: list[str] = []
        self.middleware: list[str] = []
        self.commands: list[str] = []

    def register_hook(self, name: str, callback=None, **kwargs) -> None:
        self.hooks.append(name)

    def register_middleware(self, kind: str, callback=None, **kwargs) -> None:
        self.middleware.append(str(kind))

    def register_command(self, name: str, **kwargs) -> None:
        self.commands.append(name)

    def __getattr__(self, item: str):
        def _noop(*args, **kwargs):
            return None

        return _noop


# ─── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def manifest() -> dict:
    with MANIFEST.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@pytest.fixture(scope="module")
def legacy_catalog() -> dict:
    """Every tool the legacy (1:1) registration path publishes."""
    from code_intel import _register_ast_tools, _register_bughunt
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    catalog = ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)
    assert catalog, "real registration catalog must not be empty"
    return catalog


# ─── Default mode (catalog-relevant) ─────────────────────────────────────────


def test_declares_every_default_surface_tool(manifest, legacy_catalog):
    """Default (Deferred-Einzeltools): provides_tools == die 79 registrierten Namen."""
    declared = set(manifest.get("provides_tools") or [])
    registered = set(legacy_catalog)

    assert registered - declared == set(), (
        "register() publishes these tools but plugin.yaml does not declare them "
        f"-> hermes plugins validate fails: {sorted(registered - declared)}"
    )
    assert declared - registered == set(), (
        f"plugin.yaml declares tools that are never registered: {sorted(declared - registered)}"
    )


def test_declares_every_registered_hook(manifest):
    """Hooks registered in _register_command_and_hooks must be declared."""
    from code_intel import _register_command_and_hooks

    recorder = _HookRecorder()
    _register_command_and_hooks(recorder)

    declared = set(manifest.get("provides_hooks") or [])
    registered = set(recorder.hooks)

    assert registered - declared == set(), (
        f"hooks registered but not declared in provides_hooks: {sorted(registered - declared)}"
    )
    assert declared - registered == set(), (
        f"provides_hooks declares hooks that are never registered: {sorted(declared - registered)}"
    )
    assert registered, "expected _register_command_and_hooks to register at least one hook"


def test_declares_every_registered_middleware(manifest):
    """Middleware registered in _register_command_and_hooks must be declared.

    ``hermes plugins validate`` diffs registered middleware kinds against
    ``provides_middleware``; an undeclared kind is a hard catalog failure.
    """
    from code_intel import _register_command_and_hooks

    recorder = _HookRecorder()
    _register_command_and_hooks(recorder)

    declared = set(manifest.get("provides_middleware") or [])
    registered = set(recorder.middleware)

    assert registered - declared == set(), (
        "middleware registered but not declared in provides_middleware: "
        f"{sorted(registered - declared)}"
    )
    assert declared - registered == set(), (
        f"provides_middleware declares kinds that are never registered: "
        f"{sorted(declared - registered)}"
    )
    assert registered == {"tool_execution"}


# ─── Legacy mode (deliberately not catalog-ready) ────────────────────────────


def test_dispatcher_mode_is_opt_in_and_not_declared(manifest, legacy_catalog):
    """CODE_INTEL_NAMESPACES=1 ist A/B-Opt-in; die Dispatcher-Namen stehen bewusst
    nicht in provides_tools (der Default validiert gegen die 79 Einzeltools)."""
    declared = set(manifest.get("provides_tools") or [])
    dispatchers = set(ns.GROUPS)
    legacy = set(legacy_catalog)

    # Nur code_search ist gleichzeitig Dispatcher-Gruppe und Legacy-Tool.
    overlap = dispatchers & legacy
    assert overlap == {"code_search"}, (
        f"unexpected overlap between dispatchers and legacy tool names: {sorted(overlap)}"
    )

    dispatcher_only = dispatchers - legacy
    assert dispatcher_only, "dispatcher-only names expected"
    assert not (dispatcher_only & declared), (
        "dispatcher-only Namen duerfen nicht in provides_tools stehen "
        "(Default-Surface sind die Einzeltools)"
    )


def test_every_legacy_tool_maps_to_a_dispatcher_op(legacy_catalog):
    """No capability may exist only in legacy mode (guards against silent loss)."""
    mapped = {
        ns._op_tool_name(group, op)
        for group, spec in ns.GROUPS.items() for op in spec["ops"]
    }

    assert set(legacy_catalog) == mapped, (
        "legacy catalog and namespace ops drifted apart: "
        f"only legacy={sorted(set(legacy_catalog) - mapped)}, "
        f"only ops={sorted(mapped - set(legacy_catalog))}"
    )
