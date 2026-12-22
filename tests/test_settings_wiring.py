"""Tests fuer die Verdrahtung der Settings in Hooks, Logging und Backups.

Belegt, dass die Guards/Logger/Backup-Pfade ueber ``_settings`` laufen und nicht
mehr direkt an ``os.environ`` haengen:

* Master-Schalter ``grep_guard`` aus = alle drei Guards aus.
* Einzelne Guards aus config.yaml schalten nur sich selbst.
* Umgebungsvariable gewinnt weiter (Legacy, Tests, CLI-Override).
* config.yaml-Aenderung wirkt ohne Neustart (mtime-Cache).
* ``setup_logger`` und ``backup_file`` ziehen ihren Wert aus derselben Quelle.
"""

from __future__ import annotations

import importlib
import logging
import os
import sys
from pathlib import Path

import pytest
import yaml

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

ENV_KEYS = (
    "CODE_INTEL_GREP_GUARD",
    "CODE_INTEL_READ_FILE_GUARD",
    "CODE_INTEL_SEARCH_FILES_GUARD",
    "CODE_INTEL_LOG_LEVEL",
    "CODE_INTEL_BACKUP_DIR",
)


@pytest.fixture()
def wired(tmp_path, monkeypatch):
    """Frischer Resolver + leeres HERMES_HOME; alle CODE_INTEL_*-Env-Variablen weg."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    settings_mod = importlib.import_module("code_intel._settings")
    settings_mod.reset_cache()
    hooks = importlib.import_module("code_intel.hooks")
    logging_mod = importlib.import_module("code_intel._logging")
    offsets = importlib.import_module("code_intel._offsets")
    return {"settings": settings_mod, "hooks": hooks, "logging": logging_mod,
            "offsets": offsets, "home": tmp_path}


def _write_config(home: Path, settings: dict) -> Path:
    path = home / "config.yaml"
    path.write_text(yaml.safe_dump({"plugins": {"entries": {
        "agentiker-code-intel": {"settings": settings},
    }}}, allow_unicode=True), encoding="utf-8")
    st = path.stat()
    # mtime explizit bewegen: gleiche Sekunde + gleiche Groesse ist sonst kein Cache-Treffer-Test
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    return path


# ─── Guards ─────────────────────────────────────────────────────────────────


def test_defaults_keep_all_guards_on(wired):
    hooks = wired["hooks"]
    assert hooks._guard_enabled() is True
    assert hooks._read_file_guard_enabled() is True
    assert hooks._search_files_guard_enabled() is True


def test_master_switch_off_disables_all_guards(wired):
    _write_config(wired["home"], {"grep_guard": False})
    wired["settings"].reset_cache()
    hooks = wired["hooks"]
    assert hooks._guard_enabled() is False
    assert hooks._read_file_guard_enabled() is False
    assert hooks._search_files_guard_enabled() is False


def test_single_guard_off_leaves_others_on(wired):
    _write_config(wired["home"], {"read_file_guard": False})
    wired["settings"].reset_cache()
    hooks = wired["hooks"]
    assert hooks._guard_enabled() is True
    assert hooks._read_file_guard_enabled() is False
    assert hooks._search_files_guard_enabled() is True


def test_env_still_wins_over_config(wired, monkeypatch):
    _write_config(wired["home"], {"grep_guard": True})
    wired["settings"].reset_cache()
    monkeypatch.setenv("CODE_INTEL_GREP_GUARD", "0")
    hooks = wired["hooks"]
    assert hooks._guard_enabled() is False
    assert hooks._read_file_guard_enabled() is False


def test_config_change_is_live_without_restart(wired):
    hooks = wired["hooks"]
    assert hooks._guard_enabled() is True
    _write_config(wired["home"], {"grep_guard": False})
    assert hooks._guard_enabled() is False
    _write_config(wired["home"], {"grep_guard": True})
    assert hooks._guard_enabled() is True


# ─── Logging ────────────────────────────────────────────────────────────────


def test_setup_logger_uses_config_level(wired):
    _write_config(wired["home"], {"log_level": "ERROR"})
    wired["settings"].reset_cache()
    logger = wired["logging"].setup_logger("code_intel_test_wiring_logger")
    assert logger.level == logging.ERROR


def test_setup_logger_env_wins(wired, monkeypatch):
    _write_config(wired["home"], {"log_level": "ERROR"})
    wired["settings"].reset_cache()
    monkeypatch.setenv("CODE_INTEL_LOG_LEVEL", "debug")
    logger = wired["logging"].setup_logger("code_intel_test_wiring_logger_env")
    assert logger.level == logging.DEBUG


def test_setup_logger_default_is_warning(wired):
    logger = wired["logging"].setup_logger("code_intel_test_wiring_logger_default")
    assert logger.level == logging.WARNING


# ─── Backups ────────────────────────────────────────────────────────────────


def test_backup_file_uses_config_backup_dir(wired, tmp_path):
    target_dir = tmp_path / "meine-backups"
    _write_config(wired["home"], {"backup_dir": str(target_dir)})
    wired["settings"].reset_cache()
    source = tmp_path / "quelle.py"
    source.write_text("x = 1\n", encoding="utf-8")
    result = wired["offsets"].backup_file(str(source))
    assert result is not None
    assert Path(result).parent == target_dir
    assert Path(result).read_text(encoding="utf-8") == "x = 1\n"


def test_backup_file_env_still_wins(wired, tmp_path, monkeypatch):
    env_dir = tmp_path / "env-backups"
    _write_config(wired["home"], {"backup_dir": str(tmp_path / "config-backups")})
    wired["settings"].reset_cache()
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(env_dir))
    source = tmp_path / "quelle2.py"
    source.write_text("y = 2\n", encoding="utf-8")
    result = wired["offsets"].backup_file(str(source))
    assert result is not None
    assert Path(result).parent == env_dir
