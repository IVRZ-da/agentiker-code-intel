"""Dynamic (custom) ast-grep languages — manifest-based Language Packs.

ast-grep ships a fixed set of built-in languages. Custom languages (first
pack: Rattle) come from external Language Packs discovered via
``tools.ast_grep_languages`` (manifest.json + compiled shared library +
sgconfig.yml). No custom language is bundled in code_intel anymore.

Measured contract (ast-grep CLI 0.51.4, ast-grep-py 0.51.1, 2026-12-19):
- Python API: ``register_dynamic_language({"<name>": {"library_path": ...,
  "extensions": [...], "expando_char": ...}})`` once per process before the
  first ``SgRoot(src, "<name>")``. ``extensions`` is a required field.
- CLI: ``ast-grep run -c <sgconfig.yml> --lang <name> ...``. The relative
  ``libraryPath`` is resolved against the config file. CLI >= 0.50 refuses
  custom native libraries unless ``--custom-languages allow`` is passed
  (``trust`` only works interactively).

State is per process. Registration is attempted lazily; a missing or invalid
pack is an honest error at the call site (``pack_error``), never a crash or a
silent zero-match run. CLI-Version und Feature-Probe sind an Pfad + mtime
gecacht: ein CLI-Upgrade im laufenden Prozess wird beim naechsten Aufruf
erkannt.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

from .ast_grep_languages import discover_packs, get_pack, pack_error

logger = logging.getLogger(__name__)

_TRUST_FLAG_SINCE = (0, 50, 0)

_registered: set[str] = set()
_REGISTRATION_RETRY_TTL = 300.0
_RegistrationFingerprint = Tuple[Optional[int], Optional[int], Optional[int]]
_registration_failures: Dict[str, Tuple[float, _RegistrationFingerprint]] = {}
_CliCacheKey = Tuple[str, Optional[int]]
_cli_versions: Dict[_CliCacheKey, Optional[Tuple[int, int, int]]] = {}
_cli_features: Dict[_CliCacheKey, bool] = {}
_VERSION_RE = re.compile(r"ast-grep\s+(\d+)\.(\d+)\.(\d+)")


def dynamic_language_available(language: str) -> bool:
    """True, wenn die Sprache ein vollstaendiges Language Pack hat."""
    spec = get_pack(language)
    return spec is not None and pack_error(spec) is None


def dynamic_language_unavailable_reason(language: str) -> Optional[str]:
    """None fuer Built-ins/verfuegbare Packs, sonst der Pack-Fehlertext."""
    spec = get_pack(language)
    if spec is None:
        return None
    return pack_error(spec)


def _pack_fingerprint(spec: Any) -> _RegistrationFingerprint:
    """mtime-Fingerabdruck von Manifest, Library und Config."""
    parts: List[Optional[int]] = []
    for path in (spec.manifest_path, spec.library_path, spec.config_path):
        try:
            parts.append(path.stat().st_mtime_ns)
        except OSError:
            parts.append(None)
    return (parts[0], parts[1], parts[2])


def ensure_dynamic_languages(sg_module: Any) -> None:
    """Registriert alle verfuegbaren Packs in der Python-API (idempotent)."""
    specs, errors = discover_packs()
    for err in errors:
        logger.warning("ast-grep: Language-Pack uebersprungen: %s", err)
    for language, spec in specs.items():
        if language in _registered:
            continue
        problem = pack_error(spec)
        if problem:
            logger.debug("ast-grep: dynamische Sprache %s nicht verfuegbar: %s", language, problem)
            continue
        fingerprint = _pack_fingerprint(spec)
        failed = _registration_failures.get(language)
        if failed is not None:
            failed_at, failed_fp = failed
            if (
                failed_fp == fingerprint
                and (time.monotonic() - failed_at) < _REGISTRATION_RETRY_TTL
            ):
                continue
            _registration_failures.pop(language, None)
        entry: Dict[str, Any] = {
            "library_path": str(spec.library_path),
            "extensions": list(spec.extensions),
        }
        if spec.expando_char:
            entry["expando_char"] = spec.expando_char
        try:
            sg_module.register_dynamic_language({language: entry})
        except Exception as exc:  # noqa: BLE001 — Bibliothek wirft beliebig
            _registration_failures[language] = (time.monotonic(), fingerprint)
            logger.warning(
                "ast-grep: dynamische Sprache %s nicht registrierbar: %s", language, exc
            )
            continue
        _registration_failures.pop(language, None)
        _registered.add(language)


def parse_cli_version(banner: str) -> Optional[Tuple[int, int, int]]:
    """Liest ``ast-grep X.Y.Z`` aus der --version-Ausgabe."""
    m = _VERSION_RE.search(banner or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _cli_cache_key(sg_path: str) -> _CliCacheKey:
    """Cache-Schluessel aus Pfad + mtime; ein Binary-Upgrade invalidiert."""
    try:
        mtime_ns: Optional[int] = os.stat(sg_path).st_mtime_ns
    except OSError:
        mtime_ns = None
    return (sg_path, mtime_ns)


def _cli_version(sg_path: str) -> Optional[Tuple[int, int, int]]:
    key = _cli_cache_key(sg_path)
    if key in _cli_versions:
        return _cli_versions[key]
    version: Optional[Tuple[int, int, int]] = None
    try:
        result = subprocess.run(
            [sg_path, "--version"], capture_output=True, text=True, timeout=5
        )
        version = parse_cli_version(f"{result.stdout or ''}{result.stderr or ''}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("ast-grep: Version von %s nicht lesbar: %s", sg_path, exc)
    _cli_versions[key] = version
    return version


def _cli_accepts_custom_language_option(sg_path: str) -> bool:
    """Probiert einmal ``run --help`` auf ``--custom-languages`` (Fallback).

    Wird nur befragt, wenn das --version-Banner nicht lesbar ist. Moderne CLIs
    (>= 0.50) lehnen dynamische Libraries ohne allow-Flag ab; ein geaendertes
    Banner-Format darf den Flag also nicht stillschweigend verlieren.
    """
    key = _cli_cache_key(sg_path)
    if key in _cli_features:
        return _cli_features[key]
    supported = False
    try:
        result = subprocess.run(
            [sg_path, "run", "--help"], capture_output=True, text=True, timeout=5
        )
        text = f"{result.stdout or ''}{result.stderr or ''}"
        supported = "--custom-languages" in text
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("ast-grep: --help von %s nicht lesbar: %s", sg_path, exc)
    _cli_features[key] = supported
    return supported


def custom_language_cli_args(sg_path: str, language: str) -> List[str]:
    """Zusatzargumente fuer die ast-grep-CLI: Pack-Config + Trust-Flag ab 0.50.

    Leere Liste fuer Built-in-Sprachen oder wenn das Pack fehlt/defekt ist (der
    Aufrufer meldet das ueber ``dynamic_language_unavailable_reason``).
    Ist das Versions-Banner nicht lesbar, entscheidet eine einmalige
    ``run --help``-Probe auf ``--custom-languages``, ob das Flag gesetzt wird.
    """
    spec = get_pack(language)
    if spec is None or pack_error(spec) is not None:
        return []
    args = ["-c", str(spec.config_path)]
    version = _cli_version(sg_path)
    if version is not None:
        if version >= _TRUST_FLAG_SINCE:
            args += ["--custom-languages", "allow"]
    elif _cli_accepts_custom_language_option(sg_path):
        args += ["--custom-languages", "allow"]
    return args


def _reset_state_for_tests() -> None:
    """Nur fuer Tests: Registrierungs-, Fehler- und Versionscache leeren."""
    _registered.clear()
    _registration_failures.clear()
    _cli_versions.clear()
    _cli_features.clear()


__all__ = [
    "custom_language_cli_args",
    "dynamic_language_available",
    "dynamic_language_unavailable_reason",
    "ensure_dynamic_languages",
    "parse_cli_version",
]
