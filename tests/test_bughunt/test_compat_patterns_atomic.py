"""R13-01: atomares Schreiben und Verhalten bei Abbruch fuer den Shared-Pattern-Store."""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import pytest
from code_intel.bughunt._compat import patterns as pm


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Isoliert den Store in tmp_path, ohne die echte ~/.hermes/patterns anzufassen."""
    monkeypatch.setattr(pm, "PATTERNS_DIR", tmp_path)
    monkeypatch.setattr(pm, "SHARED_PATTERNS_FILE", tmp_path / "shared_patterns.json")
    monkeypatch.setattr(pm, "PATTERNS_CORE_MIGRATED", tmp_path / ".scout_migrated")
    return tmp_path / "shared_patterns.json"


def test_replace_failure_keeps_old_file_byte_identical(store, monkeypatch):
    """Abbruch beim Ersetzen (os.replace) darf die alte Datei nicht veraendern."""
    original = [{"pattern_id": "KEEP", "name": "vorher", "payload": "x" * 400}]
    store.write_text(json.dumps(original), encoding="utf-8")
    before = store.read_bytes()

    def boom(*_a, **_kw):
        raise OSError("Abbruch beim Ersetzen (R13-Test)")

    monkeypatch.setattr(pm.os, "replace", boom)
    with pytest.raises(OSError, match="R13-Test"):
        pm._save_patterns([{"pattern_id": "NEW", "payload": "y" * 400}])

    assert store.read_bytes() == before, "alte Datei wurde veraendert"
    assert json.loads(store.read_text(encoding="utf-8")) == original


def test_failed_write_leaves_no_tmp_files(store, monkeypatch):
    """Nach einem Fehler darf kein .tmp-Rest im Verzeichnis liegen."""

    def boom(*_a, **_kw):
        raise OSError("Abbruch (R13-Test)")

    monkeypatch.setattr(pm.os, "replace", boom)
    with pytest.raises(OSError):
        pm._save_patterns([{"pattern_id": "X"}])

    leftovers = [p.name for p in store.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == [], f"Temp-Reste: {leftovers}"


def test_successful_write_is_valid_json_and_replaces(store):
    """Erfolgreicher Lauf: gueltiges JSON, neuer Inhalt, keine Reste."""
    pm._save_patterns([{"pattern_id": "P001", "name": "neu"}])

    data = json.loads(store.read_text(encoding="utf-8"))
    assert data == [{"pattern_id": "P001", "name": "neu"}]
    assert not [p for p in store.parent.iterdir() if p.name.endswith(".tmp")]


def test_fsync_is_called_before_replace(store, monkeypatch):
    """Reihenfolge: fsync muss vor os.replace laufen, sonst ist der Schutz nicht da."""
    order: list[str] = []
    real_fsync = os.fsync
    real_replace = os.replace

    def spy_fsync(fd):
        order.append("fsync")
        return real_fsync(fd)

    def spy_replace(src, dst):
        order.append("replace")
        return real_replace(src, dst)

    monkeypatch.setattr(pm.os, "fsync", spy_fsync)
    monkeypatch.setattr(pm.os, "replace", spy_replace)
    pm._save_patterns([{"pattern_id": "P001"}])

    # R14-21: nach dem Replace folgt das Verzeichnis-fsync (Crashfestigkeit).
    assert order[:2] == ["fsync", "replace"], order
    assert order.count("fsync") >= 2, order


def _hammer(store_dir: str, pattern_id: str, n: int) -> None:
    """Kindprozess: n Inkremente auf denselben Pattern (eigener Modulstand per fork)."""
    from pathlib import Path as _P

    from code_intel.bughunt._compat import patterns as _pm

    _pm.PATTERNS_DIR = _P(store_dir)
    _pm.SHARED_PATTERNS_FILE = _P(store_dir) / "shared_patterns.json"
    _pm.PATTERNS_CORE_MIGRATED = _P(store_dir) / ".scout_migrated"
    for _ in range(n):
        _pm.increment_match_count(pattern_id)


def test_update_keeps_created_at_and_match_count(store):
    """C: Update mit nur 'name' darf created_at und match_count nicht loeschen."""
    pm._save_patterns([{"pattern_id": "P001", "name": "alt", "created_at": "2026-01-01T00:00:00Z", "match_count": 0}])
    pm.increment_match_count("P001")
    pm.increment_match_count("P001")

    pm.save_pattern({"pattern_id": "P001", "name": "neu"})

    data = json.loads(store.read_text(encoding="utf-8"))
    assert len(data) == 1
    p = data[0]
    assert p["name"] == "neu"
    assert p["created_at"] == "2026-01-01T00:00:00Z", "created_at ging beim Update verloren"
    assert p["match_count"] == 2, f"match_count ging beim Update verloren: {p.get('match_count')}"


def test_update_takes_new_values_for_given_fields(store):
    """Felder aus dem neuen Dict gewinnen, nur die Erhalt-Felder kommen aus dem Altbestand."""
    pm._save_patterns([{"pattern_id": "P001", "name": "alt", "category": "security", "created_at": "2026-01-01T00:00:00Z"}])
    pm.save_pattern({"pattern_id": "P001", "name": "neu", "category": "deadcode"})

    p = json.loads(store.read_text(encoding="utf-8"))[0]
    assert p["name"] == "neu"
    assert p["category"] == "deadcode"
    assert p["created_at"] == "2026-01-01T00:00:00Z"


@pytest.mark.skipif(not hasattr(os, "fork"), reason="fork nur auf POSIX")
def test_concurrent_increments_lose_no_update(store):
    """8 Prozesse x 20 Inkremente muessen exakt 160 ergeben, ohne verlorenes Update."""
    import multiprocessing as mp

    pm._save_patterns([{"pattern_id": "P001", "name": "x", "match_count": 0}])
    ctx = mp.get_context("fork")
    procs = [ctx.Process(target=_hammer, args=(str(store.parent), "P001", 20))
             for _ in range(8)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=120)
        assert p.exitcode == 0, f"Kindprozess endete mit {p.exitcode}"

    data = json.loads(store.read_text(encoding="utf-8"))
    assert len(data) == 1, data
    assert data[0]["match_count"] == 160, f"verlorene Updates: {data[0]['match_count']}/160"


# ─── t5: Migration (D/F) ───────────────────────────────────────────────────


@pytest.fixture
def migration_env(store, tmp_path, monkeypatch):
    """Migration isolieren: eigene Quelle (BUGHUNT_CUSTOM_FILE), Marker im Store-Verzeichnis.

    R14-24: die Quelle ist seit dieser Welle eine Modulkonstante (vorher wurde
    der Pfad bei jedem Aufruf aus Path.home() gebaut, was den Test nur ueber
    einen Path.home-Patch erreichte).
    """
    src = tmp_path / "custom_patterns.json"
    monkeypatch.setattr(pm, "BUGHUNT_CUSTOM_FILE", src)
    monkeypatch.setattr(pm, "PATTERNS_CORE_MIGRATED", store.parent / ".scout_migrated")
    return src, store


def test_migration_is_idempotent(migration_env):
    """Zweiter Lauf migriert nichts mehr, Store-Inhalt bleibt identisch."""
    src, store = migration_env
    src.write_text(json.dumps([{"pattern_id": "C001", "name": "a"}, {"pattern_id": "C002", "name": "b"}]))

    assert pm.migrate_bughunt_custom_patterns() == 2
    after_first = store.read_bytes()
    assert pm.migrate_bughunt_custom_patterns() == 0
    assert store.read_bytes() == after_first


def test_migration_writes_store_once(migration_env, monkeypatch):
    """F: N Pattern -> genau EINE Store-Schreibung statt N Rewrites."""
    src, store = migration_env
    src.write_text(json.dumps([{"pattern_id": f"C{i:03d}"} for i in range(5)]))

    calls: list[int] = []
    real = pm._save_patterns

    def counting(patterns):
        calls.append(len(patterns))
        return real(patterns)

    monkeypatch.setattr(pm, "_save_patterns", counting)
    assert pm.migrate_bughunt_custom_patterns() == 5
    assert len(calls) == 1, f"erwartet 1 Schreibung, war {len(calls)}"


def test_abort_before_marker_allows_retry(migration_env, monkeypatch):
    """Abbruch vor dem Marker: Marker fehlt, Neulauf holt die Migration nach."""
    src, store = migration_env
    src.write_text(json.dumps([{"pattern_id": "C001"}]))

    real_write = pm._write_json_atomic

    def boom_only_marker(path, data):
        # Nur den Marker abbrechen; der Store-Schreibvorgang bleibt intakt.
        if Path(path) == pm.PATTERNS_CORE_MIGRATED:
            raise OSError("Abbruch beim Marker (Test)")
        return real_write(path, data)

    monkeypatch.setattr(pm, "_write_json_atomic", boom_only_marker)
    # Der Store wurde geschrieben, der Marker nicht -> Lauf meldet Fehler, 0 migriert
    assert pm.migrate_bughunt_custom_patterns() == 0
    assert not pm.PATTERNS_CORE_MIGRATED.exists()
    assert [p["pattern_id"] for p in json.loads(store.read_text(encoding="utf-8"))] == ["C001"]

    # Nur den Marker-Fehler zuruecknehmen, nicht die Home-/Pfad-Isolation der Fixture
    monkeypatch.setattr(pm, "_write_json_atomic", real_write)
    # Neulauf: Marker fehlt, C001 ist schon im Store -> 0 neu, Marker wird jetzt gesetzt
    assert pm.migrate_bughunt_custom_patterns() == 0
    assert pm.PATTERNS_CORE_MIGRATED.exists()


def test_corrupt_store_aborts_migration_without_overwrite(migration_env):
    """E+F: kaputter Store -> Migration bricht ab, Datei bleibt unangetastet."""
    src, store = migration_env
    src.write_text(json.dumps([{"pattern_id": "C001"}]))
    store.write_text("{kaputt")
    before = store.read_bytes()

    assert pm.migrate_bughunt_custom_patterns() == 0
    assert store.read_bytes() == before


# ─── t7: Reentranz, Timeout, gebuendelte Zaehler (R14-11 / R14-02) ─────────


def test_store_lock_is_reentrant(store, monkeypatch):
    """Verschachtelter _store_lock im selben Thread darf nicht blockieren (R14-11).

    Vorher: flock(LOCK_EX) auf einem zweiten fd haengt an der open file
    description — der Aufruf wartete auf sich selbst, ohne Timeout.
    """
    import threading
    import time

    monkeypatch.setattr(pm, "_STORE_LOCK_TIMEOUT", 2.0)
    result: dict[str, object] = {}

    def work():
        try:
            with pm._store_lock():
                with pm._store_lock():
                    pm.save_pattern({"name": "verschachtelt"})
            result["ok"] = True
        except BaseException as e:  # noqa: BLE001 - Test soll den Fehler sehen
            result["error"] = f"{type(e).__name__}: {e}"

    thread = threading.Thread(target=work, daemon=True)
    start = time.monotonic()
    thread.start()
    thread.join(5)
    assert not thread.is_alive(), "verschachtelter Lock blockierte dauerhaft"
    assert result.get("ok") is True, result
    assert time.monotonic() - start < 5
    assert len(pm.list_all_patterns()) == 1


def test_store_lock_times_out_when_held_elsewhere(store, monkeypatch):
    """Fremder Halter -> TimeoutError statt unbegrenztem Warten (R14-11)."""
    import fcntl
    import time

    monkeypatch.setattr(pm, "_STORE_LOCK_TIMEOUT", 0.3)
    lock_path = pm.PATTERNS_DIR / ".shared_patterns.lock"
    holder = open(lock_path, "a+")
    try:
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX)
        start = time.monotonic()
        with pytest.raises(TimeoutError):
            with pm._store_lock():
                pass  # pragma: no cover - darf nie erreicht werden
        assert time.monotonic() - start < 3
    finally:
        fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
        holder.close()


def test_increment_match_counts_writes_store_once(store, monkeypatch):
    """R14-02: N Zaehler -> genau EINE Store-Schreibung, Werte korrekt."""
    pm._save_patterns([{"pattern_id": f"P{i:03d}", "match_count": 0} for i in range(1, 4)])

    calls: list[int] = []
    real = pm._save_patterns

    def counting(patterns):
        calls.append(len(patterns))
        return real(patterns)

    monkeypatch.setattr(pm, "_save_patterns", counting)
    pm.increment_match_counts({"P001": 2, "P002": 1, "P404": 5})

    assert len(calls) == 1, f"erwartet 1 Schreibung, war {len(calls)}"
    counts = {p["pattern_id"]: p["match_count"] for p in pm.list_all_patterns()}
    assert counts == {"P001": 2, "P002": 1, "P003": 0}


def test_increment_match_counts_empty_is_noop(store, monkeypatch):
    """Leeres Dict beruehrt den Store nicht an."""
    calls: list[int] = []
    monkeypatch.setattr(pm, "_save_patterns", lambda p: calls.append(1))
    pm.increment_match_counts({})
    assert calls == []


# ─── Welle 2 / t1: Atomar-Write haerten (R14-20/21/22) ────────────────────


def test_write_keeps_file_mode(store):
    """R14-20: 0644 bleibt 0644 — mkstemp legte 0600 an, replace uebernahm das."""
    pm._save_patterns([{"pattern_id": "P001"}])
    os.chmod(store, 0o644)
    pm._save_patterns([{"pattern_id": "P001"}, {"pattern_id": "P002"}])
    assert stat.S_IMODE(store.stat().st_mode) == 0o644


def test_write_fsyncs_file_and_directory(store, monkeypatch):
    """R14-21: Datei UND Verzeichnis werden gefsync't."""
    seen = []
    real = os.fsync
    monkeypatch.setattr(pm.os, "fsync", lambda fd: (seen.append(fd), real(fd))[1])
    pm._save_patterns([{"pattern_id": "P001"}])
    assert len(seen) >= 2, f"nur {len(seen)} fsync-Aufrufe"


