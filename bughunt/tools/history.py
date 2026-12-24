"""Bug-Hunt History Tool — Search past sessions + Timeline via code_git."""

from . import base  # noqa: F401


def bug_hunt_history(args: dict, **kwargs) -> str:
    """Search past bug-hunt sessions + Timeline via analysis_timeline.

    🔴 F3/F4: Erweiterte History mit analysis_timeline + code_git_blame.
    """
    core = base._get_core()
    session_id = str(args.get("session_id") or "").strip()
    # Hermes reicht seine eigene Session-ID (Präfix "local-") als Argument durch, auch wenn das
    # Tool ohne sie aufgerufen wird. Das ist keine Bughunt-Session und kein Tippfehler des
    # Nutzers — ohne diese Ausnahme antwortet history immer mit "Session … nicht gefunden".
    if session_id.startswith("local-"):
        session_id = ""
    if session_id:
        session = core.load_session(session_id)
        if not session:
            try:
                from ..core.persistence import session_load_error

                reason = session_load_error(session_id)
            except Exception:
                reason = None
            if reason:
                return base._err(f"Session {base.short_arg(session_id)} unlesbar: {reason}")
            return base._err(f"Session {base.short_arg(session_id)} nicht gefunden")
        return base._ok({"session": session.to_dict(), "source": "local"})
    project = str(args.get("project") or "").strip()
    # R9-27: ein negativer limit ergab count: -5 und einen Slice von hinten.
    try:
        limit = int(args.get("limit", 10))
    except (TypeError, ValueError):
        return base._err(f"limit muss eine Zahl sein: {args.get('limit')!r}")
    if limit < 1:
        return base._err(f"limit muss >= 1 sein (war {limit})")
    limit = min(limit, 50)
    # Review-Nit (0.6.33): unlesbare Dateien mit Grund melden, damit
    # `bughunt(op='delete')` erreichbar ist, ohne die ID zu kennen. Der
    # Fallback haelt Test-Fakes und aeltere Core-Staende am Leben, deren
    # ``list_sessions`` das Keyword nicht kennt.
    try:
        sessions = core.list_sessions(include_broken=True)
    except TypeError:
        sessions = core.list_sessions()
    if project:
        sessions = [s for s in sessions if project.lower() in s.get("project", "").lower()]

    result: dict = {
        "sessions": sessions[:limit], "count": min(len(sessions), limit),
        "instruction": (
            "Für Details: bug_hunt_history(session_id='...'). "
            "Fuer die Hunt-Historie: fts5_memory_search(query=..., scope='bughunt')."
        ),
    }
    # R54-12: die Kappung auf 50 war still — der Agent hielt die Liste fuer voll.
    if len(sessions) > limit:
        result["total_sessions"] = len(sessions)
        result["truncated"] = {
            "dropped": len(sessions) - len(sessions[:limit]),
            "of": len(sessions),
            "scope": "sessions",
            "hint": (
                f"limit={limit} (max 50 per call) — filter with project= "
                "to page through the rest"
            ),
        }

    # Timeline/Blame Integration (wenn path angegeben)
    path = str(args.get("path") or "").strip()
    if path:
        # Die analysis-Domain (analysis_timeline) ist entfernt. code_intel
        # braucht fuer code_git op=timeline eine Zeilennummer, die hier fehlt —
        # die Symbol-Historie bleibt darum sichtbar als Fehler stehen.
        result["timeline_error"] = (
            "kein Timeline-Anbieter fuer Symbol-Historie (analysis entfernt; "
            "nutze code_git op=git_log_symbol oder git_blame)"
        )
        try:
            blame = base._call_tool("code_git_blame", path=path)
            if blame and isinstance(blame, dict):
                result["git_blame"] = {
                    "lines": len(blame.get("blame", blame.get("lines", []))),
                }
        except Exception as exc:
            result["git_blame_error"] = f"{type(exc).__name__}: {exc}"[:200]

    return base._ok(result)
