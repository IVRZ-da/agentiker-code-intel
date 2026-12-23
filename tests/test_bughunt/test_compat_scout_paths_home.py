"""Nutzdaten liegen pro Profil unter ``<hermes-home>/plugin-data/agentiker-code-intel``.

Review #157391 Punkt 4: die Wurzel war hartkodiert auf ``~/.hermes/data/scout``,
damit teilten sich alle Profile einen Store und ``HERMES_HOME`` war wirkungslos.
"""

from __future__ import annotations

from pathlib import Path

from code_intel.bughunt._compat import paths as _paths


def test_data_root_follows_hermes_home(monkeypatch, tmp_path):
    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    expected = (tmp_path / "plugin-data" / "agentiker-code-intel").resolve()
    assert _paths.resolve_data_root() == expected


def test_explicit_env_still_wins(monkeypatch, tmp_path):
    monkeypatch.setenv(_paths.ENV_DATA_DIR, str(tmp_path / "custom"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    assert _paths.resolve_data_root() == (tmp_path / "custom").resolve()


def test_default_without_env_is_plugin_data(monkeypatch):
    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.delenv("HERMES_HOME", raising=False)
    root = _paths.resolve_data_root()
    assert root.name == "agentiker-code-intel"
    assert root.parent.name == "plugin-data"


def test_legacy_root_is_not_used_as_default(monkeypatch):
    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.delenv("HERMES_HOME", raising=False)
    assert _paths.resolve_data_root() != _paths.LEGACY_ROOT


def test_migration_moves_legacy_store(monkeypatch, tmp_path):
    legacy = tmp_path / "legacy-scout"
    (legacy / "bughunt" / "sessions").mkdir(parents=True)
    (legacy / "bughunt" / "sessions" / "s1.json").write_text("{}", encoding="utf-8")
    new_root = tmp_path / "plugin-data" / "agentiker-code-intel"

    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(_paths, "LEGACY_ROOT", legacy)
    monkeypatch.setattr(_paths, "DATA_ROOT", new_root)

    moved = _paths.migrate_legacy_root()
    assert moved == new_root
    assert (new_root / "bughunt" / "sessions" / "s1.json").exists()
    assert legacy.exists(), "Quelle bleibt als Archiv (Kopie, kein Move)"


def test_migration_merges_into_existing_root(monkeypatch, tmp_path):
    """Ziel existiert bereits (z. B. vom ersten Start mit neuem Code) — dann wurde bisher
    NICHTS migriert: der ganze Legacy-Store blieb unsichtbar, ohne Warnung.
    """
    legacy = tmp_path / "legacy-scout"
    (legacy / "bughunt" / "sessions").mkdir(parents=True)
    (legacy / "bughunt" / "sessions" / "alt.json").write_text('{"a": 1}', encoding="utf-8")
    new_root = tmp_path / "plugin-data" / "agentiker-code-intel"
    (new_root / "bughunt" / "sessions").mkdir(parents=True)
    (new_root / "bughunt" / "sessions" / "neu.json").write_text('{"b": 2}', encoding="utf-8")

    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(_paths, "LEGACY_ROOT", legacy)
    monkeypatch.setattr(_paths, "DATA_ROOT", new_root)

    merged = _paths.migrate_legacy_root()

    assert merged == new_root
    assert (new_root / "bughunt" / "sessions" / "alt.json").exists(), "Legacy-Session blieb liegen"
    assert (new_root / "bughunt" / "sessions" / "neu.json").read_text(encoding="utf-8") == '{"b": 2}'
    assert (legacy / "bughunt" / "sessions" / "alt.json").exists(), "Quelle bleibt erhalten (Kopie)"


def test_migration_does_not_overwrite_newer_session(monkeypatch, tmp_path):
    """Gleichnamige Datei im Ziel gewinnt — sie ist die neuere Quelle."""
    legacy = tmp_path / "legacy-scout"
    (legacy / "bughunt" / "sessions").mkdir(parents=True)
    (legacy / "bughunt" / "sessions" / "gleich.json").write_text('{"alt": true}', encoding="utf-8")
    new_root = tmp_path / "plugin-data" / "agentiker-code-intel"
    (new_root / "bughunt" / "sessions").mkdir(parents=True)
    (new_root / "bughunt" / "sessions" / "gleich.json").write_text('{"neu": true}', encoding="utf-8")

    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(_paths, "LEGACY_ROOT", legacy)
    monkeypatch.setattr(_paths, "DATA_ROOT", new_root)

    _paths.migrate_legacy_root()

    assert (new_root / "bughunt" / "sessions" / "gleich.json").read_text(encoding="utf-8") == '{"neu": true}'


def test_migration_with_existing_root_is_idempotent(monkeypatch, tmp_path):
    legacy = tmp_path / "legacy-scout"
    (legacy / "bughunt" / "sessions").mkdir(parents=True)
    (legacy / "bughunt" / "sessions" / "s1.json").write_text("{}", encoding="utf-8")
    new_root = tmp_path / "plugin-data" / "agentiker-code-intel"
    new_root.mkdir(parents=True)

    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(_paths, "LEGACY_ROOT", legacy)
    monkeypatch.setattr(_paths, "DATA_ROOT", new_root)

    assert _paths.migrate_legacy_root() == new_root
    assert _paths.migrate_legacy_root() is None


def test_migration_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.delenv(_paths.ENV_DATA_DIR, raising=False)
    monkeypatch.delenv(_paths.ENV_DATA_DIR_LEGACY, raising=False)
    monkeypatch.setattr(_paths, "LEGACY_ROOT", tmp_path / "missing")
    monkeypatch.setattr(_paths, "DATA_ROOT", tmp_path / "new")
    assert _paths.migrate_legacy_root() is None


def test_migration_respects_explicit_env(monkeypatch, tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    monkeypatch.setenv(_paths.ENV_DATA_DIR, str(tmp_path / "explicit"))
    monkeypatch.setattr(_paths, "LEGACY_ROOT", legacy)
    monkeypatch.setattr(_paths, "DATA_ROOT", tmp_path / "new")
    assert _paths.migrate_legacy_root() is None
    assert legacy.exists()


def test_no_hardcoded_legacy_path_in_module_source():
    source = Path(_paths.__file__).read_text(encoding="utf-8")
    # R5-20: Der alte Pfad darf gar nicht mehr hartkodiert sein — er wird aus
    # _hermes_home() abgeleitet, sonst migriert ein fremdes Profil den Store
    # des Default-Profils und loescht ihn dort.
    assert 'Path.home() / ".hermes" / "data" / "scout"' not in source
    assert "plugin-data" in source
    assert "def legacy_root()" in source