def test_write_closes_fd_when_fdopen_fails(store, monkeypatch):
    """R14-22: scheitert os.fdopen, bleibt kein Deskriptor offen."""
    def boom(fd, *_a, **_kw):
        raise OSError(24, "Too many open files")

    monkeypatch.setattr(pm.os, "fdopen", boom)
    before = len(os.listdir("/proc/self/fd"))
    with pytest.raises(OSError):
        pm._save_patterns([{"pattern_id": "P001"}])
    after = len(os.listdir("/proc/self/fd"))
    assert after <= before + 1, f"fd-Leck: {before} -> {after}"


def test_orphan_tmp_is_swept(store, monkeypatch):
    """R14-21: verwaiste .tmp-Reste verschwinden beim naechsten Schreiben."""
    orphan = store.parent / ".shared_patterns.json.alt.tmp"
    orphan.write_text("{}", encoding="utf-8")
    old = time.time() - 7200
    os.utime(orphan, (old, old))

    pm._save_patterns([{"pattern_id": "P001"}])

    assert not orphan.exists()


def test_fresh_tmp_is_not_swept(store, monkeypatch):
    """Ein paralleler Schreiber darf nicht weggeraeumt werden."""
    from code_intel.bughunt._compat import patterns as _pm

    fresh = store.parent / ".shared_patterns.json.parallel.tmp"
    fresh.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(_pm, "_TMP_MAX_AGE", 3600.0)

    pm._save_patterns([{"pattern_id": "P001"}])
    assert fresh.exists()
    fresh.unlink()


