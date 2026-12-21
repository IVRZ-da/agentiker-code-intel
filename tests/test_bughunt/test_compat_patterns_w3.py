"""Welle 3 (Runde 15): Store-Paritaet im Shared-Pattern-Store.

- R15-23/24: Migration idempotent (Marker im Lock, Content-Key-Dedupe,
  Marker auch bei verworfenen Eintraegen)
- R15-26: Content-Dedupe aktualisiert Severity/fix_description
- R15-27: Neuanlage folgt der umask
- R15-28/29: OSError und Nicht-Dict-Elemente werden PatternStoreCorrupt
"""
from __future__ import annotations

import json
import os
import stat

import pytest
from code_intel.bughunt._compat import patterns as pm


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "PATTERNS_DIR", tmp_path)
    monkeypatch.setattr(pm, "SHARED_PATTERNS_FILE", tmp_path / "shared_patterns.json")
    monkeypatch.setattr(pm, "PATTERNS_CORE_MIGRATED", tmp_path / ".scout_migrated")
    monkeypatch.setattr(pm, "BUGHUNT_CUSTOM_FILE", tmp_path / "custom_patterns.json")
    return tmp_path / "shared_patterns.json"


def test_migration_is_idempotent_with_idless_entries(store):
    """R15-24: ein zweiter Lauf darf keine Kopie anhaengen."""
    (store.parent / "custom_patterns.json").write_text(json.dumps([
        {"name": "ohne-id", "scan_query": "x", "scan_file_glob": "*.py"},
    ]), encoding="utf-8")

    first = pm.migrate_bughunt_custom_patterns()
    second = pm.migrate_bughunt_custom_patterns()

    assert first == 1
    assert second == 0, "zweiter Lauf migrierte erneut"
    assert pm.count_patterns() == 1


def test_migration_sets_partial_marker_for_dropped_entries(store):
    """R15-24: Marker wird auch bei verworfenen Eintraegen gesetzt."""
    (store.parent / "custom_patterns.json").write_text(json.dumps([
        {"name": "gut", "scan_query": "x", "scan_file_glob": "*.py"},
        "kaputt-nicht-dict",
    ]), encoding="utf-8")

    pm.migrate_bughunt_custom_patterns()
    marker = json.loads((store.parent / ".scout_migrated").read_text(encoding="utf-8"))

    assert marker["dropped"] == 1
    assert marker["status"] == "partial"
    # zweiter Lauf: kein Duplikat, kein neuer Versuch
    assert pm.migrate_bughunt_custom_patterns() == 0
    assert pm.count_patterns() == 1


def test_dedupe_updates_severity_but_never_lowers_it(store):
    """R15-26: Duplikat bekommt die hoehere Severity und die Fix-Beschreibung."""
    pid = pm.save_pattern({"name": "sev", "scan_query": "q",
                           "severity": "P3", "fix_description": ""})
    same = pm.save_pattern({"name": "sev", "scan_query": "q",
                            "severity": "P0", "fix_description": "fix it"})
    assert same == pid

    pattern = pm.get_pattern(pid)
    assert pattern["severity"] == "P0"
    assert pattern["fix_description"] == "fix it"

    # Herabstufen ist verboten
    pm.save_pattern({"name": "sev", "scan_query": "q", "severity": "P3"})
    assert pm.get_pattern(pid)["severity"] == "P0"


def test_new_store_follows_umask(store):
    """R15-27: Neuanlage mit umask 077 ergibt 0600, nicht 0644."""
    old = os.umask(0o077)
    try:
        pm.save_pattern({"name": "umask", "scan_query": "u"})
    finally:
        os.umask(old)

    mode = stat.S_IMODE(store.stat().st_mode)
    assert mode == 0o600, oct(mode)


def test_read_permission_error_is_store_corrupt(store):
    """R15-28: OSError beim Lesen wird PatternStoreCorrupt, nicht roher OSError."""
    store.write_text("[]", encoding="utf-8")
    os.chmod(store, 0o000)
    try:
        with pytest.raises(pm.PatternStoreCorrupt):
            pm._load_patterns()
    finally:
        os.chmod(store, 0o600)


def test_non_dict_entries_are_store_corrupt(store):
    """R15-29: eine Liste mit String-Elementen ist strukturell kaputt."""
    store.write_text(json.dumps(["nur-ein-string"]), encoding="utf-8")

    with pytest.raises(pm.PatternStoreCorrupt, match="kein Objekt"):
        pm._load_patterns()
    with pytest.raises(pm.PatternStoreCorrupt):
        pm.save_pattern({"name": "x", "scan_query": "y"})
