"""tools/projects_tool.py — code_meta-Ops projects + project (Projektverwaltung, t03).

Read-only: liest das Hermes-Projektregister (projects_bridge) und den Status-Aggregator
(projects_status). Schreibende Aktionen folgen in t07 (action=create|use).
"""

from __future__ import annotations

import logging
from typing import Any

from .._fmt import fmt_err, fmt_ok
from .. import projects_status as _status
from .. import projects_discover as _discover
from .. import projects_cleanup as _cleanup

logger = logging.getLogger(__name__)

CODE_PROJECTS_SCHEMA = {
    "name": "code_projects",
    "description": (
        "Listet registrierte Coding-Projekte mit Status: Git, Version, Sprachen, Index, "
        "offene Plaene/Findings."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Filter: Name, Slug oder Pfad (optional)"},
            "max_results": {"type": "integer", "description": "Maximale Anzahl (Default 30)"},
        },
        "required": [],
    },
}

CODE_PROJECT_SCHEMA = {
    "name": "code_project",
    "description": (
        "Projekt-Detail (action=show) oder Aktion: create (query=Name, path=Ordner) / "
        "use (query=Slug oder id) im Hermes-Projektregister."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Projekt: Slug/id/Name/Pfad; create: Name"},
            "action": {"type": "string", "enum": ["show", "create", "use", "discover", "cleanup"], "description": "Aktion (Default show)"},
            "path": {"type": "string", "description": "Ordnerpfad fuer create; optional Roots (Komma) fuer discover"},
            "dry_run": {"type": "boolean", "description": "cleanup: nur Vorschau (Default true)"},
        },
        "required": ["query"],
    },
}


def _summarize(status: dict[str, Any]) -> dict[str, Any]:
    """Kompakte Listenzeile aus einem Status-Dokument."""
    git = status.get("git") or {}
    return {
        "slug": status.get("slug"),
        "name": status.get("name"),
        "active": bool(status.get("active")),
        "archived": bool(status.get("archived")),
        "path": status.get("primary_path"),
        "version": (status.get("version") or {}).get("value"),
        "branch": git.get("branch"),
        "dirty": git.get("dirty"),
        "languages": (status.get("stack") or {}).get("languages") or [],
        "index_mb": status.get("cache_mb"),
        "plans_open": (status.get("plans") or {}).get("open"),
        "findings_open": (status.get("bughunt") or {}).get("open_findings"),
    }


def _matches(status: dict[str, Any], query: str) -> bool:
    needle = query.strip().lower()
    if not needle:
        return True
    haystack = [str(status.get("slug") or ""), str(status.get("name") or ""),
                str(status.get("primary_path") or "")]
    haystack.extend(str(folder) for folder in (status.get("folders") or []))
    return any(needle in value.lower() for value in haystack)


def code_projects_tool(query: str = "", max_results: int = 30) -> str:
    """Projektliste (gefiltert, begrenzt) als JSON."""
    try:
        result = _status.build_projects_status()
    except Exception as exc:  # noqa: BLE001 — Fehlertext an die Oberflaeche
        return fmt_err(f"Projektliste fehlgeschlagen: {exc}")
    projects = list(result.get("projects") or [])
    total = len(projects)
    if query:
        projects = [proj for proj in projects if _matches(proj, str(query))]
    try:
        limit = max(1, min(int(max_results), 200))
    except (TypeError, ValueError):
        limit = 30
    selected = projects[:limit]
    return fmt_ok({
        "count": len(selected),
        "matched": len(projects),
        "total": total,
        "active_slug": result.get("active_slug"),
        "truncated": len(projects) > limit,
        "projects": [_summarize(proj) for proj in selected],
    })