# ─── Welle 2 / t2: Update-Semantik und Migration (R14-23/24) ─────────────


def test_reset_stats_clears_counters(store):
    """R14-23: ohne Opt-out waren created_at/match_count unloeschbar."""
    pm.save_pattern({"pattern_id": "P001", "name": "x", "match_count": 7,
                     "created_at": "2026-01-01T00:00:00Z"})
    pm.increment_match_counts({"P001": 2})

    pm.save_pattern({"pattern_id": "P001", "name": "x", "reset_stats": True})

    saved = pm.get_pattern("P001")
    assert saved["match_count"] == 0
    assert saved["created_at"] != "2026-01-01T00:00:00Z"
    assert "reset_stats" not in saved


def test_update_without_opt_out_keeps_counters(store):
    pm.save_pattern({"pattern_id": "P001", "name": "x", "created_at": "2026-01-01T00:00:00Z"})
    pm.increment_match_counts({"P001": 3})
    pm.save_pattern({"pattern_id": "P001", "name": "x", "description": "neu"})
    saved = pm.get_pattern("P001")
    assert saved["match_count"] == 3
    assert saved["created_at"] == "2026-01-01T00:00:00Z"


def test_explicit_id_after_delete_gets_created_at(store):
    """R14-23: delete + save mit derselben ID verlor created_at."""
    pm.save_pattern({"pattern_id": "P001", "name": "alt"})
    pm.delete_pattern("P001")
    pm.save_pattern({"pattern_id": "P001", "name": "neu"})
    saved = pm.get_pattern("P001")
    assert saved["created_at"]
    assert saved["match_count"] == 0


