"""Dynamic (custom) ast-grep languages — bundled shared library for Rattle.

ast-grep ships a fixed set of built-in languages. Rattle (``.rt``) is not one
of them; it is loaded from a compiled tree-sitter shared library shipped next
to this plugin (``data/ast_grep/rattle.so``) plus ``data/ast_grep/sgconfig.yml``.

Measured contract (ast-grep CLI 0.44.0, ast-grep-py 0.51.1, 2026-12-19):
- Python API: ``register_dynamic_language({"rattle": {"library_path": ...,
  "extensions": ["rt"], "expando_char": "_"}})`` once per process before the
  first ``SgRoot(src, "rattle")``. ``extensions`` is a required field.
- ``expando_char="_"`` is mandatory: the Rust-like grammar parses ``$NAME``/
  ``$$$VAR`` as macro metavariables, so without it ``$$$ARGS`` becomes an
  ERROR node and the pattern matches nothing.
- CLI: ``ast-grep run -c <sgconfig.yml> --lang rattle ...``. The relative
  ``libraryPath`` is resolved against the config file. CLI >= 0.50 refuses
  custom native libraries unless ``--custom-languages allow`` is passed
  (``trust`` only works interactively).
- The wheel's binding ``_binding*.so`` cannot be loaded here (compiled with
  TREE_SITTER_HIDE_SYMBOLS; symbol ``tree_sitter_rattle`` not exported).

State is per process. Registration is attempted lazily; a missing library is
an honest error at the call site, never a crash.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

#: Languages shipped as dynamic ast-grep libraries, with their file extensions.
CUSTOM_LANGUAGES: Dict[str, List[str]] = {"rattle": ["rt"]}

_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "ast_grep"
_CONFIG_NAME = "sgconfig.yml"
_TRUST_FLAG_SINCE = (0, 50, 0)
_EXPANDO_CHARS = {"rattle": "_"}

_registered: set[str] = set()
_cli_versions: Dict[str, Optional[Tuple[int, int, int]]] = {}
_VERSION_RE = re.compile(r"ast-grep\s+(\d+)\.(\d+)\.(\d+)")


def bundled_library(language: str) -> Path:
    """Pfad der mitgelieferten Shared Library (auch wenn sie fehlt)."""
    return _DATA_DIR / f"{language}.so"


def bundled_config() -> Path:
    """Pfad der sgconfig.yml fuer den ast-grep-CLI-Pfad."""
    return _DATA_DIR / _CONFIG_NAME


def dynamic_language_available(language: str) -> bool:
    """True, wenn die Sprache dynamisch ist UND Library und Config existieren."""
    return (
        language in CUSTOM_LANGUAGES
        and bundled_library(language).is_file()
        and bundled_config().is_file()
    )


def dynamic_language_unavailable_reason(language: str) -> Optional[str]:
    """None fuer Built-ins/verfuegbare Custom-Sprachen, sonst Fehlertext."""
    if language not in CUSTOM_LANGUAGES:
        return None
    if not bundled_library(language).is_file():
        return f"ast-grep-Library fuer '{language}' fehlt ({bundled_library(language)})"
    if not bundled_config().is_file():
        return f"ast-grep-Config fuer '{language}' fehlt ({bundled_config()})"
    return None


def ensure_dynamic_languages(sg_module: Any) -> None:
    """Registriert alle verfuegbaren Custom-Sprachen in der Python-API (idempotent)."""
    for language, extensions in CUSTOM_LANGUAGES.items():
        if language in _registered:
            continue
        if not dynamic_language_available(language):
            logger.debug("ast-grep: dynamische Sprache %s nicht verfuegbar", language)
            continue
        entry: Dict[str, Any] = {
            "library_path": str(bundled_library(language)),
            "extensions": list(extensions),
        }
        expando = _EXPANDO_CHARS.get(language)
        if expando:
            entry["expando_char"] = expando
        try:
            sg_module.register_dynamic_language({language: entry})
        except Exception as exc:  # noqa: BLE001 — Bibliothek wirft beliebig
            logger.warning(
                "ast-grep: dynamische Sprache %s nicht registrierbar: %s", language, exc
            )
            continue
        _registered.add(language)


def parse_cli_version(banner: str) -> Optional[Tuple[int, int, int]]:
    """Liest ``ast-grep X.Y.Z`` aus der --version-Ausgabe."""
    m = _VERSION_RE.search(banner or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _cli_version(sg_path: str) -> Optional[Tuple[int, int, int]]:
    if sg_path in _cli_versions:
        return _cli_versions[sg_path]
    version: Optional[Tuple[int, int, int]] = None
    try:
        result = subprocess.run(
            [sg_path, "--version"], capture_output=True, text=True, timeout=5
        )
        version = parse_cli_version(f"{result.stdout or ''}{result.stderr or ''}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.debug("ast-grep: Version von %s nicht lesbar: %s", sg_path, exc)
    _cli_versions[sg_path] = version
    return version


def custom_language_cli_args(sg_path: str, language: str) -> List[str]:
    """Zusatzargumente fuer die ast-grep-CLI: Config + Trust-Flag ab 0.50.

    Leere Liste fuer Built-in-Sprachen oder wenn die Library fehlt (der
    Aufrufer meldet das ueber ``dynamic_language_unavailable_reason``).
    Bei unbekannter CLI-Version wird das Flag NICHT gesetzt (aeltere CLIs
    lehnen das unbekannte Argument ab).
    """
    if language not in CUSTOM_LANGUAGES or not dynamic_language_available(language):
        return []
    args = ["-c", str(bundled_config())]
    version = _cli_version(sg_path)
    if version is not None and version >= _TRUST_FLAG_SINCE:
        args += ["--custom-languages", "allow"]
    return args


def _reset_state_for_tests() -> None:
    """Nur fuer Tests: Registrierungs- und Versionscache leeren."""
    _registered.clear()
    _cli_versions.clear()


__all__ = [
    "CUSTOM_LANGUAGES",
    "bundled_config",
    "bundled_library",
    "custom_language_cli_args",
    "dynamic_language_available",
    "dynamic_language_unavailable_reason",
    "ensure_dynamic_languages",
    "parse_cli_version",
]
