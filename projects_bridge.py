"""Projekt-Bridge — liest das Hermes-Projektregister read-only.

Datenquellen in dieser Reihenfolge:

1. ``hermes_cli.projects_db`` (Hermes-eigenes Register, ``$HERMES_HOME/projects.db``),
   sobald das Modul importierbar ist. Fehlt die DB-Datei noch, gilt die leere Liste —
   die Bridge legt beim Lesen keine DB an.
2. Fallback-JSON ``$HERMES_HOME/plugin-data/agentiker-code-intel/projects/projects.json``,
   wenn Hermes nicht importierbar ist (Tests, Standalone-Betrieb).
3. Leere Liste.

Das Modul importiert nur die Standardbibliothek und keine Paket-relativen Module:
``dashboard/plugin_api.py`` laedt es per ``_load_module`` von der Platte.

Schreibende Funktionen (anlegen, aktiv setzen) folgen in Welle 2 (t07) — hier bewusst
read-only.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

PLUGIN_ID = "agentiker-code-intel"
#: Version des Fallback-JSON-Formats.
_FALLBACK_VERSION = 1
#: Funktionen, die das Hermes-Modul mitbringen muss, um als Backend zu gelten.
_HERMES_API = ("connect_closing", "list_projects", "get_project", "project_for_path", "get_active_id")
#: Optionale Textfelder aus dem Hermes-Projektmodell.
_OPTIONAL_TEXT = ("description", "icon", "color", "board_slug")


# ── Pfade ────────────────────────────────────────────────────────────────────


def hermes_home() -> Path:
    """``$HERMES_HOME`` (Default ``~/.hermes``)."""
    raw = os.environ.get("HERMES_HOME", "").strip()
    return Path(raw) if raw else (Path.home() / ".hermes")


def projects_db_path() -> Path:
    """Hermes-Projektregister (SQLite)."""
    return hermes_home() / "projects.db"


def fallback_store_path() -> Path:
    """Fallback-JSON, gleicher Vertrag wie das Hermes-Register."""
    return hermes_home() / "plugin-data" / PLUGIN_ID / "projects" / "projects.json"


# ── Backend-Erkennung ────────────────────────────────────────────────────────


def _hermes_db() -> Any:
    """``hermes_cli.projects_db`` oder None (lazy, wirft nie)."""
    try:
        mod = importlib.import_module("hermes_cli.projects_db")
    except Exception:
        return None
    if not all(callable(getattr(mod, name, None)) for name in _HERMES_API):
        return None
    return mod


def backend_info() -> dict[str, str]:
    """Welche Quelle gerade gilt (``hermes`` | ``fallback`` | ``none``) plus Pfade."""
    if _hermes_db() is not None:
        backend = "hermes"
    elif fallback_store_path().is_file():
        backend = "fallback"
    else:
        backend = "none"
    return {
        "backend": backend,
        "db_path": str(projects_db_path()),
        "fallback_path": str(fallback_store_path()),
    }


# ── Normalisierung ───────────────────────────────────────────────────────────


def _norm_path(path: Any) -> str:
    """Absolut, expandiert, ohne Trailing-Separator (wie Hermes ``_normalize_path``)."""
    raw = str(path or "").strip()
    if not raw:
        return ""
    try:
        normalized = os.path.abspath(os.path.expanduser(raw))
    except (OSError, ValueError):
        return raw
    return normalized.rstrip("/\\") or normalized


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _norm_folder(raw: Any) -> Optional[dict[str, Any]]:
    """Ordner-Eintrag als Dict {path,label,is_primary,added_at}; None bei fehlendem Pfad."""
    if isinstance(raw, dict):
        path = _norm_path(raw.get("path"))
        label = raw.get("label")
        is_primary = bool(raw.get("is_primary"))
        added_at = raw.get("added_at")
    else:
        path = _norm_path(getattr(raw, "path", ""))
        label = getattr(raw, "label", None)
        is_primary = bool(getattr(raw, "is_primary", False))
        added_at = getattr(raw, "added_at", 0)
    if not path:
        return None
    return {
        "path": path,
        "label": str(label) if label is not None else None,
        "is_primary": is_primary,
        "added_at": _as_int(added_at),
    }


def _normalize_project(raw: Any, source: str) -> Optional[dict[str, Any]]:
    """Ein Projekt (Dict) in den gemeinsamen Rueckgabe-Vertrag bringen."""
    if not isinstance(raw, dict):
        return None
    project_id = str(raw.get("id") or "").strip()
    slug = str(raw.get("slug") or "").strip()
    if not project_id and not slug:
        return None
    folders: list[dict[str, Any]] = []
    raw_folders = raw.get("folders")
    if isinstance(raw_folders, (list, tuple)):
        for entry in raw_folders:
            folder = _norm_folder(entry)
            if folder is not None:
                folders.append(folder)
    primary = _norm_path(raw.get("primary_path")) or (
        next((f["path"] for f in folders if f["is_primary"]), folders[0]["path"] if folders else None)
    )
    record: dict[str, Any] = {
        "id": project_id or slug,
        "slug": slug or project_id,
        "name": str(raw.get("name") or slug or project_id),
        "primary_path": primary,
        "archived": bool(raw.get("archived")),
        "created_at": _as_int(raw.get("created_at")),
        "folders": folders,
        "source": source,
    }
    for key in _OPTIONAL_TEXT:
        value = raw.get(key)
        record[key] = str(value) if value is not None else None
    return record


def _hermes_project_dict(project: Any) -> Optional[dict[str, Any]]:
    """Hermes-``Project`` (oder Dict) in den gemeinsamen Vertrag bringen."""
    if project is None:
        return None
    if hasattr(project, "to_dict"):
        try:
            raw = project.to_dict()
        except Exception:  # noqa: BLE001 — kaputtes Objekt darf nicht durchschlagen
            return None
    elif isinstance(project, dict):
        raw = project
    else:
        return None
    return _normalize_project(raw, "hermes")


# ── Fallback-JSON ────────────────────────────────────────────────────────────


def _read_fallback() -> dict[str, Any]:
    """Fallback-Store lesen; fehlende/kaputte Datei -> leere Daten, nie eine Exception."""
    empty: dict[str, Any] = {"projects": [], "active_id": None}
    try:
        text = fallback_store_path().read_text(encoding="utf-8")
    except OSError:
        return empty
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return empty
    if not isinstance(data, dict):
        return empty
    projects = data.get("projects")
    if not isinstance(projects, list):
        projects = []
    active = data.get("active_id")
    if not isinstance(active, str) or not active.strip():
        active = None
    return {"projects": projects, "active_id": active}


def _folder_owns(folder: str, target: str) -> bool:
    """Ordner besitzt sich selbst und alles darunter (wie Hermes ``project_for_path``)."""
    stem = folder.rstrip("/\\")
    return target == folder or target == stem or target.startswith(stem + os.sep) or target.startswith(stem + "/")


# ── Oeffentliche Lese-API ────────────────────────────────────────────────────


def list_projects(*, include_archived: bool = False) -> list[dict[str, Any]]:
    """Alle Projekte (aelteste zuerst); leere Liste bei fehlender DB/kaputter Datei."""
    mod = _hermes_db()
    if mod is not None:
        db = projects_db_path()
        if not db.is_file():
            return []
        try:
            with mod.connect_closing(db) as conn:
                raw_projects = mod.list_projects(conn, include_archived=include_archived)
                records = [record for record in (_hermes_project_dict(p) for p in raw_projects or []) if record]
        except Exception as exc:  # noqa: BLE001 — Lese-Pfad wirft nie
            logger.debug("projects_bridge: Hermes list_projects fehlgeschlagen: %s", exc)
            return []
        return records
    records = []
    for raw in _read_fallback()["projects"]:
        record = _normalize_project(raw, "fallback")
        if record is not None and (include_archived or not record["archived"]):
            records.append(record)
    return records


def get_project(token: Any) -> Optional[dict[str, Any]]:
    """Projekt per id (exakt) oder Slug (case-insensitive); None wenn unbekannt."""
    key = str(token or "").strip()
    if not key:
        return None
    mod = _hermes_db()
    if mod is not None:
        db = projects_db_path()
        if not db.is_file():
            return None
        try:
            with mod.connect_closing(db) as conn:
                return _hermes_project_dict(mod.get_project(conn, key))
        except Exception as exc:  # noqa: BLE001
            logger.debug("projects_bridge: Hermes get_project fehlgeschlagen: %s", exc)
            return None
    lowered = key.lower()
    for raw in _read_fallback()["projects"]:
        record = _normalize_project(raw, "fallback")
        if record is None:
            continue
        if record["id"] == key or record["slug"].lower() == lowered:
            return record
    return None


def project_for_path(path: Any, *, include_archived: bool = False) -> Optional[dict[str, Any]]:
    """Projekt, dem ``path`` gehoert (laengster passender Ordner); None sonst."""
    target = _norm_path(path)
    if not target:
        return None
    mod = _hermes_db()
    if mod is not None:
        db = projects_db_path()
        if not db.is_file():
            return None
        try:
            with mod.connect_closing(db) as conn:
                return _hermes_project_dict(mod.project_for_path(conn, target, include_archived=include_archived))
        except Exception as exc:  # noqa: BLE001
            logger.debug("projects_bridge: Hermes project_for_path fehlgeschlagen: %s", exc)
            return None
    best: Optional[dict[str, Any]] = None
    best_len = -1
    for raw in _read_fallback()["projects"]:
        record = _normalize_project(raw, "fallback")
        if record is None or (record["archived"] and not include_archived):
            continue
        for folder in record["folders"]:
            folder_path = folder["path"]
            if _folder_owns(folder_path, target) and len(folder_path) > best_len:
                best, best_len = record, len(folder_path)
    return best


def get_active_id() -> Optional[str]:
    """Aktives Projekt (Hermes ``active_id``) oder None."""
    mod = _hermes_db()
    if mod is not None:
        db = projects_db_path()
        if not db.is_file():
            return None
        try:
            with mod.connect_closing(db) as conn:
                active = mod.get_active_id(conn)
        except Exception as exc:  # noqa: BLE001
            logger.debug("projects_bridge: Hermes get_active_id fehlgeschlagen: %s", exc)
            return None
        return str(active) if isinstance(active, str) and active.strip() else None
    return _read_fallback()["active_id"]


def active_project() -> Optional[dict[str, Any]]:
    """Projekt-Datensatz des aktiven Projekts oder None."""
    active = get_active_id()
    return get_project(active) if active else None


def active_project_path() -> str:
    """Ordner des aktiven Projekts (primary ordner, sonst erster existierender) oder ''."""
    try:
        record = active_project()
    except Exception:  # noqa: BLE001 — Default-Pfad darf nie werfen
        return ""
    if not isinstance(record, dict):
        return ""
    candidates: list[str] = []
    folders = record.get("folders")
    if isinstance(folders, list):
        for entry in folders:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                if entry.get("is_primary"):
                    candidates.insert(0, entry["path"])
                else:
                    candidates.append(entry["path"])
    primary = record.get("primary_path")
    if isinstance(primary, str) and primary.strip():
        candidates.append(primary)
    for candidate in candidates:
        path = _norm_path(candidate)
        if path and os.path.isdir(path):
            return path
    return ""


# ── Schreibende API (Welle 2, t07) ───────────────────────────────────────────


class BridgeError(Exception):
    """Anwenderfehler der Bridge; ``code`` in invalid|conflict|not_found|unavailable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_SLUG_CLEAN = re.compile(r"[^a-z0-9]+")