def _find_project(bridge: Any, query: str) -> dict[str, Any] | None:
    """Projekt per id/slug, Name (exakt, dann Teilstring) oder Pfad finden."""
    text = str(query or "").strip()
    if not text:
        return None
    found = bridge.get_project(text)
    if found is not None:
        return found
    projects = bridge.list_projects(include_archived=True)
    lowered = text.lower()
    for project in projects:
        if str(project.get("name") or "").lower() == lowered:
            return project
    path_project = bridge.project_for_path(text, include_archived=True)
    if path_project is not None:
        return path_project
    prefix = text.rstrip("/") + "/"
    for project in projects:
        folders = [str(f.get("path")) for f in project.get("folders") or [] if isinstance(f, dict) and f.get("path")]
        if any(folder == text or folder.startswith(prefix) for folder in folders):
            return project
    for project in projects:
        if lowered in str(project.get("name") or "").lower():
            return project
    return None


def _action_error(exc: Exception, prefix: str) -> str:
    return fmt_err(f"{prefix}: {getattr(exc, 'message', None) or exc}")


def code_project_tool(query: str = "", action: str = "show", path: str = "",
                      dry_run: Any = True) -> str:
    """Projekt-Detail (show) oder Aktion create/use/discover/cleanup als JSON."""
    act = str(action or "show").strip().lower() or "show"
    text = str(query or "").strip()
    if act == "show":
        if not text:
            return fmt_err("query fehlt: Projektname, Slug oder Pfad angeben")
        try:
            bridge = _status._load_bridge()
            project = _find_project(bridge, text)
            if project is None:
                slugs = [str(p.get("slug")) for p in bridge.list_projects(include_archived=True)][:12]
                suffix = f" (verfuegbar: {', '.join(slugs)})" if slugs else ""
                return fmt_err(f"Projekt nicht gefunden: {text}{suffix}")
            active_id = bridge.get_active_id()
            backend = bridge.backend_info().get("backend")
        except Exception as exc:  # noqa: BLE001
            return fmt_err(f"Projektregister nicht lesbar: {exc}")
        try:
            status = _status.project_status(project, active_id=active_id)
        except Exception as exc:  # noqa: BLE001
            return fmt_err(f"Projektstatus fehlgeschlagen: {exc}")
        return fmt_ok({"project": status, "backend": backend})
    if act == "create":
        if not text:
            return fmt_err("query fehlt: Projektname angeben")
        try:
            bridge = _status._load_bridge()
            record = bridge.create_project(text, [path] if str(path or "").strip() else None)
        except Exception as exc:  # noqa: BLE001
            return _action_error(exc, "Projekt nicht angelegt")
        return fmt_ok({"project": record, "created": True})
    if act == "use":
        if not text:
            return fmt_err("query fehlt: Slug oder id angeben")
        try:
            bridge = _status._load_bridge()
            record = bridge.use_project(text)
        except Exception as exc:  # noqa: BLE001
            return _action_error(exc, "Projekt nicht aktiviert")
        return fmt_ok({"project": record, "active": True})
    if act == "discover":
        roots = [part.strip() for part in str(path or "").split(",") if part.strip()] or None
        try:
            bridge = _status._load_bridge()
            result = _discover.discover_projects(roots, bridge=bridge)
        except Exception as exc:  # noqa: BLE001
            return fmt_err(f"Discovery fehlgeschlagen: {exc}")
        return fmt_ok(result)
    if act == "cleanup":
        dry = dry_run if isinstance(dry_run, bool) else str(dry_run).strip().lower() not in (
            "0", "false", "no", "off", "",
        )
        try:
            bridge = _status._load_bridge()
            result = _cleanup.cleanup_cache(dry_run=dry, bridge=bridge)
        except Exception as exc:  # noqa: BLE001
            return fmt_err(f"Cleanup fehlgeschlagen: {exc}")
        return fmt_ok(result)
    return fmt_err(f"Unbekannte action: {action} (erlaubt: show, create, use, discover, cleanup)")


def _handle_code_projects(args: dict, **kw: Any) -> str:
    return code_projects_tool(
        query=args.get("query", ""),
        max_results=args.get("max_results", 30),
    )


def _handle_code_project(args: dict, **kw: Any) -> str:
    return code_project_tool(
        query=args.get("query", ""),
        action=args.get("action", "show"),
        path=args.get("path", ""),
        dry_run=args.get("dry_run", True),
    )
