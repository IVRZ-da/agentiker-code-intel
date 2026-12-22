"""Tests fuer den Settings-Resolver (``code_intel._settings``).

Deckt die Vertraege ab, auf die sich Hooks, Dashboard-API und plugin.yaml stuetzen:

* Precedence: Umgebungsvariable > ``plugins.entries.agentiker-code-intel.settings``
  in ``$HERMES_HOME/config.yaml`` > Default.
* Defaults entsprechen dem bisherigen Verhalten (Guards an, log_level WARNING,
  backup_dir None).
* Der Resolver wirft nie — kaputtes YAML, falsche Typen, fehlende Datei -> Default.
* Der config.yaml-Cache folgt mtime/size (Aenderung wirkt beim naechsten Aufruf).
* ``plugin.yaml`` -> ``config_schema`` und ``SETTINGS`` bleiben deckungsgleich.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest
import yaml

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

ALL_ENV = (
    "CODE_INTEL_GREP_GUARD",
    "CODE_INTEL_READ_FILE_GUARD",
    "CODE_INTEL_SEARCH_FILES_GUARD",
    "CODE_INTEL_LOG_LEVEL",
    "CODE_INTEL_BACKUP_DIR",
)


@pytest.fixture()
def settings_mod(tmp_path, monkeypatch):
    """Frischer Resolver mit leerem HERMES_HOME (kein Zugriff auf die echte config.yaml)."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for key in ALL_ENV:
        monkeypatch.delenv(key, raising=False)
    mod = importlib.import_module("code_intel._settings")
    mod.reset_cache()
    return mod


def _write_config(home: Path, settings: dict | None) -> Path:
    path = home / "config.yaml"
    data = {"plugins": {"entries": {"agentiker-code-intel": {"settings": settings or {}}}}}
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


# ─── Defaults ───────────────────────────────────────────────────────────────


def test_defaults_match_legacy_behaviour(settings_mod):
    assert settings_mod.get_setting("grep_guard") is True
    assert settings_mod.get_setting("read_file_guard") is True
    assert settings_mod.get_setting("search_files_guard") is True
    assert settings_mod.get_setting("log_level") == "WARNING"
    assert settings_mod.get_setting("backup_dir") is None


def test_sources_default_without_env_and_config(settings_mod):
    assert settings_mod.setting_source("grep_guard") == "default"
    assert settings_mod.setting_source("log_level") == "default"


def test_missing_config_file_is_fine(settings_mod, tmp_path):
    assert not (tmp_path / "config.yaml").exists()
    assert settings_mod.get_setting("grep_guard") is True


def test_unknown_setting_raises(settings_mod):
    with pytest.raises(KeyError):
        settings_mod.get_setting("gibts_nicht")


# ─── Env ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw,expected", [
    ("0", False), ("false", False), ("OFF", False), ("no", False),
    ("1", True), ("true", True), ("on", True), ("yes", True), ("irgendwas", True),
])
def test_env_bool_uses_legacy_semantics(settings_mod, monkeypatch, raw, expected):
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", raw)
    assert settings_mod.get_setting("grep_guard") is expected
    assert settings_mod.setting_source("grep_guard") == "env"


def test_env_wins_over_config(settings_mod, tmp_path, monkeypatch):
    _write_config(tmp_path, {"grep_guard": False})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is False
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "1")
    assert settings_mod.get_setting("grep_guard") is True
    assert settings_mod.setting_source("grep_guard") == "env"


def test_empty_env_falls_through_to_config(settings_mod, tmp_path, monkeypatch):
    _write_config(tmp_path, {"grep_guard": False})
    settings_mod.reset_cache()
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "")
    assert settings_mod.get_setting("grep_guard") is False
    assert settings_mod.setting_source("grep_guard") == "config"


# ─── config.yaml ────────────────────────────────────────────────────────────


def test_config_value_used_when_env_unset(settings_mod, tmp_path):
    _write_config(tmp_path, {"grep_guard": False, "read_file_guard": False})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is False
    assert settings_mod.get_setting("read_file_guard") is False
    assert settings_mod.get_setting("search_files_guard") is True
    assert settings_mod.setting_source("grep_guard") == "config"


def test_config_bool_as_string_is_coerced(settings_mod, tmp_path):
    _write_config(tmp_path, {"grep_guard": "off"})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is False


def test_invalid_config_type_falls_back_to_default(settings_mod, tmp_path):
    _write_config(tmp_path, {"grep_guard": {"nested": 1}, "log_level": 42})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is True
    assert settings_mod.get_setting("log_level") == "WARNING"
    assert settings_mod.setting_source("grep_guard") == "default"


def test_log_level_is_uppercased_and_validated(settings_mod, tmp_path):
    _write_config(tmp_path, {"log_level": "debug"})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("log_level") == "DEBUG"
    _write_config(tmp_path, {"log_level": "laut"})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("log_level") == "WARNING"


def test_backup_dir_empty_string_means_default(settings_mod, tmp_path):
    _write_config(tmp_path, {"backup_dir": "   "})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("backup_dir") is None
    _write_config(tmp_path, {"backup_dir": "/tmp/backups"})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("backup_dir") == "/tmp/backups"


def test_broken_yaml_falls_back_to_default(settings_mod, tmp_path):
    (tmp_path / "config.yaml").write_text("plugins: [kaputt\n  :::\n", encoding="utf-8")
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is True