def _migration_fixture(store, monkeypatch, tmp_path, payload):
    source = tmp_path / "custom_patterns.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(pm, "BUGHUNT_CUSTOM_FILE", source)
    return source


def test_migration_keeps_entries_without_id(store, monkeypatch, tmp_path):
    """R14-24: Eintraege ohne pattern_id wurden verworfen, der Marker trotzdem gesetzt."""
    _migration_fixture(store, monkeypatch, tmp_path, [
        {"pattern_id": "C001", "name": "eins"},
        {"name": "ohne id"},
        {"pattern_id": "C002", "name": "zwei"},
    ])

    assert pm.migrate_bughunt_custom_patterns() == 3

    names = [p.get("name") for p in pm.list_all_patterns()]
    assert sorted(names) == ["eins", "ohne id", "zwei"]
    assert all(p.get("pattern_id") for p in pm.list_all_patterns())
    assert pm.PATTERNS_CORE_MIGRATED.exists()


def test_migration_does_not_rewrite_when_nothing_to_do(store, monkeypatch, tmp_path):
    """R14-24: bei 0 Migrationen kein voller Store-Rewrite, Marker trotzdem."""
    pm.save_pattern({"pattern_id": "C001", "name": "eins"})
    _migration_fixture(store, monkeypatch, tmp_path, [{"pattern_id": "C001", "name": "eins"}])

    calls = []
    real = pm._save_patterns
    monkeypatch.setattr(pm, "_save_patterns", lambda p: (calls.append(1), real(p))[1])

    assert pm.migrate_bughunt_custom_patterns() == 0
    assert calls == [], "Store wurde ohne Migration neu geschrieben"
    assert pm.PATTERNS_CORE_MIGRATED.exists()


def test_migration_with_garbage_sets_partial_marker(store, monkeypatch, tmp_path):
    """R14-24 -> R15-24: verworfene Eintraege setzen den Marker jetzt mit Status.

    R14-24 liess den Marker absichtlich weg, damit ein spaeterer Lauf die
    verworfenen Eintraege nachholt. Da Nicht-Dict-Eintraege nie migrierbar
    werden, kostete das pro Lauf eine weitere Kopie der ID-losen Eintraege
    (belegt: 3 Aufrufe, 3 Kopien). Der Marker traegt den Zustand jetzt.
    """
    _migration_fixture(store, monkeypatch, tmp_path,
                       ["kaputt", {"pattern_id": "C001", "name": "eins"}])

    assert pm.migrate_bughunt_custom_patterns() == 1
    assert pm.PATTERNS_CORE_MIGRATED.exists() is True
    marker = json.loads(pm.PATTERNS_CORE_MIGRATED.read_text(encoding="utf-8"))
    assert marker["dropped"] == 1
    assert marker["status"] == "partial"
    # Neulauf ist idempotent
    assert pm.migrate_bughunt_custom_patterns() == 0
    assert pm.count_patterns() == 1
