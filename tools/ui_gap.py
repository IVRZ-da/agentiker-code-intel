"""ui_gap.py — ``code_ui_gap`` (code_review op=ui_gap).

Portiert aus Scout ``analysis_ui_gap``: erkennt UI-Layer (Next.js, Medusa
Admin/Storefront, Vite, Go-Handler), extrahiert Backend-Module und meldet
Coverage-Luecken (Module ohne UI-Seite, Routen ohne Modul). Der plan_follow-Hook
des Vorbilds ist bewusst nicht uebernommen — Plan-Anlage ist Sache des Agenten
(``plan_create``).
"""

from __future__ import annotations

import logging
import os
from typing import Any

from .._fmt import fmt_err, fmt_ok, fmt_warn

from .ui_mapping import build_coverage_matrix, format_coverage_report
from .ui_discovery import discover_uis

logger = logging.getLogger("code_intel.ui_gap")

CODE_UI_GAP_SCHEMA = {
    "name": "code_ui_gap",
    "description": (
        "Compare backend modules against frontend usage: finds UI layers and routes, "
        "builds a coverage matrix and lists gaps (modules without a UI page, routes "
        "without a module). Generic for Next.js, Medusa Admin/API, Vite and Go handlers."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Project root directory"},
            "output_format": {
                "type": "string",
                "enum": ["text", "json", "mermaid"],
                "description": "Report shape (default: text)",
            },
        },
        "required": ["path"],
    },
}


def code_ui_gap_tool(path: str, output_format: str = "text") -> str:
    """Analysiert UI-Layer, Routen und Coverage-Luecken eines Projekts."""
    if not path:
        return fmt_err("Path is required")
    if not os.path.isdir(path):
        return fmt_err(f"Path not found: {path}")
    output_format = output_format or "text"

    try:
        # 1️⃣ UI-Layer discoveren
        layers = discover_uis(path)

        if not layers:
            return fmt_warn(f"Keine UI-Layer in '{path}' gefunden.")

        # 2️⃣ Coverage-Matrix bauen
        matrix = build_coverage_matrix(path)

        # 3️⃣ Output formatieren
        if output_format == "json":
            return fmt_ok({"format": "json", "data": _clean_matrix(matrix)})

        elif output_format == "mermaid":
            mermaid = _generate_mermaid(matrix, path)
            return fmt_ok({"format": "mermaid", "diagram": mermaid})

        else:  # text (default)
            report = format_coverage_report(matrix)
            summary = _generate_summary(matrix, layers)
            return fmt_ok({
                "format": "text",
                "report": report + "\n" + summary,
                "layers": len(layers),
                "total_routes": sum(len(layer.routes) for layer in layers),
                "total_modules": matrix.get("_coverage", {}).get("total_modules", 0),
                "admin_coverage_pct": matrix.get("_coverage", {}).get("admin_coverage_pct", 0),
                "storefront_coverage_pct": matrix.get("_coverage", {}).get("storefront_coverage_pct", 0),
                "gap_count": len(matrix.get("_gaps", [])),
            })

    except Exception as e:
        logger.exception("code_ui_gap failed")
        return fmt_err(f"UI Gap Analysis fehlgeschlagen: {e}")


def _clean_matrix(matrix: dict) -> dict:
    """Entfernt interne _prefixed Keys für JSON-Output."""
    cleaned = {}
    for key, value in matrix.items():
        if key == "_meta":
            continue
        if key == "_coverage":
            cleaned["coverage"] = value
        elif key == "_gaps":
            cleaned["gaps"] = value
        else:
            entry = dict(value)
            # Entferne große Listen für JSON-Übersicht
            entry.pop("admin_pages", None)
            entry.pop("storefront_pages", None)
            entry.pop("api_routes", None)
            cleaned[key] = entry
    return cleaned


def _generate_mermaid(matrix: dict, project_root: str) -> str:
    """Generiert ein Mermaid-Diagramm der UI-Gap-Analyse."""
    coverage = matrix.get("_coverage", {})
    gaps = matrix.get("_gaps", [])
    meta = matrix.get("_meta", {})

    lines = [
        "graph TD",
        f'    P[\"{os.path.basename(project_root)}\"]',
        "",
        "    subgraph UIs[UI-Layer]",
    ]

    for layer in meta.get("layers_found", []):
        safe_name = layer["name"].replace("-", "_").replace(" ", "_")
        route_count = len(layer["routes"])
        layer_label = layer["name"]
        lines.append(f'        L_{safe_name}["{layer_label} ({route_count}r)"]')
        lines.append(f'        P --> L_{safe_name}')

    lines.extend([
        "",
        "    subgraph Coverage[Coverage]",
        f'        C1["Admin UI: {coverage.get("admin_coverage_pct", 0)}%"]',
        f'        C2["Storefront: {coverage.get("storefront_coverage_pct", 0)}%"]',
        "    end",
    ])

    if gaps:
        lines.extend([
            "",
            "    subgraph Gaps[Gefundene Lücken]",
        ])
        for i, gap in enumerate(gaps[:5]):
            gap["module"].replace("-", "_").replace(" ", "_")
            gap_type = gap["type"]
            lines.append(f'        G{i}["{gap_type} {gap["module"]}"]')
        lines.append("    end")

    return "\n".join(lines)


def _generate_summary(matrix: dict, layers: list) -> str:
    """Erzeugt eine kompakte Zusammenfassung der Analyse."""
    coverage = matrix.get("_coverage", {})
    gaps = matrix.get("_gaps", [])

    lines = [
        "\n" + "=" * 60,
        "📊 ZUSAMMENFASSUNG",
        "=" * 60,
    ]

    # Coverage
    lines.append(f"Backend-Module: {coverage.get('total_modules', 0)}")
    lines.append(f"Admin UI:       {coverage.get('with_admin', 0)}/{coverage.get('total_modules', 0)} ({coverage.get('admin_coverage_pct', 0)}%)")
    lines.append(f"Storefront:     {coverage.get('with_storefront', 0)}/{coverage.get('total_modules', 0)} ({coverage.get('storefront_coverage_pct', 0)}%)")
    lines.append(f"Detail-Views:   {coverage.get('with_detail_admin', 0)}/{coverage.get('total_modules', 0)}")

    # Gap-Zusammenfassung
    if gaps:
        lines.append("")
        for gap_type, label in [
            ("🔴", "Critical (Admin fehlt)"),
            ("🟡", "Warning (Storefront fehlt)"),
            ("🟢", "Info (API ohne Page)"),
            ("🟠", "Orphan (Page ohne Module)"),
            ("🔵", "Missing Detail"),
        ]:
            count = len([g for g in gaps if g["type"] == gap_type])
            if count:
                lines.append(f"  {gap_type} {label}: {count}")

    lines.append("=" * 60)
    return "\n".join(lines)


def _handle_code_ui_gap(args: dict, **kw: Any) -> str:
    return code_ui_gap_tool(
        path=str(args.get("path") or ""),
        output_format=str(args.get("output_format") or "text"),
    )
