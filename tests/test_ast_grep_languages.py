"""Generischer Language-Pack-Loader (manifest-basierte ast-grep-Sprachen)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest


def _write_pack(
    root: Path,
    name: str = "demo",
    *,
    library: bytes = b"fake-library-bytes",
    config: str | None = None,
    extra: dict | None = None,
    manifest_override: dict | None = None,
) -> Path:
    pack = root / name
    pack.mkdir(parents=True, exist_ok=True)
    (pack / f"{name}.so").write_bytes(library)
    if config is None:
        config = (
            f"customLanguages:\n  {name}:\n    libraryPath: {name}.so\n"
            f"    extensions: [dm]\n    expandoChar: \"_\"\n"
        )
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
    if extra:
        manifest.update(extra)
    if manifest_override:
        manifest.update(manifest_override)
    (pack / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return pack


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    monkeypatch.delenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    from code_intel.tools import ast_grep_languages as agl

    yield agl


def test_discover_from_env_root_children(tmp_path, monkeypatch, _isolate_env):
    agl = _isolate_env
    root = tmp_path / "packs"
    _write_pack(root, "demo", extra={"description": "Demo language"})
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    specs, errors = agl.discover_packs()
    assert errors == []
    spec = specs["demo"]
    assert spec.name == "demo"
    assert spec.extensions == ("dm",)
    assert spec.expando_char == "_"
    assert spec.library_path == root / "demo" / "demo.so"
    assert spec.config_path == root / "demo" / "sgconfig.yml"
    assert spec.manifest_path == root / "demo" / "manifest.json"
    assert spec.description == "Demo language"
    assert agl.pack_error(spec) is None
    assert agl.get_pack("demo") == spec


def test_roots_may_point_directly_at_manifest(tmp_path, _isolate_env):
    agl = _isolate_env
    pack = _write_pack(tmp_path / "packs", "demo")
    manifest = pack / "manifest.json"
    specs, errors = agl.discover_packs(roots=[manifest])
    assert errors == []
    assert "demo" in specs


def test_env_overrides_default_and_default_is_xdg(tmp_path, monkeypatch, _isolate_env):
    agl = _isolate_env
    default_root = tmp_path / "xdg" / "code-intel" / "ast-grep-languages"
    _write_pack(default_root, "default_pack")
    root = tmp_path / "envpacks"
    _write_pack(root, "env_pack")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    specs, errors = agl.discover_packs()
    assert errors == []
    assert set(specs) == {"env_pack"}
    # ohne Env wird das XDG-Default-Verzeichnis benutzt
    monkeypatch.delenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS")
    specs2, errors2 = agl.discover_packs()
    assert errors2 == []
    assert set(specs2) == {"default_pack"}


def test_invalid_manifest_is_skipped_with_error(tmp_path, _isolate_env):
    agl = _isolate_env
    root = tmp_path / "packs"
    _write_pack(root, "bad", manifest_override={"schema": 2})
    _write_pack(root, "badpath", manifest_override={"library": "../escape.so"})
    _write_pack(root, "badname", manifest_override={"name": "Bad Name"})
    bad_json = root / "broken"
    bad_json.mkdir()
    (bad_json / "manifest.json").write_text("{", encoding="utf-8")
    specs, errors = agl.discover_packs(roots=[root])
    assert specs == {}
    joined = "\n".join(errors)
    assert "schema muss" in joined
    assert "library ist kein sicherer relativer Pfad" in joined
    assert "ungueltiger name" in joined
    assert "Manifest unlesbar" in joined


def test_duplicate_language_name_reported_first_wins(tmp_path, _isolate_env):
    agl = _isolate_env
    root1 = tmp_path / "r1"
    root2 = tmp_path / "r2"
    _write_pack(root1, "demo", extra={"version": "0.1.0"})
    _write_pack(root2, "demo", extra={"version": "0.2.0"})
    specs, errors = agl.discover_packs(roots=[root1, root2])
    assert specs["demo"].version == "0.1.0"
    assert specs["demo"].manifest_path == root1 / "demo" / "manifest.json"
    assert any("doppelte Sprache 'demo'" in err for err in errors)


def test_pack_error_missing_files_and_sha_mismatch(tmp_path, _isolate_env):
    agl = _isolate_env
    pack = _write_pack(tmp_path / "packs", "demo")
    specs, _ = agl.discover_packs(roots=[pack.parent])
    spec = specs["demo"]
    assert agl.pack_error(spec) is None

    (pack / "demo.so").write_bytes(b"tampered")
    tampered = agl.pack_error(spec)
    assert tampered and "sha256" in tampered

    (pack / "demo.so").unlink()
    missing = agl.pack_error(spec)
    assert missing and "fehlt" in missing

    (pack / "demo.so").write_bytes(b"fake-library-bytes")
    (pack / "sgconfig.yml").unlink()
    missing_cfg = agl.pack_error(spec)
    assert missing_cfg and "Config" in missing_cfg


def test_optional_rules_dir_and_outline(tmp_path, _isolate_env):
    agl = _isolate_env
    root = tmp_path / "packs"
    pack = _write_pack(
        root,
        "demo",
        extra={"rules_dir": "rules", "outline": "outline/demo.yml"},
    )
    specs, errors = agl.discover_packs(roots=[root])
    # deklarierte optionale Pfade muessen existieren
    assert specs == {}
    assert any("rules_dir fehlt" in err for err in errors)
    (pack / "rules").mkdir()
    (pack / "outline").mkdir()
    (pack / "outline" / "demo.yml").write_text("language: demo\n", encoding="utf-8")
    specs, errors = agl.discover_packs(roots=[root])
    assert errors == []
    spec = specs["demo"]
    assert spec.rules_dir == pack / "rules"
    assert spec.outline_path == pack / "outline" / "demo.yml"
    assert agl.pack_error(spec) is None
