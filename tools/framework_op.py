"""tools/framework_op.py — ``code_framework`` (code_meta op=framework).

Portiert aus Scout ``analysis_framework`` (scout/analysis/tools/framework_query_move.py):
erkennt Sprachen, Frameworks und Tooling eines Projekts mit Confidence und
Evidenz. Die Detektoren liegen unveraendert unter ``tools/framework_detect/``
(37 Code-Detektoren + YAML-Regeln in ``data/rules/``).

Vertrag wie das Vorbild: ``fast=True`` scannt nur High-Confidence-Marker,
``categories`` filtert Kategorien (backend, frontend, ui_library, database,
language, testing, infra, ci, package_manager). Evidenzlisten werden auf 10
Eintraege gekappt, der Gesamtzaehler steht in ``evidence_total`` (das Profil
eines Projekts trug sonst hunderte Datei-Eintraege).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from .._fmt import fmt_err, fmt_ok


CODE_FRAMEWORK_SCHEMA = {
    "name": "code_framework",
    "description": (
        "Detect a project's frameworks and tooling with confidence and evidence: "
        "language, frontend, backend, ui_library, database, testing, ci, infra, "
        "package_manager. Use before language-specific patterns or when the stack "
        "is unclear."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project root directory"},
            "fast": {
                "type": "boolean",
                "description": "Fast mode: high-confidence markers only",
            },
            "categories": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Only these categories (optional)",
            },
        },
        "required": ["path"],
    },
}


def _cap_evidence(profile: dict, limit: int = 10) -> None:
    """Kuerzt Evidenz-Listen auf ``limit`` Eintraege und behaelt den Zaehler."""
    frameworks = profile.get("frameworks") if isinstance(profile, dict) else None
    if not isinstance(frameworks, dict):
        return
    for entries in frameworks.values():
        if not isinstance(entries, list):
            continue
        for fw in entries:
            if not isinstance(fw, dict):
                continue
            evidence = fw.get("evidence")
            if isinstance(evidence, list) and len(evidence) > limit:
                fw["evidence_total"] = len(evidence)
                fw["evidence"] = evidence[:limit]


def code_framework_tool(
    path: str,
    fast: bool = False,
    categories: Optional[list] = None,
) -> str:
    """Detect frameworks for a project root and return profile + summary."""
    raw = str(path or "").strip()
    if not raw:
        return fmt_err("Path is required")
    target = Path(raw).expanduser().resolve()
    if not target.exists():
        return fmt_err(f"Path not found: {path}")
    if not target.is_dir():
        return fmt_err(f"Not a directory: {path}")

    cat_list: Optional[list] = None
    if categories is not None:
        if not isinstance(categories, list):
            return fmt_err("categories must be a list of strings")
        from .framework_detect.yaml_rule_loader import VALID_CATEGORIES

        # R54-11: unbekannte Kategorien filterten alle Detektoren weg und
        # lieferten "status ok" mit "Keine Frameworks erkannt".
        allowed = set(VALID_CATEGORIES) | {"other"}
        cleaned: list = []
        invalid: list = []
        for raw_cat in categories:
            cat = str(raw_cat).strip().lower()
            if not cat:
                continue
            if cat not in allowed:
                invalid.append(str(raw_cat))
                continue
            if cat not in cleaned:
                cleaned.append(cat)
        if invalid:
            return fmt_err(
                "Unknown categor" + ("y" if len(invalid) == 1 else "ies") + ": "
                + ", ".join(sorted(invalid))
                + ". Valid: " + ", ".join(sorted(allowed))
            )
        cat_list = cleaned or None

    try:
        from .framework_detect import detect_frameworks, format_profile_summary
    except Exception as e:  # noqa: BLE001 — fehlende YAML-Abhaengigkeit ehrlich melden
        return fmt_err(f"Framework detection unavailable: {e}")

    try:
        profile = detect_frameworks(str(target), categories=cat_list, fast=bool(fast))
    except ValueError as e:
        return fmt_err(str(e))
    except Exception as e:  # noqa: BLE001
        return fmt_err(f"Framework detection failed: {e}")

    _cap_evidence(profile)
    return fmt_ok({
        "path": str(target),
        "profile": profile,
        "summary": format_profile_summary(profile),
    })


def _handle_code_framework(args: dict, **kw: Any) -> str:
    return code_framework_tool(
        path=args.get("path", ""),
        fast=bool(args.get("fast", False)),
        categories=args.get("categories"),
    )
