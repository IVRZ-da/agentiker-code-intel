"""Robustheit der Language Packs: Config-Inhalt, negative Registrierung."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import pytest

from code_intel.tools import ast_grep_dynamic as agd
from code_intel.tools.ast_grep_languages import discover_packs, pack_error


VALID_CONFIG = (
    "customLanguages:\n"
    "  demo:\n"
    "    libraryPath: demo.so\n"
    "    extensions: [dm]\n"
    "    expandoChar: \"_\"\n"
)


def _write_pack(
    root: Path,
    *,
    config: str = VALID_CONFIG,
    name: str = "demo",
) -> Path:
    pack = root / name
    pack.mkdir(parents=True, exist_ok=True)
    library = b"demo-library-bytes"
    (pack / f"{name}.so").write_bytes(library)
    (pack / "sgconfig.yml").write_text(config, encoding="utf-8")
    manifest = {
        "schema": 1,
        "name": name,
        "extensions": ["dm"],
        "expando_char": "_",
        "library": f"{name}.so",
        "library_sha256": hashlib.sha256(library).hexdigest(),
        "config": "sgconfig.yml",
        "version": "0.1.0",
    }
    (pack / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return pack


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.delenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    agd._reset_state_for_tests()


def _spec(root: Path):
    specs, errors = discover_packs([root])
    assert not errors, errors
    assert "demo" in specs
    return specs["demo"]


def test_valid_pack_has_no_error(tmp_path) -> None:
    root = tmp_path / "valid"
    _write_pack(root)
    assert pack_error(_spec(root)) is None


@pytest.mark.parametrize(
    ("config", "needle"),
    [
        ("customLanguages: {}\n", "definiert customLanguages.demo nicht"),
        ("customLanguages:\n  demo:\n    libraryPath: demo.so\n"
         "    extensions: [dm]\n    expandoChar: \"µ\"\n", "expandoChar"),
        ("customLanguages:\n  demo:\n    libraryPath: demo.so\n"
         "    extensions: [zz]\n    expandoChar: \"_\"\n", "extensions"),
        ("customLanguages:\n  demo:\n    libraryPath: other.so\n"
         "    extensions: [dm]\n    expandoChar: \"_\"\n", "libraryPath"),
        ("customLanguages:\n  demo:\n    libraryPath: demo.so\n"
         "    extensions: [dm]\n    expandoChar: \"_\"\n"
         "    languageSymbol: tree_sitter_other\n", "languageSymbol"),
        ("customLanguages: [\n", "unlesbar"),
        ("foo: bar\n", "definiert customLanguages.demo nicht"),
    ],
)
def test_config_content_mismatch_is_reported(tmp_path, config, needle) -> None:
    root = tmp_path / "bad"
    _write_pack(root, config=config)
    problem = pack_error(_spec(root))
    assert problem is not None
    assert needle in problem


def test_registration_failure_is_cached_and_logged_once(monkeypatch, tmp_path, caplog) -> None:
    root = tmp_path / "packs"
    _write_pack(root)
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))

    class FakeSg:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def register_dynamic_language(self, mapping: dict) -> None:
            self.calls.append(mapping)
            raise RuntimeError("boom")

    fake = FakeSg()
    with caplog.at_level(logging.WARNING):
        agd.ensure_dynamic_languages(fake)
        agd.ensure_dynamic_languages(fake)
    assert len(fake.calls) == 1
    assert "demo" in agd._registration_failures
    warnings = [r for r in caplog.records if "nicht registrierbar" in r.getMessage()]
    assert len(warnings) == 1
    # Reset erlaubt einen erneuten Versuch (z.B. nach Pack-Fix im Prozess).
    agd._reset_state_for_tests()
    with caplog.at_level(logging.WARNING):
        agd.ensure_dynamic_languages(fake)
    assert len(fake.calls) == 2


def test_successful_registration_is_cached(monkeypatch, tmp_path) -> None:
    root = tmp_path / "packs"
    _write_pack(root)
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))

    class FakeSg:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def register_dynamic_language(self, mapping: dict) -> None:
            self.calls.append(mapping)

    fake = FakeSg()
    agd.ensure_dynamic_languages(fake)
    agd.ensure_dynamic_languages(fake)
    assert len(fake.calls) == 1
    entry = fake.calls[0]["demo"]
    assert entry["extensions"] == ["dm"]
    assert entry["expando_char"] == "_"
    assert "demo" in agd._registered
