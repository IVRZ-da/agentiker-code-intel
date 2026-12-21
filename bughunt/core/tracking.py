"""Bug-Hunt Tracking — In-Memory Tracker + Reporting für aktive Sessions.

BugHuntTracker: Zustand der aktuellen Bug-Hunt Session (für Hooks).
_get_tracker: Singleton-Zugriff.
_ok/_err: Formatierungshelfer für Tool-Responses.
_generate_markdown_report / _finding_md: Report-Generierung.
"""

import logging
import re
import time
from typing import Optional

from code_intel.bughunt._compat._fmt import fmt_err, fmt_ok
from code_intel.bughunt.core.model import BugHuntSession

logger = logging.getLogger(__name__)


# ======================================================================
# Tracking — BugHuntTracker
# ======================================================================


class BugHuntTracker:
    """In-Memory Tracker für die aktive Session. Nur für Hooks."""

    def __init__(self):
        self.active_session_id: Optional[str] = None
        self.tools_used: list[dict] = []
        self.files_touched: set[str] = set()
        self.last_scan_at: float = 0.0

    def start(self, session_id: str) -> None:
        self.reset()
        self.active_session_id = session_id
        self.last_scan_at = time.time()

    def track_tool(self, tool_name: str, args: dict, status: str = "ok") -> None:
        self.tools_used.append({
            "tool_name": tool_name,
            "args": args,
            "timestamp": time.time(),
            "status": status,
        })

    def track_file(self, filepath: str) -> None:
        self.files_touched.add(filepath)

    def reset(self) -> None:
        self.active_session_id = None
        self.tools_used = []
        self.files_touched = set()
        self.last_scan_at = 0.0

    def is_active(self) -> bool:
        return self.active_session_id is not None

    def summary(self) -> dict:
        return {
            "session_id": self.active_session_id,
            "tools_used": len(self.tools_used),
            "files_touched": len(self.files_touched),
            "last_scan_ago_sec": int(time.time() - self.last_scan_at) if self.last_scan_at else None,
        }


_tracker = BugHuntTracker()


def get_tracker() -> BugHuntTracker:
    """Singleton-Zugriff auf den BugHuntTracker."""
    return _tracker


# ======================================================================
# Helper: _ok / _err
# ======================================================================


def _ok(data: dict) -> str:
    """Success response — delegiert an fmt_ok."""
    return fmt_ok(data)


def _err(msg: str) -> str:
    """Error response — delegiert an fmt_err."""
    return fmt_err(msg)


# ======================================================================
# Reporting — Markdown-Report
# ======================================================================

TRAVERSAL = re.compile(r"(?:^|/|\\\\)\.{2,}(?:/|\\\\)|%2e%2e", re.I)
INVALID_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def validate_path(path: str, allowed_base=None) -> Optional[str]:
    """Returns error string or None if valid.

    R9-35: es gab zwei Implementierungen (hier und in ``persistence``) mit
    unterschiedlicher Backslash-Behandlung. Die Fassung in ``persistence``
    ist die gepruefte; hier nur der Name, den ``bughunt_core`` exportiert.
    """
    from .persistence import validate_path as _impl

    return _impl(path, allowed_base)


