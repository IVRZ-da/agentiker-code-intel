"""R57-06: doppelte eager_tools-Eintraege werden dedupliziert.

``CODE_INTEL_EAGER_TOOLS=code_search,code_search`` fuehrte code_search zweimal
im Steering-Text und zaehlte die Deferred-Zahl um eins zu niedrig.
"""

from __future__ import annotations

import pytest

import code_intel


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("CODE_INTEL_EAGER_TOOLS", raising=False)
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
    yield


def test_eager_tools_dedupliziert(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search,code_search")
    eager = code_intel._eager_tools()
    assert eager == ("code_search",), eager


def test_steering_text_nennt_code_search_einmal(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search,code_search")
    total = len(code_intel._eager_universe())
    text = code_intel._deferred_steering_text("standing-facts.md")
    assert text.count("`code_search`") == 1, text[:400]
    assert f"~{total - 1} more code tools are deferred" in text, text[:400]


def test_reihenfolge_mit_duplikat_bleibt_erhalten(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_capsule,code_search,code_capsule")
    assert code_intel._eager_tools() == ("code_capsule", "code_search")
