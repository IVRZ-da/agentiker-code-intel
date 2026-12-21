"""Plugin-eigener Skill: ``skills/SKILL.md`` ueber ``ctx.register_skill``.

Registriert als ``agentiker-code-intel:agentiker-code-intel`` (Namespace aus
dem Manifest-Namen) — portabel, unabhaengig von ``skills.external_dirs`` in
der Profil-Config.
"""

from __future__ import annotations

import logging
from pathlib import Path

from code_intel import _register_bundled_skill


class _SkillCtx:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def register_skill(self, name, path, description=""):
        self.calls.append((name, Path(path), description))


def test_bundled_skill_registered_with_existing_file():
    ctx = _SkillCtx()
    _register_bundled_skill(ctx)

    assert ctx.calls, "register_skill wurde nicht aufgerufen"
    name, path, description = ctx.calls[0]
    assert name == "agentiker-code-intel"
    assert path.name == "SKILL.md"
    assert path.is_file(), f"registrierter Skill zeigt ins Leere: {path}"
    assert "agentiker-code-intel" in description


def test_bundled_skill_missing_api_does_not_raise(caplog):
    """Aeltere Hermes-Version ohne register_skill: Warnung, kein raise."""

    class _OldCtx:
        pass

    with caplog.at_level(logging.WARNING, logger="agentiker_code_intel"):
        _register_bundled_skill(_OldCtx())  # kein raise

    assert any("register_skill" in rec.getMessage() for rec in caplog.records)


def test_bundled_skill_registration_error_is_swallowed():
    """Eine kaputte Registrierung darf den Plugin-Load nicht brechen."""

    class _BadCtx:
        def register_skill(self, name, path, description=""):
            raise RuntimeError("boom")

    _register_bundled_skill(_BadCtx())  # kein raise