def generate_markdown_report(session: BugHuntSession,
                               group_by: str = "severity") -> str:
    """Generiert einen Markdown-Report für eine Session.

    R4-12: Grundlage sind die **offenen** Findings. Abgeschlossene
    (``false_positive``/``fixed``/``verified``/``wont_fix``) werden nur im
    ``group_by="status"``-Report gezeigt — sonst widerspricht das Dokument der
    eigenen Triage.
    """
    from code_intel.bughunt.core.model import CLOSED_FINDING_STATUSES, severity_buckets

    open_findings = [f for f in session.findings
                     if f.get("status") not in CLOSED_FINDING_STATUSES]
    closed_count = len(session.findings) - len(open_findings)
    lines = [
        f"# Bug-Hunt Report: {session.project}",
        "",
        f"- **Session:** `{session.session_id}`",
        f"- **Scope:** {session.scope}",
        f"- **Status:** {session.status}",
        f"- **Started:** {session.started_at}",
        f"- **Findings:** {len(open_findings)} offen"
        + (f" ({closed_count} abgeschlossen)" if closed_count else ""),
        "",
    ]
    if session.summary:
        lines += ["## Summary", "", session.summary, ""]
    # R7-34: Breakdown und Abschnitte liefen ueber die feste Liste P0..P3,INFO.
    # Ein Finding mit Severity P4 (Altbestand) fehlte in beiden — die Summe
    # (25) widersprach der Kopfzeile (29). Beide benutzen jetzt dieselbe Liste,
    # die alle vorkommenden Severities enthaelt, und die Summe wird geprueft.
    sev_keys = severity_buckets(open_findings)
    counts = {sev: 0 for sev in sev_keys}
    for f in open_findings:
        sev = str(f.get("severity") or "P3").strip().upper() or "P3"
        counts[sev] = counts.get(sev, 0) + 1
    if sum(counts.values()) != len(open_findings):
        logger.warning("Report %s: Severity-Summe %d != offene Findings %d",
                       session.session_id, sum(counts.values()), len(open_findings))
    lines += ["## Severity Breakdown", ""]
    icons = {"P0": "🔴", "P1": "🟠", "P2": "🟡", "P3": "🔵", "INFO": "⚪"}
    for sev in sev_keys:
        if counts.get(sev, 0):
            lines.append(f"- {icons.get(sev, '⚪')} **{sev}:** {counts[sev]}")
    lines.append("")

    from code_intel.bughunt.core.model import FINDING_CATEGORIES, FINDING_STATUSES

    if group_by == "severity":
        for sev in sev_keys:
            findings = [f for f in open_findings
                        if (str(f.get("severity") or "P3").strip().upper() or "P3") == sev]
            if findings:
                lines += [f"## {sev} Findings ({len(findings)})", ""]
                for f in findings:
                    lines += _finding_md(f)
    elif group_by == "category":
        # R9-14: nicht-kanonische Kategorien fielen still aus dem Report (nur
        # FINDING_CATEGORIES wurde durchlaufen). Erst die bekannten in fester
        # Reihenfolge, dann der Rest alphabetisch.
        present = {str(f.get("category") or "other") for f in open_findings}
        ordered = [cat for cat in FINDING_CATEGORIES if cat in present]
        ordered += sorted(present - set(ordered))
        for cat in ordered:
            findings = [f for f in open_findings if str(f.get("category") or "other") == cat]
            if findings:
                lines += [f"## {cat.title()} ({len(findings)})", ""]
                for f in findings:
                    lines += _finding_md(f)
    elif group_by == "file":
        files: dict[str, list] = {}
        for f in open_findings:
            files.setdefault(str(f.get("file") or "unknown"), []).append(f)
        for filepath in sorted(files):
            findings = files[filepath]
            lines += [f"## {filepath} ({len(findings)})", ""]
            for f in findings:
                lines += _finding_md(f)
    elif group_by == "status":
        # Vorher fehlte dieser Zweig: der Report endete nach der
        # Severity-Uebersicht und lieferte keine einzige Fundstelle.
        for status in FINDING_STATUSES:
            findings = [f for f in session.findings if f.get("status") == status]
            if findings:
                lines += [f"## Status: {status} ({len(findings)})", ""]
                for f in findings:
                    lines += _finding_md(f)
        # Nicht-kanonische Status nicht verschlucken: der Header zaehlt sie mit.
        known = set(FINDING_STATUSES)
        unknown = [f for f in session.findings if f.get("status") not in known]
        if unknown:
            lines += [f"## Status: sonstige ({len(unknown)})", ""]
            for f in unknown:
                lines += _finding_md(f)
    elif group_by == "finding_class":
        # U3: Gruppierung nach optionalem Klassen-/Mechanik-Tag.
        present = {str(f.get("finding_class") or "(ohne Klasse)") for f in open_findings}
        for klass in sorted(present):
            findings = [
                f for f in open_findings
                if str(f.get("finding_class") or "(ohne Klasse)") == klass
            ]
            lines += [f"## Klasse: {klass} ({len(findings)})", ""]
            for f in findings:
                lines += _finding_md(f)
    else:
        lines += [f"> Unbekanntes group_by={group_by!r} — "
                  f"erlaubt: severity, category, file, status, finding_class", ""]
    return "\n".join(lines)


def _finding_md(f: dict) -> list[str]:
    """Ein Finding als Markdown-Liste formatieren."""
    sev = f.get("severity", "P3")
    icons = {"P0": "🔴", "P1": "🟠", "P2": "🟡", "P3": "🟢", "INFO": "ℹ️"}
    icon = icons.get(sev, "•")
    title = f.get("title", "Unbekannt")
    lines = [f"### {icon} `[{sev}]` {title}"]
    if f.get("pattern_id"):
        lines.append(f"- **Pattern:** `{f['pattern_id']}`")
    if f.get("file"):
        loc = f"`{f['file']}"
        if f.get("line"):
            loc += f":{f['line']}"
        loc += "`"
        lines.append(f"- **Fundort:** {loc}")
    if f.get("description"):
        lines.append(f"- **Beschreibung:** {f['description']}")
    if f.get("evidence"):
        ev = f["evidence"]
        if len(ev) > 200:
            ev = ev[:200] + "..."
        lines.append(f"- **Evidenz:** `{ev}`")
    if f.get("suggested_fix"):
        lines.append(f"- **Fix:** {f['suggested_fix']}")
    return lines
