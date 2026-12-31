"""P1/t1: Subagenten-Steering muss den aktuellen Tool-Surface (8 eager) nennen."""

from __future__ import annotations

import code_intel.hooks as hooks
import pytest


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


ALL_DISPATCHERS = (
    "code_search", "code_lsp", "code_graph", "code_edit",
    "code_review", "code_git", "code_meta", "bughunt",
)


def test_child_steering_names_all_eager_dispatchers():
    text = hooks._child_steering_text({"parent_session_id": "parent-1"})
    assert text, "Steering darf fuer Subagenten nicht leer sein"
    assert "tool_call({" not in text, "kein tool_call-Aufrufbeispiel im Steering-Text"
    for name in ALL_DISPATCHERS:
        assert name in text, f"{name} fehlt im Steering-Text"


def test_child_steering_has_source_edit_rule():
    text = hooks._child_steering_text({"parent_session_id": "parent-1"})
    assert "code_edit" in text
    assert "replace_body" in text and "refactor" in text
    assert "patch" in text and "write_file" in text


def test_child_steering_legacy_text_untouched():
    assert hooks._STEERING_LEGACY.startswith("## Code Intelligence")
    assert "code_symbols(path)" in hooks._STEERING_LEGACY


def test_child_steering_only_for_children():
    assert hooks._child_steering_text({}) is None
