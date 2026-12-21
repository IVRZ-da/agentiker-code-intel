"""R16-07/08/09/10/11/12: Store-Paritaet und Modus.

* umask wird einmal beim Import gelesen (kein prozessweites Fenster je Write)
* unbekannte Severity-Werte (HIGH/MEDIUM) werden nicht von INFO ueberschrieben
* die Umschlagform {"patterns": [...]} wird genauso geprueft wie die Liste
* bughunt: OSError ist keine Korruption (Datei bleibt liegen)
* bughunt: Nicht-Dict-Elemente -> PatternStoreCorrupt statt AttributeError
* bughunt: der Dateimodus bleibt beim Schreiben erhalten
"""
from __future__ import annotations

import json
import os
import stat

import pytest
from code_intel.bughunt._compat import patterns as sp
from code_intel.bughunt.core import patterns as bpat


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "PATTERNS_DIR", tmp_path)
    monkeypatch.setattr(sp, "SHARED_PATTERNS_FILE", tmp_path / "shared.json")
    monkeypatch.setattr(sp, "PATTERNS_CORE_MIGRATED", tmp_path / ".migrated")
    monkeypatch.setattr(sp, "BUGHUNT_CUSTOM_FILE", tmp_path / "custom.json")
    return tmp_path / "shared.json"


# ── R16-09: Umschlagform ───────────────────────────────────────────────


def test_dict_form_with_non_dict_entries_is_corrupt(store):
    store.write_text(json.dumps({"patterns": [42, {"pattern_id": "X"}]}))
    with pytest.raises(sp.PatternStoreCorrupt):
        sp._load_patterns()


def test_dict_form_is_still_accepted(store):
    store.write_text(json.dumps({"patterns": [{"pattern_id": "X"}]}))
    assert sp._load_patterns() == [{"pattern_id": "X"}]


# ── R16-07: umask ──────────────────────────────────────────────────────


def test_new_file_follows_umask(store):
    """R16-07: Neuanlage traegt die umask, ohne sie prozessweit zu verbiegen."""
    old = os.umask(0o027)
    try:
        sp._write_json_atomic(store, [])
    finally:
        os.umask(old)
    assert stat.S_IMODE(store.stat().st_mode) == 0o640


def test_existing_mode_is_kept(store):
    store.write_text("[]")
    os.chmod(store, 0o640)
    sp._write_json_atomic(store, [])
    assert stat.S_IMODE(store.stat().st_mode) == 0o640


def test_no_umask_window_left_behind(store):
    before = os.umask(0)
    os.umask(before)
    sp._write_json_atomic(store, [])
    after = os.umask(0)
    os.umask(after)
    assert before == after


# ── R16-08: Severity nur hochsetzen ────────────────────────────────────


def _save(store, **fields):
    return sp.save_pattern({"name": "n", "scan_query": "q", "category": "other",
                            "description": "d", **fields})


def test_unknown_severity_is_not_lowered_by_info(store):
    pid = _save(store, severity="HIGH")
    _save(store, severity="INFO")  # gleicher Inhalt -> Update-Zweig
    found = {p["pattern_id"]: p for p in sp._load_patterns()}[pid]
    assert found["severity"] == "HIGH"


def test_valid_severity_is_raised(store):
    pid = _save(store, severity="P3")
    _save(store, severity="P0")
    found = {p["pattern_id"]: p for p in sp._load_patterns()}[pid]
    assert found["severity"] == "P0"


def test_severity_is_never_lowered(store):
    pid = _save(store, severity="P1")
    _save(store, severity="P3")
    found = {p["pattern_id"]: p for p in sp._load_patterns()}[pid]
    assert found["severity"] == "P1"


# ── R16-10/11/12: bughunt-Store ────────────────────────────────────────


@pytest.fixture()
def bstore(tmp_path, monkeypatch):
    f = tmp_path / "custom_patterns.json"
    monkeypatch.setattr(bpat, "CUSTOM_PATTERNS_FILE", f)
    return f


def test_bughunt_unreadable_store_is_not_moved(bstore):
    bstore.write_text(json.dumps([{"pattern_id": "CUSTOM_1"}]))
    os.chmod(bstore, 0o000)
    try:
        with pytest.raises(bpat.PatternStoreCorrupt):
            bpat._load_custom_patterns_raw()
        assert bstore.exists(), "die Datei darf NICHT weggeschoben werden"
        assert not list(bstore.parent.glob("*.bak"))
    finally:
        os.chmod(bstore, 0o644)


def test_bughunt_non_dict_entries_are_corrupt(bstore):
    bstore.write_text(json.dumps([{"pattern_id": "CUSTOM_1"}, 7]))
    with pytest.raises(bpat.PatternStoreCorrupt):
        bpat._load_custom_patterns_raw()


def test_bughunt_mode_is_preserved(bstore):
    bpat._atomic_write_json(bstore, [{"pattern_id": "CUSTOM_1"}])
    os.chmod(bstore, 0o640)
    bpat._atomic_write_json(bstore, [{"pattern_id": "CUSTOM_1"}, {"pattern_id": "CUSTOM_2"}])
    assert stat.S_IMODE(bstore.stat().st_mode) == 0o640


def test_bughunt_valid_store_still_loads(bstore):
    bstore.write_text(json.dumps([{"pattern_id": "CUSTOM_9"}]))
    assert bpat._load_custom_patterns_raw() == [{"pattern_id": "CUSTOM_9"}]