def test_cache_follows_mtime_and_size(settings_mod, tmp_path):
    _write_config(tmp_path, {"grep_guard": True})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is True
    # inhaltlich gleiche Laenge, aber mtime/size-Wechsel muss greifen
    path = _write_config(tmp_path, {"grep_guard": False})
    import os

    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert settings_mod.get_setting("grep_guard") is False


def test_config_of_other_plugin_is_ignored(settings_mod, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({"plugins": {"entries": {
        "anderes-plugin": {"settings": {"grep_guard": False}},
    }}}), encoding="utf-8")
    settings_mod.reset_cache()
    assert settings_mod.get_setting("grep_guard") is True


# ─── describe / validate / schema ───────────────────────────────────────────


def test_describe_lists_every_setting_with_value_and_source(settings_mod, tmp_path, monkeypatch):
    _write_config(tmp_path, {"read_file_guard": False})
    settings_mod.reset_cache()
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", "/srv/bk")
    described = settings_mod.describe()
    assert set(described) == set(settings_mod.SETTINGS)
    assert described["read_file_guard"]["value"] is False
    assert described["read_file_guard"]["source"] == "config"
    assert described["backup_dir"]["value"] == "/srv/bk"
    assert described["backup_dir"]["source"] == "env"
    assert described["grep_guard"]["source"] == "default"
    assert described["log_level"]["live"] is False
    assert described["grep_guard"]["live"] is True
    assert described["log_level"]["choices"] == ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def test_validate_accepts_and_rejects(settings_mod):
    assert settings_mod.validate("grep_guard", False) is False
    assert settings_mod.validate("grep_guard", "0") is False
    assert settings_mod.validate("log_level", "info") == "INFO"
    assert settings_mod.validate("backup_dir", "") is None
    with pytest.raises(ValueError):
        settings_mod.validate("log_level", "laut")
    with pytest.raises(ValueError):
        settings_mod.validate("grep_guard", ["nein"])
    with pytest.raises(KeyError):
        settings_mod.validate("gibts_nicht", True)


def test_validate_bool_is_strict_while_env_stays_legacy(settings_mod, monkeypatch):
    # Schreiben ueber die API: nur echte Bool-Texte/0/1, kein "nein" -> True
    for raw, expected in [(True, True), (False, False), (1, True), (0, False),
                          ("1", True), ("true", True), ("ON", True), ("yes", True),
                          ("0", False), ("false", False), ("Off", False), ("no", False)]:
        assert settings_mod.validate("grep_guard", raw) is expected, raw
    for raw in ("nein", "flase", "disabled", 2, -1, None, ["true"], {"a": 1}):
        with pytest.raises(ValueError):
            settings_mod.validate("grep_guard", raw)
    # Lesen aus env bleibt tolerant (Legacy: alles ausser 0/false/off/no ist an)
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "irgendwas")
    assert settings_mod.get_setting("grep_guard") is True


def test_log_level_null_is_not_a_value(settings_mod, tmp_path):
    _write_config(tmp_path, {"log_level": None})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("log_level") == "WARNING"
    assert settings_mod.setting_source("log_level") == "default"
    with pytest.raises(ValueError):
        settings_mod.validate("log_level", None)
    with pytest.raises(ValueError):
        settings_mod.validate("log_level", "  ")


def test_backup_dir_validation_and_expand(settings_mod):
    assert settings_mod.validate("backup_dir", None) is None
    assert settings_mod.validate("backup_dir", "/tmp/bk/") == "/tmp/bk"
    assert settings_mod.validate("backup_dir", "~/bk") == os.path.join(os.path.expanduser("~"), "bk")
    for raw in ("relativ/pfad", "/tmp/a\x00b", "/tmp/a\nb", 42, ["/tmp"]):
        with pytest.raises(ValueError):
            settings_mod.validate("backup_dir", raw)


def test_backup_dir_in_config_expands_user(settings_mod, tmp_path):
    _write_config(tmp_path, {"backup_dir": "~/meine-backups"})
    settings_mod.reset_cache()
    assert settings_mod.get_setting("backup_dir") == os.path.join(os.path.expanduser("~"), "meine-backups")


def test_config_path_strips_and_expands_hermes_home(settings_mod, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", "   ")
    assert settings_mod.config_path() == Path.home() / ".hermes" / "config.yaml"
    monkeypatch.setenv("HERMES_HOME", "~/alt-home")
    assert settings_mod.config_path() == Path(os.path.expanduser("~")) / "alt-home" / "config.yaml"
    monkeypatch.setenv("HERMES_HOME", "/srv/hermes")
    assert settings_mod.config_path() == Path("/srv/hermes/config.yaml")


def test_plugin_yaml_config_schema_matches_registry(settings_mod):
    manifest = yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"))
    schema = manifest["config_schema"]
    assert set(schema) == set(settings_mod.SETTINGS)
    for key, spec in settings_mod.SETTINGS.items():
        entry = schema[key]
        assert entry["type"] == spec["type"], key
        assert str(entry.get("description") or "").strip(), key
        if spec["default"] is not None:
            assert entry.get("default") == spec["default"], key
    assert settings_mod.schema()["log_level"]["default"] == "WARNING"
