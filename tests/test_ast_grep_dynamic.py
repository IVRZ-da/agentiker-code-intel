"""Manifest-basierte dynamische ast-grep-Sprachen (Language Packs)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest


def _write_pack(
    root: Path,
    name: str = "demo",
    *,
    ext: str = "dm",
    expando: str = "_",
    library: bytes = b"demo-library",
    manifest_override: dict | None = None,
) -> Path:
    pack = root / name
    pack.mkdir(parents=True, exist_ok=True)
    (pack / f"{name}.so").write_bytes(library)
    (pack / "sgconfig.yml").write_text(
        f"customLanguages:\n  {name}:\n    libraryPath: {name}.so\n"
        f"    extensions: [{ext}]\n    expandoChar: \"{expando}\"\n",
        encoding="utf-8",
    )
    manifest = {
        "schema": 1,
        "name": name,
        "extensions": [ext],
        "expando_char": expando,
        "library": f"{name}.so",
        "library_sha256": hashlib.sha256(library).hexdigest(),
        "config": "sgconfig.yml",
        "version": "0.1.0",
    }
    if manifest_override:
        manifest.update(manifest_override)
    (pack / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return pack


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.delenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    from code_intel.tools import ast_grep_dynamic as agd

    agd._reset_state_for_tests()
    yield tmp_path
    agd._reset_state_for_tests()


def test_availability_and_reason_follow_pack(monkeypatch, _isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    root = _isolate / "packs"
    pack = _write_pack(root, "demo")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))

    assert agd.dynamic_language_available("demo") is True
    assert agd.dynamic_language_unavailable_reason("demo") is None
    # Built-ins sind keine Packs -> altes Verhalten (kein Fehlertext)
    assert agd.dynamic_language_available("python") is False
    assert agd.dynamic_language_unavailable_reason("python") is None
    assert agd.dynamic_language_unavailable_reason("unbekannt") is None

    (pack / "demo.so").write_bytes(b"tampered")
    assert agd.dynamic_language_available("demo") is False
    reason = agd.dynamic_language_unavailable_reason("demo")
    assert reason and "sha256" in reason

    (pack / "demo.so").write_bytes(b"demo-library")
    (pack / "sgconfig.yml").unlink()
    reason_cfg = agd.dynamic_language_unavailable_reason("demo")
    assert reason_cfg and "Config" in reason_cfg


def test_ensure_registers_once_with_manifest_values(monkeypatch, _isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    root = _isolate / "packs"
    pack = _write_pack(root, "demo", ext="dm", expando="_")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))

    calls = []

    class FakeSg:
        @staticmethod
        def register_dynamic_language(mapping):
            calls.append(mapping)

    agd.ensure_dynamic_languages(FakeSg)
    assert len(calls) == 1
    entry = calls[0]["demo"]
    assert entry["library_path"] == str(pack / "demo.so")
    assert entry["extensions"] == ["dm"]
    assert entry["expando_char"] == "_"

    agd.ensure_dynamic_languages(FakeSg)
    assert len(calls) == 1


def test_ensure_skips_tampered_library(monkeypatch, _isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    root = _isolate / "packs"
    _write_pack(root, "demo")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    (root / "demo" / "demo.so").write_bytes(b"broken")
    calls = []

    class FakeSg:
        @staticmethod
        def register_dynamic_language(mapping):
            calls.append(mapping)

    agd.ensure_dynamic_languages(FakeSg)
    assert calls == []


def test_custom_language_cli_args_use_manifest_config(monkeypatch, _isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    root = _isolate / "packs"
    pack = _write_pack(root, "demo")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    monkeypatch.setattr(agd, "_cli_version", lambda _p: (0, 51, 4))
    exe = _isolate / "ast-grep"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")

    args = agd.custom_language_cli_args(str(exe), "demo")
    assert args == ["-c", str(pack / "sgconfig.yml"), "--custom-languages", "allow"]
    assert agd.custom_language_cli_args(str(exe), "python") == []
    assert agd.custom_language_cli_args(str(exe), "nope") == []

    monkeypatch.setattr(agd, "_cli_version", lambda _p: (0, 44, 0))
    args44 = agd.custom_language_cli_args(str(exe), "demo")
    assert args44 == ["-c", str(pack / "sgconfig.yml")]


def test_failed_registration_retries_on_mtime_change(monkeypatch, _isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    root = _isolate / "packs"
    pack = _write_pack(root, "demo")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    attempts = []

    class FlakySg:
        @staticmethod
        def register_dynamic_language(mapping):
            attempts.append(mapping)
            if len(attempts) == 1:
                raise RuntimeError("library temporarily locked")

    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 1
    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 1, "unveraenderter Pack darf nicht sofort neu probiert werden"

    lib = pack / "demo.so"
    stat = lib.stat()
    os.utime(lib, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 2, "mtime-Aenderung muss Retry ausloesen"
    assert "demo" not in agd._registration_failures
    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 2


def test_failed_registration_retries_after_ttl(monkeypatch, _isolate):
    from code_intel.tools import ast_grep_dynamic as agd

    root = _isolate / "packs"
    _write_pack(root, "demo")
    monkeypatch.setenv("CODE_INTEL_AST_GREP_LANGUAGE_DIRS", str(root))
    attempts = []

    class FlakySg:
        @staticmethod
        def register_dynamic_language(mapping):
            attempts.append(mapping)
            if len(attempts) == 1:
                raise RuntimeError("temporary failure")

    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 1
    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 1
    failure = agd._registration_failures["demo"]
    agd._registration_failures["demo"] = (
        failure[0] - agd._REGISTRATION_RETRY_TTL - 1.0,
        failure[1],
    )
    agd.ensure_dynamic_languages(FlakySg)
    assert len(attempts) == 2, "TTL-Ablauf muss Retry ausloesen"
    assert "demo" not in agd._registration_failures
