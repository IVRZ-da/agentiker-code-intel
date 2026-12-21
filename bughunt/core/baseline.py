"""Cross-Session-Baseline fuer Bug-Hunt-Auto-Findings.

Problem: ``op=scan`` dedupliziert nur innerhalb der laufenden Session
(``_add_auto_findings`` baut ``known_index`` aus ``session.findings``). Eine
neue Session legt dieselben Falschmeldungen erneut an — bei 26 Sessions
unitos-planer waren das 4412 Auto-Findings mit 99,5 % false_positive.

Loesung: Ein Fingerprint aus ``pattern_id + relpath + normalisiertem evidence``
(ohne Zeilennummer, damit Verschieben die Suppression nicht aufhebt). Funde,
die in einer frueheren Session desselben Projekts als ``false_positive`` oder
``wont_fix`` triagiert wurden, werden beim Scan uebersprungen und als
``baseline.suppressed`` gezaehlt.

``fixed`` wird bewusst NICHT unterdrueckt: ein identisch wieder auftauchender
Fund nach einem Fix ist eine Regression und muss sichtbar sein.

Quelle der Wahrheit bleiben die Session-Dateien. Der Index unter
``<DATA_ROOT>/bughunt/baseline/index.json`` ist ein Cache, der bei Aenderung
am Session-Bestand (Signatur aus Datei-mtimes) neu gebaut wird. Abschalten:
``SCOUT_BUGHUNT_BASELINE=0``.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import time
import unicodedata
from pathlib import Path
from typing import Any

from code_intel.bughunt._compat import paths as _paths

logger = logging.getLogger(__name__)

BASELINE_SCHEMA_VERSION = 1

#: Nur menschliche Endentscheidungen unterdruecken. ``fixed`` fehlt absichtlich.
SUPPRESSING_STATUSES = frozenset({"false_positive", "wont_fix"})

#: Status, die einen frueheren Baseline-Eintrag wieder aufheben (juengster gewinnt).
_OVERRIDING_STATUSES = frozenset({"open", "triaged", "in_progress", "verified", "fixed"})

_ENV_DISABLE = "SCOUT_BUGHUNT_BASELINE"
_EVIDENCE_MAX = 300


def enabled() -> bool:
    """False, wenn ``SCOUT_BUGHUNT_BASELINE`` auf 0/false/no/off steht."""
    raw = os.environ.get(_ENV_DISABLE, "1").strip().lower()
    return raw not in ("0", "false", "no", "off", "")


def baseline_index_path() -> Path:
    """Cache-Datei des Baseline-Index."""
    return _paths.BUGHUNT_DIR / "baseline" / "index.json"


def _norm_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = " ".join(text.split())
    return text[:_EVIDENCE_MAX]


def normalize_project(project: Any) -> str:
    """Projektpfad kanonisch (expanduser + realpath, ohne trailing slash)."""
    raw = str(project or "").strip()
    if not raw:
        return ""
    try:
        return os.path.realpath(os.path.expanduser(raw)).rstrip("/")
    except OSError:
        return raw.rstrip("/")


def baseline_root(project: Any, scan_path: Any) -> str:
    """Wurzel, gegen die relative Pfade gebildet werden.

    Ist der Scan-Pfad ein Unterverzeichnis des Session-Projekts, gilt das
    Projekt als Wurzel (die Fingerprints der Session beziehen sich darauf).
    Sonst der Scan-Pfad selbst.
    """
    proj = normalize_project(project)
    scan = normalize_project(scan_path) or proj
    if proj and scan and (scan == proj or scan.startswith(proj + "/")):
        return proj
    return scan


def rel_path(file: Any, root: Any) -> str:
    """Projektrelativer Pfad mit '/' als Trenner."""
    raw = str(file or "").strip().replace("\\", "/")
    if not raw:
        return ""
    base = str(root or "")
    try:
        if base:
            abs_file = raw if os.path.isabs(raw) else os.path.join(base, raw)
            rel = os.path.relpath(os.path.realpath(abs_file), os.path.realpath(base))
        else:
            rel = raw
    except ValueError:
        rel = raw
    rel = rel.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return rel


def fingerprint(pattern_id: Any, file: Any, evidence: Any, root: Any) -> str:
    """Stabiler Fingerprint ohne Zeilennummer."""
    rel = rel_path(file, root)
    payload = "\0".join((str(pattern_id or ""), rel, _norm_text(evidence)))
    return hashlib.sha1(payload.encode("utf-8", "replace")).hexdigest()[:16]


def _project_matches(session_project: Any, project_key: str) -> bool:
    """Session gehoert zum Projekt, wenn Pfad gleich oder Unterprojekt."""
    sp = normalize_project(session_project)
    if not sp or not project_key:
        return False
    return sp == project_key or sp.startswith(project_key + "/") or project_key.startswith(sp + "/")


def _read_index(index_path: Path) -> dict:
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("schema_version") != BASELINE_SCHEMA_VERSION:
        return {}
    projects = data.get("projects")
    return data if isinstance(projects, dict) else {}


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _try_lock(lock_path: Path, timeout: float = 5.0) -> int | None:
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    except OSError:
        return None
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.05)
        except OSError:
            os.close(fd)
            return None


def _sessions_signature(core: Any, project_key: str) -> str:
    """Signatur aller Session-Dateien: ID + mtime_ns (Statuswechsel zaehlt)."""
    sessions = core.list_sessions()
    sessions_dir = Path(getattr(core, "SESSIONS_DIR", ""))
    parts: list[str] = []
    for s in sessions:
        if not isinstance(s, dict) or not _project_matches(s.get("project", ""), project_key):
            continue
        sid = str(s.get("session_id") or "")
        mtime = 0
        try:
            mtime = (sessions_dir / f"{sid}.json").stat().st_mtime_ns
        except OSError:
            pass
        parts.append(f"{sid}:{mtime}")
    parts.sort()
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def _build_entries(core: Any, project_key: str) -> dict[str, dict]:
    """Eintraege aus allen Sessions des Projekts (juengster Status gewinnt)."""
    sessions = [
        s for s in core.list_sessions()
        if isinstance(s, dict) and _project_matches(s.get("project", ""), project_key)
    ]
    sessions.sort(key=lambda s: (str(s.get("started_at") or ""), str(s.get("session_id") or "")))
    entries: dict[str, dict] = {}
    for summary in sessions:
        sid = str(summary.get("session_id") or "")
        try:
            session = core.load_session(sid)
        except Exception:  # noqa: BLE001 — kaputte Session darf Baseline nicht kippen
            continue
        if session is None:
            continue
        project = getattr(session, "project", "") or summary.get("project", "")
        root = normalize_project(project) or project_key
        for finding in (getattr(session, "findings", None) or []):
            if not isinstance(finding, dict):
                continue
            status = str(finding.get("status") or "open")
            if status not in SUPPRESSING_STATUSES and status not in _OVERRIDING_STATUSES:
                continue
            pattern_id = finding.get("pattern_id")
            file = finding.get("file")
            if not pattern_id and not file:
                continue
            fp = fingerprint(pattern_id, file, finding.get("evidence", ""), root)
            if status in SUPPRESSING_STATUSES:
                entries[fp] = {
                    "status": status,
                    "session_id": sid,
                    "pattern_id": pattern_id,
                    "file": rel_path(file, root),
                    "evidence": _norm_text(finding.get("evidence", ""))[:120],
                }
            else:
                entries.pop(fp, None)
    return entries


def load_lookup(core: Any, project: Any, index_path: Path | None = None) -> dict[str, dict]:
    """Lookup ``{fingerprint: entry}`` fuer das Projekt; baut den Index bei Bedarf neu."""
    project_key = normalize_project(project)
    if not project_key:
        return {}
    path = Path(index_path) if index_path else baseline_index_path()
    data = _read_index(path)
    projects = data.get("projects")
    if not isinstance(projects, dict):
        projects = {}
    try:
        signature = _sessions_signature(core, project_key)
    except Exception:  # noqa: BLE001 — ohne Signature keine Cache-Entscheidung
        signature = ""
    cached = projects.get(project_key)
    if isinstance(cached, dict) and cached.get("built_signature") == signature and isinstance(cached.get("entries"), dict):
        return cached["entries"]

    lock_fd = _try_lock(path.parent / f".{path.name}.lock")
    try:
        # Zweiter Blick unter dem Lock: ein paralleler Lauf hat evtl. gebaut.
        if lock_fd is not None:
            data = _read_index(path)
            cached = (data.get("projects") or {}).get(project_key) if isinstance(data.get("projects"), dict) else None
            if isinstance(cached, dict) and cached.get("built_signature") == signature and isinstance(cached.get("entries"), dict):
                return cached["entries"]
        entries = _build_entries(core, project_key)
        if lock_fd is not None:
            data = _read_index(path)
            fresh = data if data else {"schema_version": BASELINE_SCHEMA_VERSION, "projects": {}}
            fresh.setdefault("projects", {})
            fresh["projects"][project_key] = {
                "built_signature": signature,
                "entries": entries,
            }
            _atomic_write(path, fresh)
        return entries
    finally:
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)