_SLUG_MAX = 64


def _slugify(name: str) -> str:
    base = _SLUG_CLEAN.sub("-", str(name or "").strip().lower()).strip("-")
    return (base or "projekt")[:_SLUG_MAX].strip("-") or "projekt"


@contextlib.contextmanager
def _fallback_lock():
    """Exklusiver Lock um Lesen-Aendern-Schreiben des Fallback-Stores (R56-05).

    Ohne Lock verloren parallele Prozesse (mehrere Sessions, Dashboard) beim
    gleichzeitigen Anlegen/Aktivieren Eintraege (Lost Update). Der Lock liegt
    neben dem Store (``projects.json.lock``) und blockiert nur Schreibpfade.
    """
    import fcntl

    path = fallback_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _write_fallback(data: dict[str, Any]) -> None:
    """Fallback-JSON atomar schreiben (eigener Temp-Name, O_EXCL, os.replace).

    R56-05: der feste Temp-Name ``projects.json.tmp`` war angreifbar (ein
    Symlink an dem Pfad wurde ueberschrieben) und zwei Prozesse kollidierten
    auf derselben Temp-Datei. Jetzt: zufaelliger Name + ``O_CREAT|O_EXCL``
    (folgt keinem Symlink), Modus 0o600, ``os.replace`` ersetzt das Ziel
    atomar (auch wenn es selbst ein Symlink ist).
    """
    path = fallback_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": _FALLBACK_VERSION,
        "projects": data.get("projects") or [],
        "active_id": data.get("active_id"),
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    # R56-07: Modus der bestehenden Datei behalten (write_text setzte 0664),
    # neue Dateien 0600. os.open-Modus wird von der umask maskiert.
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        mode = 0o600
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        # R57-01: os.open maskiert den Modus mit der aktuellen umask (0664 wurde
        # unter umask 022 zu 0644, 0644/0640 unter umask 077 zu 0600) — fchmod
        # setzt den erhaltenen Modus unabhaengig von der umask.
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _validate_create(name: Any, folders: Any) -> tuple[str, list[str]]:
    """Name + Ordner pruefen; gibt (Name, normierte, existierende Ordner) zurueck."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise BridgeError("invalid", "Projektname darf nicht leer sein")
    entries = [folders] if isinstance(folders, str) else list(folders or [])
    clean: list[str] = []
    for raw in entries:
        text = str(raw or "").strip()
        if not text:
            continue
        normalized = _norm_path(text)
        if not normalized:
            continue
        if not os.path.isdir(normalized):
            raise BridgeError("invalid", f"Pfad ist kein Verzeichnis: {text}")
        if normalized not in clean:
            clean.append(normalized)
    if not clean:
        raise BridgeError("invalid", "Mindestens ein Ordnerpfad wird benoetigt")
    return clean_name, clean


def create_project(
    name: Any,
    folders: Any = None,
    *,
    primary_path: Any = None,
    description: Any = None,
) -> dict[str, Any]:
    """Projekt anlegen (Hermes-Register oder Fallback-JSON); gibt den Datensatz zurueck."""
    clean_name, clean_folders = _validate_create(name, folders)
    primary = _norm_path(primary_path) if primary_path else clean_folders[0]
    if primary not in clean_folders:
        if not os.path.isdir(primary):
            raise BridgeError("invalid", f"Pfad ist kein Verzeichnis: {primary_path}")
        clean_folders.insert(0, primary)
    text = str(description).strip() if description is not None else ""
    description_value = text or None
    existing = project_for_path(primary, include_archived=True)
    if existing is not None:
        raise BridgeError("conflict", f"Pfad gehoert bereits zu Projekt '{existing.get('slug')}'")
    mod = _hermes_db()
    if mod is not None:
        create = getattr(mod, "create_project", None)
        if not callable(create):
            raise BridgeError("unavailable", "Hermes-Projektmodul ohne create_project")
        try:
            with mod.connect_closing(projects_db_path()) as conn:
                pid = create(conn, name=clean_name, folders=clean_folders,
                             primary_path=primary, description=description_value)
                record = _hermes_project_dict(mod.get_project(conn, pid))
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            if "already belongs" in message:
                raise BridgeError("conflict", message) from exc
            raise BridgeError("invalid", message) from exc
        if record is None:
            raise BridgeError("unavailable", "Projekt wurde angelegt, ist aber nicht lesbar")
        return record
    with _fallback_lock():
        data = _read_fallback()
        used = {str(p.get("slug") or "").lower() for p in data["projects"] if isinstance(p, dict)}
        slug = _slugify(clean_name)
        if slug in used:
            base = slug
            suffix = 2
            while f"{base}-{suffix}" in used:
                suffix += 1
            slug = f"{base}-{suffix}"
        now = int(time.time())
        raw = {
            "id": "p_" + secrets.token_hex(4),
            "slug": slug,
            "name": clean_name,
            "description": description_value,
            "primary_path": primary,
            "archived": False,
            "created_at": now,
            "folders": [
                {"path": folder, "label": None, "is_primary": folder == primary, "added_at": now}
                for folder in clean_folders
            ],
        }
        data["projects"].append(raw)
        _write_fallback(data)
    record = _normalize_project(raw, "fallback")
    if record is None:  # pragma: no cover - raw ist immer gueltig
        raise BridgeError("unavailable", "Projekt konnte nicht normalisiert werden")
    return record


def use_project(token: Any) -> dict[str, Any]:
    """Aktives Projekt setzen (Hermes ``active_id`` bzw. Fallback-JSON)."""
    key = str(token or "").strip()
    if not key:
        raise BridgeError("invalid", "Projekt (Slug oder id) fehlt")
    project = get_project(key)
    if project is None:
        raise BridgeError("not_found", f"Projekt nicht gefunden: {key}")
    project_id = str(project.get("id") or "")
    mod = _hermes_db()
    if mod is not None:
        setter = getattr(mod, "set_active", None)
        if not callable(setter):
            raise BridgeError("unavailable", "Hermes-Projektmodul ohne set_active")
        try:
            with mod.connect_closing(projects_db_path()) as conn:
                setter(conn, project_id)
        except Exception as exc:  # noqa: BLE001
            raise BridgeError("unavailable", f"Projekt konnte nicht aktiviert werden: {exc}") from exc
        return project
    with _fallback_lock():
        data = _read_fallback()
        data["active_id"] = project_id
        _write_fallback(data)
    return project
