"""Generic ast-grep language-pack discovery (manifest-based custom languages).

A language pack is a directory with ``manifest.json`` next to a compiled
tree-sitter shared library and an ``sgconfig.yml``. Packs are discovered from:

1. explicit ``roots`` argument, else
2. ``CODE_INTEL_AST_GREP_LANGUAGE_DIRS`` (os.pathsep-separated roots; overrides
   the default when set), else
3. ``${XDG_DATA_HOME:-~/.local/share}/code-intel/ast-grep-languages``

Each root may itself contain a manifest (root/manifest.json) and/or child
directories with ``<child>/manifest.json``. Duplicate language names are an
error and the first pack (in deterministic root/path order) wins.

The loader is Rattle-agnostic: ``rattle-ast-grep`` is only the first pack.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SCHEMA_VERSION = 1
ENV_PACK_DIRS = "CODE_INTEL_AST_GREP_LANGUAGE_DIRS"
_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_EXT_RE = re.compile(r"^[A-Za-z0-9_+-]+$")


@dataclass(frozen=True)
class LanguagePackSpec:
    """Validated manifest of one custom ast-grep language pack."""

    name: str
    extensions: Tuple[str, ...]
    expando_char: str
    library_path: Path
    config_path: Path
    manifest_path: Path
    version: str
    library_sha256: str
    description: str = ""
    grammar_version: Optional[str] = None
    rules_dir: Optional[Path] = None
    outline_path: Optional[Path] = None


def default_pack_dirs() -> List[Path]:
    """Default discovery root below XDG data dir."""
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return [base / "code-intel" / "ast-grep-languages"]


def pack_dirs(roots: Optional[Sequence[Path]] = None) -> List[Path]:
    """Effective discovery roots: explicit > env override > default."""
    if roots is not None:
        return [Path(r) for r in roots]
    env = os.environ.get(ENV_PACK_DIRS, "")
    if env.strip():
        return [Path(p).expanduser() for p in env.split(os.pathsep) if p.strip()]
    return default_pack_dirs()


def _iter_manifests(root: Path) -> Iterable[Path]:
    if root.is_file():
        if root.name == "manifest.json":
            yield root
        return
    if not root.is_dir():
        return
    direct = root / "manifest.json"
    if direct.is_file():
        yield direct
    try:
        children = sorted(root.iterdir())
    except OSError:
        return
    for child in children:
        if child.is_dir() and (child / "manifest.json").is_file():
            yield child / "manifest.json"


def _safe_path(base: Path, rel: object) -> Optional[Path]:
    if not isinstance(rel, str) or not rel.strip():
        return None
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        return None
    cand = base / p
    try:
        base_res = base.resolve()
        resolved = cand.resolve()
    except OSError:
        return None
    if resolved != base_res and not resolved.is_relative_to(base_res):
        return None
    return resolved


def _spec_from_manifest(
    manifest_path: Path,
) -> Tuple[Optional[LanguagePackSpec], List[str]]:
    errors: List[str] = []
    manifest_path = manifest_path.resolve()
    prefix = str(manifest_path)
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [f"{prefix}: Manifest unlesbar: {exc}"]
    if not isinstance(data, dict):
        return None, [f"{prefix}: Manifest ist kein JSON-Objekt"]

    if data.get("schema") != SCHEMA_VERSION:
        errors.append(f"{prefix}: schema muss {SCHEMA_VERSION} sein")
    name = data.get("name")
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        errors.append(f"{prefix}: ungueltiger name (erwartet [a-z][a-z0-9_-]*)")
        name = ""
    extensions = data.get("extensions")
    if (
        not isinstance(extensions, list)
        or not extensions
        or not all(
            isinstance(ext, str) and _EXT_RE.fullmatch(ext) for ext in extensions
        )
    ):
        errors.append(f"{prefix}: extensions muss eine Liste von Endungen sein")
        extensions = []
    expando = data.get("expando_char")
    if not isinstance(expando, str) or len(expando) != 1:
        errors.append(f"{prefix}: expando_char muss genau ein Zeichen sein")
        expando = ""
    library = data.get("library")
    library_path = _safe_path(manifest_path.parent, library)
    if library_path is None:
        errors.append(f"{prefix}: library ist kein sicherer relativer Pfad")
    config = data.get("config")
    config_path = _safe_path(manifest_path.parent, config)
    if config_path is None:
        errors.append(f"{prefix}: config ist kein sicherer relativer Pfad")
    sha = data.get("library_sha256")
    if not isinstance(sha, str) or not _HEX64_RE.fullmatch(sha):
        errors.append(f"{prefix}: library_sha256 muss 64 Hexzeichen sein")
        sha = ""
    version = data.get("version")
    if not isinstance(version, str) or not version.strip():
        errors.append(f"{prefix}: version fehlt")
        version = ""
    description = data.get("description", "")
    if not isinstance(description, str):
        errors.append(f"{prefix}: description muss ein String sein")
        description = ""
    grammar_version = data.get("grammar_version")
    if grammar_version is not None and not isinstance(grammar_version, str):
        errors.append(f"{prefix}: grammar_version muss ein String sein")
        grammar_version = None

    rules_dir: Optional[Path] = None
    if "rules_dir" in data:
        rules_dir = _safe_path(manifest_path.parent, data.get("rules_dir"))
        if rules_dir is None:
            errors.append(f"{prefix}: rules_dir ist kein sicherer relativer Pfad")
        elif not rules_dir.is_dir():
            errors.append(f"{prefix}: rules_dir fehlt ({rules_dir})")
    outline_path: Optional[Path] = None
    if "outline" in data:
        outline_path = _safe_path(manifest_path.parent, data.get("outline"))
        if outline_path is None:
            errors.append(f"{prefix}: outline ist kein sicherer relativer Pfad")
        elif not outline_path.is_file():
            errors.append(f"{prefix}: outline fehlt ({outline_path})")

    if errors:
        return None, errors

    assert library_path is not None and config_path is not None
    return (
        LanguagePackSpec(
            name=name,
            extensions=tuple(extensions),
            expando_char=expando,
            library_path=library_path,
            config_path=config_path,
            manifest_path=manifest_path,
            version=version,
            library_sha256=sha,
            description=description,
            grammar_version=grammar_version,
            rules_dir=rules_dir,
            outline_path=outline_path,
        ),
        [],
    )


def discover_packs(
    roots: Optional[Sequence[Path]] = None,
) -> Tuple[Dict[str, LanguagePackSpec], List[str]]:
    """Load all manifests from the effective roots.

    Returns ``(specs_by_name, errors)``. Invalid manifests and duplicate names
    are reported in ``errors``; the first spec for a name wins.
    """
    specs: Dict[str, LanguagePackSpec] = {}
    errors: List[str] = []
    seen_manifests: set[Path] = set()
    for root in pack_dirs(roots):
        for manifest_path in _iter_manifests(root):
            key = manifest_path.resolve()
            if key in seen_manifests:
                continue
            seen_manifests.add(key)
            spec, spec_errors = _spec_from_manifest(manifest_path)
            if spec is None:
                errors.extend(spec_errors)
                continue
            if spec.name in specs:
                errors.append(
                    f"doppelte Sprache '{spec.name}': {manifest_path} "
                    f"(behalte {specs[spec.name].manifest_path})"
                )
                continue
            specs[spec.name] = spec
    return specs, errors


def get_pack(
    name: str, roots: Optional[Sequence[Path]] = None
) -> Optional[LanguagePackSpec]:
    specs, _errors = discover_packs(roots)
    return specs.get(name)


def _config_problem(spec: LanguagePackSpec) -> Optional[str]:
    """Prueft, ob sgconfig.yml die Manifest-Werte tatsaechlich enthaelt."""
    try:
        text = spec.config_path.read_text(encoding="utf-8")
    except OSError as exc:
        return f"ast-grep-Config fuer '{spec.name}' nicht lesbar: {exc}"
    try:
        import yaml
    except ImportError:  # pragma: no cover - PyYAML ist plugin-Abhaengigkeit
        if f"  {spec.name}:" not in text:
            return f"ast-grep-Config definiert customLanguages.{spec.name} nicht"
        return None
    try:
        data = yaml.safe_load(text) or {}
    except Exception as exc:  # noqa: BLE001 — YAML-Fehler beliebig
        return f"ast-grep-Config fuer '{spec.name}' unlesbar: {exc}"
    if not isinstance(data, dict):
        return f"ast-grep-Config fuer '{spec.name}' ist kein YAML-Objekt"
    custom = data.get("customLanguages")
    entry = custom.get(spec.name) if isinstance(custom, dict) else None
    if not isinstance(entry, dict):
        return f"ast-grep-Config definiert customLanguages.{spec.name} nicht"
    lib_rel = entry.get("libraryPath")
    if not isinstance(lib_rel, str) or not lib_rel:
        return f"ast-grep-Config fuer '{spec.name}': libraryPath fehlt"
    try:
        cfg_lib = (spec.config_path.parent / lib_rel).resolve()
    except OSError as exc:
        return f"ast-grep-Config fuer '{spec.name}': libraryPath ungueltig: {exc}"
    if cfg_lib != spec.library_path.resolve():
        return (
            f"ast-grep-Config fuer '{spec.name}': libraryPath passt nicht zum "
            f"Manifest ({lib_rel} != {spec.library_path.name})"
        )
    exts = entry.get("extensions")
    if list(exts or []) != list(spec.extensions):
        return (
            f"ast-grep-Config fuer '{spec.name}': extensions passt nicht zum "
            f"Manifest ({exts!r} != {list(spec.extensions)!r})"
        )
    if entry.get("expandoChar") != spec.expando_char:
        return (
            f"ast-grep-Config fuer '{spec.name}': expandoChar passt nicht zum "
            f"Manifest ({entry.get('expandoChar')!r} != {spec.expando_char!r})"
        )
    symbol = entry.get("languageSymbol")
    expected_symbol = f"tree_sitter_{spec.name}"
    if symbol is not None and symbol != expected_symbol:
        return (
            f"ast-grep-Config fuer '{spec.name}': languageSymbol {symbol!r} != "
            f"{expected_symbol!r}"
        )
    return None


def pack_error(spec: LanguagePackSpec) -> Optional[str]:
    """None wenn das Pack vollstaendig ist, sonst ein ehrlicher Fehlertext."""
    if not spec.library_path.is_file():
        return f"ast-grep-Library fuer '{spec.name}' fehlt ({spec.library_path})"
    if not spec.config_path.is_file():
        return f"ast-grep-Config fuer '{spec.name}' fehlt ({spec.config_path})"
    try:
        digest = hashlib.sha256(spec.library_path.read_bytes()).hexdigest()
    except OSError as exc:
        return f"ast-grep-Library fuer '{spec.name}' nicht lesbar: {exc}"
    if digest != spec.library_sha256:
        return (
            f"ast-grep-Library fuer '{spec.name}' hat falschen sha256 "
            f"({digest[:12]} != {spec.library_sha256[:12]})"
        )
    cfg_problem = _config_problem(spec)
    if cfg_problem:
        return cfg_problem
    if spec.rules_dir is not None and not spec.rules_dir.is_dir():
        return f"ast-grep-Rules fuer '{spec.name}' fehlen ({spec.rules_dir})"
    if spec.outline_path is not None and not spec.outline_path.is_file():
        return f"ast-grep-Outline fuer '{spec.name}' fehlt ({spec.outline_path})"
    return None
