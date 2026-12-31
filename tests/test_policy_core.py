"""Tests fuer code_intel.policy (Policy-Kern, Task p1).

Deckt: Klassifikation (nur von detect_language unterstuetzte Sprachen,
Build-Artefakte raus), Settings policy_enforce/ticket_ttl_min, TicketStore
(record/has/expire/clear, Session-Trennung, realpath) und die Regelentscheidungen
decide_read/decide_search.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def policy():
    return importlib.import_module("code_intel.policy")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("CODE_INTEL_POLICY", "CODE_INTEL_TICKET_TTL_MIN"):
        monkeypatch.delenv(key, raising=False)


# ─── Klassifikation ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "src/app.py",
        "src/types.pyi",
        "web/index.tsx",
        "web/index.ts",
        "web/App.jsx",
        "web/util.mjs",
        "web/util.cjs",
        "cmd/main.go",
        "src/lib.rs",
        "src/Main.java",
        "src/a.c",
        "src/a.h",
        "src/a.cpp",
        "src/a.hpp",
        "rules/sample.rt",
    ],
)
def test_supported_source_is_source(policy, path):
    assert policy.is_source_file(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "config.yaml",
        "data.json",
        "app.log",
        "style.css",
        "styles.scss",
        "App.vue",
        "Comp.svelte",
        "migration.sql",
        "script.rb",
        "index.php",
        "weird.xyz",
        "Makefile",
        "",
        "   ",
    ],
)
def test_non_code_is_not_source(policy, path):
    assert policy.is_source_file(path) is False


def test_non_string_is_not_source(policy):
    assert policy.is_source_file(None) is False
    assert policy.is_source_file(123) is False


@pytest.mark.parametrize(
    "path",
    [
        "web/node_modules/pkg/index.js",
        "dist/bundle.js",
        ".next/server/page.js",
        "build/app.js",
        "vendor/lib.py",
        "styles/app.min.js",
        "target/debug/main.rs",
        "app.bundle.js",
        ".venv/lib/python3.13/site-packages/x.py",
        "src/__pycache__/mod.py",
    ],
)
def test_build_artifacts_are_not_source(policy, path):
    assert policy.is_source_file(path) is False


# ─── Settings ────────────────────────────────────────────────────────────────


def test_policy_enabled_default_true(policy):
    assert policy.policy_enabled() is True


def test_policy_enabled_can_be_disabled_by_env(policy, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_POLICY", "0")
    assert policy.policy_enabled() is False
    monkeypatch.setenv("CODE_INTEL_POLICY", "false")
    assert policy.policy_enabled() is False


def test_ticket_ttl_default_is_60_minutes(policy):
    assert policy.ticket_ttl_s() == 60 * 60.0


def test_ticket_ttl_reads_env(policy, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_TICKET_TTL_MIN", "15")
    assert policy.ticket_ttl_s() == 15 * 60.0


def test_ticket_ttl_invalid_env_falls_back(policy, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_TICKET_TTL_MIN", "abc")
    assert policy.ticket_ttl_s() == 60 * 60.0
    monkeypatch.setenv("CODE_INTEL_TICKET_TTL_MIN", "-5")
    assert policy.ticket_ttl_s() == 0.0


def test_settings_registry_has_policy_keys():
    from code_intel import _settings

    assert _settings.SETTINGS["policy_enforce"]["type"] == "bool"
    assert _settings.SETTINGS["policy_enforce"]["default"] is True
    assert _settings.SETTINGS["ticket_ttl_min"]["type"] == "str"
    assert _settings.SETTINGS["ticket_ttl_min"]["default"] == "60"


# ─── TicketStore ─────────────────────────────────────────────────────────────


def test_ticket_record_and_has(policy):
    store = policy.TicketStore(ttl_s=60)
    store.record("s1", "/tmp/a.py", now=100.0)
    assert store.has("s1", "/tmp/a.py", now=110.0) is True
    assert store.has("s1", "/tmp/b.py", now=110.0) is False
    assert store.has("s2", "/tmp/a.py", now=110.0) is False


def test_ticket_expires(policy):
    store = policy.TicketStore(ttl_s=10)
    store.record("s1", "/tmp/a.py", now=100.0)
    assert store.has("s1", "/tmp/a.py", now=105.0) is True
    assert store.has("s1", "/tmp/a.py", now=111.0) is False
    assert len(store) == 0, "abgelaufenes Ticket muss beim has() entfernt werden"


def test_ticket_uses_realpath(policy, tmp_path):
    store = policy.TicketStore(ttl_s=60)
    target = tmp_path / "a.py"
    sockel = str(tmp_path / "sub" / ".." / "a.py")
    store.record("s1", sockel, now=1.0)
    assert store.has("s1", str(target), now=2.0) is True
    assert store.has("s1", os.path.realpath(str(target)), now=2.0) is True


def test_ticket_clear_session_and_all(policy):
    store = policy.TicketStore(ttl_s=60)
    store.record("s1", "/tmp/a.py", now=1.0)
    store.record("s1", "/tmp/b.py", now=1.0)
    store.record("s2", "/tmp/c.py", now=1.0)
    assert len(store) == 3
    store.clear("s1")
    assert len(store) == 1
    assert store.has("s1", "/tmp/a.py", now=2.0) is False
    assert store.has("s2", "/tmp/c.py", now=2.0) is True
    store.clear()
    assert len(store) == 0


def test_ticket_default_ttl_comes_from_setting(policy, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_TICKET_TTL_MIN", "1")  # 60 s
    store = policy.TicketStore()
    store.record("s1", "/tmp/a.py", now=100.0)
    assert store.has("s1", "/tmp/a.py", now=150.0) is True
    assert store.has("s1", "/tmp/a.py", now=161.0) is False


# ─── decide_read (R1/R2) ─────────────────────────────────────────────────────


def test_decide_read_source_without_range_is_overview(policy):
    assert policy.decide_read("src/app.py", None, has_ticket=False) == "overview"
    assert policy.decide_read("src/app.py", {}, has_ticket=False) == "overview"


def test_decide_read_non_source_is_passthrough(policy):
    assert policy.decide_read("README.md", {}, has_ticket=False) == "passthrough"
    assert policy.decide_read("config.yaml", {"limit": 50}, has_ticket=False) == "passthrough"
    assert policy.decide_read(None, {}, has_ticket=False) == "passthrough"


def test_decide_read_range_passthrough_without_ticket(policy):
    target = "src/app.py"
    args = {"offset": 1, "limit": 120}
    # t5: Zeilenbereich ist erlaubt, Ticket nicht mehr noetig.
    assert policy.decide_read(target, args, has_ticket=False) == "passthrough"
    assert policy.decide_read(target, args, has_ticket=True) == "passthrough"


def test_decide_read_range_with_either_key(policy):
    assert policy.decide_read("src/app.py", {"limit": 50}, has_ticket=True) == "passthrough"
    # R56-15: `offset` allein ist kein Fenster — Hermes liest ab dort bis zur
    # Default-Seitengroesse (2000 Zeilen), also praktisch die ganze Datei.
    assert policy.decide_read("src/app.py", {"offset": 1}, has_ticket=True) == "overview"
    assert policy.decide_read("src/app.py", {"offset": 1}, has_ticket=False) == "overview"
    assert policy.decide_read("src/app.py", {"limit": 1}, has_ticket=False) == "passthrough"


def test_decide_read_full_file_blocked_even_with_ticket(policy):
    assert policy.decide_read("src/app.py", {"path": "src/app.py"}, has_ticket=True) == "overview"


# ─── decide_search (R3) ──────────────────────────────────────────────────────


def test_decide_search_plain_identifier(policy):
    assert policy.decide_search({"pattern": "active_plan_id"}) == "code_search"
    assert policy.decide_search({"pattern": "Foo.bar", "target": "content"}) == "code_search"


@pytest.mark.parametrize(
    "args",
    [
        {"pattern": "foo.*bar"},
        {"pattern": "foo|bar"},
        {"pattern": "^def "},
        {"pattern": ""},
        {},
        {"pattern": "foo", "target": "files"},
        {"pattern": "foo", "file_glob": "*.py"},
        None,
    ],
)
def test_decide_search_passthrough(policy, args):
    assert policy.decide_search(args) == "passthrough"
